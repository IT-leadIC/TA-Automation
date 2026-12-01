# 06 · Architecture Decisions, Assumptions and Open Questions

## Architecture Decision Records

| ID | Decision | Rationale | Status |
|---|---|---|---|
| ADR-001 | LeadIC Recruit is a standalone product in its own repository `leadic-recruit`, with no dependency on or integration with other LeadIC applications | A separate project with its own users, data and release cycle | Accepted 2026-11-30 |
| ADR-002 | Python 3.13 + FastAPI + SQLAlchemy 2 + Alembic backend | Parsing/ML ecosystem, typed OpenAPI, matches the `leadic-operations` Python/Postgres precedent | Accepted 2026-11-30 |
| ADR-003 | React + TypeScript + Vite SPA (not Next.js), Mantine UI | Internal authenticated app with no SEO/SSR need; static build means no Node runtime in production | Accepted 2026-11-30 |
| ADR-004 | PostgreSQL 17 for relational, FTS, trigram and vector search; no Elasticsearch | One datastore and one backup; adequate up to ~1M profiles; search can be extracted later behind the retrieval interface if needed | Accepted 2026-11-30 |
| ADR-005 | Redis + Celery for background jobs and schedules | Retries, rate limits, queue routing, beat scheduling | Accepted 2026-11-30 |
| ADR-006 | AI behind a provider interface; Claude (`claude-opus-5-5` default) via official SDK; per-task model/effort configurable | Vendor flexibility, testability (mock provider), cost control | Accepted 2026-11-30 |
| ADR-007 | Deterministic weighted scoring; LLM extracts and explains, never sets the score | Reproducibility, explainability, fairness review, lower cost | Accepted 2026-11-30 |
| ADR-008 | Local embedding model for semantic rediscovery | Keeps the full talent pool in-house | Accepted 2026-11-30 |
| ADR-009 | Exact email/LinkedIn matches attach at ingest; all other duplicates need human review; merges are reversible | Spec: never auto-merge uncertain records; preserve history | Accepted 2026-11-30 |
| ADR-010 | Connectors ship as mock + assisted/file-import first; live mode only with documented, approved APIs | Spec rule 15/16; no fabricated endpoints; no scraping | Accepted 2026-11-30 |
| ADR-011 | Outbox pattern + server-enforced approvals and consent checks for all outbound messages | No unapproved or duplicate sends | Accepted 2026-11-30 |
| ADR-012 | Docker Compose (Linux containers) behind Caddy; DB never exposed; VPN for remote access. **Amended by ADR-013** for the Windows Server host | Matches ops portal; simple to operate | Accepted 2026-11-30 (amended) |
| ADR-015 | Login protection in two layers: per-account lockout stored in PostgreSQL, plus per-IP/per-email rate limits in Redis that **fail open** if Redis is down | A Redis outage must not lock all staff out; the database lockout still protects every account | Accepted 2026-11-30 (Phase 2) |
| ADR-016 | Password-reset and invitation links carry the token in the URL **fragment** (`/set-password#token=…`); the SPA reads it and removes it from history. System emails are sent **after** the HTTP response | Fragments are never sent to servers or proxies, so tokens stay out of access logs. Sending after the response makes "forgot password" take the same time whether or not the account exists | Accepted 2026-11-30 (Phase 2) |
| ADR-017 | Candidate contact details (email, phone, LinkedIn): visible to **every recruiter**, manager and admin by default (`candidate.view_contact`, answer to Q6). CTC: visible to holders of `candidate.view_compensation` (managers, admins), the candidate's owner recruiter, and recruiters currently assigned to a requirement the candidate is in. If an administrator removes the contact permission from a role, those people see masked values and may "reveal" contact details (audited, valid 24 hours) | LeadIC chose open contact access for recruiters (Q6, 2026-12-01); CTC stays need-to-know | Accepted 2026-11-30 (Phase 4); revised 2026-12-01 by the Q6 answer (migration 0010) |
| ADR-018 | Candidate search uses PostgreSQL full-text search (`simple` configuration, no stemming, so tool names like "PrimeTime" or "ICC2" match exactly) with web-search syntax (quotes, OR, minus). Semantic search arrives with embeddings in Phase 6 | Recruiters already think in Boolean strings (Naukri, LinkedIn); exact technical terms matter more than linguistic stemming | Accepted 2026-11-30 (Phase 4) |
| ADR-019 | Imports run in chunks of 100 rows requested by the browser (`POST /imports/{id}/process` until done) rather than one long request or a worker job. Rows are idempotent; raw row data is deleted after each row is processed, and only the outcome is kept | A 2,000-row file shows progress, survives a closed tab or a deploy, and needs no Celery worker on day one. Keeping the original rows would create a second, unmanaged copy of personal data | Accepted 2026-12-01 (Phase 7) |
| ADR-020 | Candidate email goes from the recruiter's own GoDaddy mailbox when connected (SMTP + IMAP, app password encrypted with the keyring), otherwise from the company mailbox (`SMTP_*`, `IMAP_HOST`) with the recruiter's address as Reply-To. Only replies that reference a LeadIC message are stored | Default for unanswered Q13: works whichever answer LeadIC gives. Storing only matched replies keeps recruiters' other email out of the system | Accepted 2026-12-01 (Phase 8); confirmed by the Q13 answer the same day |
| ADR-021 | Pipeline approvals (shortlist, client submission, offer): a person without the approving permission raises a request that waits in the approval inbox; a holder of the permission acts directly and the system records them as the approver; nobody decides their own request. Bulk email always needs a manager's approval | Keeps human approval at every critical step without blocking a small team where the manager also does the work; every decision has a named person in the audit log | Accepted 2026-12-01 (Phase 9) |
| ADR-022 | Staff notifications are written in the same transaction as the change they describe and carry a key, so a repeated event or reminder never notifies a person twice. An administrator switches each of the 12 kinds (spec §15) on or off and approves which may go by email; each person chooses in-app and email for themselves. A reminder scan runs every 15 minutes (daily summaries from 09:00 IST). Notices carry names, titles and a link, never contact details or CTC. The only automation prepares a candidate interview reminder as a draft; the recruiter sends it | Matches "in-app and approved email notifications" and "recruiters must approve candidate outreach by default"; idempotent keys make the scan safe to rerun after a crash | Accepted 2026-12-01 (Phase 10) |
| ADR-023 | Dashboards and reports are computed live from the operational tables (no separate warehouse). Pipeline numbers count applications that *reached* each step during the period, from the stage history, so they do not shift when candidates move on. People with `report.view_own` see only their own candidates; `report.view_team` / `report.view_all` see everyone. Reports hold counts and names only (no contact details or CTC); CSV and Excel exports neutralise spreadsheet formulas and are audited. Recruiter targets are a default plus per-person overrides set by managers | Volumes (thousands of applications) make live SQL fast enough and always current; history-based counting matches how recruitment MIS is read; a warehouse can be added later without changing the screens | Accepted 2026-12-01 (Phase 11) |
| ADR-013 | Production host is **Windows Server** (Q2). The Compose stack runs in a dedicated **Ubuntu Server 24.04 VM on Hyper-V** on that server, using Docker Engine. Docker Desktop is not used in production | Docker Desktop does not support Windows Server and is licence-restricted. A Linux VM keeps the same images, backup tooling and runbooks as `leadic-operations`. Host BitLocker plus an encrypted VM disk covers encryption at rest | Accepted 2026-11-30 (pending Q12) |
| ADR-014 | Candidate and staff email uses **GoDaddy mail over SMTP (send) + IMAP (reply tracking)** (Q3). Interview invites are `.ics` attachments (iCalendar `METHOD:REQUEST`). Graph/Gmail connectors are not built unless Q13 shows Graph is available | Matches LeadIC's mail host and the ops portal's existing IMAP use. Calendar sync to interviewers' calendars is limited to what the invite email itself provides | Accepted 2026-11-30 (pending Q13) |

