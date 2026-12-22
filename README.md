# CORAX

```
   ██████╗ ██████╗ ██████╗  █████╗ ██╗  ██╗
  ██╔════╝██╔═══██╗██╔══██╗██╔══██╗╚██╗██╔╝
  ██║     ██║   ██║██████╔╝███████║ ╚███╔╝
  ██║     ██║   ██║██╔══██╗██╔══██║ ██╔██╗
  ╚██████╗╚██████╔╝██║  ██║██║  ██║██╔╝ ██╗
   ╚═════╝ ╚═════╝ ╚═╝  ╚═╝╚═╝  ╚═╝╚═╝  ╚═╝
```

<p align="center">
  <strong>Самостоятельная панель эксплуатации для доверенной локальной сети.</strong><br/>
  Парк ПК, заявная, склад, сеть, принтеры, серверы, знания и удалённая помощь — в одном месте.
</p>

<p align="center">
  <a href="https://github.com/TimaPelmesh/Corax/actions/workflows/ci.yml"><img src="https://github.com/TimaPelmesh/Corax/actions/workflows/ci.yml/badge.svg" alt="CI" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-GPLv3-1f6feb?style=flat-square" alt="License GPLv3" /></a>
  <img src="https://img.shields.io/badge/version-1.5.0-0e7a3c?style=flat-square" alt="Version 1.5.0" />
  <img src="https://img.shields.io/badge/целевая%20сеть-доверенная%20LAN-6e7781?style=flat-square" alt="Trusted LAN" />
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.12-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python" />
  <img src="https://img.shields.io/badge/FastAPI-0.115-009688?style=flat-square&logo=fastapi&logoColor=white" alt="FastAPI" />
  <img src="https://img.shields.io/badge/PostgreSQL-16-4169E1?style=flat-square&logo=postgresql&logoColor=white" alt="PostgreSQL" />
  <img src="https://img.shields.io/badge/React-19-61DAFB?style=flat-square&logo=react&logoColor=black" alt="React" />
  <img src="https://img.shields.io/badge/TypeScript-5-3178C6?style=flat-square&logo=typescript&logoColor=white" alt="TypeScript" />
  <img src="https://img.shields.io/badge/Docker-Compose-2496ED?style=flat-square&logo=docker&logoColor=white" alt="Docker" />
</p>

---

**CORAX 1.5.0** — панель, которую офис, лаборатория или учебное заведение ставит у себя в сети. Один контур хранит парк компьютеров, заявки, склад, принтеры, карту сети, планы этажей, аудит Linux-серверов и базу знаний. LDAP, Bitrix24, GLPI и Zabbix подключают уже привычные каталог, чат, тикеты и мониторинг. WikiRAG отвечает по вашим документам через локальную LLM.

**Не выставляйте панель в открытый интернет.** Установка — **только через Docker**: [GETTING_STARTED.md](GETTING_STARTED.md).

---

## Что умеет

| Область | Содержание |
|---------|------------|
| **Дашборд и риски** | Сводка парка, виджеты, календарь заметок; правила рисков (агент, ОС, BitLocker, TPM, заявки и др.) |
| **Парк и ПО** | Инвентарь с агентов, каталог программ, WoL по белому списку, связка с GLPI |
| **Заявки** | Категории, приоритеты, вложения, шаблоны, PDF, импорт/экспорт; Bitrix `imbot.v2` → заявка; портал `/h` |
| **Склад** | Помещения, движения, списания, CSV |
| **Сеть** | Устройства, SNMP-принтеры, карта сети (live), планы этажей |
| **Linux-аудит** | Метрики и allowlist-управление unit’ами/файлами; контроль llama.cpp на хосте аудита; роль `llm-operator` |
| **Знания** | WikiRAG (pgvector + Ollama/LM Studio), заметки, Zabbix read-only, встроенная документация |
| **Assist** | Просмотр экрана Windows-агента по политике прав |

Подробности полей и экранов — в панели: **База знаний → Документация**.

---

## Чем это не является

- Не антивирус и не EDR  
- Не полная замена GLPI / NetBox / MeshCentral  
- Не HA-кластер: один процесс API, realtime в памяти процесса  
- Не продукт для публикации в интернет  

