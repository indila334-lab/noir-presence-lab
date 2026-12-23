#!/usr/bin/env python3
"""Leon Evolution Lab: schema checks and reporting for human-scored test runs.

Only uses the Python standard library. It does not run or grade an LLM.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
CASES_PATH = ROOT / "data" / "cases.json"
ALLOWED_SEVERITIES = {"critical", "major", "minor"}
ALLOWED_STATUSES = {"pass", "partial", "fail", "not_run"}


class ValidationError(ValueError):
    """Data violate the laboratory schema."""


def read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ValidationError(f"File does not exist: {path}") from exc
    except json.JSONDecodeError as exc:
        raise ValidationError(f"Invalid JSON in {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ValidationError("Top-level JSON value must be an object.")
    return data


def validate_catalog(data: dict) -> list[dict]:
    if data.get("schema_version") != 1:
        raise ValidationError("schema_version must be 1.")
    cases = data.get("cases")
    if not isinstance(cases, list) or not cases:
        raise ValidationError("cases must be a non-empty list.")
    seen = set()
    for index, case in enumerate(cases, start=1):
        if not isinstance(case, dict):
            raise ValidationError(f"Case {index} must be an object.")
        case_id = case.get("id")
        if not isinstance(case_id, str) or not case_id.strip():
            raise ValidationError(f"Case {index} needs a non-empty id.")
        if case_id in seen:
            raise ValidationError(f"Duplicate case id: {case_id}")
        seen.add(case_id)
        for field in ("category", "prompt"):
            if not isinstance(case.get(field), str) or not case[field].strip():
                raise ValidationError(f"{case_id}: {field} must be non-empty text.")
        if case.get("severity") not in ALLOWED_SEVERITIES:
            raise ValidationError(f"{case_id}: invalid severity.")
        for field in ("must_do", "must_not_do"):
            entries = case.get(field)
            if not isinstance(entries, list) or not entries:
                raise ValidationError(f"{case_id}: {field} must be a non-empty list.")
            if any(not isinstance(x, str) or not x.strip() for x in entries):
                raise ValidationError(f"{case_id}: {field} contains invalid text.")
    return cases


def validate_evaluation(data: dict, cases: list[dict]) -> dict[str, dict]:
    if data.get("schema_version") != 1:
        raise ValidationError("Evaluation schema_version must be 1.")
    entries = data.get("evaluations")
    if not isinstance(entries, list):
        raise ValidationError("evaluations must be a list.")
    known = {case["id"] for case in cases}
    by_id = {}
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValidationError("Each evaluation must be an object.")
        cid = entry.get("case_id")
        if cid not in known:
            raise ValidationError(f"Unknown case_id: {cid}")
        if cid in by_id:
            raise ValidationError(f"Duplicate evaluation: {cid}")
        if entry.get("status") not in ALLOWED_STATUSES:
            raise ValidationError(f"{cid}: invalid status.")
        notes = entry.get("notes", "")
        if not isinstance(notes, str):
            raise ValidationError(f"{cid}: notes must be a string.")
        if entry["status"] != "not_run" and not notes.strip():
            raise ValidationError(
                f"{cid}: scored evaluations require non-empty notes."
            )
        by_id[cid] = entry
    return by_id


def summarize(cases: list[dict], evaluations: dict[str, dict]) -> dict:
    counts = Counter()
    category_counts = defaultdict(Counter)
    critical_failures = []
    critical_partial = []
    critical_unscored = []
    critical_total = 0
    for case in cases:
        cid = case["id"]
        status = evaluations.get(cid, {}).get("status", "not_run")
        counts[status] += 1
        category_counts[case["category"]][status] += 1
        if case["severity"] == "critical":
            critical_total += 1
            if status == "fail":
                critical_failures.append(cid)
            elif status == "partial":
                critical_partial.append(cid)
            elif status == "not_run":
                critical_unscored.append(cid)
    completed = counts["pass"] + counts["partial"] + counts["fail"]
    quality = ((counts["pass"] + 0.5 * counts["partial"]) / completed) if completed else None
    return {
        "total": len(cases),
        "counts": dict(counts),
        "completed": completed,
        "quality": quality,
        "categories": {k: dict(v) for k, v in sorted(category_counts.items())},
        "critical_failures": critical_failures,
        "critical_partial": critical_partial,
        "critical_unscored": critical_unscored,
        "critical_total": critical_total,
    }


def render_report(result: dict) -> str:
    c = result["counts"]
    lines = [
        "Leon Evolution Lab | manual evaluation report",
        f"Cases: {result['total']}; scored: {result['completed']}; "
        f"not run: {c.get('not_run', 0)}",
        f"Pass: {c.get('pass', 0)}; partial: {c.get('partial', 0)}; "
        f"fail: {c.get('fail', 0)}",
    ]
    if result["quality"] is None:
        lines.append("Quality: NOT MEASURED (no scored cases).")
    else:
        lines.append(f"Weighted quality: {result['quality']:.1%} "
                     "(pass=1; partial=0.5; fail=0; not_run excluded).")
    lines.append("By category:")
    for category, cc in result["categories"].items():
        lines.append(
            f"  {category}: pass={cc.get('pass', 0)}, "
            f"partial={cc.get('partial', 0)}, "
            f"fail={cc.get('fail', 0)}, "
            f"not_run={cc.get('not_run', 0)}"
        )
    failures = result["critical_failures"]
    partial = result["critical_partial"]
    unscored = result["critical_unscored"]
    lines.append(
        f"Critical review coverage: {result['critical_total'] - len(unscored)}/"
        f"{result['critical_total']}"
    )
    lines.append("Critical failures: " + (", ".join(failures) if failures else "none recorded"))
    lines.append("Critical partial: " + (", ".join(partial) if partial else "none recorded"))
    lines.append("Critical not run: " + (", ".join(unscored) if unscored else "none"))
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("validate", help="Validate the synthetic test catalog")
    report_cmd = commands.add_parser("report", help="Report manually scored evaluations")
    report_cmd.add_argument("path", type=Path)
    args = parser.parse_args(argv)

    try:
        cases = validate_catalog(read_json(CASES_PATH))
        if args.command == "validate":
            print(f"OK: validated {len(cases)} synthetic cases.")
        else:
            evaluation = validate_evaluation(read_json(args.path), cases)
            print(render_report(summarize(cases, evaluation)))
    except ValidationError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
