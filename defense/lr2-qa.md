# ЛР2 — ответы на вопросы преподавателя (дополнительно к разделу 3 `defense/lr2.md`)

Вопросы с защит ЛР2. По каждому: **Сказать** (своими словами, на примере CO-RAG) → **Показать** (файл → функция или команда).
Выводы — из прогонов 2026-11-06: API на `localhost:8000`, Nginx на `localhost:80`, БД с сидом.
Код — ветка `lr2-rest-api`. Если API запущен из ветки ЛР3, в `/docs` будут ещё `/rag/*`, `POST /issues/{id}/reindex` и версия 0.3.0. Это следующая лаба, код аутентификации тот же.

| № | Вопрос | Главное, что показать |
| --- | --- | --- |
| 1 | Показать Postman-коллекцию и позапускать | `docs/postman/co-rag.postman_collection.json`, Run collection |
| 2 | Зачем secret key в JWT | `JWT_SECRET`, подмена payload → 401 |
| 3 | Как работает JWT, что в нём, что делает сервер | `corag_contracts/auth.py`, `get_current_user` |
| 4 | Показать эндпоинты | `/docs`, таблица |
| 5 | Dependency injection, где у нас | `deps.py`, `Depends` |
| 6 | Gunicorn, отличие от Uvicorn | лог Gunicorn: мастер + 2 воркера |
| 7 | WSGI и ASGI | сигнатуры приложений |
| 8 | Что такое REST API | эндпоинты CO-RAG |
| 9 | Запустить API вне Docker | `uv run … gunicorn` в WSL |
| 10 | Есть ли Nginx, конфиг | `deploy/nginx/nginx.conf` |
| 11 | Зачем Gunicorn вместе с Uvicorn | `-k uvicorn_worker.UvicornWorker -w 2` |
| 12 | Роутеры FastAPI — что за класс | `APIRouter`, `routers/articles.py` |
| 13 | Где JWT, как формируется, из чего состоит | `AuthService.login` → `create_access_token` |
| 14 | Запросы через curl, в том числе с Bearer | команды ниже |
| 15 | Почему не uWSGI | WSGI против ASGI |
| 16 | «Автобус» с технической точки зрения | система и шина (bus) |
| 17 | Access-токен и JWT — разница | роль токена и формат токена |
| 18 | Где в запросе JWT и весь его путь при входе | диаграмма последовательности |

---

## 1. Покажите Postman-коллекцию и позапускайте

**Показать:**

1. Postman → **Import** → `docs/postman/co-rag.postman_collection.json`. Коллекция «CO-RAG API (ЛР2)» содержит 23 запроса в четырёх папках:
   - **Auth**: регистрация исследователя; повторная регистрация → 409; вход исследователя → JWT; текущий пользователь; без токена → 401; исследователь создаёт выпуск → 403; вход администратора; пользователи (admin);
   - **Issues**: каталог выпусков за год; создать выпуск; загрузить PDF-скан; карточка выпуска; текст страницы;
   - **Articles**: найти автора; создать статью; диапазон вне выпуска → 422; фильтр по автору и ключевому слову; карточка; изменить; удалить;
   - **OCR**: запустить OCR → 202; повторный запуск → 409; статус задачи.
2. Вкладка коллекции **Variables**: `base_url = http://localhost:8000`. Можно и `http://localhost/api`, тогда запросы пойдут через Nginx.
3. В запросе «Загрузить PDF-скан» (Body → form-data, поле `file`) выбрать `data/demo/scan.pdf`.
4. **Run collection** → Run. Каждый запрос проверяет код ответа во вкладке Tests.

**Сказать.**

- У коллекции авторизация **Bearer Token** со значением `{{token}}`. Её наследуют все запросы, кроме тех, где задано своё значение. Admin-запросы используют `{{admin_token}}`.
- Токен никто не копирует руками. Скрипт во вкладке Tests запроса входа сохраняет его в переменную:

```javascript
pm.test("HTTP 200", () => pm.response.to.have.status(200));
pm.collectionVariables.set("token", pm.response.json().access_token);
```

- Так же сохраняются `issue_id`, `author_id`, `article_id` и `job_id`, поэтому следующие запросы работают с только что созданными объектами.
- Коллекцию можно гонять повторно. Pre-request-скрипты генерируют новые e-mail (`postman.${Date.now()}@example.com`) и номер выпуска, а созданная статья в конце удаляется.

