# 12 · API reference

Generated from the code by `backend/scripts/api_reference.py`; a unit test fails when it is out of date.

## Conventions

- **Base path** `/api/v1`, JSON in and out, served by the same host as the web application.
- **Sign-in** is a server session in an HttpOnly cookie (`lr_session`). Every request that changes something must echo the `lr_csrf` cookie in an `X-CSRF-Token` header (double-submit CSRF).
- **Errors** are RFC 9457 `application/problem+json` with `status`, `code`, `title`, `detail` and a `correlation_id` that matches the server log. Validation errors (422) list the fields in `errors`.
- **Access**: the column below shows the permission each endpoint needs (several means all of them). Records are scoped as well: recruiters see their assigned requirements; contact details and CTC follow ADR-017; reports follow ADR-023. Hidden records answer 404, not 403.
- **Interactive documentation** (`/api/v1/docs`) is available in development only.
- The machine-readable schema is `frontend/openapi.json` (regenerate with `python -m app.cli export-openapi --out ../frontend/openapi.json`).

183 endpoints.

## Sign-in and account

| Method | Path | Access | Request | Response |
|---|---|---|---|---|
| `GET` | `/auth/csrf` | public |  |  |
| `POST` | `/auth/login` | public | LoginIn | StageOut |
| `POST` | `/auth/logout` | password step done |  |  |
| `GET` | `/auth/me` | password step done |  | MeOut |
| `POST` | `/auth/mfa/enrol/confirm` | password step done | MfaEnrolConfirmIn | MfaEnrolConfirmOut |
| `POST` | `/auth/mfa/enrol/start` | password step done |  | MfaEnrolStartOut |
| `POST` | `/auth/mfa/verify` | password step done | MfaVerifyIn | StageOut |
| `GET` | `/auth/password-policy` | public |  | PasswordPolicyOut |
| `POST` | `/auth/password/change` | signed in | PasswordChangeIn |  |
| `POST` | `/auth/password/forgot` | public | PasswordForgotIn |  |
| `POST` | `/auth/password/reset` | public | PasswordResetIn |  |

## Users, roles and audit

| Method | Path | Access | Request | Response |
|---|---|---|---|---|
| `GET` | `/admin/audit` | `audit.view` |  | AuditPageOut |
| `GET` | `/admin/permissions` | `user.view` |  | list of PermissionOut |
| `GET` | `/admin/roles` | `user.view` |  | list of RoleOut |
| `POST` | `/admin/users` | `user.manage` | UserCreateIn | UserOut |
| `GET` | `/admin/users` | `user.view` |  | list of UserOut |
| `PATCH` | `/admin/users/{user_id}` | `user.manage` | UserUpdateIn | UserOut |
| `POST` | `/admin/users/{user_id}/mfa-reset` | `user.manage` |  |  |
| `POST` | `/admin/users/{user_id}/resend-invite` | `user.manage` |  |  |
| `GET` | `/admin/users/{user_id}/sessions` | `session.manage` |  | list of SessionOut |
| `POST` | `/admin/users/{user_id}/sessions/revoke` | `session.manage` |  |  |

## Security and privacy

| Method | Path | Access | Request | Response |
|---|---|---|---|---|
| `GET` | `/admin/audit/export` | `audit.view` |  | file (csv) |
| `POST` | `/admin/roles` | `role.manage` | RoleIn | RoleDetailOut |
| `DELETE` | `/admin/roles/{code}` | `role.manage` |  |  |
| `PATCH` | `/admin/roles/{code}` | `role.manage` | RoleUpdateIn | RoleDetailOut |
| `GET` | `/admin/security` | `settings.manage` |  | SecuritySettings |
| `PUT` | `/admin/security` | `settings.manage` | SecuritySettings | SecuritySettings |
| `GET` | `/privacy/candidates/{candidate_id}/export` | `privacy.manage` |  |  |
| `POST` | `/privacy/requests` | `privacy.manage` | DsrIn | DsrOut |
| `GET` | `/privacy/requests` | `privacy.manage` |  | list of DsrOut |
| `PATCH` | `/privacy/requests/{request_id}` | `privacy.manage` | DsrUpdateIn | DsrOut |
| `POST` | `/privacy/requests/{request_id}/erase` | `privacy.manage` |  | DsrOut |
| `POST` | `/privacy/requests/{request_id}/withdraw-consent` | `privacy.manage` |  | DsrOut |
| `GET` | `/privacy/retention` | `privacy.manage` |  | RetentionOut |
| `POST` | `/privacy/retention/anonymise` | `privacy.manage` | AnonymiseIn | Response Retention Anonymise Api V1 Privacy Retention Anonymise Post |
| `POST` | `/privacy/retention/renewals` | `privacy.manage` |  | RenewalOut |

