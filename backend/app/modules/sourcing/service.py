"""Sourcing: connector modes, search strings, sourcing runs and imports.

Import flow (docs/03 section 3):
  1. start   the file is read (and, for resumes, scanned and stored); one pending row per person.
  2. review  the user checks the column mapping or the guessed names, confirms they are entitled
             to use the data under the platform's terms, and optionally adds everyone to a pipeline.
  3. process rows are imported in chunks (the browser asks for the next chunk), so a large file
             shows progress and an interrupted import resumes where it stopped. Each row is idempotent.

Per row (ADR-009): an exact email or LinkedIn match attaches to the existing profile (new source,
blank fields filled, never overwritten); otherwise a new profile is created and the duplicate scan
runs, so phone or name+employer look-alikes are *flagged* for human review, never merged.
"""

from __future__ import annotations

import json
import logging
import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session as DbSession

from app.core import audit
from app.core.clock import utcnow
from app.core.config import Environment, get_settings
from app.core.errors import AppError, Conflict, NotFound, PermissionDenied, Unprocessable
from app.modules.ai import service as ai
from app.modules.ai.models import AIAnalysisResult
from app.modules.ai.outputs import SourcingStrategy
from app.modules.ai.providers import AIProvider
from app.modules.ai.redact import Redacted
from app.modules.dedupe import service as dedupe
from app.modules.files import service as files
from app.modules.files.extract import extract_text
from app.modules.files.models import StoredFile
from app.modules.files.scanner import Scanner
from app.modules.files.storage import Storage
from app.modules.identity.models import SystemSetting
from app.modules.identity.principal import Principal
from app.modules.notifications import service as notices
from app.modules.pipeline import service as pipeline
from app.modules.requirements import service as requirements
from app.modules.requirements.models import JobRequirement
from app.modules.requirements.rules import WORKING
from app.modules.sourcing import boolean, bundle, tabular
from app.modules.sourcing.connectors import CONNECTORS, DEFAULT_MODE, mock_search
from app.modules.sourcing.models import MODES, ImportBatch, ImportRow, IntegrationConfiguration, SourcingRun
from app.modules.talent import normalise
from app.modules.talent import service as talent
from app.modules.talent.models import Candidate, CandidateSkill, CandidateSource
from app.modules.taxonomy.models import SkillAlias, VlsiDomain
from app.modules.taxonomy.service import normalise as norm_key

log = logging.getLogger(__name__)

MAPPINGS_KEY = "import_mappings"
CHUNK = 100
SOURCES = (*CONNECTORS, "referral", "internal", "direct", "other")


# --- connector modes ------------------------------------------------------------------------
def modes(db: DbSession) -> dict[str, str]:
    saved = {r.key: r.mode for r in db.scalars(select(IntegrationConfiguration))}
    return {k: saved.get(k, DEFAULT_MODE) for k in CONNECTORS}


def set_mode(db: DbSession, actor: Principal, key: str, mode: str) -> str:
    if key not in CONNECTORS:
        raise NotFound("Unknown connector.")
    if mode not in MODES:
        raise Unprocessable("Unknown mode.")
    if mode == "live" and not CONNECTORS[key].live_implemented:
        raise Unprocessable(f"Live mode is not available for {CONNECTORS[key].label}: "
                            f"{CONNECTORS[key].live_status}")
    if mode == "mock" and get_settings().app_env == Environment.PRODUCTION:
        raise Unprocessable("Mock mode creates sample profiles and is not allowed in production.")
    row = db.get(IntegrationConfiguration, key)
    before = row.mode if row else DEFAULT_MODE
    if row is None:
        db.add(IntegrationConfiguration(key=key, mode=mode, updated_by=actor.user_id))
    else:
        row.mode, row.updated_by, row.updated_at = mode, actor.user_id, utcnow()
    audit.record(db, "integration.mode_changed", actor_id=actor.user_id, entity_type="integration",
                 after={"ref": key, "from": before, "to": mode}, ip=actor.ip)
    db.commit()
    return mode


def _require_enabled(db: DbSession, source: str) -> str:
    if source in CONNECTORS:
        mode = modes(db)[source]
        if mode == "disabled":
            raise Conflict(f"{CONNECTORS[source].label} is switched off by an administrator.")
        return mode
    if source not in SOURCES:
        raise Unprocessable("Unknown source.")
    return "assisted"


