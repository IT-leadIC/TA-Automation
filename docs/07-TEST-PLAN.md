# 07 · Test plan and quality assurance

Status: **Phase 13** (2026-12-01). Results of the latest run are in §5.

## 1. How the software is tested

| Layer | What it proves | Where | Runs |
|---|---|---|---|
| Unit (backend) | Rules without a database: matching, duplicate scoring, permissions, report periods, safe exports, that every API route needs sign-in | `backend/tests/unit` | Every push (CI) and locally |
| Integration (backend) | Each workflow against a real PostgreSQL 17: who may do what, what is stored, what is audited | `backend/tests/integration` | Every push (CI); locally with `TEST_DATABASE_URL` |
| Schema | The migrations produce exactly the database the code expects | `test_schema.py`, `test_migrations_offline.py` | Every push |
| Frontend | Screens show the right things, send the right requests, hide what the role may not see | `frontend/src/*.test.tsx` | Every push and locally |
| Browser (end to end) | The main journey in a real browser against the real API and database, plus automated accessibility checks (axe, WCAG 2 A/AA) | `frontend/e2e` | Every push (CI job `e2e`) |
| Performance | The busiest screens stay within their time budgets with 100,000 synthetic candidates and pipelines | `backend/scripts/perf_check.py` | Every push (CI job `performance`); 500,000 on request |
| Static checks | Lint, type checks, security lint (bandit), dependency audits (pip-audit, npm audit) | CI | Every push |

A change is merged only when every CI job is green.

## 2. Running the tests

| What | Command |
|---|---|
| Backend unit | `cd backend && uv run pytest tests/unit` |
| Backend integration | Needs a disposable PostgreSQL whose database name ends in `_test`: `TEST_DATABASE_URL=postgresql+psycopg://…/leadic_recruit_test uv run pytest` |
| Frontend | `cd frontend && npm test` |
| Browser | Start the stack, seed it with `E2E_SEED_CONFIRM=yes E2E_RECOVERY_CODES=… uv run python scripts/e2e_seed.py` (disposable `_e2e` database), then `npx playwright test` with the same `E2E_*` variables (see `.github/workflows/ci.yml`) |
| Performance | `PERF_CONFIRM=yes PERF_CANDIDATES=500000 uv run python scripts/perf_check.py` on a disposable `_perf` database |

The seed and performance scripts refuse to run in production or on a database whose name does not mark it as disposable.

## 3. Traceability: specification → tests

| Spec section | Automated tests |
|---|---|
| §3 Roles and access control | `test_auth_flows`, `test_governance_flows` (custom roles), `test_route_security`, `test_identity_rules`; frontend `app`, `governance`; e2e `auth.spec` |
| §4 Clients and requirements | `test_requirements_flows`, `test_requirements_rules`; frontend `requirements` |
| §5 External sourcing (mock and file import) | `test_sourcing_flows`, `test_sourcing`; frontend `sourcing` |
| §6 Talent database | `test_talent_flows`, `test_talent_rules`; frontend `candidates`; e2e `journey` |
| §7 Rediscovery, §10 Parsing and matching | `test_ai_flows`, `test_ai_engine`; frontend `ai` |
| §8 Duplicates | `test_dedupe_flows`, `test_dedupe_engine`; frontend `duplicates` |
| §11 Communication | `test_comms_flows`, `test_comms`; frontend `messages` |
| §12–14 Pipeline, interviews, submissions, offers | `test_hiring_flows`; frontend `hiring`; e2e `journey` |
| §15 Notifications | `test_notifications_flows`, `test_notifications`; frontend `notifications`; e2e `journey` |
| §16 Dashboards and reports | `test_reports_flows`, `test_reports`; frontend `reports`; e2e `journey` (report download) |
| §19 Security and data protection | `test_governance_flows` (requests, erasure, retention, audit export), `test_route_security`, `test_auth_flows`; frontend `governance` |
| §20 Human approval | Approval rules in `test_hiring_flows`, `test_comms_flows`, `test_dedupe_flows` (no automatic merge of uncertain records) |
| §22 Interface | Frontend tests; axe accessibility checks in e2e |

## 4. User acceptance testing (for LeadIC staff)

Use a test copy of the system, never real candidates. Mark each step Pass or Fail and note what you saw. Report failures with the time, the screen and a screenshot.

**Administrator**
1. Create a manager and a recruiter. Both receive an invitation email and can set a password.
2. Sign in as the manager: two-step verification is required.
3. In *Roles and permissions*, create a role with only "Search and view candidate profiles"; give it to a test user; check they see Candidates and nothing else.
4. In *Security*, require two-step verification for everyone; the recruiter is asked to set it up at the next sign-in.
5. In *Privacy*, record an access request for a test candidate, download their data, complete the request with an outcome.
6. Record an erasure request, type the code to confirm, erase. The profile shows "Anonymised candidate".
7. Download the audit log for today and find your own actions.

**Manager**
1. Create a client and a requirement with a skill and experience range; assign the recruiter; activate it.
2. The recruiter sees a "New assignment" notification.
3. Approve a shortlist the recruiter requested; return another one with a note.
4. Approve a client submission; the client contact receives the email with the resume.
5. Open the Team dashboard: the requirement, workload and funnel match what you did.
6. Download the Requirement-wise report in Excel and CSV; the numbers match the screen.

**Recruiter**
1. Add a candidate with a resume; try adding the same person again and see the duplicate warning.
2. Import a small spreadsheet of candidates; read the import summary.
3. Add a candidate to the requirement, record a screening call, request shortlist approval.
4. Schedule an interview with a video link; the candidate receives a calendar invitation.
5. Record interview feedback, create an offer, release it after approval, record acceptance and joining.
6. Open My work: targets, this month's numbers and pending activities are right.

## 5. Latest results

From the CI run of 2026-12-01 (GitHub-hosted runner, 4 vCPU; PostgreSQL in a container).

| Measure | Result |
|---|---|
| Backend tests | 250+ unit and integration tests pass; **90 %** of backend lines are run by the tests |
| Frontend tests | 52 pass |
| Browser tests | The full journey (recruiter → manager approval → report download → recruiter notified) and the sign-in tests pass, with no serious or critical accessibility findings (axe, WCAG 2 A/AA; colour contrast is reviewed by hand) |
| Static checks | Lint, types, bandit, pip-audit, npm audit: clean |

**Performance with 100,000 synthetic candidates** (10,000 in pipelines over 40 requirements; median of 5 calls through the API):

| Screen | Median | Budget |
|---|---:|---:|
| Candidate search, free text | 26 ms | 1,500 ms |
| Candidate search, skill + experience | 73 ms | 1,500 ms |
| Candidate list, first page | 76 ms | 1,000 ms |
| Requirement pipeline | 52 ms | 1,000 ms |
| Report: requirement-wise, one year | 22 ms | 3,000 ms |
| Report: conversion, one year | 17 ms | 3,000 ms |
| Company dashboard | 69 ms | 4,000 ms |
| Team dashboard | 44 ms | 3,000 ms |
| Duplicates list | 4 ms | 1,000 ms |

The planning size is 500,000 candidates; run `perf_check.py` with `PERF_CANDIDATES=500000` on the production Linux server before go-live to confirm the margins there.

**Found and fixed by these checks in Phase 13:** the notification bell put its pop-up attributes on a wrapper instead of the button, and the close button of pop-up messages had no name for screen readers (both accessibility); the older sign-in browser tests had never run and used a label that did not match the required-field marker; frontend tests now allow 15 s each so a busy machine does not cause false failures.
