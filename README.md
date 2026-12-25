# CO-RAG

[Итоговый отчёт по лабораторным работам № 0–5 (DOCX)](reports/Кравченко_Иван_Антонович_Отчет_ТСП.docx)

## Полный стек ЛР5

Для запуска нужны Docker Desktop с WSL2-бэкендом, интеграция дистрибутива Ubuntu, Windows-драйвер NVIDIA и доступ к реестрам образов, PyTorch, Hugging Face и Ollama. В проекте используется RTX 3060 Ti с 8 ГБ VRAM. Учитывайте место на **Windows-диске с виртуальным диском Docker Desktop**: одни веса и образы занимают десятки гигабайт, во время сборки дополнительно растёт кэш. В контрольной сборке Docker показал размер OCR-образа 12,9 ГБ, RAG — 1,39 ГБ. К ним добавляются веса в томах и место для временной распаковки. Проверка GPU из WSL:

```bash
docker run --rm --gpus all nvidia/cuda:12.4.1-base-ubuntu22.04 nvidia-smi
```

Из корня репозитория скопируйте настройки, замените пароли и секрет JWT в локальном файле, затем запустите стек:

```bash
cp .env.example .env
docker compose up --build -d
docker compose ps -a
```

Значения пользователя и пароля в `CONTAINER_DATABASE_URL` и `CONTAINER_AMQP_URL` должны совпадать с учётными данными соответствующего сервиса. Спецсимволы в URL задаются в percent-encoding. Compose читает локальный `.env` и передаёт каждому процессу нужные ему поля. Если dev и полный стек используют разные пароли брокера, в полном стеке задайте `CONTAINER_RABBITMQ_PASSWORD` и согласуйте его с `CONTAINER_AMQP_URL`. При повторном подключении тома `rabbitdata` нужен пароль, с которым пользователь был создан. Начальная учётная запись — `admin@corag.local`, пароль берётся из `SEED_ADMIN_PASSWORD` при первом создании.

| Адрес по умолчанию | Что открыть |
| --- | --- |
| http://localhost/ | Стартовая страница Nginx |
| http://localhost/api/docs | Swagger UI с рабочим префиксом API |
| http://localhost/api/health | Состояние API и БД |
| ws://localhost/ws | Уведомления с JWT через существующий консольный клиент |

Порт задаёт `NGINX_PORT`. При его изменении обновите `API_BASE_URL` и `WS_URL` для клиента. На старте `migrate` доводит схему до Alembic head и создаёт администратора. `llm-init` проверяет наличие модели и при необходимости скачивает её в Ollama. Оба контейнера завершаются с кодом 0. RAG открывает gRPC после загрузки и прогрева Jina на CPU. Первый запуск OCR отдельно скачивает DeepSeek-OCR. Долгоживущие контейнеры должны перейти в healthy.

```mermaid
flowchart LR
    client[Браузер / WS-клиент] --> nginx
    nginx --> api
    nginx --> notification
    api --> postgres
    api --> rabbitmq
    api --> rag
    rabbitmq --> notification
    rabbitmq --> worker[ocr-worker]
    worker --> postgres
    worker --> rag
    worker --> llm
    rag --> postgres
    rag --> llm
```

В сети `frontend` Nginx обращается к API и Notification. В сети `backend` сервисы используют имена Compose. Внешние порты PostgreSQL, RabbitMQ, gRPC и Ollama требуются только при запуске из раздела ЛР4. Том `pgdata` хранит базу, `rabbitdata` — очереди, `scans` — PDF, `models` — общий кэш Hugging Face, `ollama` — LLM. Команда `docker compose down` сохраняет эти тома.

### Сквозная проверка

Для демонстрации нужны Bash, curl, jq, uv и PDF с известным ответом. Скан для следующего примера готовится по инструкции ЛР4 ниже. В первом терминале запустите клиент и введите пароль администратора. Во втором запустите демо:

```bash
uv run --package ws-client ws-client --email admin@corag.local
```

```bash
bash scripts/demo_lr5.sh data/samples/scan_ru.pdf 'Какова предельная энергетическая эффективность для фундаментального гауссова пучка?'
```

Демо создаёт отдельный выпуск, ждёт индексации, проверяет ссылку в ответе RAG и **перезапускает весь стек** через down/up. После перезапуска оно снова читает первую страницу и задаёт вопрос по тому же выпуску. В первом терминале видны события прогресса и завершения. Для диагностики откройте `docker compose logs -f api rag ocr-worker notification`.

### Что проверить на GPU в WSL2