# --- search strings -------------------------------------------------------------------------
def criteria_for(db: DbSession, req: JobRequirement) -> boolean.Criteria:
    skill_ids = [rs.skill_id for rs in req.skills]
    aliases: dict[uuid.UUID, list[str]] = {}
    if skill_ids:
        for alias, sid in db.execute(select(SkillAlias.alias, SkillAlias.skill_id)
                                     .where(SkillAlias.skill_id.in_(skill_ids)).order_by(SkillAlias.alias)):
            aliases.setdefault(sid, []).append(alias)

    def terms(importance: str) -> tuple[boolean.SkillTerm, ...]:
        return tuple(boolean.SkillTerm(rs.skill.name, tuple(aliases.get(rs.skill_id, [])))
                     for rs in req.skills if rs.importance == importance)

    def name(did: uuid.UUID | None) -> str | None:
        d = db.get(VlsiDomain, did) if did else None
        return d.name if d else None

    return boolean.Criteria(
        title=req.title, mandatory=terms("mandatory"), preferred=terms("preferred"),
        domain=name(req.domain_id), subdomain=name(req.subdomain_id),
        exp_min=float(req.exp_min) if req.exp_min is not None else None,
        exp_max=float(req.exp_max) if req.exp_max is not None else None,
        locations=tuple(req.locations or ()), notice_max_days=req.notice_max_days)


def search_strings(db: DbSession, principal: Principal, requirement_id: uuid.UUID) -> dict[str, Any]:
    req = requirements.get_visible(db, principal, requirement_id)
    built = boolean.build(criteria_for(db, req))
    current = modes(db)
    return {"search": built, "connectors": [
        {"key": k, "label": c.label, "mode": current[k], "file_hint": c.file_hint}
        for k, c in CONNECTORS.items() if current[k] != "disabled"]}


# --- sourcing runs --------------------------------------------------------------------------
def log_run(db: DbSession, actor: Principal, requirement_id: uuid.UUID, *, source: str, query: str,
            filters: dict[str, str], results_found: int | None, note: str | None) -> SourcingRun:
    req = requirements.get_visible(db, actor, requirement_id)
    _require_enabled(db, source)
    run = SourcingRun(requirement_id=req.id, source=source, mode="assisted", query=query, filters=filters,
                      results_found=results_found, note=note, created_by=actor.user_id)
    db.add(run)
    db.flush()
    audit.record(db, "sourcing.run_logged", actor_id=actor.user_id, entity_type="requirement", entity_id=req.id,
                 after={"source": source, "run_id": str(run.id), "results_found": results_found}, ip=actor.ip)
    db.commit()
    return run


def mock_run(db: DbSession, actor: Principal, requirement_id: uuid.UUID,
             source: str) -> tuple[SourcingRun, ImportBatch]:
    """Search a connector in mock mode: sample results land in a pending import for review."""
    _require_import_rights(actor)
    req = requirements.get_visible(db, actor, requirement_id)
    if source not in CONNECTORS or modes(db)[source] != "mock":
        raise Conflict("This connector is not in mock mode. Use the search string on the platform instead.")
    if get_settings().app_env == Environment.PRODUCTION:
        raise Conflict("Mock mode is not allowed in production.")
    crit = criteria_for(db, req)
    found = mock_search(source, crit)
    run = SourcingRun(requirement_id=req.id, source=source, mode="mock", query=boolean.build(crit).boolean,
                      filters={}, results_found=len(found), note="Sample results (mock connector)",
                      created_by=actor.user_id)
    db.add(run)
    db.flush()
    batch = ImportBatch(kind="connector", source=source, requirement_id=req.id, sourcing_run_id=run.id,
                        file_name=f"{CONNECTORS[source].label} (mock)", headers=[], mapping={},
                        rows_total=len(found), created_by=actor.user_id)
    db.add(batch)
    db.flush()
    for i, p in enumerate(found, start=1):
        db.add(ImportRow(batch_id=batch.id, row_number=i, data={
            "full_name": p.full_name, "current_title": p.current_title, "total_exp_years": p.total_exp_years,
            "current_location": p.current_location, "skills": p.skills, "external_id": p.external_id}))
    audit.record(db, "sourcing.mock_run", actor_id=actor.user_id, entity_type="requirement", entity_id=req.id,
                 after={"source": source, "run_id": str(run.id), "results_found": len(found)}, ip=actor.ip)
    db.commit()
    return run, batch


