"""Единая топология и подтверждаемая отправка сообщений."""

from dataclasses import dataclass

from aio_pika import DeliveryMode, ExchangeType, Message
from aio_pika.abc import AbstractChannel, AbstractExchange, AbstractQueue
from pydantic import BaseModel


@dataclass
class Topology:
    ocr: AbstractExchange
    events: AbstractExchange
    jobs: AbstractQueue
    notifications: AbstractQueue

    async def publish_event(self, envelope):
        await publish(self.events, envelope.event, envelope)


async def publish(exchange, key: str, value: BaseModel):
    message = Message(
        value.model_dump_json().encode(),
        content_type="application/json",
        delivery_mode=DeliveryMode.PERSISTENT,
    )
    await exchange.publish(message, routing_key=key, mandatory=True, timeout=10)


async def declare_topology(channel: AbstractChannel) -> Topology:
    dead = await channel.declare_exchange("ocr.dlx", ExchangeType.DIRECT, durable=True)
    failed = await channel.declare_queue("ocr.jobs.dead", durable=True)
    await failed.bind(dead, "ocr.jobs.dead")
    ocr = await channel.declare_exchange("ocr", ExchangeType.DIRECT, durable=True)
    jobs = await channel.declare_queue(
        "ocr.jobs",
        durable=True,
        arguments={
            "x-dead-letter-exchange": "ocr.dlx",
            "x-dead-letter-routing-key": "ocr.jobs.dead",
        },
    )
    await jobs.bind(ocr, "ocr.jobs")
    events = await channel.declare_exchange("events", ExchangeType.TOPIC, durable=True)
    notifications = await channel.declare_queue("notifications", durable=True)
    for key in ("ocr.*", "issue.*"):
        await notifications.bind(events, key)
    return Topology(ocr, events, jobs, notifications)