## Assumptions (applied unless corrected)

- A1. LeadIC recruits **for external clients** and for **itself**. Internal hiring is modelled as a client named "LeadIC Design (Internal)".
- A2. Interviewers may be LeadIC staff (system users) or client staff (external names, no login). An interviewer portal is **out of scope** for v1; recruiters record feedback received from them.
- A3. Candidates have no login/portal in v1. Consent and updates are captured via email links/forms in a later phase if required.
- A4. English-only UI; currency INR; dates in IST display.
- A5. The pipeline stages in the spec are seeded as defaults; admins can rename, reorder, add or deactivate them.
- A6. LeadIC Recruit tracks offers as the specification lists (selection, offer details, expected and offered salary, release date, acceptance or decline, notice period, expected joining date, joining confirmation). It does not generate offer letter documents.

## Open questions

Q1–Q4 were answered on 2026-11-30 (see **Answers received**). Q12–Q13 are follow-ups from those answers. The rest are needed by the phase shown.

| # | Question | Why it matters | Needed by | Default if unanswered |
|---|---|---|---|---|
| Q1 | Approve the stack and the separate `leadic-recruit` repository? | Architecture | Phase 2 | — (blocking) |
| Q2 | What will the production server be: Linux VM/box or Windows Server? Specs? Who administers it? | Deployment, disk encryption, Docker licensing | Phase 2 (dev), Phase 14 (prod) | Ubuntu 24.04 VM, 8 vCPU / 32 GB |
| Q3 | Company email: Microsoft 365 (Exchange Online), Google Workspace or GoDaddy-hosted mail? Which mailboxes send candidate emails: each recruiter's own or a shared `careers@` mailbox? | Graph vs Gmail connector; permissions | Phase 8 | Microsoft Graph, recruiter mailboxes |
| Q4 | Is sending **redacted** resume/JD content to the Anthropic API approved? Who signs off on the data-processing terms? | Legal/privacy gate for all AI features | Phase 6 (live AI) | AI runs on mock/local parsing only |
| Q5 | Approximate number of users per role and current candidate volume (any existing Excel trackers to migrate)? | Sizing, migration tooling | Phase 4 | Sizing in 01 §2; Excel import built anyway |
| Q6 | Can recruiters see contact details/CTC of **all** talent-pool candidates, or only of those in their assigned requirements (others revealed with an audited click)? | Privacy vs productivity | Phase 4 | Masked + audited reveal |
| Q7 | Candidate data retention period (e.g. 24 months after last activity, with renewal)? | DPDP compliance | Phase 12 | 24 months + renewal request, then anonymise |
| Q8 | Is a minimal public webhook endpoint (DMZ relay) acceptable if WhatsApp/Weekday need webhooks? | Network security | Phase 8 | Polling where possible; no inbound webhooks |
| Q9 | WhatsApp: Meta Cloud API directly or an Indian BSP? Is a dedicated number available? | Cost, setup lead time | Phase 8 | Meta Cloud API |
| Q10 | Should the earliest useful release (internal ATS + imports + AI matching) be prioritised over connectors and comms? | Sequencing | Phase 3 | Yes |
| Q11 | Default approval rules: does every client submission need manager approval? Every offer? Any auto-send message types allowed? | Workflow config | Phase 9 | Manager approval for shortlist→submission and offers; no auto-send |
| Q12 | Windows Server details: version (2022/2025?), is the **Hyper-V** role available, CPU/RAM/disk available for a Linux VM, and who administers it? | ADR-013 feasibility, sizing | Phase 14 (prod); not blocking Phase 2 | Windows Server 2022+, Hyper-V, VM with 8 vCPU / 32 GB / 500 GB |
| Q13 | Is the GoDaddy mail **"Microsoft 365 from GoDaddy"** (Exchange Online) or GoDaddy Professional/Workspace Email? Which mailbox sends candidate email: each recruiter's own or a shared `careers@`? | If it is Exchange Online, Graph may be possible (GoDaddy limits tenant admin). Mailbox choice affects credential storage | Phase 8 | SMTP/IMAP, each recruiter's own mailbox with an app password stored encrypted |

