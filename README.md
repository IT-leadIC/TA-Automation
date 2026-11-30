# LeadIC Recruit

AI-assisted recruitment and hiring automation platform for LeadIC Design Pvt. Ltd. (VLSI / semiconductor design services).

**Current status:** Phase 1 (architecture and planning) **approved 2026-11-30**. Phase 2 (foundation) is next. No application code yet.

| Document | Contents |
|---|---|
| [docs/01-ARCHITECTURE.md](docs/01-ARCHITECTURE.md) | Environment findings, architecture, stack and justification, AI layer, matching, dedupe, connectors, comms |
| [docs/02-DATABASE.md](docs/02-DATABASE.md) | Data model, ER diagrams, relationships, indexes |
| [docs/03-INTEGRATIONS.md](docs/03-INTEGRATIONS.md) | Third-party APIs, approval dependencies, fallbacks, questions for providers |
| [docs/04-SECURITY-DEPLOYMENT.md](docs/04-SECURITY-DEPLOYMENT.md) | Security controls, DPDP support, server, network, backups, DR |
| [docs/05-ROADMAP.md](docs/05-ROADMAP.md) | 15-phase plan, estimates, risks, progress checklist |
| [docs/06-DECISIONS.md](docs/06-DECISIONS.md) | ADRs, assumptions, open questions |

Planned stack: Python 3.13 · FastAPI · PostgreSQL 17 (pgvector, pg_trgm) · Redis + Celery · React + TypeScript + Vite · Mantine · Claude API · Docker Compose · Caddy.