## 2. Зачем нужен secret key в JWT?

**Сказать.**

- Подпись HS256 — это HMAC-SHA256 от строки `header.payload`, вычисленный с секретным ключом `JWT_SECRET`.
- Секрет знает только сервер. Поэтому выпустить токен или изменить в нём хоть один символ может только сервер.
- Payload **не шифруется**: его прочитает кто угодно (base64url). Секрет защищает не содержимое, а **подлинность**.
- Без секрета (или со слабым секретом) любой клиент выписал бы себе токен с `"role": "admin"`.
- Где лежит секрет:
  - в `.env` (в git не коммитится);
  - в `ApiSettings.JWT_SECRET` с `Field(min_length=32)` — короткий секрет API не примет при старте;
  - в ЛР4 тот же секрет нужен Notification Service, чтобы проверять токены у WebSocket-клиентов.
- Утечка секрета означает, что все токены можно подделать. Тогда секрет меняют, и все выданные токены перестают проходить проверку.
- Сгенерировать секрет: `python -c "import secrets; print(secrets.token_hex(32))"` (подсказка в `.env.example`).

**Показать** — меняем в payload `researcher` на `admin` и оставляем старую подпись:

```text
401 {"detail":"недействительный токен: Signature verification failed"}
```

## 3. Как работает JWT, что в нём, что делает сервер, когда приходит токен?

**Сказать.** JWT (RFC 7519) — это три части base64url через точку: `header.payload.signature`.

- **header** — алгоритм и тип: `{"alg":"HS256","typ":"JWT"}`;
- **payload** (claims) — `{"sub":"2","role":"researcher","iat":1793955147,"exp":1793956947}`:
  - `sub` — id пользователя;
  - `role` — роль;
  - `iat` — время выдачи;
  - `exp` — время истечения, через 30 мин (`JWT_TTL_MIN`);
- **signature** — `HMAC-SHA256(header + "." + payload, JWT_SECRET)`.

Что делает сервер, когда приходит запрос с `Authorization: Bearer <JWT>`:

1. `oauth2_scheme` (`OAuth2PasswordBearer`) достаёт токен из заголовка.
2. `decode_token` (`packages/corag-contracts/src/corag_contracts/auth.py`):
   - пересчитывает подпись секретом и сравнивает с присланной;
   - принимает только `HS256`, токен с `alg=none` отклоняется;
   - проверяет, что `exp` не прошёл и что все claims на месте.
3. `get_current_user` (`services/api/src/corag_api/auth/dependencies.py`):
   - по `sub` загружает пользователя **из БД**: его нет → 401;
   - `is_active=false` → 403.
4. `require_role` сравнивает роль из БД с нужной. Не хватает прав → 403.
5. Только после этого выполняется обработчик.

Роль берётся из БД, а не из токена. Поэтому блокировка и смена роли действуют сразу, не дожидаясь `exp`.

**Показать** `packages/corag-contracts/src/corag_contracts/auth.py`:

```python
def create_access_token(user_id: int, role: str, secret: str, ttl: timedelta) -> str:
    """Подписанный токен со сроком жизни ttl."""
    now = datetime.now(UTC)
    payload = {"sub": str(user_id), "role": role, "iat": now, "exp": now + ttl}
    return jwt.encode(payload, secret, algorithm=ALGORITHM)


def decode_token(token: str, secret: str) -> TokenClaims:
    try:
        payload = jwt.decode(
            token, secret, algorithms=[ALGORITHM], options={"require": REQUIRED_CLAIMS}
        )
        return TokenClaims(
            user_id=int(payload["sub"]),
            role=str(payload["role"]),
            issued_at=datetime.fromtimestamp(payload["iat"], UTC),
            expires_at=datetime.fromtimestamp(payload["exp"], UTC),
        )
    except (jwt.InvalidTokenError, ValueError, TypeError) as exc:
        raise InvalidToken(str(exc)) from exc
```

## 4. Покажите эндпоинты

**Показать:** браузер → `http://localhost:8000/docs` (Swagger UI). Документацию FastAPI генерирует из кода в формате OpenAPI 3.1. За Nginx (`http://localhost/api/docs`) схема загрузится, только если API запущен с `API_ROOT_PATH=/api`. При пустом значении страница откроется, но `/openapi.json` уйдёт мимо `/api` и получит 404 от Nginx. Поэтому на сдаче показываем `/docs` напрямую.

