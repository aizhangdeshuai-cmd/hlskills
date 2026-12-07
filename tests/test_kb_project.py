import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


REPO = Path(__file__).resolve().parents[1]
CLI = REPO / 'hlkb/kb.py'
RULES = REPO / 'hlkb/templates/agent-rules.md'
EXAMPLES = Path('examples/agent-rule-examples.md')


class ProjectStartup(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.project = self.work / '项目 with spaces'
        self.project.mkdir()
        self.agents = self.project / 'AGENTS.md'
        self.knowledge = self.project / 'knowledge'
        self.index = self.knowledge / 'README.md'
        self.tool_home = self.work / 'tool-config'
        self.env = {**os.environ, 'CODEX_HOME': str(self.tool_home)}

    def cli(self, *args):
        return subprocess.run([sys.executable, '-B', CLI, *args], cwd=self.work,
                              env=self.env, text=True, capture_output=True, timeout=10)

    def rule_lines(self):
        lines = [line for line in RULES.read_text().splitlines() if re.match(r'^\d+\. ', line)]
        self.assertEqual(len(lines), 12)
        return lines

    def tool_file(self, text, name='AGENTS.md'):
        self.tool_home.mkdir(exist_ok=True)
        file = self.tool_home / name
        file.write_text(text)
        return file

    def rules_report(self, *args):
        result = self.cli('--root', self.project, 'check-project', *args)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return json.loads(result.stdout)['agents']['rules']

    def status(self, agents, knowledge):
        result = self.cli('--root', self.project, 'check-project')
        if 'blocked' not in (agents, knowledge):
            self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(result.stdout.strip(), result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report['agents']['status'], agents)
        self.assertEqual(report['knowledge']['status'], knowledge)
        self.assertEqual(report['agents']['path'], 'AGENTS.md')
        path = Path(report['knowledge']['path'])
        self.assertEqual(path.parts[0], 'knowledge')
        self.assertNotIn('..', path.parts)
        if knowledge == 'present':
            self.assertTrue((self.project / path).exists(), path)

    def init(self, *items, success=True):
        args = [arg for item in items for arg in ('--add', item)]
        result = self.cli('--root', self.project, 'init-project', *args)
        self.assertEqual(result.returncode == 0, success, result.stderr + result.stdout)

    def test_check_only_and_init_without_selection_leave_blank_project_untouched(self):
        self.status('missing', 'missing')
        self.assertEqual(list(self.project.iterdir()), [])
        self.init(success=False)
        self.assertEqual(list(self.project.iterdir()), [])

    def test_explicit_root_is_required_and_missing_directory_is_never_created(self):
        for command in (['check-project'], ['init-project', '--add', 'agents']):
            for root in ([], ['--root', ''], ['--root', self.work / 'absent']):
                with self.subTest(command=command, root=root):
                    result = self.cli(*root, *command)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertEqual(list(self.work.iterdir()), [self.project])

    def test_approved_agents_only_does_not_initialize_knowledge(self):
        self.init('agents')
        self.status('present', 'missing')
        self.assertTrue(self.agents.read_text().strip())
        self.assertFalse(self.knowledge.exists())

    def test_generated_agents_include_workflow_routing_with_or_without_global_rules(self):
        workflow = CLI.parent / "templates/agent-workflows.md"
        for inherited in (False, True):
            with self.subTest(inherited=inherited):
                if self.agents.exists():
                    self.agents.unlink()
                if inherited:
                    self.tool_file(RULES.read_text())
                self.init("agents")
                text = self.agents.read_text()
                for name in ("hlpm", "hldev", "hlbug", "hltest", "hlreview", "hlkb"):
                    self.assertIn("`" + name + "`", text)
                self.assertIn("先加载对应技能", text)
                self.assertIn(workflow.read_text().strip(), text)
                original = self.agents.read_bytes()
                self.init("agents")
                self.assertEqual(self.agents.read_bytes(), original)

    def test_blank_agents_get_workflow_but_check_and_knowledge_only_do_not_write_it(self):
        self.agents.write_text(" ")
        self.status("empty", "missing")
        self.init("knowledge")
        self.assertEqual(self.agents.read_text(), " ")
        self.init("agents")
        self.assertIn("`hlpm`", self.agents.read_text())

    def test_workflow_template_is_referenced_by_manual_constraint_template(self):
        template = (CLI.parent / "templates/claude-md.template.md").read_text()
        self.assertIn("(agent-workflows.md)", template)

    def test_approved_knowledge_only_does_not_create_rules(self):
        self.init('knowledge')
        self.status('missing', 'present')
        self.assertTrue(self.index.read_text().strip())
        self.assertFalse(self.agents.exists())

    def test_blank_existing_files_are_filled_only_after_their_own_approval(self):
        self.agents.write_bytes(b' \r\n')
        self.knowledge.mkdir()
        self.index.touch()
        self.status('empty', 'empty')
        self.assertEqual(self.agents.read_bytes(), b' \r\n')
        self.assertEqual(self.index.read_bytes(), b'')
        self.init('knowledge')
        self.assertEqual(self.agents.read_bytes(), b' \r\n')
        self.assertTrue(self.index.read_text().strip())
        self.init('agents')
        self.assertTrue(self.agents.read_text().strip())
        self.status('present', 'present')

    def test_existing_knowledge_without_index_and_custom_rules_are_preserved(self):
        self.tool_file(RULES.read_text())
        self.agents.write_bytes('请用中文回答。\r\n'.encode())
        note = self.knowledge / 'api' / '退款.md'
        note.parent.mkdir(parents=True)
        note.write_text('退款失败时保留原流水。\n')
        self.status('present', 'present')
        self.init('agents', 'knowledge')
        self.assertEqual(self.agents.read_bytes(), '请用中文回答。\r\n'.encode())
        self.assertEqual(note.read_text(), '退款失败时保留原流水。\n')
        self.assertIn('[api/README.md](api/README.md)', self.index.read_text())

    def test_new_layout_survives_a_clone_and_excludes_only_local_evidence(self):
        subprocess.run(['git', 'init', '-q', self.project], check=True)
        self.knowledge.mkdir()
        ignore = self.knowledge / '.gitignore'
        ignore.write_bytes(b'old-cache/\r\n')
        self.init('knowledge')
        self.assertEqual(ignore.read_bytes(), b'old-cache/\r\n/test/evidence/\r\n')
        expected = {'doc', 'standards', 'design', 'architecture', 'security', 'pitfalls', 'test',
                    'api', 'db', 'enums', 'adr', 'state-machines', 'error-codes', 'events',
                    'integrations', 'ops', 'releases'}
        self.assertEqual({p.name for p in self.knowledge.iterdir() if p.is_dir()}, expected)
        for name in ('doc/prd.md', 'doc/user/README.md', 'glossary.md', 'test/README.md',
                     'test/standards/README.md', 'test/cases/README.md', 'test/reports/README.md'):
            self.assertTrue((self.knowledge / name).is_file(), name)
        self.assertFalse(any((self.knowledge / 'doc').glob('v*')))
        for name in ('负责人', '现行版本'):
            self.assertIn(name, self.index.read_text())
        for link in re.findall(r'\]\(([^)]+)\)', self.index.read_text()):
            self.assertTrue((self.knowledge / link).exists(), link)
        raw = self.knowledge / 'test/evidence/capture.png'
        raw.write_bytes(b'local evidence')
        subprocess.run(['git', '-C', self.project, 'add', 'knowledge'], check=True)
        tracked = subprocess.check_output(['git', '-C', self.project, 'ls-files'], text=True).splitlines()
        self.assertIn('knowledge/test/reports/README.md', tracked)
        self.assertNotIn('knowledge/test/evidence/capture.png', tracked)
        self.assertFalse((self.project / '.gitignore').exists())
        subprocess.run(['git', '-C', self.project, '-c', 'user.name=Test', '-c', 'user.email=t@example.org',
                        'commit', '-qm', 'knowledge'], check=True)
        clone = self.work / 'fresh'
        subprocess.run(['git', 'clone', '-q', self.project, clone], check=True)
        self.assertFalse((clone / 'knowledge/test/evidence/capture.png').exists())
        self.assertEqual({p.name for p in (clone / 'knowledge').iterdir() if p.is_dir()}, expected)
        checked = self.cli('--root', clone, 'check-project', '--no-tool-agents')
        self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
        self.assertEqual(json.loads(checked.stdout)['knowledge']['evidence']['status'], 'ignored')
        self.assertFalse((clone / 'knowledge/test/evidence').exists())
        self.init('knowledge')
        self.assertEqual(ignore.read_bytes().count(b'/test/evidence/'), 1)

    def test_existing_current_package_is_relocated_without_altering_legacy_notes(self):
        doc = self.knowledge / 'doc/v4/prd.md'
        doc.parent.mkdir(parents=True)
        doc.write_text('AC-040 已确认业务规则。\n')
        legacy = self.knowledge / 'prd.md'
        original = '# 需求总表\n旧的版本史。\n[当前交接包](doc/v4/prd.md)\n'
        legacy.write_text(original)
        self.init('knowledge')
        self.assertEqual(legacy.read_text(), original)
        new = self.knowledge / 'doc/prd.md'
        self.assertIn('[当前交接包](v4/prd.md)', new.read_text())
        self.assertIn('[历史需求索引](../prd.md)', new.read_text())
        self.assertIn('已确认业务规则', self.cli('--root', self.project, 'search', 'AC-040', '--handoff').stdout)

    def test_git_checks_effective_evidence_directory_and_lists_exposed_files_without_staging(self):
        subprocess.run(['git', 'init', '-q', self.project], check=True)
        self.knowledge.mkdir()
        self.index.write_text('# 原有知识库\n')
        def audit(command, *args, expected):
            result = self.cli('--root', self.project, command, *args)
            self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
            return json.loads(result.stdout)['knowledge']['evidence']
        before = audit('check-project', expected=2)
        self.assertFalse(before['ignored'])
        self.assertEqual(list(self.knowledge.iterdir()), [self.index])
        raw = self.knowledge / 'test/evidence/本地截图.png'
        raw.parent.mkdir(parents=True)
        raw.write_bytes(b'original')
        override = self.knowledge / 'test/.gitignore'
        rule = '!evidence/\nevidence/*\n!evidence/*.png\n'
        override.write_text(rule)
        for command in [('init-project', '--add', 'knowledge'), ('check-project',)]:
            evidence = audit(*command, expected=2)
            self.assertFalse(evidence['ignored'])
            self.assertEqual(evidence['unignored'], ['knowledge/test/evidence/本地截图.png'])
            self.assertEqual(override.read_text(), rule)
        self.assertEqual(subprocess.check_output(['git', '-C', self.project, 'ls-files']), b'')
        raw.unlink()
        raw.parent.rmdir()
        self.assertFalse(audit('check-project', expected=2)['ignored'])
        override.unlink()
        self.assertEqual(audit('check-project', expected=0)['status'], 'ignored')
        self.assertFalse(raw.parent.exists())

    def test_ignored_official_index_identifies_effective_rule_and_respects_tracked_files(self):
        subprocess.run(['git', 'init', '-q', self.project], check=True)
        ignore = self.project / '.gitignore'
        ignore.write_text('reports/\n')
        name = 'knowledge/test/reports/README.md'
        result = self.cli('--root', self.project, 'init-project', '--add', 'knowledge')
        self.assertEqual(result.returncode, 2)
        self.assertEqual(json.loads(result.stdout)['knowledge']['delivery']['ignored'],
                         [{'path': name, 'rule': '.gitignore:1:reports/'}])
        self.assertEqual(ignore.read_text(), 'reports/\n')
        ignore.write_text('reports/\n!knowledge/test/reports/\n')
        self.status('missing', 'present')
        subprocess.run(['git', '-C', self.project, 'add', name], check=True)
        ignore.write_text('reports/\n')
        self.status('missing', 'present')
        run = self.knowledge / 'test/reports/run-01'
        run.mkdir()
        (run / 'result.md').write_text('# 验收结论\n')
        (run / 'manifest.json').write_text('{}\n')
        (run / '.cache').mkdir()
        (run / '.cache/temp.md').write_text('cache\n')
        (self.knowledge / 'test/evidence/private.md').write_text('local only\n')
        checked = self.cli('--root', self.project, 'check-project')
        self.assertEqual(checked.returncode, 2, checked.stdout + checked.stderr)
        conflicts = json.loads(checked.stdout)['knowledge']['delivery']['ignored']
        self.assertEqual([row['path'] for row in conflicts],
                         ['knowledge/test/reports/run-01/manifest.json', 'knowledge/test/reports/run-01/result.md'])

    def test_ignored_current_package_is_reported_for_both_version_locations_and_index_formats(self):
        subprocess.run(['git', 'init', '-q', self.project], check=True)
        self.init('knowledge')
        canonical = self.knowledge / 'doc/prd.md'
        legacy = self.knowledge / 'prd.md'
        (self.project / '.gitignore').write_text('v*/\n')
        for package in ('knowledge/doc/v2', 'docs/v3'):
            folder = self.project / package
            folder.mkdir(parents=True)
            (folder / 'prd.md').write_text('# 已交付需求')
            (folder / 'acceptance-plan.json').write_text('{}')
            (folder / 'capture.png').write_bytes(b'local only')
            for index in (canonical, legacy):
                if index == legacy:
                    canonical.unlink()
                target = os.path.relpath(folder / 'prd.md', index.parent)
                index.write_text(f'# 需求索引\n[当前交接包]({Path(target).as_posix()})\n')
                result = self.cli('--root', self.project, 'check-project')
                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                conflicts = json.loads(result.stdout)['knowledge']['delivery']['ignored']
                self.assertEqual([row['path'] for row in conflicts],
                                 [f'{package}/acceptance-plan.json', f'{package}/prd.md'])
        current_prd = self.project / 'docs/v3/prd.md'
        current_prd.unlink()
        checked = self.cli('--root', self.project, 'check-project')
        self.assertEqual(checked.returncode, 2)
        conflicts = json.loads(checked.stdout)['knowledge']['delivery']['ignored']
        self.assertIn('docs/v3/prd.md', [row['path'] for row in conflicts])
        current_prd.write_text('# 已交付需求')
        subprocess.run(['git', '-C', self.project, 'add', '-f', 'docs/v3/prd.md',
                        'docs/v3/acceptance-plan.json'], check=True)
        self.status('missing', 'present')

    def test_ignored_prototype_asset_is_required_only_when_listed_in_the_record(self):
        subprocess.run(['git', 'init', '-q', self.project], check=True)
        self.init('knowledge')
        (self.knowledge / 'doc/prd.md').write_text('[当前交接包](v2/prd.md)')
        package = self.knowledge / 'doc/v2'
        design = package / 'design'
        checks = design / 'checks'
        checks.mkdir(parents=True)
        (package / 'prd.md').write_text('# 收据详情')
        (self.project / '.gitignore').write_text('*.svg\n*.png\n')
        for name in ('status.svg', 'unused.svg', 'screenshot-status.png'):
            (design / name).write_bytes(b'asset')
        report = checks / 'TC-01.json'
        report.write_text(json.dumps({'status': 'pass', 'resources': {'status.svg': 'a' * 64}}))
        checked = self.cli('--root', self.project, 'check-project')
        self.assertEqual(checked.returncode, 2, checked.stdout + checked.stderr)
        conflicts = json.loads(checked.stdout)['knowledge']['delivery']['ignored']
        self.assertEqual([row['path'] for row in conflicts], ['knowledge/doc/v2/design/status.svg'])
        (self.project / '.gitignore').write_text('*.svg\n*.png\n!status.svg\n')
        self.status('missing', 'present')

    def test_existing_index_only_adds_missing_live_links_and_preserves_metadata_and_bytes(self):
        self.knowledge.mkdir()
        original = ('\ufeff# 团队知识索引\r\n\r\n| [接口](./api/#模块) | 王莹 | v6 |\r\n'
                    '| [业务术语](<./glossary.md> "现行") | 张工 | v7 |\r\n'
                    '[运行手册][运维入口]\r\n\r\n[运维入口]: ./ops/README.md\r\n'
                    '<!-- [历史草案](design/README.md) -->\r\n'
                    '`[示例链接](db/README.md)`').encode()
        self.index.write_bytes(original)
        self.status('missing', 'present')
        self.assertEqual(self.index.read_bytes(), original)
        self.init('knowledge')
        result = self.index.read_bytes()
        self.assertTrue(result.startswith(original))
        appended = result[len(original):].decode()
        self.assertNotIn('(api/README.md)', appended)
        self.assertNotIn('(glossary.md)', appended)
        self.assertNotIn('(ops/README.md)', appended)
        self.assertIn('[design/README.md](design/README.md)', appended)
        self.assertIn('[db/README.md](db/README.md)', appended)
        self.assertNotIn('\n', appended.replace('\r\n', ''))
        self.init('knowledge')
        self.assertEqual(self.index.read_bytes(), result)

    def test_blank_new_pointer_recovers_existing_legacy_selection(self):
        package = self.project / 'docs/v5/prd.md'
        package.parent.mkdir(parents=True)
        package.write_text('AC-020 独立验证。\n')
        canonical = self.knowledge / 'doc/prd.md'
        canonical.parent.mkdir(parents=True)
        canonical.write_bytes(b' \r\n')
        legacy = self.knowledge / 'prd.md'
        text = '# 需求历史\n[当前交接包](../docs/v5/prd.md)\n'
        legacy.write_text(text)
        self.init('knowledge')
        self.assertIn('[当前交接包](../../docs/v5/prd.md)', canonical.read_text())
        result = self.cli('--root', self.project, 'search', 'AC-020', '--handoff')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('独立验证', result.stdout)
        self.assertEqual(legacy.read_text(), text)
        canonical.write_text('# 本期需求以原评审记录为准。\n')
        self.init('knowledge')
        self.assertEqual(canonical.read_text(), '# 本期需求以原评审记录为准。\n')

    def test_metadata_upgrade_keeps_existing_owner_and_version_and_covers_bare_links(self):
        self.knowledge.mkdir()
        old = ('# 导航\r\n\r\n- [接口](api/)\r\n'
               '- [运维](ops/) 负责人：刘佳，现行版本：v2\r\n'
               '| 负责人 | 分类 | 内容 | 现行版本 |\r\n|---|---|---|---|\r\n'
               '| 事件组 | [事件](events/) | 举例见[安全](security/) | v3 |\r\n\r\n'
               '| 分类 | 负责人 |\r\n|---|---|\r\n| [设计](design/) | 视觉组 |\r\n\r\n'
               '| 分类 | 版本 |\r\n|---|---|\r\n| [数据库][db] | v8 |\r\n\r\n'
               '[db]: db/README.md\r\n')
        self.index.write_bytes(old.encode())
        self.init('knowledge')
        updated = self.index.read_bytes()
        self.assertTrue(updated.startswith(old.encode()))
        added = updated[len(old.encode()):].decode()
        self.assertRegex(added, r'\| api/README\.md \|[^\r\n]+\| 待指定 \| 待确认 \|')
        self.assertRegex(added, r'\| design/README\.md \|[^\r\n]+\| 视觉组 \| 待确认 \|')
        self.assertRegex(added, r'\| db/README\.md \|[^\r\n]+\| 待指定 \| v8 \|')
        self.assertNotIn('ops/README.md', added)
        self.assertNotIn('events/README.md', added)
        self.assertRegex(added, r'\| security/README\.md \|[^\r\n]+\| 待指定 \| 待确认 \|')
        self.init('knowledge')
        self.assertEqual(self.index.read_bytes(), updated)
        self.assertEqual(self.cli('--root', self.project, 'check-sources').returncode, 0)

    def test_existing_tracked_evidence_is_reported_without_changing_the_index(self):
        subprocess.run(['git', 'init', '-q', self.project], check=True)
        raw = self.knowledge / 'test/evidence/raw capture.png'
        raw.parent.mkdir(parents=True)
        raw.write_bytes(b'original raw evidence')
        subprocess.run(['git', '-C', self.project, 'add', raw], check=True)
        result = self.cli('--root', self.project, 'init-project', '--add', 'knowledge')
        self.assertEqual(result.returncode, 2)
        info = json.loads(result.stdout)['knowledge']['evidence']
        self.assertEqual(info['tracked'], ['knowledge/test/evidence/raw capture.png'])
        self.assertTrue(info['ignored'])
        staged = subprocess.check_output(['git', '-C', self.project, 'show', ':knowledge/test/evidence/raw capture.png'])
        self.assertEqual(staged, raw.read_bytes())

    def test_conflicting_subdirectory_cannot_write_into_external_project(self):
        outside = self.work / 'external'
        outside.mkdir()
        self.knowledge.mkdir()
        (self.knowledge / 'test').symlink_to(outside, target_is_directory=True)
        self.init('agents', 'knowledge', success=False)
        self.assertFalse(self.agents.exists())
        self.assertEqual(list(outside.iterdir()), [])
        self.assertFalse(self.index.exists())

    def test_handoff_snapshot_alone_leaves_long_term_knowledge_empty(self):
        archived = self.knowledge / 'doc/v1/prd.md'
        archived.parent.mkdir(parents=True)
        archived.write_text('# 已交接版本\n')
        self.status('missing', 'empty')
        self.assertFalse(self.index.exists())
        self.init('knowledge')
        self.status('missing', 'present')
        self.assertTrue(self.index.read_text().strip())
        self.assertEqual(archived.read_text(), '# 已交接版本\n')

    def test_retry_after_partial_setup_preserves_user_edits(self):
        self.tool_file(RULES.read_text())
        self.init('agents')  # A previous run finished only the rules.
        self.agents.write_text('手工补充的项目规则\n')
        self.init('agents', 'knowledge')
        self.assertEqual(self.agents.read_text(), '手工补充的项目规则\n')
        self.index.write_text('人工维护的知识目录\n')
        self.init('knowledge', 'agents')
        self.assertTrue(self.index.read_text().startswith('人工维护的知识目录\n'))
        self.assertIn('[glossary.md](glossary.md)', self.index.read_text())
        self.assertEqual(self.agents.read_text(), '手工补充的项目规则\n')

    def test_conflict_is_reported_before_new_files_are_written_then_can_be_retried(self):
        self.knowledge.write_text('这是一个普通文件。\n')
        self.status('missing', 'blocked')
        self.init('agents', 'knowledge', success=False)
        self.assertFalse(self.agents.exists())
        self.assertEqual(self.knowledge.read_text(), '这是一个普通文件。\n')
        self.knowledge.rename(self.project / '旧记录.txt')
        self.init('agents', 'knowledge')
        self.status('present', 'present')

    def test_external_targets_are_never_modified(self):
        outside = self.work / 'other project'
        outside.mkdir()
        external_rules = outside / 'rules.md'
        external_rules.touch()
        self.agents.symlink_to(external_rules)
        self.knowledge.symlink_to(outside, target_is_directory=True)
        self.status('blocked', 'blocked')
        for item in ('agents', 'knowledge'):
            with self.subTest(item=item):
                self.init(item, success=False)
                self.assertEqual(list(outside.iterdir()), [external_rules])
                self.assertEqual(external_rules.read_bytes(), b'')
        self.knowledge.unlink()
        self.knowledge.mkdir()
        self.index.symlink_to(outside / 'absent.md')
        self.init('knowledge', success=False)
        self.assertTrue(self.index.is_symlink())
        self.assertFalse((outside / 'absent.md').exists())

    def test_complete_tool_rules_are_inherited_even_when_project_entry_is_new(self):
        self.tool_file(RULES.read_text())
        self.assertEqual(self.rules_report()['status'], 'inherited')
        self.assertEqual(self.rules_report()['missing'], [])
        self.assertFalse(self.agents.exists())
        self.init('agents')
        self.assertTrue(self.agents.read_text().strip())
        for line in self.rule_lines():
            self.assertNotIn(line, self.agents.read_text())

    def test_partial_tool_rules_require_full_portable_set_in_project(self):
        lines = self.rule_lines()
        partial_tool = self.tool_file('\n'.join(lines[:6]))
        original_global = partial_tool.read_bytes()
        original_project = ('# 研发约定\r\n只用内网镜像。\r\n' + '\r\n'.join(lines[6:])).encode()
        self.agents.write_bytes(original_project)
        report = self.rules_report()
        self.assertEqual(report['status'], 'incomplete')
        self.assertEqual(report['missing'], list(range(1, 7)))
        self.assertEqual(self.agents.read_bytes(), original_project)
        self.init('knowledge')
        self.assertEqual(self.agents.read_bytes(), original_project)
        with ThreadPoolExecutor(max_workers=3) as pool:
            list(pool.map(lambda _: self.init('agents'), range(3)))
        updated = self.agents.read_bytes()
        self.assertTrue(updated.startswith(original_project))
        self.assertEqual(updated.count(EXAMPLES.as_posix().encode()), 1)
        for line in lines:
            self.assertEqual(updated.count(line.encode()), 1, line)
        self.assertEqual(self.rules_report()['status'], 'project')
        self.assertEqual(self.rules_report()['missing'], [])
        self.init('agents')
        self.assertEqual(self.agents.read_bytes(), updated)
        self.assertEqual(partial_tool.read_bytes(), original_global)

    def test_nonempty_override_has_priority_and_empty_override_falls_back(self):
        self.tool_file(RULES.read_text())
        override = self.tool_file('使用内部构建命令。', 'AGENTS.override.md')
        self.assertEqual(self.rules_report()['status'], 'incomplete')
        override.write_text(' \n\n')
        self.assertEqual(self.rules_report()['status'], 'inherited')

    def test_every_rule_has_an_example_and_concrete_alternative(self):
        guide = (CLI.parent / EXAMPLES).read_text()
        sections = re.split(r'^## (\d+)\. [^\n]+$', guide, flags=re.M)
        self.assertEqual([int(number) for number in sections[1::2]], list(range(1, 13)))
        for number, section in zip(sections[1::2], sections[2::2]):
            with self.subTest(rule=number):
                self.assertRegex(section, r'反例\*\*[^\S\n]+\w')
                self.assertRegex(section, r'做法\*\*[^\S\n]+\w')

    def test_rules_report_points_to_examples_in_actual_installation(self):
        installation = self.work / 'copied skills' / 'hlkb'
        shutil.copytree(CLI.parent, installation, ignore=shutil.ignore_patterns('__pycache__'))
        expected = installation / EXAMPLES

        def run(command, *arguments):
            result = subprocess.run([sys.executable, '-B', installation / 'kb.py', '--root', self.project,
                                     command, *arguments], cwd=self.work, env=self.env,
                                    text=True, capture_output=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            rules = json.loads(result.stdout)['agents']['rules']
            example_path = Path(rules['examples'])
            self.assertTrue(example_path.is_absolute())
            self.assertTrue(expected.samefile(example_path))
            self.assertTrue(example_path.read_text().strip())
            return rules['status']

        self.assertEqual(run('check-project'), 'incomplete')
        self.assertFalse(self.agents.exists())
        self.assertEqual(run('init-project', '--add', 'agents'), 'project')
        after = self.agents.read_text()
        self.assertEqual(after.count(EXAMPLES.as_posix()), 1)
        self.assertNotIn(str(installation), after)
        self.assertEqual(list(self.project.iterdir()), [self.agents])
        for _, body in re.findall(r'\*\*(反例|做法)\*\*\s+(.*)', expected.read_text()):
            self.assertNotIn(body, after)
        self.assertEqual(run('check-project'), 'project')
        self.assertEqual(run('init-project', '--add', 'agents'), 'project')
        self.assertEqual(self.agents.read_text(), after)
        self.tool_file(RULES.read_text())
        self.agents.write_text('项目使用内部构建命令。')
        self.assertEqual(run('check-project'), 'inherited')
        self.assertEqual(run('init-project', '--add', 'agents'), 'inherited')
        self.assertEqual(self.agents.read_text(), '项目使用内部构建命令。')

    def test_mentions_and_examples_do_not_count_as_active_rules(self):
        lines = self.rule_lines()
        first_title = lines[0].split('** ')[0] + '**'
        self.tool_file('\n'.join(lines[1:] + [first_title, '```md', lines[0], '```', '<!--', lines[0], '-->']))
        self.assertEqual(self.rules_report()['status'], 'incomplete')
        self.agents.write_text(RULES.read_text())
        original = self.agents.read_bytes()
        self.assertEqual(self.rules_report()['status'], 'project')
        self.init('agents')
        self.assertEqual(self.agents.read_bytes(), original)

    def test_explicit_tool_file_takes_precedence_over_default_for_check_and_init(self):
        self.tool_file(RULES.read_text())
        explicit = self.work / 'host-specific.md'
        explicit.write_text('团队只使用短分支。')
        self.assertEqual(self.rules_report('--tool-agents', explicit)['status'], 'incomplete')
        result = self.cli('--root', self.project, 'init-project', '--add', 'agents', '--tool-agents', explicit)
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        for line in self.rule_lines():
            self.assertIn(line, self.agents.read_text())

    def test_host_without_global_rules_and_explicit_unknown_path_are_distinct(self):
        self.tool_file(RULES.read_text())
        self.assertEqual(self.rules_report('--no-tool-agents')['missing'], list(range(1, 13)))
        missing = self.work / 'not a known file.md'
        for cmd in (['check-project'], ['init-project', '--add', 'agents']):
            with self.subTest(command=cmd):
                result = self.cli('--root', self.project, *cmd, '--tool-agents', missing)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(json.loads(result.stdout)['agents']['rules']['status'], 'blocked')
                self.assertFalse(self.agents.exists())

    def test_unreadable_host_blocks_rules_and_keeps_original_files(self):
        tool_file = self.tool_file('')
        tool_file.write_bytes(b'\xff\xfeINVALID')
        self.agents.write_text('注意工程命名。')
        result = self.cli('--root', self.project, 'check-project')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(json.loads(result.stdout)['agents']['rules']['status'], 'blocked')
        self.init('agents', success=False)
        self.assertEqual(self.agents.read_text(), '注意工程命名。')
        self.init('knowledge')
        self.assertTrue(self.index.read_text().strip())

    def test_each_role_directs_standalone_invocations_to_the_shared_check(self):
        for role in ('hlpm', 'hltest', 'hlbug', 'hldev'):
            with self.subTest(role=role):
                skill = REPO / role / 'SKILL.md'
                body = skill.read_text()
                link = re.search(r'\]\((\.\./hlkb/[^)#]+)#([^)]*)\)', body)
                self.assertIsNotNone(link, '缺少共享启动说明的链接')
                guide = (skill.parent / link[1]).read_text()
                self.assertTrue('## ' + link[2] in guide.splitlines(), link[2])
                self.assertIn('check-project', guide)
                example = re.search(r'python3 ([^`\n]*?\bcheck-project)\b', body)
                self.assertIsNotNone(example, '缺少启动检查命令')
                args = shlex.split(example[1])
                args = [arg.replace('$HLKB', str(CLI.parent)).replace('$PROJECT', str(self.project))
                        for arg in args]
                result = subprocess.run([sys.executable, '-B', *args], cwd=self.work,
                                        env=self.env, text=True, capture_output=True, timeout=10)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout)['agents']['status'], 'missing')


if __name__ == '__main__':
    unittest.main()
