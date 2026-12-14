# Architecture

CORAX **1.5.0** is a self-hosted LAN operations panel: fleet inventory, tickets, warehouse, network/floor maps, printers, Linux server audit, WikiRAG, and light remote Assist.

It is **not** an antivirus/EDR and **not** a full GLPI/Zabbix replacement.

Russian quick map of the tree: [`../АРХИТЕКТУРА_ПРОЕКТА.md`](../АРХИТЕКТУРА_ПРОЕКТА.md).  
Threat model: [`threat-model.md`](threat-model.md) · [`../SECURITY.md`](../SECURITY.md).

## Runtime shape

```text
Browser SPA  ──HTTP/WS──►  FastAPI (one Uvicorn process)
                              │
                              ├── PostgreSQL 16 + pgvector
                              ├── Windows agent (C++ EXE)
                              └── Linux agent (bash ZIP)
```

Docker Compose services: `db`, `app`, `db-backup`. Supported install path: `npm run docker:up` only ([`../GETTING_STARTED.md`](../GETTING_STARTED.md)).

| Constraint | Why it matters |
|------------|----------------|
| Single Uvicorn worker | Assist / map / LLM live state is **in-process memory** |
| One app container | Panel JWT, agent pepper, LDAP/Bitrix/GLPI, SNMP, WinRM, SSH share one OS process |
| Startup SQL migrations | `backend/app/migrations.py` runs in lifespan; no Alembic downgrade path |
| Three SQLAlchemy engines | Historical inventory/diagrams/warehouse split; Compose usually points all three at one DB |

## Frontend API layer

Stable import path for UI code: `from '../api'` (barrel [`frontend/src/api.ts`](../frontend/src/api.ts)).

| Module | Responsibility |
|--------|----------------|
| `frontend/src/api/client.ts` | Fetch wrapper: CSRF, timeouts, idempotent GET retry, error sanitization |
| `frontend/src/api/types.ts` | Shared DTOs |
| `frontend/src/api/ws.ts` | WebSocket URL helpers |
| `frontend/src/api/wikiragStream.ts` | WikiRAG SSE |
| `frontend/src/api/endpoints.ts` | `api` methods + `normalizeDashboardSummary` |

Do not grow a second HTTP client. Add methods in `endpoints.ts` and types in `types.ts`.

## Backend layout

- Entry: `backend/app/main.py` (routers, CSRF, rate limits, SPA static in production)
- Config: `backend/app/config.py` ← `backend/.env`
- Domain-heavy modules next to routers: `glpi_client.py`, `wikirag_*.py`, `risk_engine.py`, `assist_hub.py`, install helpers
- API prefix: `/api/v1` (legacy `/api` still mounted; see `MIGRATION.md`)

## Agents

- **Windows:** `agent/cpp` → `CORAX-Agent.exe` (tray, on-demand inventory, Assist, DPAPI-sealed token, TLS 1.2+). **Not compiled in CI** — CI only covers panel bundling logic.
- **Linux:** bash ZIP / `corax_send.sh` for inventory and/or audit jobs (allowlisted actions, no free shell).

## Longevity notes

- Freezing `corax:local` and named volumes is the supported “leave it alone” path.
- Rebuilding a year later can drift: floating base image tags, unpinned transitive wheels, Bitrix/GLPI/Ollama API changes.
- External integrations fail before the core CRUD stack does if nobody maintains the panel.

## Related docs

- [`docker.md`](docker.md) · [`agents.md`](agents.md) · [`config.md`](config.md) · [`ui-conventions.md`](ui-conventions.md)
- [`../CONTRIBUTING.md`](../CONTRIBUTING.md) · [`../CHANGELOG.md`](../CHANGELOG.md)