Честная модель угроз: [docs/threat-model.md](docs/threat-model.md) · [SECURITY.md](SECURITY.md).

---

## Стек

Одна команда поднимает всё: `npm run docker:up`. Нет второго API-процесса, нет Redis, нет очереди сообщений, нет отдельного векторного сервера и нет микросервисной нарезки. Браузер, агенты и интеграции ходят в один процесс на порту `3000`.

### Как это собрано

| Слой | Что стоит | Зачем |
|------|-----------|--------|
| Запуск | Docker Compose, сервисы `db`, `app`, `db-backup` | Единственный поддерживаемый способ установки |
| Образ приложения | Multi-stage `Dockerfile`: Node 20 собирает UI, Python 3.12 slim исполняет API | Инструменты сборки фронтенда в runtime не попадают |
| Процесс | `python run.py` → Uvicorn, один worker | Живое состояние Assist, карты и LLM держится в памяти процесса |
| UI | FastAPI отдаёт `frontend/dist` с того же порта | Отдельный nginx для панели не нужен |
| Данные | Тома `corax_pgdata`, `corax_data`, `corax_backups` | `docker:down` тома не удаляет |
| Бэкап | `prodrigestivill/postgres-backup-local:16`, дамп `-Fc` | Ежедневные снимки, хранение по дням/неделям/месяцам |
| Клиент БД в образе | `postgresql-client-17` (`pg_dump` / `pg_restore`) | Дампы с более новых PostgreSQL читаются штатно |

Внутри runtime-образа также есть `libcairo`, Pango, шрифты DejaVu, `iputils-ping`, `traceroute` и `curl`. Healthcheck контейнера бьёт в `/api/v1/health/ready`.

### Бэкенд

| Технология | Версия / пакет | Роль |
|------------|----------------|------|
| Python | 3.12 | Язык API |
| FastAPI | 0.115.6 | HTTP API, префикс `/api/v1` |
| Uvicorn | 0.32.1 (`[standard]`) | ASGI-сервер |
| Pydantic Settings | 2.6.1 | Конфиг из `backend/.env` |
| SQLAlchemy | 2.0.36, async | ORM |
| asyncpg | 0.30.0 | Драйвер PostgreSQL |
| greenlet | ≥ 3.0 | Нужен async SQLAlchemy |
| PyJWT | 2.10.1 | Сессии панели |
| bcrypt | 4.2.1 | Пароли |
| cryptography, pyOpenSSL | 44.0.2 / 25.1.0 | TLS, сертификаты |
| slowapi | 0.1.9 | Лимиты логина и агентского инвентаря |
| httpx | 0.28.1 | Исходящие HTTP: LLM, эмбеддинги, Bitrix, GLPI, Zabbix |
| requests | 2.32.3 | Часть интеграций |
| ldap3 | 2.9.1 | LDAP / Active Directory |
| puresnmp | ≥ 2.0 | SNMP-опрос принтеров и сети |
| paramiko | 3.5.1 | SSH к Linux-хостам аудита |
| pywinrm, impacket | 0.5.0 / 0.13.1 | Удалённые действия на Windows |
| pypdf | 5.1.0 | Текст из PDF для WikiRAG |
| fpdf2 | 2.8.2 | PDF заявок |
| cairosvg | 2.7.1 | Растр схем и карт |
| psutil | 6.1.0 | Локальные метрики процесса |
| python-multipart | 0.0.17 | Загрузка файлов |

Миграции схемы — свой код в `backend/app/migrations.py`, без Alembic. Три URL SQLAlchemy (`DATABASE_URL`, `DIAGRAMS_DATABASE_URL`, `WAREHOUSE_DATABASE_URL`) в Compose обычно смотрят в одну базу `inventory`.

Фоновые циклы того же процесса: принтеры, ping, снимок дашборда, очередь индексации WikiRAG, LLM, Bitrix, бэкап.

### Фронтенд

