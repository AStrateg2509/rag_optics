# ЛР4 — шпаргалка

## Что показать

1. API фиксирует задачу в PostgreSQL. В RabbitMQ уходят задание для воркера и событие для администратора. При показе сопоставить job_id в ответе 202, строке терминала и сообщении клиента.
2. Direct exchange направляет ключ ocr.jobs в очередь исполнителя. Topic exchange по ocr.* и issue.* направляет события в notifications. У очередей разные потребители.
3. Publisher confirm относится к публикации, ручной ack — к завершению обработки. Пока задача работает на GPU, в интерфейсе брокера видна одна доставка Unacked.
4. Prefetch равен единице. Синхронный рендер и инференс вынесены в поток, поэтому во время обработки страницы цикл событий продолжает обслуживать AMQP.
5. PostgreSQL атомарно фиксирует текст и счётчик. После остановки процесса вторая доставка продолжает тот же job со страницы pages_done + 1. Сравнить номера страниц до и после перезапуска.
6. Ошибка распознавания меняет статус задачи и выпуска. Отрицательное подтверждение без requeue отправляет исходное сообщение в очередь ocr.jobs.dead. Ошибку и номер страницы видит администратор.
7. После индексации оба клиента получают issue.indexed. REST-ответ на контрольный вопрос должен ссылаться на страницу именно созданного выпуска.

## Команды и окна

Запуск инфраструктуры и четырёх сервисов — в [README](../README.md). Клиенты запускаются по очереди в двух терминалах с `uv run ws-client --email admin@corag.local` и `uv run ws-client --email researcher@corag.local`. Для каждого вводится свой пароль из сида. Очереди видны в RabbitMQ Management на http://localhost:15672 и в выводе `rabbitmqctl list_queues name messages_ready messages_unacknowledged` внутри контейнера брокера.

```bash
bash scripts/demo_lr4.sh data/samples/scan_ru.pdf 'Какова предельная энергетическая эффективность для фундаментального гауссова пучка?'
uv run pytest -q tests/ocr tests/notify tests/contracts
uv run ruff check .
```

## Где в коде

| Понятие | Файл | Функция или класс |
|---|---|---|
| Маршрут и DLX | packages/corag-contracts/src/corag_contracts/topology.py | declare_topology |
| Постановка | services/api/src/corag_api/services/ocr_service.py | OcrService.start |
| Отправка | services/api/src/corag_api/publishers.py | AmqpPublisher |
| Страница и транзакция | services/ocr_worker/src/corag_ocr/pipeline.py | Pipeline.recognize |
| GPU и Ollama | services/ocr_worker/src/corag_ocr/engine.py | DeepSeekOcrEngine, unload_ollama |
| Роль клиента | services/notification/src/corag_notify/manager.py | ConnectionManager.send |
| Вход и вывод | tools/ws_client/src/ws_client/main.py | run, format_event |

## Частые ошибки

- Клиент перестал получать события. Проверить срок действия токена, роль и наличие соединения через прокси. Терминал исследователя обычно молчит до конца индексации.
- После долгой страницы оборвался канал. Различить heartbeat и consumer_timeout, затем проверить журнал брокера и факт повторной доставки.
- Ошибка CUDA. Перед повторным запуском проверить выгрузку Ollama, устройство Jina, доступную память и режим OCR.
- Работа числится done, вопрос пока не находит страницу. Проверить отдельный этап IndexIssue и статус indexed у выпуска.
