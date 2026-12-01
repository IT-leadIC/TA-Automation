# 13 · Handover

For: LeadIC management, the IT administrator, and any developer who maintains LeadIC Recruit after delivery. Status on 2026-12-01: all 15 phases built, tested in CI, and merged; **not yet installed** on LeadIC's server.

## 1. Deliverables (specification §25)

| # | Deliverable | Where |
|---|---|---|
| 1 | Application source code | this repository (`backend/`, `frontend/`, `deploy/`) |
| 2 | System architecture documentation | docs/01, decisions in docs/06 (24 ADRs) |
| 3 | Database schema and ER diagram | docs/02; 11 Alembic migrations in `backend/alembic/versions` |
| 4 | API documentation | docs/12 (181 endpoints, generated from the code and checked by a test); `frontend/openapi.json` |
| 5 | Frontend and backend implementation | React + TypeScript SPA; FastAPI + PostgreSQL + Redis/Celery |
| 6 | AI integration modules | `backend/app/modules/ai` (Claude provider with redaction, budget and audit; a built-in mock), matching in `modules/matching` |
| 7 | Candidate sourcing connectors | `modules/sourcing`: Boolean search builder, spreadsheet and resume imports, mock connectors; live APIs await providers (docs/03) |
| 8 | Centralised candidate database | `modules/talent` |
| 9 | Duplicate management | `modules/dedupe`: detection, review, merge and reverse |
| 10 | Candidate rediscovery engine | matching against the existing database on every requirement (`modules/matching`) |
| 11 | Recruitment workflow automation | pipeline, approvals, interviews, offers (`modules/hiring`), notifications and reminders (`modules/notifications`) |
| 12 | Dashboards and reports | `modules/reports`; three dashboards, nine reports, Excel/CSV |
| 13 | Automated test suite | 133 unit test functions, 65 PostgreSQL integration tests, 52 frontend tests, browser journey with accessibility checks, performance check, production-stack test (docs/07) |
| 14 | Docker configuration | `deploy/docker-compose.yml`, `backend/Dockerfile`, `frontend/Dockerfile`, `frontend/Caddyfile` |
| 15 | Internal server deployment guide | docs/08 |
| 16 | Environment configuration template | `.env.example`, `deploy/generate-env.sh` |
| 17 | Backup and restoration documentation | docs/08 §7, scripts in `deploy/backup` |
| 18 | Admin and recruiter user guides | docs/10 (administrators), docs/11 (recruiters and managers) |
| 19 | Integration setup instructions | docs/03 §6 |
| 20 | Production readiness checklist | docs/09 |

## 2. What is not built, and why

Nothing in the specification was silently dropped. These parts depend on outside approval or were deliberately left manual:

| Item | Reason | What exists instead |
|---|---|---|
| Live Naukri, LinkedIn and Weekday APIs | No confirmed API access for LeadIC (docs/03 §4 questions); the specification forbids inventing endpoints or scraping | Boolean search strings, file and resume imports, mock connectors for testing |
| WhatsApp Business API | Needs Meta verification, a number and approved templates | Messages prepared in LeadIC, sent from WhatsApp, logged |
| Gmail / Microsoft Graph, Microsoft SSO | LeadIC uses GoDaddy email (Q3, Q13) | GoDaddy SMTP/IMAP per recruiter |
| Automatic sending of candidate reminders | The specification requires recruiters to approve outreach by default | Reminder drafts prepared automatically for the recruiter |
| Offer letter documents | The specification asks for offers to be tracked | Full offer and joining tracking |
| Semantic (embedding) search | Deferred (roadmap 6b); the keyword, skill-alias and scored matching meets the need at current volumes | Full-text search with VLSI skill aliases and explainable scoring |
| Per-recruiter targets screen, drag-and-drop board, scheduled report emails, staff WhatsApp/SMS alerts | Lower priority | Default targets on the Team dashboard (per person through the API); board with buttons; downloads; in-app and email notifications |

## 3. Decisions and information still needed from LeadIC

| # | Needed | Blocks |
|---|---|---|
| Q7 | Retention period for inactive candidates (suggested 24 months + 30 days to answer), confirmed by the legal adviser | Switching on retention |
| Q12 | Windows Server details (version, Hyper-V, CPU/RAM/disk, administrator) | Installation |
| Q4 | A LeadIC owner accepts Anthropic's terms and creates the API key | Using Claude instead of built-in rules |
| — | Providers' answers on API access and data reuse (docs/03 §4) | Live sourcing connectors |
| — | Two people to hold the sealed secrets | Installation |

Everything else in docs/09 can be done during installation.

## 4. Keeping it healthy

| Who | How often | What |
|---|---|---|
| IT | daily (automatic) | backup at 01:30; check the Company dashboard health panel weekly |
| IT | monthly | restore test result; `deploy/update.sh` for security updates of the containers |
| IT | yearly | rehearse a full recovery on a spare VM (docs/08 §7) |
| Administrator | weekly / on change | data requests, leavers, roles (docs/10 §9) |
| Developer | on every change | keep CI green; regenerate `frontend/openapi.json` and docs/12 when the API changes; add a migration for any model change |

## 5. For the next developer

- Start with `CLAUDE.md` and README, then docs/01, docs/02 and docs/06 (the decisions explain why things are the way they are).
- Every change runs the full CI (`.github/workflows/ci.yml`): lint, types, security lint, dependency audits, unit and integration tests, frontend tests, the browser journey with accessibility checks, the performance check and the production-stack backup/restore test. A unit test fails if an API route lacks a permission check, if the database drifts from the migrations, or if docs/12 is out of date.
- Server rules that must not be weakened: permissions checked on the server; contact details and CTC scoped (ADR-017); AI only on redacted text (ADR-016); no candidate outreach without the approval rules (ADR-021); uncertain duplicates never merged automatically; no scraping or invented provider APIs.
