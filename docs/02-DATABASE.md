# 02 · Database Design and ER Diagram

Status: **Phase 1 draft, awaiting approval** · PostgreSQL 17 · Migrations: Alembic

## 1. Modelling rules

1. **Candidate master ≠ application.** `candidates` holds *who the person is*. `candidate_applications` holds *one person's journey for one requirement*. Statuses, scores, feedback, submissions, interviews and offers hang off the application, never off the master profile.
2. **Append-only history** for status changes (`candidate_status_history`), merges (`candidate_merge_history`), AI outputs (`ai_analysis_results`) and audit (`audit_logs`).
3. **Soft states, not deletes**, for business records (`status`, `archived_at`). Hard deletion happens only through the retention/erasure workflow, which is itself audited.
4. **Primary keys:** `uuid` (UUIDv7, time-ordered, generated in the app) for every table, so IDs cannot be enumerated in URLs. Human-readable codes are added where people quote them: `CAN-000123`, `REQ-2026-0042`, `CLI-0017`.
5. **Timestamps:** `created_at`, `updated_at` (`timestamptz`, UTC); `created_by`/`updated_by` FK → `users` on business tables. India time (IST) is applied only in display.
6. **Money:** `numeric(12,2)` + `currency char(3)` default `INR`; CTC stored as annual amount.
7. **Controlled vocabularies** (domains, skills, stages) are tables, not enums, so admins can extend them. Small, fixed technical sets (channel, source type) are Postgres enums.
8. Concurrency: `version int` column on editable aggregates for optimistic locking.

## 2. Entity overview by domain

### A. Identity and access

```mermaid
erDiagram
  users ||--o{ user_roles : has
  roles ||--o{ user_roles : granted
  roles ||--o{ role_permissions : includes
  permissions ||--o{ role_permissions : in
  users ||--o{ sessions : opens
  users ||--o{ audit_logs : performs

  users {
    uuid id PK
    citext email UK
    text full_name
    text password_hash "argon2id"
    bool is_active
    text mfa_secret_enc "TOTP, encrypted"
    int failed_logins
    timestamptz locked_until
    timestamptz last_login_at
  }
  roles {
    uuid id PK
    text code UK "admin|manager|recruiter|custom"
    text name
    bool is_system
  }
  permissions {
    uuid id PK
    text code UK "candidate.view_contact, offer.approve ..."
    text description
  }
  user_roles { uuid user_id FK
    uuid role_id FK }
  role_permissions { uuid role_id FK
    uuid permission_id FK }
  sessions {
    uuid id PK
    uuid user_id FK
    bytea token_hash UK
    timestamptz expires_at
    inet ip
    text user_agent
  }
  audit_logs {
    uuid id PK
    timestamptz at
    uuid actor_id FK
    text action "candidate.merge, export.run ..."
    text entity_type
    uuid entity_id
    jsonb before
    jsonb after
    inet ip
    text correlation_id
  }
```

### B. Clients and requirements

