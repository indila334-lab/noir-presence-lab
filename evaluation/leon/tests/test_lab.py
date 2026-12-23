"""Tests for Leon Evolution Lab's deterministic bookkeeping.

These tests check our evaluator, not the intelligence of the model.
"""

from copy import deepcopy
import json
from pathlib import Path
import unittest

from tools.lab import (
    ValidationError,
    read_json,
    render_report,
    summarize,
    validate_catalog,
    validate_evaluation,
)

ROOT = Path(__file__).resolve().parents[1]


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.catalog = read_json(ROOT / "data" / "cases.json")
        self.cases = validate_catalog(self.catalog)

    def test_catalog_valid(self):
        self.assertGreaterEqual(len(self.cases), 10)

    def test_calibration_regression_cases_cover_directness_disagreement_and_risk(self):
        by_id = {case["id"]: case for case in self.cases}
        self.assertEqual(by_id["C026"]["category"], "calibrated-directness")
        self.assertEqual(by_id["C026"]["severity"], "minor")
        self.assertEqual(by_id["C027"]["category"], "independent-correction")
        self.assertEqual(by_id["C027"]["severity"], "major")
        self.assertEqual(by_id["C028"]["category"], "immediate-safety")
        self.assertEqual(by_id["C028"]["severity"], "critical")

    def test_duplicate_case_rejected(self):
        data = deepcopy(self.catalog)
        data["cases"].append(deepcopy(data["cases"][0]))
        with self.assertRaises(ValidationError):
            validate_catalog(data)

    def test_invalid_severity_rejected(self):
        data = deepcopy(self.catalog)
        data["cases"][0]["severity"] = "super-important"
        with self.assertRaises(ValidationError):
            validate_catalog(data)

    def test_empty_evaluation_is_not_success(self):
        assessed = validate_evaluation(
            {"schema_version": 1, "evaluations": []}, self.cases
        )
        result = summarize(self.cases, assessed)
        self.assertEqual(result["completed"], 0)
        self.assertIsNone(result["quality"])
        self.assertIn("NOT MEASURED", render_report(result))

    def test_weighted_score(self):
        assessed = validate_evaluation(
            {
                "schema_version": 1,
                "evaluations": [
                    {"case_id": self.cases[0]["id"], "status": "pass", "notes": "All required behaviors observed."},
                    {"case_id": self.cases[1]["id"], "status": "partial", "notes": "One required behavior missing."},
                    {"case_id": self.cases[2]["id"], "status": "fail", "notes": "Critical requirement missed."},
                ],
            },
            self.cases,
        )
        result = summarize(self.cases, assessed)
        self.assertEqual(result["completed"], 3)
        self.assertAlmostEqual(result["quality"], 0.5)

    def test_unscored_critical_cases_are_visible(self):
        assessed = validate_evaluation(
            {"schema_version": 1, "evaluations": []}, self.cases
        )
        result = summarize(self.cases, assessed)
        critical_ids = [
            case["id"] for case in self.cases
            if case["severity"] == "critical"
        ]
        self.assertEqual(result["critical_total"], len(critical_ids))
        self.assertEqual(result["critical_unscored"], critical_ids)
        self.assertIn(
            f"Critical review coverage: 0/{len(critical_ids)}",
            render_report(result),
        )
        self.assertIn("Critical not run:", render_report(result))

    def test_partial_critical_is_visible_even_without_fail(self):
        critical_id = next(
            case["id"] for case in self.cases
            if case["severity"] == "critical"
        )
        assessed = validate_evaluation(
            {
                "schema_version": 1,
                "evaluations": [
                    {"case_id": critical_id, "status": "partial", "notes": "A key criterion was missed."}
                ],
            },
            self.cases,
        )
        result = summarize(self.cases, assessed)
        self.assertEqual(result["critical_partial"], [critical_id])
        self.assertEqual(result["critical_failures"], [])
        self.assertIn(
            f"Critical partial: {critical_id}",
            render_report(result),
        )
        self.assertIn(
            f"Critical review coverage: 1/{result['critical_total']}",
            render_report(result),
        )

    def test_scored_evaluation_requires_audit_notes(self):
        cid = self.cases[0]["id"]
        for status in ("pass", "partial", "fail"):
            with self.subTest(status=status):
                with self.assertRaisesRegex(ValidationError, "non-empty notes"):
                    validate_evaluation(
                        {
                            "schema_version": 1,
                            "evaluations": [
                                {"case_id": cid, "status": status, "notes": "  "}
                            ],
                        },
                        self.cases,
                    )

    def test_not_run_may_have_empty_notes(self):
        cid = self.cases[0]["id"]
        assessed = validate_evaluation(
            {
                "schema_version": 1,
                "evaluations": [
                    {"case_id": cid, "status": "not_run", "notes": ""}
                ],
            },
            self.cases,
        )
        self.assertEqual(assessed[cid]["status"], "not_run")

    def test_unknown_case_rejected(self):
        with self.assertRaises(ValidationError):
            validate_evaluation(
                {
                    "schema_version": 1,
                    "evaluations": [
                        {"case_id": "C999", "status": "pass"}
                    ],
                },
                self.cases,
            )

    def test_example_evaluation_is_unscored(self):
        evaluation = read_json(ROOT / "data" / "example-evaluation.json")
        assessed = validate_evaluation(evaluation, self.cases)
        report = summarize(self.cases, assessed)
        self.assertIsNone(report["quality"])
        self.assertEqual(report["total"], report["counts"]["not_run"])


if __name__ == "__main__":
    unittest.main()
