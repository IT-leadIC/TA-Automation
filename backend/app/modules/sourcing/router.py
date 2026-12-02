"""Sourcing: search strings, sourcing runs, imports and connector settings."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.core.config import get_settings
from app.core.errors import Unprocessable
from app.modules.ai.models import AIAnalysisResult
from app.modules.ai.outputs import SourcingStrategy
from app.modules.ai.providers import AIProvider, get_provider
from app.modules.files.scanner import Scanner, get_scanner
from app.modules.files.storage import Storage, get_storage
from app.modules.identity.deps import DbDep, require_permission
from app.modules.identity.principal import Principal
from app.modules.requirements.service import user_names
from app.modules.sourcing import service, tabular
from app.modules.sourcing.bundle import MAX_FILES
from app.modules.sourcing.connectors import CONNECTORS
from app.modules.sourcing.models import ImportBatch, ImportRow, SourcingRun
from app.modules.talent.models import Candidate

router = APIRouter(tags=["sourcing"])

CanSource = Annotated[Principal, Depends(require_permission("sourcing.run"))]
CanManageIntegrations = Annotated[Principal, Depends(require_permission("integration.manage"))]
StorageDep = Annotated[Storage, Depends(get_storage)]
ScannerDep = Annotated[Scanner, Depends(get_scanner)]
Source = Literal["naukri", "linkedin", "weekday", "referral", "internal", "direct", "other"]
ZIP_FACTOR = 5  # a ZIP of resumes may be this many times the single-file limit


def _max_bytes() -> int:
    return get_settings().max_upload_mb * 1024 * 1024


# --- search strings and runs ----------------------------------------------------------------
class ConnectorChoiceOut(BaseModel):
    key: str
    label: str
    mode: str
    file_hint: str


class SearchOut(BaseModel):
    boolean: str
    broad: str
    keywords: list[str]
    filters: dict[str, str]
    connectors: list[ConnectorChoiceOut]


class StrategyOut(BaseModel):
    strategy: SourcingStrategy
    provider: str  # "gemini", "anthropic" or "mock" (built-in rules)
    model: str
    created_at: datetime


def _strategy_out(record: AIAnalysisResult) -> StrategyOut:
    return StrategyOut(strategy=SourcingStrategy.model_validate(record.output), provider=record.provider,
                       model=record.model, created_at=record.created_at)


@router.post("/requirements/{requirement_id}/sourcing/assistant", response_model=StrategyOut)
def generate_strategy(requirement_id: uuid.UUID, principal: CanSource, db: DbDep,
                      provider: Annotated[AIProvider, Depends(get_provider)]) -> StrategyOut:
    """Ask the AI to plan the search. Only the requirement's structured fields are sent (ADR-027)."""
    return _strategy_out(service.ai_strategy(db, provider, principal, requirement_id).record)


@router.get("/requirements/{requirement_id}/sourcing/assistant", response_model=StrategyOut | None)
def latest_strategy(requirement_id: uuid.UUID, principal: CanSource, db: DbDep) -> StrategyOut | None:
    record = service.latest_strategy(db, principal, requirement_id)
    return _strategy_out(record) if record else None


@router.get("/requirements/{requirement_id}/sourcing/search", response_model=SearchOut)
def search_strings(requirement_id: uuid.UUID, principal: CanSource, db: DbDep) -> SearchOut:
    s = service.search_strings(db, principal, requirement_id)
    b = s["search"]
    return SearchOut(boolean=b.boolean, broad=b.broad, keywords=b.keywords, filters=b.filters,
                     connectors=[ConnectorChoiceOut(**c) for c in s["connectors"]])


class RunIn(BaseModel):
    source: Source
    query: str = Field(min_length=1, max_length=4000)
    filters: dict[str, str] = Field(default_factory=dict, max_length=20)
    results_found: int | None = Field(None, ge=0, le=1_000_000)
    note: str | None = Field(None, max_length=500)


class RunOut(BaseModel):
    id: uuid.UUID
    source: str
    mode: str
    query: str
    filters: dict[str, Any]
    results_found: int | None
    note: str | None
    created_by_name: str | None
    created_at: datetime
    imported: dict[str, int]


def _run_out(db: DbDep, r: SourcingRun, imported: dict[str, int]) -> RunOut:
    names = user_names(db, {r.created_by} if r.created_by else set())
    return RunOut(id=r.id, source=r.source, mode=r.mode, query=r.query, filters=r.filters,
                  results_found=r.results_found, note=r.note, created_at=r.created_at, imported=imported,
                  created_by_name=names.get(r.created_by) if r.created_by else None)


@router.get("/requirements/{requirement_id}/sourcing/runs", response_model=list[RunOut])
def list_runs(requirement_id: uuid.UUID, principal: CanSource, db: DbDep) -> list[RunOut]:
    return [_run_out(db, r, c) for r, c in service.runs(db, principal, requirement_id)]