def runs(db: DbSession, principal: Principal, requirement_id: uuid.UUID) -> list[tuple[SourcingRun, dict[str, int]]]:
    requirements.get_visible(db, principal, requirement_id)
    items = list(db.scalars(select(SourcingRun).where(SourcingRun.requirement_id == requirement_id)
                            .order_by(SourcingRun.created_at.desc()).limit(100)))
    linked = list(db.scalars(select(ImportBatch).where(ImportBatch.sourcing_run_id.in_([r.id for r in items]))))
    per_batch = outcome_counts(db, [b.id for b in linked])
    by_run: dict[uuid.UUID, dict[str, int]] = {}
    for b in linked:
        if b.sourcing_run_id is None:
            continue
        acc = by_run.setdefault(b.sourcing_run_id, {})
        for k, v in per_batch.get(b.id, {}).items():
            acc[k] = acc.get(k, 0) + v
    return [(r, by_run.get(r.id, {})) for r in items]


# --- imports: start -------------------------------------------------------------------------
def _require_import_rights(actor: Principal) -> None:
    if not actor.can("candidate.edit"):
        raise PermissionDenied("Importing candidates needs permission to create candidate profiles.")


def _link(db: DbSession, actor: Principal, requirement_id: uuid.UUID | None,
          run_id: uuid.UUID | None) -> tuple[uuid.UUID | None, uuid.UUID | None]:
    if run_id is not None:
        run = db.get(SourcingRun, run_id)
        if run is None:
            raise NotFound("Sourcing run not found.")
        requirement_id = requirement_id or run.requirement_id
        if run.requirement_id != requirement_id:
            raise Unprocessable("The sourcing run belongs to another requirement.")
    if requirement_id is not None:
        requirements.get_visible(db, actor, requirement_id)
    return requirement_id, run_id


def _saved_mappings(db: DbSession) -> dict[str, dict[str, str]]:
    row = db.get(SystemSetting, MAPPINGS_KEY)
    return dict(row.value) if row else {}


def start_sheet(db: DbSession, actor: Principal, *, data: bytes, filename: str | None, source: str,
                requirement_id: uuid.UUID | None, run_id: uuid.UUID | None, max_bytes: int) -> ImportBatch:
    _require_import_rights(actor)
    _require_enabled(db, source)
    requirement_id, run_id = _link(db, actor, requirement_id, run_id)
    if len(data) > max_bytes:
        raise Unprocessable(f"The file is larger than {max_bytes // (1024 * 1024)} MB.")
    try:
        sheet = tabular.read_sheet(data)
    except tabular.SheetError as exc:
        raise Unprocessable(str(exc)) from exc
    mapping = tabular.suggest_mapping(sheet.headers, _saved_mappings(db).get(source))
    batch = ImportBatch(kind="spreadsheet", source=source, requirement_id=requirement_id, sourcing_run_id=run_id,
                        file_name=(filename or "spreadsheet")[-200:], headers=sheet.headers, mapping=mapping,
                        rows_total=len(sheet.rows), created_by=actor.user_id)
    db.add(batch)
    db.flush()
    db.add_all(ImportRow(batch_id=batch.id, row_number=i, data=r) for i, r in enumerate(sheet.rows, start=2))
    audit.record(db, "import.started", actor_id=actor.user_id, entity_type="import", entity_id=batch.id,
                 after={"kind": "spreadsheet", "source": source, "rows": len(sheet.rows)}, ip=actor.ip)
    db.commit()
    return batch


def start_resumes(db: DbSession, actor: Principal, storage: Storage, scanner: Scanner, *,
                  uploads: Sequence[tuple[str | None, bytes]], source: str, requirement_id: uuid.UUID | None,
                  run_id: uuid.UUID | None, max_bytes: int) -> ImportBatch:
    _require_import_rights(actor)
    _require_enabled(db, source)
    requirement_id, run_id = _link(db, actor, requirement_id, run_id)
    items: list[bundle.BundleFile] = []
    try:
        for name, data in uploads:
            if bundle.is_zip_bundle(data):
                items.extend(bundle.unzip(data, max_bytes))
            else:
                items.append(bundle.BundleFile(name or "resume", data))
    except bundle.BundleError as exc:
        raise Unprocessable(str(exc)) from exc
    if not items:
        raise Unprocessable("Choose at least one resume.")
    if len(items) > bundle.MAX_FILES:
        raise Unprocessable(f"Import at most {bundle.MAX_FILES} resumes at a time.")
    label = uploads[0][0] if len(uploads) == 1 else f"{len(items)} resumes"
    batch = ImportBatch(kind="resumes", source=source, requirement_id=requirement_id, sourcing_run_id=run_id,
                        file_name=(label or "resumes")[-200:], headers=[], mapping={}, rows_total=len(items),
                        created_by=actor.user_id)
    db.add(batch)
    db.flush()
    skills = SkillIndex(db)
    for i, item in enumerate(items, start=1):
        row = ImportRow(batch_id=batch.id, row_number=i, data={"file_name": item.name})
        try:
            if not item.data:
                raise files.UploadRejected(f"The file is larger than {max_bytes // (1024 * 1024)} MB.")
            accepted = files.accept_upload(db, storage, scanner, data=item.data, filename=item.name,
                                           max_bytes=max_bytes, uploaded_by=actor.user_id)
        except files.UploadRejected as exc:
            row.outcome, row.message, row.processed_at = "rejected", str(exc)[:300], utcnow()
            db.add(row)
            continue
        text = extract_text(accepted.data, accepted.file.media_type)
        found = normalise.suggest_contacts(text)
        row.file_id = accepted.file.id
        row.data = {"file_name": item.name, "full_name": bundle.guess_name(text, item.name) or "",
                    "email": found.emails[0] if found.emails else "",
                    "phone": found.phones[0] if found.phones else "",
                    "linkedin_url": found.linkedin_urls[0] if found.linkedin_urls else "",
                    "skills": skills.names_in_text(text),
                    "text_found": bool(text.strip())}
        db.add(row)
    audit.record(db, "import.started", actor_id=actor.user_id, entity_type="import", entity_id=batch.id,
                 after={"kind": "resumes", "source": source, "rows": len(items)}, ip=actor.ip)
    db.commit()
    return batch


