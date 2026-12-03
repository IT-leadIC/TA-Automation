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

### Phase 3 – Clients, requirements, assignments (☑ code complete 2026-11-30, branch `phase-3-requirements`)
- ☑ Reference data: 12 VLSI domains with 40 subdomains, ~80 skills, tools, protocols and methodologies with aliases (e.g. "PT" = PrimeTime). Idempotent seed on every start; managers can add skills; nothing is deleted. **LeadIC recruiters should review the starter list** (`backend/app/modules/taxonomy/seed_data.py`).
- ☑ Clients: create/edit/deactivate, contacts (primary, left-company flag), account owner, requirements per client (scoped). *The "LeadIC Design (Internal)" client (assumption A1) is created by a manager like any other client; it is not seeded.*
- ☑ Job requirements: all fields listed in the plan; CTC is entered in lakhs and stored in rupees.
- ☑ Status workflow with history and reasons; activation lists exactly what is missing; live requirements must stay complete.
- ☑ Recruiter assignments: lead, sourcing and submission targets, soft unassignment, last recruiter on a live requirement cannot be removed.
- ☑ **Record scoping:** recruiters see only current assignments (404 otherwise), including in client pages, history and document downloads.
- ☑ JD upload: content detection, zip-bomb limits, ClamAV (required in production, now in Docker Compose), random storage names, text extraction into an empty JD field, attachment-only downloads. *Orphaned files from failed uploads are not yet cleaned up (housekeeping job, Phase 4).*
- ☑ Edit conflicts: version check on clients and requirements, with a clear "changed by someone else" message.
- ☑ Frontend: Clients list/detail, Requirements list (URL filters, "assigned to me", paging), requirement form with skill picker, requirement detail (status actions, recruiters, documents, history), "My requirements" on the dashboard.
- ☑ Tests: 110 backend unit, 8 new PostgreSQL integration (CI), 18 frontend tests, all passing.
- Defects found by CI and fixed: audit guard rejected the `code` key (now `ref`); `dict()` on a SQLAlchemy result; a test helper not completing repeat MFA sign-ins.
- Deferred: route-level code splitting (bundle is 265 KB gzipped; split when Phase 4 adds the candidate screens).

### Phase 4 – Centralised talent database (☑ code complete 2026-12-01, branch `phase-4-talent`)
- ☑ Candidate master profile: identity, contact, location and preferences, experience, current employer/title, VLSI domain, CTC (current/expected), notice period, availability, owner recruiter, do-not-contact, last verified. Employment history, education and skills (with years) as structured lists. Codes `CAN-000001`.
- ☑ Identifiers normalised for matching: email (lower-case), phone (E.164, Indian numbers default to +91), LinkedIn (canonical `linkedin.com/in/<slug>`).
- ☑ Exact-duplicate guard (ADR-009): creating a candidate whose email or LinkedIn matches an existing one is refused, with a link to the existing profile. A phone match warns and needs confirmation. Live duplicate check while typing. Fuzzy matching and merges come in Phase 5.
- ☑ Sources: Naukri, LinkedIn, Weekday, referral, internal database, direct application, other, with external ID/URL and the requirement sourced for.
- ☑ Resumes: upload (content check, virus scan), versioned (older versions kept), text extracted, contact details suggested from the resume text by local rules (no external AI until Phase 6).
- ☑ **Privacy (Q6 default, ADR-017):** contact details and CTC are visible to managers and admins, the candidate's owner, and recruiters working on a requirement the candidate is in. Everyone else sees them masked and can use an audited "reveal" (valid 24 hours). Masking is applied on the server.
- ☑ Consent records (purpose, channel, granted/withdrawn, evidence) and notes.
- ☑ Pipeline: 23 default stages from the specification (admin-configurable later); candidate ↔ requirement applications (one per pair); stage changes with append-only history. Stages that need approval (client submission, offer release) require the approving permission; full approval workflows come in Phase 9.
- ☑ Search: full-text (name, title, employer, skills, resume text) with boolean syntax (`"physical design" -fpga`), plus filters: domain, experience, location, notice period, skills (all of), availability, source, "my candidates".
- ☑ Housekeeping: remove stored files that no database row references (failed uploads), after a grace period.
- ☑ Frontend: candidate search, create/edit form (resume-first: upload and pre-fill), candidate profile (applications across requirements, resumes, notes, consent), "add to requirement", requirement pipeline view with stage changes; route-level code splitting.
- ☑ Tests: unit (normalisation, masking rules, stage permissions, resume contact extraction), integration (CI), frontend.
- Shipped extras: "mark details verified" with a 6-month staleness warning; expected-hike % next to CTC; nightly orphan-file cleanup.
- Defects found and fixed: bandit flagged an `assert` in the resume upload path (replaced by stricter types); two API models shared a class name, producing unreadable generated frontend types (renamed, plus a test that prevents it recurring).
- Not yet verified: Playwright end-to-end and live ClamAV, both of which need Docker. Q6 (contact visibility) still open; ADR-017 default applied.

