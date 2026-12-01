"""Performance check with synthetic candidates (roadmap Phase 13).

Fills a DISPOSABLE database with N realistic-looking candidates (default 50,000; the planning
target is 500,000), puts a share of them into pipelines with stage history, then times the
screens people use most, through the real API. Fails if any is slower than its budget.

    PERF_CONFIRM=yes PERF_CANDIDATES=50000 python scripts/perf_check.py

Synthetic people only: names and emails are generated, nothing is copied from real data.
"""

from __future__ import annotations

import os
import statistics
import sys
import time
import uuid
from datetime import date, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session as DbSession

from app.core.config import Environment, get_settings
from app.core.db import get_engine
from app.main import create_app
from app.modules.clients.models import Client
from app.modules.identity.bootstrap import sync_permissions_and_roles
from app.modules.identity.deps import resolve_principal
from app.modules.identity.models import Role, User
from app.modules.identity.permissions import ALL_CODES
from app.modules.identity.principal import Principal
from app.modules.pipeline.stages import sync_stages
from app.modules.requirements.models import JobRequirement, RequirementAssignment
from app.modules.talent.service import _SEARCH_SQL
from app.modules.taxonomy.models import Skill
from app.modules.taxonomy.service import sync_reference_data

N = int(os.environ.get("PERF_CANDIDATES", "50000"))
RUNS = 5
# Budgets (milliseconds, median of 5 runs) for N up to 500,000 on CI-class hardware.
BUDGET = {
    "candidate search: free text": 1500, "candidate search: skill + experience": 1500,
    "candidate list: first page": 1000, "requirement pipeline": 1000,
    "report: requirement-wise (1 year)": 3000, "report: conversion (1 year)": 3000,
    "dashboard: company": 4000, "dashboard: team": 3000, "duplicates list": 1000,
}

FIRST = ["Aarav", "Vihaan", "Ishaan", "Ananya", "Diya", "Kavya", "Rohan", "Sneha", "Arjun", "Meera", "Karthik",
         "Priya", "Rahul", "Divya", "Siddharth", "Lakshmi", "Nikhil", "Pooja", "Varun", "Swathi"]
LAST = ["Sharma", "Iyer", "Reddy", "Nair", "Rao", "Gupta", "Menon", "Patel", "Kulkarni", "Das", "Joshi", "Pillai",
        "Verma", "Bhat", "Chatterjee", "Naidu", "Shetty", "Mishra", "Krishnan", "Agarwal"]
TITLES = ["STA Engineer", "Physical Design Engineer", "DV Engineer", "RTL Design Engineer", "DFT Engineer",
          "Analog Layout Engineer", "Verification Lead", "Synthesis Engineer", "CAD Engineer", "Design Manager"]
CITIES = ["Bengaluru", "Hyderabad", "Noida", "Chennai", "Pune", "Ahmedabad", "Kochi"]


def _guard() -> None:
    s = get_settings()
    name = make_url(s.database_url).database or ""
    if os.environ.get("PERF_CONFIRM") != "yes" or s.app_env is Environment.PRODUCTION \
            or not name.endswith(("_perf", "_test", "_e2e")):
        sys.exit("Refusing: set PERF_CONFIRM=yes and use a disposable *_perf or *_test database.")


def _arr(values: list[str]) -> str:
    return "ARRAY[" + ",".join("'" + v.replace("'", "''") + "'" for v in values) + "]"


