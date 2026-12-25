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
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --no-editable --package corag-notify --no-install-workspace
COPY packages/corag-contracts/ packages/corag-contracts/
COPY services/notification/ services/notification/
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --no-editable --package corag-notify

FROM base AS runtime
RUN groupadd --gid 10001 app && useradd --uid 10001 --gid app --create-home app
COPY --from=builder /app/.venv /app/.venv
USER app
HEALTHCHECK --interval=10s --timeout=8s --retries=6 CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8001/health', timeout=4)"
CMD ["uvicorn","corag_notify.app:app","--host","0.0.0.0","--port","8001"]