### Phase 5 – Duplicate detection and merging (☑ code complete 2026-12-01, branch `phase-5-dedupe`)
- ☑ Matching engine (pure, unit-tested): candidates found by identifiers and name similarity (pg_trgm), then scored on email, LinkedIn, phone, name (RapidFuzz, initials and word order handled), employer overlap, education (institute + year), resume text similarity (5-word shingles) and skills. Classes: exact, high, medium, low, each with readable reasons.
- ☑ Runs automatically when a candidate is created, edited or gets a new resume; a nightly job rescans recently changed profiles; an on-demand rescan per candidate.
- ☑ Review queue: open cases by class, side-by-side comparison (contact details masked by the usual rules), decisions: keep separate (remembered, never re-flagged), investigate, merge.
- ☑ Merge (managers/admins, `duplicate.merge`): choose the master and which value wins per field; all resumes, sources, identifiers, consents, notes, applications and history move to the master; skills, employment and education are combined; the merged profile is retired, never deleted, and its links redirect.
- ☑ Conflicts: if both profiles are in the same requirement's pipeline, the merged profile's application stays with it, is listed on the master's profile, and is reported in the merge record.
- ☑ Unmerge: restores the retired profile and moves back exactly the rows that moved; master field values are restored if the master was not edited since the merge.
- ☑ Merge history and audit trail (IDs only in the audit log; full snapshots kept in the merge record for unmerge).
- ☑ Frontend: duplicates queue, compare-and-merge screen, "possible duplicate" banner and merge history on the candidate profile.
- ☑ Tests: engine unit tests (scores, classes, reasons), integration (merge/unmerge round trip, conflicts, permissions), frontend.
- Defect found by CI and fixed: the "keep separate" decision was stored under the wrong status name (database check caught it); a unit test now ties every decision to a valid status.
- Tuning: thresholds and weights are first estimates. Once reviewers have decided ~200 cases, compare "kept separate" against "merged" per signal and adjust (`backend/app/modules/dedupe/compare.py`).
- Not covered yet: bulk imports (Phase 7) will attach exact email/LinkedIn matches to the existing profile automatically (ADR-009); manual entry is already blocked on them.

### Phase 6 – AI engine (☑ code complete 2026-12-01, branch `phase-6-ai`)
- ☑ Provider layer: one interface, a Claude provider (official `anthropic` SDK, structured JSON output validated against Pydantic models, refusal fallbacks on, typed error handling) and a deterministic mock provider used in tests and whenever live AI is off. Live calls need `AI_PROVIDER=anthropic`, an API key, and the task switched on.
- ☑ Privacy before every external call: personal details removed (names, emails, phones, URLs, addresses/PIN codes, CTC figures, date of birth, gender, marital status, religion, caste, photos); only job-related text is sent. Every call is recorded (task, model, prompt version, hash of input, tokens, cost, time; never the raw text).
- ☑ Admin AI settings: per-task on/off, model and effort; monthly budget cap with refusal once reached; usage and cost so far this month.
- ☑ JD parsing: from the requirement's JD text, suggest title, experience, CTC, locations, education, notice period, domain/subdomain and mandatory/preferred skills mapped to the shared skill list (unknown skills listed separately). The manager reviews and applies; nothing is applied automatically.
- ☑ Resume parsing: from the candidate's current resume, suggest title, employer, experience, domain, skills with years, employment and education history. The recruiter reviews and applies.
- ☑ Explainable scoring (deterministic, ADR-007): admin-configurable weights (default mandatory skills 40, relevant experience 25, VLSI domain 15, tools 10, preferred skills 10); per-component scores, matched and missing skills; a component with nothing to compare is left out rather than scored zero.
- ☑ Rediscovery: for a live requirement, search the whole talent database first, score every plausible candidate, rank the top 50, and show previous requirements/clients/outcomes plus warnings (do not contact, not looking, notice too long, details not verified in 6 months, previously declined an offer). A recruiter adds chosen candidates to the pipeline; the score is stored on the application.
- ☑ Match explanation: on request, the AI writes a short explanation and a recommendation (strong review / review / weak match; never "reject") from the redacted comparison facts.
- ⏸ Deferred to 6b: semantic (embedding) search. Its default weight is 0, and the embedding model's CPU/RAM needs depend on the server (Q12).
- ☑ Tests: redaction, scoring maths, schema strictness, provider error handling with recorded responses, rediscovery and settings (integration), frontend.
- Where to find it: requirement page → "Matches in the LeadIC database" (scores, warnings, Explain, Add); requirement and candidate edit forms → "Suggest from JD" / "Suggest from resume"; Administration → AI and matching.
- Turning live AI on: set `AI_PROVIDER=anthropic` and `ANTHROPIC_API_KEY` in the server environment, restart, then check the budget on the AI and matching page. Without them, built-in rules are used and nothing leaves the server.

