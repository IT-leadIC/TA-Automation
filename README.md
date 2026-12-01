# LeadIC Recruit

AI-assisted recruitment and hiring automation platform for LeadIC Design Pvt. Ltd. (VLSI / semiconductor design services).

**Status (2026-12-01):** all 15 phases built and merged; every CI job green. Ready to install on LeadIC's server (docs/08), after the decisions in [docs/09](docs/09-PRODUCTION-CHECKLIST.md) and [docs/13](docs/13-HANDOVER.md) §3.

| Document | Contents |
|---|---|
| [docs/01-ARCHITECTURE.md](docs/01-ARCHITECTURE.md) | Architecture, stack and justification, AI layer, matching, dedupe, connectors, comms |
| [docs/02-DATABASE.md](docs/02-DATABASE.md) | Data model, ER diagrams, relationships, indexes |
| [docs/03-INTEGRATIONS.md](docs/03-INTEGRATIONS.md) | Third-party integrations, approvals needed, **setup instructions (§6)** |
| [docs/04-SECURITY-DEPLOYMENT.md](docs/04-SECURITY-DEPLOYMENT.md) | Security controls, DPDP support, security review, processors |
| [docs/05-ROADMAP.md](docs/05-ROADMAP.md) | 15-phase plan and progress checklist |
| [docs/06-DECISIONS.md](docs/06-DECISIONS.md) | Architecture decisions (ADRs), assumptions, questions and answers |
| [docs/07-TEST-PLAN.md](docs/07-TEST-PLAN.md) | Test strategy, traceability, acceptance scripts, latest results |
| [docs/08-DEPLOYMENT.md](docs/08-DEPLOYMENT.md) | **Installing on the Windows Server**, backups, recovery, updates |
| [docs/09-PRODUCTION-CHECKLIST.md](docs/09-PRODUCTION-CHECKLIST.md) | Production readiness checklist |
| [docs/10-ADMIN-GUIDE.md](docs/10-ADMIN-GUIDE.md) | Administrator guide |
| [docs/11-USER-GUIDE.md](docs/11-USER-GUIDE.md) | Guide for recruiters and managers |
| [docs/12-API-REFERENCE.md](docs/12-API-REFERENCE.md) | API reference (generated from the code) |
| [docs/13-HANDOVER.md](docs/13-HANDOVER.md) | Deliverables, what is not built and why, open decisions, maintenance |

Stack: Python 3.13 · FastAPI · PostgreSQL 17 (pgvector) · Redis + Celery · React 19 + TypeScript + Vite · Mantine · Claude API · Docker Compose · Caddy.

## Repository layout

```
backend/    FastAPI app (app/), Alembic migrations (alembic/), tests (tests/unit, tests/integration)
frontend/   React SPA (src/), Vitest tests (src/**/*.test.tsx), Playwright E2E (e2e/), Caddyfile
backend/scripts/  e2e_seed.py, perf_check.py, api_reference.py (docs/12), junit_annotations.py
deploy/     docker-compose.yml (production), docker-compose.dev.yml (local PostgreSQL + Redis),
            generate-env.sh, update.sh, backup/ (backup, restore test, recovery, cron)
docs/       documents 01-13 listed above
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
| API reference | after API changes: `.venv\Scripts\python scripts\api_reference.py` (rewrites docs/12; a test checks it) |
| API types | after API changes: `.venv\Scripts\python -m app.cli export-openapi --out ..\frontend\openapi.json`, then `npm run api:types` |

CI (`.github/workflows/ci.yml`) runs all of these, including the integration suite against PostgreSQL 17 + pgvector, on every push.

The integration suite **drops and recreates the schema** of `TEST_DATABASE_URL`, and refuses to run unless the database name ends in `_test`.

## Production

Follow [docs/08-DEPLOYMENT.md](docs/08-DEPLOYMENT.md): Ubuntu VM on the Windows Server, `deploy/generate-env.sh`, `docker compose --env-file ../.env up -d --build`, `create-admin`, then backups with `deploy/backup/`. Updates: `deploy/update.sh` (with `--rollback`).