# --- imports: review -----------------------------------------------------------------------
def get_batch(db: DbSession, principal: Principal, batch_id: uuid.UUID, *, for_update: bool = False) -> ImportBatch:
    stmt = select(ImportBatch).where(ImportBatch.id == batch_id)
    if for_update:
        stmt = stmt.with_for_update()
    b = db.scalar(stmt)
    if b is None or (b.created_by != principal.user_id and not principal.can("requirement.view_all")):
        raise NotFound("Import not found.")
    return b


def batches(db: DbSession, principal: Principal, limit: int = 50) -> list[ImportBatch]:
    stmt = select(ImportBatch).order_by(ImportBatch.created_at.desc()).limit(limit)
    if not principal.can("requirement.view_all"):
        stmt = stmt.where(ImportBatch.created_by == principal.user_id)
    return list(db.scalars(stmt))


def rows(db: DbSession, batch: ImportBatch, *, offset: int = 0, limit: int = 200) -> list[ImportRow]:
    return list(db.scalars(select(ImportRow).where(ImportRow.batch_id == batch.id)
                           .order_by(ImportRow.row_number).offset(offset).limit(limit)))


def outcome_counts(db: DbSession, batch_ids: list[uuid.UUID]) -> dict[uuid.UUID, dict[str, int]]:
    out: dict[uuid.UUID, dict[str, int]] = {}
    if not batch_ids:
        return out
    for bid, outcome, n in db.execute(select(ImportRow.batch_id, func.coalesce(ImportRow.outcome, "pending"),
                                             func.count()).where(ImportRow.batch_id.in_(batch_ids))
                                      .group_by(ImportRow.batch_id, ImportRow.outcome)):
        out.setdefault(bid, {})[outcome] = n
    return out


def counts(db: DbSession, batch: ImportBatch) -> dict[str, int]:
    return outcome_counts(db, [batch.id]).get(batch.id, {})


def edit_row(db: DbSession, actor: Principal, batch_id: uuid.UUID, row_id: uuid.UUID, *,
             full_name: str | None, skip: bool | None) -> ImportRow:
    batch = get_batch(db, actor, batch_id, for_update=True)
    if batch.status != "pending":
        raise Conflict("Rows can be changed only before the import starts.")
    row = db.get(ImportRow, row_id)
    if row is None or row.batch_id != batch.id or (row.processed_at is not None and row.outcome != "skipped"):
        raise NotFound("Row not found.")
    if skip is not None:
        row.outcome, row.processed_at = ("skipped", utcnow()) if skip else (None, None)
    if full_name is not None and row.data is not None:
        row.data = {**row.data, "full_name": " ".join(full_name.split())[:200]}
    db.commit()
    return row