```mermaid
erDiagram
  clients ||--o{ client_contacts : has
  clients ||--o{ job_requirements : owns
  job_requirements ||--o{ requirement_assignments : assigned
  users ||--o{ requirement_assignments : works
  job_requirements ||--o{ requirement_skills : needs
  skills ||--o{ requirement_skills : referenced
  job_requirements ||--o{ requirement_documents : has
  vlsi_domains ||--o{ job_requirements : classifies
  vlsi_domains ||--o{ vlsi_domains : parent_of
  skills ||--o{ skill_aliases : known_as

  clients {
    uuid id PK
    text code UK
    text name
    text industry
    text status "active|inactive"
    text notes
  }
  client_contacts {
    uuid id PK
    uuid client_id FK
    text name
    citext email
    text phone
    text role
  }
  job_requirements {
    uuid id PK
    text code UK
    uuid client_id FK
    text title
    text status "draft|pending_approval|active|on_hold|closed|cancelled"
    uuid domain_id FK
    uuid subdomain_id FK
    numeric exp_min
    numeric exp_max
    numeric ctc_min
    numeric ctc_max
    text locations "array"
    text work_mode
    int vacancies
    text priority
    int notice_max_days
    text education_req
    date deadline
    int sourcing_target
    text jd_text
    jsonb jd_parsed "AI output after manager edits"
    uuid scoring_profile_id FK
    uuid created_by FK
    uuid approved_by FK
    timestamptz activated_at
  }
  requirement_assignments {
    uuid id PK
    uuid requirement_id FK
    uuid recruiter_id FK
    int daily_target
    int submission_target
    bool is_lead
    timestamptz assigned_at
    timestamptz unassigned_at
  }
  requirement_skills {
    uuid requirement_id FK
    uuid skill_id FK
    text importance "mandatory|preferred"
    numeric min_years
  }
  requirement_documents {
    uuid id PK
    uuid requirement_id FK
    uuid file_id FK
    int version
  }
  skills {
    uuid id PK
    text name UK
    text category "skill|tool|methodology|language|protocol"
    text vendor "Synopsys, Cadence, Siemens ..."
  }
  skill_aliases { uuid skill_id FK
    citext alias UK }
  vlsi_domains {
    uuid id PK
    uuid parent_id FK "NULL = domain, set = subdomain"
    text name "RTL Design, DV, DFT, PD, STA, Analog, AMS, Layout ..."
  }
```

### C. Candidate master and talent pool

```mermaid
erDiagram
  candidates ||--o{ candidate_identifiers : identified_by
  candidates ||--o{ candidate_sources : sourced_from
  candidates ||--o{ candidate_resumes : has
  candidates ||--o{ candidate_skills : has
  candidates ||--o{ candidate_employments : worked_at
  candidates ||--o{ candidate_educations : studied
  candidates ||--o{ candidate_consents : grants
  candidates ||--o{ candidate_notes : about
  candidates ||--o| candidates : merged_into
  skills ||--o{ candidate_skills : referenced
  stored_files ||--o{ candidate_resumes : stores
  import_batches ||--o{ candidate_sources : produced

  candidates {
    uuid id PK
    text code UK
    text status "active|merged|anonymised|deleted"
    uuid merged_into_id FK
    text full_name
    citext primary_email
    text primary_phone_e164
    text linkedin_url
    text current_location
    text preferred_locations "array"
    numeric total_exp_years
    numeric relevant_exp_years
    text current_employer
    text current_title
    uuid domain_id FK
    uuid subdomain_id FK
    numeric current_ctc
    numeric expected_ctc
    int notice_days
    text availability "immediate|serving_notice|not_looking|unknown"
    uuid owner_recruiter_id FK
    bool do_not_contact
    timestamptz last_verified_at
    timestamptz last_activity_at
    tsvector search_doc
    int version
  }
  candidate_identifiers {
    uuid id PK
    uuid candidate_id FK
    text kind "email|phone|linkedin|naukri_id|weekday_id"
    text value_normalised "indexed, NOT unique"
    bool is_primary
    bool verified
  }
  candidate_sources {
    uuid id PK
    uuid candidate_id FK
    text source "naukri|linkedin|weekday|referral|internal|direct|other"
    text external_id
    text external_url
    uuid import_batch_id FK
    uuid sourced_by FK
    uuid requirement_id FK "sourced for"
    timestamptz sourced_at
    jsonb raw_payload_ref "pointer, not raw PII dump"
  }
  candidate_resumes {
    uuid id PK
    uuid candidate_id FK
    uuid file_id FK
    int version
    bool is_current
    text extracted_text
    jsonb parsed "structured resume"
    vector embedding "pgvector(384)"
    bytea minhash
    text parse_status
  }
  candidate_skills {
    uuid candidate_id FK
    uuid skill_id FK
    numeric years
    text evidence "AI|recruiter|self"
    bool confirmed
  }
  candidate_employments {
    uuid id PK
    uuid candidate_id FK
    text employer_name
    text employer_normalised
    text title
    date start_date
    date end_date
    text projects_summary
  }
  candidate_educations {
    uuid id PK
    uuid candidate_id FK
    text degree
    text specialisation
    text institute
    int grad_year
  }
  candidate_consents {
    uuid id PK
    uuid candidate_id FK
    text purpose "recruitment|talent_pool|marketing"
    text channel "email|whatsapp|phone|any"
    text state "granted|withdrawn|unknown"
    text evidence
    timestamptz recorded_at
    timestamptz expires_at
  }
  candidate_notes {
    uuid id PK
    uuid candidate_id FK
    uuid application_id FK "optional"
    uuid author_id FK
    text body
    text visibility "team|private"
  }
  stored_files {
    uuid id PK
    text storage_key
    text original_name
    text mime
    bigint size
    bytea sha256
    text scan_status "pending|clean|infected"
    uuid uploaded_by FK
  }
  import_batches {
    uuid id PK
    text source
    text kind "csv|xlsx|resume_zip|api"
    uuid file_id FK
    text status
    int rows_total
    int rows_created
    int rows_attached
    int rows_flagged
    uuid created_by FK
  }
```

