FROM ghcr.io/astral-sh/uv:0.12.24 AS uv
FROM nvidia/cuda:12.4.1-runtime-ubuntu22.04 AS base
WORKDIR /app
ENV UV_PYTHON_INSTALL_DIR=/opt/python PYTHONUNBUFFERED=1 PATH="/app/.venv/bin:$PATH"
RUN --mount=from=uv,source=/uv,target=/usr/local/bin/uv uv python install 3.12

FROM base AS manifests
COPY pyproject.toml uv.lock ./
COPY packages/corag-contracts/pyproject.toml packages/corag-contracts/pyproject.toml
COPY packages/corag-db/pyproject.toml packages/corag-db/pyproject.toml
COPY services/api/pyproject.toml services/api/pyproject.toml
COPY services/notification/pyproject.toml services/notification/pyproject.toml
COPY services/ocr_worker/pyproject.toml services/ocr_worker/pyproject.toml
COPY services/rag/pyproject.toml services/rag/pyproject.toml
COPY tools/ws_client/pyproject.toml tools/ws_client/pyproject.toml

FROM manifests AS builder
COPY packages/corag-contracts/ packages/corag-contracts/
COPY packages/corag-db/ packages/corag-db/
COPY services/ocr_worker/ services/ocr_worker/
RUN --mount=from=uv,source=/uv,target=/usr/local/bin/uv \
    --mount=type=cache,target=/root/.cache/uv \
    for package in corag-contracts corag-db corag-ocr; do uv build --wheel --package "$package" --out-dir /wheels || exit 1; done

FROM base AS runtime
# Слой зависимостей CUDA переиспользуется при изменении исходников воркера.
RUN --mount=from=uv,source=/uv,target=/usr/local/bin/uv \
    --mount=from=manifests,source=/app,target=/workspace \
    UV_PROJECT_ENVIRONMENT=/app/.venv uv sync --directory /workspace --frozen --no-dev \
    --no-cache --no-install-workspace --package corag-ocr --extra cu124
RUN --mount=from=uv,source=/uv,target=/usr/local/bin/uv \
    --mount=from=builder,source=/wheels,target=/wheels \
    uv pip install --python /app/.venv/bin/python --no-cache --no-deps /wheels/*.whl
RUN groupadd --gid 10001 app && useradd --uid 10001 --gid app --create-home app \
    && install -d -o app -g app /models/hf /data/scans
USER app
HEALTHCHECK --interval=10s --timeout=8s --retries=6 CMD python -m corag_ocr.healthcheck
CMD ["python","-m","corag_ocr.main"]
