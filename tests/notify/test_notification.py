from datetime import timedelta
from unittest.mock import AsyncMock

import pytest
from corag_notify.app import app
from corag_notify.manager import ConnectionManager
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from corag_contracts.auth import create_access_token, decode_token
from corag_contracts.events import Indexed, IssueIndexed, OcrProgress, Progress

SECRET = "test-notification-secret-1234567890"


def token(role="admin", seconds=60):
    return create_access_token(1, role, SECRET, timedelta(seconds=seconds))


async def test_routing_and_disconnect():
    manager = ConnectionManager()
    admin, user, broken = (AsyncMock() for _ in range(3))
    for socket, role in [(admin, "admin"), (user, "researcher"), (broken, "admin")]:
        await manager.connect(socket, decode_token(token(role), SECRET))
        socket.send_json.reset_mock()
    broken.send_json.side_effect = RuntimeError("closed")
    await manager.send(OcrProgress(data=Progress(job_id=1, pages_done=1, pages_total=2)))
    admin.send_json.assert_awaited_once()
    user.send_json.assert_not_awaited()
    assert broken not in manager.clients
    await manager.send(
        IssueIndexed(data=Indexed(issue_id=1, year=2024, number=1, chunks_indexed=2))
    )
    user.send_json.assert_awaited_once()


def test_handshake(monkeypatch):
    monkeypatch.setattr(app.state, "secret", SECRET, raising=False)
    monkeypatch.setattr(app.state, "manager", ConnectionManager(), raising=False)
    client = TestClient(app)
    for invalid in ("", token(seconds=-1)):
        with (
            pytest.raises(WebSocketDisconnect) as exc,
            client.websocket_connect("/ws?token=" + invalid),
        ):
            pass
        assert exc.value.code == 1008
    with client.websocket_connect("/ws?token=" + token()) as socket:
        assert socket.receive_json() == {"event": "connected", "role": "admin"}
        progress = OcrProgress(data=Progress(job_id=7, pages_done=1, pages_total=3))
        socket.portal.call(app.state.manager.send, progress)
        assert socket.receive_json() == progress.model_dump(mode="json")