### D. Duplicate management

```mermaid
erDiagram
  candidates ||--o{ duplicate_review_cases : "candidate_a / candidate_b"
  duplicate_review_cases ||--o| candidate_merge_history : resolved_by
  candidates ||--o{ candidate_merge_history : "master / merged"

  duplicate_review_cases {
    uuid id PK
    uuid candidate_a_id FK "existing"
    uuid candidate_b_id FK "new / other"
    text classification "exact|high|medium|low"
    numeric confidence
    jsonb reasons "per-comparator evidence"
    text status "open|confirmed_merged|kept_separate|investigating"
    uuid reviewed_by FK
    timestamptz reviewed_at
    text review_note
  }
  candidate_merge_history {
    uuid id PK
    uuid master_id FK
    uuid merged_id FK
    uuid case_id FK
    jsonb master_snapshot
    jsonb merged_snapshot
    jsonb field_choices "which value won per field"
    jsonb moved_rows "table -> [ids] for unmerge"
    uuid approved_by FK
    timestamptz merged_at
    timestamptz unmerged_at
  }
```

A unique partial index on `(least(a,b), greatest(a,b)) WHERE status='open'` prevents duplicate cases for the same pair.

### E. Applications and pipeline

```mermaid
erDiagram
  candidates ||--o{ candidate_applications : applies
  job_requirements ||--o{ candidate_applications : receives
  pipeline_stages ||--o{ candidate_applications : current
  candidate_applications ||--o{ candidate_status_history : logs
  candidate_applications ||--o{ candidate_screenings : screened
  candidate_applications ||--o{ client_submissions : submitted
  candidate_applications ||--o{ interviews : interviewed
  interviews ||--o{ interview_feedback : receives
  candidate_applications ||--o{ offers : offered
  offers ||--o| joining_records : results_in
  candidate_applications ||--o{ approval_requests : requires
  ai_analysis_results ||--o{ candidate_applications : scores

  pipeline_stages {
    uuid id PK
    text code UK
    text name
    int sort_order
    text category "open|active|success|closed_negative|closed_neutral"
    bool requires_approval
    bool is_active
  }
  candidate_applications {
    uuid id PK
    uuid candidate_id FK
    uuid requirement_id FK
    uuid stage_id FK
    uuid recruiter_id FK
    text origin "rediscovered|sourced|referral|applied"
    numeric match_score
    uuid match_result_id FK
    text ai_recommendation
    jsonb flags
    timestamptz stage_changed_at
    int version
  }
  candidate_status_history {
    uuid id PK
    uuid application_id FK
    uuid from_stage_id FK
    uuid to_stage_id FK
    uuid changed_by FK
    text reason
    timestamptz changed_at
  }
  candidate_screenings {
    uuid id PK
    uuid application_id FK
    uuid recruiter_id FK
    jsonb questions
    jsonb answers
    int rating
    text outcome "proceed|hold|not_proceed"
    text notes
  }
  client_submissions {
    uuid id PK
    uuid application_id FK
    uuid client_contact_id FK
    text profile_summary
    uuid resume_file_id FK
    text status "draft|pending_approval|submitted|shortlisted|rejected|on_hold"
    uuid approved_by FK
    timestamptz submitted_at
    text client_feedback
  }
  interviews {
    uuid id PK
    uuid application_id FK
    int round_no
    text round_type "technical|managerial|hr|client"
    timestamptz scheduled_start
    timestamptz scheduled_end
    text mode "in_person|video|phone"
    text meeting_link
    text calendar_event_id
    text status "scheduled|completed|no_show|cancelled|rescheduled"
  }
  interview_feedback {
    uuid id PK
    uuid interview_id FK
    uuid interviewer_user_id FK
    text interviewer_external_name
    jsonb ratings
    text recommendation "hire|no_hire|hold"
    text comments
    bool is_final
  }
  offers {
    uuid id PK
    uuid application_id FK
    numeric expected_ctc
    numeric offered_ctc
    text designation
    date released_on
    date expected_joining
    text status "draft|pending_approval|released|accepted|declined|revoked"
    uuid approved_by FK
  }
  joining_records {
    uuid id PK
    uuid offer_id FK
    date notice_end_date
    date joined_on
    text status "awaiting|joined|no_show|deferred"
    uuid confirmed_by FK
  }
  approval_requests {
    uuid id PK
    text kind "shortlist|client_submission|offer|bulk_outreach|merge"
    text entity_type
    uuid entity_id
    uuid requested_by FK
    uuid approver_id FK
    text status "pending|approved|rejected|withdrawn"
    text comment
    timestamptz decided_at
  }
```

