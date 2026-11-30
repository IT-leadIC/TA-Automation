# 03 · Third-Party Integrations and Approval Dependencies

Status: **Phase 1 draft** · Rule: **no endpoint, credential or capability is assumed.** Each integration below is built in `mock` + `assisted`/`file_import` mode first. `live` mode is written only from the provider's official documentation after access is granted.

## 1. Summary

| # | Integration | Needed for | Public self-serve API? | Approval / contract LeadIC must obtain | Fallback that works on day one |
|---|---|---|---|---|---|
| 1 | **Anthropic Claude API** | JD/resume parsing, explanations, drafts | Yes (commercial API) | Commercial account; review data-processing terms and data-retention settings for candidate personal data; internal privacy sign-off | Manual entry + local deterministic parsing; AI features hidden |
| 2 | **Naukri Resdex** | External sourcing | **Not known to be public.** Confirm with the Naukri account manager whether an ATS/partner integration exists for LeadIC's subscription. | Written confirmation of API scope, permitted use of downloaded CVs, rate/quota terms | AI-generated Boolean strings for Resdex; recruiter downloads CVs/Excel within the subscription; bulk import into LeadIC with source = Naukri |
| 3 | **LinkedIn** (Recruiter / RSC) | Sourcing, profile sync | **No.** Recruiter System Connect (RSC) is a **partner program for ATS vendors**; access for an in-house system is not guaranteed. | LinkedIn partnership approval, or confirmation that it is unavailable | Boolean/filter generation for LinkedIn Recruiter; recruiter adds candidate manually with profile URL and PDF/resume. **No scraping, no browser automation, no extension that reads LinkedIn pages.** |
| 4 | **Weekday** | Requirement push, candidate discovery, status sync | **Unknown.** Ask Weekday about API, webhooks or a custom integration. | Integration agreement + API documentation | Requirement shared in Weekday's own portal; candidate exports imported into LeadIC with source = Weekday |
| 5 | ~~Microsoft Graph~~ **Deferred:** company mail is GoDaddy (Q3, ADR-014). Revisit only if Q13 shows "Microsoft 365 from GoDaddy" with app-registration access | Email outreach, reply tracking, interview invites | Yes | Entra ID app registration by the M365 admin, with **least-privilege** permissions: `Mail.Send`, `Mail.ReadWrite` (restricted by an Exchange **application access policy** to the recruiting mailboxes only), `Calendars.ReadWrite` | Drafts saved to mailbox / copy-paste; `.ics` attachments for invites |
| 6 | ~~Gmail API~~ **Not planned** (no Google Workspace) | Only if some recruiters use Google Workspace | Yes | Google Cloud project + OAuth consent; restricted scopes may require Google verification | SMTP via app password, or Graph only |
| 7 | **WhatsApp Business Platform** | Candidate messaging | Yes, via Meta Cloud API or a Business Solution Provider (e.g. an Indian BSP) | Meta Business verification, a dedicated business phone number, **pre-approved message templates** for business-initiated messages, per-conversation charges | Recruiter sends from WhatsApp Business app manually; logged in LeadIC as a manual communication |
| 8 | **LinkedIn-assisted outreach** | InMail drafting | No API for sending InMail outside partner programs | — | LeadIC drafts the message; recruiter pastes and sends it in LinkedIn Recruiter; logs it with one click |
| 9 | **GoDaddy mail: SMTP + IMAP** (primary email channel, ADR-014) | Candidate outreach, staff notifications, reply tracking (IMAP polling, matched by `Message-ID`/`In-Reply-To`), interview invites as `.ics` attachments | Yes (standard protocols) | Mailbox credentials per sending mailbox (Q13), stored encrypted; confirm GoDaddy sending limits per mailbox per day | Drafts copied to the recruiter's mail client; in-app notifications only |

## 2. Connector capability matrix (to be updated as confirmations arrive)

| Capability | Naukri | LinkedIn | Weekday |
|---|---|---|---|
| Boolean/filter generation | ✅ local + AI | ✅ local + AI | ✅ local + AI |
| File import (CSV/XLSX/resume ZIP) | ✅ | ✅ (manual PDF/URL) | ✅ |
| Live search | ⏳ pending confirmation | ⛔ unless RSC approved | ⏳ pending confirmation |
| Profile/resume fetch | ⏳ | ⛔ unless RSC approved | ⏳ |
| Requirement push | n/a | n/a | ⏳ |
| Status sync / webhooks | ⏳ | ⛔ unless RSC approved | ⏳ |
| Quota/usage monitoring | ⏳ | n/a | ⏳ |

Legend: ✅ built in-house, no third-party approval needed · ⏳ depends on the provider's answer · ⛔ not available without partner approval.

## 3. Import formats (fallback path, Phase 7)

- **Column-mapping wizard** for CSV/XLSX: auto-detects common headers from Naukri/Weekday exports, and the recruiter confirms the mapping. Saved mappings are reused per source.
- **Resume bundle**: ZIP or multi-file upload of PDF/DOCX/DOC; each file is scanned, parsed, de-duplicated and attached to a sourcing run and, optionally, a requirement.
- Every imported row produces an `import_rows` outcome: *created*, *attached to existing (exact match)*, *flagged for duplicate review* or *rejected (reason)*.
- An import requires the user to confirm that they are entitled to use the data under the source platform's terms.

## 4. Questions to send to providers

**Naukri (account manager):**
1. Does our Resdex subscription include API or ATS-integration access? If yes, which operations (search, profile view, CV download, usage/quota)?
2. What are the contractual limits on storing downloaded CVs in our internal database and re-using them for future requirements?
3. Is there an export format (Excel) we should standardise on?

**LinkedIn:**
1. Is LeadIC eligible for Recruiter System Connect or any partner integration as an in-house system? If not, confirm which manual export features our Recruiter seats include.

**Weekday:**
1. Do you offer an API, webhooks or a custom integration for requirement submission, candidate delivery and status sync? Please share documentation and the authentication method.
2. What data-retention terms apply to candidate profiles delivered to us?

**Meta / BSP (WhatsApp):**
1. Direct Cloud API or BSP? Expected monthly conversation volume and cost; template approval turnaround.

## 5. Integration engineering standards

- Secrets live only in `integration_configurations.secrets_enc` or the `.env` file; they are never logged or returned to the browser.
- Outbound traffic goes through an allow-listed egress proxy; each connector declares its hosts.
- Circuit breaker per connector: after N consecutive failures the connector is marked *degraded*, admins are notified, and the UI offers the fallback path.
- Contract tests use recorded fixtures that reflect the **documented** API. Fixtures are created only after documentation is available.