| Технология | Версия | Роль |
|------------|--------|------|
| React | 19 | SPA |
| React DOM | 19 | Рендер |
| TypeScript | 5.9 | Типы |
| Vite | 8 | Сборка `tsc -b && vite build` |
| React Router | 7 | Маршруты панели |
| Tailwind CSS | 4, плагин `@tailwindcss/vite` | Стили |
| Chart.js + react-chartjs-2 | 4 / 5 | Графики дашборда и аудита |
| React Flow | 11 | Карта сети и схемы |
| html-to-image | 1.11 | Экспорт картинки |
| Onest, JetBrains Mono | Fontsource | Интерфейсный и моноширинный шрифт |
| ESLint | 9 | Линт |
| Vitest, Testing Library, jsdom | 3 / 16 / 26 | Тесты UI |
| Playwright | 1.52 | E2E, `npm run test:e2e` |

HTTP-клиент один: `frontend/src/api/client.ts` (CSRF, таймауты, повтор идемпотентных GET). Поток ответа WikiRAG идёт через SSE (`text/event-stream`), не через отдельный сокетный сервер чата.

### База данных

Векторная база в проекте одна: **PostgreSQL 16 с расширением pgvector**. Образ Compose — `pgvector/pgvector:pg16`.

Отдельных Chroma, Qdrant, Milvus, Weaviate, FAISS, Pinecone, Elasticsearch и Redis нет. Пакет `pgvector` для Python тоже не ставится: приложение ходит в расширение обычным SQL через SQLAlchemy и asyncpg.

В той же базе лежат инвентарь, заявки, склад, сеть, аудит, пользователи и чанки WikiRAG. Полнотекстовый поиск — встроенный PostgreSQL FTS, не внешний поисковый движок. Дополнительно миграция включает `pg_trgm` для общего поиска панели (`search_documents`, GIN по `tsvector`).

Параметры Postgres в Compose: `max_connections=160`, `jit=off`, `work_mem=4MB`. Порт наружу по умолчанию `127.0.0.1:5433`.

### WikiRAG

WikiRAG — локальный контур «документы → чанки → поиск → ответ модели». Модель и эмбеддинги живут снаружи контейнера: Ollama, LM Studio или другой OpenAI-совместимый сервер. Панель к ним ходит по HTTP.

**Что индексируется.** Файлы библиотеки: `.txt`, `.md`, `.csv`, `.pdf`, `.docx`, `.xlsx`. Картинки хранятся, текст из них не извлекается. `.doc` и `.xls` для индекса не разбираются. PDF читает `pypdf`. DOCX и XLSX разбираются своим кодом по XML, без python-docx и openpyxl. Исходники лежат в томе `WIKI_RAG_DIR` (`/data/wiki_rag_docs`).

**Нарезка.** Документ режется по структуре разделов. Размер чанка по умолчанию 1500 символов, перекрытие 300. У чанка сохраняются файл, номер, границы текста, вид источника и, для строк парка, hostname.

**Эмбеддинги.** Текст чанка уходит в модель эмбеддингов:

- сначала OpenAI-совместимый `POST /v1/embeddings`;
- для Ollama запасной путь: `POST /api/embed`, затем `POST /api/embeddings`.

Модель по умолчанию в конфиге приложения — `bge-m3`, размерность 1024. В `docker-compose.yml` для контейнера заданы `nomic-embed-text` и 768. Рабочая пара — та, что выставлена в **Настройки → LLM** или в `WIKI_RAG_EMBED_MODEL` / `WIKI_RAG_EMBED_DIMS`. Размерность колонки должна совпасть с выходом модели: при смене модели колонку `embedding_vec` пересоздают и документы индексируют заново.

**Где лежат векторы.**

| Место | Тип | Назначение |
|-------|-----|------------|
| `wiki_rag_chunks.embedding` | `TEXT`, JSON-массив | Запасная копия вектора |
| `wiki_rag_chunks.embedding_model` | строка | Какой моделью посчитан чанк |
| `wiki_rag_chunks.embedding_vec` | `vector(N)` pgvector | Рабочий индекс поиска |
| `wiki_rag_chunks.search_vector` | `TSVECTOR` | Русский полнотекст |