| Тег | Операции | Кто может |
| --- | --- | --- |
| auth | `POST /auth/register`, `POST /auth/login` | все |
| users | `GET /users/me`; `GET /users`, `PATCH /users/{id}` | вошедший; admin |
| issues | `GET /issues`, `GET /issues/{id}`, `GET /issues/{id}/pages/{n}`; `POST /issues`, `PATCH`, `DELETE /issues/{id}`, `POST /issues/{id}/scan` | researcher; admin |
| articles | `GET /articles` (фильтры `year`, `author`, `keyword`, `issue_id`), `GET /articles/{id}`; `POST`, `PATCH`, `DELETE` | researcher; admin |
| authors | `GET /authors`, `GET /authors/{id}`; `POST`, `PATCH`, `DELETE` | researcher; admin |
| keywords | `GET /keywords`; `POST`, `DELETE /keywords/{id}` | researcher; admin |
| ocr | `POST /issues/{id}/ocr` (202), `GET /ocr-jobs/{id}` | admin |
| service | `GET /health` | все |

Всего 28 операций: 27 по функционалу ТЗ и `/health`. Список из запущенного API:

```bash
curl -s localhost:8000/openapi.json | jq -r '.paths | to_entries[] | .key as $p | .value | to_entries[] | "\(.key|ascii_upcase) \($p) | \(.value.tags[0]) | \(.value.summary)"'
```

```text
POST /auth/register | auth | Регистрация (роль researcher)
POST /auth/login | auth | Вход: e-mail (username) и пароль → JWT
GET /users/me | users | Текущий пользователь
…
POST /issues/{issue_id}/ocr | ocr | Запустить OCR выпуска: задача ставится в очередь
GET /ocr-jobs/{job_id} | ocr | Статус задачи OCR
GET /health | service | Живость сервиса и доступность БД
```

В `/docs` у каждой операции есть `summary`, модель ответа и коды ошибок (`POST /articles`: 201, 401, 403, 409, 422). Кнопка **Authorize** — это вход по OAuth2 Password: Swagger сам получает JWT и подставляет его в запросы.

## 5. Что такое dependency injection, где используется у нас?

**Сказать.**

- DI (внедрение зависимостей) — объект **не создаёт** то, от чего зависит, а получает это извне. Сервис статей не создаёт репозиторий и сессию сам: ему их передают.
- В FastAPI это `Depends`. Параметр `service: ArticleServiceDep` означает: перед обработчиком вызови `get_article_service`. Её зависимости FastAPI разрешит рекурсивно, а результат закеширует на время запроса.
- Цепочка в `services/api/src/corag_api/deps.py`:

  ```text
  create_article(service: ArticleServiceDep)
    → get_article_service(articles: ArticleRepoDep, issues: IssueRepoDep)
      → get_article_repository(session: SessionDep) → ArticleRepository(session)
        → get_session(request)   # одна AsyncSession на запрос: commit при успехе, rollback при ошибке
  ```

  Оба репозитория получают **одну и ту же** сессию. Значит, весь запрос — одна транзакция.
- Где ещё DI:
  - `CurrentUser = Annotated[User, Depends(get_current_user)]`;
  - `require_role(...)` — в `dependencies=[Depends(require_researcher)]` роутеров;
  - `SettingsDep`, `PaginationDep`;
  - `get_publisher` — публикатор задач OCR.
- Зачем:
  - роутер не знает, как собирается сервис (слабая связанность);
  - в тестах зависимость подменяется одной строкой (`tests/api/conftest.py`):

```python
app.dependency_overrides[get_session] = test_session
app.dependency_overrides[get_settings] = lambda: settings
app.dependency_overrides[get_publisher] = lambda: publisher
```

## 6. Что такое Gunicorn, чем отличается от Uvicorn?

**Сказать.**

- **Uvicorn** — ASGI-сервер:
  - принимает HTTP-соединения, разбирает запросы и вызывает приложение FastAPI в event loop (uvloop, httptools);
  - сам по себе это **один процесс**, то есть одно ядро CPU;
  - падение процесса — сервис недоступен.