1. Сверьте название карты в контрольном контейнере NVIDIA и в рабочем OCR-контейнере: `docker compose exec ocr-worker python -c "import torch; print(torch.version.cuda, torch.cuda.get_device_name(0))"`.
2. Проверьте сборку RAG: `docker compose exec rag python -c "import torch; print(torch.__version__, torch.version.cuda)"`. Ожидаются CPU-сборка и `None`.
3. После первого содержательного ответа посмотрите `docker compose exec llm ollama ps`. Во время OCR наблюдайте за `nvidia-smi` и логом воркера. Воркер выгружает LLM перед DeepSeek-OCR и освобождает память при `OCR_UNLOAD_AFTER_JOB=true`. Для 8 ГБ по умолчанию выбраны `tiny` и `eager`. Вопрос по новому скану задавайте после события `issue.indexed`.
4. Откройте ссылку на страницу из ответа через Swagger, сравните текст с PDF и сохраните скриншоты Docker Desktop и GPU для отчёта.

## Запуск ЛР4

Из корня workspace установите зависимости через `uv sync`. Перенесите настройки ЛР4 из [.env.example](.env.example) в локальный `.env`. Имя и пароль RabbitMQ в `AMQP_URL` должны соответствовать `RABBITMQ_USER` и `RABBITMQ_PASSWORD`. API и воркер используют один каталог `SCANS_DIR`. Базе нужна схема ЛР1 и пользователи из сида. Для первого запуска Ollama скачайте модель из `LLM_MODEL`.

```bash
docker compose -f docker-compose.dev.yml up -d
uv run --package corag-rag python -m corag_rag.server
uv run --package corag-api uvicorn corag_api.main:create_app --factory --host 0.0.0.0 --port 8000
uv run --package corag-notify uvicorn corag_notify.app:app --host 0.0.0.0 --port 8001
uv run --package corag-ocr python -m corag_ocr.main
uv run --package ws-client ws-client --email admin@corag.local
```

Каждая команда сервиса выполняется в отдельном терминале. Второй WS-клиент под `researcher@corag.local` покажет общий результат индексации. В dev-конфигурации Nginx обращается к процессам на хосте через `host.docker.internal`. RabbitMQ Management слушает порт 15672. Консольный клиент спрашивает пароль без эха.

Демо принимает путь к PDF и вопрос, ответ на который есть на его страницах. Пример для первых трёх страниц статьи Егорова и Рыбась из выпуска 48(1). Файл в `data/samples` подготавливается локально. [Исходный PDF статьи](https://www.computeroptics.ru/KO/PDF/KO48-1/480102.pdf)

```bash
mkdir -p data/samples
curl -fLsS https://www.computeroptics.ru/KO/PDF/KO48-1/480102.pdf -o data/samples/article.pdf
uv run python - <<'PYTHON'
import pymupdf

with pymupdf.open("data/samples/article.pdf") as article, pymupdf.open() as scan:
    for number in range(3):
        page = article[number]
        image = page.get_pixmap(dpi=180).tobytes("jpeg")
        target = scan.new_page(width=page.rect.width, height=page.rect.height)
        target.insert_image(target.rect, stream=image)
    scan.save("data/samples/scan_ru.pdf")
PYTHON
bash scripts/demo_lr4.sh data/samples/scan_ru.pdf 'Какова предельная энергетическая эффективность для фундаментального гауссова пучка?'
```

### Видеопамять

Jina работает на CPU. Воркер выгружает модель Ollama, рендерит одну страницу и запускает DeepSeek-OCR в BF16. При первом запуске в кэш Hugging Face скачиваются веса. По умолчанию используются Tiny и eager attention. Для установленного отдельно совместимого flash-attn 2.7.3 можно выбрать `OCR_ATTENTION=flash_attention_2`. На RTX 3060 Ti на одном и том же трёхстраничном скане Tiny занял до 6702 МиБ по счётчику зарезервированной памяти PyTorch. Small занял до 6704 МиБ и лучше распознал кириллический заголовок. Для демонстрации этого выпуска можно выставить `OCR_MODE=small`. Фамилию соавтора оба режима распознали с ошибкой. Параллельный запрос к LLM может снова занять GPU во время OCR. Дождитесь события `issue.indexed` перед отправкой вопроса. [Model card](https://huggingface.co/deepseek-ai/DeepSeek-OCR#usage)

### Восстановление

После остановки воркера RabbitMQ возвращает неподтверждённое задание в очередь. PostgreSQL хранит номер последней обработанной страницы в `ocr_jobs.pages_done`. После перезапуска воркер продолжает распознавание со следующей страницы.