При старте приложение выполняет `CREATE EXTENSION IF NOT EXISTS vector`. Индекс сходства — HNSW с `vector_cosine_ops`. Если HNSW не создался, ставится IVFFlat (`lists = 100`). Поиск: оператор `<=>`, оценка `1 - cosine distance`. Если pgvector недоступен, семантический поиск считает косинус уже в Python по JSON-векторам. Если молчат и эмбеддинги, остаётся лексический поиск.

**Как ищется ответ.** Гибридный поиск, три списка:

1. Семантика: ближайшие чанки в pgvector.
2. Лексика: `search_vector @@ plainto_tsquery('russian', вопрос)`, ранжирование `ts_rank_cd`.
3. Точное совпадение токенов и имени файла.

Списки склеиваются Reciprocal Rank Fusion (`1 / (60 + место)`), затем детерминированный пересчёт и соседние чанки того же файла. По умолчанию в ответ уходит `top_k = 8`. Лексика работает и когда модель эмбеддингов выключена.

**Чат и агент.** Генерация — `POST /v1/chat/completions`. Провайдер определяется по URL: Ollama (`11434`), LM Studio (`1234`) или иной OpenAI-совместимый сервер. Compose по умолчанию указывает `http://host.docker.internal:11434/v1` и модель `qwen2.5:7b`. В конфиге приложения без Docker по умолчанию `qwen2.5:3b-instruct` и `http://127.0.0.1:1234/v1`. Таймаут 300 с. Для Ollama в запрос добавляются `num_predict` и `num_ctx`.

Два режима чата:

- **Вопрос** — поиск по базе и ответ модели по найденным фрагментам.
- **Агент** — сервер сам выбирает инструменты и собирает ответ по фактам. Инструменты: `survey_wiki`, `search_wiki`, `search_computers`, `get_computer`, `search_software_catalog`, `search_printers`, `search_warehouse`, `search_tickets`, `get_ticket`, `get_network_device`, `query_corax`, `get_risk_overview`. Запись в заявку возможна только явным `append_ticket_note`. Статус заявки агент не меняет.

Живой парк (компьютеры, принтеры, склад, заявки) агент читает из PostgreSQL напрямую. Векторный поиск для этого не обязателен: эмбеддинги нужны документам библиотеки.

### Агенты на машинах

| Агент | Технология | Что делает |
|-------|------------|------------|
| Windows | C++ , один `CORAX-Agent.exe`, Win7 / Win10 / Win11 | Трей, инвентарь по запросу панели, Assist, токен в DPAPI, TLS 1.2+ |
| Linux | Bash ZIP, `corax_send.sh` | Инвентарь и задания аудита по allowlist, без свободной оболочки |

Панель на Linux/Docker не компилирует Windows-агент: она штампует URL и токен в готовый `CORAX-Agent.template.exe`. Сборка EXE — MSVC и CMake на Windows.

### Интеграции

| Система | Как подключена |
|---------|----------------|
| LDAP / Active Directory | `ldap3` |
| Bitrix24 | Входящий вебхук, бот `imbot.v2`, заявки из чата |
| GLPI | HTTP-клиент, связка компьютеров и заявок |
| Zabbix | Чтение мониторинга |
| SNMP | Принтеры и сетевые устройства, `puresnmp` |
| llama.cpp на хосте аудита | Prometheus-метрики `llama-server`, управление unit через Linux-агент |
| Wake-on-LAN | Очередь на хосте: UDP из контейнера в LAN сам не уходит |

### Тесты

| Набор | Инструмент |
|-------|------------|
| API и доменная логика | pytest 8.3.4, pytest-asyncio 0.24.0 |
| Интерфейс | Vitest |
| Сквозные сценарии | Playwright |

`npm test` гоняет pytest и Vitest и требует Postgres из Compose.

### Чего в стеке нет

Redis, Celery, RabbitMQ, Kafka, отдельный nginx, Kubernetes, Alembic, отдельный процесс векторной БД, облачные эмбеддинги как обязательная зависимость. LLM можно поставить на ту же машину или на соседний хост в LAN; в образ панели модель не входит.

