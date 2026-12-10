"""Подтверждаемая публикация OCR-задач и событий из API."""

import asyncio
import logging
from typing import Protocol

import aio_pika

from corag_contracts.events import EventEnvelope, OcrJobMessage
from corag_contracts.topology import declare_topology, publish

log = logging.getLogger("corag_api")


class JobPublisher(Protocol):
    async def publish_job(self, job: OcrJobMessage) -> None: ...
    async def publish_event(self, event: EventEnvelope) -> None: ...


class AmqpPublisher:
    def __init__(self, url):
        self.url = url
        self.connection = None
        self.topology = None
        self.lock = asyncio.Lock()

    async def connect(self):
        async with self.lock:
            if self.topology is None:
                self.connection = await aio_pika.connect_robust(self.url, timeout=5)
                try:
                    channel = await self.connection.channel(on_return_raises=True)
                    self.topology = await declare_topology(channel)
                except BaseException:
                    await self.connection.close()
                    raise
            return self.topology

    async def publish_job(self, job: OcrJobMessage):
        async with asyncio.timeout(10):
            topology = await self.connect()
            await publish(topology.ocr, "ocr.jobs", job)
        log.info("[api] → ocr.jobs job=%d", job.job_id)

    async def publish_event(self, event: EventEnvelope):
        async with asyncio.timeout(10):
            topology = await self.connect()
            await topology.publish_event(event)
        log.info("[api] → %s", event.event)

    async def close(self):
        if self.connection:
            await self.connection.close()
