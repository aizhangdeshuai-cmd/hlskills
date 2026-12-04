from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


TOOL = Path(__file__).resolve().parents[1] / 'hllegacy' / 'verify_handbook.py'


def handbook(rows=8):
    actions = [
        ('订单从哪里读起', '先读 src/orders.py#load_order'),
        ('如何复用查询', '沿用 list_orders 以保留排序'),
        ('订单响应在哪里组装', '调用 render_order 返回现有字段'),
        ('如何保护旧订单', '保留缺少状态字段时的默认值'),
        ('哪些模块需要同步', '更新订单查询与详情模板'),
        ('禁止修改什么', '保留历史订单编号'),
        ('如何运行验证', '仓根运行 `python -m unittest tests.test_orders`'),
        ('预期看到什么', '样例旧订单仍返回 200 和原编号'),
        ('谁负责批准红线', '由订单模块负责人签批'),
        ('从哪里找失败日志', '查测试运行的订单标识'),
        ('何时需要迁移', '添加索引时由迁移脚本执行'),
    ]
    answers = '\n'.join(f'| {question} | {answer} |' for question, answer in actions[:rows])
    return f"""## 接手手册

### 30 秒速查
| 问题 | 入口 |
| --- | --- |
{answers}

### 规范冲突处理
按订单模块的现行约束判断新增行为。

### 配方 A
1. 从订单入口读到查询。
2. 校验排序后的行。

### 一句话原则
以项目入口和数据断言复核订单。
"""


def layer(prefix):
    rows = '\n'.join(f'| {prefix}{i} | ✅ | src/orders.py:{i} |' for i in range(1, 13))
    return f"""## 项目分层规则

### 禁止事项
禁止遗漏既有数据源的读取开关。

### 覆盖自检
| 编号 | 状态 | 证据 |
| --- | --- | --- |
{rows}
"""