@router.post("/requirements/{requirement_id}/sourcing/runs", response_model=RunOut,
             status_code=status.HTTP_201_CREATED)
def log_run(requirement_id: uuid.UUID, body: RunIn, actor: CanSource, db: DbDep) -> RunOut:
    run = service.log_run(db, actor, requirement_id, source=body.source, query=body.query, filters=body.filters,
                          results_found=body.results_found, note=body.note)
    return _run_out(db, run, {})


class MockSearchIn(BaseModel):
    source: Literal["naukri", "linkedin", "weekday"]


class MockSearchOut(BaseModel):
    run: RunOut
    import_id: uuid.UUID


@router.post("/requirements/{requirement_id}/sourcing/mock-search", response_model=MockSearchOut,
             status_code=status.HTTP_201_CREATED)
def mock_search(requirement_id: uuid.UUID, body: MockSearchIn, actor: CanSource, db: DbDep) -> MockSearchOut:
    run, batch = service.mock_run(db, actor, requirement_id, body.source)
    return MockSearchOut(run=_run_out(db, run, {}), import_id=batch.id)


# --- imports --------------------------------------------------------------------------------
class FieldOut(BaseModel):
    key: str
    label: str


class BatchOut(BaseModel):
    id: uuid.UUID
    kind: str
    source: str
    status: str
    file_name: str | None
    requirement_id: uuid.UUID | None
    requirement_title: str | None
    sourcing_run_id: uuid.UUID | None
    add_to_pipeline: bool
    headers: list[str]
    mapping: dict[str, str]
    fields: list[FieldOut]
    rows_total: int
    counts: dict[str, int]
    created_by_name: str | None
    created_at: datetime
    finished_at: datetime | None


def _batch_out(db: DbDep, b: ImportBatch, counts: dict[str, int] | None = None) -> BatchOut:
    from app.modules.requirements.models import JobRequirement

    req = db.get(JobRequirement, b.requirement_id) if b.requirement_id else None
    names = user_names(db, {b.created_by} if b.created_by else set())
    return BatchOut(
        id=b.id, kind=b.kind, source=b.source, status=b.status, file_name=b.file_name, requirement_id=b.requirement_id,
        requirement_title=req.title if req else None, sourcing_run_id=b.sourcing_run_id,
        add_to_pipeline=b.add_to_pipeline, headers=b.headers, mapping=b.mapping,
        fields=[FieldOut(key=k, label=v) for k, v in tabular.FIELDS.items()], rows_total=b.rows_total,
        counts=counts if counts is not None else service.counts(db, b),
        created_by_name=names.get(b.created_by) if b.created_by else None, created_at=b.created_at,
        finished_at=b.finished_at)


class RowOut(BaseModel):
    id: uuid.UUID
    row_number: int
    data: dict[str, Any] | None
    file_id: uuid.UUID | None
    outcome: str | None
    message: str | None
    candidate_id: uuid.UUID | None
    candidate_code: str | None
    candidate_name: str | None
    added_to_pipeline: bool


@router.post("/imports/spreadsheet", response_model=BatchOut, status_code=status.HTTP_201_CREATED)
def import_spreadsheet(actor: CanSource, db: DbDep, file: Annotated[UploadFile, File()],
                       source: Annotated[Source, Form()],
                       requirement_id: Annotated[uuid.UUID | None, Form()] = None,
                       sourcing_run_id: Annotated[uuid.UUID | None, Form()] = None) -> BatchOut:
    data = file.file.read(_max_bytes() + 1)
    batch = service.start_sheet(db, actor, data=data, filename=file.filename, source=source,
                                requirement_id=requirement_id, run_id=sourcing_run_id, max_bytes=_max_bytes())
    return _batch_out(db, batch)


@router.post("/imports/resumes", response_model=BatchOut, status_code=status.HTTP_201_CREATED)
def import_resumes(actor: CanSource, db: DbDep, storage: StorageDep, scanner: ScannerDep,
                   files: Annotated[list[UploadFile], File()], source: Annotated[Source, Form()],
                   requirement_id: Annotated[uuid.UUID | None, Form()] = None,
                   sourcing_run_id: Annotated[uuid.UUID | None, Form()] = None) -> BatchOut:
    if len(files) > MAX_FILES:
        raise Unprocessable(f"Choose at most {MAX_FILES} files, or put them in one ZIP file.")
    limit = _max_bytes() * ZIP_FACTOR
    uploads: list[tuple[str | None, bytes]] = []
    for f in files:
        data = f.file.read(limit + 1)
        if len(data) > limit:
            raise Unprocessable(f"{f.filename or 'A file'} is larger than {limit // (1024 * 1024)} MB.")
        uploads.append((f.filename, data))
    batch = service.start_resumes(db, actor, storage, scanner, uploads=uploads, source=source,
                                  requirement_id=requirement_id, run_id=sourcing_run_id, max_bytes=_max_bytes())
    return _batch_out(db, batch)


