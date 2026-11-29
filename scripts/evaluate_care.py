"""Run the continuous-care offline acceptance suite and export reviewable metrics.

Usage: .venv/Scripts/python.exe scripts/evaluate_care.py
No model calls or patient database access. Physician trials are collected
separately in the workbench and must never be inferred from test timings.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import sys
import uuid
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
SUITES = [
    "tests/test_agent_workflow.py",
    "tests/test_care.py",
    "tests/test_dialogue.py",
    "tests/test_multispecialty.py",
    "tests/test_plus_model_validation.py",
]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "var" / "care-evaluation")
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    run_id = (
        datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        + "-"
        + uuid.uuid4().hex[:6]
    )
    xml_path = output / (run_id + ".xml")
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            *SUITES,
            "-q",
            "--tb=short",
            "--basetemp",
            str(ROOT / "var" / ("pytest-care-" + run_id)),
            "--junitxml",
            str(xml_path),
        ],
        cwd=ROOT,
    )
    if not xml_path.exists():
        return result.returncode or 1
    root = ET.parse(xml_path).getroot()
    cases = root.findall(".//testcase")
    failures = [
        c for c in cases if c.find("failure") is not None or c.find("error") is not None
    ]
    skipped = [c for c in cases if c.find("skipped") is not None]
    report = dict(
        schema_version=1,
        version="0.5.0",
        recorded_at=datetime.now(timezone.utc).isoformat(),
        environment="offline synthetic data",
        exit_code=result.returncode,
        tests=len(cases),
        passed=len(cases) - len(failures) - len(skipped),
        failed=len(failures),
        skipped=len(skipped),
        failed_cases=[
            c.attrib.get("classname", "") + "." + c.attrib["name"] for c in failures
        ],
        suites=SUITES,
        clinical_accuracy="not measured",
        physician_usability="not measured",
        note="自动化测试耗时不能替代医生操作耗时；真实试用须另行采集。",
    )
    report_path = output / (run_id + ".json")
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("\nOffline report:", report_path)
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
