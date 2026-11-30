# 01 · System Architecture — LeadIC Recruit

Status: **Phase 1 draft, awaiting approval** · Last updated: 2026-11-30

LeadIC Recruit is an AI-assisted recruitment and hiring platform for LeadIC Design Pvt. Ltd. It handles the full hiring cycle: requirement → sourcing → rediscovery → de-duplication → matching → screening → submission → interview → offer → joining. Recruiters and managers stay in control of every consequential decision.

---

## 1. Environment findings (Phase 1 inspection)

| Item | Finding | Consequence |
|---|---|---|
| Existing `leadic-hr-portal` | Node/Express + SQLite letter generator for one HR admin, with **uncommitted v2 work** | Not reused as a base. New platform lives in its own repository (`Desktop\leadic-recruit`). A later integration can pass "Offer accepted" data to the letter generator. |
| Existing `leadic-operations` | Flask + SQLAlchemy + **PostgreSQL 16 + Docker Compose + Caddy (HTTPS)** + scheduler container | **Company precedent.** The same operations model (Docker Compose, Postgres, Caddy, `.env` secrets, backup scripts) is reused so IT runs one familiar stack. |
| Dev machine | Windows 11 Home, 8 cores, 16 GB RAM, WSL2 available; Node 26, Python 3.14, Git | Docker Desktop (WSL2 backend) must be installed for Phase 2. Docker, PostgreSQL and Redis are **not installed** today. |
| Company email | Microsoft 365 admin center / Exchange shortcuts present; the ops portal uses GoDaddy IMAP | **Decided (Q3): GoDaddy mail via SMTP/IMAP** (ADR-014). Whether it is Microsoft 365 from GoDaddy is follow-up Q13. |
| Production server | **Windows Server (Q2)** | Ubuntu 24.04 VM on Hyper-V runs the Compose stack (ADR-013). Server details: Q12. |

## 2. Sizing assumptions (to be confirmed)

| Dimension | Assumption | Design headroom |
|---|---|---|
| Internal users | 10–40 (1–3 admins, 2–6 managers, rest recruiters) | 150 |
| Candidate master profiles | 50k in year 1 | 1M |
| Resumes / documents | ~100 GB over 5 years | Pluggable storage (local volume → S3-compatible MinIO) |
| Active requirements | 20–100 concurrently | 1,000 |
| Concurrent sessions | < 40 | 200 |

At this scale a single well-sized server with PostgreSQL handles search, similarity and analytics. **A separate search cluster (Elasticsearch/OpenSearch) is deliberately not used** (see ADR-004).

---

## 3. Architecture overview

```mermaid
flowchart LR
  subgraph LAN["LeadIC internal network / VPN"]
    U["Browser<br/>Admin · Manager · Recruiter"]
  end

  subgraph HOST["Internal server (Docker Compose)"]
    C["Caddy<br/>HTTPS, security headers,<br/>serves SPA static files"]
    API["API · FastAPI (uvicorn workers)<br/>REST /api/v1 · OpenAPI"]
    W1["Worker: default<br/>(notifications, comms, reports)"]
    W2["Worker: ai<br/>(Claude calls, rate-limited)"]
    W3["Worker: ingest<br/>(parsing, OCR, dedupe, embeddings)"]
    B["Scheduler<br/>(Celery beat)"]
    PG[("PostgreSQL 17<br/>+ pgvector + pg_trgm")]
    R[("Redis 7<br/>queue broker, cache, rate limits")]
    FS[("Document store<br/>encrypted volume")]
    AV["ClamAV<br/>upload scanning"]
    EG["Egress proxy<br/>(allow-list)"]
  end

  subgraph EXT["Approved external services"]
    AN["Anthropic Claude API"]
    MS["GoDaddy mail<br/>(SMTP send, IMAP replies)"]
    WA["WhatsApp Business<br/>Cloud API / BSP"]
    NK["Naukri (Resdex)"]
    LI["LinkedIn (RSC partner)"]
    WD["Weekday"]
  end

  U -- HTTPS --> C --> API
  API --> PG & R & FS
  API -- enqueue --> R
  R --> W1 & W2 & W3
  B --> R
  W1 & W2 & W3 --> PG & FS
  W3 --> AV
  W1 & W2 & W3 --> EG --> AN & MS & GM & WA & NK & LI & WD
```

