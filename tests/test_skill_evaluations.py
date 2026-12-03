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
        record = {"suite_sha256": packet["suite_sha256"], "host": "同宿主", "model": "同模型",
                  "routing": routes, "metrics": {"input_tokens": 120}}
        with TemporaryDirectory() as tmp:
            base, candidate = (Path(tmp) / f for f in ("old.json", "new.json"))
            base.write_text(json.dumps(record))
            routes[no_skill] = "hlpm"
            record["metrics"] = {"input_tokens": 95}
            candidate.write_text(json.dumps(record))
            report = self.run_tool("score", "routing", base, candidate)
            self.assertEqual(report["candidate"]["misses"][0]["id"], no_skill)
            delta = report["comparison"]
            self.assertEqual(delta["candidate_minus_baseline_passed"]["none"], -1)
            self.assertEqual(delta["candidate_minus_baseline_metrics"]["input_tokens"], -25)
            self.assertIsNone(delta["candidate_minus_baseline_metrics"]["cached_input_tokens"])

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
