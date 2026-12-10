# Отчёт по лабораторной работе №4 «Асинхронный обмен сообщениями и уведомления в реальном времени»

**Дисциплина** — Технологии сетевого программирования  
**Выполнил** — Кравченко Иван Антонович, группа 6402-010302D  
**Проверил** — ____________________  
**Дата прогона** — 10.12.2026  
**Репозиторий** — [CO-RAG](https://github.com/AStrateg2509/rag_optics), ветка `lr4-rabbitmq-ws`, [PR №4](https://github.com/AStrateg2509/rag_optics/pull/4).

## 1. Цель и задание

Реализовать асинхронный обмен между API, исполнителем долгого задания и сервисом уведомлений. Показать получение сообщений отдельным консольным приложением. В дополнительные задания включены обработка отклонённых сообщений через DLX и проксирование WebSocket через Nginx.

## 2. Краткие теоретические сведения

В CO-RAG независимы два результата. Администратор сначала получает идентификатор созданной задачи. Через некоторое время воркер сохраняет распознанные страницы и RAG индексирует выпуск. Между созданием задачи и обработкой разрыв HTTP-соединения допустим. Брокер хранит сообщения в очереди и передаёт их подключённому потребителю.

Тип exchange определяет маршрутизацию. Для задания OCR применяется точный ключ direct exchange. Для событий topic exchange сопоставляет ключ с шаблоном привязки. Подтверждение публикатору и подтверждение от потребителя относятся к разным этапам обработки. Повторная доставка возможна, в частности, после внезапного завершения процесса. Обработчик должен восстанавливать позицию по данным, которые уже зафиксированы. [RabbitMQ](https://www.rabbitmq.com/docs/confirms)

WebSocket позволяет устанавливать длительное соединение и отправлять события клиенту сразу после их появления. HTTP Upgrade проходит через Nginx. Получатель определяется в сервисе Notification по аудитории конверта и роли из проверенного JWT. Консольный клиент восстанавливает соединение с задержкой между попытками. [RFC 6455](https://datatracker.ietf.org/doc/html/rfc6455)

## 3. Ход выполнения

### 3.1. Реализация

Таблица 1 — Участники обработки

| Процесс | Действие | Точка входа |
|---|---|---|
| API | Принять REST-запрос, сохранить задачу, опубликовать в AMQP | corag_api.main:create_app |
| OCR Worker | Распознать страницы, продолжить работу после падения, вызвать IndexIssue | corag_ocr.main |
| RAG | Разбить страницы на чанки, построить эмбеддинги и ответить на вопрос | corag_rag.server |
| Notification | Подписаться на notifications и разослать события | corag_notify.app:app |
| WS-клиент | Войти через REST и отображать события | ws-client |

Таблица 2 — События

| Событие | Отправитель | Аудитория | Момент |
|---|---|---|---|
| ocr.queued | API | admin | Брокер принял задание |
| ocr.started | Worker | admin | Установлено число страниц |
| ocr.progress | Worker | admin | Транзакция страницы завершена |
| ocr.completed | Worker | admin | Сохранены все страницы |
| ocr.failed | Worker | admin | Сохранена ошибка распознавания |
| issue.indexed | Worker | all | Индекс доступен в БД |

### 3.2. Схемы

```mermaid
flowchart LR
 API -->|ocr.jobs| OCR[ocr direct]
 OCR --> Jobs[ocr.jobs] --> Worker
 Jobs -->|reject| DLX[ocr.dlx] --> Dead[ocr.jobs.dead]
 API --> Events[events topic]
 Worker --> Events
 Events -->|ocr.* и issue.*| Q[notifications] --> Notify
 Notify -->|WebSocket через Nginx| Client
```

Рисунок 1 — Маршрутизация заданий и событий.

```mermaid
sequenceDiagram
 participant A as API
 participant B as RabbitMQ
 participant W as Worker
 participant D as PostgreSQL
 participant R as RAG
 participant N as Notification
 participant C as Клиент
 A->>D: Создать задачу, commit
 A->>B: ocr.jobs и ocr.queued
 B->>W: Задание
 loop Страницы
 W->>D: upsert страницы и прогресс, commit
 W->>B: ocr.progress
 B->>N: Конверт
 N->>C: Событие админу
 end
 W->>R: IndexIssue
 R->>D: Заменить чанки, indexed
 W->>B: issue.indexed и подтверждение задания
 B->>N: Конверт
 N->>C: Событие обеим ролям
```

Рисунок 2 — Обработка выпуска от постановки до рассылки.

### 3.3. Ключевые решения

Текст и счётчик фиксируются одной транзакцией на страницу. Отметка прогресса принадлежит задаче и позволяет повторно распознавать ранее обработанный выпуск. При повторной доставке воркер сверяет статус и идентификатор последней задачи. На время обработки он удерживает блокировку выпуска. Для индексации используется существующий асинхронный gRPC-клиент. Инференс и рендер выполняются в рабочем потоке. Токен клиента проверяется перед установкой WebSocket, access log Nginx для /ws отключён.

## 4. Демонстрация работы

Исходный материал — первые три страницы статьи «Спин-орбитальное взаимодействие в квазимонохроматических сингулярных пучках». Страницы преобразованы в растровый PDF. Сценарий подготовки и запуска дан в [README](../../README.md). [Оригинал статьи](https://www.computeroptics.ru/KO/PDF/KO48-1/480102.pdf)

Привязки живого брокера, сокращённый вывод:

```text
$ docker.exe exec corag-lr4-check rabbitmqctl list_bindings source_name destination_name routing_key
…
events  notifications  issue.*
events  notifications  ocr.*
ocr     ocr.jobs       ocr.jobs
ocr.dlx ocr.jobs.dead  ocr.jobs.dead
```

При первой проверке RabbitMQ был запущен через Windows CLI Docker Desktop из WSL. PostgreSQL, Ollama и Nginx использовали существующие контейнеры проекта. Во время репетиции брокер был поднят из dev-compose с томом данных и конфигурационным файлом ЛР4. Параметр проверен внутри контейнера.

```text
$ docker.exe exec corag-lr4-lab-rabbitmq-1 rabbitmq-diagnostics environment | rg consumer_timeout
      {consumer_timeout,7200000},
```

Вывод демо и API для трёх страниц:

```text
$ bash scripts/demo_lr4.sh data/samples/scan_ru.pdf 'Какова предельная энергетическая эффективность для фундаментального гауссова пучка?'
issue=35 job=42
{"status":"queued","pages_done":0,"pages_total":3,"error":null}
…
[api] ocr job_id=42 issue_id=35: queued, commit выполнен
[api] → ocr.jobs job=42
[api] → ocr.queued
```

Первый процесс Worker после commit страницы 1 принудительно завершён сигналом SIGKILL. В новом процессе первая зафиксированная страница имела номер 2. После обработки в таблице pages было три разных номера страниц для выпуска 35.

```text
INFO:corag_ocr.engine:[ocr] пик CUDA 6702 MiB
INFO:corag_ocr.pipeline:[ocr] job=42 page=1/3 chars=4509
…
INFO:corag_ocr.pipeline:[ocr] job=42 page=2/3 chars=4836
INFO:corag_ocr.pipeline:[ocr] job=42 page=3/3 chars=4164
```

Вывод клиента администратора, затем вывод клиента исследователя:

```text
connected "admin"
2026-12-10T14:00:38.800354Z ocr.queued {"job_id": 42, "issue_id": 35}
2026-12-10T14:05:30.536190Z ocr.started {"job_id": 42, "issue_id": 35, "pages_total": 3}
…
2026-12-10T14:06:28.823735Z ocr.progress job=42 [######              ] 1/3
2026-12-10T14:06:29.778673Z ocr.started {"job_id": 42, "issue_id": 35, "pages_total": 3}
2026-12-10T14:07:28.006806Z ocr.progress job=42 [#############       ] 2/3
2026-12-10T14:08:10.810170Z ocr.progress job=42 [####################] 3/3
2026-12-10T14:08:11.078857Z ocr.completed {"job_id": 42, "issue_id": 35, "duration_s": 160.547462}
2026-12-10T14:08:31.593532Z issue.indexed {"issue_id": 35, "year": 2027, "number": 18641, "chunks_indexed": 11}
```

```text
connected "researcher"
2026-12-10T14:08:31.593532Z issue.indexed {"issue_id": 35, "year": 2027, "number": 18641, "chunks_indexed": 11}
```

После индексации ответил локальный qwen2.5:7b-instruct. Первая ссылка указывает на страницу 1 нового выпуска. В исходной аннотации действительно указан предел 50 %. Число 2027 в уведомлении — год служебного выпуска в демонстрационной БД. Статья опубликована в 2024 году.

```text
"answer": "Предельная энергетическая эффективность для фундаментального Гауссова пучка не может превышать 50 %, как указано в фрагменте [1].",
"found": true,
…
      "issue_id": 35,
      "page_number": 1
```

Для проверки ошибки временно убран PDF отдельного демонстрационного выпуска. После получения события файл возвращён на место. При проверке DLX отдельно отправлено сообщение с неполным JSON-контрактом. В очереди отклонённых сообщений оказалось две записи.

```text
2026-12-10T14:08:31.632384Z ocr.failed {"job_id": 43, "page_number": null, "error": "no such file: '/home/dockhub/rag_optics/data/scans/2027-12749.pdf'"}
…
name             messages_ready  messages_unacknowledged
ocr.jobs         0               0
ocr.jobs.dead    2               0
notifications    0               0
```

Для сравнения Tiny и Small использовалась одна и та же первая страница. PyTorch зарезервировал до 6702 МиБ в Tiny и до 6704 МиБ в Small. Tiny сохранил числовой предел из аннотации, но исказил символы заголовка. Small правильно восстановил «Спин-орбитальное взаимодействие» и заголовок «Аннотация». Ошибка фамилии осталась в обоих режимах — «Рыбак» вместо «Рыбась». Числа относятся к пику `torch.cuda.max_memory_reserved()` конкретного процесса.

Во время репетиции с Small использовались обновлённые процессы и брокер из dev-compose. Задача 44 завершила OCR за 187,05 с. RAG создал 10 чанков. В ответе на тот же вопрос было три ссылки в выпуске 37, первая из них указывала на страницу 1. Сокращённый вывод сервиса Notification:

```text
INFO:corag_notify.manager:[notify] ← ocr.progress → 1 клиентов
INFO:corag_notify.manager:[notify] ← ocr.completed → 1 клиентов
INFO:corag_notify.manager:[notify] ← issue.indexed → 2 клиентов
```

## 5. Тестирование

Проверены обе стороны commit страницы, продолжение после ошибки индексации и перезапуск с новым job_id. В тестах Notification проверены аудитории, закрытие неисправного соединения, истёкший токен и получение события по открытому WebSocket. Отдельные тесты публикации проверяют ответ 503 при отказе брокера и сохранение принятой задачи при ошибке отправки уведомления.

```text
$ uv run pytest -q tests/notify tests/ocr tests/contracts
…
17 passed, 1 warning in 0.62s
$ uv run pytest -q
…
158 passed, 3 deselected, 1 warning in 7.10s
$ uv run pytest -q -m slow tests/rag
…
3 passed, 37 deselected in 15.29s
$ uv run ruff check .
All checks passed!
```

Предупреждение сообщает об устаревшем транспорте httpx в Starlette TestClient.

## 6. Выводы

Задания проходят от HTTP-запроса до настоящего OCR, индексации и ответа со ссылкой на страницу. После аварийной остановки три страницы сохранились без дублирования. Клиенты обеих ролей получили предназначенные им события через Nginx. Для мелкого кириллического текста важна сверка с исходным сканом. Прогресс распознавания и качество полученного текста оцениваются отдельно.

## Приложение А. Листинги ключевых модулей

Листинг А.1 — `packages/corag-contracts/src/corag_contracts/topology.py`

```python
    dead = await channel.declare_exchange("ocr.dlx", ExchangeType.DIRECT, durable=True)
    failed = await channel.declare_queue("ocr.jobs.dead", durable=True)
    await failed.bind(dead, "ocr.jobs.dead")
    ocr = await channel.declare_exchange("ocr", ExchangeType.DIRECT, durable=True)
    jobs = await channel.declare_queue(
        "ocr.jobs",
        durable=True,
        arguments={
            "x-dead-letter-exchange": "ocr.dlx",
            "x-dead-letter-routing-key": "ocr.jobs.dead",
        },
    )
    await jobs.bind(ocr, "ocr.jobs")
```

Листинг А.2 — `packages/corag-contracts/src/corag_contracts/events.py`

```python
class OcrProgress(Envelope):
    event: Literal["ocr.progress"] = "ocr.progress"
    data: Progress
```

Листинг А.3 — `services/api/src/corag_api/publishers.py`

```python
    async def publish_job(self, job: OcrJobMessage):
        async with asyncio.timeout(10):
            topology = await self.connect()
            await publish(topology.ocr, "ocr.jobs", job)
        log.info("[api] → ocr.jobs job=%d", job.job_id)

    async def publish_event(self, event: EventEnvelope):
        async with asyncio.timeout(10):
            topology = await self.connect()
            await topology.publish_event(event)
        log.info("[api] → %s", event.event)
```

Листинг А.4 — `services/ocr_worker/src/corag_ocr/pipeline.py`

```python
            for number in range(job.pages_done + 1, total + 1):
                async with self.ocr_step(job, number):
                    content = await asyncio.to_thread(self.engine.recognize, path, number)
                async with self.sessions() as session:
                    await PageRepository(session).upsert(
                        job.issue_id, number, content, self.settings.OCR_MODEL
                    )
                    await OcrJobRepository(session).inc_progress(job.id)
                log.info("[ocr] job=%s page=%s/%s chars=%s", job.id, number, total, len(content))
                await self.publish(
                    OcrProgress(data=Progress(job_id=job.id, pages_done=number, pages_total=total))
                )
```

Листинг А.5 — `services/ocr_worker/src/corag_ocr/engine.py`

```python
            with torch.inference_mode():
                result = self.model.infer(
                    self.tokenizer,
                    prompt=PROMPT,
                    image_file=str(png),
                    output_path=directory,
                    base_size=base,
                    image_size=image,
                    crop_mode=self.settings.OCR_MODE == "gundam",
                    eval_mode=True,
                )
```

Листинг А.6 — `services/notification/src/corag_notify/manager.py`

```python
        recipients = [
            socket
            for socket, claims in self.clients.items()
            if claims.expires_at > datetime.now(UTC)
            and (claims.role == "admin" or envelope.audience == "all")
        ]
```

Листинг А.7 — `tools/ws_client/src/ws_client/main.py`

```python
def format_event(event):
    name = event["event"]
    data = event.get("data", {})
    if name == "ocr.progress":
        done, total = data["pages_done"], data["pages_total"]
        progress = "#" * (20 * done // max(total, 1))
        detail = f"job={data['job_id']} [{progress:<20}] {done}/{total}"
    else:
        detail = json.dumps(data or event.get("role"), ensure_ascii=False)
    return f"{event.get('occurred_at', '')} {name} {detail}".strip()
```

## Приложение Б. Конфигурационные файлы

Листинг Б.1 — `deploy/rabbitmq/rabbitmq.conf`

```ini
consumer_timeout = 7200000
```

Листинг Б.2 — `docker-compose.dev.yml`

```yaml
  rabbitmq:
    hostname: rabbitmq
    image: rabbitmq:3-management
    environment:
      RABBITMQ_DEFAULT_USER: ${RABBITMQ_USER:?}
      RABBITMQ_DEFAULT_PASS: ${RABBITMQ_PASSWORD:?}
    ports:
      - "5672:5672"
      - "15672:15672"
    volumes:
      - rabbitdata:/var/lib/rabbitmq
      - ./deploy/rabbitmq/rabbitmq.conf:/etc/rabbitmq/rabbitmq.conf:ro
    healthcheck:
      test: ["CMD", "rabbitmq-diagnostics", "-q", "ping"]
      interval: 10s
      timeout: 5s
      retries: 10
```

Листинг Б.3 — `deploy/nginx/nginx.conf`

```nginx
        location = /ws {
            access_log off;
            proxy_pass http://host.docker.internal:8001;
            proxy_http_version 1.1;
            proxy_set_header Upgrade    $http_upgrade;
            proxy_set_header Connection "upgrade";
            proxy_set_header Host       $host;
            proxy_read_timeout 3600s;
        }
```

### TODO для автора перед сдачей

- [ ] Добавить скриншот очередей и сообщений RabbitMQ: ![Очереди](img/lr4/rabbitmq.png).
- [ ] Добавить скриншот терминалов с клиентами и логами: ![Сервисы](img/lr4/terminals.png).
- [ ] Добавить скриншот nvidia-smi во время инференса: ![Память GPU](img/lr4/gpu.png).
- [ ] Вписать ФИО преподавателя и дату сдачи.