Principles:

1. **The core works with no external service.** Every connector, AI task and channel can be switched off. Manual entry and file import always remain.
2. **Slow or external work happens in background jobs.** API requests never wait on Claude, Naukri or email. Jobs are idempotent and retried with backoff, and their status is visible in the UI.
3. **AI suggests, people decide.** AI writes structured data, scores and drafts into *suggestion* records. A named human approves anything consequential.
4. **Nothing historical is destroyed.** Status changes, merges and edits are append-only or snapshotted.
5. **Least data leaves the building.** PII is minimised before any external AI call (see §6.3).

---

## 4. Technology stack and justification

| Layer | Choice | Why | Rejected alternatives |
|---|---|---|---|
| Backend language | **Python 3.13** | Best ecosystem for document parsing (pypdf/pdfplumber, python-docx, Tesseract), fuzzy matching (RapidFuzz), local embeddings (sentence-transformers) and Excel (openpyxl). Matches `leadic-operations`. | Node/TypeScript: weaker parsing and ML libraries. Java/.NET: heavier for a small team. |
| API framework | **FastAPI** + Pydantic v2 | Typed request/response validation, automatic OpenAPI (used to generate the frontend client), async I/O for connector calls, mature. | Flask (used in ops portal): no built-in schema validation or OpenAPI; would need extra libraries. Django: admin is attractive, but DRF + async is clumsier and the ORM is weaker for complex SQL. |
| ORM / migrations | **SQLAlchemy 2.0** + **Alembic** | Explicit SQL control for search/similarity queries; versioned migrations. Same as ops portal. | SQLModel (thin layer, less mature); raw SQL only (no migration tooling). |
| Database | **PostgreSQL 17** with **pgvector**, **pg_trgm**, **unaccent**, full-text search | Relational integrity for the candidate↔requirement model; trigram similarity for names (dedupe); vector similarity for rediscovery; FTS for Boolean-style search, all in one database with one backup. | Separate Elasticsearch: extra service, backups and sync bugs; not needed at this scale (ADR-004). MySQL: no pgvector equivalent. |
| Queue / scheduler | **Redis 7** + **Celery 5** (+ beat) | Mature, supports retries, per-task rate limits (API quotas), routing to separate worker pools (AI vs ingest), periodic tasks. | RQ/ARQ: thinner retry/scheduling story. Postgres-based queue (Procrastinate): viable but less tooling; Redis is useful anyway for rate limiting and cache. |
| AI provider | **Anthropic Claude API** (official `anthropic` Python SDK) behind a provider interface | Structured outputs (`output_config.format` / `messages.parse`) give schema-validated JSON for JD and resume extraction; long context; Batches API (50% cost) for bulk re-scoring. | Hard-wiring one vendor: avoided by the interface (ADR-006). |
| Embeddings | **Local model** (sentence-transformers, e.g. `bge-small-en-v1.5`, 384-dim; final pick after evaluation in Phase 6) | Embedding every resume externally would send the whole talent pool outside the company. A local CPU model keeps it in-house and is fast enough at this scale. | External embedding APIs (privacy, recurring cost). |
| Frontend | **React 19 + TypeScript + Vite** single-page app | Rich interactive screens (pipeline board, duplicate compare, tables). Static build served by Caddy: no Node server in production. | **Next.js**: SSR/server components add a second server runtime with no benefit for an authenticated internal tool (ADR-003). Plain JS (current portals): does not scale to this UI size. |
| UI kit | **Mantine 9** + **TanStack Table** + **TanStack Query** + React Router 8 | Mantine ships accessible forms, date pickers, modals, notifications and charts in one coherent, maintained library; TanStack Table handles large virtualised candidate grids. | MUI (heavier, opinionated look); shadcn/ui (copy-in components: more code to own); Tailwind-only (slow for a data-heavy app). |
| API client | `openapi-typescript` generated types from FastAPI's schema | One source of truth; compile-time breakage when the API changes. | Hand-written types. |
| Reverse proxy | **Caddy 2** | Automatic HTTPS (internal CA or company certificate), simple config; already used by `leadic-operations`. | nginx (more config), IIS (Windows-only). |
| Virus scanning | **ClamAV** container | Resumes come from outside; every upload/import is scanned before parsing. | — |
| Document conversion | LibreOffice headless (`.doc`/`.rtf` → PDF/text), **Tesseract OCR** for scanned PDFs | Old Word formats and scanned resumes are common in Indian job-board downloads. | — |
| Testing | pytest (+ testcontainers Postgres), Vitest + Testing Library, **Playwright** E2E | Real Postgres in tests (pgvector/trigram behaviour cannot be mocked faithfully). | SQLite in tests: behaviour differs. |
| Packaging | **Docker Compose** | Same as ops portal; one command deploy; isolated network; DB never published. | Kubernetes: unjustified operational load for one server. |

