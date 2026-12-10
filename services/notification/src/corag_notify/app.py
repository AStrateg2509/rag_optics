import asyncio
import logging
from contextlib import asynccontextmanager
from datetime import UTC, datetime

import aio_pika
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from pydantic import Field, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

from corag_contracts.auth import InvalidToken, decode_token
from corag_contracts.events import event_adapter
from corag_contracts.topology import declare_topology
from corag_notify.manager import ConnectionManager


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    LOG_LEVEL: str = "INFO"
    AMQP_URL: str
    JWT_SECRET: str = Field(min_length=32)


@asynccontextmanager
async def lifespan(app):
    settings = Settings()
    logging.basicConfig(level=settings.LOG_LEVEL)
    app.state.secret = settings.JWT_SECRET
    app.state.manager = ConnectionManager()
    async with await aio_pika.connect_robust(settings.AMQP_URL) as connection:
        channel = await connection.channel()
        await channel.set_qos(prefetch_count=1)
        topology = await declare_topology(channel)

        async def handle(message):
            async with message.process():
                try:
                    envelope = event_adapter.validate_json(message.body)
                except ValidationError:
                    logging.getLogger(__name__).warning("[notify] ошибочный конверт")
                    return
                await app.state.manager.send(envelope)

        tag = await topology.notifications.consume(handle)
        try:
            yield
        finally:
            await topology.notifications.cancel(tag)


app = FastAPI(lifespan=lifespan)


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.websocket("/ws")
async def ws(socket: WebSocket, token: str = ""):
    # Uvicorn пишет путь при accept/close. FastAPI уже извлёк токен.
    socket.scope["query_string"] = b""
    try:
        claims = decode_token(token, app.state.secret)
    except InvalidToken:
        await socket.close(code=1008)
        return
    manager = app.state.manager
    await manager.connect(socket, claims)
    try:
        async with asyncio.timeout((claims.expires_at - datetime.now(UTC)).total_seconds()):
            while True:
                await socket.receive_text()
    except TimeoutError:
        await socket.close(code=1008)
    except WebSocketDisconnect:
        pass
    finally:
        manager.clients.pop(socket, None)