## VLSI domains and skills

| Method | Path | Access | Request | Response |
|---|---|---|---|---|
| `GET` | `/taxonomy/domains` | signed in |  | list of DomainOut |
| `POST` | `/taxonomy/skills` | `requirement.manage` | SkillIn | SkillOut |
| `GET` | `/taxonomy/skills` | signed in |  | list of SkillOut |

## Clients

| Method | Path | Access | Request | Response |
|---|---|---|---|---|
| `POST` | `/clients` | `client.manage` | ClientIn | ClientOut |
| `GET` | `/clients` | `client.view` |  | list of ClientSummaryOut |
| `GET` | `/clients/{client_id}` | `client.view` |  | ClientOut |
| `PATCH` | `/clients/{client_id}` | `client.manage` | ClientUpdateIn | ClientOut |
| `POST` | `/clients/{client_id}/contacts` | `client.manage` | ContactIn | ContactOut |
| `PATCH` | `/clients/{client_id}/contacts/{contact_id}` | `client.manage` | ContactUpdateIn | ContactOut |

## Requirements

| Method | Path | Access | Request | Response |
|---|---|---|---|---|
| `POST` | `/requirements` | `requirement.manage` | RequirementCreateIn | RequirementOut |
| `GET` | `/requirements` | signed in |  | RequirementPageOut |
| `GET` | `/requirements/assignable-users` | `requirement.assign` |  | list of AssignableUserOut |
| `GET` | `/requirements/{requirement_id}` | signed in |  | RequirementOut |
| `PATCH` | `/requirements/{requirement_id}` | `requirement.manage` | RequirementUpdateIn | RequirementOut |
| `POST` | `/requirements/{requirement_id}/assignments` | `requirement.assign` | AssignIn | RequirementOut |
| `DELETE` | `/requirements/{requirement_id}/assignments/{assignment_id}` | `requirement.assign` |  | RequirementOut |
| `PATCH` | `/requirements/{requirement_id}/assignments/{assignment_id}` | `requirement.assign` | AssignmentUpdateIn | RequirementOut |
| `POST` | `/requirements/{requirement_id}/documents` | `requirement.manage` | form with file upload | UploadOut |
| `GET` | `/requirements/{requirement_id}/documents/{document_id}/download` | signed in |  |  |
| `GET` | `/requirements/{requirement_id}/history` | signed in |  | list of HistoryOut |
| `POST` | `/requirements/{requirement_id}/status` | `requirement.manage` | StatusChangeIn | RequirementOut |

## Candidates

| Method | Path | Access | Request | Response |
|---|---|---|---|---|
| `POST` | `/candidates` | `candidate.edit` | CandidateCreateIn | CandidateOut |
| `GET` | `/candidates` | `candidate.view` |  | CandidatePageOut |
| `GET` | `/candidates/check-duplicates` | `candidate.view` |  | list of DuplicateOut |
| `POST` | `/candidates/resume-preview` | `candidate.edit` | form with file upload | ResumePreviewOut |
| `GET` | `/candidates/{candidate_id}` | `candidate.view` |  | CandidateOut |
| `PATCH` | `/candidates/{candidate_id}` | `candidate.edit` | CandidateUpdateIn | CandidateOut |
| `GET` | `/candidates/{candidate_id}/applications` | `candidate.view` |  | list of CandidateApplicationOut |
| `GET` | `/candidates/{candidate_id}/consents` | `candidate.view` |  | list of ConsentOut |
| `POST` | `/candidates/{candidate_id}/consents` | `candidate.edit` | ConsentIn | list of ConsentOut |
| `POST` | `/candidates/{candidate_id}/notes` | `candidate.edit` | NoteIn | list of NoteOut |
| `GET` | `/candidates/{candidate_id}/notes` | `candidate.view` |  | list of NoteOut |
| `GET` | `/candidates/{candidate_id}/resumes` | `candidate.view` |  | list of ResumeOut |
| `POST` | `/candidates/{candidate_id}/resumes` | `candidate.edit` | form with file upload | ResumeUploadOut |
| `GET` | `/candidates/{candidate_id}/resumes/{resume_id}/download` | `candidate.view` |  |  |
| `POST` | `/candidates/{candidate_id}/reveal` | `candidate.reveal_contact` | RevealIn | CandidateOut |
| `POST` | `/candidates/{candidate_id}/sources` | `candidate.edit` | SourceIn | list of SourceOut |
| `GET` | `/candidates/{candidate_id}/sources` | `candidate.view` |  | list of SourceOut |
| `POST` | `/candidates/{candidate_id}/verify` | `candidate.edit` |  | CandidateOut |