def confirm(db: DbSession, actor: Principal, batch_id: uuid.UUID, *, mapping: dict[str, str] | None,
            entitled: bool, add_to_pipeline: bool) -> ImportBatch:
    _require_import_rights(actor)
    batch = get_batch(db, actor, batch_id, for_update=True)
    if batch.status != "pending":
        raise Conflict("This import has already been started or cancelled.")
    if not entitled:
        raise Unprocessable("Confirm that LeadIC may use this data under the source platform's terms.")
    if batch.kind == "spreadsheet":
        mapping = mapping or batch.mapping
        unknown = {h for h in mapping if h not in batch.headers}
        bad = {f for f in mapping.values() if f != "ignore" and f not in tabular.FIELDS}
        chosen = [f for f in mapping.values() if f != "ignore"]
        if unknown or bad:
            raise Unprocessable("The column mapping does not match the file.")
        if len(chosen) != len(set(chosen)):
            raise Unprocessable("Each field can be taken from one column only.")
        if "full_name" not in chosen:
            raise Unprocessable("Choose the column that holds the candidate's name.")
        batch.mapping = mapping
        _remember_mapping(db, actor, batch.source, mapping)
    if add_to_pipeline:
        if batch.requirement_id is None:
            raise Unprocessable("Choose a requirement to add the candidates to.")
        if not actor.can("application.manage"):
            raise PermissionDenied("Adding candidates to a pipeline needs pipeline rights.")
        req = requirements.get_visible(db, actor, batch.requirement_id)
        if req.status not in WORKING:
            raise Conflict("Candidates can be added only to active or on-hold requirements.")
    batch.add_to_pipeline = add_to_pipeline
    batch.status, batch.entitlement_confirmed_at = "processing", utcnow()
    audit.record(db, "import.confirmed", actor_id=actor.user_id, entity_type="import", entity_id=batch.id,
                 after={"entitlement_confirmed": True, "add_to_pipeline": add_to_pipeline}, ip=actor.ip)
    db.commit()
    return batch


def _remember_mapping(db: DbSession, actor: Principal, source: str, mapping: dict[str, str]) -> None:
    row = db.get(SystemSetting, MAPPINGS_KEY)
    saved = dict(row.value) if row else {}
    per_source = dict(saved.get(source, {}))
    per_source.update({tabular.header_key(h): f for h, f in mapping.items() if f != "ignore"})
    saved[source] = per_source
    if row is None:
        db.add(SystemSetting(key=MAPPINGS_KEY, value=saved, updated_by=actor.user_id))
    else:
        row.value, row.updated_by = saved, actor.user_id


def cancel(db: DbSession, actor: Principal, batch_id: uuid.UUID) -> ImportBatch:
    batch = get_batch(db, actor, batch_id, for_update=True)
    if batch.status != "pending":
        raise Conflict("Only an import that has not started can be cancelled.")
    batch.status, batch.finished_at = "cancelled", utcnow()
    for r in rows(db, batch, limit=10_000):
        r.data = None  # nothing was imported: drop the personal data now
    audit.record(db, "import.cancelled", actor_id=actor.user_id, entity_type="import", entity_id=batch.id, ip=actor.ip)
    db.commit()
    return batch


# --- imports: process ----------------------------------------------------------------------
@dataclass
class Incoming:
    values: dict[str, Any] = field(default_factory=dict)
    skills: list[dict[str, Any]] = field(default_factory=list)
    educations: list[dict[str, Any]] = field(default_factory=list)
    external_id: str | None = None
    external_url: str | None = None
    notes: list[str] = field(default_factory=list)


_LIMITS = {"full_name": 200, "current_title": 200, "current_employer": 200, "current_location": 120,
           "summary": 3000}


class SkillIndex:
    def __init__(self, db: DbSession) -> None:
        from app.modules.matching.service import _skill_lookup  # deferred: matching imports pipeline
        self.by_key, _ = _skill_lookup(db)

    def find(self, names: Sequence[str]) -> list[dict[str, Any]]:
        out: dict[uuid.UUID, dict[str, Any]] = {}
        for n in names:
            s = self.by_key.get(norm_key(n))
            if s is not None:
                out.setdefault(s.id, {"skill_id": s.id, "years": None, "evidence": "resume"})
        return list(out.values())

    def names_in_text(self, text: str) -> list[str]:
        """Known skills mentioned in resume text, by their catalogue names. Built-in rules only: no AI.

        Free text is noisier than a skills column, so: abbreviations of two letters ("pt", "dc") are ignored;
        three-letter ones ("STA", "CDC") count only in capitals; all-capital names ("UVM", "SKILL") only in
        capitals; a few everyday words ("formal", "scan") are not taken as skills."""
        found: dict[uuid.UUID, str] = {}
        for key, s in self.by_key.items():
            if s.id in found:
                continue
            if key == norm_key(s.name):
                if len(s.name) < 2:
                    continue
                pattern, flags = s.name, (0 if s.name.isupper() else re.IGNORECASE)
            else:
                if len(key) < 3 or key in _EVERYDAY_WORDS:
                    continue
                pattern, flags = (key.upper(), 0) if len(key) == 3 and key.isalpha() else (key, re.IGNORECASE)
            regex = re.escape(pattern).replace(r"\ ", r"\s+")
            if re.search(rf"(?<![\w+]){regex}(?![\w+])", text, flags):
                found[s.id] = s.name
        return sorted(found.values())


