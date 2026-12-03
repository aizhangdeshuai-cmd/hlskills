import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory


SKILL = Path(__file__).resolve().parents[1] / "hlpm"
COLUMNS = ("BL", "AC", "PRD 验收点", "场景与操作", "交互实测", "数据实测",
           "异常恢复实测", "原型结论", "证据", "后续验证")


class PrototypeChecks(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.prd = root / "prd.md"
        self.record = root / "design" / "interaction-check.md"
        self.record.parent.mkdir()
        self.prd.write_text("""## BL-1 修改预约
| AC | 验收点 |
|---|---|
| AC-01 | 改期成功，同一预约的改期次数只加一。 |
| AC-02 | 已占用时段拒绝保存，可改选可用时段。 |
""", encoding="utf-8")
        (self.record.parent / "run.txt").write_text(
            "Q-17，预约详情由 13:30 更新至 15:00，改期次数由 0 变为 1。", encoding="utf-8")
        self.success = dict(zip(COLUMNS, (
            "BL-1", "AC-01", "改期成功，同一预约的改期次数只加一。",
            "前台打开 Q-17，选择 15:00 后保存。", "弹窗关闭，详情显示 15:00。",
            "Q-17 改期 0 → 1，刷新后仍为 1。", "不适用：本分支只触发一次成功保存。",
            "通过", "[改期实测](run.txt)", "无",
        )))
        self.conflict = dict(zip(COLUMNS, (
            "BL-1", "AC-02", "已占用时段拒绝保存，可改选可用时段。",
            "前台选择已占用的 14:00 并保存。", "弹窗保留所选时间并显示时段已满。",
            "Q-17 仍为 13:30，改期次数为 0。", "在原弹窗改选 15:00 后成功，次数为 1。",
            "模拟通过", "[冲突复演](run.txt)", "测试负责人在候选服务使用两个前台会话争用同一时段。",
        )))

    def call(self, mode, *paths):
        return subprocess.run([sys.executable, SKILL / "prototype_checks.py", mode, *paths],
                              capture_output=True, text=True)

    def check(self, *rows):
        def line(values):
            return "| " + " | ".join(values) + " |"
        content = [line(COLUMNS), line(["---"] * len(COLUMNS))]
        content.extend(line(row[key] for key in COLUMNS) for row in rows)
        self.record.write_text("# 实测记录\n\n" + "\n".join(content) + "\n", encoding="utf-8")
        proc = self.call("check", self.prd, self.record)
        return proc.returncode, proc.stdout + proc.stderr

    def reject(self, expected_ac, *rows):
        code, message = self.check(*rows)
        self.assertNotEqual(code, 0, message)
        self.assertIn(expected_ac, message)

    def test_outline_uses_actual_prd_and_is_not_a_pass_report(self):
        proc = self.call("outline", self.prd)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for row in (self.success, self.conflict):
            self.assertIn(row["AC"], proc.stdout)
            self.assertIn(row["PRD 验收点"], proc.stdout)
        self.record.write_text(proc.stdout, encoding="utf-8")
        incomplete = self.call("check", self.prd, self.record)
        self.assertNotEqual(incomplete.returncode, 0)
        self.assertIn("AC-01", incomplete.stdout + incomplete.stderr)

    def test_distinct_branches_can_share_one_ac_with_their_original_expectation(self):
        branch = {**self.success, "PRD 验收点": "同上", "场景与操作": "前台双击同一个保存按钮并刷新。",
                  "交互实测": "第二次点击时保存按钮不可用。"}
        code, output = self.check(self.success, branch, self.conflict)
        self.assertEqual(code, 0, output)
        self.reject("AC-01", self.success, self.success, self.conflict)

    def test_prd_owns_the_number_card_and_expected_result(self):
        self.reject("AC-02", self.success)
        self.reject("AC-77", self.success, self.conflict, dict(self.success, AC="AC-77"))
        self.reject("AC-01", dict(self.success, BL="BL-2"), self.conflict)
        self.prd.write_text(self.prd.read_text(encoding="utf-8").replace("只加一", "保持原值"), encoding="utf-8")
        self.reject("AC-01", self.success, self.conflict)

    def test_each_dimension_needs_an_observation_or_explained_exemption(self):
        for column, value in (("交互实测", ""), ("数据实测", "通过"), ("异常恢复实测", "不适用"),
                              ("异常恢复实测", "不适用："), ("后续验证", "无")):
            with self.subTest(column=column, value=value):
                self.reject("AC-02", self.success, dict(self.conflict, **{column: value}))

    def test_a_claimed_pass_needs_same_package_local_evidence(self):
        outside = self.prd.parent.parent / (self.prd.parent.name + "-outside.txt")
        outside.write_text("另一个版本的记录", encoding="utf-8")
        self.addCleanup(outside.unlink)
        for value in ("[运行](missing.txt)", "[网络](https://example.com/results)", "[原需求](../prd.md)",
                      f"[越出本版](../../{outside.name})", f"[异版]({outside.as_uri()})"):
            with self.subTest(value=value):
                self.reject("AC-01", dict(self.success, 证据=value), self.conflict)

    def test_steps_or_test_source_alone_do_not_prove_an_execution(self):
        for name in ("run.py", "TC-01.steps", "TC-01.recipe.json", "TC-01.business.json", "acceptance-plan.json"):
            (self.record.parent / name).write_text("准备运行的材料", encoding="utf-8")
            with self.subTest(name=name):
                self.reject("AC-01", dict(self.success, 证据=f"[操作定义]({name})"), self.conflict)
                code, message = self.check(dict(self.success, 证据=f"[操作定义]({name}) [执行记录](run.txt)"), self.conflict)
                self.assertEqual(code, 0, message)

    def test_prototype_html_is_only_an_entry_point_but_an_independent_html_report_is_evidence(self):
        self.prd.parent.joinpath("index.html").write_text("<a href='design/appointment.html'>打开预约</a>")
        self.prd.write_text(self.prd.read_text() + "\n[确认原型](design/appointment.html)\n")
        self.prd.with_name("acceptance-plan.json").write_text('{"scope":"预约","sources":[]}')
        self.record.parent.joinpath("appointment.html").write_text(
            "<button>保存预约</button><section id='AC-01'>弹窗关闭，详情显示 15:00。</section>")
        for entry in ("appointment.html", "../index.html", "appointment.html?state=saved#AC-01"):
            with self.subTest(entry=entry):
                self.reject("实际执行记录", dict(self.success, 证据=f"[演示入口]({entry})"), self.conflict)
        independent = self.prd.parent / "reviews/observed.html"
        independent.parent.mkdir()
        independent.write_text("<article id='AC-01'>前台选 15:00 保存。弹窗关闭，详情显示 <b>15:00</b>。</article>")
        code, message = self.check(dict(self.success, 证据="[演示](appointment.html) [实测](../reviews/observed.html#AC-01)"),
                                   self.conflict)
        self.assertEqual(code, 0, message)
        for html in ("<table><tr id='AC-01'><td>AC-01<td>弹窗关闭，详情显示 15:00。</tr></table>",
                     "<ul><li id='AC-01'>弹窗关闭，详情显示 15:00。<li id='AC-02'>时段冲突</ul>",
                     "<p id='AC-01'>弹窗关闭，详情显示 15:00。<p id='AC-02'>时段冲突"):
            with self.subTest(html=html):
                independent.write_text(html)
                code, message = self.check(dict(self.success, 证据="[实测](../reviews/observed.html#AC-01)"),
                                           self.conflict)
                self.assertEqual(code, 0, message)
        for path in (self.prd.parent / "preview.html", independent):
            path.write_text(self.record.parent.joinpath("appointment.html").read_text())
            relative = "../" + str(path.relative_to(self.prd.parent))
            self.reject("实际执行记录", dict(self.success, 证据=f"[运行结果]({relative})"), self.conflict)
        independent.write_text("<table><tr><td>AC-02</td><td>弹窗关闭，详情显示 15:00。</td></tr></table>")
        self.reject("AC-01", dict(self.success, 证据="[运行结果](../reviews/observed.html)"), self.conflict)
        independent.write_text("<table><tr><td>AC-01</td><td>时间仍是 13:30。</td></tr></table>")
        self.reject("AC-01", dict(self.success, 证据="[运行结果](../reviews/observed.html)"), self.conflict)

    def test_candidate_only_conditions_stay_visible_without_becoming_simulated_passes(self):
        pending = dict(self.conflict, 原型结论="仅候选待验", 交互实测="", 数据实测="", 异常恢复实测="", 证据="")
        code, message = self.check(self.success, pending)
        self.assertEqual(code, 0, message)
        self.assertIn("仅候选待验 1", message)
        self.assertIn("通过 1", message)
        self.reject("AC-02", self.success, dict(pending, 后续验证="待验"))

    def test_markdown_run_needs_case_and_matching_readout_in_the_cited_record(self):
        path = self.record.parent / "observed.md"
        linked = dict(self.success, 证据="[实际记录](observed.md)")
        actual = "弹窗关闭，详情显示 15:00。"
        table = "| AC | 预期结果 | 实际结果 |\n|---|---|---|\n"
        for log in (f"# 当日执行\n## AC-01\n前台保存，{actual}",
                    f"{table}| AC-01 | 详情更新 | {actual} |"):
            path.write_text(log)
            code, output = self.check(linked, self.conflict)
            self.assertEqual(code, 0, output)
        for log in ("有待执行的材料", f"## AC-02\n{actual}", f"AC-01\n\n{actual}",
                    f"{table}| AC-01 | {actual} | 时间保持 13:30 |\n| AC-02 | 时间更新 | {actual} |",
                    f"# AC-01\n预期结果：{actual}", f"AC-01 实际结果：时间仍为 13:30。预期结果：{actual}",
                    "## AC-01\n弹窗关闭，详情显示 15:001。"):
            with self.subTest(log=log):
                path.write_text(log)
                self.reject("实际执行记录", linked, self.conflict)
        path.write_text(f"## 已保存\nAC-01 {actual}\n## 发生冲突\nAC-02 仍为原时段。")
        self.reject("实际执行记录", dict(self.success, 证据="[记录](observed.md#发生冲突)"), self.conflict)
        for name in ("test-cases.md", "acceptance-criteria.md"):
            self.prd.with_name(name).write_text(path.read_text())
            self.reject("实际执行记录", dict(self.success, 证据=f"[设计依据](../{name})"), self.conflict)

    def test_local_markdown_anchor_needs_an_observation_outside_the_checklist(self):
        local = dict(self.success, 证据="[实测](#本次操作)")
        self.check(local, self.conflict)
        table = self.record.read_text()
        self.record.write_text(table + "\n## 本次操作\nAC-01 重新打开记录，弹窗关闭，详情显示 15:00。")
        result = self.call("check", self.prd, self.record)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.record.write_text(self.record.read_text().replace("(#本次操作)", "(#实测记录)"))
        self.assertNotEqual(self.call("check", self.prd, self.record).returncode, 0)

    def test_all_three_exemptions_are_insufficient_for_a_pass(self):
        empty = dict(self.success)
        for dimension in ("交互实测", "数据实测", "异常恢复实测"):
            empty[dimension] = "不适用：需先取得真实接口及账户。"
        self.reject("AC-01", empty, self.conflict)

    def test_failed_or_unexecuted_interaction_cannot_be_counted_as_pass(self):
        for status in ("失败", "未测"):
            with self.subTest(status=status):
                self.reject("AC-01", dict(self.success, 原型结论=status,
                                          后续验证="前端修正重复保存后，用 Q-17 在评审前复验。"), self.conflict)


if __name__ == "__main__":
    unittest.main()
