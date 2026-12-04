import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


CLI = Path(__file__).resolve().parents[1] / 'hlkb' / 'kb.py'


class SourceChecks(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / 'project with spaces'
        (self.root / 'knowledge').mkdir(parents=True)

    def put(self, name, body):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding='utf-8')
        return path

    def audit(self, *args, code=0):
        result = subprocess.run([sys.executable, CLI, '--root', self.root, 'check-sources', *args],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, code, result.stderr + result.stdout)
        return result.stderr if code == 2 else result.stdout

    def git(self, *args):
        return subprocess.check_output(['git', '-C', self.root, '-c', 'user.email=test@example.org',
                                        '-c', 'user.name=Test', *args], text=True).strip()

    def test_check_locates_each_broken_reference_and_ignores_snapshots_and_examples(self):
        self.put('contracts/refund.yaml', 'rules:\n  retries: 0')
        self.put('src/定义 甲.py', 'return_value = 0\n')
        article = self.put('knowledge/api/refund.md',
                           '# 退款\n来源 contracts/refund.yaml L2。\n来源 contracts/refund.yaml L3。\n'
                           '[定义](../../src/定义%20甲.py#L1-L2)\n`tests/test_refund.py:1`\n'
                           '复核 `contracts/refund.yaml#L2-L1` 与 `contracts/refund.yaml` L0。\n'
                           '````md\n```\n[示例](missing-fence.md)\n````\n'
                           '<!--\n来源 ignore/comment.py L23\n-->\n'
                           '来源 https://example.org/ignore/remote.py#L1。 [规范](https://example.org/remote.md)\n'
                           '运行 `python ignore/example.py:8`。\n[定义](<../../src/定义 甲.py#L1>)\n'
                           '    来源 ignore/indented.py L77\n来源 `README.md`\n')
        self.put('knowledge/doc/v3/prd.md', '来源 ignore/history.py\n')
        self.put('knowledge/.scratch/draft.md', '来源 ignore/draft.py\n')
        hits = self.audit(code=1)
        for expected in ('refund.md:3 contracts/refund.yaml L3', 'refund.md:4 ../../src/定义%20甲.py#L1-L2',
                         'refund.md:5 tests/test_refund.py:1', 'contracts/refund.yaml#L2-L1',
                         'contracts/refund.yaml L0', '来源共 2 行', '来源共 1 行', 'README.md — 来源不存在', '6 处'):
            self.assertIn(expected, hits)
        self.assertNotIn('ignore/', hits)
        self.assertNotIn('missing-fence', hits)
        self.assertNotIn('refund.md:2 ', hits)
        article.write_text('来源 contracts/refund.yaml L1-L2\n', encoding='utf-8')
        self.assertIn('未比较', self.audit())

    def test_external_symlink_and_dotdot_references_are_reported_without_reading_them(self):
        secret = self.root.parent / 'private.py'
        secret.write_text('private value\n', encoding='utf-8')
        (self.root / 'link.py').symlink_to(secret)
        self.put('knowledge/api.md', '[源文件](../link.py#L90)\n[源文件](../../private.py#L90)')
        result = self.audit(code=1)
        self.assertEqual(result.count('指向项目外'), 2)
        self.assertNotIn('private value', result)
        self.assertNotIn('来源共', result)

    def test_committed_rename_clean_and_dirty_changes_only_report_citing_articles(self):
        self.git('init', '-q')
        self.put('knowledge/refund.md', '\n'.join(f'来源 src/{name}.py L1'
                 for name in ['clean', 'edited', 'old', 'staged', 'dirty', 'new']))
        for name in ['clean', 'edited', 'old', 'staged', 'dirty']:
            self.put(f'src/{name}.py', 'old_value = 1\n')
        self.git('add', '.')
        self.git('commit', '-qm', 'baseline')
        baseline = self.git('rev-parse', 'HEAD')
        self.put('src/edited.py', 'new_value = True\n')
        self.git('mv', 'src/old.py', 'src/renamed.py')
        self.git('commit', '-qam', 'updated contract and renamed source')
        self.assertEqual(self.git('status', '--porcelain'), '')
        clean_tree = self.audit('--since', baseline, code=1)
        self.assertIn('refund.md:2 src/edited.py L1 — 基线之后已提交修改', clean_tree)
        self.assertIn('改名为 src/renamed.py', clean_tree)
        self.put('src/staged.py', 'staged = True\n')
        self.git('add', 'src/staged.py')
        self.put('src/dirty.py', 'dirty = True\n')
        self.put('src/new.py', 'new = True\n')
        before = self.git('status', '--porcelain')
        project_files = {p.relative_to(self.root) for p in self.root.rglob('*')}
        result = self.audit('--since', baseline, code=1)
        self.assertIn('src/staged.py L1 — 来源有已暂存修改', result)
        self.assertIn('src/dirty.py L1 — 来源有未暂存修改', result)
        self.assertIn('src/new.py L1 — 来源尚未被 Git 跟踪', result)
        self.assertNotIn('src/clean.py', result)
        self.assertEqual(self.git('status', '--porcelain'), before)
        self.assertEqual({p.relative_to(self.root) for p in self.root.rglob('*')}, project_files)
        self.put('knowledge/refund.md', '来源 src/clean.py L1\n')
        self.assertIn('0 处', self.audit('--since', baseline))

    def test_section_qualified_prd_citations_survive_template_updates(self):
        self.git('init', '-q')
        self.put('knowledge/doc/v3/prd.md', '# 规则\n')
        self.put('knowledge/db/blacklist.md',
                 '旧条目 `knowledge/doc/v3/prd.md §12 BL-12`\n'
                 '新条目 `knowledge/doc/v3/prd.md` §12 BL-12\n'
                 '旧枚举条目 `knowledge/doc/v3/prd.md §1 BL-1 / §1.12 BL-12`\n'
                 '按标题引用 `knowledge/doc/v3/prd.md §状态枚举扩展历史`\n')
        self.git('add', '.')
        self.git('commit', '-qm', 'verified PRD')
        self.assertIn('0 处', self.audit('--since', 'HEAD'))
        self.put('knowledge/doc/v3/prd.md', '# 更新规则\n')
        result = self.audit('--since', 'HEAD', code=1)
        self.assertIn('blacklist.md:1 knowledge/doc/v3/prd.md §12 BL-12 — 来源有未暂存修改', result)
        self.assertIn('blacklist.md:2 knowledge/doc/v3/prd.md — 来源有未暂存修改', result)
        (self.root / 'knowledge/doc/v3/prd.md').unlink()
        missing = self.audit(code=1)
        self.assertIn('blacklist.md:3 knowledge/doc/v3/prd.md §1 BL-1 / §1.12 BL-12 — 来源不存在', missing)
        self.assertIn('blacklist.md:4 knowledge/doc/v3/prd.md §状态枚举扩展历史 — 来源不存在', missing)
        self.assertIn('4 处', missing)

    def test_named_evidence_uses_manifest_line_symbol_and_project_baseline(self):
        self.git('init', '-q')
        self.put('knowledge/hllegacy-sources.json', '{"client":"bundled client"}')
        self.put('bundled client/src/x.ts', 'function submit() {}\n')
        self.put('knowledge/api.md',
                 '| 提交申请 | client//src/x.ts:1#submit |\n'
                 '证据 `client//src/x.ts:1#submit；client//src/x.ts:1`\n')
        self.git('add', '.')
        self.git('commit', '-qm', 'verified API')
        self.assertIn('0 处', self.audit('--since', 'HEAD'))
        self.put('mirror/src/x.ts', 'function submit() {}\n')
        self.git('add', 'mirror/src/x.ts')
        self.git('commit', '-qm', 'register mirror')
        # Both copies are already tracked and unchanged. Changing only the binding still affects the cited rule.
        self.put('knowledge/hllegacy-sources.json', '{"client":"mirror"}')
        self.assertIn('证据根清单已修改', self.audit('--since', 'HEAD', code=1))
        self.put('knowledge/hllegacy-sources.json', '{"client":"bundled client"}')
        self.put('bundled client/src/x.ts', 'function submit(id) {}\n')
        self.assertIn('3 处', self.audit('--since', 'HEAD', code=1))
        self.put('bundled client/src/x.ts', 'function submitDraft() {}\n')
        result = self.audit(code=1)
        self.assertIn('api.md:1 client//src/x.ts:1#submit', result)
        self.assertIn('符号与证据行不符', result)
        self.assertIn('2 处', result)
        (self.root / 'bundled client/src/x.ts').unlink()
        self.assertIn('3 处', self.audit(code=1))
        self.put('knowledge/api.md', '来源:client//src/x.ts:1#submit\n证据client//src/x.ts:1\n')
        self.assertIn('2 处', self.audit(code=1))

    def test_unbound_external_sources_need_a_valid_explicit_root(self):
        external = self.root.parent / 'client'
        external.mkdir()
        (external / 'auth.ts').write_text('const client = 1\n')
        self.put('knowledge/api.md', '证据：`client//auth.ts:1#client`\n')
        self.assertIn('证据根未在', self.audit(code=1))
        manifest = self.put('knowledge/hllegacy-sources.json', json.dumps({'client': str(external)}))
        self.assertIn('外仓用 --source', self.audit(code=2))
        manifest.write_text('{"client":"missing"}')
        missing = self.audit(code=1)
        self.assertIn('api.md:1 client//auth.ts:1#client', missing)
        self.assertIn('目录不存在', missing)
        source = f'client={external}'
        self.assertIn('0 处', self.audit('--source', source))
        self.git('init', '-q')
        self.git('add', '.')
        self.git('commit', '-qm', 'project evidence')
        self.assertIn('未覆盖此外仓', self.audit('--since', 'HEAD', '--source', source, code=1))
        (external / 'linked.ts').symlink_to(external / 'auth.ts')
        self.put('knowledge/api.md',
                 '证据：client//linked.ts:1\n证据：client//../outside.py:1\n证据：client//.env:1\n')
        result = self.audit('--source', source, code=1)
        self.assertIn('不能含符号链接', result)
        self.assertEqual(result.count('非敏感'), 2)
        self.assertIn('3 处', result)

    def test_structure_only_succeeds_outside_git_and_invalid_baseline_fails_explicitly(self):
        self.put('knowledge/check.md', '[规则](../rule.md#概述)\n')
        self.put('rule.md', '# 概述\n')
        self.assertIn('0 处', self.audit())
        self.assertIn('Git 基线', self.audit('--since', 'HEAD', code=2))
        self.git('init', '-q')
        self.assertIn('Git 基线', self.audit('--since', 'unknown-commit', code=2))

    def test_reference_links_check_active_uses_at_their_lines(self):
        self.put('knowledge/hllegacy-sources.json', '{"ui":"knowledge/test/evidence/screens"}')
        target = self.put('src/order list.py', 'orders = []\n')
        self.put('knowledge/api/order.md',
                 '# 登记\n[订单][Code Src] 和 ![结果][shot]\n[code src][]\n[CODE SRC]\n'
                 '`[示例][unused]`\n<!-- [注释][unused] -->\n'
                 '\n## 来源\n[code src]: <../../src/order%20list.py#L1> "来源"\n'
                 '[code src]: bad-second.md\n[shot]: ../../test/evidence/order.png\n'
                 '[unused]: ../unused.py#L44\n')
        output = self.audit(code=1)
        self.assertIn('order.md:2 ../../test/evidence/order.png', output)
        self.assertIn('1 处', output)
        self.put('test/evidence/order.png', 'image fixture')
        self.assertIn('0 处', self.audit())
        target.unlink()
        output = self.audit(code=1)
        for line in (2, 3, 4):
            self.assertIn(f'order.md:{line} ../../src/order%20list.py#L1', output)
        self.assertIn('3 处', output)

    def test_plain_brackets_preserve_source_citations_and_adjacent_inline_links(self):
        self.put('knowledge/order.md', '依据 [src/order.py:21]。\n'
                 '[来源：src/order.py:21]\n[旧][实现](../src/order.py)\n')
        output = self.audit(code=1)
        for line, name in [(1, 'src/order.py:21'), (2, 'src/order.py:21'), (3, '../src/order.py')]:
            self.assertIn(f'order.md:{line} {name}', output)
        self.assertIn('3 处', output)

    def test_split_reference_definitions_and_footnote_prose(self):
        self.put('knowledge/order.md', '实施规则 [实现][order]，附注[^1]。\n\n'
                 '[order]:\n  ../src/order.py#L2\n[unused]:\n  ../src/unused.py#L90\n'
                 '[^1]: 用户可撤回。来源 src/footnote.py:1。\n')
        output = self.audit(code=1)
        self.assertIn('order.md:1 ../src/order.py#L2', output)
        self.assertIn('order.md:7 src/footnote.py:1', output)
        self.assertIn('2 处', output)


if __name__ == '__main__':
    unittest.main()