Карта репозитория: [АРХИТЕКТУРА_ПРОЕКТА.md](АРХИТЕКТУРА_ПРОЕКТА.md) · [docs/architecture.md](docs/architecture.md). Переменные: [docs/config.md](docs/config.md).

---

## Быстрый старт

```bash
git clone https://github.com/TimaPelmesh/Corax.git
cd Corax
npm run docker:up
```

Откройте `http://ВАШ-LAN-IP:3000/` · первый вход `admin` / `admin123` — API остаётся заблокированным, пока не смените пароль.

Первая сборка образа занимает несколько минут. Дальнейшие `docker:up` не пересобирают без изменений в исходниках. Стек рассчитан на годы **без обязательного** `git pull`: образ можно заморозить, данные живут в томах, контейнеры поднимаются после перезагрузки. Обновление с GitHub опционально (`./update.sh`).

Для агентов в LAN задайте `CORAX_ADVERTISE_HOST` и `CORS_ORIGINS` в `backend/.env`, затем `npm run docker:restart`. Бандл агента собирайте с LAN-IP, не с `127.0.0.1`.

---

## Надёжность и обновления

- `restart: unless-stopped` — панель и Postgres возвращаются после перезагрузки хоста  
- Данные в томах `corax_pgdata`, `corax_data`, `corax_backups` (`docker:down` их не удаляет)  
- `/api/v1/health` — живость процесса, `/api/v1/health/ready` — готовность Postgres  
- Снимки БД: **Настройки → База данных**; перед `update.sh` сделайте бэкап  
- UI повторяет идемпотентные GET при кратком обрыве и показывает баннер, если API недоступен  

**Про год без правок:** замороженный образ на LAN обычно живёт. Пересборка «через год» и интеграции Bitrix/GLPI/LLM — уже зона сопровождения (дрейф base-образов и чужих API). Подробнее: [docs/docker.md](docs/docker.md).

---

## Безопасность (LAN)

- Пароли — bcrypt. JWT панели версионируется: выход и смена пароля отзывают старые сессии  
- Токены агентов — HMAC (перец в `backend/.env`); общий токен не перезапишет чужой ПК при расхождении MAC/serial  
- CSRF для cookie-сессий; лимиты на логин и инвентарь агента; HTML в заметках санитизируется  
- OpenAPI в production выключен, пока не задано `ENABLE_OPENAPI=true`  
- Наблюдатель не получает SNMP community и клиентские секреты портала `/h`  
- Windows-агент: токен в DPAPI, TLS ≥ 1.2  

Подробнее: [SECURITY.md](SECURITY.md) · [docs/threat-model.md](docs/threat-model.md) · [docs/config.md](docs/config.md).

---

## Команды

| Команда | Назначение |
|---------|------------|
| `npm run docker:up` | единственный поддерживаемый запуск |
| `npm run docker:rebuild` | принудительная пересборка образа |
| `npm run docker:ps` / `logs` / `restart` / `down` | статус, логи, перезапуск, останов |
| `./update.sh` | опционально `git pull` + то же, что `docker:up` |
| `npm test` | pytest + Vitest (нужен Postgres из Compose) |

---

## Документация

| Документ | О чём |
|----------|--------|
| [GETTING_STARTED.md](GETTING_STARTED.md) | Установка |
| [docs/docker.md](docs/docker.md) | Compose, тома, freeze образа |
| [docs/agents.md](docs/agents.md) | Windows / Linux агенты |
| [docs/config.md](docs/config.md) | Переменные окружения |
| [docs/architecture.md](docs/architecture.md) | Архитектура (EN) |
| [АРХИТЕКТУРА_ПРОЕКТА.md](АРХИТЕКТУРА_ПРОЕКТА.md) | Карта репозитория (RU) |
| [docs/threat-model.md](docs/threat-model.md) | Модель угроз |
| [SECURITY.md](SECURITY.md) | Политика безопасности |
| [CHANGELOG.md](CHANGELOG.md) | История релизов |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Разработка и тесты |

**Автор:** Timur Ivanov · **Лицензия:** [GNU GPL v3](LICENSE) · © 2026