## Pipeline

| Method | Path | Access | Request | Response |
|---|---|---|---|---|
| `GET` | `/applications/{application_id}/history` | signed in |  | list of StageHistoryOut |
| `POST` | `/applications/{application_id}/stage` | `application.manage` | MoveIn | ApplicationOut |
| `GET` | `/pipeline/stages` | signed in |  | list of PipelineStageOut |
| `POST` | `/requirements/{requirement_id}/applications` | `application.manage` | AddCandidateIn | ApplicationOut |
| `GET` | `/requirements/{requirement_id}/applications` | signed in |  | list of ApplicationOut |

## Duplicates

| Method | Path | Access | Request | Response |
|---|---|---|---|---|
| `GET` | `/candidates/{candidate_id}/duplicates` | `candidate.view` |  | CandidateDuplicatesOut |
| `POST` | `/candidates/{candidate_id}/scan-duplicates` | `duplicate.review` |  | list of CaseOut |
| `GET` | `/duplicates` | `duplicate.review` |  | CasePageOut |
| `GET` | `/duplicates/counts` | `duplicate.review` |  | CountsOut |
| `GET` | `/duplicates/{case_id}` | `duplicate.review` |  | CaseDetailOut |
| `POST` | `/duplicates/{case_id}/decision` | `duplicate.review` | DecisionIn | CaseOut |
| `POST` | `/duplicates/{case_id}/merge` | `duplicate.merge` | MergeIn | MergeOut |
| `POST` | `/merges/{merge_id}/unmerge` | `duplicate.merge` |  | MergeOut |

## AI and matching

| Method | Path | Access | Request | Response |
|---|---|---|---|---|
| `GET` | `/admin/ai/settings` | `ai.manage` |  | AISettingsOut |
| `PUT` | `/admin/ai/settings` | `ai.manage` | AISettingsIn | AISettingsOut |
| `GET` | `/admin/ai/usage` | `ai.manage` |  | Response Ai Usage Api V1 Admin Ai Usage Get |
| `GET` | `/admin/scoring-profile` | `candidate.view` |  | WeightsOut |
| `PUT` | `/admin/scoring-profile` | `ai.manage` | WeightsIO | WeightsOut |
| `POST` | `/candidates/{candidate_id}/ai/parse-resume` | `candidate.edit` |  | ResumeSuggestionOut |
| `POST` | `/requirements/{requirement_id}/ai/parse-jd` | `requirement.manage` |  | JdSuggestionOut |
| `GET` | `/requirements/{requirement_id}/matches` | `candidate.view` |  | MatchListOut |
| `POST` | `/requirements/{requirement_id}/matches/{candidate_id}/explain` | `candidate.view` |  | ExplanationOut |

## Sourcing and imports