Version pins are fixed by the lock files (`backend/uv.lock`, `frontend/package-lock.json`). As installed in Phase 2: FastAPI 0.165, SQLAlchemy 2.0, Celery 5, React 19.3, React Router 8.5, Mantine 9.8, TanStack Query 5, Vite 8, Vitest 5. **TypeScript is pinned to 5.9** because typescript-eslint and openapi-typescript do not yet support TypeScript 6/7. Revisit when they do.

---

## 5. Repository layout (monorepo)

```
leadic-recruit/
├─ backend/
│  ├─ app/
│  │  ├─ core/           config, security, db session, logging, errors, permissions
│  │  ├─ modules/        one package per bounded context (below): models, schemas, service, router
│  │  ├─ ai/             provider interface, Claude provider, prompts (versioned), PII redaction, evals
│  │  ├─ connectors/     base interface + naukri/, linkedin/, weekday/, file_import/, mock/
│  │  ├─ channels/       email (smtp/imap + .ics; graph only if Q13 allows), whatsapp, linkedin_assisted
│  │  ├─ matching/       feature extraction, scoring engine, retrieval (FTS + trigram + vector)
│  │  ├─ dedupe/         blocking keys, comparators, classifier, merge executor
│  │  └─ workers/        celery app, task routing, schedules
│  ├─ alembic/           migrations
│  └─ tests/             unit · integration · contract (connector mocks)
├─ frontend/
│  └─ src/  app shell, routes/, features/<context>/, components/, api/ (generated), lib/
├─ deploy/  docker-compose.yml, Caddyfile, backup/restore scripts, .env.example
└─ docs/
```

### Bounded contexts (backend modules)

| Module | Responsibility |
|---|---|
| `identity` | users, roles, permissions, sessions, MFA, password reset |
| `clients` | clients, client contacts, account history |
| `requirements` | job requirements, JD documents, skills, assignments, targets |
| `taxonomy` | skills, aliases, VLSI domains/subdomains, tools (shared vocabulary for parsing and matching) |
| `talent` | candidate master profiles, identifiers, sources, resumes, skills, employment, education, consent |
| `dedupe` | duplicate review cases, merge workflow, merge history |
| `pipeline` | applications, configurable stages, status history, screening, approvals |
| `interviews` | scheduling, rounds, interviewers, feedback |
| `submissions` / `offers` | client submissions, client feedback, offers, joining |
| `sourcing` | sourcing runs, connector jobs, imports, rediscovery |
| `comms` | templates, outbound/inbound messages, approvals, consent checks |
| `notifications` | in-app + email notifications, preferences |
| `reporting` | dashboards, MIS reports, exports |
| `admin` | settings, scoring profiles, AI settings, integrations, retention, audit log viewer |

---

## 6. AI service layer

### 6.1 Provider abstraction

