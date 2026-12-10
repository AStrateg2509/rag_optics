"""Точки восстановления OCR совпадают с границами транзакций PostgreSQL."""

import asyncio
import logging
from contextlib import asynccontextmanager

from corag_contracts.events import (
    Completed,
    Failed,
    Indexed,
    IssueIndexed,
    OcrCompleted,
    OcrFailed,
    OcrProgress,
    OcrStarted,
    Progress,
    Started,
)
from corag_db.enums import IssueStatus, JobStatus
from corag_db.repositories import IssueRepository, OcrJobRepository, PageRepository
from corag_ocr.engine import OcrEngine, page_count, unload_ollama
from corag_ocr.settings import Settings

log = logging.getLogger(__name__)


class JobFailed(Exception):
    """Окончательная ошибка задачи, сообщение направляется в DLX."""


class Pipeline:
    def __init__(self, settings: Settings, sessions, engine: OcrEngine, rag, publish):
        self.settings = settings
        self.sessions = sessions
        self.engine = engine
        self.rag = rag
        self.publish = publish

    async def process(self, msg):
        async with self.sessions() as session:
            jobs = OcrJobRepository(session)
            job = await jobs.get_for_update(msg.job_id)
            if job is None or job.issue_id != msg.issue_id or job.requested_by != msg.requested_by:
                raise JobFailed("некорректная ссылка на задачу")
            issue = await IssueRepository(session).get_or_raise(msg.issue_id)
            latest = await jobs.latest_id(issue.id)
            if latest != job.id or issue.status == IssueStatus.UPLOADED:
                return
            if job.status == JobStatus.FAILED:
                raise JobFailed(job.error)
            if msg.scan_path != issue.scan_path:
                raise JobFailed("путь сообщения отличается от пути выпуска")
            if job.status == JobStatus.QUEUED:
                job = await OcrJobRepository(session).mark_running(job.id)
        if job.status != JobStatus.DONE:
            job = await self.recognize(msg, job)
        elapsed = (job.finished_at - job.started_at).total_seconds()
        await self.publish(
            OcrCompleted(data=Completed(job_id=job.id, issue_id=issue.id, duration_s=elapsed))
        )
        if issue.status == IssueStatus.INDEXED:
            async with self.sessions() as session:
                chunks = (await IssueRepository(session).get_with_counts(issue.id)).chunks
        else:
            result = await self.rag.index_issue(issue.id)
            chunks = result.chunks_indexed
        await self.publish(
            IssueIndexed(
                data=Indexed(
                    issue_id=issue.id,
                    year=issue.year,
                    number=issue.number,
                    chunks_indexed=chunks,
                )
            )
        )

    @asynccontextmanager
    async def ocr_step(self, job, number=None):
        try:
            yield
        except Exception as exc:
            async with self.sessions() as session:
                await OcrJobRepository(session).mark_failed(job.id, str(exc))
                issues = IssueRepository(session)
                await issues.set_status(await issues.get_or_raise(job.issue_id), IssueStatus.FAILED)
            await self.publish(
                OcrFailed(data=Failed(job_id=job.id, page_number=number, error=str(exc)))
            )
            raise JobFailed(str(exc)) from exc

    async def recognize(self, msg, job):
        try:
            async with self.ocr_step(job):
                root = self.settings.SCANS_DIR.resolve()
                path = (root / msg.scan_path).resolve()
                if not path.is_relative_to(root):
                    raise ValueError("скан вне SCANS_DIR")
                total = await asyncio.to_thread(page_count, path)
            async with self.sessions() as session:
                current = await OcrJobRepository(session).get_or_raise(job.id)
                current.pages_total = total
            await self.publish(
                OcrStarted(data=Started(job_id=job.id, issue_id=job.issue_id, pages_total=total))
            )
            if job.pages_done < total:
                async with self.ocr_step(job):
                    await unload_ollama(self.settings)
                    await asyncio.to_thread(self.engine.load)
            for number in range(job.pages_done + 1, total + 1):
                async with self.ocr_step(job, number):
                    content = await asyncio.to_thread(self.engine.recognize, path, number)
                async with self.sessions() as session:
                    await PageRepository(session).upsert(
                        job.issue_id, number, content, self.settings.OCR_MODEL
                    )
                    await OcrJobRepository(session).inc_progress(job.id)
                log.info("[ocr] job=%s page=%s/%s chars=%s", job.id, number, total, len(content))
                await self.publish(
                    OcrProgress(data=Progress(job_id=job.id, pages_done=number, pages_total=total))
                )
        finally:
            if self.settings.OCR_UNLOAD_AFTER_JOB:
                await asyncio.to_thread(self.engine.unload)
        async with self.sessions() as session:
            issues = IssueRepository(session)
            await PageRepository(session).trim_after(job.issue_id, total)
            await issues.set_status(await issues.get_or_raise(job.issue_id), IssueStatus.OCR_DONE)
            return await OcrJobRepository(session).mark_done(job.id)