# Skill aliases that are also ordinary words in a resume.
_EVERYDAY_WORDS = frozenset({"formal", "scan", "shell", "assertions", "coverage"})


def _contacts(inc: Incoming, email: str, phone: str, linkedin: str) -> None:
    if email:
        if normalise.email(email):
            inc.values["primary_email"] = email
        else:
            inc.notes.append("email ignored (not valid)")
    if phone:
        if normalise.phone(phone):
            inc.values["primary_phone"] = phone
        else:
            inc.notes.append("mobile ignored (not valid)")
    if linkedin:
        if normalise.linkedin(linkedin):
            inc.values["linkedin_url"] = linkedin
        else:
            inc.notes.append("LinkedIn link ignored (not a profile link)")


def _from_sheet(cells: dict[str, str], mapping: dict[str, str], skills: SkillIndex) -> Incoming:
    by_field = {f: cells.get(h, "") for h, f in mapping.items() if f != "ignore"}
    inc = Incoming()
    for f in ("full_name", "current_title", "current_employer", "current_location", "summary"):
        if by_field.get(f):
            inc.values[f] = by_field[f][: _LIMITS[f]]
    _contacts(inc, by_field.get("email", ""), by_field.get("phone", ""), by_field.get("linkedin_url", ""))
    if by_field.get("preferred_locations"):
        inc.values["preferred_locations"] = [x[:120] for x in tabular.split_list(by_field["preferred_locations"])][:10]
    for f in ("total_exp_years", "relevant_exp_years"):
        if by_field.get(f):
            v = tabular.years(by_field[f])
            if v is None:
                inc.notes.append(f"{tabular.FIELDS[f].lower()} not understood")
            else:
                inc.values[f] = Decimal(str(v))
    for f in ("current_ctc", "expected_ctc"):
        if by_field.get(f):
            r = tabular.rupees(by_field[f])
            if r is None:
                inc.notes.append(f"{tabular.FIELDS[f]} not understood")
            else:
                inc.values[f] = Decimal(r)
    if by_field.get("notice_days"):
        nd = tabular.notice_days(by_field["notice_days"])
        if nd is None:
            inc.notes.append("notice period not understood")
        else:
            inc.values["notice_days"] = nd
    if by_field.get("skills"):
        inc.skills = skills.find(tabular.split_list(by_field["skills"]))
    if by_field.get("education"):
        inc.educations = [{"degree": by_field["education"][:120]}]
    inc.external_id = by_field.get("external_id", "")[:120] or None
    url = by_field.get("external_url", "")
    inc.external_url = url[:500] if url.startswith(("http://", "https://")) else None
    return inc


def _from_profile(data: dict[str, Any], skills: SkillIndex) -> Incoming:
    inc = Incoming()
    for f in ("full_name", "current_title", "current_location"):
        if data.get(f):
            inc.values[f] = str(data[f])[: _LIMITS[f]]
    if data.get("total_exp_years") is not None:
        inc.values["total_exp_years"] = Decimal(str(data["total_exp_years"]))
    _contacts(inc, data.get("email") or "", data.get("phone") or "", data.get("linkedin_url") or "")
    inc.skills = skills.find(data.get("skills") or [])
    inc.external_id = data.get("external_id")
    return inc


@dataclass
class Outcome:
    kind: str
    message: str | None = None
    candidate_id: uuid.UUID | None = None
    added: bool = False
    notes: list[str] = field(default_factory=list)


def _attach(db: DbSession, actor: Principal, batch: ImportBatch, c: Candidate, inc: Incoming,
            file: StoredFile | None, text: str) -> list[str]:
    """Exact match: add the source and fill blanks; existing values are never overwritten."""
    filled = []
    for k, v in inc.values.items():
        if k in ("full_name", "primary_email", "primary_phone", "linkedin_url"):
            continue  # identity and contact fields stay as recorded; a recruiter edits them deliberately
        if getattr(c, k) in (None, "", []):
            setattr(c, k, v)
            filled.append(k)
    have = {s.skill_id for s in c.skills}
    new_skills = [s for s in inc.skills if s["skill_id"] not in have]
    for s in new_skills:
        c.skills.append(CandidateSkill(skill_id=s["skill_id"], years=s["years"], evidence="resume"))
    if new_skills:
        filled.append("skills")
    db.add(CandidateSource(candidate_id=c.id, source=batch.source, external_id=inc.external_id,
                           external_url=inc.external_url, requirement_id=batch.requirement_id,
                           import_batch_id=batch.id, sourced_by=actor.user_id))
    if file is not None:
        talent.attach_resume(db, actor, c.id, file, text)
        filled.append("resume")
    if filled:
        c.version += 1
    talent.refresh_search_doc(db, c.id)
    audit.record(db, "candidate.import_attached", actor_id=actor.user_id, entity_type="candidate", entity_id=c.id,
                 after={"import_id": str(batch.id), "fields": filled}, ip=actor.ip)
    db.commit()
    return filled