```
AIProvider (interface)
  extract(task, input, schema) -> validated object      # JD parse, resume parse
  generate(task, input) -> text                         # summaries, drafts, questions
  explain(task, features) -> structured explanation     # match explanation
ClaudeProvider implements AIProvider (official SDK)
MockProvider  implements AIProvider (deterministic fixtures for tests and for "AI disabled")
```

Each **AI task** (e.g. `jd.parse`, `resume.parse`, `match.explain`, `comms.draft_email`, `screening.questions`) has:

- an administrator-configurable **model**, **effort level** and **enabled** flag;
- a **versioned prompt** stored in the repository (`ai/prompts/<task>/v3.md`). The version is recorded with every result;
- a **Pydantic output schema**, enforced through Claude structured outputs (`output_config.format`) and validated again on receipt;
- a **PII policy** (what may be sent);
- an **eval set** (golden JDs/resumes with expected extractions) run in CI with the mock provider and on demand with the real provider.

### 6.2 Model selection

| Task | Default | Notes |
|---|---|---|
| All tasks | `claude-opus-5-5` | Current default model ($4 / $20 per million input/output tokens). Thinking cannot be disabled on Opus 5.5; depth is set by **effort**: `low` for extraction, `medium` for explanations and drafts. |
| Admin-selectable cheaper options | `claude-sonnet-5-5` ($2 / $10), `claude-haiku-5-5` ($0.10 / $0.50 for prompts up to 100K tokens) | Available per task in **Admin → AI settings**. Switching high-volume resume parsing to a cheaper model is **a business decision** to make only after the eval set shows the quality holds. |
| Bulk re-scoring / backfill | Message Batches API | 50% cheaper, asynchronous. Suited to nightly rediscovery refreshes. |

Indicative cost (Opus 5.5; to be measured in Phase 6): resume parse ≈ 3k input + 1.5k output tokens ≈ **US$0.04**; match explanation ≈ 2.5k + 0.6k ≈ **US$0.02**. 10,000 resumes/month ≈ US$400 for parsing alone. This is why explanations are generated only for the top-N shortlist (§7), and why per-task model choice is configurable. A monthly **AI budget cap** with alerts is enforced by the `ai` worker.

### 6.3 Privacy controls for AI

- **Redaction before sending:** names, email addresses, phone numbers, street addresses, LinkedIn URLs, CTC figures, date of birth, photos and other identifiers are replaced with tokens (`[CANDIDATE]`, `[EMAIL_1]`). Contact details are extracted **locally** with deterministic parsers (regex + phone normalisation), not by the LLM. Only job-relevant content (skills, projects, employers, durations, education) is sent.
- **Protected characteristics** (gender, age, religion, caste, marital status, photo) are never sent, never extracted, and never used as scoring features.
- **Kill switch:** `AI_EXTERNAL_ENABLED=false` makes every task fall back to manual entry plus local parsing.
- **Gate:** external AI processing of candidate data starts only after LeadIC confirms the commercial agreement with Anthropic (data-processing terms, data-retention settings) — see Open Question Q4.
- Every AI call writes an `ai_analysis_results` row: task, model, prompt version, input hash (not raw input), output, token usage, cost, latency, requesting user.

### 6.4 What AI never does

AI never rejects a candidate, moves a candidate to a terminal stage, merges uncertain duplicates, sends a message that requires approval, submits to a client, records an interview evaluation, or releases an offer. Those actions are only available as human-confirmed UI/API actions, and server-side permission checks enforce this.

---

## 7. Matching and rediscovery engine

Scores must be **reproducible and explainable**, so the score is **computed deterministically** from structured data. The LLM's role is to (a) extract that structured data and (b) write the explanation. It does **not** invent the number.

```mermaid
flowchart TD
  A[Requirement activated] --> B[JD parsed → structured criteria<br/>(manager-reviewed)]
  B --> C1[1 · Internal retrieval<br/>FTS on skills/titles + trigram on tools<br/>+ pgvector kNN on resume embedding]
  B --> C2[2 · External sourcing runs<br/>per enabled connector · imports]
  C2 --> D[Ingest: scan → parse → identifiers → dedupe at ingest]
  C1 & D --> E[3 · Unified candidate set<br/>(one row per master profile)]
  E --> F[Feature scoring per criterion<br/>using active Scoring Profile weights]
  F --> G[Top-N → AI explanation + recommendation]
  G --> H[Ranked shortlist for recruiter review<br/>with history panel and verification flags]
```

