# 10 · Administrator guide

For: LeadIC Recruit administrators. Everything here is under **Administration** in the left-hand menu unless noted. Every change you make is recorded in the audit log.

## 1. Signing in

- Administrators and managers must use **two-step verification** (an authenticator app such as Microsoft Authenticator or Google Authenticator). Set it up at your first sign-in and **save the recovery codes** somewhere safe; each works once if you lose your phone.
- Sessions end after 30 minutes without activity and after 12 hours in any case.
- If someone loses their phone and their codes, open **Users**, choose the person and **Reset two-step verification**; they set it up again at the next sign-in.

## 2. People and roles

**Users**
- *Add user*: name, work email and one or more roles. The person receives an invitation email with a link valid for 72 hours (*Resend invitation* if it expires).
- *Deactivate* someone who leaves: they are signed out at once and cannot sign in. Their history stays. The last active administrator cannot be deactivated.
- *Sessions*: see where someone is signed in and sign them out everywhere.

**Roles and permissions**
- Built-in roles: **Administrator** (everything, cannot be changed), **Manager**, **Recruiter**.
- Change what Managers or Recruiters may do, or create a role (for example a "Sourcer" who can search candidates and run imports only). Give it to people under *Users*. Changes apply on their next click.
- Recruiters see every candidate's phone and email by default (decision Q6). To hide them again, remove "See contact details without an audited reveal" from the Recruiter role; recruiters then use an audited *Reveal* button.
- Salary (CTC) is visible only to the candidate's owner, recruiters on that requirement, and roles with "See current and expected CTC".

## 3. Security

**Security**
- *Require two-step verification for everyone*: recruiters and custom roles set it up at their next sign-in.
- *Answer data requests within (days)*: the due date for candidates' privacy requests (default 30).
- *Retention*: **off**. LeadIC keeps candidate data without a time limit (ADR-026). If you ever ask old candidates whether to stay, they have 1 month to reply. Candidates can still ask for their data to be deleted at any time (§4).

**Audit log**
- Every sign-in, permission change, export, merge, approval, message and setting change, with who and when. Filter by action (for example `candidate.` or `auth.`).
- *Download CSV* for any dates, for an auditor or an incident. Entries cannot be edited or deleted.

## 4. Privacy (candidates' rights under the DPDP Act)

**Privacy → Data requests**
1. *Record a request* when a candidate asks to see, correct or delete their data, to stop being contacted, or complains. Note how it arrived and link the candidate's profile.
2. Act on it:
   - **Access**: *Download their data*. The file holds everything LeadIC Recruit has about them; send it to them securely.
   - **Correction**: *Correct the profile*.
   - **Withdraw consent**: one click stops all contact (the profile is marked "do not contact").
   - **Erasure**: type the candidate's code to confirm, then *Erase*. Their name, contact details, resumes, notes and message text are removed for good; the pipeline history stays, unidentified, so reports remain correct. Merged profiles of the same person are erased too.
3. Write the **outcome** and *Complete* (or *Reject*, with the reason). Overdue requests are marked in red.

**Privacy → Retention** (once switched on)
1. *Ask to stay*: the list of candidates inactive for the set period and not in any open pipeline. *Prepare renewal emails* creates one batch, which **a manager approves under Messages → Approvals** before anything is sent.
2. Anyone who replies, is updated or is added to a requirement becomes active again.
3. *Anonymise*: candidates still inactive after the waiting period. Check the list first; the button refuses if the list changed since you looked.

## 5. Email and messages

- **System email** (invitations, password resets, notifications) uses the mailbox set during installation (docs/08).
- Each recruiter connects **their own GoDaddy mailbox** under **Messages** (app password; stored encrypted). Until they do, their emails go from the company mailbox with their address as Reply-To.
- **Message templates**: the approved wording recruiters start from; the placeholders list shows what each `{{…}}` fills in.
- *Sending rules* (same page): quiet hours (no email is sent between them; it waits), the daily limit per person, and which kinds of message always need a manager's approval. Bulk emails always do.

## 6. Notifications

**Notification rules**: switch each of the 12 kinds on or off, choose which may also go by email, and set reminder timings (before an interview, feedback overdue, offer follow-up, joining, deadlines, idle candidates). Each person can still turn off what they do not want under the bell → *See all and choose what you receive*.

## 7. AI and sourcing

**AI and matching**
- The page shows *Built-in rules only* until IT connects Anthropic Claude (`AI_PROVIDER=anthropic` with an API key, docs/08 §4), which waits until LeadIC accepts Anthropic's data-processing terms (Q4). With Claude, only **redacted** text is sent: no names, emails, phone numbers or identifiers.
- Set the monthly budget (AI stops when it is reached), switch individual AI tasks on or off, choose the model per task, and adjust the matching weights (skills, experience, domain, location, notice).

**Sourcing platforms**
- Naukri, LinkedIn and Weekday run in *file import* mode: recruiters export candidates within LeadIC's own subscriptions and import the files. *Live* mode stays unavailable until a provider grants official API access; LeadIC Recruit never scrapes websites.

## 8. Dashboards and health

**Dashboard → Company** shows users, clients, requirements, candidates, growth, hires, sourcing results, duplicate review and **integration health**: mailboxes, failed emails, AI errors, and the **last backup and restore test** (red needs attention: tell IT, and see docs/08 §7).

## 9. Routine

| How often | What |
|---|---|
| Weekly | Glance at the Company dashboard health panel; clear overdue data requests |
| Monthly | Check the restore test passed; review users and roles (leavers deactivated); download the audit log if your policy requires it |
| When staff change | Deactivate leavers the same day; reassign their requirements (*Requirements → Assignments*) |
| Quarterly | Review notification rules, message templates and the skills list with the hiring team |