- **Gunicorn** — менеджер процессов по модели pre-fork:
  - мастер открывает сокет и запускает N воркеров (`-w 2`);
  - следит за ними и перезапускает упавшие;
  - по сигналам делает плавный перезапуск (`HUP`) и остановку (`TERM`);
  - сам HTTP для ASGI не обслуживает: это делает класс воркера.
- **Вместе** (`-k uvicorn_worker.UvicornWorker`): Gunicorn управляет процессами, а внутри каждого работает Uvicorn со своим event loop. Получаем несколько ядер, асинхронность в каждом процессе и устойчивость к падениям.

**Показать** лог запуска Gunicorn (2026-11-06): мастер и два воркера, у каждого свой `startup`:

```text
[2026-11-06 12:07:56 +0400] [58226] [INFO] Listening at: http://127.0.0.1:8001 (58226)
[2026-11-06 12:07:56 +0400] [58227] [INFO] Booting worker with pid: 58227
[2026-11-06 12:07:56 +0400] [58228] [INFO] Booting worker with pid: 58228
[2026-11-06 12:07:57 +0400] [58227] [INFO] Application startup complete.
[2026-11-06 12:07:57 +0400] [58228] [INFO] Application startup complete.
```

Для разработки удобен `uvicorn … --reload`: перезапуск при правке кода. Для сдачи и продакшена — Gunicorn.

## 7. WSGI и ASGI — отличия

**Сказать.** Оба — стандартный интерфейс «веб-сервер ↔ Python-приложение». Благодаря ему любой сервер запускает любой фреймворк.

| | WSGI (PEP 3333) | ASGI |
| --- | --- | --- |
| Приложение | `app(environ, start_response)` — обычная функция | `async app(scope, receive, send)` — корутина |
| Модель | Синхронная: запрос держит поток или процесс до ответа | Асинхронная: тысячи соединений в одном event loop, `await` отдаёт управление |
| Протоколы | Только HTTP «запрос → ответ» | HTTP, WebSocket, события `lifespan` (старт и остановка) |
| Фреймворки | Flask, Django (классический) | FastAPI, Starlette, Django (async) |
| Серверы | Gunicorn (sync), uWSGI, mod_wsgi | Uvicorn, Hypercorn, Daphne |

У нас:

- FastAPI — ASGI-приложение, драйвер БД асинхронный (asyncpg);
- `lifespan` создаёт пул соединений при старте процесса;
- в ЛР4 Notification Service использует WebSocket, а в WSGI его нет.

## 8. Что такое REST API?

**Сказать.** REST — архитектурный стиль для HTTP API (Филдинг, 2000). Его признаки на примерах CO-RAG:

- **Ресурсы и URI** — существительные, а не действия: `/issues`, `/issues/12`, `/articles?author=Сойфер`.
- **Единый интерфейс** — методы HTTP со своим смыслом:
  - `GET` читает;
  - `POST` создаёт (201) или запускает процесс (`/ocr` → 202);
  - `PATCH` меняет поля;
  - `DELETE` удаляет (204).
- **Коды ответа** несут результат: 200/201/202/204, 401/403/404/409/413/422.
- **Представление** — JSON (DTO Pydantic); ошибки в одном формате `{"detail": …}`.
- **Stateless** — сервер не хранит сессию: каждый запрос несёт JWT. Поэтому любой воркер Gunicorn или любой экземпляр за Nginx обработает любой запрос.
- **Клиент-сервер и слои**: клиент не знает, что перед API стоит Nginx.

API (Application Programming Interface) — контракт, по которому программы общаются друг с другом. REST API — такой контракт поверх HTTP, описанный в OpenAPI (`/openapi.json`).

## 9. Запустите API вне Docker

**Сказать.** У нас API и так работает **вне Docker**: процесс Python в WSL.

- В Docker (`docker-compose.dev.yml`) только инфраструктура: PostgreSQL и Nginx.
- Nginx из контейнера ходит к API на хост через `host.docker.internal:8000` (`extra_hosts: host-gateway`).
- Всю систему в контейнерах собирает ЛР5.

**Показать:**

```bash
docker compose -f docker-compose.dev.yml ps            # postgres, nginx — в Docker
# API — в WSL, вне Docker:
uv run --package corag-api gunicorn 'corag_api.main:create_app()' \
  -k uvicorn_worker.UvicornWorker -w 2 -b 0.0.0.0:8000 --access-logfile -
# или для разработки, с перезапуском при правке кода:
uv run --package corag-api uvicorn corag_api.main:create_app --factory --reload
curl -s localhost:8000/health                          # {"status":"ok","db":"ok"}
```