**Scoring profile** (admin-configurable, versioned; each score stores the profile version):

| Component | Default weight | Computation |
|---|---|---|
| Mandatory skills | 40% | Matched mandatory skills ÷ total, using taxonomy aliases (e.g. "PT" ≈ "PrimeTime" ≈ "STA signoff tool") |
| Relevant experience | 25% | Relevant years vs. required range (piecewise; over-qualification is not penalised below the floor) |
| VLSI domain relevance | 15% | Exact subdomain = 1.0, same domain = 0.6, adjacent domain (configurable matrix) = 0.3 |
| Tools & technologies | 10% | Matched tools ÷ required tools (EDA vendor families normalised) |
| Preferred skills | 10% | Matched preferred ÷ total preferred |
| Semantic similarity | 0% by default | Optional tie-breaker from embeddings; admin can assign weight |

Output per candidate-requirement: overall score, component scores, matched/missing mandatory skills, preferred matches, experience assessment, domain match, **AI explanation**, **AI recommendation** (`strong_review`, `review`, `weak_match`; never "reject"), and **verification flags** (`stale_profile` > 6 months since verification, `contact_unverified`, `availability_unknown`, `previously_declined_offer`, `do_not_contact`).

**Rediscovery history panel:** for each internal candidate it shows previous requirements, clients, recruiters, statuses, interview feedback and screening notes, read from `candidate_applications` and its children. A fresh score is always computed; past selection does not raise the score.

---

## 8. Duplicate detection engine

1. **Blocking keys** (cheap candidate pairs): normalised email; E.164 phone; canonical LinkedIn slug; `(name trigram ≥ 0.6) AND (same current employer OR same graduation year+institute)`.
2. **Comparators:** email exact, phone exact, LinkedIn exact, Jaro-Winkler name similarity (RapidFuzz, with Indian name-order and initial handling), employer-history overlap, education overlap, resume-text MinHash similarity, skill-set Jaccard.
3. **Classifier:** a weighted rule model (transparent, tunable; can later be replaced with a trained model using reviewer decisions as labels) produces a confidence and a class:

| Class | Typical evidence | Default action |
|---|---|---|
| Exact match | Same email **or** same LinkedIn profile URL | At **ingest**, attach the new source/resume to the existing master instead of creating a new profile (configurable; logged; reversible). |
| High confidence | Same phone; or name ≥ 0.92 + same employer + same institute | Review case, highlighted. |
| Medium | Name ≥ 0.85 + 2 of employment/education/resume overlap | Review case. |
| Low | Weaker similarity | Shown only on request. |

4. **Merge executor** (human-approved only): selects the master, re-points every child row (sources, resumes, skills, applications, notes, communications, consents) to the master, sets the merged profile to `status='merged', merged_into_id=master`, and writes `candidate_merge_history` with a full JSON snapshot of both profiles and the list of moved row IDs. This makes an **unmerge** possible. Nothing is deleted. If both profiles had applications for the **same** requirement, both are kept and flagged for the recruiter to reconcile; they are never auto-collapsed.

---

## 9. External connector framework

Every source implements one interface. Capabilities are declared rather than assumed:

```
SourceConnector
  capabilities: {search, fetch_profile, fetch_resume, push_requirement, status_sync, outreach, webhooks}
  mode: disabled | mock | file_import | assisted | live
  generate_search(criteria) -> BooleanQuery + filters   # always available (AI/local)
  search(query) -> [ExternalProfileRef]                  # live only
  fetch(ref) -> RawProfile (+ resume)                    # live only, where permitted
  import_file(file) -> [RawProfile]                      # CSV/XLSX/ZIP of resumes
  health() -> status, quota usage
```