@router.get("/imports", response_model=list[BatchOut])
def list_imports(principal: CanSource, db: DbDep, limit: Annotated[int, Query(ge=1, le=100)] = 50) -> list[BatchOut]:
    items = service.batches(db, principal, limit)
    all_counts = service.outcome_counts(db, [b.id for b in items])
    return [_batch_out(db, b, all_counts.get(b.id, {})) for b in items]


@router.get("/imports/{import_id}", response_model=BatchOut)
def get_import(import_id: uuid.UUID, principal: CanSource, db: DbDep) -> BatchOut:
    return _batch_out(db, service.get_batch(db, principal, import_id))


@router.get("/imports/{import_id}/rows", response_model=list[RowOut])
def import_rows(import_id: uuid.UUID, principal: CanSource, db: DbDep,
                offset: Annotated[int, Query(ge=0)] = 0,
                limit: Annotated[int, Query(ge=1, le=500)] = 200) -> list[RowOut]:
    batch = service.get_batch(db, principal, import_id)
    items = service.rows(db, batch, offset=offset, limit=limit)
    ids = [r.candidate_id for r in items if r.candidate_id]
    cands = {c.id: c for c in db.scalars(select(Candidate).where(Candidate.id.in_(ids)))} if ids else {}
    return [_row_out(r, cands.get(r.candidate_id) if r.candidate_id else None) for r in items]


def _row_out(r: ImportRow, c: Candidate | None) -> RowOut:
    return RowOut(id=r.id, row_number=r.row_number, data=r.data, file_id=r.file_id, outcome=r.outcome,
                  message=r.message, candidate_id=r.candidate_id, candidate_code=c.code if c else None,
                  candidate_name=c.full_name if c else None, added_to_pipeline=r.added_to_pipeline)


class RowEditIn(BaseModel):
    full_name: str | None = Field(None, min_length=1, max_length=200)
    skip: bool | None = None


@router.patch("/imports/{import_id}/rows/{row_id}", response_model=RowOut)
def edit_row(import_id: uuid.UUID, row_id: uuid.UUID, body: RowEditIn, actor: CanSource, db: DbDep) -> RowOut:
    return _row_out(service.edit_row(db, actor, import_id, row_id, full_name=body.full_name, skip=body.skip), None)


class ConfirmIn(BaseModel):
    mapping: dict[str, str] | None = None
    entitled: bool
    add_to_pipeline: bool = False


@router.post("/imports/{import_id}/confirm", response_model=BatchOut)
def confirm_import(import_id: uuid.UUID, body: ConfirmIn, actor: CanSource, db: DbDep) -> BatchOut:
    return _batch_out(db, service.confirm(db, actor, import_id, mapping=body.mapping, entitled=body.entitled,
                                          add_to_pipeline=body.add_to_pipeline))


@router.post("/imports/{import_id}/process", response_model=BatchOut)
def process_import(import_id: uuid.UUID, actor: CanSource, db: DbDep, storage: StorageDep) -> BatchOut:
    """Import the next chunk of rows. Call again until the status is ``done``."""
    return _batch_out(db, service.process_next(db, actor, storage, import_id))


@router.post("/imports/{import_id}/cancel", response_model=BatchOut)
def cancel_import(import_id: uuid.UUID, actor: CanSource, db: DbDep) -> BatchOut:
    return _batch_out(db, service.cancel(db, actor, import_id))


# --- connector settings ---------------------------------------------------------------------
class IntegrationOut(BaseModel):
    key: str
    label: str
    mode: str
    live_available: bool
    live_status: str
    file_hint: str
    mock_allowed: bool


def _integrations(db: DbDep) -> list[IntegrationOut]:
    from app.core.config import Environment

    current = service.modes(db)
    mock_ok = get_settings().app_env != Environment.PRODUCTION
    return [IntegrationOut(key=k, label=c.label, mode=current[k], live_available=c.live_implemented,
                           live_status=c.live_status, file_hint=c.file_hint, mock_allowed=mock_ok)
            for k, c in CONNECTORS.items()]


@router.get("/admin/integrations", response_model=list[IntegrationOut])
def list_integrations(_: CanManageIntegrations, db: DbDep) -> list[IntegrationOut]:
    return _integrations(db)


class ModeIn(BaseModel):
    mode: Literal["disabled", "assisted", "mock", "live"]


@router.put("/admin/integrations/{key}", response_model=list[IntegrationOut])
def set_integration_mode(key: str, body: ModeIn, actor: CanManageIntegrations, db: DbDep) -> list[IntegrationOut]:
    service.set_mode(db, actor, key, body.mode)
    return _integrations(db)
