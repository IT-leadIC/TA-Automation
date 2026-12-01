# 04 · Security, Data Protection and Deployment

Status: **Phase 1 draft**

## 1. Security controls

| Area | Control |
|---|---|
| Authentication | Local accounts with **argon2id** password hashing; minimum 12 characters plus a breached-password check (local list). **TOTP MFA mandatory for Admin and Manager**, optional for Recruiter (admin can enforce). Optional **Microsoft Entra ID SSO (OIDC)** in Phase 12 if LeadIC uses M365 accounts for all staff. No default credentials: the first admin is created by a CLI command. |
| Sessions | Server-side sessions (hashed token in Postgres), `HttpOnly; Secure; SameSite=Lax` cookie, 30-minute idle timeout, 12-hour absolute limit, revoke-all on password change, an admin view of active sessions. |
| CSRF / headers | Double-submit CSRF token on state-changing requests; strict CSP, HSTS, `X-Content-Type-Options`, `Referrer-Policy`, `frame-ancestors 'none'` (set in Caddy + API). |
| Brute force | Per-account lockout (5 failures → 15 minutes) and per-IP rate limits in Redis. |
| Authorisation | RBAC permission codes checked in a FastAPI dependency on every route, **plus record-level scoping**: recruiters see the requirements assigned to them. Talent-pool search shows profiles with contact details and CTC **masked** unless the recruiter owns the candidate, the candidate is in an assigned requirement, or the recruiter uses an audited "reveal" (see Q6). |
| Input handling | Pydantic validation on every request; SQLAlchemy parameterised queries; file uploads validated by magic bytes, size-limited, **ClamAV-scanned**, stored under random keys outside the web root, served only through an authorised download endpoint with `Content-Disposition: attachment`. |
| Secrets | `.env` (permissions 600) or Docker secrets; integration secrets encrypted with AES-256-GCM under a key not stored in the database. Nothing is hard-coded; `.env.example` contains no real values. |
| Encryption in transit | HTTPS everywhere via Caddy (company certificate or internal CA); TLS to all external APIs. Containers talk over an internal Docker network. |
| Encryption at rest | Server disk encryption (LUKS on Linux / BitLocker on Windows) for the database and document volumes; **backups encrypted** (age/GPG) before leaving the server. |
| Audit | `audit_logs` for logins, permission changes, candidate views of masked data, exports, merges/unmerges, approvals, messages sent, setting changes, retention runs. Admin-viewable and exportable; it cannot be edited through the application. |
| Logging | Structured JSON logs with correlation IDs; PII and secrets redacted by a logging filter; 90-day local rotation. |
| Dependencies | Lock files; `pip-audit`, `npm audit`, `bandit` in CI; monthly patch window; container images pinned by digest. |
| AI | See Architecture §6.3: PII redaction, no protected characteristics, kill switch, per-call audit, budget cap. |

## 2. Data protection (India — DPDP Act 2023 and DPDP Rules 2025)

The Digital Personal Data Protection Act 2023 and its Rules (notified in November 2025 with phased commencement) apply to candidate data. **Legal counsel should confirm the obligations and dates that apply to LeadIC.** The platform supports compliance through:

| Obligation (summary) | Platform support |
|---|---|
| Notice and consent / legitimate purpose | `candidate_consents` per purpose and channel, with evidence; consent-request templates; a "talent pool retention" consent separate from a single-requirement application. |
| Purpose limitation and data minimisation | Only job-related fields; no protected characteristics; AI PII redaction. |
| Accuracy | `last_verified_at`, stale-profile flags, candidate-update workflow. |
| Retention limits | `retention_policies` (e.g. "not contacted in 24 months → request renewed consent → anonymise after 30 days"). Nightly job with a dry-run report before execution. **Periods to be set by LeadIC (Q7).** |
| Data principal rights (access, correction, erasure, grievance) | `data_subject_requests` workflow with SLA tracking; export of a candidate's data; audited anonymisation. |
| Security safeguards and breach handling | Controls in §1; incident runbook in the Phase 15 handover. |
| Processors | Register of external processors (Anthropic, Microsoft, Meta/BSP, sourcing platforms) with the data categories shared. |

Platform terms: Naukri, LinkedIn and Weekday data are stored and reused only within the terms LeadIC confirms with each provider (see 03).

## 3. Deployment architecture

**Production host (decided, ADR-013):** LeadIC's internal **Windows Server**, running a dedicated **Ubuntu Server 24.04 LTS VM on Hyper-V**. The VM runs Docker Engine + Compose plugin. The sizes below are for the VM.

| Size | vCPU | RAM | Disk |
|---|---|---|---|
| Minimum | 4 | 16 GB | 250 GB SSD |
| Recommended | 8 | 32 GB | 500 GB NVMe + separate backup disk/NAS |

(The local embedding model and OCR are the main CPU/RAM consumers.)

Why a Hyper-V VM rather than containers directly on Windows Server: Docker Desktop **does not support Windows Server** (and its licence is free only for businesses under 250 employees **and** under US$10M revenue), and the stack uses Linux images. Docker Engine inside an Ubuntu VM has no licence restriction and reuses the `leadic-operations` runbooks.

