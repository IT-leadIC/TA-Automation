"""Write docs/12-API-REFERENCE.md from the running code (every endpoint, its permission and its data shapes).

    uv run python scripts/api_reference.py            # rewrite the file
    uv run python scripts/api_reference.py --check    # exit 1 if the file is out of date (used by a unit test)

The interactive documentation (/api/v1/docs) exists only outside production; this file is the reference
that ships with the system.
"""

from __future__ import annotations

import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

from fastapi.routing import APIRoute

from app.main import create_app
from app.modules.identity.deps import get_principal, get_principal_any_stage

OUT = Path(__file__).resolve().parents[2] / "docs" / "12-API-REFERENCE.md"
ORDER = ["auth", "admin", "governance", "taxonomy", "clients", "requirements", "candidates", "pipeline",
         "duplicates", "matching", "sourcing", "communications", "hiring", "notifications", "reports"]
TITLES = {"auth": "Sign-in and account", "admin": "Users, roles and audit", "governance": "Security and privacy",
          "taxonomy": "VLSI domains and skills", "clients": "Clients", "requirements": "Requirements",
          "candidates": "Candidates", "pipeline": "Pipeline", "duplicates": "Duplicates", "matching": "AI and matching",
          "sourcing": "Sourcing and imports", "communications": "Messages", "hiring": "Hiring steps",
          "notifications": "Notifications", "reports": "Dashboards and reports"}


def _routes(routes: list[Any]) -> list[APIRoute]:
    out: list[APIRoute] = []
    for r in routes:
        if isinstance(r, APIRoute):
            out.append(r)
        elif hasattr(r, "original_router"):
            out += _routes(r.original_router.routes)
    return out


def _access(dependant: Any) -> str:
    """The permission a route requires, read from its dependencies."""
    perms: list[str] = []
    signed_in = any_stage = False

    def walk(d: Any) -> None:
        nonlocal signed_in, any_stage
        name = getattr(d.call, "__name__", "")
        if name.startswith("require_"):  # require_permission(*codes): the codes are in its closure
            for cell in getattr(d.call, "__closure__", None) or ():
                value = cell.cell_contents
                if isinstance(value, tuple) and value and all(isinstance(c, str) for c in value):
                    perms.extend(value)
        if d.call is get_principal:
            signed_in = True
        if d.call is get_principal_any_stage:
            any_stage = True
        for sub in d.dependencies:
            walk(sub)

    walk(dependant)
    if perms:
        return ", ".join(f"`{p}`" for p in sorted(set(perms)))
    if signed_in:
        return "signed in"
    if any_stage:
        return "password step done"
    return "public"


def _schema(ref: dict[str, Any] | None) -> str:
    if not ref:
        return ""
    if "$ref" in ref:
        return ref["$ref"].rsplit("/", 1)[-1]
    if ref.get("type") == "array" and "items" in ref:
        inner = _schema(ref["items"])
        return f"list of {inner}" if inner else "list"
    return ref.get("title", ref.get("type", ""))


def render() -> str:
    app = create_app()
    spec = app.openapi()
    by_tag: dict[str, list[str]] = defaultdict(list)
    for route in sorted(_routes(app.routes), key=lambda r: (r.path.removeprefix("/api/v1"), r.name)):
        if not route.include_in_schema:
            continue
        full = route.path if route.path.startswith("/api/") else "/api/v1" + route.path
        if full not in spec["paths"]:
            continue
        tag = (route.tags or ["other"])[0]
        for method in sorted(route.methods):
            op = spec["paths"][full].get(method.lower(), {})
            body = op.get("requestBody", {}).get("content", {})
            if any(k.startswith("multipart/") for k in body):
                req = "form with file upload"
            else:
                req = _schema(next(iter(body.values()), {}).get("schema")) if body else ""
            ok = next((v for k, v in op.get("responses", {}).items() if k.startswith("2")), {})
            media = ok.get("content", {})
            if any(not k.endswith("json") for k in media):
                res = "file (" + ", ".join(k.split("/")[-1].split(".")[-1] for k in media) + ")"
            else:
                res = _schema(next(iter(media.values()), {}).get("schema")) if media else ""
            by_tag[tag].append(f"| `{method}` | `{full.removeprefix('/api/v1')}` | {_access(route.dependant)} "
                               f"| {req} | {res} |")
    lines = [
        "# 12 · API reference",
        "",
        "Generated from the code by `backend/scripts/api_reference.py`; a unit test fails when it is out of date.",
        "",
        "## Conventions",
        "",
        "- **Base path** `/api/v1`, JSON in and out, served by the same host as the web application.",
        "- **Sign-in** is a server session in an HttpOnly cookie (`lr_session`). Every request that changes "
        "something must echo the `lr_csrf` cookie in an `X-CSRF-Token` header (double-submit CSRF).",
        "- **Errors** are RFC 9457 `application/problem+json` with `status`, `code`, `title`, `detail` and a "
        "`correlation_id` that matches the server log. Validation errors (422) list the fields in `errors`.",
        "- **Access**: the column below shows the permission each endpoint needs (several means all of them). "
        "Records are scoped as well: recruiters see their assigned requirements; contact details and CTC follow "
        "ADR-017; reports follow ADR-023. Hidden records answer 404, not 403.",
        "- **Interactive documentation** (`/api/v1/docs`) is available in development only.",
        "- The machine-readable schema is `frontend/openapi.json` (regenerate with "
        "`python -m app.cli export-openapi --out ../frontend/openapi.json`).",
        "",
        f"{sum(len(v) for v in by_tag.values())} endpoints.",
        "",
    ]
    for tag in [t for t in ORDER if t in by_tag] + sorted(set(by_tag) - set(ORDER)):
        lines += [f"## {TITLES.get(tag, tag.capitalize())}", "", "| Method | Path | Access | Request | Response |",
                  "|---|---|---|---|---|", *by_tag[tag], ""]
    return "\n".join(lines)


def main() -> int:
    text = render()
    if "--check" in sys.argv:
        current = OUT.read_text(encoding="utf-8") if OUT.exists() else ""
        if current != text:
            print("docs/12-API-REFERENCE.md is out of date: run `uv run python scripts/api_reference.py`.")
            return 1
        return 0
    OUT.write_text(text, encoding="utf-8", newline="\n")
    print(f"Wrote {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
