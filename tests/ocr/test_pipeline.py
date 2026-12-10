from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from corag_ocr.pipeline import JobFailed, Pipeline

from corag_contracts.events import OcrJobMessage
from corag_db.enums import IssueStatus, JobStatus
from corag_db.models import Issue, User
from corag_db.repositories import OcrJobRepository, PageRepository


@pytest.fixture
async def case(session, tmp_path, monkeypatch):
    user = User(email="ocr@example.org", password_hash="test", full_name="OCR")
    session.add(user)
    await session.flush()
    issue = Issue(
        year=2000,
        number=5,
        created_by=user.id,
        status=IssueStatus.OCR_IN_PROGRESS,
        scan_path="scan.pdf",
    )
    session.add(issue)
    await session.flush()
    job = await OcrJobRepository(session).create_active(issue.id, user.id)
    msg = OcrJobMessage(
        job_id=job.id, issue_id=issue.id, requested_by=user.id, scan_path=issue.scan_path
    )

    @asynccontextmanager
    async def sessions():
        try:
            yield session
            await session.commit()
        except BaseException:
            await session.rollback()
            raise

    settings = SimpleNamespace(SCANS_DIR=tmp_path, OCR_MODEL="test", OCR_UNLOAD_AFTER_JOB=True)
    monkeypatch.setattr("corag_ocr.pipeline.unload_ollama", AsyncMock())
    monkeypatch.setattr("corag_ocr.pipeline.page_count", lambda path: 3)
    engine = Mock()
    engine.recognize.side_effect = lambda path, n: f"текст {n}"
    rag = AsyncMock()
    rag.index_issue.return_value = SimpleNamespace(chunks_indexed=3)
    return Pipeline(settings, sessions, engine, rag, AsyncMock()), msg, job, issue


async def test_resume_after_commit_and_index_failure(case, session):
    pipeline, msg, job, issue = case

    class Crash(BaseException):
        pass

    async def interrupt(event):
        if event.event == "ocr.progress":
            raise Crash()

    pipeline.publish.side_effect = interrupt
    with pytest.raises(Crash):
        await pipeline.process(msg)
    assert job.pages_done == 1
    pipeline.publish.side_effect = None
    pipeline.rag.index_issue.side_effect = ConnectionError()
    with pytest.raises(ConnectionError):
        await pipeline.process(msg)
    assert job.status == JobStatus.DONE
    pipeline.rag.index_issue.side_effect = None
    await pipeline.process(msg)
    assert [call.args[1] for call in pipeline.engine.recognize.call_args_list] == [1, 2, 3]
    assert len(await PageRepository(session).list_by_issue(issue.id)) == 3
    assert pipeline.publish.await_args.args[0].event == "issue.indexed"
    await PageRepository(session).upsert(issue.id, 4, "лишняя страница старого выпуска", "test")
    new = await OcrJobRepository(session).create_active(issue.id, msg.requested_by)
    await pipeline.process(msg.model_copy(update={"job_id": new.id}))
    assert pipeline.engine.recognize.call_count == 6
    assert len(await PageRepository(session).list_by_issue(issue.id)) == 3


async def test_page_failure(case):
    pipeline, msg, job, issue = case
    pipeline.engine.recognize.side_effect = ValueError("ошибка страницы")
    with pytest.raises(JobFailed):
        await pipeline.process(msg)
    assert job.status == JobStatus.FAILED and issue.status == IssueStatus.FAILED
    event = pipeline.publish.await_args.args[0]
    assert event.event == "ocr.failed" and event.data.page_number == 1
    pipeline.engine.unload.assert_called_once()


async def test_crash_inside_page_transaction(case, session, monkeypatch):
    pipeline, msg, _, _ = case

    class PowerLoss(BaseException):
        pass

    async def interrupt(*args):
        raise PowerLoss()

    with monkeypatch.context() as patch:
        patch.setattr(OcrJobRepository, "inc_progress", interrupt)
        with pytest.raises(PowerLoss):
            await pipeline.process(msg)
    assert await PageRepository(session).list_by_issue(msg.issue_id) == []
    assert (await OcrJobRepository(session).get_or_raise(msg.job_id)).pages_done == 0
    await pipeline.process(msg)
    assert [call.args[1] for call in pipeline.engine.recognize.call_args_list] == [1, 1, 2, 3]
