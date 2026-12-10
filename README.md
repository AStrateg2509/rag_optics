# CO-RAG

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

Jina работает на CPU. Воркер выгружает модель Ollama, рендерит одну страницу и запускает DeepSeek-OCR в BF16. При первом запуске в кэш Hugging Face скачиваются веса. По умолчанию используются Tiny и eager attention. Для установленного отдельно совместимого flash-attn 2.7.3 можно выбрать `OCR_ATTENTION=flash_attention_2`. На RTX 3060 Ti на одном и том же трёхстраничном скане Tiny занял до 6702 МиБ по счётчику зарезервированной памяти PyTorch. Small занял до 6704 МиБ и лучше распознал кириллический заголовок. Для демонстрации этого выпуска можно выставить `OCR_MODE=small`. Фамилию соавтора оба режима распознали с ошибкой. Параллельный запрос к LLM может снова занять GPU во время OCR. На защите вопрос задаётся после `issue.indexed`. [Model card](https://huggingface.co/deepseek-ai/DeepSeek-OCR#usage)

### Восстановление

После остановки процесса RabbitMQ возвращает неподтверждённое задание в очередь. PostgreSQL хранит последний завершённый номер страницы в `ocr_jobs.pages_done`. Подробности проверки и ожидаемые состояния описаны в [сценарии защиты](defense/lr4.md).