def _import_one(db: DbSession, actor: Principal, storage: Storage, batch: ImportBatch, row: ImportRow,
                skills: SkillIndex) -> Outcome:
    data = row.data or {}
    inc = _from_sheet(data, batch.mapping, skills) if batch.kind == "spreadsheet" else _from_profile(data, skills)
    out = _decide(db, actor, storage, batch, row, inc)
    out.notes = inc.notes
    return out


def _decide(db: DbSession, actor: Principal, storage: Storage, batch: ImportBatch, row: ImportRow,
            inc: Incoming) -> Outcome:
    if not inc.values.get("full_name"):
        return Outcome("rejected", "No name. Add the name and import this person by hand.")

    file = db.get(StoredFile, row.file_id) if row.file_id else None
    text = ""
    if file is not None:
        text = extract_text(files.read_for_download(storage, file), file.media_type)

    # Exact identity match on email or LinkedIn only (ADR-009); phone matches are never trusted alone.
    ids = talent.normalised_identifiers(inc.values.get("primary_email"), None, inc.values.get("linkedin_url"))
    matches = {m.candidate_id: m for m in talent.find_duplicates(db, ids)}
    if len(matches) > 1:
        codes = ", ".join(sorted(m.code for m in matches.values()))
        return Outcome("rejected", f"Email and LinkedIn match different profiles ({codes}). Check them by hand.")
    if matches:
        c = db.get(Candidate, next(iter(matches)))
        if c is None:
            raise NotFound("The matching profile no longer exists.")
        filled = _attach(db, actor, batch, c, inc, file, text)
        msg = f"Matched {c.code}" + (f"; filled {', '.join(filled)}" if filled else "; nothing new")
        return Outcome("attached", msg, c.id)

    new = talent.NewCandidate(
        values={**inc.values, "availability": "unknown"}, skills=inc.skills, educations=inc.educations,
        source={"source": batch.source, "external_id": inc.external_id, "external_url": inc.external_url,
                "requirement_id": batch.requirement_id, "import_batch_id": batch.id},
        allow_phone_match=True)  # the duplicate scan flags shared numbers for review instead
    c = talent.create_candidate(db, actor, new)
    if file is not None:
        talent.attach_resume(db, actor, c.id, file, text)
        db.commit()
        dedupe.scan_safely(db, c.id)
    if dedupe.open_cases_for(db, c.id):
        return Outcome("flagged", f"Created {c.code}; looks like an existing profile, sent for duplicate review",
                       c.id)
    return Outcome("created", f"Created {c.code}", c.id)


def _add_to_pipeline(db: DbSession, actor: Principal, batch: ImportBatch, out: Outcome) -> None:
    if not (batch.add_to_pipeline and batch.requirement_id and out.candidate_id):
        return
    c = db.get(Candidate, out.candidate_id)
    if c is not None and c.do_not_contact:
        out.message = f"{out.message}; not added to the pipeline (do not contact)"
        return
    try:
        pipeline.add_to_requirement(db, actor, batch.requirement_id, out.candidate_id, "sourced")
        out.added = True
    except AppError as exc:
        db.rollback()
        out.message = f"{out.message}; not added to the pipeline: {str(exc).rstrip('.')}"


OUTCOME_WORDS = {"created": "new profiles", "attached": "added to existing profiles", "flagged": "possible duplicates",
                 "rejected": "not imported", "skipped": "skipped"}


def _notify_finished(db: DbSession, batch: ImportBatch) -> None:
    """Sourcing progress: the person who started the import, and the requirement's recruiters."""
    got = counts(db, batch)
    body = ", ".join(f"{got[k]} {w}" for k, w in OUTCOME_WORDS.items() if got.get(k)) or "No rows."
    people: set[uuid.UUID | None] = {batch.created_by}
    req = db.get(JobRequirement, batch.requirement_id) if batch.requirement_id else None
    if req is not None and batch.add_to_pipeline:
        people |= {a.recruiter_id for a in req.assignments if a.unassigned_at is None}
    notices.notify(db, "sourcing.progress", people,
                   title=f"Import finished: {batch.file_name or batch.source}" + (f" for {req.title}" if req else ""),
                   body=body + ".", link=f"/imports/{batch.id}", key=f"import.done:{batch.id}")


