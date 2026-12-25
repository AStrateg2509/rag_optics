"""Проверка регистрации потребителя очереди OCR через RabbitMQ Management."""

from urllib.parse import quote, unquote

import httpx
from pydantic import AmqpDsn
from pydantic_settings import BaseSettings


class ProbeSettings(BaseSettings):
    AMQP_URL: AmqpDsn
    RABBITMQ_MANAGEMENT_URL: str


if __name__ == "__main__":
    settings = ProbeSettings()
    broker = settings.AMQP_URL
    vhost = quote(unquote((broker.path or "/")[1:]) or "/", safe="")
    response = httpx.get(
        f"{settings.RABBITMQ_MANAGEMENT_URL}/api/queues/{vhost}/ocr.jobs",
        auth=(unquote(broker.username or ""), unquote(broker.password or "")),
        timeout=4,
    )
    response.raise_for_status()
    raise SystemExit(response.json()["consumers"] < 1)
