"""Exercise the shipped handoff and QA commands on small, self-contained packages."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from xml.etree import ElementTree as ET


ROOT = Path(__file__).resolve().parents[1]
OVERVIEW = """| 交付物 | 自检状态 | 评审记录 | 证据或原因 |
|---|---|---|---|
| PRD | 通过 | 已审通过 | 已复核全部待审事项，记录 R1 |
| 测试用例 | 通过 | 用户免审 | 产品负责人在 R2 确认免审 |
| 设计稿 | 不适用 | 不适用 | 仅 CLI |
"""


class HandoffEvidence(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.plan = self.folder / "acceptance-plan.json"
        self.plan.write_text(json.dumps({
            "scope": "receipt", "sources": [{"id": "REQ-1", "origin": "纪要第 1 条",
                                              "text": "按编号查询收据", "acs": ["AC-1"]}],
            "scenarios": [{"id": "TC-1", "acs": ["AC-1"], "pages": []}],
        }))
        self.review = self.folder / "handoff-self-check.md"
        self.review.write_text(OVERVIEW)
        self.nfr = self.folder / "non-functional-requirements.md"
        self.nfr.write_text("收据查询 P95 延迟须低于 300 毫秒。")
        (self.folder / "prd.md").write_text("""## §1 BL-1 收据
| AC | 验收点 | 可追溯测试 |
|---|---|---|
| AC-1 | 可回查已入账收据 | TC-1 |
""")
        (self.folder / "test-cases.md").write_text("""| TC | 关联 AC | 前置条件 | 输入与操作 | 预期结果 |
|---|---|---|---|---|
| TC-1 | AC-1 | 已入账 | 按收据编号查询 | 展示该笔已入账收据 |
""")
        (self.folder / "consistency-matrix.md").write_text("""| AC | 所属 BL 及规则位置 | 设计页面或 N/A 原因 | 关联 TC | 验收方法 |
|---|---|---|---|---|
| AC-1 | BL-1 §1 | N/A 仅 CLI | TC-1 | 查询收据 |

| AC | 关联 TC | 实现状态 |
|---|---|---|
| AC-1 | TC-1 | 待开发 |
""")

    def cli(self, script, *args):
        return subprocess.run([sys.executable, "-B", ROOT / script, *args],
                              capture_output=True, text=True, cwd=self.folder)

    def handoff(self, *, strict=True):
        sealed = self.cli("hlpm/acceptance_plan.py", "freeze-sources", self.plan)
        self.assertEqual(sealed.returncode, 0, sealed.stderr)
        return self.cli("hlpm/check-handoff.py", self.folder, "--ui", "no", "--screenshots", "no",
                        "--competitive", "no", *(["--require-reviewed"] if strict else []))

    def test_history_and_exemptions_do_not_block_successful_review(self):
        run = self.handoff()
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("spec_sha256=", run.stdout)

    def test_failed_self_check_and_required_changes_each_prevent_delivery(self):
        for original, bad in [("PRD | 通过", "PRD | 失败"), ("已审通过", "已审需修改")]:
            self.review.write_text(OVERVIEW.replace(original, bad))
            for strict in (True, False):
                with self.subTest(bad=bad, strict=strict):
                    result = self.handoff(strict=strict)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("PRD", result.stderr)
                    self.assertNotIn("spec_sha256=", result.stdout)

    def test_pending_or_unverifiable_review_warns_but_cannot_pass_strict_handoff(self):
        for review in (OVERVIEW.replace("已审通过", "待审"),
                       OVERVIEW.replace("产品负责人在 R2 确认免审", ""),
                       OVERVIEW.replace("PRD | 通过 | 已审通过", "PRD | 通过 | 不适用"),
                       "旧版：历史情况见会签纪要。"):
            self.review.write_text(review)
            with self.subTest(review=review):
                self.assertEqual(self.handoff(strict=False).returncode, 0)
                self.assertNotEqual(self.handoff().returncode, 0)

    def test_real_api_and_json_allowed_and_unfilled_nfr_template_rejected(self):
        self.nfr.write_text('GET /orders/{order_id} 的 P95 限值由 {"p95_ms":300} 给出。')
        run = self.handoff()
        self.assertEqual(run.returncode, 0, run.stderr)
        template = ROOT / "hlpm/templates/non-functional-requirements.md"
        self.nfr.write_text("P95 延迟低于 300ms。\n" + template.read_text().splitlines()[-1])
        run = self.handoff()
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("占位", run.stderr)

    def score(self, props):
        sha = "a" * 40
        suite = ET.Element("testsuite")
        identity = ET.SubElement(suite, "properties")
        for key, value in (("scope", "receipt"), ("revision", sha)):
            ET.SubElement(identity, "property", name=key, value=value)
        case = ET.SubElement(suite, "testcase", name="read_receipt")
        case_props = ET.SubElement(case, "properties")
        for key, value in props:
            ET.SubElement(case_props, "property", name=key, value=value)
        ET.ElementTree(suite).write(self.folder / "run.xml")
        manifest = self.folder / "manifest.json"
        manifest.write_text(json.dumps({"scope": "receipt", "reports": ["run.xml"]}))
        proc = self.cli("hltest/qa-score.py", manifest, "--candidate", sha, "--plan", self.plan,
                        "--plan-sha256", hashlib.sha256(self.plan.read_bytes()).hexdigest())
        self.assertIn(proc.returncode, (0, 1), proc.stderr)
        return proc.returncode, json.loads(proc.stdout)

    def test_junit_routing_properties_must_be_unambiguous(self):
        for key, values in (("scenario", ["TC-2", "TC-1"]), ("variant", ["mobile", "desktop"])):
            props = [("scenario", "TC-1")] if key == "variant" else []
            code, report = self.score(props + [(key, v) for v in values])
            with self.subTest(key=key):
                self.assertEqual(code, 1)
                self.assertIn("TC-1", report["invalid_evidence"])
                error = " ".join(report["report_errors"])
                for term in ("run.xml", "read_receipt", key, *values):
                    self.assertIn(term, error)
        code, report = self.score([("scenario", "TC-1")] * 2)
        self.assertEqual(code, 0)
        self.assertEqual(report["passed"], ["TC-1"])


if __name__ == "__main__":
    unittest.main()
