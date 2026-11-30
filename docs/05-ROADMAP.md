# 05 · Development Roadmap, Estimates and Progress Checklist

Status legend: ☐ not started · ◐ in progress · ☑ done

Estimates assume **one developer working with Claude Code**, plus LeadIC staff for reviews and UAT. Calendar time for third-party approvals (Naukri, LinkedIn, Weekday, Meta) is **outside our control** and runs in parallel; it does not block phases, because each connector ships with mock + fallback first.

| Phase | Scope | Complexity | Estimate | Depends on |
|---|---|---|---|---|
| 1 | Discovery, architecture, DB design, roadmap | M | 1 wk | — |
| 2 | Foundation: repo, Docker, Postgres/Redis, FastAPI + React shell, auth, MFA, RBAC, audit base, CI | L | 2–3 wk | Phase 1 approval, Docker installed |
| 3 | Clients, requirements (manual + JD upload), assignments, targets, taxonomy seed (VLSI domains, skills, tools) | M | 2 wk | 2 |
| 4 | Talent database: candidate master, identifiers, sources, resumes (upload, scan, text extraction), applications, stage history, search & filters | L | 3 wk | 3 |
| 5 | Duplicate detection, review dashboard, merge/unmerge, audit trail | L | 2–3 wk | 4 |
| 6 | AI engine: provider layer, JD parse, resume parse, redaction, scoring profiles, matching, explanations, rediscovery, eval set | XL | 4 wk | 4, 5, Q4 for live AI |
| 7 | Sourcing: connector framework, Boolean generation, import wizard, mocks for Naukri/LinkedIn/Weekday, sourcing runs | L | 3 wk | 6 |
| 8 | Communications: templates, outbox + approvals, SMTP/IMAP mail + `.ics` invites, WhatsApp, LinkedIn-assisted, consent checks | L | 3 wk | 4, Q13, Meta setup |
| 9 | Pipeline: board, screening + AI questions, shortlist approval, client submissions, interviews, feedback, offers, joining | XL | 4 wk | 4, 8 (calendar) |
| 10 | Notifications and automation rules, reminders, deadlines | M | 1.5 wk | 9 |
| 11 | Dashboards (admin/manager/recruiter) and MIS reports + XLSX/CSV export | L | 3 wk | 9 |
| 12 | Security hardening, SSO option, retention & DSR workflows, penetration-style review | M | 2 wk | all |
| 13 | QA: E2E suite completion, performance test with 500k synthetic candidates, UAT support | M | 2 wk (+ continuous) | all |
| 14 | Production deployment (Ubuntu VM on Hyper-V, Windows Server host), backups, restore test, monitoring | M | 1.5 wk | server ready (Q12) |
| 15 | Documentation, user guides, handover, training | S | 1 wk | all |
| | **Total** | | **≈ 35–38 weeks** | |

**Earliest useful release (internal ATS without external connectors):** end of Phase 6 + the core of Phase 9 (~week 18–20). Recruiters can then manage requirements, the talent pool, de-duplication, AI matching, rediscovery and the pipeline with imports. Phases can be re-ordered to bring this forward if LeadIC prefers (Q10).

## Key risks

| Risk | Impact | Mitigation |
|---|---|---|
| No API access from Naukri/LinkedIn/Weekday | Sourcing stays semi-manual | Assisted mode + strong import wizard; treat live connectors as upgrades |
| Resume formats (scanned PDFs, old `.doc`, tables) | Lower parse quality | OCR + LibreOffice conversion; recruiter correction UI; eval set from real (anonymised) resumes |
| AI cost at volume | Budget overrun | Deterministic scoring, top-N explanations, Batches API, per-task model choice, monthly cap |
| Personal data sent to external AI without approval | Legal/compliance | Hard gate on Q4; redaction; kill switch |
| Wrong merges | Data integrity | Human approval for non-exact; snapshot + unmerge |
| Recruiter adoption | Platform under-used | Early UAT with 2 recruiters from Phase 4; fast keyboard-friendly tables; import of existing Excel trackers |
| Single server failure | Downtime | Nightly off-site backups, monthly restore tests, documented 4 h RTO |
| Scope size | Delays | Phase gates with tests; the earliest useful release above |

## Progress checklist

