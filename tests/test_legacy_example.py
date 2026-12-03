from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


TOOL = Path(__file__).resolve().parents[1] / 'hllegacy' / 'verify_handbook.py'
REPLAY = """## 导出示例
工作目录：`.`
样例输入：样库的 orders 表含 id=7 的一行。
复跑命令：`python -m unittest tests.ExportTest.test_download`
预期结果：下载 orders.csv，首条数据为 7。
复跑结果：通过｜测试读者｜附件名 orders.csv，解析得到一条数据 7。
"""


class ReplayRecordTests(unittest.TestCase):
    def run_check(self, body):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            file = root / 'knowledge' / 'README.md'
            file.parent.mkdir()
            file.write_text(body, encoding='utf-8')
            result = subprocess.run(
                [sys.executable, '-B', str(TOOL), '--root', folder, 'example',
                 'knowledge/README.md#导出示例'], cwd=root, capture_output=True, text=True)
            self.assertFalse((root / 'should-not-exist').exists())
            return result

    def test_checks_one_existing_section_without_executing_its_command(self):
        sample = REPLAY.replace('python -m unittest tests.ExportTest.test_download',
                                'touch should-not-exist')
        result = self.run_check(sample + '\n## 另一个示例\n工作目录：backend\n')
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_reports_missing_duplicate_incomplete_or_unrun_records(self):
        result_line = REPLAY.splitlines()[-1]
        for old, new, expected in [
            ('样例输入：', '其他输入：', '样例输入'),
            ('`python -m unittest tests.ExportTest.test_download`', '参见文末说明', '可复制的命令行'),
            ('预期结果：', '预期结果：TODO\n详情：', '预期结果'),
            ('工作目录：`.`', '工作目录：.\n工作目录：app', '重复'),
            (result_line, '复跑结果：未执行｜缺少样库', '复跑未通过'),
            (result_line, '复跑结果：失败｜接手者｜CSV 多一条记录', '复跑未通过'),
            (result_line, '复跑结果：通过｜接手者｜待填', '记录不完整'),
            (result_line, '复跑结果：通过｜只有一条记录', '记录不完整'),
            (result_line, '```text\n' + result_line + '\n```', '复跑结果'),
        ]:
            with self.subTest(case=new):
                result = self.run_check(REPLAY.replace(old, new))
                self.assertEqual(result.returncode, 1)
                self.assertIn(expected, result.stderr)