Терминал в VS Code: `wsl -d Ubuntu`, затем `cd /home/dockhub/rag_optics`.

## 10. Есть ли Nginx? Покажите конфиг

**Сказать.** Да, это доп. задание ЛР2. Nginx — reverse proxy и единая точка входа:

- `/` — статика (`deploy/nginx/static`);
- `/api/` — проксирование в API, префикс `/api` срезается: `/api/issues` → `http://api/issues`;
- в ЛР4 появится `/ws` (WebSocket, сейчас закомментирован).

Запущен в контейнере `nginx:stable-alpine` (`docker-compose.dev.yml`), конфиг смонтирован только для чтения.

**Показать** `deploy/nginx/nginx.conf`, главное:

```nginx
upstream api {
    server host.docker.internal:8000;          # API в WSL, вне контейнера
}
server {
    listen 80;
    client_max_body_size 210m;                 # скан до 200 МБ; по умолчанию 1 МБ → 413
    location / {
        root  /usr/share/nginx/html;
        index index.html;
    }
    location /api/ {
        proxy_pass http://api/;                # слеш в конце срезает /api
        proxy_http_version 1.1;
        proxy_set_header Host              $host;
        proxy_set_header X-Real-IP         $remote_addr;
        proxy_set_header X-Forwarded-For   $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_request_buffering off;           # тело скана сразу в API, без буфера на диске
        proxy_read_timeout 300s;
    }
}
```

Проверка:

```bash
curl -sI localhost/ | head -1                                                # HTTP/1.1 200 OK — статика
curl -s localhost/api/users/me -H "Authorization: Bearer $TOKEN" | jq -c '{email, role}'
```

```text
{"email":"researcher@corag.local","role":"researcher"}
```

Чтобы `/docs` работал за прокси, у API задан `API_ROOT_PATH=/api`. Проверено и ограничение тела: 195 МБ проходит, 215 МБ отсекает сам Nginx (`413`).

## 11. Зачем Gunicorn использовали вместе с Uvicorn?

**Сказать.**

- **Несколько ядер.** Один процесс Uvicorn — это одно ядро и один GIL. `-w 2` даёт два процесса, каждый со своим event loop.
- **Надёжность.** Если воркер упал или завис (`--timeout`), мастер Gunicorn его перезапустит. Сокет при этом не закрывается, остальные воркеры продолжают обслуживать запросы.
- **Управление** сигналами: плавный перезапуск и остановка без потери запросов.
- **Асинхронность сохраняется.** Класс воркера `uvicorn_worker.UvicornWorker` (пакет `uvicorn-worker`, раньше был `uvicorn.workers.UvicornWorker`) запускает ASGI-приложение в каждом процессе.

Ограничение: у каждого воркера свой пул соединений с БД и своя память. Состояние между запросами в памяти не храним, отсюда stateless и JWT.

## 12. Роутеры в FastAPI — что за класс?

**Сказать.**

- `fastapi.APIRouter` — группа операций, которую потом подключают к приложению. Работает как «мини-приложение» с общими настройками:
  - `prefix` — префикс пути, например `/articles`;
  - `tags` — группа в `/docs`;
  - `dependencies` — зависимости для **всех** операций роутера, например проверка роли;
  - `responses` — общие коды ошибок в OpenAPI.
- Декораторы `@router.get/post/patch/delete` регистрируют операции, а `app.include_router(router)` в `main.py` добавляет их в приложение.
- У нас по одному роутеру на ресурс в `services/api/src/corag_api/routers/`: `auth`, `users`, `issues`, `pages`, `articles`, `authors`, `keywords`, `ocr_jobs`, `health`.
- В роутере нет бизнес-логики и SQL: он принимает DTO и вызывает сервис.

**Показать** `services/api/src/corag_api/routers/articles.py`:

```python
router = APIRouter(
    prefix="/articles",
    tags=["articles"],
    dependencies=[Depends(require_researcher)],  # все операции — для researcher и выше
    responses=AUTH_RESPONSES,  # 401 и 403 в документации
)
```