- **`assisted` mode** (available on day one for every platform): the system generates platform-specific Boolean strings and filters. The recruiter runs the search in Naukri/LinkedIn/Weekday under their own licence, then imports the results through the permitted export or by uploading resumes. Source references are kept.
- **`live` mode** is enabled per platform only after an approved API agreement and credentials exist. Endpoint code for a platform is written **only from that platform's official documentation** (no guessed endpoints).
- Per-connector quota tracking, rate limiting, circuit breaker and `integration_sync_jobs` health records feed the Admin integration-health panel and failure notifications.

Details and approval dependencies: [03-INTEGRATIONS.md](03-INTEGRATIONS.md).

---

## 10. Communication and approvals

- **Outbox pattern:** every outbound message is first a `communications` row (`draft → pending_approval → approved → queued → sent/failed`). The worker sends only `approved` rows, so a crash cannot double-send or skip approval.
- **Pre-send checks** (enforced server-side): candidate consent and channel opt-in, `do_not_contact`, quiet hours, per-recruiter and per-day volume limits, template approval status (WhatsApp templates must be pre-approved by Meta), and the configured approval rule.
- **Approval rules** (admin-configured): default = recruiter approves each message. Optional automation is limited to listed template types (e.g. interview reminders for already-confirmed interviews) and is logged.
- **Bulk sending** requires manager approval of the batch, with a hard cap per batch.
- **Inbound** (where supported): IMAP polling of the sending mailbox, matched by `Message-ID`/`In-Reply-To`; WhatsApp webhooks. Opt-out keywords ("STOP") set channel opt-out automatically.

## 11. Background jobs (initial catalogue)

| Job | Queue | Trigger |
|---|---|---|
| Scan → parse → identify → dedupe → embed resume | ingest | on upload/import |
| JD parse | ai | on JD upload |
| Rediscovery + scoring run | ai/ingest | on requirement activation, on demand, nightly refresh for active requirements |
| Connector search/sync | default | on demand / scheduled per connector |
| Send approved communications | default | on approval |
| Reminders (interview, feedback pending, offer follow-up, deadline) | default | beat, every 15 min |
| Stale-profile verification flags | default | nightly |
| Retention enforcement (anonymise/delete per policy) | default | nightly, with dry-run report |
| Materialised report refresh | default | every 30 min / nightly |
| Backups | host cron | nightly (see 04) |

## 12. Reporting

Dashboards read from SQL views and **materialised views** refreshed on a schedule (e.g. `mv_recruiter_daily_activity`, `mv_requirement_funnel`, `mv_source_effectiveness`, `mv_talent_pool_reuse`). Exports to **XLSX** (openpyxl) and **CSV** run as background jobs for large data sets and are permission-checked and audit-logged. Exports respect field masking.

## 13. API conventions

- REST under `/api/v1`, JSON, OpenAPI 3.1 published at `/api/docs` (admin-only in production).
- Cursor pagination, `?filter[...]`/`?sort=` conventions, `ETag`/`If-Match` optimistic concurrency on editable resources (two recruiters editing one candidate).
- Errors: RFC 9457 problem+json with a correlation ID; no stack traces or PII in responses.
- Idempotency keys on POSTs that trigger external side effects (send message, submit to client).

## 14. Testing strategy

| Level | Tooling | Scope |
|---|---|---|
| Unit | pytest, Vitest | scoring maths, dedupe comparators, phone/email normalisation, permission rules, redaction |
| Integration | pytest + real Postgres (testcontainers) + Redis | services, migrations, queries, merge/unmerge, retention |
| Contract | recorded fixtures per connector/channel | mock connectors that behave like the documented API |
| AI evals | golden JD/resume set | extraction accuracy, no protected attributes, schema validity |
| E2E | Playwright | role journeys: manager creates requirement → recruiter shortlists → manager approves → interview → offer → joined |
| Security | bandit, pip-audit, npm audit, OWASP ZAP baseline | every release |

Each phase's exit criterion is "tests green + checklist items ticked in [05-ROADMAP.md](05-ROADMAP.md)".
