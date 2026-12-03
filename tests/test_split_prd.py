"""Exercise the split format through the same check_prd entry point as handoff."""
import re
from pathlib import Path
import sys
import tempfile
import unittest

from test_enterprise_prd import HLPM, example_document

sys.path.insert(0, str(HLPM))
from handoff_trace import check_prd


def split_example(root):
    original = example_document()
    sections = re.split(r"(?=^## \d{2} )", original, flags=re.M)
    body = [sections[0].replace("hlpm:enterprise", "hlpm:split")]
    files = {8: "data-requirements.md", 9: "interface-requirements.md", 14: "acceptance-criteria.md"}
    for number, chapter in enumerate(sections[1:], 1):
        if number in files:
            (root / files[number]).write_text("# 项目分类 v1\n" + chapter)
        elif number == 4:
            chapter = re.sub(r"(?ms)^### 4\.5 .*?(?=^### 4\.6 )", "", chapter)
            body.append(chapter.replace("### 4.3 产品功能清单", '### 4.3 产品功能清单\n<a id="features"></a>'))
        elif number == 7:
            chapter = re.sub(r"(?ms)^### 7\.1 .*?(?=^### 7\.2 )", "", chapter)
            body.append(re.sub(r"(?m)^(#{3,4} 7\.)([23])(?=[. ])",
                               lambda m: m[1] + str(int(m[2]) - 1), chapter))
        elif number != 15:
            body.append(chapter)
    body.append("""
[功能与依赖](#features)

| 内容 | 产品阶段安排 |
|---|---|
| 08 数据需求设计 | [数据要求](data-requirements.md) |
| 09 接口需求设计 | [接口约定](./interface-requirements.md) |
| 14 测试及验收标准 | [验收标准](acceptance-criteria.md) |
""")
    main = root / "prd.md"
    main.write_text("".join(body))
    return main


class SplitPrdTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.prd = split_example(self.root)

    def test_default_recognition_and_flag(self):
        for options in ({}, {"split": True}):
            ac, owners, standard = check_prd(self.prd, **options)
            self.assertTrue(standard)
            self.assertEqual((len(ac), set(owners.values())), (9, {"BL-1", "BL-8"}))
        with self.assertRaisesRegex(ValueError, "冲突"):
            check_prd(self.prd, module=True)
        self.prd.write_text(self.prd.read_text().replace("<!-- hlpm:split -->", ""))
        for options in ({}, {"split": True}):
            with self.assertRaisesRegex(ValueError, "文首"):
                check_prd(self.prd, **options)

    def test_optional_choices_checked_independently(self):
        original = self.prd.read_text()
        for data in ("开发阶段编写。由开发负责", "本期不涉及", "产品阶段不生成"):
            for interface in ("本期不涉及", "[接口约定](./interface-requirements.md)"):
                text = original.replace("[数据要求](data-requirements.md)", data)
                self.prd.write_text(text.replace("[接口约定](./interface-requirements.md)", interface))
                self.assertEqual(len(check_prd(self.prd)[0]), 9)

    def test_missing_files_wrong_addresses_and_decisions(self):
        original = self.prd.read_text()
        for old, new, issue in (
                ("(#features)", "(#scope)", "features"), ('id="features"', 'id="scope"', "features"),
                ("[验收标准](acceptance-criteria.md)", "开发阶段编写", "必交"),
                ("(data-requirements.md)", "(../data-requirements.md)", "同目录"),
                ("(data-requirements.md)", "(https://host/data-requirements.md)", "同目录"),
                ("| 08 数据需求设计 |", "| 09 接口需求设计 |", "09"),
                ("| 08 数据需求设计 | [数据要求](data-requirements.md) |", "", "08"),
                ("### 4.6 外部依赖", "### 4.5 版本规划\n下一次发版\n### 4.6 外部依赖", "4.6")):
            with self.subTest(old=old), self.assertRaisesRegex(ValueError, issue):
                self.prd.write_text(original.replace(old, new))
                check_prd(self.prd)
        self.prd.write_text(original)
        (self.root / "data-requirements.md").unlink()
        with self.assertRaisesRegex(ValueError, "data-requirements.md 缺失"):
            check_prd(self.prd)

    def test_attachments_require_sections_and_real_mapping(self):
        for name, old, new, message in (
                ("data-requirements.md", "### 8.4 数据字典", "### 数据字典", "8.4"),
                ("interface-requirements.md", "### 9.3 外部系统接口", "### 9.3 示例", "9.3"),
                ("acceptance-criteria.md", "BL-8 | AC-009", "BL-1 | AC-009", "错配"),
                ("acceptance-criteria.md", "### 14.13 需求与测试用例追踪矩阵", "### 14.13 其他", "14.13"),
                ("acceptance-criteria.md", "沿用已批准的《项目分类管理 v1》§14.2「测试策略」。", "", "缺少正文")):
            with self.subTest(name=name, old=old):
                path = self.root / name
                original = path.read_text()
                self.assertIn(old, original)
                path.write_text(original.replace(old, new))
                with self.assertRaisesRegex(ValueError, message):
                    check_prd(self.prd)
                path.write_text(original)

    def test_reference_defined_in_optional_data_document(self):
        data = self.root / "data-requirements.md"
        data.write_text(data.read_text() + "\n| 字段编号 | 字段名称 |\n|---|---|\n| FLD-900 | 归档来源 |\n")
        original = self.prd.read_text()
        self.prd.write_text(original.replace("管理员停用分类，既有任务保留原分类。", "停用后归档来源取 FLD-900。"))
        self.assertEqual(len(check_prd(self.prd)[0]), 9)
        self.prd.write_text(self.prd.read_text().replace("[数据要求](data-requirements.md)", "本期不涉及"))
        with self.assertRaisesRegex(ValueError, "FLD-900 缺少定义"):
            check_prd(self.prd)

    def test_omitted_links_in_main_and_acceptance(self):
        self.prd.write_text(self.prd.read_text().replace("[数据要求](data-requirements.md)", "本期不涉及"))
        for path in (self.prd, self.root / "acceptance-criteria.md"):
            body = path.read_text()
            path.write_text(body + "\n字段见[数据分册](./data-requirements.md#field)。")
            with self.assertRaisesRegex(ValueError, rf"{path.name}:\d+ 附录已确认本期不生成 data-requirements.md"):
                check_prd(self.prd)
            path.write_text(body + "\n[上版](../v1/data-requirements.md) 与[远程](https://host/data-requirements.md)"
                            "。\n示例 `[字段](data-requirements.md)`。")
            check_prd(self.prd)
            path.write_text(body)

    def test_explicit_tc_column_matches_card_even_without_selected_cases(self):
        self.prd.write_text(self.prd.read_text().replace("本行正常创建场景", "TC-1、TC-2")
                            .replace("本行缺少必填场景", "TC-3").replace("复跑本行步骤", "TC-9"))
        path = self.root / "acceptance-criteria.md"
        original = path.read_text().replace("| BL | AC | 验证方式 |", "| BL | AC | TC | 验证方式 |")
        original = original.replace("|---|---|---|", "|---|---|---|---|")
        original = original.replace(" | 依次执行 7.2.10", " | TC-1、TC-2 | 依次执行 7.2.10")
        original = original.replace("AC-009 | 在新建", "AC-009 | [TC-9](test-cases.md) | 在新建")
        path.write_text(original)
        check_prd(self.prd)
        path.write_text(original.replace("[TC-9]", "[TC-99]"))
        with self.assertRaisesRegex(ValueError, "AC-009 的 TC 与功能卡不符"):
            check_prd(self.prd)