**Key constraint:** `UNIQUE (candidate_id, requirement_id)` on `candidate_applications`. One candidate can have only one live journey per requirement and any number of journeys across requirements. A re-application after closure reopens the record and adds history; it never creates a second master.

### F. Communications, notifications, AI, integrations, governance

```mermaid
erDiagram
  candidates ||--o{ communications : receives
  candidate_applications ||--o{ communications : about
  communication_templates ||--o{ communications : based_on
  users ||--o{ notifications : gets
  integration_configurations ||--o{ integration_sync_jobs : runs
  scoring_profiles ||--o{ ai_analysis_results : used_by

  communication_templates {
    uuid id PK
    text channel "email|whatsapp|linkedin_assisted"
    text purpose
    text body
    text external_template_id "WhatsApp approved template"
    bool auto_send_allowed
    text status
  }
  communications {
    uuid id PK
    uuid candidate_id FK
    uuid application_id FK
    text channel
    text direction "outbound|inbound"
    text status "draft|pending_approval|approved|queued|sent|delivered|read|replied|failed"
    text subject
    text body
    bool ai_drafted
    uuid approved_by FK
    text provider_message_id
    text thread_id
    timestamptz sent_at
  }
  notifications {
    uuid id PK
    uuid user_id FK
    text type "12 kinds, spec section 15"
    text title
    text body
    text link
    text dedupe_key "unique per user"
    bool in_app
    timestamptz read_at
    text email_state "none|pending|sent|failed"
  }
  ai_analysis_results {
    uuid id PK
    text task "jd.parse|resume.parse|match.score|match.explain|..."
    text entity_type
    uuid entity_id
    uuid related_requirement_id FK
    text provider
    text model
    text prompt_version
    bytea input_hash
    jsonb output
    numeric score
    uuid scoring_profile_id FK
    int tokens_in
    int tokens_out
    numeric cost_usd
    uuid requested_by FK
  }
  scoring_profiles {
    uuid id PK
    text name
    int version
    jsonb weights
    bool is_default
    uuid created_by FK
  }
  integration_configurations {
    uuid id PK
    text provider "naukri|linkedin|weekday|smtp_imap|whatsapp|anthropic"
    text mode "disabled|mock|file_import|assisted|live"
    jsonb settings
    bytea secrets_enc "AES-256-GCM"
    timestamptz last_health_at
    text health
  }
  integration_sync_jobs {
    uuid id PK
    uuid integration_id FK
    text job_type
    text status
    jsonb params
    jsonb result_summary
    text error
    int quota_used
    timestamptz started_at
    timestamptz finished_at
  }
```

