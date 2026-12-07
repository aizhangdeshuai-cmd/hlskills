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
CHECKLIST = """| 检查对象 | 状态 | 实际证据 |
|---|---|---|
| 1. PRD | 通过 | PRD §1 |
| 3. 测试用例 | 通过 | TC-1 |
| 4. 验收条件 | 通过 | AC-1 |
| 5. 非功能 | 通过 | 收据查询延迟目标 |
| 6. 一致性矩阵 | 通过 | AC-1 业务规则行 |
| 6.5 代码实现追踪 | 通过 | AC-1 实现追踪行 |
| 7. 版本一致性 | 通过 | 修订 R1 |
"""
OVERVIEW = CHECKLIST + """
| 交付物 | 自检状态 | 评审记录 | 实际参与者 | 评审方式 | 记录位置 | 证据或原因 |
|---|---|---|---|---|---|---|
| PRD | 通过 | 已审通过 | 开发与测试 | 同版会审 | [会审纪要](review.md) | |
| 测试用例 | 通过 | 用户免审 | | | | 产品负责人在 R2 确认免审 |
| 设计稿 | 不适用 | 不适用 | | | | 仅 CLI |
| 非功能需求 | 通过 | | | | | 收据查询延迟目标 |
| 一致性矩阵 | 通过 | | | | | AC-1 业务规则行 |
| 自检报告 | 通过 | | | | | 修订 R1 |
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
        (self.folder / "review.md").write_text("# 会审结论\nR1，开发与测试会审收据查询规则，通过。")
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

    def test_strict_handoff_requires_applicable_checks_and_traceable_review(self):
        for fragment, reason in (("6.5 代码实现追踪", "缺少自检项"), ("| 自检报告 |", "总览缺少适用项"), ("AC-1 实现追踪行", "缺少自检证据"),
                                 ("开发与测试", "实际参与者"), ("同版会审", "评审方式"),
                                 ("[会审纪要](review.md)", "记录位置")):
            with self.subTest(fragment=fragment):
                self.review.write_text(OVERVIEW.replace(fragment, ""))
                self.assertIn(reason, self.handoff().stderr)
                self.assertEqual(self.handoff(strict=False).returncode, 0)
        for locator in ("missing-review.md", "missing-review.txt#part", "review.md#不存在",
                        "[记录](review.md#不存在)", "[记录](missing.md)", "见记录", "已评审"):
            with self.subTest(locator=locator):
                self.review.write_text(OVERVIEW.replace("[会审纪要](review.md)", locator))
                self.assertIn("记录位置", self.handoff().stderr)
        for locator in ("QA-371", "R1", "https://example.org/reviews/24", "review.md",
                        "review.md#会审结论", "[记录](review.md#会审结论)"):
            with self.subTest(locator=locator):
                self.review.write_text(OVERVIEW.replace("[会审纪要](review.md)", locator))
                self.assertEqual(self.handoff().returncode, 0)
        self.review.write_text(OVERVIEW.replace("5. 非功能 | 通过", "5. 非功能 | 不适用")
                               .replace("非功能需求 | 通过", "非功能需求 | 不适用")
                               .replace("收据查询延迟目标", "本次纯文案修订，性能目标沿用原版"))
        self.assertEqual(self.handoff().returncode, 0)
        self.review.write_text(self.review.read_text().replace("本次纯文案修订，性能目标沿用原版", ""))
        self.assertIn("不适用原因", self.handoff().stderr)

    def test_duplicate_plan_fields_block_freeze_handoff_and_candidate_scoring(self):
        original = self.plan.read_text()
        manifest = self.folder / "manifest.json"
        manifest.write_text('{"scope":"receipt","reports":[]}')
        for field in ("scenarios", "pages", "acs"):
            with self.subTest(field=field):
                source = original.replace(f'"{field}":', f'"{field}": [], "{field}":', 1)
                self.plan.write_text(source)
                digest = hashlib.sha256(self.plan.read_bytes()).hexdigest()
                for script, args, code in (
                    ("hlpm/acceptance_plan.py", ["freeze-sources", self.plan], 1),
                    ("hlpm/check-handoff.py", [self.folder, "--ui", "no", "--screenshots", "no",
                                               "--competitive", "no"], 1),
                    ("hltest/qa-score.py", [manifest, "--candidate", "a" * 40, "--plan", self.plan,
                                            "--plan-sha256", digest], 2),
                ):
                    run = self.cli(script, *args)
                    self.assertEqual(run.returncode, code, run.stdout + run.stderr)
                    self.assertIn("重复字段", run.stderr)
                    self.assertIn(field, run.stderr)
                    self.assertIn(self.plan.name, run.stderr)
                    self.assertFalse(self.plan.with_name("acceptance-sources.sha256").exists())

    def test_real_api_and_json_allowed_and_unfilled_nfr_template_rejected(self):
        self.nfr.write_text('GET /orders/{order_id} 的 P95 限值由 {"p95_ms":300} 给出。')
        run = self.handoff()
        self.assertEqual(run.returncode, 0, run.stderr)
        template = ROOT / "hlpm/templates/non-functional-requirements.md"
        self.nfr.write_text("P95 延迟低于 300ms。\n" + template.read_text().splitlines()[-1])
        run = self.handoff()
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("占位", run.stderr)

    def test_required_nfr_needs_visible_content_beyond_table_headings(self):
        table = "# 非功能需求\n\n指标 | 验证方法\n:--- | ---:\n"
        template = (ROOT / "hlpm/templates/non-functional-requirements.md").read_text()
        navigation_and_headings = "\n".join(line for line in template.splitlines() if "{" not in line)
        for body in (table, table + " | \n", "# 非功能需求\n<!--\n收据查询的延迟指标待讨论\n-->",
                     navigation_and_headings + "\n" + table):
            self.nfr.write_text(body)
            run = self.handoff()
            self.assertNotEqual(run.returncode, 0, run.stdout)
            self.assertIn(self.nfr.name, run.stderr)
            self.assertNotIn("spec_sha256=", run.stdout)
        self.nfr.write_text(navigation_and_headings + "\n" + table + "P95 < 300ms | 回放生产样本\n<!-- {TODO} -->")
        self.assertEqual(self.handoff().returncode, 0)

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
