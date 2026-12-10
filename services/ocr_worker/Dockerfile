FROM nvidia/cuda:12.4.1-runtime-ubuntu22.04 AS base
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PATH="/app/.venv/bin:$PATH"

FROM base AS builder
COPY --from=ghcr.io/astral-sh/uv:0.12.24 /uv /usr/local/bin/uv
ENV UV_PYTHON_INSTALL_DIR=/opt/python
RUN uv python install 3.12
COPY pyproject.toml uv.lock ./
COPY packages/corag-contracts/pyproject.toml packages/corag-contracts/pyproject.toml
COPY packages/corag-db/pyproject.toml packages/corag-db/pyproject.toml
COPY services/api/pyproject.toml services/api/pyproject.toml
COPY services/notification/pyproject.toml services/notification/pyproject.toml
COPY services/ocr_worker/pyproject.toml services/ocr_worker/pyproject.toml
COPY services/rag/pyproject.toml services/rag/pyproject.toml
COPY tools/ws_client/pyproject.toml tools/ws_client/pyproject.toml
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --no-editable --package corag-ocr --extra cu124 --no-install-workspace
COPY packages/corag-contracts/ packages/corag-contracts/
COPY packages/corag-db/ packages/corag-db/
COPY services/ocr_worker/ services/ocr_worker/
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --no-editable --package corag-ocr --extra cu124

FROM base AS runtime
COPY --from=builder /opt/python /opt/python
RUN groupadd --gid 10001 app && useradd --uid 10001 --gid app --create-home app
RUN install -d -o app -g app /models/hf /data/scans
COPY --from=builder /app/.venv /app/.venv
USER app
HEALTHCHECK --interval=10s --timeout=8s --retries=6 CMD python -m corag_ocr.healthcheck
CMD ["python","-m","corag_ocr.main"]
