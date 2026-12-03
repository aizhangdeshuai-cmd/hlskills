from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "hlpm"))
from enterprise_refs import check_references
from handoff_trace import read_markdown, tables


CARD = """## 07 功能需求详细设计
### 7.2 BL-1 查询年假
读取`FLD-01`，按BR-01计算。VAL-01失败时见EX-01、AC-01。
| AC | 验收点 |
|---|---|
| AC-01 | 本人可用余额等于年度总额减去已用和冻结 |

### 7.3 BL-2 主管查询
主管按 BR-01 查询同一额度。历史代码字段 XBR-98、a_BR-07、BR-04x 与本版规则无关。

#### 示例
示例中使用 BR-91。

## 08 数据需求设计
| 字段编号 | 字段名称 |
|---|---|
| FLD-01 | 可用额度 |

| 规则编号 | 业务规则 |
|---|---|
| BR-01 | 本人额度按年度汇总 |

| 校验编号 | 校验条件 |
|---|---|
| VAL-01 | 仅授权用户可看 |

| 引用编号 | 来源及版本 |
|---|---|
| EX-01 | 员工账户错误目录 v2 §3 |

| AC | 验证方式 |
|---|---|
| AC-01 | 按本卡步骤复核 |
"""


class EnterpriseRefsTest(unittest.TestCase):
    def verify(self, document):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "prd.md"
            path.write_text(document, encoding="utf-8")
            lines, _ = read_markdown(path)
            stop = lines.index("## 08 数据需求设计")
            check_references(path, lines, list(tables(path, lines=lines)), (0, stop))

    def test_reused_forward_and_external_references_resolve(self):
        self.verify(CARD)

    def test_orphan_in_each_namespace_is_localized(self):
        for prefix in ("FLD", "BR", "VAL", "EX", "AC"):
            key = f"{prefix}-999"
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, rf"prd.md:3 .*{key} 缺少定义"):
                self.verify(CARD.replace("按BR-01计算", f"按`{key}`计算"))

    def test_redefinition_mistyped_definition_and_untraceable_external_source(self):
        for original, replacement, error in [
            ("| VAL-01 | 仅授权用户可看 |", "| VAL-01 | 仅授权用户可看 |\n| VAL-01 | 都可看 |", "重复定义 VAL-01"),
            ("| EX-01 | 员工账户错误目录 v2 §3 |", "| BR-01 | 规则 v2 |", "重复定义 BR-01"),
            ("| FLD-01 | 可用额度 |", "| EX-01 | 可用额度 |", "与字段编号的类型 FLD 不符"),
            ("员工账户错误目录 v2 §3", "TBD 产品负责人", "EX-01 须填写来源及版本"),
        ]:
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                self.verify(CARD.replace(original, replacement))


if __name__ == "__main__":
    unittest.main()
