import asyncio
import logging
from datetime import UTC, datetime

from fastapi import WebSocket, WebSocketDisconnect

from corag_contracts.auth import TokenClaims

log = logging.getLogger(__name__)


class ConnectionManager:
    def __init__(self):
        self.clients: dict[WebSocket, TokenClaims] = {}

    async def connect(self, socket, claims):
        await socket.accept()
        await socket.send_json({"event": "connected", "role": claims.role})
        self.clients[socket] = claims

    async def send(self, envelope):
        payload = envelope.model_dump(mode="json")
        recipients = [
            socket
            for socket, claims in self.clients.items()
            if claims.expires_at > datetime.now(UTC)
            and (claims.role == "admin" or envelope.audience == "all")
        ]

        async def deliver(socket):
            try:
                await asyncio.wait_for(socket.send_json(payload), timeout=5)
            except (OSError, RuntimeError, WebSocketDisconnect):
                self.clients.pop(socket, None)

        await asyncio.gather(*(deliver(socket) for socket in recipients))
        log.info("[notify] ← %s → %s клиентов", envelope.event, len(recipients))