def process_next(db: DbSession, actor: Principal, storage: Storage, batch_id: uuid.UUID,
                 limit: int = CHUNK) -> ImportBatch:
    batch = get_batch(db, actor, batch_id)
    if batch.status != "processing":
        return batch
    _require_import_rights(actor)
    skills = SkillIndex(db)
    pending = list(db.scalars(select(ImportRow).where(ImportRow.batch_id == batch.id, ImportRow.processed_at.is_(None))
                              .order_by(ImportRow.row_number).limit(limit)))
    for row in pending:
        row_id = row.id
        try:
            out = _import_one(db, actor, storage, batch, row, skills)
        except AppError as exc:
            db.rollback()
            out = Outcome("rejected", str(exc))
        except Exception:
            db.rollback()
            log.exception("import row failed", extra={"import_id": str(batch.id), "row_id": str(row_id)})
            out = Outcome("rejected", "Could not be imported because of an unexpected error. Add this person by hand.")
        _add_to_pipeline(db, actor, batch, out)
        current = db.get(ImportRow, row_id)
        if current is None:  # pragma: no cover - rows are only removed with their batch
            continue
        current.outcome, current.candidate_id, current.added_to_pipeline = out.kind, out.candidate_id, out.added
        current.message = "; ".join([m for m in [out.message, *out.notes] if m])[:300] or None
        current.data, current.processed_at = None, utcnow()  # raw data is not kept after import
        db.commit()
    batch = get_batch(db, actor, batch_id)
    remaining = db.scalar(select(func.count()).select_from(ImportRow)
                          .where(ImportRow.batch_id == batch.id, ImportRow.processed_at.is_(None)))
    if not remaining and batch.status == "processing":
        batch.status, batch.finished_at = "done", utcnow()
        audit.record(db, "import.finished", actor_id=actor.user_id, entity_type="import", entity_id=batch.id,
                     after=counts(db, batch), ip=actor.ip)
        _notify_finished(db, batch)
        db.commit()
    return batch


# --- AI sourcing assistant (ADR-027) ---------------------------------------------------------
STRATEGY_TASK = "sourcing.strategy"


def strategy_facts(c: boolean.Criteria) -> dict[str, Any]:
    """Only the requirement's structured fields: no client name, no job-description text, no candidates."""
    return {
        "title": c.title, "domain": c.domain, "subdomain": c.subdomain,
        "experience_years": {"min": c.exp_min, "max": c.exp_max},
        "mandatory_skills": [{"name": s.name, "aliases": list(s.aliases)} for s in c.mandatory],
        "preferred_skills": [{"name": s.name, "aliases": list(s.aliases)} for s in c.preferred],
        "locations": list(c.locations), "notice_max_days": c.notice_max_days,
    }


def ai_strategy(db: DbSession, provider: AIProvider, actor: Principal, requirement_id: uuid.UUID) -> ai.TaskOutcome:
    _require_import_rights(actor)
    req = requirements.get_visible(db, actor, requirement_id)
    crit = criteria_for(db, req)
    if not crit.mandatory:
        raise Unprocessable("Add at least one mandatory skill to the requirement first.")
    built = boolean.build(crit)
    hints = {"boolean": built.boolean, "broad": built.broad, "filters": built.filters,
             "title_variants": boolean.title_variants(crit),
             "mandatory": [s.name for s in crit.mandatory], "preferred": [s.name for s in crit.preferred],
             "aliases": sorted({a for s in (*crit.mandatory, *crit.preferred) for a in s.aliases})}
    outcome = ai.run_task(db, provider, task=STRATEGY_TASK, document=Redacted(json.dumps(strategy_facts(crit)), {}),
                          output_model=SourcingStrategy, entity_type="requirement", entity_id=req.id,
                          related_id=None, actor_id=actor.user_id, hints=hints)
    return outcome


def latest_strategy(db: DbSession, actor: Principal, requirement_id: uuid.UUID) -> AIAnalysisResult | None:
    req = requirements.get_visible(db, actor, requirement_id)
    return db.scalar(select(AIAnalysisResult).where(
        AIAnalysisResult.task == STRATEGY_TASK, AIAnalysisResult.entity_type == "requirement",
        AIAnalysisResult.entity_id == req.id, AIAnalysisResult.status == "success")
        .order_by(AIAnalysisResult.created_at.desc()).limit(1))