Windows Server host responsibilities:
- **BitLocker** on the host volumes that hold the VM disks; the VM's data disk is also LUKS-encrypted (the key is unlocked at boot from a sealed key file, or by an admin after reboot; decided in Phase 14).
- VM set to **automatic start** with the host; Windows Update maintenance windows coordinated with the app's backup schedule.
- Hyper-V **checkpoints are not backups**. Application-consistent backups are taken inside the VM (§4). A host-level VM export can be kept as an extra layer.
- Host firewall forwards only 443/80 from the LAN to the VM (or the VM gets its own LAN IP on an external virtual switch).
- Development uses Docker Desktop (WSL2) on the Windows 11 dev PC. The same images run in the VM.

### Containers

| Service | Exposed? | Notes |
|---|---|---|
| `caddy` | **443 on the LAN interface only** (80 → redirect) | TLS termination, SPA static files, reverse proxy to `api` |
| `api` | internal | FastAPI/uvicorn, N workers |
| `worker-default`, `worker-ai`, `worker-ingest` | internal | Celery pools with separate concurrency and rate limits |
| `scheduler` | internal | Celery beat (single instance) |
| `db` | **never published** | PostgreSQL 17 + pgvector; data on an encrypted volume |
| `redis` | never published | password + `protected-mode`; AOF persistence |
| `clamav` | internal | signature updates via the egress proxy |
| `egress-proxy` (optional) | internal | Squid/Smokescreen allow-list of approved API hosts |

### Network

- Reachable only on the office LAN; remote access via the company **VPN** (WireGuard/OpenVPN on the firewall) when authorised. No port-forwarding of the app to the internet.
- Outbound internet restricted to the allow-listed API hosts (Anthropic, GoDaddy SMTP/IMAP, WhatsApp/BSP, approved sourcing APIs, OS/package mirrors during maintenance).
- Inbound webhooks (WhatsApp delivery status, Weekday, if used) **need a public HTTPS endpoint**. Options: a small relay on a hardened DMZ host or a tunnel that forwards only `/webhooks/*` with signature verification. This decision is deferred until a webhook-based integration is approved (Q8).

## 4. Backup and disaster recovery

| Item | Method | Frequency | Retention |
|---|---|---|---|
| Database | `pg_dump -Fc` (logical) | nightly | 14 daily, 8 weekly, 12 monthly |
| Database PITR (Phase 14 option) | WAL archiving via pgBackRest | continuous | 7 days |
| Documents | `restic` incremental snapshot of the document volume | nightly | same as database |
| Config | `.env`, Caddyfile, encryption keys → **sealed offline copy** (two people) | on change | — |
| Off-site | encrypted restic repository on NAS + one off-site/cloud target approved by LeadIC | nightly | same |

Targets (to confirm): **RPO 24 h** (15 min with WAL archiving), **RTO 4 h**. A **monthly automated restore test** restores into a scratch container, runs integrity checks and row counts, and reports to admins. Without restore tests, backups are not counted as working.

## 5. Operations

- Health endpoints (`/healthz`, `/readyz`) and an Admin → System health page: DB, Redis, workers, queue depth, connector health, AI budget, last backup and last restore test.
- Update procedure: backup → `docker compose pull/build` → `alembic upgrade head` (run by an entrypoint with a lock) → smoke test → rollback script.
- Log shipping to a central syslog/Grafana Loki stack is optional if LeadIC already has one.

## 6. Phase 12 security review (2026-12-01)

| Check | Result |
|---|---|
| Every API route requires a signed-in user | Enforced by a unit test that walks all routes; only health checks, CSRF, password policy, login and password reset are public. |
| Permissions on every action | Server-side `require_permission` on each route plus record scoping (requirements, candidates' contact and CTC, own reports). Hiding menu items is only a convenience. |
| Lock-out safety | The Administrator role cannot be edited; the last active administrator cannot be removed or deactivated. |
| Secrets in logs and audit | The audit writer rejects keys such as `password`, `token`, `code`, `secret`; mailbox and MFA secrets are encrypted with the keyring. |
| Personal data leaving the system | AI calls are redacted (ADR-016); reports, notifications and exports carry names and counts, never contact details or CTC; candidate data exports are for data requests only and audited. |
| Spreadsheet injection | CSV and Excel exports prefix cells that start with `= + - @`. |
| Erasure | Anonymisation is irreversible, audited, covers merged profiles and deletes resume files after the database commit. |
| Sign-in | argon2id, breached-password list, lockout, rate limits, TOTP with replay protection, session rotation after MFA, idle and absolute timeouts. |
| Dependencies | `pip-audit`, `npm audit`, `bandit` and type checks in CI. |
| SSO | Not applicable: LeadIC email is GoDaddy (Q13), not Microsoft 365. |

### Register of external processors

| Processor | What it receives | When |
|---|---|---|
| Anthropic (Claude API) | Redacted job descriptions and resume text (no names, contact details or identifiers) | Only when the AI provider is set to Claude (Q4 approved); a LeadIC owner must accept Anthropic's data-processing terms before the production key is issued |
| GoDaddy (email) | Candidate emails sent by recruiters, replies, staff notifications | Always, for email |
| Naukri, LinkedIn, Weekday | Nothing is sent; candidates are imported from files LeadIC exports under its own subscriptions | Imports only |

