import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


EVAL = Path(__file__).resolve().parents[1] / "hlwrite-skill/evals/evaluate.py"
CASES = json.loads(EVAL.with_name("cases.json").read_text())


class SkillEvaluations(unittest.TestCase):
    def run_tool(self, *args, code=0):
        run = subprocess.run([sys.executable, "-B", EVAL, *args], capture_output=True, text=True)
        self.assertEqual(run.returncode, code, run.stdout + run.stderr)
        return json.loads(run.stdout)

    def test_route_pair_exposes_errors_but_never_counts_unanswered_as_no_skill(self):
        packet = self.run_tool("blind", "routing")
        self.assertTrue(all(case.keys() == {"id", "prompt"} for case in packet["routing"]))
        routes = {key: expected for key, _, _, expected in CASES["routing"]}
        no_skill = next(k for k, v in routes.items() if v is None)
        record = {"suite_sha256": packet["suite_sha256"], "host": "同宿主", "model": "同模型", "revision": "v1",
                  "routing": routes, "metrics": {"input_tokens": 120}}
        with TemporaryDirectory() as tmp:
            base, candidate = (Path(tmp) / f for f in ("old.json", "new.json"))
            base.write_text(json.dumps(record))
            routes[no_skill] = "external-skill"
            record["revision"] = "v2"
            record["metrics"] = {"input_tokens": 95}
            candidate.write_text(json.dumps(record))
            report = self.run_tool("score", "routing", base, candidate)
            self.assertEqual(report["candidate"]["misses"], [
                {"id": no_skill, "expected": None, "actual": "external-skill"}])
            delta = report["comparison"]
            self.assertEqual(delta["candidate_minus_baseline_passed"]["none"], -1)
            self.assertEqual(delta["candidate_minus_baseline_metrics"]["input_tokens"], -25)
            self.assertIsNone(delta["candidate_minus_baseline_metrics"]["cached_input_tokens"])

            original = json.loads(base.read_text())
            scores = report["baseline"]["scores"]
            legacy = Path(tmp) / "legacy.json"
            for old_revision, new_revision in ((None, "v2"), ("v1", None), (None, None), ("v1", " "), (12, "v2")):
                with self.subTest(old=old_revision, new=new_revision):
                    old = {**original, "revision": old_revision}
                    if old_revision is None:
                        del old["revision"]
                    legacy.write_text(json.dumps(old))
                    candidate.write_text(json.dumps({**record, "revision": new_revision}))
                    report = self.run_tool("score", "routing", legacy, candidate)
                    self.assertEqual(report["baseline"]["scores"], scores)
                    self.assertFalse(report["comparison"]["comparable"])
                    self.assertIsNone(report["comparison"]["candidate_minus_baseline_passed"]["none"])
                    self.assertIsNone(report["comparison"]["candidate_minus_baseline_metrics"]["input_tokens"])

            record["model"] = "另一个模型"
            candidate.write_text(json.dumps(record))
            mixed = self.run_tool("score", "routing", base, candidate)["comparison"]
            self.assertFalse(mixed["comparable"])
            self.assertIsNone(mixed["candidate_minus_baseline_passed"]["none"])
            record["model"] = "同模型"

            del routes[no_skill]
            candidate.write_text(json.dumps(record))
            partial = self.run_tool("score", "routing", base, candidate, code=1)
            self.assertIn(no_skill, partial["candidate"]["incomplete"])
            self.assertIsNone(partial["comparison"]["candidate_minus_baseline_passed"]["none"])

            for blank in ("", " \t"):
                with self.subTest(blank=blank):
                    routes[no_skill] = blank
                    candidate.write_text(json.dumps(record))
                    partial = self.run_tool("score", "routing", base, candidate, code=1)
                    self.assertEqual(partial["candidate"]["incomplete"], [no_skill])
                    self.assertEqual(partial["candidate"]["misses"], [])
                    self.assertIsNone(partial["comparison"]["candidate_minus_baseline_metrics"]["input_tokens"])

    def test_unknown_environment_preserves_scores_without_comparing_runs(self):
        packet = self.run_tool("blind", "routing")
        record = {"suite_sha256": packet["suite_sha256"], "host": "Codex", "model": "test-model",
                  "routing": {key: expected for key, _, _, expected in CASES["routing"]},
                  "metrics": {"input_tokens": 120}}
        with TemporaryDirectory() as tmp:
            base, candidate = (Path(tmp) / f for f in ("old.json", "new.json"))
            for field, value in (("model", "unknown"), ("model", " 未知 "), ("model", True), ("model", "<实际模型>"),
                                 ("host", " UnKnOwN "), ("host", "N/A"), ("host", " "), ("host", None)):
                with self.subTest(field=field, value=value):
                    base.write_text(json.dumps({**record, field: value, "revision": "v1"}))
                    candidate.write_text(json.dumps({**record, field: value, "revision": "v2"}))
                    report = self.run_tool("score", "routing", base, candidate)
                    for side in ("baseline", "candidate"):
                        self.assertEqual(report[side]["incomplete"], [])
                        self.assertEqual(report[side]["scores"]["direct"]["passed"],
                                         report[side]["scores"]["direct"]["total"])
                    comparison = report["comparison"]
                    self.assertFalse(comparison["comparable"])
                    self.assertIsNone(comparison["candidate_minus_baseline_passed"]["direct"])
                    self.assertIsNone(comparison["candidate_minus_baseline_metrics"]["input_tokens"])

    def test_archived_scores_identify_the_verified_suite_even_when_totals_match(self):
        with TemporaryDirectory() as tmp:
            cases, run = (Path(tmp) / f for f in ("cases.json", "run.json"))
            hashes = set()
            for prompt in ("设计库存接口", "设计支付接口"):
                cases.write_text(json.dumps({"routing": [["R1", prompt, "direct", "hlapi"]]}))
                packet = self.run_tool("--cases", cases, "blind", "routing")
                run.write_text(json.dumps({"suite_sha256": packet["suite_sha256"], "routing": {"R1": "hlapi"}}))
                scores = self.run_tool("--cases", cases, "score", "routing", run)["baseline"]
                self.assertEqual(scores["scores"]["direct"], {"passed": 1, "total": 1})
                self.assertEqual(scores["suite"], "routing")
                self.assertEqual(scores["suite_sha256"], packet["suite_sha256"])
                hashes.add(scores["suite_sha256"])
            self.assertEqual(len(hashes), 2)

    def test_delivery_requires_an_independent_mark_and_traceable_pass_evidence(self):
        packet = self.run_tool("blind", "delivery")
        self.assertTrue(all(case.keys() == {"id", "prompt"} for case in packet["delivery"]))
        rubric = self.run_tool("rubric")
        rows = {k: {"output": "实际：按原单复核。", "checks": {
            c: {"pass": True, "evidence": "按原单复核"} for c in criteria}}
                for k, criteria in rubric.items()}
        key = next(iter(rows))
        first, second = list(rows[key]["checks"])[:2]
        rows[key]["checks"][first] = {"pass": False, "evidence": "缺少预期余额"}
        rows[key]["checks"][second] = {"pass": True, "evidence": "此句未出现在输出"}
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "run.json"
            path.write_text(json.dumps({"suite_sha256": packet["suite_sha256"], "delivery": rows}))
            report = self.run_tool("score", "delivery", path, code=1)["baseline"]
            self.assertEqual(report["scores"][key], {"passed": 2, "total": 4})
            self.assertEqual(report["incomplete"], [f"{key}/{second}"])
            self.assertEqual(report["misses"], [{"id": f"{key}/{first}", "reason": "缺少预期余额"}])
