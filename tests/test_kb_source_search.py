import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


CLI = Path(__file__).resolve().parents[1] / 'hlkb' / 'kb.py'


class SearchSourceWarnings(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root / 'knowledge').mkdir()
        self.article = self.root / 'knowledge' / 'leave.md'
        (self.root / 'src').mkdir()
        self.source = self.root / 'src' / 'leave.py'
        self.source.write_text('def carry_forward():\n    return 5\n')

    def search(self, phrase):
        return subprocess.check_output(
            [sys.executable, '-B', str(CLI), '--root', str(self.root), 'search', phrase, '--limit', '1'],
            text=True, env={**os.environ, 'XDG_CACHE_HOME': str(self.root / 'cache')})

    def test_source_moves_or_shrinks_without_an_edit_to_the_indexed_article(self):
        self.article.write_text('# 年假余额（现行）\n结转上限为 5 天。\n依据 [结转实现](../src/leave.py#L2)。\n')
        self.assertNotIn('来源待复核', self.search('结转上限'))
        self.source.write_text('def carry_forward(): return 5\n')
        self.assertIn('行号越界', self.search('结转上限'))
        self.source.rename(self.root / 'src' / 'ledger.py')
        result = self.search('结转上限')
        self.assertIn('[来源待复核 L3', result)
        self.assertIn('5 天', result)
        self.assertLessEqual(len(result), 1100)

    def test_named_sources_warn_on_missing_root_symbol_or_target_without_reindexing(self):
        self.article.write_text('# 年假\n结转上限为 5 天，依据 client//leave.py:1#carry_forward。\n')
        self.assertIn('证据根未在', self.search('结转上限'))
        manifest = self.root / 'knowledge' / 'hllegacy-sources.json'
        manifest.write_text('{"client":"src"}')
        self.assertNotIn('来源待复核', self.search('结转上限'))
        self.source.write_text('def carry_forward_v2(): pass\n')
        self.assertIn('符号与证据行不符', self.search('结转上限'))
        self.source.unlink()
        self.assertIn('来源不存在', self.search('结转上限'))
        manifest.write_text('{"client":"../external"}')
        self.assertIn('外仓用 --source', self.search('结转上限'))

    def test_unrelated_table_record_and_sibling_section_keep_their_own_evidence(self):
        self.article.write_text(
            '# 假种\n| 代码 | 依据 |\n|---|---|\n'
            '| ANNUAL | [年假](../src/leave.py) |\n| SICK | [病假](../src/sick.py) |\n'
            '## 人工调整\nMANUAL_ADJ 单独批准。\n')
        self.assertNotIn('来源待复核', self.search('ANNUAL'))
        self.assertIn('来源待复核', self.search('SICK'))
        self.assertNotIn('来源待复核', self.search('MANUAL_ADJ'))

    def test_reference_definitions_in_another_section_warn_only_for_the_citing_row(self):
        self.article.write_text(
            '# 假种\n| 代码 | 实现 |\n|---|---|\n'
            '| ANNUAL | [实现][annual-src] |\n| SICK | [sick-src][] |\n'
            '## 引用清单\n[annual-src]: ../src/leave.py#L2\n[sick-src]: ../src/sick.py#L1\n')
        self.assertNotIn('来源待复核', self.search('ANNUAL'))
        self.assertIn('来源待复核 L5', self.search('SICK'))
        self.source.unlink()
        self.assertIn('来源待复核 L4', self.search('ANNUAL'))
