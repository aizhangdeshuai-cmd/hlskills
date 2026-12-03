import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


ROOT = Path(__file__).resolve().parents[1]


class AuditRegressions(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)

    def run_qa(self, rows, *args, code=0, scope="orders", revision="fixture", runs=None):
        data = self.work / "observations.json"
        payload = {"scope": scope, "revision": revision, "checks": rows}
        if runs is not None:
            payload["runs"] = runs
        data.write_text(json.dumps(payload))
        result = subprocess.run([sys.executable, ROOT / "hltest/qa-score.py", data, "--health-only", *args],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, code, result.stderr + result.stdout)
        return json.loads(result.stdout) if code != 2 else result.stderr

    def test_weighted_qa_and_required_failure_on_same_plan(self):
        categories = "function console accessibility usability visual performance links content".split()
        rows = [dict(id=k, category=k, status="pass", required=True, run_id="run-1", evidence="run-1#"+k)
                for k in categories]
        runs = {"run-1": {"revision": "fixture", "outcomes": dict.fromkeys(categories, "pass")}}
        baseline = self.work / "baseline.json"
        self.assertEqual(self.run_qa(rows, "--save-baseline", baseline, runs=runs)["qa_health"], 100)
        stale = self.run_qa(rows, "--baseline", baseline, revision="candidate", runs=runs, code=1)
        self.assertIsNone(stale["qa_health"])
        self.assertCountEqual(stale["blocking_checks"], categories)
        self.assertEqual(stale["changes"], {k: ["pass", "unverified"] for k in categories})
        for row in rows:
            row.update(run_id="run-2", evidence="run-2#"+row["id"])
        rows[0].update(status="fail", evidence="run-2#failure")
        runs["run-2"] = {"revision": "candidate", "outcomes": {**dict.fromkeys(categories, "pass"), "function": "fail"}}
        report = self.run_qa(rows, "--baseline", baseline, code=1, revision="candidate", runs=runs)
        self.assertEqual(report["qa_health"], 80)
        self.assertEqual(report["blocking_checks"], ["function"])
        self.assertEqual(report["changes"], {"function": ["pass", "fail"]})
        self.run_qa(rows, "--baseline", baseline, scope="other", code=2)
        self.run_qa(rows, "--save-baseline", baseline, code=2)
        self.assertEqual(json.loads(baseline.read_text())["checks"][0]["status"], "pass")

    def test_skipped_checks_and_unavailable_evidence(self):
        row = dict(id="API-1", category="function", required=True, status="pass", evidence="api.log:2", run_id="qa-1")
        runs = {"qa-1": {"revision": "fixture", "outcomes": {"API-1": "pass"}}}
        result = self.run_qa([row], runs=runs)
        self.assertIsNone(result["qa_health"])
        self.assertIn("accessibility", result["missing_evidence"])
        rest = [dict(id=k, category=k, status="na", required=False, evidence="No UI in scope")
                for k in "console accessibility usability visual performance links content".split()]
        self.assertEqual(self.run_qa([row, *rest], runs=runs)["qa_health"], 100)
        row["status"] = "unverified"
        self.assertIsNone(self.run_qa([row, *rest], code=1)["qa_health"])
        row["status"] = "na"
        self.run_qa([row], code=2)
        self.run_qa([*rest, rest[0]], code=2)

    def test_legacy_baseline_and_conflicting_run_do_not_certify_an_observation(self):
        legacy = dict(id="X", category="function", status="pass", required=True, evidence="ci#X")
        baseline = self.work / "baseline.json"
        self.run_qa([legacy], "--save-baseline", baseline, code=1)
        row = dict(legacy, run_id="run-1")
        runs = {"run-1": {"revision": "fixture", "outcomes": {}}}
        for outcomes in [{}, {"X": "fail"}]:
            runs["run-1"]["outcomes"] = outcomes
            self.assertIn("X", self.run_qa([row], runs=runs, code=1)["missing_evidence"])
        runs["run-1"]["outcomes"]["X"] = "pass"
        report = self.run_qa([row], "--baseline", baseline, runs=runs)
        self.assertEqual(report["changes"], {"X": ["unverified", "pass"]})

    def test_reuse_of_optional_evidence_needs_a_candidate_specific_reason(self):
        row = dict(id="X", category="visual", status="pass", required=False, evidence="record#X", run_id="run-A")
        runs = {"run-A": {"revision": "A", "outcomes": {"X": "pass"}}}
        self.assertIn("X", self.run_qa([row], revision="B", runs=runs)["missing_evidence"])
        row["reuse"] = {"for_revision": "B", "reason": "同一字体资源、渲染环境与尺寸"}
        report = self.run_qa([row], revision="B", runs=runs)
        self.assertNotIn("X", report["missing_evidence"])
        self.assertEqual(report["checks"][0]["tested_revision"], "A")
        self.assertIn("X", self.run_qa([row], revision="C", runs=runs)["missing_evidence"])
        row["required"] = True
        self.assertEqual(self.run_qa([row], revision="B", runs=runs, code=1)["blocking_checks"], ["X"])

    def test_default_handoff_has_no_presigned_reviews(self):
        form = (ROOT / "hlpm/handoff-package.md").read_text().split("## 交付包总览\n\n|", 1)[1]
        for item in ("PRD", "设计稿", "测试用例", "自检报告"):
            line = next(line for line in form.splitlines() if line.startswith(f"| {item} |"))
            self.assertNotRegex(line, "5/5|✅|已审通过")
            self.assertIn("待核", line)

        matrix = (ROOT / "hlpm/consistency-rules.md").read_text()
        blank = matrix.split("## 一致性矩阵空白模板", 1)[1].split("\n## 一致性矩阵示例", 1)[0]
        rows = [line for line in blank.splitlines() if line.startswith("| <")]
        self.assertEqual(len(rows), 3)
        for line in rows:
            self.assertIn("待核", line)
            self.assertNotIn("✅", line)

    def test_test_library_sample_ids_resolve(self):
        text = (ROOT / "hlkb/templates/code-tests.md").read_text()
        first, second = text.split("## 二、", 1)
        second, third = second.split("## 三、", 1)
        definitions = set(re.findall(r"\b(?:AC|TC)-\d+\b", first))
        implementations = set(re.findall(r"^\| ((?:IT|UT)-BL-\d+) \|", second, re.M))
        self.assertTrue(definitions and implementations)
        self.assertTrue(set(re.findall(r"\b(?:AC|TC)-\d+\b", second + third)) <= definitions)
        actual = set(re.findall(r"\b(?:IT|UT)-BL-\d+\b", third))
        self.assertEqual(actual, implementations)
        self.assertNotRegex(third, r"(?m)^\| AC-.*✅")

    def test_strict_path_check_accepts_both_argument_orders(self):
        script = ROOT / "hlkb-hooks/verify-paths.sh"
        for args in [[], ["--strict"], [".", "--strict"], ["--strict", "."]]:
            result = subprocess.run(["bash", script, *args], cwd=self.work, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
        (self.work / "bad.md").write_text(".hl/knowledge/wrong.md")
        result = subprocess.run(["bash", script, "--strict"], cwd=self.work, capture_output=True)
        self.assertEqual(result.returncode, 1)
        self.assertIn("bad.md", result.stdout.decode())


if __name__ == "__main__":
    unittest.main()
