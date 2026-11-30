# LeadIC Recruit

AI-assisted recruitment and hiring automation platform for LeadIC Design Pvt. Ltd. (VLSI / semiconductor design services).

**Current status:** Phase 1 approved 2026-11-30. **Phase 2 (foundation) complete, CI green**: sign-in with two-step verification, roles and permissions, user administration and the audit log. Browser end-to-end tests still need the full stack running (see [docs/05-ROADMAP.md](docs/05-ROADMAP.md)).

| Document | Contents |
|---|---|
| [docs/01-ARCHITECTURE.md](docs/01-ARCHITECTURE.md) | Environment findings, architecture, stack and justification, AI layer, matching, dedupe, connectors, comms |
| [docs/02-DATABASE.md](docs/02-DATABASE.md) | Data model, ER diagrams, relationships, indexes |
| [docs/03-INTEGRATIONS.md](docs/03-INTEGRATIONS.md) | Third-party APIs, approval dependencies, fallbacks, questions for providers |
| [docs/04-SECURITY-DEPLOYMENT.md](docs/04-SECURITY-DEPLOYMENT.md) | Security controls, DPDP support, server, network, backups, DR |
| [docs/05-ROADMAP.md](docs/05-ROADMAP.md) | 15-phase plan, estimates, risks, progress checklist |
| [docs/06-DECISIONS.md](docs/06-DECISIONS.md) | ADRs, assumptions, open questions |

Stack: Python 3.13 · FastAPI · PostgreSQL 17 (pgvector) · Redis + Celery · React 19 + TypeScript + Vite · Mantine · Claude API · Docker Compose · Caddy.

## Repository layout

```
backend/    FastAPI app (app/), Alembic migrations (alembic/), tests (tests/unit, tests/integration)
frontend/   React SPA (src/), Vitest tests (src/**/*.test.tsx), Playwright E2E (e2e/), Caddyfile
deploy/     docker-compose.yml (production), docker-compose.dev.yml (local PostgreSQL + Redis)
docs/       architecture, database, integrations, security, roadmap, decisions
```

## Development setup (Windows)

Prerequisites: Git, Node.js 22+, Python launcher (`py`), and **Docker Desktop with WSL2** for the database.

```bat
:: 1. Local PostgreSQL + Redis (127.0.0.1 only)
docker compose -f deploy\docker-compose.dev.yml up -d

:: 2. Backend (uv downloads Python 3.13 into backend\.venv)
cd backend
py -m uv sync
set APP_ENV=development
set SECRET_KEY=dev-only-secret-key-change-me-0123456789
set ENCRYPTION_KEYS=k1:<generate, see .env.example>
set DATABASE_URL=postgresql+psycopg://recruit:recruit-dev@127.0.0.1:55432/leadic_recruit_dev
.venv\Scripts\alembic upgrade head
.venv\Scripts\python -m app.cli create-admin --email you@leadic.example --name "Your Name"
.venv\Scripts\uvicorn app.asgi:app --reload --port 8000

:: 3. Frontend (separate terminal) -> http://localhost:5173
cd frontend
npm install
npm run dev
```

In development, emails (invitations, password resets) are not sent. They are saved as `.eml` files in `backend\var\outbox\`; open one to use its link.

## Checks

| What | Command |
|---|---|
| Backend unit tests | `cd backend && .venv\Scripts\python -m pytest tests\unit` |
| Backend integration tests | set `TEST_DATABASE_URL=postgresql+psycopg://recruit:recruit-dev@127.0.0.1:55432/leadic_recruit_test`, then `.venv\Scripts\python -m pytest` |
| Backend lint / types / security | `ruff check app tests alembic` · `mypy app` · `bandit -r app` · `pip-audit --skip-editable` |
| Frontend | `npm run typecheck` · `npm run lint` · `npm test` · `npm run build` |
| End-to-end | with backend + `npm run dev` running: `npx playwright install chromium` once, then `npm run e2e` |
| API types | after API changes: `.venv\Scripts\python -m app.cli export-openapi --out ..\frontend\openapi.json`, then `npm run api:types` |

CI (`.github/workflows/ci.yml`) runs all of these, including the integration suite against PostgreSQL 17 + pgvector, on every push.

The integration suite **drops and recreates the schema** of `TEST_DATABASE_URL`, and refuses to run unless the database name ends in `_test`.

## Production

See [docs/04-SECURITY-DEPLOYMENT.md](docs/04-SECURITY-DEPLOYMENT.md). In short, on the Ubuntu VM: copy `.env.example` to `.env`, fill in every secret, then `cd deploy && docker compose --env-file ../.env up -d --build`, then `docker compose exec api docker-entrypoint.sh cli create-admin --email … --name "…"`.