class HandbookGate(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.path = self.root / 'knowledge' / 'README.md'
        self.path.parent.mkdir()
        self.article = 'knowledge/README.md'

    def check(self, kind, body, expected=0, target=None, sources=()):
        self.path.write_text(body, encoding='utf-8')
        proc = subprocess.run([sys.executable, '-B', str(TOOL), '--root', str(self.root),
                               kind, target or self.article,
                               *(arg for name in sources for arg in ('--source', name))],
                              capture_output=True, text=True)
        self.assertEqual(proc.returncode, expected, proc.stdout + proc.stderr)
        self.assertEqual(self.path.read_text(), body)
        return proc.stderr or proc.stdout

    def test_multiple_sections_and_physical_scope(self):
        text = '# 知识库\n' + handbook() + layer('D') + '## 其他知识\n' + '正文\n' * 801
        self.check('decision', text, target=self.article+'#接手手册')
        self.check('data', text, target=self.article+'#项目分层规则')
        self.assertIn('超过 800 行', self.check('decision', text, 1))
        self.assertIn('超过 200 行', self.check('data', layer('D') + '\n' * 201, 1))

    def test_speed_table_quality_and_position(self):
        for rows in (7, 11):
            self.assertIn('8–10', self.check('decision', handbook(rows), 1))
        self.check('decision', handbook(10))
        self.check('decision', handbook().replace('| 如何保护旧订单 |', '| |'), 1)
        self.assertIn('首个主题', self.check('decision', handbook().replace(
            '### 30 秒速查', '### 决策\n\n### 30 秒速查'), 1))

    def test_decision_sections_and_examples(self):
        for label in ('规范冲突处理', '配方 A', '一句话原则'):
            self.check('decision', handbook().replace('### ' + label, '### 其他主题'), 1)
        self.check('decision', handbook().replace('1. ', '- ').replace('2. ', '- '), 1)
        self.check('decision', handbook().replace('### 规范冲突处理', '**规范冲突处理。**'))
        self.check('decision', handbook().replace('### 一句话原则', '```md\n### 一句话原则\n```'), 1)

    def test_layer_ids_negative_entries_and_empty_evidence(self):
        for kind, prefix in [('data', 'D'), ('remote', 'F')]:
            good = layer(prefix)
            self.check(kind, good)
            for bad in (good.replace(f'{prefix}7 | ✅', f'{prefix}7 | ❌'),
                        good.replace(f'{prefix}8 | ✅', f'{prefix}9 | ✅'),
                        good.replace('src/orders.py:1 |', ' |'),
                        good.replace('src/orders.py:1 |', '待填 |'),
                        good + '\n❌ 数：1'):
                self.check(kind, bad, 1)
            self.check(kind, good + '\n❌ 数：0')

    def test_compact_native_layer_needs_numbered_sections_with_anchors(self):
        ids = ' '.join(f'D{i} ✅' for i in range(1, 13))
        doc = '# 规范\n## 实际做法（D1–D12）\n读取 `get_store`。\n## 禁止事项\n禁止跳过事务。\n## 覆盖自检\n' + ids
        self.check('data', doc)
        self.check('data', doc.replace('读取 `get_store`。', '待填'), 1)
        self.check('data', doc.replace('D1–D12', 'D1–D11'), 1)

    def test_standard_checks_bounds_and_required_final_sections(self):
        good = '## 禁止事项\n禁止在视图中另建连接。\n## 覆盖自检\n已回读 3 个请求入口。'
        self.check('standard', good)
        self.check('standard', good.replace('禁止事项', '方法'), 1)
        self.check('standard', good.replace('已回读 3 个请求入口。', ''), 1)
        self.check('standard', good + '\n❌ 异常路径未核', 1)

    def test_integration_maps_each_source_section_to_real_destination(self):
        rules = self.root / 'knowledge' / 'rules.md'
        rules.write_text('# 项目规则\n## 存储\n### 一、入口\n### 二、错误\n## 接口\n### 一、入口\n')
        sources = ['knowledge/rules.md#存储', 'knowledge/rules.md#接口']
        doc = """# 知识库
## 文件交换
### 一、概述
上传入口接受 SQLite 文件和行数据。
### 十一、返回
下载响应携带附件名及字节长度。
### 十二、来源映射
| knowledge/rules.md#存储 二级标题 | 本篇位置 |
| --- | --- |
| 一、入口 | 一、十一 |
| 二、错误 | 十一、返回 |

| knowledge/rules.md#接口 二级标题 | 本篇位置 |
| --- | --- |
| 一、入口 | 一、概述；十一、返回 |
## 外部章节
"""
        target = self.article + '#文件交换'
        output = self.check('integration', doc, target=target, sources=sources)
        self.assertIn('2/2', output)
        self.assertIn('1/1', output)
        for bad, error in [(doc.replace('| 二、错误 | 十一、返回 |', ''), '漏映射'),
                           (doc.replace('| 一、十一 |', '| 一、三 |'), '落点'),
                           (doc.replace('| 一、十一 |', '| 外部章节 |'), '落点'),
                           (doc.replace('| 二、错误 |', '| 一、入口 |'), '重复'),
                           (doc.replace('| 一、十一 |', '| 一、一 |'), '重复'),
                           (doc.replace('### 十一、返回', '### 十一、结果\n### 十一、返回'), '歧义')]:
            self.assertIn(error, self.check('integration', bad, 1, target, sources))
        self.check('integration', doc, 2, target)
        self.check('integration', doc, 1, target, sources[:1])

    def test_search_scope_and_duplicate_headers(self):
        doc = handbook()
        self.check('decision', doc + doc, 2, self.article+'#接手手册')
        self.check('decision', doc, 2, 'README.md')
        self.check('decision', doc, 2, 'knowledge/doc/v1/README.md')
        manual = self.root / 'knowledge/doc/操作手册.md'
        manual.parent.mkdir()
        manual.write_text(doc)
        self.check('decision', doc, target='knowledge/doc/操作手册.md')
        raw = self.root / 'knowledge/test/evidence/手册.md'
        raw.parent.mkdir(parents=True)
        raw.write_text(doc)
        self.check('decision', doc, 2, 'knowledge/test/evidence/手册.md')
        symlink = self.root / 'knowledge' / 'link.md'
        symlink.symlink_to(self.path)
        self.check('decision', doc, 2, 'knowledge/link.md')
