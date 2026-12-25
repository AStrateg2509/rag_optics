FROM python:3.12-slim-bookworm AS base
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PATH="/app/.venv/bin:$PATH"

FROM base AS builder
COPY --from=ghcr.io/astral-sh/uv:0.12.24 /uv /usr/local/bin/uv
COPY pyproject.toml uv.lock ./
COPY packages/corag-contracts/pyproject.toml packages/corag-contracts/pyproject.toml
COPY packages/corag-db/pyproject.toml packages/corag-db/pyproject.toml
COPY services/api/pyproject.toml services/api/pyproject.toml
COPY services/notification/pyproject.toml services/notification/pyproject.toml
COPY services/ocr_worker/pyproject.toml services/ocr_worker/pyproject.toml
COPY services/rag/pyproject.toml services/rag/pyproject.toml
COPY tools/ws_client/pyproject.toml tools/ws_client/pyproject.toml
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --no-editable --package corag-api --no-install-workspace
COPY packages/corag-contracts/ packages/corag-contracts/
COPY packages/corag-db/ packages/corag-db/
COPY services/api/ services/api/
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --no-editable --package corag-api

FROM base AS runtime
RUN groupadd --gid 10001 app && useradd --uid 10001 --gid app --create-home app
RUN install -d -o app -g app /data/scans
COPY --from=builder /app/.venv /app/.venv
USER app

FROM runtime AS migrate
COPY packages/corag-db/alembic.ini ./alembic.ini
COPY packages/corag-db/alembic/ ./alembic/
CMD ["sh","-ec","alembic upgrade head && exec python -m corag_db.seed --admin-only"]

FROM runtime AS api
HEALTHCHECK --interval=10s --timeout=8s --retries=6 CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4)"
CMD ["gunicorn","--bind","0.0.0.0:8000","--timeout","180","--worker-class","uvicorn_worker.UvicornWorker","corag_api.main:create_app()"]
