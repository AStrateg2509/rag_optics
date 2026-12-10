import pytest
from pydantic import ValidationError

from corag_contracts.events import event_adapter


@pytest.mark.parametrize(
    ("event", "data"),
    [
        ("ocr.queued", {"job_id": 2, "issue_id": 4}),
        ("ocr.started", {"job_id": 2, "issue_id": 4, "pages_total": 5}),
        ("ocr.progress", {"job_id": 2, "pages_done": 3, "pages_total": 5}),
        ("ocr.completed", {"job_id": 2, "issue_id": 4, "duration_s": 12}),
        ("ocr.failed", {"job_id": 2, "page_number": 1, "error": "pdf"}),
        ("issue.indexed", {"issue_id": 4, "year": 2000, "number": 1, "chunks_indexed": 6}),
    ],
)
def test_roundtrip_and_audience(event, data):
    envelope = event_adapter.validate_python({"event": event, "data": data})
    assert event_adapter.validate_json(envelope.model_dump_json()) == envelope
    wrong = "admin" if envelope.audience == "all" else "all"
    with pytest.raises(ValidationError):
        event_adapter.validate_python({**envelope.model_dump(), "audience": wrong})
