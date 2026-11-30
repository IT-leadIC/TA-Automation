# CLAUDE.md — LeadIC Recruit

Read `docs/05-ROADMAP.md` (progress checklist) and `docs/06-DECISIONS.md` (ADRs, open questions) at the start of every session. Update both when a phase, decision or answer changes.

## Project rules
- Work phase by phase. Do not start a phase until the previous phase's checklist is ticked and its tests pass.
- Candidate master (`candidates`) is separate from per-requirement journeys (`candidate_applications`). Never store requirement-specific status on the master.
- Never delete history: status history, merge history, AI results and audit logs are append-only.
- AI never makes final decisions (reject, merge uncertain duplicates, send messages requiring approval, submit, evaluate, offer). Enforce on the server, not only in the UI.
- Scores are deterministic from structured data plus admin weights; the LLM extracts and explains only.
- Redact PII before any external AI call; never send or use protected characteristics.
- Do not invent external API endpoints or capabilities. Connectors start in mock/assisted/file-import mode; live code only from official docs after approval. No LinkedIn scraping.
- Secrets only via environment/secret files; nothing hard-coded. Every schema change is a new Alembic migration.
- Default Claude model `claude-opus-5-5` via the official `anthropic` SDK with structured outputs; per-task model is admin-configurable.

## Working notes (dev PC)
- No `uv` on PATH: use `py -m uv sync` in `backend/`; run tools from `backend/.venv/Scripts/`. Do not call bare `python` (it opens the Windows Store stub and hangs).
- Docker is not installed yet (needs a Windows admin), so PostgreSQL integration tests and Playwright E2E cannot run locally; CI runs them. Do not start ad-hoc database servers.
- TypeScript is pinned to 5.9 (typescript-eslint / openapi-typescript compatibility). Regenerate `frontend/src/api/schema.d.ts` after any API change (see README "Checks").
- Every new module: add its models import to `backend/app/models.py`, a new Alembic revision, permission codes in `permissions.py`, and nav entries in `frontend/src/layout/navigation.ts` (only for delivered pages).

## Related but separate projects (do not modify from here)
- `Desktop\leadic-hr-portal`: Node letter generator (offer/appointment letters).
- `Desktop\leadic-operations`: Flask/Postgres ops portal; source of the Docker/Caddy/backup conventions.
