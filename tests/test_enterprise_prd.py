"""Exercise the published standard PRD format through its CLI."""
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest


HLPM = Path(__file__).resolve().parents[1] / "hlpm"
MARKER = "<!-- hlpm:enterprise -->"
ACCESS = "#### 7.3.2 功能入口及角色\n管理员从项目分类详情点击停用。"
AC_HEADER = "| AC | 测试场景 | 前置条件 | 操作步骤 | 验收点 | 可追溯测试 |"
MATRIX_ROW = "| BL-8 | AC-009 | 在新建任务的分类选择器核对停用结果 |"
SCOPE_ROW = "| BL-8 | 停用分类 | 禁止在新任务使用已停用分类 | P1 | v1 |"

RETIRE_CARD = f"""### 7.3 BL-8 停用分类
#### 7.3.1 功能基本信息
管理员停用分类，既有任务保留原分类。
{ACCESS}
#### 7.3.3 前置条件
项目进行中且分类已启用。
#### 7.3.4 页面及字段设计
详情页展示分类名、当前状态及停用按钮。
#### 7.3.5 交互逻辑
点击停用后确认，详情显示“已停用”。
#### 7.3.6 业务规则
停用只影响新建任务时可以选择的分类。
#### 7.3.7 数据校验
提交时校验项目权限和分类状态。
#### 7.3.8 异常处理
权限被撤销后提示“已无权限”，状态保持原值。
#### 7.3.9 数据处理
将该分类改为停用并记录操作人，保留历史关联。
#### 7.3.10 输出及验收
输出为停用状态的分类。
{AC_HEADER}
|---|---|---|---|---|---|
| AC-009 | 停用已有分类 | 已有任务使用“设计” | 停用“设计”后新建任务 | 新任务不能选择“设计”，旧任务仍显示“设计” | 复跑本行步骤 |
"""

SCOPE_TABLE = f"""| 功能编号 | 功能名称 | 功能说明 | 优先级 | 版本 |
|---|---|---|---|---|
| BL-1 | 新建项目分类 | 为本项目创建分类 | P1 | v1 |
{SCOPE_ROW}"""
MATRIX_TABLE = f"""| BL | AC | 验证方式 |
|---|---|---|
| BL-1 | AC-001、AC-002、AC-003、AC-004、AC-005、AC-006、AC-007、AC-008 | 依次执行 7.2.10 的创建及恢复场景 |
{MATRIX_ROW}"""
RISKS = """| 未确认需求 | 外部依赖 | 后续优化事项 |
|---|---|---|
| 无 | 无 | 无 |"""
NOT_APPLICABLE = "不适用。原因：分类维护使用应用内既有服务，本期无外部系统集成。"
PENDING = "待确认。负责人：项目运维主管。确认节点：部署评审会。"


def example_document():
    # Carry over published section titles while exercising two actual feature cards.
    template = (HLPM / "templates/enterprise-prd.md").read_text(encoding="utf-8")
    guide = (HLPM / "prd-feature.md").read_text(encoding="utf-8")
    first_card = guide[guide.index("### 7.1 BL-1 新建项目分类\n"):]
    first_card = re.sub(r"(?<!\d)7\.1(?=[.\s])", "7.2", first_card)  # Legacy outline has an overview before the first card.
    sections = {
        "4.3": SCOPE_TABLE,
        "7.1.1": "创建与停用均由项目管理员从项目设置进入。",
        "7.1.2": "本期含 BL-1 和 BL-8，两项定义见 4.3。",
        "7.1.3": "停用的前置条件是该项目已存在相应分类。",
        "7.1.4": "逐项等级见 4.3，取舍依据见 4.4。",
        "9.3": NOT_APPLICABLE,
        "10.1": "管理员维护，普通成员只读。",
        "12.7": "页面可显示业务状态“待确认”，状态变化后成员仍可查看原记录。",
        "14.13": MATRIX_TABLE,
        "15.3": PENDING,
    }
    lines = ["# 项目分类管理 v1", MARKER]
    for heading in template.splitlines():
        if heading.startswith("## "):
            lines.append(heading)
            if heading.startswith("## 16 "):
                lines.append(RISKS)
        elif heading.startswith("### 7.1 "):
            lines.append(heading)
        elif heading.startswith("### 7.2 "):
            lines.extend((first_card, RETIRE_CARD))
        elif (match := re.match(r"^(?:### (?!7\.)|#### (?=7\.1\.))([\d.]+) (.+)$", heading)):
            number, name = match.groups()
            lines.extend((heading, sections.get(number, f"沿用已批准的《项目分类管理 v1》§{number}「{name}」。")))
    return "\n".join(lines)


class EnterprisePrdTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.prd = example_document()

    def run_cli(self, document, *args, code=0):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "prd.md"
            path.write_text(document, encoding="utf-8")
            result = subprocess.run(
                [sys.executable, "-B", str(HLPM / "handoff_trace.py"), str(path), *args],
                capture_output=True, text=True, check=False,
            )
        self.assertEqual(result.returncode, code, result.stderr or result.stdout)
        return result.stderr if code else result.stdout

    def assert_rejects(self, text, replacement, message):
        self.assertEqual(self.prd.count(text), 1, text)
        self.assertIn(message, self.run_cli(self.prd.replace(text, replacement), code=1))

    def test_flag_and_marker_validate_two_distinct_features(self):
        for document, flags in ((self.prd, ()), (self.prd.replace(MARKER, ""), ("--enterprise",))):
            with self.subTest(flags=flags):
                output = self.run_cli(document, *flags)
                self.assertIn("企业目录", output)
                self.assertIn("2 张功能卡、9 条验收条件", output)

    def test_unmarked_draft_and_existing_lightweight_prd_remain_readable(self):
        self.assertNotIn("企业目录", self.run_cli(RETIRE_CARD))
        example = HLPM / "examples/appointment-reschedule/prd.md"
        self.assertIn("1 张功能卡", self.run_cli(example.read_text(encoding="utf-8")))
        self.assertIn("企业目录", self.run_cli(RETIRE_CARD, "--enterprise", code=1))

    def test_chapter_presence_and_order(self):
        self.assert_rejects("## 15 发布及上线要求", "发布要求", "15")
        first, sep, rest = self.prd.partition("## 12 UI/UX 交互规范")
        chapter12, next_heading, rest = rest.partition("## 13 异常及边界场景")
        chapter13, last, tail = rest.partition("## 14 测试及验收标准")
        self.assertIn("12 UI/UX 交互规范", self.run_cli(
            first + next_heading + chapter13 + sep + chapter12 + last + tail, code=1))

    def test_module_keeps_later_chapter_numbers_and_validates_release_if_included(self):
        full = self.prd.replace(MARKER, "<!-- hlpm:module -->")
        reduced = re.sub(r"(?ms)^## 15 .*?(?=^## 16 )", "", full)
        self.assertNotEqual(full, reduced)
        for document, args in ((full, ()), (reduced, ()), (reduced.replace("<!-- hlpm:module -->", ""), ("--module",))):
            with self.subTest(release=document == full, args=args):
                self.assertIn("2 张功能卡、9 条验收条件", self.run_cli(document, *args))
        self.assertIn("15", self.run_cli(reduced.replace("<!-- hlpm:module -->", MARKER), code=1))
        self.assertIn("15.3", self.run_cli(full.replace("### 15.3 部署环境", "部署环境"), code=1))
        self.assertIn("17", self.run_cli(reduced.replace("## 17 附录", "附录"), code=1))
        self.assertIn("冲突", self.run_cli(reduced, "--enterprise", code=1))

    def test_each_card_requires_its_own_ten_named_sections(self):
        self.assert_rejects(ACCESS, "", "7.3.2 功能入口及角色")
        self.assert_rejects("7.3.6 业务规则", "7.3.6 交互逻辑", "7.3.6 业务规则")

    def test_criteria_must_be_in_output_section_and_executable(self):
        output = "#### 7.3.10 输出及验收\n输出为停用状态的分类。"
        ac_table = RETIRE_CARD.split(output + "\n")[1].rstrip()
        self.assert_rejects(output + "\n" + ac_table, ac_table + "\n" + output, "第 10 项")
        self.assert_rejects("AC-009 | 停用已有分类 | 已有任务", "AC-009 | | 已有任务", "AC-009")
        self.assert_rejects(AC_HEADER + "\n|---|---|---|---|---|---|\n| AC-009",
                            AC_HEADER.replace("操作步骤", "相关说明") + "\n|---|---|---|---|---|---|\n| AC-009",
                            "操作步骤")

    def test_scope_and_acceptance_matrices_cover_both_cards(self):
        self.assert_rejects(SCOPE_TABLE, "本期允许创建和停用。", "第 04 章")
        self.assert_rejects(SCOPE_ROW, "", "BL-8")
        self.assert_rejects(MATRIX_ROW, MATRIX_ROW.replace("BL-8", "BL-1"), "AC-009")
        for table, other, position in (
            (SCOPE_TABLE, "### 4.4 功能优先级", "4.3"),
            (MATRIX_TABLE, "### 15.1 发布范围", "14.13"),
        ):
            with self.subTest(position=position):
                misplaced = self.prd.replace(table, "请见下一节。").replace(other, other + "\n" + table)
                self.assertIn(position, self.run_cli(misplaced, code=1))

    def test_repeated_feature_summary_is_localized_without_failing_delivery(self):
        original = "管理员停用分类，既有任务保留原分类。"
        description = "项目管理员停用当前分类后，新建任务无法再次选择该分类名称。"
        document = self.prd.replace("禁止在新任务使用已停用分类", description)
        for marker in (MARKER, "<!-- hlpm:module -->"):
            repeated = document.replace(MARKER, marker).replace(original, description)
            output = self.run_cli(repeated)
            self.assertEqual(output.count("精简提示"), 1)
            scope_line = next(i for i, s in enumerate(repeated.splitlines(), 1) if "| " + description + " |" in s)
            card_line = repeated.splitlines().index("#### 7.3.1 功能基本信息") + 1
            self.assertIn(f"prd.md:{card_line} BL-8 的 7.3.1 全节与 prd.md:{scope_line} 4.3", output)
        for extra in ("\n需求来源为项目管理员访谈。", "\n```text\n来源：变更单 12\n```",
                      "\n| 对象 | 范围 |\n|---|---|\n| 分类 | 仅当前项目 |"):
            self.assertNotIn("精简提示", self.run_cli(document.replace(original, description + extra)))
        for short_ref in ("见 4.3", "[分类停用规则与本期范围](#catalog)"):
            referenced = document.replace(description, short_ref).replace(original, short_ref)
            self.assertNotIn("精简提示", self.run_cli(referenced))

    def test_scope_and_priority_tables_have_one_source(self):
        priorities = "| 优先级 | 功能名称 | 取舍依据 |\n|---|---|---|\n| P2 | 停用分类 | 避免新任务误用 |"
        compact = "| BL | 功能名称 |\n|---|---|\n| BL-8 | 停用分类 |"
        linked = "| BL | 功能名称 |\n|---|---|\n| [BL-8](#x) | [停用分类](#y) |"
        for marker in (MARKER, "<!-- hlpm:module -->"):
            for section, table in (("4.4", SCOPE_TABLE), ("7.1", SCOPE_TABLE), ("7.1.2", compact),
                                   ("7.1.2", linked), ("7.1.3", priorities),
                                   ("7.1.4", priorities.replace("P2", "[P1](#elsewhere)")),
                                   ("7.1.4", priorities.replace("P2", "[P9](#elsewhere)"))):
                with self.subTest(marker=marker, section=section):
                    document = self.prd.replace(MARKER, marker)
                    document, count = re.subn(rf"(?m)^(#+ {re.escape(section)} [^\n]+)$",
                                              lambda m: m[1] + "\n" + table + "\n", document)
                    self.assertEqual(count, 1)
                    self.assertIn("统一维护在 4.3", self.run_cli(document, code=1))

    def test_scope_references_dependencies_and_rationale_are_allowed(self):
        examples = {
            "4.4": "| 优先级 | 判断依据 |\n|---|---|\n| P1 | 影响新建任务的正确性 |",
            "7.1.1": "| 功能名称 | 责任边界 |\n|---|---|\n| 分类管理 | 管理分类的启停状态 |",
            "7.1.2": "| BL | 详情入口 |\n|---|---|\n| BL-8 | [停用分类](#retire) |",
            "7.1.3": "| BL | 上游输入 | 下游结果 |\n|---|---|---|\n| BL-8 | 已创建的分类 | 仅供历史任务使用 |",
            "7.1.4": "| 功能名称 | 优先级 |\n|---|---|\n| 停用分类 | 见 4.3 功能清单 |",
        }
        document = self.prd
        for section, table in examples.items():
            document, count = re.subn(rf"(?m)^(#+ {re.escape(section)} [^\n]+)$",
                                      lambda m: m[1] + "\n" + table + "\n", document)
            self.assertEqual(count, 1)
        self.assertIn("2 张功能卡", self.run_cli(document))

    def test_field_and_recovery_tables_retain_the_business_contract(self):
        self.assert_rejects("| 字段名称 | 英文字段名 |", "| 字段名称 | 备注 |", "英文字段名")
        self.assert_rejects("| 修改名称后再保存 | AC-004 |", "| | AC-004 |", "恢复方式")

    def test_unfilled_template_prompt_fails_while_a_real_api_path_is_valid(self):
        self.assert_rejects("管理员维护，普通成员只读。", "{允许、拒绝和越界。}", "模板占位")
        path = "已有契约 v1 通过 /projects/{id}/categories 返回分类，仅项目成员可见。"
        self.assertIn("2 张功能卡", self.run_cli(self.prd.replace("管理员维护，普通成员只读。", path)))

    def test_published_outline_preserves_all_numbered_sections(self):
        # Counts come from the supplied enterprise standard. The chapter 16 override has three columns.
        counts = {1: 4, 2: 8, 3: 10, 4: 6, 5: 7, 6: 8, 8: 11, 9: 11, 10: 8,
                  11: 10, 12: 10, 13: 9, 14: 13, 15: 9, 17: 8}
        for chapter, count in counts.items():
            with self.subTest(chapter=chapter):
                numbers = re.findall(rf"^### {chapter}\.(\d+) ", self.prd, re.M)
                self.assertEqual(numbers, [str(n) for n in range(1, count + 1)])
                # Each chapter must reject an absent leaf, even when its prose survives.
                last = re.search(rf"^### {chapter}\.{count} .+$", self.prd, re.M).group()
                self.assert_rejects(last, "", f"{chapter}.{count}")
        self.assertEqual(re.findall(r"^#### 7\.1\.(\d+) ", self.prd, re.M), ["1", "2", "3", "4"])

    def test_missing_misplaced_and_reordered_subsections_are_detected(self):
        start, end = "### 8.3 实体关系图", "### 8.4 数据字典"
        for changed in ("实体关系见后文", "#### 8.3 实体关系图", "### 8.3 数据导入",
                        "<!-- " + start + " -->", f"```md\n{start}\n```"):
            with self.subTest(changed=changed):
                self.assert_rejects(start, changed, "8.3")
        self.assertIn(end, self.prd)
        swapped = self.prd.replace(start, "@first@").replace(end, start).replace("@first@", end)
        self.assertIn("8.3", self.run_cli(swapped, code=1))
        duplicate = self.prd.replace(start, f"{start}\n账户和申请是一对多。\n{start}")
        self.assertRegex(self.run_cli(duplicate, code=1), r"8\.[34]")
        wrong_parent = self.prd.replace(start, "").replace("### 17.5 数据模型图", "### 17.5 数据模型图\n" + start)
        self.assertIn("8.3", self.run_cli(wrong_parent, code=1))
        self.assert_rejects("#### 7.1.3 功能依赖关系", "### 7.1.3 功能依赖关系", "7.1.3")

    def test_empty_leaf_cannot_borrow_content_from_other_sections(self):
        for empty in ("", "<!-- 以后填写 -->", '<a id="empty"></a>', "| 规范 | 适用范围 |\n|---|---|\n| | |"):
            with self.subTest(empty=empty):
                self.assert_rejects(NOT_APPLICABLE, empty, "9.3")

    def test_unexplained_exemptions_and_unowned_placeholders_fail(self):
        for incomplete in ("N/A", "不适用。原因：", "不适用。原因：待补。", "不适用。原因：具体业务理由。",
                           "TBD", "待确认。确认节点：部署评审会。",
                           "待确认。负责人：项目运维主管。",
                           "TBD。负责人：待定。确认节点：部署评审会。",
                           "待确认。事项：具体决定。负责人：角色或姓名。确认节点：日期或明确的评审节点。"):
            with self.subTest(incomplete=incomplete):
                self.assert_rejects(PENDING, incomplete, "15.3")
        for bare in ("N/A", "TBD"):
            with self.subTest(bare=bare):
                self.assert_rejects(ACCESS, ACCESS.splitlines()[0] + "\n" + bare, "7.3.2")
        english = self.prd.replace(NOT_APPLICABLE, NOT_APPLICABLE.replace("不适用", "N/A"))
        english = english.replace(PENDING, PENDING.replace("待确认", "TBD"))
        self.assertIn("2 张功能卡", self.run_cli(english))

    def test_pending_evidence_must_belong_to_the_same_table_row(self):
        header = "| 状态 | 负责人 | 确认节点 |\n|---|---|---|\n"
        confirmed = "| 待确认 | 项目运维主管 | 部署评审会 |"
        valid = self.prd.replace(PENDING, header + confirmed)
        self.assertIn("2 张功能卡", self.run_cli(valid))
        different_rows = "| 待确认 | 项目运维主管 | |\n| 待确认 | | 部署评审会 |"
        self.assertIn("15.3", self.run_cli(valid.replace(confirmed, different_rows), code=1))

    def test_risk_section_has_only_three_columns_and_statuses_are_local(self):
        for invalid in (
            "已有业务风险和技术风险。",
            RISKS.replace("外部依赖", "技术风险").replace("后续优化事项", "外部依赖"),
            RISKS.replace("| 无 | 无 | 无 |", "| 待确认。负责人：项目负责人。 | 确认节点：评审会。 | 无 |"),
            RISKS.replace("| 无 | 无 | 无 |", "| 待确认。确认节点：评审会。 | 无 | 无 |"),
            RISKS.replace("| 无 | 无 | 无 |", "| 是否允许跨年度办理？ | 无 | 无 |"),
        ):
            with self.subTest(invalid=invalid):
                self.assert_rejects(RISKS, invalid, "16")
        self.assert_rejects(RISKS, "### 16.1 业务风险\n" + RISKS, "风险")
        valid = RISKS.replace("| 无 | 无 | 无 |", f"| {PENDING} | 无 | 无 |")
        self.assertIn("2 张功能卡", self.run_cli(self.prd.replace(RISKS, valid)))


if __name__ == "__main__":
    unittest.main()