`services/api/src/corag_api/main.py` → `create_app`:

```python
routers = (auth, users, issues, pages, articles, authors, keywords, ocr_jobs, health)
for module in routers:
    app.include_router(module.router)
```

## 13. Где у вас JWT, как формируется и из чего состоит?

**Сказать.**

| Что | Где |
| --- | --- |
| Выдача и проверка (общий код, нужен и Notification Service в ЛР4) | `packages/corag-contracts/src/corag_contracts/auth.py` → `create_access_token`, `decode_token` |
| Схема OAuth2 Password + Bearer, TTL из настроек | `services/api/src/corag_api/auth/jwt.py` → `oauth2_scheme`, `issue_token`, `read_token` |
| Вход: проверка пароля и выдача токена | `services/api/src/corag_api/services/auth_service.py` → `AuthService.login` |
| Проверка на каждом запросе | `services/api/src/corag_api/auth/dependencies.py` → `get_current_user`, `require_role` |
| Эндпоинт | `services/api/src/corag_api/routers/auth.py` → `login` (`POST /auth/login`) |
| Секрет и срок жизни | `.env` → `JWT_SECRET`, `JWT_TTL_MIN=30` |

Как формируется: `AuthService.login` → `authenticate` (bcrypt) → `issue_token(user.id, role)` → `create_access_token`:

- payload `{"sub", "role", "iat", "exp"}`;
- `jwt.encode(payload, JWT_SECRET, algorithm="HS256")` (библиотека PyJWT).

Ответ — `TokenOut`. Из чего состоит — вопрос 3.

**Показать** реальный токен по частям:

```text
{
  "access_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJ…",
  "token_type": "bearer",
  "expires_in": 1800
}
header.len=36 payload.len=87 signature.len=43
{"alg":"HS256","typ":"JWT"}
{"sub":"2","role":"researcher","iat":1793955147,"exp":1793956947}
```

Payload можно показать и на <https://jwt.io>: без секрета сайт прочитает содержимое, но подпись не подтвердит.

## 14. Запросы через curl, в том числе с Bearer

**Показать** (API — `localhost:8000`, через Nginx — `localhost/api`):

```bash
# 1. Вход: форма OAuth2 Password (x-www-form-urlencoded), username = e-mail
curl -s -X POST localhost:8000/auth/login \
  -d 'username=researcher@corag.local&password=researcher12345' | jq

# 2. Сохранить токен в переменную
TOKEN=$(curl -s -X POST localhost:8000/auth/login \
  -d 'username=researcher@corag.local&password=researcher12345' | jq -r .access_token)

# 3. Запрос с Bearer
curl -s localhost:8000/users/me -H "Authorization: Bearer $TOKEN" | jq

# 4. Без токена → 401 и заголовок WWW-Authenticate
curl -si localhost:8000/users/me

# 5. Роль researcher на admin-операции → 403
curl -s -X POST localhost:8000/issues -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' -d '{"year": 2026, "number": 1}'

# 6. Каталог с фильтрами (query-параметры). Кириллицу в URL кодирует --data-urlencode;
#    без кодирования сервер отвечает «Invalid HTTP request received.»
curl -s -G localhost:8000/articles --data-urlencode 'author=Громова' -d limit=5 \
  -H "Authorization: Bearer $TOKEN" | jq -c '{total, first: .items[0].title}'
```

Реальные ответы:

```text
{"id":2,"email":"researcher@corag.local","full_name":"Исследователь","role":"researcher","is_active":true,"created_at":"2026-10-08T21:20:11.291242Z"}

HTTP/1.1 401 Unauthorized
…
www-authenticate: Bearer
…
{"detail":"требуется аутентификация: Authorization: Bearer <token>"}

{"detail":"недостаточно прав: нужна роль admin"} 403
{"detail":"неверный e-mail или пароль"} 401

{"total":1,"first":"Острая фокусировка вихревых лазерных пучков"}
```

Лог API (2026-11-06):

```text
2026-11-06 12:05:19,795 INFO corag_api [api] GET /issues → 401: требуется аутентификация: Authorization: Bearer <token>
2026-11-06 12:05:19,808 INFO corag_api [api] POST /issues → 403: недостаточно прав: нужна роль admin
2026-11-06 12:05:20,069 INFO corag_api [api] login user_id=1 role=admin → JWT на 30 мин
```

