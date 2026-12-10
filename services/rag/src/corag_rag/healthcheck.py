"""Готовность прогретого RAG-сервера для Docker."""

import grpc
from grpc_health.v1 import health_pb2, health_pb2_grpc

from corag_rag.settings import get_settings

if __name__ == "__main__":
    port = get_settings().RAG_GRPC_PORT
    with grpc.insecure_channel(f"127.0.0.1:{port}") as channel:
        response = health_pb2_grpc.HealthStub(channel).Check(
            health_pb2.HealthCheckRequest(service="corag.rag.v1.RagService"), timeout=4
        )
    raise SystemExit(response.status != health_pb2.HealthCheckResponse.SERVING)
