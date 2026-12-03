import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import test_legacy_deliverables as fixtures


class PortableInventory(unittest.TestCase):
    def setUp(self):
        self.sample = fixtures.LegacyDeliverables()
        self.sample.setUp()
        self.addCleanup(self.sample.doCleanups)

    def test_relative_evidence_binds_after_project_move(self):
        sample = self.sample
        folder = sample.root / 'test evidence'
        folder.mkdir()
        (sample.root / 'routes.txt').rename(folder / 'routes.txt')
        manifest = sample.report.parent / 'hllegacy-sources.json'
        manifest.write_text(json.dumps({'app': 'test evidence'}))
        sample.write(sample.section('api').replace('routes.txt:', 'app//routes.txt:'))
        moved = sample.work / 'copied project'
        shutil.copytree(sample.root, moved)
        sample.root = moved
        sample.verify('api', succeeds=True)
        manifest = moved / 'knowledge' / manifest.name
        for invalid in ('../test evidence', '.git', str(folder)):
            with self.subTest(invalid=invalid):
                manifest.write_text(json.dumps({'app': invalid}))
                sample.verify('api', succeeds=False)
        manifest.write_text('{"app": "first", "app": "test evidence"}')
        sample.verify('api', succeeds=False)
        manifest.write_text(json.dumps({'app': 'link'}))
        (moved / 'link').symlink_to(folder, target_is_directory=True)
        sample.verify('api', succeeds=False)

    def test_folded_methods_preserve_the_full_route_inventory(self):
        sample = self.sample
        implicit = sample.root / 'auto.txt'
        auto = ['HEAD /orders', 'OPTIONS /orders']
        ids = [row.split('|')[0] for row in fixtures.REPORTS['api'][2]] + auto
        report = sample.section('api', inventory='；'.join(ids))
        sample.write(report.replace('核验：', '框架方法：@auto.txt\n核验：'))
        implicit.write_text('\n'.join(auto))
        sample.verify('api', succeeds=True)
        for wrong in ([auto[0]], auto + ['GET /orders'], auto + ['HEAD /missing'], auto * 2):
            with self.subTest(wrong=wrong):
                implicit.write_text('\n'.join(wrong))
                sample.verify('api', succeeds=False)


class GitProfile(unittest.TestCase):
    def test_selected_revision_empty_commits_and_real_files(self):
        script = fixtures.CLI.with_name('git_profile.py')
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            env = dict(os.environ, GIT_AUTHOR_DATE='2025-03-05T12:00:00Z',
                       GIT_COMMITTER_DATE='2025-03-05T12:00:00Z')

            def git(*args):
                return subprocess.check_output(['git', '-C', tmp, *args], env=env, text=True).strip()

            git('init', '-q')
            git('config', 'user.name', 'tester')
            git('config', 'user.email', 'unit@example.invalid')
            (root / 'src').mkdir()
            for name in ('a', 'b'):
                (root / 'src' / name).write_text(name)
            git('add', 'src')
            git('commit', '-qm', 'create two files')
            git('commit', '-qm', 'empty', '--allow-empty')
            git('mv', 'src/b', 'src/c')
            git('commit', '-qm', 'rename')
            revision = git('rev-parse', 'HEAD')
            git('tag', 'chosen')
            git('commit', '-qm', 'outside selected revision', '--allow-empty')
            cmd = [sys.executable, str(script), '--root', tmp, '--ref', 'chosen',
                   '--since', '2025-03-05', '--until', '2025-03-05', '--layer', '代码=src']
            output = subprocess.check_output(cmd, text=True)
            for expected in (revision, '全部提交 | 3', '非合并提交 | 3', '文件改动次数 | 3',
                             '单次文件数中位数 | 1', '1/3', '代码 | 3', 'tester | 3'):
                self.assertIn(expected, output)
            cmd[cmd.index('--since') + 1] = '2024-01-01'
            cmd[cmd.index('--until') + 1] = '2024-12-31'
            self.assertIn('无非合并提交', subprocess.check_output(cmd, text=True))


if __name__ == '__main__':
    unittest.main()