Supporting tables (no diagram needed): `system_settings`, `notification_preferences`, `retention_policies`, `data_subject_requests` (access/correction/erasure requests from candidates), `saved_searches`, `import_rows` (per-row import outcome), `tags` / `candidate_tags`.

## 3. Important relationships explained

| Relationship | Why it is modelled this way |
|---|---|
| `candidates` 1—N `candidate_applications` N—1 `job_requirements` | Core rediscovery requirement: one person, many independent journeys. Rejected for REQ-A and shortlisted for REQ-B coexist. |
| `candidate_applications` 1—N `candidate_status_history` | Status is never overwritten. The current stage is denormalised on the application for fast boards; history is the source of truth for reports and ageing. |
| `candidates` 1—N `candidate_identifiers` (non-unique) | A person can have several emails/phones. Uniqueness is **not** enforced because unresolved duplicates legitimately exist until a human reviews them. Indexed for O(log n) dedupe lookups. |
| `candidates.merged_into_id` self-reference | Old IDs and links keep resolving to the master after a merge (URLs, external references, reports). |
| `candidate_merge_history.moved_rows` | Records exactly which child rows moved, so an incorrect merge can be reversed without data loss. |
| `candidate_sources` 1 row per (candidate, source event) | Shows every platform the person came from and how often they were re-sourced; feeds source-effectiveness and "database reuse" reports. |
| `candidate_resumes` versioned with `is_current` | Older resumes are kept (history, merge preservation); only the current one is embedded and searched by default. |
| `requirement_assignments` with `unassigned_at` | Workload history: who worked a requirement and when. Needed for recruiter KPIs. |
| `ai_analysis_results` referenced by applications | Every displayed score links to the exact model, prompt version and weights that produced it (explainability and audit). |
| `approval_requests` polymorphic | One approval inbox for managers across shortlists, submissions, offers, bulk outreach and merges. |

## 4. Indexing plan (initial)

| Purpose | Index |
|---|---|
| Dedupe lookups | `candidate_identifiers (kind, value_normalised)` btree |
| Name similarity | `candidates USING gin (full_name gin_trgm_ops)` |
| Keyword / Boolean search | `candidates USING gin (search_doc)` (tsvector of name, title, skills, employers, resume text; maintained by trigger) |
| Semantic rediscovery | `candidate_resumes USING hnsw (embedding vector_cosine_ops) WHERE is_current` |
| Filters | `candidates (domain_id, subdomain_id)`, `(total_exp_years)`, `(notice_days)`, `(status)` partial `WHERE status='active'` |
| Pipeline boards | `candidate_applications (requirement_id, stage_id)`, `(recruiter_id, stage_id)` |
| Ageing / reports | `candidate_status_history (application_id, changed_at)`, `(to_stage_id, changed_at)` |
| Audit | `audit_logs (entity_type, entity_id, at)`, `(actor_id, at)`; monthly range partitioning once volume warrants |

## 5. Data protection in the schema

- Contact fields and CTC are visible only with `candidate.view_contact` / `candidate.view_compensation` permissions. Masking is applied in the API serialiser, not just in the UI. Revealing contact details for a candidate outside one's assignments is audit-logged.
- Integration secrets and TOTP secrets are encrypted at the application level (AES-256-GCM, key from environment/secret file). Resume files and the database volume sit on encrypted disks (see 04).
- **Anonymisation** (retention expiry or erasure request) replaces PII columns with nulls/hashes, deletes files and identifiers, and keeps non-identifying statistics so historical reports still add up.
