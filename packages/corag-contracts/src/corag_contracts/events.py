"""Сообщения RabbitMQ в формате JSON (приложение Б ТЗ).

Модели проверяются и при публикации, и при получении. В ЛР4 сюда добавится конверт события.
"""

from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, Field, TypeAdapter


class OcrJobMessage(BaseModel):
    """Задача распознавания выпуска в очереди ocr.jobs."""

    job_id: int
    issue_id: int
    scan_path: str  # путь относительно SCANS_DIR (общий том API и OCR Worker)
    requested_by: int


class JobData(BaseModel):
    job_id: int
    issue_id: int


class Started(JobData):
    pages_total: int


class Progress(BaseModel):
    job_id: int
    pages_done: int
    pages_total: int


class Completed(JobData):
    duration_s: float


class Failed(BaseModel):
    job_id: int
    page_number: int | None
    error: str


class Indexed(BaseModel):
    issue_id: int
    year: int
    number: int
    chunks_indexed: int


class Envelope(BaseModel):
    occurred_at: AwareDatetime = Field(default_factory=lambda: datetime.now(UTC))
    audience: Literal["admin"] = "admin"


class OcrQueued(Envelope):
    event: Literal["ocr.queued"] = "ocr.queued"
    data: JobData


class OcrStarted(Envelope):
    event: Literal["ocr.started"] = "ocr.started"
    data: Started


class OcrProgress(Envelope):
    event: Literal["ocr.progress"] = "ocr.progress"
    data: Progress


class OcrCompleted(Envelope):
    event: Literal["ocr.completed"] = "ocr.completed"
    data: Completed


class OcrFailed(Envelope):
    event: Literal["ocr.failed"] = "ocr.failed"
    data: Failed


class IssueIndexed(BaseModel):
    occurred_at: AwareDatetime = Field(default_factory=lambda: datetime.now(UTC))
    audience: Literal["all"] = "all"
    event: Literal["issue.indexed"] = "issue.indexed"
    data: Indexed


type EventEnvelope = Annotated[
    OcrQueued | OcrStarted | OcrProgress | OcrCompleted | OcrFailed | IssueIndexed,
    Field(discriminator="event"),
]
event_adapter = TypeAdapter(EventEnvelope)
