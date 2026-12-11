# Итоговый отчёт по проекту CO-RAG

**Дисциплина** — Технологии сетевого программирования
**Выполнил** — Кравченко Иван Антонович, группа 6402-010302D
**Проект** — [архив исходного кода](https://github.com/AStrateg2509/rag_optics), ветка lr5-docker.

## 1. Введение

В архиве журнала «Компьютерная оптика» часть выпусков приходится читать по сканам. Для исследователя полезен ответ, в котором можно проверить исходную формулировку на конкретной странице. CO-RAG переводит PDF в постраничный Markdown с помощью DeepSeek-OCR, строит поисковый индекс Jina и подбирает отрывки перед обращением к локальной языковой модели. За единицу хранения принята страница выпуска. Это сохраняет ссылку на исходник при делении длинного текста на фрагменты.

Администратор ведёт каталог, управляет статьями и добавляет сканы. Исследователь ищет материалы, задаёт вопросы и получает уведомления об индексации. Начальная постановка задачи и ограничения заданы в [техническом задании](../LR0_TZ.md).

## 2. Сценарии использования

В ТЗ заданы целевые показатели: 95-й перцентиль времени ответа до 30 с, текст минимум для 95% страниц, источник у каждого содержательного ответа, Hit@5 от 0,7 на 30 размеченных вопросах, задержка WS до 5 с. Контейнерный прогон проверяет целостность обработки конкретного выпуска. Для оценки перцентиля и Hit@5 нужна отдельная серия измерений на размеченном корпусе.

| Цель и наблюдаемый результат | Действия | Проверка результата |
| --- | --- | --- |
| Войти с учётной записью исследователя | Зарегистрироваться через /api/auth/register, получить токен в /api/auth/login | Профиль доступен по JWT, изменение выпуска требует роли admin |
| Добавить один выпуск и получить все страницы | Администратор создаёт запись в /api/issues, отправляет PDF в /api/issues/{id}/scan, затем POST в /api/issues/{id}/ocr | Ответ 202 содержит ID задачи, pages_done растёт до числа страниц |
| Разметить статью | Администратор указывает выпуск, диапазон страниц, авторов и ключевые слова через /api/articles | Карточка статьи возвращает авторов по порядку |
| Управлять доступом | Администратор читает список /api/users | Обычная роль не получает административный список |
| Получить уведомление о готовом материале | Открыть /ws с действующим токеном до постановки задачи | Видны события разрешённой аудитории и issue.indexed |
| Найти проверяемый ответ | Отправить вопрос с ограничением по году в /api/rag/ask | В citations есть issue_id и page_number нового выпуска; текст читается через /api/issues/{id}/pages/{n} |
| Найти фрагмент без генерации | Отправить вопрос в /api/rag/search | Доступен список релевантных фрагментов |
| Продолжить работу после остановки | Завершить Compose, затем снова запустить тот же проект | Прежний ID, текст и источник остаются доступными после нового входа |

Название статьи заполняется, когда диапазон страниц сопоставлен с записью каталога. Для загруженного PDF со страницами без разметки статей источник всё равно указывает на выпуск и номер страницы.

## 3. Структура базы данных

PostgreSQL хранит десять прикладных таблиц и служебную ревизию Alembic. Внешние ключи связывают страницу с выпуском, чанк со страницей и задание с пользователем. Порядок авторов хранится в связующей таблице. Первые и последние страницы статьи задают диапазон внутри одного выпуска. Это позволяет привязать цитату к статье при поиске.

```mermaid
erDiagram
  USERS ||--o{ ISSUES : creates
  USERS ||--o{ OCR_JOBS : requests
  ISSUES ||--o{ OCR_JOBS : receives
  ISSUES ||--o{ PAGES : contains
  ISSUES ||--o{ ARTICLES : publishes
  PAGES ||--o{ CHUNKS : splits
  ARTICLES ||--o{ ARTICLE_AUTHORS : credits
  AUTHORS ||--o{ ARTICLE_AUTHORS : writes
  ARTICLES ||--o{ ARTICLE_KEYWORDS : tags
  KEYWORDS ||--o{ ARTICLE_KEYWORDS : describes
```

Рисунок 1 — Логические связи таблиц.

В физической схеме пара page_id и chunk_index уникальна. Порядок страниц определяется парой issue_id и page_number. Поиск по embedding использует вектор размерности 1024 и индекс HNSW с операторным классом vector_cosine_ops. Частичный уникальный индекс ограничивает число активных OCR-задач на выпуск. Полный DDL схемы из контрольной БД приведён в приложении Б.

## 4. Архитектура

Публичные HTTP-запросы принимает Nginx. API отвечает за роли, валидацию параметров и доменные операции. Notification держит клиентские WS-соединения в памяти одного процесса. Общий пакет corag-contracts предоставляет типы событий, описание топологии и клиент gRPC, а corag-db — модели и репозитории. Состав зависимостей каждого приложения зафиксирован отдельно.

```mermaid
flowchart LR
  client[Исследователь] -->|REST JSON| api[FastAPI]
  api -->|Protobuf| rag[RAG]
  api -->|задание и событие| mq[RabbitMQ]
  mq -->|ocr.jobs| ocr[OCR Worker]
  ocr -->|IndexIssue| rag
  ocr -->|события| mq
  mq -->|notifications| notify[Notification]
  notify -->|WebSocket JSON| client
  rag -->|поток или полный ответ| llm[Ollama]
  api --> db[(PostgreSQL)]
  ocr --> db
  rag --> db
```

Рисунок 2 — Компоненты и каналы передачи данных.

```mermaid
classDiagram
  OcrService --> OcrJobRepository
  OcrService --> AmqpPublisher
  Pipeline --> DeepSeekOcrEngine
  Pipeline --> RagClient
  RagServicer --> Retriever
  RagServicer --> Indexer
  RagServicer --> OpenAICompatibleClient
  Indexer --> MarkdownChunker
  Retriever --> JinaEmbedder
```

Рисунок 3 — Классы обработки задания и вопроса.

```mermaid
sequenceDiagram
  actor A as Администратор
  participant API
  participant B as RabbitMQ
  participant W as OCR
  participant R as RAG
  participant N as Notification
  A->>API: POST /issues/{id}/ocr с JWT
  API->>B: Задание и ocr.queued
  API-->>A: 202 и ID
  B->>W: Доставка
  W->>B: started, progress, completed
  W->>R: IndexIssue
  R-->>W: Число чанков
  W->>B: issue.indexed
  B->>N: Событие
  N-->>A: JSON по WebSocket
  A->>API: POST /rag/ask
  API->>R: Ask
  R-->>API: Ответ и источники
  API-->>A: JSON с номером страницы
```

Рисунок 4 — Обработка нового выпуска. Пути за прокси имеют префикс /api.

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

Рисунок 5 — Развёртывание в одном проекте Compose.

### Отличия от ТЗ и уточнения по результатам реализации

- Стандартные RPC Ask, Search и IndexIssue дополнены потоковым AskStream. Он позволяет получить источники и читать ответ по частям. Публичный REST-метод /rag/ask возвращает ответ целиком.
- API публикует ocr.queued в момент постановки. Пользователь может отличить принятую задачу от начала работы воркера. В последовательности это самостоятельное событие до ocr.started.
- В ТЗ указан рендер 300 dpi, в настройках воркера по умолчанию 200 dpi и режим tiny для ограниченной памяти. Значение OCR_DPI можно изменить до запуска.
- Для ограниченной видеопамяти Jina работает на CPU. Воркер перед OCR запрашивает выгрузку LLM, а параметры разрешения и освобождения памяти вынесены в окружение.
- Поставка запускает сид администратора. Демонстрационные страницы и синтетические векторы первоначального сида ЛР1 остаются доступны через отдельный сценарий. Поиск по новому скану использует фактические эмбеддинги Jina.

## 5. Проверка и приложения

Этапы проекта документированы в [ЛР1](lr1.md), [ЛР2](lr2.md), [ЛР3](lr3.md), [ЛР4](lr4.md) и [ЛР5](lr5.md). Последний отчёт содержит вывод контейнерного демо и тестов.

### Приложение А. Однотипные операции

Входной обработчик OCR делегирует проверку состояния и публикацию сообщения сервису OcrService. Остальные административные маршруты используют тот же механизм Depends для проверки роли. Контракты входа и выхода перечислены в [роутере OCR](../../services/api/src/corag_api/routers/ocr_jobs.py), запуск приложений и зависимостей — в [Compose](../../docker-compose.yml), правила прокси — в [конфигурации Nginx](../../deploy/nginx/nginx.compose.conf).

Листинг А.1 — постановка OCR-задачи.

```python
@router.post(
    "/issues/{issue_id}/ocr",
    response_model=OcrJobOut,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Запустить OCR выпуска: задача ставится в очередь",
    responses={
        404: {"model": ErrorOut, "description": "Выпуск не найден"},
        503: {"model": ErrorOut, "description": "Ошибка отправки задания в RabbitMQ"},
        409: {"model": ErrorOut, "description": "Нет скана, идёт OCR или есть активная задача"},
    },
)
async def start_ocr(issue_id: int, admin: AdminUser, service: OcrServiceDep) -> OcrJob:
    """202 Accepted: запрос принят, распознавание выполнит OCR Worker асинхронно."""
    return await service.start(issue_id, admin)

```

### Приложение Б. Физическая схема PostgreSQL

Листинг Б.1 — вывод pg_dump --schema-only после миграций; служебные команды psql с одноразовым ключом опущены.

```sql
--
-- PostgreSQL database dump
--


-- Dumped from database version 16.15 (Debian 16.15-1.pgdg12+2)
-- Dumped by pg_dump version 16.15 (Debian 16.15-1.pgdg12+2)

SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;

--
-- Name: vector; Type: EXTENSION; Schema: -; Owner: -
--

CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public;


--
-- Name: EXTENSION vector; Type: COMMENT; Schema: -; Owner: -
--

COMMENT ON EXTENSION vector IS 'vector data type and ivfflat and hnsw access methods';


--
-- Name: issue_status; Type: TYPE; Schema: public; Owner: -
--

CREATE TYPE public.issue_status AS ENUM (
    'created',
    'uploaded',
    'ocr_in_progress',
    'ocr_done',
    'indexed',
    'failed'
);


--
-- Name: job_status; Type: TYPE; Schema: public; Owner: -
--

CREATE TYPE public.job_status AS ENUM (
    'queued',
    'running',
    'done',
    'failed'
);


--
-- Name: user_role; Type: TYPE; Schema: public; Owner: -
--

CREATE TYPE public.user_role AS ENUM (
    'researcher',
    'admin'
);


SET default_tablespace = '';

SET default_table_access_method = heap;

--
-- Name: alembic_version; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.alembic_version (
    version_num character varying(32) NOT NULL
);


--
-- Name: article_authors; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.article_authors (
    article_id bigint NOT NULL,
    author_id bigint NOT NULL,
    author_order smallint NOT NULL,
    CONSTRAINT ck_article_authors_author_order_positive CHECK ((author_order > 0))
);


--
-- Name: article_keywords; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.article_keywords (
    article_id bigint NOT NULL,
    keyword_id bigint NOT NULL
);


--
-- Name: articles; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.articles (
    id bigint NOT NULL,
    issue_id bigint NOT NULL,
    title text NOT NULL,
    abstract text,
    doi character varying(100),
    language character(2) DEFAULT 'ru'::bpchar NOT NULL,
    page_start integer NOT NULL,
    page_end integer NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    udc character varying(50),
    CONSTRAINT ck_articles_page_range CHECK ((page_start <= page_end))
);


--
-- Name: articles_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.articles_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: articles_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.articles_id_seq OWNED BY public.articles.id;


--
-- Name: authors; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.authors (
    id bigint NOT NULL,
    full_name character varying(255) NOT NULL,
    affiliation character varying(500),
    orcid character(19)
);


--
-- Name: authors_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.authors_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: authors_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.authors_id_seq OWNED BY public.authors.id;


--
-- Name: chunks; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.chunks (
    id bigint NOT NULL,
    page_id bigint NOT NULL,
    chunk_index smallint NOT NULL,
    text text NOT NULL,
    token_count integer,
    embedding public.vector(1024) NOT NULL
);


--
-- Name: chunks_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.chunks_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: chunks_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.chunks_id_seq OWNED BY public.chunks.id;


--
-- Name: issues; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.issues (
    id bigint NOT NULL,
    year smallint NOT NULL,
    volume smallint,
    number smallint NOT NULL,
    scan_path text,
    page_count integer,
    status public.issue_status DEFAULT 'created'::public.issue_status NOT NULL,
    created_by bigint NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ck_issues_page_count_positive CHECK ((page_count > 0)),
    CONSTRAINT ck_issues_year_min CHECK ((year >= 1987))
);


--
-- Name: issues_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.issues_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: issues_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.issues_id_seq OWNED BY public.issues.id;


--
-- Name: keywords; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.keywords (
    id bigint NOT NULL,
    value character varying(100) NOT NULL
);


--
-- Name: keywords_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.keywords_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: keywords_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.keywords_id_seq OWNED BY public.keywords.id;


--
-- Name: ocr_jobs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.ocr_jobs (
    id bigint NOT NULL,
    issue_id bigint NOT NULL,
    requested_by bigint NOT NULL,
    status public.job_status DEFAULT 'queued'::public.job_status NOT NULL,
    pages_total integer,
    pages_done integer DEFAULT 0 NOT NULL,
    error text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    started_at timestamp with time zone,
    finished_at timestamp with time zone
);


--
-- Name: ocr_jobs_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.ocr_jobs_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: ocr_jobs_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.ocr_jobs_id_seq OWNED BY public.ocr_jobs.id;


--
-- Name: pages; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.pages (
    id bigint NOT NULL,
    issue_id bigint NOT NULL,
    page_number integer NOT NULL,
    text_md text,
    ocr_model character varying(100),
    recognized_at timestamp with time zone,
    CONSTRAINT ck_pages_page_number_positive CHECK ((page_number > 0))
);


--
-- Name: pages_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.pages_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: pages_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.pages_id_seq OWNED BY public.pages.id;


--
-- Name: users; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.users (
    id bigint NOT NULL,
    email character varying(255) NOT NULL,
    password_hash character varying(255) NOT NULL,
    full_name character varying(255) NOT NULL,
    role public.user_role DEFAULT 'researcher'::public.user_role NOT NULL,
    is_active boolean DEFAULT true NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: users_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.users_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: users_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.users_id_seq OWNED BY public.users.id;


--
-- Name: articles id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.articles ALTER COLUMN id SET DEFAULT nextval('public.articles_id_seq'::regclass);


--
-- Name: authors id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.authors ALTER COLUMN id SET DEFAULT nextval('public.authors_id_seq'::regclass);


--
-- Name: chunks id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.chunks ALTER COLUMN id SET DEFAULT nextval('public.chunks_id_seq'::regclass);


--
-- Name: issues id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.issues ALTER COLUMN id SET DEFAULT nextval('public.issues_id_seq'::regclass);


--
-- Name: keywords id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.keywords ALTER COLUMN id SET DEFAULT nextval('public.keywords_id_seq'::regclass);


--
-- Name: ocr_jobs id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ocr_jobs ALTER COLUMN id SET DEFAULT nextval('public.ocr_jobs_id_seq'::regclass);


--
-- Name: pages id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.pages ALTER COLUMN id SET DEFAULT nextval('public.pages_id_seq'::regclass);


--
-- Name: users id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.users ALTER COLUMN id SET DEFAULT nextval('public.users_id_seq'::regclass);


--
-- Name: alembic_version alembic_version_pkc; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.alembic_version
    ADD CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num);


--
-- Name: article_authors pk_article_authors; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.article_authors
    ADD CONSTRAINT pk_article_authors PRIMARY KEY (article_id, author_id);


--
-- Name: article_keywords pk_article_keywords; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.article_keywords
    ADD CONSTRAINT pk_article_keywords PRIMARY KEY (article_id, keyword_id);


--
-- Name: articles pk_articles; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.articles
    ADD CONSTRAINT pk_articles PRIMARY KEY (id);


--
-- Name: authors pk_authors; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.authors
    ADD CONSTRAINT pk_authors PRIMARY KEY (id);


--
-- Name: chunks pk_chunks; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.chunks
    ADD CONSTRAINT pk_chunks PRIMARY KEY (id);


--
-- Name: issues pk_issues; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.issues
    ADD CONSTRAINT pk_issues PRIMARY KEY (id);


--
-- Name: keywords pk_keywords; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.keywords
    ADD CONSTRAINT pk_keywords PRIMARY KEY (id);


--
-- Name: ocr_jobs pk_ocr_jobs; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ocr_jobs
    ADD CONSTRAINT pk_ocr_jobs PRIMARY KEY (id);


--
-- Name: pages pk_pages; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.pages
    ADD CONSTRAINT pk_pages PRIMARY KEY (id);


--
-- Name: users pk_users; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.users
    ADD CONSTRAINT pk_users PRIMARY KEY (id);


--
-- Name: articles uq_articles_doi; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.articles
    ADD CONSTRAINT uq_articles_doi UNIQUE (doi);


--
-- Name: authors uq_authors_orcid; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.authors
    ADD CONSTRAINT uq_authors_orcid UNIQUE (orcid);


--
-- Name: chunks uq_chunks_page_id_chunk_index; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.chunks
    ADD CONSTRAINT uq_chunks_page_id_chunk_index UNIQUE (page_id, chunk_index);


--
-- Name: issues uq_issues_year_number; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.issues
    ADD CONSTRAINT uq_issues_year_number UNIQUE (year, number);


--
-- Name: keywords uq_keywords_value; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.keywords
    ADD CONSTRAINT uq_keywords_value UNIQUE (value);


--
-- Name: pages uq_pages_issue_id_page_number; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.pages
    ADD CONSTRAINT uq_pages_issue_id_page_number UNIQUE (issue_id, page_number);


--
-- Name: users uq_users_email; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.users
    ADD CONSTRAINT uq_users_email UNIQUE (email);


--
-- Name: ix_articles_issue_pages; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_articles_issue_pages ON public.articles USING btree (issue_id, page_start, page_end);


--
-- Name: ix_authors_full_name; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_authors_full_name ON public.authors USING btree (full_name);


--
-- Name: ix_chunks_embedding; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_chunks_embedding ON public.chunks USING hnsw (embedding public.vector_cosine_ops) WITH (m='16', ef_construction='64');


--
-- Name: ux_ocr_jobs_active; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ux_ocr_jobs_active ON public.ocr_jobs USING btree (issue_id) WHERE (status = ANY (ARRAY['queued'::public.job_status, 'running'::public.job_status]));


--
-- Name: article_authors fk_article_authors_article_id_articles; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.article_authors
    ADD CONSTRAINT fk_article_authors_article_id_articles FOREIGN KEY (article_id) REFERENCES public.articles(id) ON DELETE CASCADE;


--
-- Name: article_authors fk_article_authors_author_id_authors; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.article_authors
    ADD CONSTRAINT fk_article_authors_author_id_authors FOREIGN KEY (author_id) REFERENCES public.authors(id) ON DELETE RESTRICT;


--
-- Name: article_keywords fk_article_keywords_article_id_articles; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.article_keywords
    ADD CONSTRAINT fk_article_keywords_article_id_articles FOREIGN KEY (article_id) REFERENCES public.articles(id) ON DELETE CASCADE;


--
-- Name: article_keywords fk_article_keywords_keyword_id_keywords; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.article_keywords
    ADD CONSTRAINT fk_article_keywords_keyword_id_keywords FOREIGN KEY (keyword_id) REFERENCES public.keywords(id) ON DELETE CASCADE;


--
-- Name: articles fk_articles_issue_id_issues; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.articles
    ADD CONSTRAINT fk_articles_issue_id_issues FOREIGN KEY (issue_id) REFERENCES public.issues(id) ON DELETE CASCADE;


--
-- Name: chunks fk_chunks_page_id_pages; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.chunks
    ADD CONSTRAINT fk_chunks_page_id_pages FOREIGN KEY (page_id) REFERENCES public.pages(id) ON DELETE CASCADE;


--
-- Name: issues fk_issues_created_by_users; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.issues
    ADD CONSTRAINT fk_issues_created_by_users FOREIGN KEY (created_by) REFERENCES public.users(id);


--
-- Name: ocr_jobs fk_ocr_jobs_issue_id_issues; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ocr_jobs
    ADD CONSTRAINT fk_ocr_jobs_issue_id_issues FOREIGN KEY (issue_id) REFERENCES public.issues(id) ON DELETE CASCADE;


--
-- Name: ocr_jobs fk_ocr_jobs_requested_by_users; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ocr_jobs
    ADD CONSTRAINT fk_ocr_jobs_requested_by_users FOREIGN KEY (requested_by) REFERENCES public.users(id);


--
-- Name: pages fk_pages_issue_id_issues; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.pages
    ADD CONSTRAINT fk_pages_issue_id_issues FOREIGN KEY (issue_id) REFERENCES public.issues(id) ON DELETE CASCADE;


--
-- PostgreSQL database dump complete
--


```
