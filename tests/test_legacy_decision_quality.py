from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import unittest

from test_legacy_handbook import handbook


ROOT = Path(__file__).resolve().parents[1]
spec = spec_from_file_location('verify_handbook', ROOT / 'hllegacy/verify_handbook.py')
gate = module_from_spec(spec)
spec.loader.exec_module(gate)


def errors(text, strict=False):
    return '\n'.join(gate.decision_errors(gate.markdown_lines(text), strict))


class DecisionQuality(unittest.TestCase):
    def test_each_named_recipe_needs_its_own_non_placeholder_steps(self):
        good = handbook().replace('### 一句话原则', '**配方 B。** ① 读取旧订单。② 比较完整订单号。\n\n### 一句话原则')
        self.assertEqual(errors(good), '')
        for bad in ('复用已有能力。', '① TODO。② 比较完整订单号。', '加载版本 1.2。', '① ② 保留旧行为。'):
            with self.subTest(bad=bad):
                self.assertIn('配方 B', errors(good.replace('① 读取旧订单。② 比较完整订单号。', bad)))

    def test_a_child_cannot_borrow_a_siblings_steps(self):
        for title, label in [('### 配方', '#### {}'), ('### 配方', '**{}**'), ('**配方**', '**{}**')]:
            recipes = '\n'.join((title, label.format('A. 改排序'), '1. 从订单入口读取查询。',
                                 label.format('B. 改导出'), '2. 比较 CSV 内容。'))
            body = handbook().replace('### 配方 A\n1. 从订单入口读到查询。\n2. 校验排序后的行。', recipes)
            with self.subTest(title=title, label=label):
                self.assertEqual(errors(body), '')
                self.assertIn('B. 改导出', errors(body.replace('2. 比较 CSV 内容。', '遵循模块惯例。')))
                self.assertIn('A. 改排序', errors(body.replace('1. 从订单入口读取查询。', '1. 待补充。')))

    def test_recipes_can_have_nested_notes_without_their_own_steps(self):
        recipes = """### 配方
#### 开通账号
##### 定位
1. 定位 SignUp。
##### 验收
按接口返回判断。
#### 冻结账号
1. 撤销已有会话。"""
        body = handbook().replace('### 配方 A\n1. 从订单入口读到查询。\n2. 校验排序后的行。', recipes)
        self.assertEqual(errors(body), '')
        self.assertIn('冻结账号', errors(body.replace('1. 撤销已有会话。', '待补。')))

    def test_repeated_and_template_qa_do_not_count_as_substantive(self):
        for old, new, message in (
            ('哪些模块需要同步', '订单从哪里读起？', '问题重复'),
            ('更新订单查询与详情模板', '先读 src/orders.py#load_order', '答案重复'),
            ('从哪里找失败日志', '问题 9', '占位'),
        ):
            with self.subTest(new=new):
                self.assertIn(message, errors(handbook(10).replace(old, new)))

    def test_new_handoff_checks_actionable_clues_in_the_table_itself(self):
        good = handbook()
        self.assertEqual(errors(good, strict=True), '')
        for location in ('`src/orders.py` 的 `load_order`', 'src/orders.py:23#load_order'):
            self.assertEqual(errors(good.replace('src/orders.py#load_order', location), strict=True), '')
        for cmd in ('just-check', 'SAMPLE_DB="样例 库.sqlite" python -m unittest tests.test_orders'):
            self.assertEqual(errors(good.replace('python -m unittest tests.test_orders', cmd), strict=True), '')
        for missing, replacement, message in [
                ('先读 src/orders.py#load_order', '先看订单模块', '首读文件和符号'),
                ('先读 src/orders.py#load_order', '先读 src/orders.py', '首读文件和符号'),
                ('仓根运行 `python -m unittest tests.test_orders`', '请阅读 `tests.py`', '缺少验证命令'),
                ('`python -m unittest tests.test_orders`', '按测试指南核对订单', '缺少验证命令')]:
            body = good.replace(missing, replacement) + '\n' + missing
            self.assertEqual(errors(body), '')
            self.assertIn(message, errors(body, strict=True))


if __name__ == '__main__':
    unittest.main()
