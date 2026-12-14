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

Одна команда поднимает всё: `npm run docker:up`. Нет второго API-процесса, нет Redis, нет микросервисной нарезки.

| Часть | Роль |
|-------|------|
| FastAPI + Uvicorn (один worker) | API панели, агенты, задания аудита, WebSocket |
| PostgreSQL 16 (pgvector) | Инвентарь, заявки, аудит, векторы WikiRAG |
| React 19, Vite, TypeScript | SPA; API-клиент разрезан на `frontend/src/api/*` |
| Docker Compose | `db`, `app`, `db-backup` |
| Windows-агент | C++ `CORAX-Agent.exe` (трей, Assist, DPAPI) |
| Linux-агент | Bash ZIP, общий токен / `corax_send.sh` |

Карта репозитория: [АРХИТЕКТУРА_ПРОЕКТА.md](АРХИТЕКТУРА_ПРОЕКТА.md) · [docs/architecture.md](docs/architecture.md).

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