## Answers received

| # | Answer | Date | Effect |
|---|---|---|---|
| Q1 | Stack and separate `leadic-recruit` repository **approved as proposed** | 2026-11-30 | ADR-001…011 accepted; Phase 2 may start |
| Q2 | Production server will be **Windows Server** | 2026-11-30 | ADR-013 (Ubuntu VM on Hyper-V); follow-up Q12 |
| Q3 | Company email is **GoDaddy** (not Microsoft 365 / Google directly) | 2026-11-30 | ADR-014 (SMTP/IMAP + `.ics`); follow-up Q13 |
| Q4 | Sending **redacted** resume/JD text to the Anthropic API is **approved** | 2026-11-30 | Live Claude provider allowed from Phase 6 with mandatory redaction. A named LeadIC owner must still accept Anthropic's commercial/data-processing terms before the production API key is issued |
| Q6 | **All recruiters** see every candidate's contact details | 2026-12-01 | ADR-017 revised: `candidate.view_contact` added to the Recruiter role (migration 0010 for existing databases). CTC visibility unchanged |
| Q13 | Email is **GoDaddy's own email on LeadIC's domain** (not Microsoft 365), read over **IMAP**; **every recruiter** sends from **their own mailbox** | 2026-12-01 | ADR-020 confirmed: each recruiter connects their GoDaddy mailbox (SMTP + IMAP, app password stored encrypted) under Messages; the company mailbox stays only as a fallback. No Microsoft Graph connector |
