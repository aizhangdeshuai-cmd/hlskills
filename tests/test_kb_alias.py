import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


CLI = Path(__file__).resolve().parents[1] / 'hlkb/kb.py'
GLOSSARY = '| 标准名称 | 别名 | 代码 |\n|---|---|---|\n| 退款冲正 | 回冲 | REVERSE_PAY |\n'


class KnowledgeAliases(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.cache = self.root / 'cache'
        self.write('knowledge/glossary.md', GLOSSARY)

    def write(self, relative, body):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding='utf-8')

    def search(self, query, *args, code=0, command=None):
        result = subprocess.run([sys.executable, *(command or [CLI]), '--root', self.root,
                                 'search', query, '--limit', '1', *args],
                                env={**os.environ, 'XDG_CACHE_HOME': str(self.cache)},
                                capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, code, result.stderr + result.stdout)
        self.assertLessEqual(len(result.stdout), 1100)
        return result.stdout

    def test_alias_and_other_terms_find_original_citation(self):
        self.write('knowledge/receipts.md', '# v4 支付\n' + '前' * 300 + 'REVERSE_PAY 超时应查流水。\n')
        self.write('knowledge/doc/v1/prd.md', '# v1 支付\n回冲 超时后人工处理。\n')
        for query in ('回冲', '回冲 超时', '退款冲正 超时', 'v4 回冲 超时'):
            with self.subTest(query=query):
                result = self.search(query)
                self.assertIn('knowledge/receipts.md:2', result)
                self.assertIn('REVERSE_PAY 超时应查流水', result)
        for query in ('v1 回冲 超时', '回冲 未知条件', '回 超时'):
            self.search(query, code=1)
        self.write('knowledge/glossary.md', '# 术语（现行）\n' + GLOSSARY)
        self.write('knowledge/direct.md', '回冲 超时以原词规则为准。\n')
        self.assertIn('原词规则为准', self.search('回冲'))
        self.assertIn('原词规则为准', self.search('回冲 超时'))

    def test_old_table_without_outer_pipes_accepts_reordered_columns(self):
        self.write('knowledge/glossary.md', '别名 | 代码 | 标准名称\n--- | --- | ---\n余假 | LEAVE_DAYS | 年假余额\n')
        self.write('knowledge/rules.md', 'LEAVE_DAYS 结转受限。\n')
        self.assertIn('knowledge/rules.md:1', self.search('余假 结转'))

    def test_complete_alias_rule_beats_scattered_literals_then_yields_to_complete_literal(self):
        self.write('knowledge/scattered.md', '# v4 支付\n## 人工渠道\n回冲需登记。\n## 网关\n超时应重连。\n')
        self.write('knowledge/table.md', '# v4 支付\n| 操作 | 处理 |\n|---|---|\n'
                   '| 回冲 | 核实金额 |\n| 登录 | 超时需重试 |\n')
        self.write('knowledge/v4/receipts.md', '# 商户\n## 流水\nREVERSE_PAY 超时按原操作号核对。\n')
        query = 'v4 回冲 超时'
        hit = self.search(query)
        self.assertIn('knowledge/v4/receipts.md:3', hit)
        self.assertNotIn('部分命中', hit)
        self.write('knowledge/v4/direct.md', '# 回冲\n## 流水\n超时需先检查交易。\n')
        self.assertIn('knowledge/v4/direct.md:3', self.search(query))
        self.search('v40 回冲 超时', code=1)

    def test_scattered_records_are_labeled_even_when_only_alias_matches(self):
        self.write('knowledge/wrong-version.md', '# v10 支付\nREVERSE_PAY 超时重试。\n')
        for term in ('回冲', 'REVERSE_PAY'):
            with self.subTest(term=term):
                self.write('knowledge/table.md', '# v1 支付\n| 操作 | 处理 |\n|---|---|\n'
                           f'| {term} | 核实金额 |\n| 登录 | 超时重试 |\n')
                hit = self.search('v1 回冲 超时')
                self.assertIn('knowledge/table.md:', hit)
                self.assertIn('[部分命中]', hit)
                self.assertFalse('核实金额' in hit and '超时重试' in hit)

    def test_filename_alone_points_to_file_and_defers_to_rule_in_body(self):
        self.write('knowledge/回冲.md', '参见交易处理说明。\n')
        hit = self.search('回冲')
        self.assertIn('knowledge/回冲.md:1 [仅路径命中]', hit)
        self.write('knowledge/rules.md', 'REVERSE_PAY 应记录原操作号。\n')
        self.assertIn('knowledge/rules.md:1', self.search('回冲'))

    def test_template_aliases_join_code_names_across_tables_in_both_directions(self):
        self.write('knowledge/glossary.md', (CLI.parent / 'templates/glossary.md').read_text())
        self.write('knowledge/people.md', '退休判定使用 blacklist，见第 2 条。\n')
        for term in ('block list', '封禁列表', '黑名单', 'BlacklistService.java'):
            self.assertIn('knowledge/people.md:1', self.search(term + ' 退休'))
        self.write('knowledge/people.md', '退休前需核对黑名单。\n')
        self.assertIn('退休前需核对黑名单', self.search('blacklist 退休'))
        self.search('block 退休', code=1)

    def test_multiword_name_must_occur_as_a_phrase_to_win_literal_precedence(self):
        self.write('knowledge/glossary.md', (CLI.parent / 'templates/glossary.md').read_text())
        self.write('knowledge/literal.md', '退休时 block 有效，list 无效。\n')
        self.write('knowledge/people.md', '退休判定使用 blacklist。\n')
        self.assertIn('knowledge/people.md:1', self.search('block list 退休'))
        self.write('knowledge/literal.md', '退休时先核对 block list。\n')
        self.assertIn('knowledge/literal.md:1', self.search('block list 退休'))

    def test_multiple_concepts_stay_required_and_ambiguous_alias_is_literal(self):
        self.write('knowledge/glossary.md', GLOSSARY + '| 正向扣款 | 回冲、扣费 | DEBIT |\n')
        self.write('knowledge/reverse.md', 'REVERSE_PAY 查流水。\n')
        self.write('knowledge/debit.md', 'DEBIT 查流水。\n')
        self.search('回冲 流水', code=1)
        self.search('扣费 退款冲正 流水', code=1)
        self.write('knowledge/both.md', 'DEBIT 转 REVERSE_PAY 时需核对流水。\n')
        self.assertIn('knowledge/both.md:1', self.search('扣费 退款冲正 流水'))

    def test_refresh_and_memory_plain_index_use_only_current_visible_dictionary(self):
        self.write('knowledge/rules.md', 'REVERSE_PAY 超时要核实。\n')
        self.assertIn('核实', self.search('回冲 超时'))
        self.write('knowledge/glossary.md', '```md\n' + GLOSSARY + '```\n<!--\n' + GLOSSARY + '-->\n')
        self.search('回冲 超时', code=1)
        self.cache = self.root / 'blocked'
        self.cache.touch()
        self.write('knowledge/glossary.md', GLOSSARY)
        driver = 'import sys; sys.path.insert(0, sys.argv.pop(1)); import kb; kb.trigram_supported = lambda: False; sys.exit(kb.main())'
        self.assertIn('核实', self.search('回冲 超时', command=['-B', '-c', driver, str(CLI.parent)]))

    def test_handoff_snapshot_does_not_use_current_aliases(self):
        self.write('knowledge/prd.md', '[当前交接包](doc/v2/prd.md)\n')
        self.write('knowledge/doc/v2/prd.md', 'REVERSE_PAY 超时需记录原操作。\n')
        for args in (('--handoff',), ('--handoff', 'knowledge/doc/v2')):
            self.search('回冲 超时', *args, code=1)
            self.assertIn('原操作', self.search('REVERSE_PAY 超时', *args))


if __name__ == '__main__':
    unittest.main()
