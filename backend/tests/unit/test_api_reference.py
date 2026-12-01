"""docs/12-API-REFERENCE.md must match the code. After changing an endpoint, run
`uv run python scripts/api_reference.py` and commit the result."""

from __future__ import annotations

import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "api_reference.py"


def test_api_reference_is_up_to_date() -> None:
    spec = importlib.util.spec_from_file_location("api_reference", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    current = module.OUT.read_text(encoding="utf-8")
    assert current == module.render(), "run `uv run python scripts/api_reference.py` and commit docs/12-API-REFERENCE.md"