### Phase 7 – Sourcing (☑ code complete 2026-12-01, branch `phase-7-sourcing`)
- ☑ Connector framework (ADR-010): Naukri, LinkedIn and Weekday in *assisted* mode by default; an admin can switch each one off. *Live* mode is refused until a connector is written from the platform's official API documentation (none exists yet: no API access is confirmed). *Test* mode gives sample profiles and is refused in production. No scraping and no browser automation.
- ☑ Search strings built locally from the requirement: a strict Boolean string (title variants AND each mandatory skill with its aliases), a broader one, keywords, and filters to set (experience, locations, notice, good-to-have skills). Copy buttons; no AI cost.
- ☑ Sourcing runs: recruiters record each search they ran (platform, string, profiles found, note); the run list shows what was imported from it.
- ☑ Import wizard, spreadsheets: Excel .xlsx or CSV (detected by content; formulas never evaluated; hardened XML parsing; up to 2,000 rows). Columns are matched by common header names and the last mapping used for that source; the recruiter confirms. Experience ("5 Year(s) 6 Month(s)"), CTC ("12.5 Lacs", "1.2 Cr") and notice ("15 Days or less") are converted; unknown skills are left out.
- ☑ Import wizard, resumes: several files or one ZIP (up to 100). Each file is virus-checked and stored; contacts and a name are read locally. The recruiter corrects names or skips files before importing.
- ☑ Every import needs the user's confirmation that LeadIC may use the data under the platform's terms (recorded in the audit log).
- ☑ Per-row outcome (*new*, *already in database*, *duplicate review*, *not imported*, *skipped*). Exact email or LinkedIn matches update the existing profile: a new source, blank fields filled, a new resume version; nothing is overwritten. Everything else is created and goes through duplicate detection, so look-alikes are flagged for review and never merged. Invalid emails or mobiles are dropped with a note.
- ☑ Optionally add everyone imported to the requirement's pipeline (origin *sourced*); do-not-contact profiles are not added.
- ☑ Rows import in chunks driven by the browser, with a progress bar; an interrupted import continues where it stopped (ADR-019). Raw row data is deleted once a row is processed.
- ☑ Admin → Sourcing platforms; Recruitment → Imports (history); requirement page → External sourcing card.
- ☑ Tests: search strings, cell parsing, spreadsheet and ZIP limits, name guessing (unit); imports, attach-vs-create, duplicate flagging, resume bundles, connector modes (integration); import review and run, platform settings (frontend).
- Not covered yet: AI-refined search strings (local strings cover the need for now); per-connector quota and health tracking arrives with the first live connector; old .doc/.xls files must be saved as .docx/.xlsx first.