Весь сценарий одной командой: `bash scripts/demo_lr2.sh` (1,2 с), через Nginx — `bash scripts/demo_lr2.sh http://localhost/api`.

## 15. Почему не использовали uWSGI вместо Gunicorn?

**Сказать.**

- uWSGI — сервер для **WSGI**-приложений. FastAPI — **ASGI**-приложение (`async def`, event loop), и через WSGI его не запустить без потери асинхронности. Поддержки ASGI у uWSGI нет.
- Gunicorn + `UvicornWorker` — штатный путь из документации FastAPI и Uvicorn: процессами управляет Gunicorn, протокол ASGI обслуживает Uvicorn.
- uWSGI сложнее в настройке (сотни опций), а проект объявлен в режиме поддержки (maintenance mode): только исправления, без новых функций.
- Альтернативы в мире ASGI:
  - `uvicorn --workers N` — у Uvicorn есть свой менеджер процессов, но проще;
  - Hypercorn — поддерживает HTTP/2 и HTTP/3.

## 16. «Автобус» с точки зрения технического человека

### а) Автобус как техническая система

**Сказать** — не «жёлтая машина, которая возит людей», а система с подсистемами, интерфейсами и протоколами.

- **Подсистемы:**
  - силовая установка: двигатель, трансмиссия;
  - ходовая часть, тормоза (пневматика, ABS);
  - рулевое управление;
  - электросистема: бортовая сеть 24 В;
  - кузов и двери;
  - климат;
  - система оплаты и информирования.
- **Внутренняя «сеть»** — блоки управления (ЭБУ двигателя, коробки, ABS, дверей) обмениваются сообщениями по **CAN-шине**. Это общая двухпроводная линия, кадры с идентификатором и приоритетом, арбитраж при одновременной передаче. По сути внутри автобуса работает распределённая система с брокером-шиной.
- **Характеристики и ограничения:** вместимость (пропускная способность), интервал движения (частота обслуживания), скорость на маршруте (задержка), расписание (SLA), нагрузка в час пик.
- **Аналогия с нашей системой:**
  - маршрут с остановками — API с эндпоинтами: фиксированный контракт, по которому «клиент» садится и выходит;
  - проездной билет с датой — JWT: контролёр проверяет подпись и срок прямо на месте, не звоня в кассу (stateless). Подделать билет без «печати» (секрета) нельзя;
  - водитель решает, кого пустить, — это `require_role`;
  - диспетчерская, распределяющая автобусы по маршрутам, — балансировщик (Nginx);
  - несколько автобусов на одном маршруте — несколько воркеров Gunicorn.

### б) «Bus» в ИТ — шина

**Сказать.**

- **Системная шина компьютера** — общая среда передачи между процессором, памятью и устройствами. Она состоит из трёх групп линий:
  - данные — что передаём;
  - адрес — куда;
  - управление — чтение или запись, синхронизация.

  Все подключены к одной шине, поэтому нужен **арбитраж**: в каждый момент передаёт один. Примеры: PCIe (точка-точка, но «шиной» называется исторически), USB, I²C, CAN.
- **Шина сообщений** (message bus, event bus, ESB) — то же в распределённой системе. Сервисы не вызывают друг друга напрямую, а публикуют сообщения в общую шину (publish/subscribe), и получатели подписываются на нужные темы. Отправитель не знает получателей: слабая связанность, буферизация при пиках.
- В CO-RAG шина сообщений — RabbitMQ (ЛР4):
  - API публикует задачу в exchange `ocr`, очередь `ocr.jobs`; её берёт OCR Worker;
  - события `ocr.*` и `issue.*` идут в topic exchange `events`; их получает Notification Service.
- В ЛР2 место шины пока занимает заглушка `LoggingPublisher`: в логе строка `→ publish ocr.jobs`.

## 17. Чем access-токен отличается от JWT?

**Сказать.** Это разные оси: **access-токен — роль токена**, **JWT — формат**.

- **Access-токен** (термин OAuth 2.0, RFC 6749) — «пропуск» к ресурсам на короткое время, у нас 30 мин. Обычно в паре с ним есть **refresh-токен**: долгий, им получают новый access без повторного ввода пароля. Формат access-токена OAuth не задаёт. Он бывает:
  - **непрозрачным** (opaque) — случайная строка. Сервер хранит её в БД или Redis и при каждом запросе ищет: легко отозвать, но каждый запрос идёт в хранилище;
  - **самодостаточным** — JWT.