| Method | Path | Access | Request | Response |
|---|---|---|---|---|
| `GET` | `/admin/integrations` | `integration.manage` |  | list of IntegrationOut |
| `PUT` | `/admin/integrations/{key}` | `integration.manage` | ModeIn | list of IntegrationOut |
| `GET` | `/imports` | `sourcing.run` |  | list of BatchOut |
| `POST` | `/imports/resumes` | `sourcing.run` | form with file upload | BatchOut |
| `POST` | `/imports/spreadsheet` | `sourcing.run` | form with file upload | BatchOut |
| `GET` | `/imports/{import_id}` | `sourcing.run` |  | BatchOut |
| `POST` | `/imports/{import_id}/cancel` | `sourcing.run` |  | BatchOut |
| `POST` | `/imports/{import_id}/confirm` | `sourcing.run` | ConfirmIn | BatchOut |
| `POST` | `/imports/{import_id}/process` | `sourcing.run` |  | BatchOut |
| `GET` | `/imports/{import_id}/rows` | `sourcing.run` |  | list of RowOut |
| `PATCH` | `/imports/{import_id}/rows/{row_id}` | `sourcing.run` | RowEditIn | RowOut |
| `POST` | `/requirements/{requirement_id}/sourcing/assistant` | `sourcing.run` |  | StrategyOut |
| `GET` | `/requirements/{requirement_id}/sourcing/assistant` | `sourcing.run` |  | Response Latest Strategy Api V1 Requirements  Requirement Id  Sourcing Assistant Get |
| `POST` | `/requirements/{requirement_id}/sourcing/mock-search` | `sourcing.run` | MockSearchIn | MockSearchOut |
| `GET` | `/requirements/{requirement_id}/sourcing/runs` | `sourcing.run` |  | list of RunOut |
| `POST` | `/requirements/{requirement_id}/sourcing/runs` | `sourcing.run` | RunIn | RunOut |
| `GET` | `/requirements/{requirement_id}/sourcing/search` | `sourcing.run` |  | SearchOut |

## Messages

| Method | Path | Access | Request | Response |
|---|---|---|---|---|
| `GET` | `/admin/messaging` | `settings.manage` |  | MessagingSettings |
| `PUT` | `/admin/messaging` | `settings.manage` | MessagingSettings | MessagingSettings |
| `GET` | `/candidates/{candidate_id}/communications` | `candidate.view` |  | list of CommOut |
| `POST` | `/communications` | `message.draft` | DraftIn | CommOut |
| `GET` | `/communications` | signed in |  | list of CommOut |
| `POST` | `/communications/ai-draft` | `message.draft` | AIDraftIn | AIDraftOut |
| `GET` | `/communications/approvals` | `message.approve` |  | list of CommOut |
| `POST` | `/communications/log` | `message.draft` | LogIn | CommOut |
| `POST` | `/communications/preview` | `message.draft` | PreviewIn | PreviewOut |
| `PATCH` | `/communications/{comm_id}` | `message.draft` | DraftEditIn | CommOut |
| `POST` | `/communications/{comm_id}/approve` | `message.approve` |  | CommOut |
| `POST` | `/communications/{comm_id}/cancel` | `message.draft` |  | CommOut |
| `POST` | `/communications/{comm_id}/reject` | `message.approve` | RejectIn | CommOut |
| `POST` | `/communications/{comm_id}/retry` | `message.draft` |  | CommOut |
| `POST` | `/communications/{comm_id}/send` | `message.draft` |  | CommOut |
| `DELETE` | `/me/mailbox` | `message.draft` |  |  |
| `GET` | `/me/mailbox` | `message.draft` |  | MailboxStatusOut |
| `PUT` | `/me/mailbox` | `message.draft` | MailboxIn | MailboxOut |
| `POST` | `/me/mailbox/verify` | `message.draft` |  | MailboxOut |
| `GET` | `/message-placeholders` | `message.draft` |  | Response Placeholders Api V1 Message Placeholders Get |
| `POST` | `/message-templates` | `message.approve` | TemplateIn | TemplateOut |
| `GET` | `/message-templates` | `message.draft` |  | list of TemplateOut |
| `PUT` | `/message-templates/{template_id}` | `message.approve` | TemplateIn | TemplateOut |

## Hiring steps

