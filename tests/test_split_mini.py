"""Exercise the Mini example and its acceptance companion through the published checker."""
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest


HLPM = Path(__file__).resolve().parents[1] / "hlpm"
ACCEPTANCE = """# 订单查询验收标准 v2.4

## 14 测试及验收标准

省略 limit 时返回新默认页，显式分页仍兼容旧客户端。两项均通过才允许签收。

### 14.13 需求与测试用例追踪矩阵

| BL | AC | 验证方式 |
|---|---|---|
| BL-2 | AC-12 | 比对默认页的条数和首尾订单 |
| BL-2 | AC-13 | 比对显式分页参数的返回集合 |
"""


class SplitMiniTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.prd = root / "prd.md"
        self.criteria = root / "acceptance-criteria.md"
        guide = (HLPM / "prd-mini.md").read_text(encoding="utf8")
        self.example = re.search(r"^```markdown\n(.+?)^```", guide, re.M | re.S)[1]
        self.prd.write_text(self.example, encoding="utf8")

    def check(self, *args, code):
        result = subprocess.run([sys.executable, "-B", HLPM / "handoff_trace.py", self.prd, *args],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        return result.stdout + result.stderr

    def test_documented_example_supports_declined_and_developer_owned_sections(self):
        self.assertIn("2 条验收条件", self.check(code=0))
        self.assertIn("分册", self.check("--split-mini", code=0))
        document = self.example.replace("本期不涉及，订单字段沿用 v2.3。", "产品阶段不生成。")
        self.prd.write_text(document.replace("| 08 数据需求设计 |",
                                             "| 可操作原型 | 已在业务评审会上演示。 |\n| 08 数据需求设计 |"))
        self.check(code=0)

    def test_essential_acceptance_standard_and_traceability(self):
        # Exercise the next stage of the published Mini example with real linked test cases.
        self.prd.write_text(self.example.replace("测试阶段生成", "[验收标准](acceptance-criteria.md)")
                            .replace("分别查询充足和不足一页的订单。", "TC-21")
                            .replace("显式传入旧分页参数查询。", "TC-22"))
        self.prd.with_name("test-cases.md").write_text(
            "| TC | 关联 AC | 前置条件 | 输入与操作 | 预期结果 |\n|---|---|---|---|---|\n"
            "| TC-21 | AC-12 | 可见订单 60 条 | 省略 limit 查询 | 返回前 50 条 |\n"
            "| TC-22 | AC-13 | 相同 60 条订单 | 显式 limit=20 | 返回前 20 条 |\n")
        self.criteria.write_text(ACCEPTANCE)
        self.check("--stage", "test", code=0)
        self.criteria.write_text(ACCEPTANCE.replace("BL-2 | AC-13", "BL-8 | AC-13"))
        self.assertIn("AC-13", self.check("--stage", "test", code=1))
        self.criteria.write_text(ACCEPTANCE.replace("省略 limit 时返回新默认页，显式分页仍兼容旧客户端。两项均通过才允许签收。", ""))
        self.check("--stage", "test", code=1)
        self.criteria.unlink()
        self.assertIn("acceptance-criteria.md", self.check("--stage", "test", code=1))

    def test_optional_scope_is_independent_and_links_are_checked(self):
        self.prd.write_text(self.example.replace("本期不涉及，订单字段沿用 v2.3。", "[本版数据需求](data-requirements.md)"))
        self.assertIn("data-requirements.md", self.check(code=1))
        self.prd.write_text(self.example.replace("开发阶段编写，由订单服务负责人在契约评审前补充。", "[接口契约](../v1/interface-requirements.md)"))
        self.assertIn("interface-requirements.md", self.check(code=1))

    def test_appendix_multiple_links_reports_format_not_missing_file(self):
        self.criteria.write_text(ACCEPTANCE)
        choice = "[验收标准](acceptance-criteria.md)、[用例](test-cases.md)"
        self.prd.write_text(self.example.replace("测试阶段生成", choice))
        message = self.check(code=1)
        self.assertIn("仅填写一个 Markdown 链接", message)
        self.assertIn("用例链接另列一行", message)
        self.assertNotIn("此分册必交", message)

    def test_appendix_link_with_annotation_reports_format(self):
        self.criteria.write_text(ACCEPTANCE)
        choice = "[验收标准](acceptance-criteria.md)（已完成）"
        self.prd.write_text(self.example.replace("测试阶段生成", choice))
        self.assertIn("仅填写一个 Markdown 链接", self.check(code=1))

    def test_appendix_single_link_and_separate_cases_row_are_accepted(self):
        self.criteria.write_text(ACCEPTANCE)
        document = self.example.replace("测试阶段生成", "[验收标准](acceptance-criteria.md)")
        document = document.rstrip() + "\n| 详细用例 | [用例](./test-cases.md) |\n"
        self.prd.with_name("test-cases.md").write_text("# 用例待测试阶段补齐")
        self.prd.write_text(document)
        self.check(code=0)
        self.prd.with_name("test-cases.md").unlink()
        self.assertIn("test-cases.md", self.check(code=1))

    def test_test_stage_validates_the_registered_cases_destination(self):
        self.criteria.write_text(ACCEPTANCE)
        self.prd.with_name("test-cases.md").write_text(
            "## 订单验收\n| TC | 关联 AC | 前置条件 | 输入与操作 | 预期结果 |\n|---|---|---|---|---|\n"
            "| TC-21 | AC-12 | 可见订单 60 条 | 省略 limit 查询 | 返回前 50 条 |\n"
            "| TC-22 | AC-13 | 相同 60 条订单 | 显式 limit=20 | 返回前 20 条 |\n")
        ready = (self.example.replace("测试阶段生成", "[验收标准](acceptance-criteria.md)")
                 .replace("分别查询充足和不足一页的订单。", "TC-21")
                 .replace("显式传入旧分页参数查询。", "TC-22"))
        for target, error in (("test-cases.md", ""), ("test-cases.md#订单验收", ""),
                              ("test-cases.md#旧标题", "找不到详细用例锚点"),
                              ("../v1/test-cases.md", "应链接本版同目录")):
            self.prd.write_text(ready.rstrip() + f"\n| 详细用例 | [用例]({target}) |\n")
            result = self.check("--stage", "test", code=int(bool(error)))
            if error:
                self.assertIn(f"prd.md:{len(self.prd.read_text().splitlines())}", result)
                self.assertIn(error, result)

    def test_appendix_valid_link_missing_file_keeps_file_diagnostic(self):
        self.prd.write_text(self.example.replace("测试阶段生成", "[验收标准](acceptance-criteria.md)"))
        message = self.check(code=1)
        self.assertIn("acceptance-criteria.md 缺失或未指向本版独立分册", message)
        self.assertNotIn("仅填写一个 Markdown 链接", message)