def seed(db: DbSession) -> dict[str, str]:
    sync_permissions_and_roles(db)
    sync_reference_data(db)
    sync_stages(db)
    started = time.perf_counter()
    # Candidates, in one statement: generate_series is far faster than inserting from Python.
    db.execute(text(f"""
        INSERT INTO candidates (id, code, status, full_name, primary_email, primary_phone, current_location,
                                current_title, current_employer, total_exp_years, relevant_exp_years, notice_days,
                                availability, current_ctc, expected_ctc, created_at, updated_at, version)
        SELECT gen_random_uuid(), 'CAN-P' || lpad(n::text, 7, '0'), 'active',
               ({_arr(FIRST)})[1 + n % 20] || ' ' || ({_arr(LAST)})[1 + (n / 20) % 20],
               'perf' || n || '@example.com', '+9190000' || lpad((n % 100000)::text, 5, '0'),
               ({_arr(CITIES)})[1 + n % 7], ({_arr(TITLES)})[1 + n % 10], 'Company ' || (n % 400),
               (n % 18) + 1, (n % 15) + 1, (n % 4) * 30, 'unknown', 600000 + (n % 40) * 100000,
               800000 + (n % 40) * 110000, now() - ((n % 730) || ' days')::interval,
               now() - ((n % 365) || ' days')::interval, 1
        FROM generate_series(1, :n) AS n
    """), {"n": N})  # noqa: S608 - the f-string only inserts the constant name lists above
    skills = [str(s) for s in db.scalars(select(Skill.id).order_by(Skill.name))]
    db.execute(text("""
        INSERT INTO candidate_skills (candidate_id, skill_id, evidence)
        SELECT c.id,
               (CAST(:skills AS text[]))[1 + ((abs(hashtext(c.id::text)) + k * 7)
                                             % cardinality(CAST(:skills AS text[])))]::uuid,
               'resume'
        FROM candidates c CROSS JOIN generate_series(0, 4) AS k
        WHERE c.code LIKE 'CAN-P%'
        ON CONFLICT DO NOTHING
    """), {"skills": skills})
    db.execute(text(str(_SEARCH_SQL)
                    .replace("WHERE c.id = :cid", "WHERE c.code LIKE 'CAN-P%'")))
    db.commit()

    # Requirements with pipelines: 10% of candidates, spread over 40 requirements and the past year.
    admin_role = db.scalars(select(Role).where(Role.code == "admin")).one()
    owner = User(email="perf.owner@example.com", full_name="Perf Owner", roles=[admin_role])
    db.add(owner)
    client = Client(code="CL-PERF", name="Perf Silicon")
    db.add(client)
    db.flush()
    reqs = []
    for i in range(40):
        r = JobRequirement(code=f"REQ-P-{i:04d}", client_id=client.id, title=f"{TITLES[i % 10]} {i}", status="active",
                           created_by=owner.id, deadline=date.today() + timedelta(days=i))  # noqa: DTZ011
        db.add(r)
        reqs.append(r)
    db.flush()
    for r in reqs:
        db.add(RequirementAssignment(requirement_id=r.id, recruiter_id=owner.id, is_lead=True))
    db.commit()
    db.execute(text("""
        WITH picked AS (
            SELECT c.id, row_number() OVER (ORDER BY c.code) AS n
            FROM candidates c WHERE c.code LIKE 'CAN-P%' AND abs(hashtext(c.code)) % 10 = 0)
        INSERT INTO candidate_applications (id, candidate_id, requirement_id, stage_id, recruiter_id, origin,
                                            match_score, stage_changed_at, created_at, updated_at, version)
        SELECT gen_random_uuid(), p.id, (CAST(:reqs AS text[]))[1 + p.n % 40]::uuid, s.id, :owner, 'rediscovered',
               40 + p.n % 60,
               now() - ((p.n % 360) || ' days')::interval, now() - ((p.n % 360) || ' days')::interval, now(), 1
        FROM picked p JOIN pipeline_stages s ON s.code = (ARRAY['new', 'contacted', 'initial_screening',
            'recruiter_shortlisted', 'client_submitted', 'interview_scheduled', 'selected', 'joined'])[1 + p.n % 8]
    """), {"reqs": [str(r.id) for r in reqs], "owner": owner.id})
    db.execute(text("""
        INSERT INTO candidate_status_history (id, application_id, from_stage_id, to_stage_id, reason, changed_by,
                                              changed_at)
        SELECT gen_random_uuid(), a.id, NULL, a.stage_id, NULL, a.recruiter_id, a.created_at
        FROM candidate_applications a
    """))
    db.execute(text("ANALYZE"))
    db.commit()
    print(f"Seeded {N:,} candidates in {time.perf_counter() - started:.0f} s")
    return {"requirement": str(reqs[0].id), "skill": skills[0], "owner": str(owner.id)}


def measure(ids: dict[str, str]) -> list[tuple[str, float, int]]:
    app = create_app()
    principal = Principal(user_id=uuid.UUID(ids["owner"]), session_id=uuid.uuid4(), email="perf.owner@example.com",
                          full_name="Perf Owner", stage="active", roles=frozenset({"admin"}),
                          permissions=ALL_CODES, must_change_password=False)
    app.dependency_overrides[resolve_principal] = lambda: principal
    year = (date.today() - timedelta(days=364)).isoformat()  # noqa: DTZ011
    calls = {
        "candidate search: free text": "/api/v1/candidates?q=Iyer%20STA&limit=25",
        "candidate search: skill + experience":
            f"/api/v1/candidates?skill={ids['skill']}&exp_min=5&exp_max=10&limit=25",
        "candidate list: first page": "/api/v1/candidates?limit=25",
        "requirement pipeline": f"/api/v1/requirements/{ids['requirement']}/applications",
        "report: requirement-wise (1 year)": f"/api/v1/reports/requirements?start={year}",
        "report: conversion (1 year)": f"/api/v1/reports/conversion?start={year}",
        "dashboard: company": "/api/v1/dashboard/admin",
        "dashboard: team": "/api/v1/dashboard/manager",
        "duplicates list": "/api/v1/duplicates",
    }
    out = []
    with TestClient(app) as c:
        for name, url in calls.items():
            times = []
            for _ in range(RUNS):
                t = time.perf_counter()
                r = c.get(url)
                times.append((time.perf_counter() - t) * 1000)
                if r.status_code != 200:
                    sys.exit(f"{name}: HTTP {r.status_code} {r.text[:300]}")
            out.append((name, statistics.median(times), BUDGET[name]))
    return out


def _annotate_error(message: str) -> None:
    """Make a failure readable as a CI annotation (GitHub workflow command)."""
    safe = message.replace("%", "%25").replace(chr(13), "").replace(chr(10), "%0A")
    print("::error title=performance check::" + safe)


def main() -> int:
    try:
        return _main()
    except SystemExit as exc:
        if isinstance(exc.code, str):
            _annotate_error(exc.code)
        raise
    except Exception as exc:
        import traceback

        _annotate_error("".join(traceback.format_exception(exc))[-3000:])
        raise


def _main() -> int:
    _guard()
    with DbSession(get_engine()) as db:
        ids = seed(db)
    results = measure(ids)
    lines = [f"### Performance with {N:,} synthetic candidates", "", "| Screen | Median (ms) | Budget (ms) |",
             "|---|---:|---:|"]
    lines += [f"| {n} | {m:.0f} | {b} |" for n, m, b in results]
    report = "\n".join(lines)
    print(report)
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary, "a", encoding="utf-8") as f:
            f.write(report + "\n")
    for n, m, b in results:  # readable as check-run annotations
        print(f"::notice title=perf {n}::{m:.0f} ms (budget {b} ms, {N:,} candidates)")
    slow = [n for n, m, b in results if m > b]
    if slow:
        print(f"Over budget: {slow}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
