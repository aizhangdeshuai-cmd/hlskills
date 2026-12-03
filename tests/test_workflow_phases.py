"""Exercise delivery-stage transitions through the published PRD and prototype commands."""
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

from test_enterprise_prd import HLPM, example_document
from test_split_prd import split_example


CARD = """## BL-1 查询订单
| AC | 验收点 | 可追溯测试 |
|---|---|---|
| AC-1 | 只返回当前客户最近的五张订单。 | TC-1 |
"""
INDEX = """| BL | AC | 验证方式 |
|---|---|---|
| BL-1 | AC-1 | 核对五张订单的客户编号与日期。 |
"""
APPENDIX = """## 附录
| 内容 | 产品阶段安排 |
|---|---|
| 08 数据需求设计 | 本期不涉及 |
| 09 接口需求设计 | 开发阶段编写 |
| 14 测试及验收标准 | 测试阶段生成 |
"""
MINI = "# 订单 v1\n<!-- hlpm:split-mini -->\n" + CARD + APPENDIX
CRITERIA = """# 订单验收 v1
## 14 测试及验收标准
订单归属和返回数量均需满足。
### 14.13 需求与测试用例追踪矩阵
""" + INDEX
CASES = """| TC | 关联 AC | 前置条件 | 输入与操作 | 预期结果 |
|---|---|---|---|---|
| TC-1 | AC-1 | 当前客户有八张订单。 | 打开订单页。 | 可见该客户最近五张订单。 |
"""


class WorkflowPhases(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.prd = self.root / "prd.md"

    def invoke(self, script, *args, reject=None):
        result = subprocess.run([sys.executable, "-B", HLPM / script, *args], capture_output=True, text=True)
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0 if reject is None else 1, output)
        if reject:
            self.assertIn(reject, output)
        return output

    def prd_gate(self, *args, reject=None):
        return self.invoke("handoff_trace.py", self.prd, *args, reject=reject)

    def test_single_indexes_the_delivered_business_outcomes_without_attachments(self):
        document = "# 订单 v1\n<!-- hlpm:single -->\n" + CARD.replace("TC-1", "") + "## 验收索引\n" + INDEX
        self.prd.write_text(document)
        self.prd_gate("--single")
        self.assertEqual(list(self.root.iterdir()), [self.prd])
        self.prd_gate("--stage", "test", reject="split-mini")
        for old, new, error in (("## 验收索引", "## 参阅", "验收索引"),
                                ("| BL-1 | AC-1", "| BL-2 | AC-1", "错配"),
                                ("核对五张订单的客户编号与日期。", "待填写", "验证方式")):
            self.prd.write_text(document.replace(old, new))
            self.prd_gate(reject=error)

    def test_prd_and_prototype_accept_deferred_not_dangling_references(self):
        self.prd.write_text(MINI.replace("TC-1", ""))
        self.prd_gate("--stage", "prd")
        self.assertIn("AC-1", self.invoke("prototype_checks.py", "outline", self.prd))
        self.prd_gate("--stage", "test", reject="acceptance-criteria.md")
        for filename in ("test-cases.md", "acceptance-criteria.md"):
            self.prd.write_text(MINI + f"\n[查阅本版]({filename})")
            self.prd_gate(reject=filename)
        self.prd.write_text(MINI.replace("开发阶段编写", "[本版接口](interface-requirements.md)"))
        self.prd_gate(reject="interface-requirements.md")

    def test_test_stage_requires_actual_agreement_of_the_three_documents(self):
        self.prd.write_text(MINI.replace("测试阶段生成", "[本版标准](acceptance-criteria.md)"))
        criteria = self.root / "acceptance-criteria.md"
        criteria.write_text(CRITERIA)
        cases = self.root / "test-cases.md"
        self.prd_gate("--stage", "test", reject="test-cases.md")
        cases.write_text(CASES.replace("| TC-1 | AC-1", "| TC-1 | AC-2"))
        self.prd_gate("--stage", "test", reject="AC-2")
        cases.write_text(CASES)
        criteria.write_text(CRITERIA.replace("| BL-1 | AC-1", "| BL-2 | AC-1"))
        self.prd_gate("--stage", "test", reject="AC-1")
        criteria.write_text(CRITERIA)
        self.prd_gate("--stage", "test")
        explicit = CRITERIA.replace("AC | 验证方式", "AC | TC | 验证方式").replace("|---|---|---|", "|---|---|---|---|")
        for cell, issue in (("TC-9", "功能卡不符"), ("待填写", "编号"), ("[TC-1](../v0/test-cases.md)", "本版")):
            criteria.write_text(explicit.replace("| AC-1 | 核对", f"| AC-1 | {cell} | 核对"))
            self.prd_gate("--stage", "test", reject=issue)
        self.prd.write_text(MINI)
        self.prd_gate("--cases", cases, reject="acceptance-criteria.md")

    def test_standard_split_keeps_the_selected_files_before_tests_exist(self):
        split_example(self.root)
        original = self.prd.read_text()
        self.prd.write_text(original.replace("[验收标准](acceptance-criteria.md)", "测试阶段生成"))
        (self.root / "acceptance-criteria.md").unlink()
        self.prd_gate()
        self.prd_gate("--stage", "test", reject="acceptance-criteria.md")
        (self.root / "data-requirements.md").unlink()
        self.prd_gate(reject="data-requirements.md")

    def test_fixed_enterprise_outline_can_defer_only_the_content_of_chapter_14(self):
        document = example_document()
        chapter = re.search(r"(?ms)^## 14 .*?(?=^## 15 )", document).group()
        titles = [line for line in chapter.splitlines() if line.startswith("#")]
        replacement = "\n".join([titles[0], "测试阶段生成", *titles[1:], ""])
        document = document.replace(chapter, replacement)
        self.prd.write_text(document)
        self.prd_gate()
        self.prd_gate("--stage", "test", reject="第 14 章")
        self.prd.write_text(document.replace(titles[-1], ""))
        self.prd_gate(reject="14.13")
        self.prd.write_text(document.replace(titles[-1], titles[-1] + "\n本节有验收正文。"))
        self.prd_gate(reject="只保留")

    def test_formal_handoff_requires_completed_test_delivery(self):
        import test_product_trace

        package = test_product_trace.ProductAcceptance()
        package.setUp()
        self.addCleanup(package.doCleanups)
        prd = package.root / "prd.md"
        content = "# 退款 v1\n<!-- hlpm:split-mini -->\n" + prd.read_text() + APPENDIX
        prd.write_text(content)
        self.assertIn("acceptance-criteria.md", package.check(code=1))
        prd.write_text(content.replace("测试阶段生成", "[验收标准](acceptance-criteria.md)"))
        (package.root / "acceptance-criteria.md").write_text(
            "# 退款验收 v1\n## 14 测试及验收标准\n拒绝及重试均须保持原记录。\n"
            "### 14.13 需求与测试用例追踪矩阵\n| BL | AC | 验证方式 |\n|---|---|---|\n"
            "| BL-1 | AC-1、AC-2 | 查看退款命令写入次数和原操作号。 |\n")
        package.check()


if __name__ == "__main__":
    unittest.main()
