import asyncio
import logging

import aio_pika
from pydantic import ValidationError

from corag_contracts.events import OcrJobMessage
from corag_contracts.rag_client import RagClient
from corag_contracts.topology import declare_topology
from corag_db.repositories import OcrJobRepository
from corag_db.session import dispose_engine, get_session
from corag_ocr.engine import DeepSeekOcrEngine
from corag_ocr.pipeline import JobFailed, Pipeline
from corag_ocr.settings import Settings

log = logging.getLogger(__name__)


async def main():
    cfg = Settings()
    async with (
        await aio_pika.connect_robust(cfg.AMQP_URL) as connection,
        RagClient(cfg.RAG_ADDR, index_timeout_s=cfg.RAG_INDEX_TIMEOUT_S) as rag,
    ):
        channel = await connection.channel(on_return_raises=True)
        await channel.set_qos(prefetch_count=1)
        topology = await declare_topology(channel)
        pipeline = Pipeline(cfg, get_session, DeepSeekOcrEngine(cfg), rag, topology.publish_event)
        try:
            async with topology.jobs.iterator(no_ack=False) as deliveries:
                async for delivery in deliveries:
                    try:
                        msg = OcrJobMessage.model_validate_json(delivery.body)
                        # Сериализация повторных доставок между воркерами до конца индексации.
                        async with get_session() as guard:
                            await OcrJobRepository(guard).lock_issue(msg.issue_id)
                            await pipeline.process(msg)
                    except (ValidationError, JobFailed):
                        log.exception("[ocr] задача отклонена")
                        await delivery.reject(requeue=False)
                    except Exception:
                        log.exception("[ocr] ошибка инфраструктуры при обработке")
                        await delivery.nack(requeue=not delivery.redelivered)
                    else:
                        await delivery.ack()
        finally:
            await dispose_engine()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(main())
