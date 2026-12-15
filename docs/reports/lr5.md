# Отчёт по лабораторной работе №5 «Контейнеризация и развёртывание распределённой системы»

**Дисциплина** — Технологии сетевого программирования
**Выполнил** — Кравченко Иван Антонович, группа 6402-010302D
**Проверил** — Кашапов Артем Ильясович
**Дата прогона** — 11.12.2026
**Репозиторий** — [CO-RAG](https://github.com/AStrateg2509/rag_optics), ветка lr5-docker, [PR №5](https://github.com/AStrateg2509/rag_optics/pull/5).

## 1. Цель и задание

Развернуть компоненты CO-RAG в отдельных контейнерах одной командой, задать очередность старта, обеспечить сохранность БД и показать сквозное взаимодействие. Дополнительное задание — Nginx как единая точка входа и отдельная сеть frontend.

## 2. Краткие теоретические сведения

Из образа Docker создаёт контейнер с собственным записываемым слоем. Linux namespaces задают видимость процессов, файлов и сети. Ресурсы учитываются через cgroups. Docker Desktop использует ядро Linux через WSL2. Многоэтапная сборка разделяет инструменты подготовки пакетов и окружение процесса. Порядок копирования манифестов и исходников в Dockerfile определяет, какая часть сборки повторяется после изменения кода.

В Compose имя сервиса используется для DNS внутри его сетей. Публикация порта нужна для входа с хоста. Для базы и весов применены именованные тома, которые сохраняются при down/up. Условие service_healthy проверяет доступность сервиса, а service_completed_successfully — успешное завершение одноразового процесса. GPU-резервация даёт доступ к устройству. На одной карте объём памяти для двух приложений по-прежнему общий.

## 3. Ход выполнения

### 3.1. Что реализовано

Таблица 1 — Контейнеры, данные, зависимости и проверки готовности

| Сервис | Образ или target | Публикация / данные | Зависимости | Проверка |
| --- | --- | --- | --- | --- |
| postgres | pgvector/pgvector:pg16 | pgdata, init.sql | — | pg_isready по TCP |
| rabbitmq | rabbitmq:3-management | rabbitdata, rabbitmq.conf | — | check_port_connectivity |
| migrate | target migrate в Dockerfile API | ревизии включены в образ | postgres healthy | Alembic и сид, код 0 |
| llm | ollama/ollama:0.40.8 | ollama, GPU | — | ollama list |
| llm-init | тот же Ollama CLI | работает через llm | llm healthy | локальная модель или pull, код 0 |
| rag | Dockerfile RAG | models, torch CPU | migrate и llm-init успешно завершены | gRPC Health |
| api | Dockerfile API | scans | migrate завершён, rag и rabbitmq healthy | /health проверяет БД |
| ocr-worker | CUDA 12.4.1 | scans только для чтения, models, GPU | rag и rabbitmq healthy | подписчик ocr.jobs |
| notification | Dockerfile Notification | соединения WS в памяти | rabbitmq healthy | /health |
| nginx | nginx:stable-alpine | порт 80, конфиг и HTML только для чтения | api и notification healthy | /api/health через прокси |

### 3.2. Схема развёртывания

```mermaid
flowchart TB
  host[Windows / WSL2] -->|80| gateway[Nginx]
  subgraph frontend
    gateway --> api[API]
    gateway --> n[Notification]
  end
  subgraph backend
    api --> db[(postgres / pgdata)]
    api --> rabbit[(rabbitmq / rabbitdata)]
    n --> rabbit
    worker[ocr-worker] --> rabbit
    worker --> db
    api --> rag[rag / CPU]
    worker --> rag
    rag --> llm[llm / ollama]
    worker --> llm
    init[migrate] --> db
    pull[llm-init] --> llm
  end
  api --> scans[(scans)]
  worker --> scans
  worker --> models[(models)]
  rag --> models
  worker --> gpu[RTX 3060 Ti]
  llm --> gpu
```

Рисунок 1 — Сети, порты и тома полного стека.

### 3.3. Ключевые решения

API, Notification, RAG и OCR работают с UID 10001. Выбор индекса в uv фиксирует нужный вариант PyTorch ещё до сборки образа. Проверка имени CUDA-устройства выполняется уже внутри работающего окружения. При загрузке PDF владелец файла и путь монтирования согласованы у API и OCR. Настройки на хосте и в контейнере разделены, например в Compose URL базы содержит postgres, а dev-конфигурация использует опубликованный в Windows порт.

Начальная схема создаётся из ревизий Alembic, сид в режиме --admin-only регистрирует администратора только при первом запуске. Это сохраняет реальный поисковый индекс при повторном up. Клиент llm-init сначала запрашивает модель у сервера Ollama; отсутствующие веса загружает сам сервер в собственный том. Поэтому клиенту инициализации GPU и том с весами не нужны.

## 4. Демонстрация работы


Запуск с пустыми томами, вывод сокращён.

```text
$ docker compose up --build -d
Volume corag-lr5-check_rabbitdata Created
Volume corag-lr5-check_pgdata Created
Volume corag-lr5-check_scans Created
Volume corag-lr5-check_ollama Created
Volume corag-lr5-check_models Created
…
Container corag-lr5-check-nginx-1 Started
```

Состояния из docker compose ps -a при проверке (сервис, состояние, health, код).

```text
api	running	healthy	0
llm	running	healthy	0
llm-init	exited		0
migrate	exited		0
nginx	running	healthy	0
notification	running	healthy	0
ocr-worker	running	healthy	0
postgres	running	healthy	0
rabbitmq	running	healthy	0
rag	running	healthy	0
```

События WS-клиента во время демо.

```text
2026-12-11T04:21:15.764367Z ocr.queued {"job_id": 1, "issue_id": 1}
2026-12-11T04:21:15.880404Z ocr.started {"job_id": 1, "issue_id": 1, "pages_total": 3}
2026-12-11T04:31:22.905978Z ocr.progress job=1 [######              ] 1/3
2026-12-11T04:32:12.400441Z ocr.progress job=1 [#############       ] 2/3
2026-12-11T04:32:56.249043Z ocr.progress job=1 [####################] 3/3
2026-12-11T04:32:56.510668Z ocr.completed {"job_id": 1, "issue_id": 1, "duration_s": 700.634483}
2026-12-11T04:33:12.586323Z issue.indexed {"issue_id": 1, "year": 2027, "number": 1, "chunks_indexed": 11}
```

Сквозной прогон, вывод сокращён.

```text
$ bash scripts/demo_lr5.sh ../rag_optics/data/samples/scan_ru.pdf 'Какова предельная энергетическая эффективность для фундаментального гауссова пучка?'
issue=1 job=1
…
"answer": "Предельная энергетическая эффективность для фундаментального Гауссова пучка не может превышать 50 % [1].",
…
После перезапуска выпуск 1, распознанная страница и источники доступны.
```

В выпуске №1 распознаны три страницы, после индексации получено 11 фрагментов. В журнале PyTorch пик зарезервированной памяти достиг 6702 МиБ. В конфигурации Tiny распознавание с первой загрузкой весов заняло 700,6 с. Поэтому на защите используется прогретый стенд и запись холодного запуска.

```text
ocr-worker-1    | INFO:corag_ocr.engine:[ocr] пик CUDA 6702 MiB
ocr-worker-1    | INFO:corag_ocr.pipeline:[ocr] job=1 page=3/3 chars=4164
```

Размеры образов по docker images.

```text
corag-lr5-check-api 475MB
corag-lr5-check-migrate 475MB
corag-lr5-check-notification 265MB
corag-lr5-check-ocr-worker 12.9GB
corag-lr5-check-rag 1.39GB
```

При повторном запуске 16.12.2026 из основного каталога проекта все восемь сервисов прошли healthcheck. После входа администратора через Nginx клиент получил событие connected. Первая страница выпуска №1 содержала 4509 символов. Повторный Ask вернул тот же предел 50 % и четыре цитаты со страниц 1, 1, 2 и 3.

## 5. Тестирование

Отдельная тестовая БД PostgreSQL с pgvector, окружение workspace.

```text
$ uv run --no-sync pytest -q
…
158 passed, 3 deselected, 1 warning in 9.71s
$ uv run --no-sync ruff check .
All checks passed!
```

## 6. Выводы

Восемь сервисов достигли состояния healthy, обе задачи инициализации завершились успешно. Воркер распознал скан на RTX 3060 Ti, WS-клиент получил события, ответ RAG сослался на выпуск. После замены контейнеров страница и цитата из того же выпуска остались доступны.

## Приложение А. Образы

Листинг А.1 — services/api/Dockerfile.

```dockerfile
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
```

OCR использует Ubuntu с CUDA runtime, управляемый uv Python и отдельные wheels локальных пакетов. CUDA-зависимости установлены в конечный слой; при обычном запуске процесс работает с UID 10001.

## Приложение Б. Конфигурация

Листинг Б.1 — docker-compose.yml.

```yaml
name: ${LR5_PROJECT_NAME:-corag-lr5}

x-app: &app
  restart: unless-stopped
  networks: [backend]

x-db: &db
  DATABASE_URL: ${CONTAINER_DATABASE_URL:?}
  EMBED_DIM: ${EMBED_DIM:-1024}
  ECHO_SQL: ${ECHO_SQL:-false}

x-rpc: &rpc
  RAG_ADDR: rag:${RAG_GRPC_PORT:-50051}
  RAG_INDEX_TIMEOUT_S: ${RAG_INDEX_TIMEOUT_S:-1800}

x-llm: &llm
  LLM_BASE_URL: http://llm:11434/v1
  LLM_MODEL: ${LLM_MODEL:?}

x-gpu: &gpu
  resources:
    reservations:
      devices:
        - driver: nvidia
          count: all
          capabilities: [gpu]

services:
  postgres:
    <<: *app
    image: pgvector/pgvector:pg16
    environment:
      POSTGRES_USER: ${POSTGRES_USER:?}
      POSTGRES_DB: ${POSTGRES_DB:?}
      POSTGRES_PASSWORD: ${POSTGRES_PASSWORD:?}
    volumes:
      - pgdata:/var/lib/postgresql/data
      - ./deploy/postgres/init.sql:/docker-entrypoint-initdb.d/init.sql:ro
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -h 127.0.0.1 -U \"$$POSTGRES_USER\" -d \"$$POSTGRES_DB\""]
      interval: 5s
      timeout: 3s
      retries: 12

  rabbitmq:
    <<: *app
    hostname: rabbitmq
    image: rabbitmq:3-management
    environment:
      RABBITMQ_DEFAULT_USER: ${RABBITMQ_USER:?}
      RABBITMQ_DEFAULT_PASS: ${CONTAINER_RABBITMQ_PASSWORD:-${RABBITMQ_PASSWORD:?}}
    volumes:
      - rabbitdata:/var/lib/rabbitmq
      - ./deploy/rabbitmq/rabbitmq.conf:/etc/rabbitmq/rabbitmq.conf:ro
    healthcheck:
      test: ["CMD", "rabbitmq-diagnostics", "-q", "check_port_connectivity"]
      interval: 10s
      timeout: 8s
      retries: 12

  migrate:
    networks: [backend]
    restart: "no"
    build:
      context: .
      dockerfile: services/api/Dockerfile
      target: migrate
    environment:
      <<: *db
      SEED_ADMIN_PASSWORD: ${SEED_ADMIN_PASSWORD:?}
    depends_on:
      postgres: {condition: service_healthy}

  llm:
    <<: *app
    image: ollama/ollama:0.40.8
    environment:
      OLLAMA_KEEP_ALIVE: ${OLLAMA_KEEP_ALIVE:-30m}
      OLLAMA_CONTEXT_LENGTH: ${OLLAMA_CONTEXT_LENGTH:-8192}
    volumes: [ollama:/root/.ollama]
    deploy: *gpu
    healthcheck:
      test: ["CMD", "ollama", "list"]
      interval: 10s
      timeout: 5s
      retries: 12

  llm-init:
    image: ollama/ollama:0.40.8
    networks: [backend]
    restart: "no"
    environment:
      OLLAMA_HOST: http://llm:11434
      LLM_MODEL: ${LLM_MODEL:?}
    entrypoint: ["/bin/sh", "-ec"]
    command: ['ollama show "$$LLM_MODEL" >/dev/null 2>&1 || exec ollama pull "$$LLM_MODEL"']
    depends_on:
      llm: {condition: service_healthy}

  rag:
    <<: *app
    build: {context: ., dockerfile: services/rag/Dockerfile}
    environment:
      <<: [*db, *llm]
      RAG_GRPC_PORT: ${RAG_GRPC_PORT:-50051}
      LOG_LEVEL: ${LOG_LEVEL:-INFO}
      HF_HOME: /models/hf
      EMBED_DEVICE: cpu
      EMBED_MODEL: ${EMBED_MODEL:?}
      EMBED_BATCH: ${EMBED_BATCH:-32}
      CHUNK_TOKENS: ${CHUNK_TOKENS:-512}
      CHUNK_OVERLAP: ${CHUNK_OVERLAP:-64}
      CHUNK_MIN_TOKENS: ${CHUNK_MIN_TOKENS:-50}
      TOP_K: ${TOP_K:-5}
      TOP_K_MAX: ${TOP_K_MAX:-20}
      MIN_SCORE: ${MIN_SCORE:-0.35}
      SNIPPET_CHARS: ${SNIPPET_CHARS:-300}
      QUESTION_MAX_CHARS: ${QUESTION_MAX_CHARS:-2000}
      LLM_API_KEY: ${LLM_API_KEY:-ollama}
      LLM_TEMPERATURE: ${LLM_TEMPERATURE:-0.1}
      LLM_TIMEOUT_S: ${LLM_TIMEOUT_S:-90}
    volumes: [models:/models/hf]
    healthcheck:
      start_period: 30m
    depends_on:
      migrate: {condition: service_completed_successfully}
      llm-init: {condition: service_completed_successfully}

  api:
    <<: *app
    build: {context: ., dockerfile: services/api/Dockerfile, target: api}
    networks: [frontend, backend]
    environment:
      <<: [*db, *rpc]
      AMQP_URL: ${CONTAINER_AMQP_URL:?}
      SCANS_DIR: /data/scans
      API_ROOT_PATH: /api
      JWT_SECRET: ${JWT_SECRET:?}
      JWT_TTL_MIN: ${JWT_TTL_MIN:-30}
      MAX_SCAN_MB: ${MAX_SCAN_MB:-200}
      RAG_ASK_TIMEOUT_S: ${RAG_ASK_TIMEOUT_S:-120}
      RAG_SEARCH_TIMEOUT_S: ${RAG_SEARCH_TIMEOUT_S:-15}
      LOG_LEVEL: ${LOG_LEVEL:-INFO}
    volumes: [scans:/data/scans]
    depends_on:
      migrate: {condition: service_completed_successfully}
      rabbitmq: {condition: service_healthy}
      rag: {condition: service_healthy}

  ocr-worker:
    <<: *app
    build: {context: ., dockerfile: services/ocr_worker/Dockerfile}
    environment:
      <<: [*db, *rpc, *llm]
      AMQP_URL: ${CONTAINER_AMQP_URL:?}
      RABBITMQ_MANAGEMENT_URL: ${RABBITMQ_MANAGEMENT_URL:-http://rabbitmq:15672}
      SCANS_DIR: /data/scans
      HF_HOME: /models/hf
      OCR_MODEL: ${OCR_MODEL:?}
      OCR_DPI: ${OCR_DPI:-200}
      OCR_MODE: ${OCR_MODE:-tiny}
      OCR_ATTENTION: ${OCR_ATTENTION:-eager}
      OCR_UNLOAD_AFTER_JOB: ${OCR_UNLOAD_AFTER_JOB:-true}
    volumes: [scans:/data/scans:ro, models:/models/hf]
    deploy: *gpu
    depends_on:
      rabbitmq: {condition: service_healthy}
      rag: {condition: service_healthy}

  notification:
    <<: *app
    build: {context: ., dockerfile: services/notification/Dockerfile}
    networks: [frontend, backend]
    environment:
      AMQP_URL: ${CONTAINER_AMQP_URL:?}
      JWT_SECRET: ${JWT_SECRET:?}
      LOG_LEVEL: ${LOG_LEVEL:-INFO}
    depends_on:
      rabbitmq: {condition: service_healthy}

  nginx:
    image: nginx:stable-alpine
    restart: unless-stopped
    networks: [frontend]
    ports: ["${NGINX_PORT:-80}:80"]
    volumes:
      - ./deploy/nginx/nginx.compose.conf:/etc/nginx/nginx.conf:ro
      - ./deploy/nginx/static:/usr/share/nginx/html:ro
    healthcheck:
      test: ["CMD", "wget", "-q", "-O", "/dev/null", "http://127.0.0.1/api/health"]
      interval: 10s
      timeout: 5s
      retries: 6
    depends_on:
      api: {condition: service_healthy}
      notification: {condition: service_healthy}

networks:
  frontend:
  backend:

volumes:
  pgdata:
  rabbitdata:
  scans:
  models:
  ollama:
```

Листинг Б.2 — .env.example.

```dotenv
# Скопируйте в .env и поменяйте пароли. Файл .env в git не коммитится.

# --- PostgreSQL (docker-compose.dev.yml) ---
POSTGRES_USER=corag
POSTGRES_PASSWORD=corag
POSTGRES_DB=corag
# Порт на хосте, на который пробрасывается 5432 контейнера
POSTGRES_PORT=5432

# --- corag-db (DbSettings) ---
# Основная БД: сид, демо, миграции Alembic
DATABASE_URL=postgresql+asyncpg://corag:corag@localhost:5432/corag
# Тестовая БД (создаётся deploy/postgres/init.sql), её схему пересоздают тесты
TEST_DATABASE_URL=postgresql+asyncpg://corag:corag@localhost:5432/corag_test
# Печатать SQL-запросы SQLAlchemy в консоль
ECHO_SQL=false
# Размерность эмбеддингов Jina (колонка chunks.embedding VECTOR(EMBED_DIM))
EMBED_DIM=1024

# --- Сид (python -m corag_db.seed) ---
SEED_ADMIN_PASSWORD=admin12345
SEED_RESEARCHER_PASSWORD=researcher12345
# Каталог с JSON из scripts/import_text_layer.py (если файла для выпуска нет — встроенные тексты)
SEED_TEXT_LAYER_DIR=data/text_layer

# --- API Service (services/api, ApiSettings) ---
# Каталог PDF-сканов; scan_path выпуска хранится относительно него (общий том с OCR Worker в ЛР4–5)
SCANS_DIR=data/scans
# Максимальный размер скана, МБ (больше → 413; у Nginx client_max_body_size с запасом)
MAX_SCAN_MB=200
# Секрет подписи JWT (HS256), не короче 32 символов; общий с Notification Service (ЛР4).
# Сгенерировать: python -c "import secrets; print(secrets.token_hex(32))"
JWT_SECRET=change-me-0123456789abcdef0123456789abcdef
# Срок жизни access-токена, минуты
JWT_TTL_MIN=30
# Префикс API за reverse proxy: пусто при прямом доступе, /api — за Nginx (для /docs)
API_ROOT_PATH=
# Уровень логов API и RAG Service: DEBUG, INFO, WARNING
LOG_LEVEL=INFO
# Адрес RAG Service (gRPC) и deadline вызовов, секунды: Ask, Search, IndexIssue
RAG_ADDR=localhost:50051
RAG_ASK_TIMEOUT_S=120
RAG_SEARCH_TIMEOUT_S=15
RAG_INDEX_TIMEOUT_S=1800

# --- RAG Service (services/rag, RagSettings) ---
# Порт gRPC-сервера (слушает все интерфейсы)
RAG_GRPC_PORT=50051
# Модель эмбеддингов (размерность — EMBED_DIM выше) и устройство:
# cpu по умолчанию — видеопамять нужна Ollama и DeepSeek-OCR (политика GPU, CLAUDE.md)
EMBED_MODEL=jinaai/jina-embeddings-v3
EMBED_DEVICE=cpu
# Размер пачки при индексации
EMBED_BATCH=32
# Кэш весов Hugging Face (models/ в .gitignore); первый запуск скачивает ~1,1 ГБ
HF_HOME=models/hf
# Чанкинг, в токенах токенизатора модели: размер, перекрытие, минимум для хвоста страницы
CHUNK_TOKENS=512
CHUNK_OVERLAP=64
CHUNK_MIN_TOKENS=50
# Поиск: фрагментов по умолчанию и максимум
TOP_K=5
TOP_K_MAX=20
# Порог косинусного сходства: ниже — фрагмент нерелевантен; нет ни одного → found=false без LLM.
# Замер на сиде (jina-embeddings-v3): вопросы по архиву — лучший score 0.44–0.81,
# вне архива — 0.03–0.15, близкие по теме, но которых нет в архиве — 0.22–0.29
MIN_SCORE=0.35
# Длина фрагмента (snippet) в источниках ответа, символов
SNIPPET_CHARS=300

# --- LLM (OpenAI-совместимый API; Ollama из docker-compose.dev.yml) ---
LLM_BASE_URL=http://localhost:11434/v1
# Выбрана сравнением (scripts/compare_llm.py): qwen2.5:7b-instruct — 0,9 с на ответ, +5,0 ГБ VRAM;
# qwen3:8b точнее держится фрагментов, но в 4 раза медленнее и занимает почти всю видеопамять
LLM_MODEL=qwen2.5:7b-instruct
# Ollama ключ не проверяет; для облачного API — настоящий ключ
LLM_API_KEY=ollama
LLM_TEMPERATURE=0.1
# Таймаут ответа LLM, секунды (не больше остатка deadline Ask)
LLM_TIMEOUT_S=90

# --- Ollama (docker-compose.dev.yml) ---
OLLAMA_PORT=11434
# Сколько модель держится в видеопамяти после запроса
OLLAMA_KEEP_ALIVE=30m
# Контекст модели в токенах (промпт: TOP_K × CHUNK_TOKENS + инструкция)
OLLAMA_CONTEXT_LENGTH=8192

# --- Nginx (docker-compose.dev.yml) ---
# Порт на хосте: http://localhost:${NGINX_PORT}/ — статика, /api/ — API
NGINX_PORT=80

# RabbitMQ и адрес для процессов на хосте (спецсимволы пароля в URL кодируются)
RABBITMQ_USER=corag
RABBITMQ_PASSWORD=change-me
AMQP_URL=amqp://corag:change-me@localhost/
# OCR: режимы tiny, small, base, large, gundam
OCR_MODEL=deepseek-ai/DeepSeek-OCR
OCR_DPI=200
OCR_MODE=tiny
OCR_UNLOAD_AFTER_JOB=true
# eager работает без расширения flash-attn
OCR_ATTENTION=eager
# Адреса клиента через Nginx
API_BASE_URL=http://localhost/api
WS_URL=ws://localhost/ws

# Полный стек ЛР5. Отдельное имя изолирует его тома от dev-окружения.
LR5_PROJECT_NAME=corag-lr5
# При изменении учётных данных укажите их и здесь. Спецсимволы в URL кодируются.
CONTAINER_DATABASE_URL=postgresql+asyncpg://corag:corag@postgres:5432/corag
# Для отдельного пароля полного стека задайте его также в CONTAINER_AMQP_URL.
# CONTAINER_RABBITMQ_PASSWORD=
CONTAINER_AMQP_URL=amqp://corag:change-me@rabbitmq/
QUESTION_MAX_CHARS=2000
# Адрес управления брокером для проверки подписки OCR в сети Compose
RABBITMQ_MANAGEMENT_URL=http://rabbitmq:15672
```

Листинг Б.3 — .dockerignore.

```text
.git
.venv
.env
.env.*
**/__pycache__
*.pyc
.*_cache
data
models
docs
defense
plans
tests
postman
.postman
```

Листинг Б.4 — deploy/nginx/nginx.compose.conf.

```nginx
# Nginx — reverse proxy CO-RAG (доп. задание ЛР2).
#   /       — статика (deploy/nginx/static)
#   /api/   — API Service; префикс /api срезается: /api/issues → http://api/issues
#   /ws     — Notification Service (ЛР4)

worker_processes auto;

events {
    worker_connections 1024;
}

http {
    include       /etc/nginx/mime.types;
    default_type  application/octet-stream;
    sendfile      on;

    log_format main '$remote_addr "$request" $status $body_bytes_sent '
                    'upstream=$upstream_addr rt=$request_time';
    access_log /dev/stdout main;

    upstream api {
        server api:8000;
    }

    server {
        listen 80;
        server_name _;

        # Скан выпуска до 200 МБ (MAX_SCAN_MB) + накладные расходы multipart.
        # Без этой строки Nginx отвечает 413 уже на 1 МБ (значение по умолчанию)
        client_max_body_size 210m;

        location / {
            root  /usr/share/nginx/html;
            index index.html;
        }

        location /api/ {
            proxy_pass http://api/;
            proxy_http_version 1.1;
            proxy_set_header Host              $host;
            proxy_set_header X-Real-IP         $remote_addr;
            proxy_set_header X-Forwarded-For   $proxy_add_x_forwarded_for;
            proxy_set_header X-Forwarded-Proto $scheme;
            # Тело запроса передаётся API сразу, без буферизации на диске Nginx
            proxy_request_buffering off;
            proxy_read_timeout 300s;
        }

        # ЛР4: WebSocket Notification Service
        location = /ws {
            access_log off;
            proxy_pass http://notification:8001;
            proxy_http_version 1.1;
            proxy_set_header Upgrade    $http_upgrade;
            proxy_set_header Connection "upgrade";
            proxy_set_header Host       $host;
            proxy_read_timeout 3600s;
        }
    }
}
```

## TODO для автора

- [ ] Вставить скриншот Docker Desktop со стеком.
- [ ] Вставить скриншот nvidia-smi в контейнере.

![Стек Compose](img/lr5/compose.png)

![Карта NVIDIA в контейнере](img/lr5/gpu.png)