### Phase 8 – Communications (☑ code complete 2026-12-01, branch `phase-8-communications`)
- ☑ Outbox with approvals (ADR-011): draft → (manager approval for purposes an administrator selects, or for users without send rights) → scheduled → sent / failed. Nobody approves their own message. Returned messages carry the reviewer's note.
- ☑ Checks on the server, when a message is queued and again just before it is sent: active profile, not "do not contact", consent for the channel not withdrawn, sender can see the contact details (ADR-017), no placeholder left, subject present, daily limit per person. Quiet hours (default 21:00–08:00 IST) delay sending.
- ☑ GoDaddy email (ADR-014, ADR-020): each recruiter may connect their own mailbox (app password encrypted); otherwise the company mailbox sends with the recruiter's address as Reply-To. Connection test from the account page.
- ☑ Reply tracking: IMAP every 5 minutes; only replies to LeadIC messages are stored (matched by In-Reply-To/References); other mail is ignored. Auto-replies are skipped. "STOP" / "unsubscribe" withdraws email consent automatically.
- ☑ Interview invitations as calendar attachments (iCalendar REQUEST, India time converted to UTC), with date, time and link placeholders.
- ☑ Templates with a fixed list of placeholders, created and archived by approvers; unknown placeholders are refused.
- ☑ WhatsApp (WhatsApp's click-to-chat link), LinkedIn (copy text) and phone calls are prepared and logged, never sent through an unapproved API (docs/03).
- ☑ AI drafting (`message.draft`, Sonnet by default): the AI sees only the purpose, redacted instructions and job facts, and writes placeholders that are filled in locally. Shown as "drafted with AI"; a person edits and sends.
- ☑ Failed sends retry three times with back-off; a send interrupted mid-way is marked failed for a person to check (never sent twice).
- ☑ Screens: messages on the candidate profile with a composer; Messages (my messages, approvals); Account → My mailbox; Administration → Message templates and sending rules.
- ☑ Tests: placeholders, invites, reply parsing, opt-out wording, quiet hours (unit); sending, checks, approvals, mailboxes, replies, invites, manual logs, AI drafts (integration); messages, approvals, mailbox (frontend).
- Not covered yet: WhatsApp Business API (needs Meta verification and approved templates, docs/03 item 7); bulk sending to many candidates arrives with the pipeline board (Phase 9), with manager approval and a batch cap; in-app notifications of replies (done in Phase 10).

### Phase 9 – Pipeline and hiring (☑ code complete 2026-12-01, branch `phase-9-pipeline`)
- ☑ Application view (drawer on the pipeline and approvals pages): screening, client, interviews, offer and stage history for one candidate on one requirement.
- ☑ Screening: AI-suggested questions written from the requirement only (no candidate data; never protected characteristics), answers, a 1–5 rating and an outcome (proceed / hold / do not proceed, the last two with a note). Moves the stage.
- ☑ Approvals inbox for shortlists, client submissions and offers (ADR-021): a request from someone without the approving permission waits for a decision; a holder of the permission acts directly and the decision is recorded; nobody decides their own request; returning needs a note.
- ☑ Client submissions after an approved shortlist: a factual summary without contact details (editable), the chosen resume version, CTC only if the preparer can see it, sent by email to the client contact with the resume attached or recorded as uploaded on the client's portal. Client feedback (shortlisted / on hold / not selected) moves the stage.
- ☑ Interviews: rounds, mode, LeadIC or client interviewers, calendar invitations through the messaging outbox with all its checks; rescheduling updates the same calendar entry; cancelling sends a cancellation; feedback per interviewer (ratings, hire / no hire / hold with comments); no-shows.
- ☑ Offers: draft → approval → released → accepted / declined (reason) / revoked; amounts hidden from people without CTC access; joining: notice period, expected joining date, joined or did not join. As the specification asks, offers are tracked (details, expected and offered salary, release date, answer, notice, joining); offer letter documents are not generated.
- ☑ Board view of the pipeline; select several candidates to move them together or to email them (bulk email always waits for a manager, who approves the batch; candidates who cannot be contacted are left out).
- ☑ Dashboard: upcoming interviews.
- ☑ Tests: the full journey from screening to joined (integration), approval rules, bulk actions; approvals and the application view (frontend).
- Not covered yet: interviewer self-service links for client interviewers (feedback is entered by the recruiter); drag-and-drop on the board; reminders for pending feedback and joining dates (done in Phase 10).

### Phase 10 – Notifications and automation (☑ code complete 2026-12-01, branch `phase-10-notifications`)
- ☑ In-app notifications: bell with unread count in the header, a Notifications page (all / unread, mark read), and links that open the exact requirement or candidate application.
- ☑ The 12 kinds of specification section 15: new job assignments; sourcing progress (import finished, with counts); duplicate review (daily); candidates awaiting action (replies, and candidates idle at a recruiter step); manager approval (requests and decisions for shortlists, submissions, offers and messages); interview scheduling (added, moved, cancelled, reminder before it starts); interview feedback pending; client feedback (answers and overdue answers); offer follow-up (unanswered offers, accepted or declined); joining confirmation (joining date close or passed, joined or not); requirement deadline (close or passed); integration failure (email not sent, mailbox not read).
- ☑ Approved email (ADR-022): the administrator switches each kind on or off and approves which may be emailed; each person chooses in-app and email for themselves; emails go through the system mailer with a link back, never contact details or CTC.
- ☑ Reminder scan every 15 minutes with administrator-set timings (hours before an interview, feedback after, client and offer follow-up after, joining and deadline warnings, idle days). Each reminder is sent once per situation; a moved interview or changed deadline gets a fresh one.
- ☑ Automation: before each interview, a reminder email for the candidate is prepared in the recruiter's Messages drafts (can be switched off). Sending stays with the recruiter and the approval rules.
- ☑ Read notifications are removed after 90 days.
- ☑ Tests: events reach the right people and never the person who acted, choices and settings, email once, reminder idempotency (integration); catalogue and settings (unit); bell, choices and admin rules (frontend).
- Not covered yet: WhatsApp or SMS notifications for staff; a weekly email digest; automatic sending of candidate reminders (deliberately not done: outreach stays approved by a person).

### Phase 11 – Dashboards and MIS reports (☑ code complete 2026-12-01, branch `phase-11-reports`)
- ☑ Dashboard tabs by role: **My work** (recruiters), **Team** (managers), **Company** (administrators); one view shows without tabs.
- ☑ Recruiter: assigned requirements with progress, daily and monthly targets, sourced, strong AI matches (score 75+), shortlisted, contacted, interviews, offers and joining this month, and pending activities (feedback missing, offers unanswered, joinings past date, approvals awaited, drafts, returned messages, unread notifications).
- ☑ Manager: active requirements with sourcing progress against target, ageing and deadlines; recruiter workload; shortlists, submissions, selections and joinings; hiring funnel; recruiter KPIs; recruiter targets (default for everyone, per-person overrides through the API).
- ☑ Administrator: users, clients, active requirements, candidates; candidate database growth and hires per month; external sourcing performance by source; integration health (mailboxes, failed emails, AI failures, sourcing connector modes); duplicate review statistics; hiring funnel; hires by client.
- ☑ Nine reports for any period and client: requirement-wise, recruiter productivity, client-wise hiring, source-wise candidates, candidate conversion, interviews and selection, offers and joining, candidate database reuse, duplicate detection. Excel and CSV downloads (formulas neutralised, every export audited).
- ☑ Tests: report numbers follow the pipeline, scoping (recruiters see only their own work), exports and their audit, dashboards for each role (integration); periods and safe exports (unit); dashboards, report page and downloads (frontend).
- Not covered yet: a screen to set per-recruiter targets (the default is set on the Team dashboard; individual targets through the API); scheduled emailing of reports; charts beyond the simple bars.

### Phase 12 – Security and data protection (☑ code complete 2026-12-01, branch `phase-12-security`)
- ☑ Roles and permissions screen: custom roles, permission editing for Manager, Recruiter and custom roles (the Administrator role always has everything); users can be given custom roles; changes apply on the member's next request.
- ☑ Security settings: two-step verification for everyone (admins and managers always); data-request due days; retention period and grace days.
- ☑ Privacy screen (new permission `privacy.manage`, administrators): candidates' data requests with due dates and overdue flags; download of all data held about a candidate (JSON); consent withdrawal that stops all contact; erasure (`candidate.erase`, confirmed by typing the candidate code) that anonymises the profile and everything linked to it, including merged profiles and resume files.
- ☑ Retention (ADR-024): dry run listing who is due; renewal emails as one bulk batch for a manager to approve; anonymisation of those still inactive after the grace period, refused if the list changed since the dry run. Off until LeadIC confirms the period (Q7; suggested 24 months).
- ☑ Audit log download (CSV, any period and action, itself audited).
- ☑ Security review (docs/04 §6): a test fails if any API route lacks a sign-in check outside a reviewed public list; audit entries refuse secret-looking keys; exports neutralise spreadsheet formulas; reports and notices carry no contact details or CTC.
- ☑ Tests: custom roles, two-step verification for everyone, access and erasure requests, the retention workflow, audit export (integration); route guards (unit); roles, privacy, retention and security screens (frontend).
- Not covered: Microsoft Entra SSO (LeadIC uses GoDaddy email, not Microsoft 365); backup and restore testing moves to Phase 14 (deployment), where the backup scripts run.

### Phase 13 – Testing and quality assurance (☑ complete 2026-12-01, branch `phase-13-quality`)
- ☑ Browser (end-to-end) tests run in CI against the real API and PostgreSQL: a recruiter adds a candidate, screens them and asks for shortlist approval; the manager signs in with two-step verification, approves and downloads a report; the recruiter is notified. Seeded by `backend/scripts/e2e_seed.py` (disposable databases only).
- ☑ Automated accessibility checks (axe, WCAG 2 A/AA) on the dashboard, candidate, approvals and reports screens; two problems found and fixed.
- ☑ Performance check in CI with 100,000 synthetic candidates and 10,000 applications: every busy screen answers in under 80 ms against budgets of 1–4 s (`backend/scripts/perf_check.py`; 500,000 to be confirmed on the production VM in Phase 14).
- ☑ Backend coverage reported on every run (90 %).
- ☑ Test plan with traceability from each specification section to its tests, and user acceptance scripts for administrators, managers and recruiters (docs/07).
- Next: LeadIC staff run the acceptance scripts on a test copy once it is installed (Phase 14).

### Phase 14 – Deployment and backup (☑ complete 2026-12-01, branch `phase-14-deployment`)
- ☑ Installation guide for the Windows Server: Hyper-V VM, encrypted Ubuntu, Docker Engine, firewall, secrets, certificate, first start, updates (docs/08).
- ☑ `deploy/generate-env.sh` creates the production settings with fresh secrets and never overwrites them; `create-admin --password-stdin` for scripted installs.
- ☑ Backups (`deploy/backup`): nightly database dump plus all documents as one encrypted restic snapshot, kept 14 daily / 8 weekly / 12 monthly, optional off-site copy; monthly restore test into a scratch database that compares row and document counts with the backup; disaster-recovery restore script; cron schedule.
- ☑ The Company dashboard shows the last backup and restore test, red when a backup is older than 36 hours or the test failed.
- ☑ `deploy/update.sh`: backup, keep the running version, build, start, readiness check; `--rollback`.
- ☑ CI job `stack` builds the production images and starts the real stack: HTTPS and security headers through Caddy, HTTP redirect, the operator command, then a real backup and restore test, on every push.
- ☑ Production readiness checklist (docs/09).
- Waiting on LeadIC: the Windows Server details (Q12), installing the VM, and the decisions listed in docs/09.

### Phase 15 – Documentation and handover (☑ complete 2026-12-01, branch `phase-15-handover`)
- ☑ Administrator guide (docs/10) and guide for recruiters and managers (docs/11).
- ☑ API reference generated from the code with the permission of every endpoint (docs/12, 181 endpoints); a unit test fails when it is out of date.
- ☑ Integration setup instructions: GoDaddy email, Anthropic Claude, Naukri/LinkedIn/Weekday imports, WhatsApp and LinkedIn messages (docs/03 §6).
- ☑ Handover document: the 20 deliverables of the specification and where they are, what is not built and why, decisions still needed, maintenance (docs/13). README and CLAUDE.md brought up to date.
- Next: LeadIC answers docs/13 §3, then installation (docs/08) and acceptance testing (docs/07 §4).
Detailed checklists are written at the start of each phase and appended here.

### After handover – improvements
- ☑ 2026-12-02, branch `gemini-sourcing-brand`: LeadIC branding; Google Gemini provider (ADR-027); AI sourcing assistant on each requirement (search plan and one string per platform, from the requirement's structured fields only).
- ☑ 2026-12-03, branch `sourcing-quality`: wider searches. The AI search plan (prompt `sourcing.strategy/v2`) builds the keyword string from mandatory skills only, keeps job titles, experience and location out of it, and never uses one- or two-letter terms. The built-in strings also drop two-letter aliases (`pt`, `dc`); the built-in *strict* string still requires a title on purpose, and the *broad* string is the wider alternative. Resume imports spot known skills in the resume text with built-in rules (no AI: ADR-027 keeps candidate data from Gemini) and store them on the candidate, so the match score can use them; the import review shows "Skills found".
- Resume inbox (resumes emailed to a mailbox, imported automatically): built on 2026-12-03 and dropped the same day at LeadIC's request; profiles come in through **Imports** until a job site grants API access for live connectors.