- **JWT** (RFC 7519) — формат подписанного токена с claims внутри. Сервер проверяет подпись и срок **без хранилища** (stateless). Минус — отозвать до `exp` нельзя, если не вести список отозванных. JWT используют не только как access: как ID-токен в OpenID Connect, как refresh, как подписанное сообщение между сервисами.
- У нас **access-токен в формате JWT** (`"token_type": "bearer"`), без refresh: истёк — входим снова.
- Короткий TTL ограничивает ущерб от утечки. А `get_current_user` проверяет `is_active` по БД, поэтому блокировка работает сразу.

## 18. В какой части HTTP-запроса передаётся JWT и какой путь он проходит?

**Сказать.**

- JWT передаётся в **заголовке** `Authorization: Bearer <JWT>` (RFC 6750). Не в URL: URL попадает в логи и историю браузера. И не в теле: у GET тела нет.
- При входе токен приходит клиенту **в теле ответа** (JSON `access_token`).
- Клиент хранит его сам: переменная `{{token}}` в Postman, `$TOKEN` в shell, память приложения. Сервер токен **не хранит**.

```mermaid
sequenceDiagram
    autonumber
    actor U as Пользователь
    participant C as Клиент (Postman / curl / Swagger)
    participant N as Nginx :80
    participant G as Gunicorn → воркер Uvicorn
    participant A as FastAPI: routers/auth.py → AuthService
    participant D as PostgreSQL

    U->>C: e-mail и пароль
    C->>N: POST /api/auth/login (x-www-form-urlencoded: username, password)
    N->>G: POST /auth/login (префикс /api срезан)
    G->>A: OAuth2PasswordRequestForm → AuthService.login
    A->>D: users.get_by_email(email)
    D-->>A: пользователь + bcrypt-хеш
    A->>A: bcrypt.checkpw → is_active → create_access_token (HS256, JWT_SECRET)
    A-->>C: 200 {"access_token": "eyJ…", "token_type": "bearer", "expires_in": 1800}
    Note over C: клиент сохраняет токен
    C->>N: GET /api/articles<br/>Authorization: Bearer eyJ…
    N->>G: заголовок проходит как есть
    G->>A: oauth2_scheme → decode_token (подпись, exp)
    A->>D: users.get(sub) → is_active, роль
    A->>A: require_role(researcher)
    A-->>C: 200 JSON (или 401 / 403)
```

Пошагово, со ссылками на код:

1. Пользователь вводит e-mail и пароль. Клиент отправляет `POST /auth/login` формой `application/x-www-form-urlencoded` с полями `username` и `password`, так требует OAuth2 Password flow. В проде здесь обязателен HTTPS: пароль идёт открытым текстом внутри TLS.
2. Nginx (`location /api/`) срезает префикс и передаёт запрос на `host.docker.internal:8000`. Gunicorn отдаёт соединение одному из воркеров.
3. FastAPI разбирает форму в `OAuth2PasswordRequestForm` (`routers/auth.py` → `login`) и вызывает `AuthService.login`:
   - `authenticate`: пользователь по e-mail, `bcrypt.checkpw` (пароля в БД нет, только хеш). Неверно → **401**, заблокирован → **403**;
   - `issue_token` → `create_access_token`: payload `sub`, `role`, `iat`, `exp`, подпись HS256;
   - в лог: `[api] login user_id=1 role=admin → JWT на 30 мин`.
4. Ответ 200 с телом `TokenOut`. Токен уходит клиенту, на сервере его копии нет.
5. Каждый следующий запрос клиент отправляет с заголовком `Authorization: Bearer <JWT>`. Nginx передаёт заголовок без изменений.
6. В API, до обработчика:
   - `oauth2_scheme` достаёт токен из заголовка;
   - `get_current_user` проверяет подпись и `exp` (`decode_token`) и загружает пользователя из БД. Нет токена, подпись неверна или срок истёк → **401** с `WWW-Authenticate: Bearer`; `is_active=false` → **403**;
   - `require_role` проверяет роль, не хватает прав → **403**.
7. Через 30 минут `exp` истекает, и сервер ответит 401. Клиент снова проходит шаги 1–4.
