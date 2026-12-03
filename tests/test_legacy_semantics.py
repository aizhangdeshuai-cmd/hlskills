import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SKILL = Path(__file__).resolve().parents[1] / 'hllegacy'
sys.path.insert(0, str(SKILL))
from observations import verify_observations


class ObservationChecks(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.project = Path(temporary.name)
        self.record = self.project / 'capture.json'

    def check(self, kind, data, rows, diagram=()):
        self.record.write_text(json.dumps(data))
        return verify_observations(kind, self.record, list(enumerate(rows, 1)),
                                   diagram, lambda name: self.project / name)

    def test_form_wire_names_media_types_and_actual_effects_are_independent(self):
        record = {'id': 'POST /export', 'fields': {'columns': 2, 'flags[]': 1},
                  'status': 200, 'content_type': 'text/csv; charset=utf-8',
                  'attachment': 'items.csv', 'effects': {'rows_exported': 3}}
        row = {'标识': 'POST /export', '输入': 'columns（可重复）、flags[]',
               '输出': '200 text/csv，items.csv，rows_exported=3'}
        other = {**record, 'fields': {}, 'status': 204, 'content_type': None}
        del other['attachment'], other['effects']
        row['输出'] += '；204 无 Content-Type'
        data = {'api': [record, other]}
        self.assertIn('2 笔', self.check('api', data, [row]))
        for col, old, new in [('输入', 'columns', 'columns[]'), ('输入', '（可重复）', ''),
                              ('输入', 'flags[]', 'flags'), ('输出', 'text/csv', 'application/json'),
                              ('输出', ' 200', ' 400'), ('输出', 'items.csv', 'bad-items.csv'),
                              ('输出', 'rows_exported=3', 'rows_exported=30'),
                              ('输出', '204 无 Content-Type', '204 application/json')]:
            with self.subTest(old=old, new=new):
                altered = dict(row)
                altered[col] = (' ' + row[col]).replace(old, new).strip()
                with self.assertRaisesRegex(ValueError, '文档第 1 行'):
                    self.check('api', data, [altered])

    def test_mermaid_either_orientation_and_optional_or_unique_fk(self):
        record = {'parent': 'parent', 'child': 'child', 'nullable': False, 'unique': False}
        for nullable, unique, normal, inverse in (
                (False, False, '||--o{', '}o--||'), (True, True, '|o..o|', '|o..o|'),
                (True, False, '|o--o{', '}o--o|'), (False, True, '||--o|', '|o--||')):
            with self.subTest(nullable=nullable, unique=unique):
                data = {'database': [{**record, 'nullable': nullable, 'unique': unique}]}
                for edge in [f'parent {normal} child : links', f'child {inverse} parent : links']:
                    self.check('database', data, [], [['erDiagram', edge]])
                with self.assertRaisesRegex(ValueError, '基数'):
                    self.check('database', data, [], [['erDiagram', 'parent ||--|| child : links']])
        edges = [['erDiagram', 'parent ||--o{ child : created', 'parent |o--o{ child : updated']]
        with self.assertRaisesRegex(ValueError, '不唯一'):
            self.check('database', {'database': [record]}, [], edges)
        self.check('database', {'database': [{**record, 'label': 'created'}]}, [], edges)
        with self.assertRaisesRegex(ValueError, '重复'):
            self.check('database', {'database': [record, record]}, [], [['erDiagram', 'parent ||--o{ child : links']])
        (self.project / 'schema.sql').write_text('CREATE VIEW filtered AS SELECT 1;')
        self.check('database', {'database': [], 'database_basis': 'schema.sql'}, [], edges)

    def test_ui_checks_original_capture_state_action_url_and_bytes(self):
        (self.project / 'home.png').write_bytes(b'captured home bytes')
        (self.project / 'edit.png').write_bytes(b'captured editor bytes')
        capture = {'id': 'home', 'url': '/', 'action': 'open home',
                   'sha256': hashlib.sha256(b'captured home bytes').hexdigest()}
        row = {'标识': 'home', '截图': 'home.png', '实测路径': '/', '实测动作': 'open home'}
        data = {'ui': [capture]}
        self.check('ui', data, [row])
        for col, wrong in [('截图', 'edit.png'), ('实测路径', '/edit'), ('实测动作', 'open editor')]:
            with self.subTest(col=col), self.assertRaises(ValueError):
                self.check('ui', data, [{**row, col: wrong}])
        with self.assertRaisesRegex(ValueError, '每个 UI 状态'):
            self.check('ui', data, [row, {**row, '标识': 'edit'}])
        with self.assertRaisesRegex(ValueError, '每个 UI 状态'):
            self.check('ui', {'ui': [capture, capture]}, [row])

    def test_old_report_remains_readable_but_strict_handoff_needs_actual_observations(self):
        knowledge = self.project / 'knowledge'
        knowledge.mkdir()
        report = knowledge / 'api.md'
        (self.project / 'routes.txt').write_text('GET /orders\n')
        source = """## 接口 <!-- hllegacy:api -->
范围：订单服务
版本：订单快照v1
状态：完成
核验：打开订单页，核对回包类型
反查依据：routes.txt:1
反查清单：GET /orders
|标识|调用方|输入|输出|权限|证据|
|---|---|---|---|---|---|
|GET /orders|订单页|空表单|200 text/html|公开|routes.txt:1|
"""
        report.write_text(source)
        args = [sys.executable, '-B', str(SKILL/'verify-deliverables.py'),
                '--root', str(self.project), '--only', 'api']
        def run():
            return subprocess.run(args, capture_output=True, text=True, timeout=5)
        self.assertIn('仅结构核验', run().stdout)
        args.append('--require-observations')
        self.assertEqual(run().returncode, 1)
        report.write_text(source + '实测对照：capture.json\n')
        self.record.write_text(json.dumps({'api': [
            {'id': 'GET /orders', 'fields': {}, 'status': 200, 'content_type': 'text/html'}]}))
        self.assertEqual(run().returncode, 0)
        report.write_text(report.read_text().replace('text/html', 'application/json'))
        self.assertEqual(run().returncode, 1)

        main = source.replace('空表单|200 text/html', '见实测场景|见实测场景')
        report.write_text(main + """实测对照：capture.json
| 标识 | 场景 | 输入 | 输出 |
|---|---|---|---|
| GET /orders | csv | format=csv | 200 text/csv |
| GET /orders | json | format=json | 200 application/json |
""")
        cases = [{'id': 'GET /orders', 'case': case, 'fields': {'format': 1},
                  'values': {'format': case}, 'status': 200, 'content_type': mime}
                 for case, mime in [('csv', 'text/csv'), ('json', 'application/json')]]
        self.record.write_text(json.dumps({'api': cases}))
        self.assertEqual(run().returncode, 0)
        original = report.read_text()
        for old, new in [('200 text/csv', '200 application/json'),
                         ('format=csv', 'format=json'), ('| csv |', '| tsv |'),
                         ('见实测场景|见实测场景', 'format|仅 HTML')]:
            with self.subTest(old=old, new=new):
                report.write_text(original.replace(old, new))
                self.assertEqual(run().returncode, 1)


if __name__ == '__main__':
    unittest.main()