### Phase 1 – Discovery and architecture
- ☑ Inspect environment and existing LeadIC projects
- ☑ Architecture document ([01](01-ARCHITECTURE.md))
- ☑ Stack selection with justification ([01 §4](01-ARCHITECTURE.md), [06](06-DECISIONS.md))
- ☑ Database design + ER diagrams ([02](02-DATABASE.md))
- ☑ Integration dependencies ([03](03-INTEGRATIONS.md))
- ☑ Security & deployment requirements ([04](04-SECURITY-DEPLOYMENT.md))
- ☑ Roadmap and estimates (this file)
- ☑ Stakeholder approval of Phase 1; Q1–Q4 answered 2026-11-30 ([06](06-DECISIONS.md#answers-received))

### Phase 2 – Foundation (☑ CI green 2026-11-30 on `phase-2-foundation`, commit 1e466ca)
- ☐ **Install Docker Desktop (WSL2) on the dev machine**: needs a Windows administrator. Needed for local development and the Playwright E2E suite. The integration suite already runs in CI.
- ☑ Monorepo skeleton; ruff, mypy (strict), bandit, pip-audit, ESLint, `tsc`; GitHub Actions CI (`.github/workflows/ci.yml`) running both suites with PostgreSQL 17 + pgvector. *Pre-commit hooks not added; CI enforces the same checks.*
- ☑ Compose: db (pgvector), redis, api, worker, scheduler, web (Caddy + SPA); dev compose for db/redis on 127.0.0.1. *ClamAV moved to Phase 4 (first file uploads).* *Not yet built or started: Docker is not installed.*
- ☑ Config/secrets handling (`*_FILE` secrets, production refuses weak or missing config), `.env.example`
- ☑ Alembic baseline 0001: identity, sessions, MFA codes, reset links, audit (append-only trigger), settings. Renders offline; drift check runs in CI.
- ☑ Auth: login, logout, server-side sessions, lockout, password reset and invitations (link token in the URL fragment), TOTP MFA with recovery codes, session rotation after MFA, emails sent after the response
- ◐ RBAC: permission catalogue, role seeds, route guards, server-side checks. *Record-scoping helpers come with the first scoped records (Phase 3 requirements). Custom-role editing UI deferred to Phase 12.*
- ☑ Frontend shell: layout, permission-filtered navigation, full sign-in/MFA/reset flows, generated API types
- ☑ Admin: users (invite, edit roles, deactivate/reactivate, reset MFA, resend invite, sessions), audit log viewer
- ◐ Tests: 70 backend unit tests, **12 PostgreSQL integration tests (in CI)** and 10 frontend tests **pass**. 3 Playwright E2E tests are written but **not yet run**: they need the full stack running (Docker).
- Defects found by the first CI runs, all fixed with regression tests: migration drift on `mfa_recovery_codes.code_hash`; Alembic's logging setup disabling app loggers; non-IP client addresses breaking sign-in (500).

### Phase 3 – Clients, requirements, assignments (◐ started 2026-11-30, branch `phase-3-requirements`)
- ☐ Reference data: VLSI domains/subdomains, skills, tools, protocols, methodologies with aliases (e.g. "PT" = PrimeTime). Idempotent seed; admins and managers can add entries; nothing is deleted.
- ☐ Clients: create/edit/deactivate, contacts, account owner, requirement summary per client. Internal hiring uses a client named "LeadIC Design (Internal)" (assumption A1).
- ☐ Job requirements: manual entry (title, client, domain/subdomain, experience and CTC ranges, locations, work mode, employment type, vacancies, priority, notice period, education, deadline, sourcing target, mandatory/preferred skills with minimum years).
- ☐ Status workflow with history: draft → active ⇄ on hold → closed or cancelled (reopen allowed, with a reason). Activation checks completeness and requires at least one assigned recruiter.
- ☐ Recruiter assignments: several recruiters per requirement, a lead recruiter, sourcing and submission targets; unassigning keeps the history.
- ☐ **Record scoping:** recruiters see only requirements currently assigned to them (others return 404, so their existence isn't revealed); managers and admins see all.
- ☐ JD upload: PDF, DOCX and TXT, checked by file content, size-limited, virus-scanned (ClamAV in production), stored outside the web root, text extracted for the manager to review. AI parsing of the JD comes in Phase 6.
- ☐ Edit conflicts: if two people edit the same requirement or client at once, the second save is rejected with a clear message (version check) rather than silently overwriting.
- ☐ Frontend: Clients list and detail, Requirements list (filters, "assigned to me"), requirement form, requirement detail (skills, assignments, documents, status actions, history).
- ☐ Tests: unit (status rules, file checks, scoping), integration (CI), migration drift check.

### Phases 4–15
Detailed checklists are written at the start of each phase and appended here.