| Method | Path | Access | Request | Response |
|---|---|---|---|---|
| `POST` | `/applications/{application_id}/interviews` | signed in | InterviewIn | ScheduledOut |
| `POST` | `/applications/{application_id}/offers` | signed in | OfferIn | OfferOut |
| `GET` | `/applications/{application_id}/overview` | signed in |  | OverviewOut |
| `POST` | `/applications/{application_id}/screening/questions` | signed in |  | QuestionsOut |
| `POST` | `/applications/{application_id}/screenings` | signed in | ScreeningIn | ScreeningOut |
| `POST` | `/applications/{application_id}/shortlist` | signed in | ShortlistIn | ApprovalOut |
| `GET` | `/applications/{application_id}/submission-prep` | signed in |  | SubmissionPrepOut |
| `POST` | `/applications/{application_id}/submissions` | signed in | SubmissionIn | SubmissionOut |
| `GET` | `/approvals` | signed in |  | list of InboxOut |
| `POST` | `/approvals/{request_id}/decide` | signed in | ApprovalDecisionIn | ApprovalOut |
| `POST` | `/approvals/{request_id}/withdraw` | signed in |  | ApprovalOut |
| `POST` | `/communications/batches/{batch_id}/approve` | `message.approve` |  | BatchApprovalOut |
| `GET` | `/interviewers` | `interview.manage` |  | list of InterviewerOptionOut |
| `GET` | `/interviews/upcoming` | signed in |  | list of UpcomingOut |
| `PATCH` | `/interviews/{interview_id}` | signed in | RescheduleIn | ScheduledOut |
| `POST` | `/interviews/{interview_id}/cancel` | signed in | CancelIn | ScheduledOut |
| `POST` | `/interviews/{interview_id}/feedback` | signed in | FeedbackIn | FeedbackOut |
| `POST` | `/interviews/{interview_id}/no-show` | signed in |  | InterviewOut |
| `PATCH` | `/joining/{joining_id}` | signed in | JoiningIn | JoiningOut |
| `PATCH` | `/offers/{offer_id}` | signed in | OfferIn | OfferOut |
| `POST` | `/offers/{offer_id}/release` | signed in |  | OfferOut |
| `POST` | `/offers/{offer_id}/response` | signed in | OfferResponseIn | OfferOut |
| `POST` | `/offers/{offer_id}/revoke` | signed in | ReasonIn | OfferOut |
| `POST` | `/offers/{offer_id}/submit` | signed in |  | OfferOut |
| `POST` | `/requirements/{requirement_id}/applications/bulk-stage` | signed in | BulkStageIn | Response Bulk Stage Api V1 Requirements  Requirement Id  Applications Bulk Stage Post |
| `POST` | `/requirements/{requirement_id}/bulk-message` | signed in | BulkMessageIn | BulkMessageOut |
| `PATCH` | `/submissions/{submission_id}` | signed in | SubmissionEditIn | SubmissionOut |
| `POST` | `/submissions/{submission_id}/feedback` | signed in | ClientFeedbackIn | SubmissionOut |
| `POST` | `/submissions/{submission_id}/send` | `submission.approve` |  | SubmissionOut |
| `POST` | `/submissions/{submission_id}/submit` | signed in |  | SubmissionOut |

## Notifications

| Method | Path | Access | Request | Response |
|---|---|---|---|---|
| `GET` | `/admin/notifications` | `settings.manage` |  | NotificationAdminOut |
| `PUT` | `/admin/notifications` | `settings.manage` | NotificationSettings | NotificationAdminOut |
| `GET` | `/notifications` | signed in |  | NotificationList |
| `GET` | `/notifications/preferences` | signed in |  | list of ChoiceOut |
| `PUT` | `/notifications/preferences` | signed in | list of ChoiceIn | list of ChoiceOut |
| `POST` | `/notifications/read-all` | signed in |  | UnreadOut |
| `GET` | `/notifications/unread` | signed in |  | UnreadOut |
| `POST` | `/notifications/{notification_id}/read` | signed in |  | NotificationOut |

## Dashboards and reports

| Method | Path | Access | Request | Response |
|---|---|---|---|---|
| `GET` | `/dashboard/admin` | `report.view_all` |  | AdminDashboard |
| `GET` | `/dashboard/manager` | `report.view_team` |  | ManagerDashboard |
| `GET` | `/dashboard/me` | `report.view_own` |  | RecruiterDashboard |
| `GET` | `/report-targets` | `report.view_team` |  | TargetSettings |
| `PUT` | `/report-targets` | `requirement.assign` | TargetSettings | TargetSettings |
| `GET` | `/reports` | signed in |  | list of ReportInfo |
| `GET` | `/reports/{key}` | signed in |  | ReportOut |
| `GET` | `/reports/{key}/export` | signed in |  | file (csv, sheet) |
