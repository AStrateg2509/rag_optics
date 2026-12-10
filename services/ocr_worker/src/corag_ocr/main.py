"""AMQP-потребитель заданий OCR."""

import asyncio
import logging

import aio_pika
from aio_pika.exceptions import AMQPException, ChannelInvalidStateError
from pydantic import ValidationError
from sqlalchemy.exc import OperationalError

from corag_contracts.events import OcrJobMessage
from corag_contracts.rag_client import RagClient
from corag_contracts.topology import declare_topology
from corag_db.repositories import IssueRepository
from corag_db.session import dispose_engine, get_session
from corag_ocr.engine import DeepSeekOcrEngine
from corag_ocr.pipeline import JobFailed, Pipeline
from corag_ocr.settings import Settings

log = logging.getLogger(__name__)


async def handle(delivery, pipeline):
    try:
        msg = OcrJobMessage.model_validate_json(delivery.body)
        # Блокировка действует между процессами, включая повторную доставку.
        async with get_session() as guard:
            await IssueRepository(guard).lock_issue(msg.issue_id)
            await pipeline.process(msg)
    except (ValidationError, JobFailed):
        log.exception("[ocr] задача отклонена")
        await delivery.reject(requeue=False)
    except (OperationalError, OSError, AMQPException, ChannelInvalidStateError):
        # При потере соединения канал освобождает неподтверждённую доставку сам.
        # Пересоздаём подписку, в том числе если старый delivery tag уже недействителен.
        raise
    except Exception:
        log.exception("[ocr] ошибка обработки, повторная доставка=%s", delivery.redelivered)
        await delivery.nack(requeue=not delivery.redelivered)
    else:
        await delivery.ack()


async def consume(cfg, engine, rag):
    async with await aio_pika.connect_robust(cfg.AMQP_URL) as connection:
        channel = await connection.channel(on_return_raises=True)
        await channel.set_qos(prefetch_count=1)
        topology = await declare_topology(channel)
        pipeline = Pipeline(cfg, get_session, engine, rag, topology.publish_event)
        async with topology.jobs.iterator(no_ack=False) as deliveries:
            async for delivery in deliveries:
                await handle(delivery, pipeline)


async def main():
    cfg = Settings()
    engine = DeepSeekOcrEngine(cfg)
    try:
        async with RagClient(cfg.RAG_ADDR, index_timeout_s=cfg.RAG_INDEX_TIMEOUT_S) as rag:
            while True:
                try:
                    await consume(cfg, engine, rag)
                except (OperationalError, OSError, AMQPException, ChannelInvalidStateError):
                    log.exception("[ocr] соединение потеряно, переподключение через 5 с")
                await asyncio.sleep(5)
    finally:
        await dispose_engine()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(main())
