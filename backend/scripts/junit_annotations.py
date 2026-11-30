"""Turn pytest JUnit XML failures into GitHub Actions error annotations.

Annotations appear on the commit and pull request, so a failing test can be read
without opening the full job log. Messages are shortened; test data is synthetic.
"""

from __future__ import annotations

import sys
import xml.etree.ElementTree as ET


def _escape(text: str) -> str:
    # GitHub workflow-command escaping for message data.
    return text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def main(path: str) -> int:
    root = ET.parse(path).getroot()  # noqa: S314 - trusted file produced by this CI job
    count = 0
    for case in root.iter("testcase"):
        for problem in list(case.findall("failure")) + list(case.findall("error")):
            name = f"{case.get('classname', '')}::{case.get('name', '')}"
            detail = (problem.get("message") or "") + "\n" + (problem.text or "")[-1500:]
            print(f"::error title={_escape(name)}::{_escape(detail.strip())}")
            count += 1
            if count >= 25:  # GitHub keeps at most a few dozen annotations per step
                return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1]))
