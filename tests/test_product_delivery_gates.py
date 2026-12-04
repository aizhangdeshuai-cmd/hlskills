"""Exercise product intake and prototype-only checks with distributed fixtures.

For a separate local integration run, pass the actual version directory and agreed UI,
screenshot, page and competitive scope to hlpm/check-handoff.py as documented in
hlpm/handoff-package.md. Archived customer packages stay outside the test distribution.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

from product_handoff_fixture import BALANCE, add_prd_bindings, write_package
from test_enterprise_prd import MATRIX_ROW, RETIRE_CARD, example_document


ROOT = Path(__file__).resolve().parents[1]
HLPM = ROOT / "hlpm"


def customer_prd():
    """Extend the published two-card sample with the customer's seven retirement scenarios."""
    examples = [
        ("恢复", "已停用", "重新启用分类", "新任务恢复可选该分类"),
        ("取消", "等待停用确认", "关闭确认框", "分类保持启用"),
        ("重复提交", "分类已经停用", "再次确认停用", "只保留一次停用事件"),
        ("权限撤销", "权限在提交前撤销", "提交停用", "拒绝并保持原状态"),
        ("其他项目", "两个项目使用同名分类", "停用 A 项目分类", "B 项目的分类仍启用"),
        ("历史展示", "已有归档任务", "停用分类并打开任务", "归档任务仍显示原分类名"),
        ("筛选", "正在筛选已启用分类", "停用当前分类", "当前筛选结果移除此分类"),
    ]
    rows = [f"| AC-{n:03d} | {name} | {pre} | {action} | {outcome} | 复核本行 |"
            for n, (name, pre, action, outcome) in enumerate(examples, 10)]
    matrix = MATRIX_ROW.replace("AC-009", "、".join(f"AC-{n:03d}" for n in range(9, 17)))
    return example_document().replace(RETIRE_CARD, RETIRE_CARD.rstrip() + "\n" + "\n".join(rows) + "\n").replace(
        MATRIX_ROW, matrix)


class ProductDeliveryGates(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def run_cli(self, script, *args, code=0):
        run = subprocess.run([sys.executable, "-B", HLPM / script, *args], text=True, capture_output=True)
        self.assertEqual(run.returncode, code, run.stderr + run.stdout)
        return run.stderr + run.stdout

    def prepare_package(self):
        write_package(self.root)
        self.prd = self.root / "prd.md"
        self.report = self.root / "design/interaction-check.md"
        self.plan = self.root / "acceptance-plan.json"

    def handoff(self, code=0):
        return self.run_cli("check-handoff.py", self.root, "--ui", "yes", "--screenshots", "yes",
                            "--competitive", "no", code=code)

    def sign_screenshots(self):
        signed = json.loads(self.run_cli("acceptance_plan.py", "screenshot-hashes", self.plan))
        self.plan.write_text(json.dumps(json.loads(self.plan.read_text()) | signed))

    def checklist(self):
        source = self.run_cli("prototype_checks.py", "outline", self.prd).splitlines()
        plan = json.loads(self.plan.read_text())
        for i in range(2, len(source)):
            row = [cell.strip() for cell in source[i].strip("|").split("|")]
            tc = next(case["id"] for case in plan["scenarios"] if row[1] in case["acs"])
            row[3:] = ["执行当前用例的登记步骤", "实测页面产生运行记录中的业务反馈",
                       "不适用：本测试夹具只验证页面观察", "不适用：夹具仅使用正常流程",
                       "通过", f"[运行](checks/{tc}.json)", ""]
            source[i] = "| " + " | ".join(row) + " |"
        return "\n".join(source)

    def test_legacy_and_frozen_new_handoffs_block_failed_or_missing_ac_observations(self):
        self.prepare_package()
        self.assertIn("3 项", self.handoff())
        old = self.report.read_text()
        table = self.checklist()
        blank = "\n".join(table.splitlines()[:2])
        self.report.write_text(old + "\n## 示例\n" + blank)
        self.assertIn("3 项", self.handoff())
        self.report.write_text(old + "\n## 核对结果\n" + blank)
        self.assertIn("缺少 BL-1 / AC-01", self.handoff(code=1))
        self.report.write_text(old + "\n" + table)
        self.assertIn("3 条 AC", self.handoff())
        seal = self.plan.with_name("acceptance-sources.sha256")
        legacy_digest = seal.read_text().strip()
        v2 = "hlpm-v2 " + hashlib.sha256(("hlpm-v2\0" + legacy_digest).encode()).hexdigest()
        seal.write_text(v2 + "\n")
        self.run_cli("acceptance_plan.py", "freeze-sources", self.plan)
        self.assertEqual(seal.read_text().strip(), v2)
        self.assertIn("3 条 AC", self.handoff())
        self.report.write_text(old + "\n" + table.replace(" | 通过 | ", " | 失败 | ", 1))
        self.assertIn("AC-01", self.handoff(code=1))
        self.run_cli("acceptance_plan.py", "freeze-sources", self.plan, "--renew")
        add_prd_bindings(self.prd)
        self.sign_screenshots()
        table = self.checklist()
        self.report.write_text(old)
        self.assertIn("缺少 BL-1 / AC-01", self.handoff(code=1))
        self.report.write_text(old + "\n" + table)
        self.assertIn("3 条 AC", self.handoff())
        seal.write_text(seal.read_text().split()[1])
        self.assertIn("基线不一致", self.handoff(code=1))

    def test_prd_reports_the_right_ac_and_tc_when_the_signed_balance_disagrees(self):
        self.prepare_package()
        add_prd_bindings(self.prd)
        self.run_cli("acceptance_plan.py", "freeze-sources", self.plan, "--renew")
        self.sign_screenshots()
        report = self.report.read_text()
        self.report.write_text(report + "\n" + self.checklist())
        self.assertIn("3 项", self.handoff())
        prd = self.prd.read_text()
        target = BALANCE
        self.assertEqual(prd.count(target), 1)
        for changed, message in ((target.replace("7 / 2 / 3", "7 / 0 / 5"), "7 / 0 / 5"),
                                 ("7 / 2 / 3", "缺少已登记")):
            with self.subTest(changed=changed):
                self.prd.write_text(prd.replace(target, changed))
                self.report.write_text(report + "\n" + self.checklist())
                error = self.handoff(code=1)
                for expected in ("AC-01", "TC-01", message):
                    self.assertIn(expected, error)

    def test_lightweight_report_checks_native_status_case_and_resource_digests(self):
        self.prepare_package()
        table = self.checklist()
        self.report.write_text(table)
        args = ("prototype_checks.py", "check", self.prd, self.report)
        self.assertIn("通过 3", self.run_cli(*args))
        self.report.write_text(table.replace("TC-01.json", "TC-02.json", 1))
        self.assertIn("未执行 AC-01", self.run_cli(*args, code=1))
        self.report.write_text(table)
        tc = self.report.parent / "checks/TC-01.json"
        record = json.loads(tc.read_text())
        tc.write_text(json.dumps(dict(record, status="fail")))
        self.assertIn("交互结果 fail", self.run_cli(*args, code=1))
        tc.write_text(json.dumps(record))
        html = self.report.parent / "reserve.html"
        html.write_text(html.read_text() + "\n")
        self.assertIn("设计文件已变", self.run_cli(*args, code=1))

    def test_v4_each_ac_needs_execution_evidence_even_if_the_prototype_is_copied_to_reviews(self):
        prd = self.root / "prd.md"
        prd.write_text(customer_prd() + "\n[页面](design/reserve.html)\n")
        design = self.root / "design"
        design.mkdir()
        html = design / "reserve.html"
        html.write_text("<button>创建项目分类</button>")
        copied = self.root / "reviews/preview.html"
        copied.parent.mkdir()
        shutil.copyfile(html, copied)
        report = design / "interaction-check.md"
        rows = self.run_cli("prototype_checks.py", "outline", prd).splitlines()
        for entry in ("reserve.html", "../reviews/preview.html"):
            observed = list(rows[:2])
            for line in rows[2:]:
                fields = line.strip("|").split("|")
                fields[3:] = ["进入对应业务页面并按 PRD 操作", "操作成功后显示完整业务反馈", "重新查询看到更新的数据",
                              "不适用：这里只声称执行了正常分支", "通过", f"[结果]({entry})", ""]
                observed.append("| " + " | ".join(cell.strip() for cell in fields) + " |")
            report.write_text("\n".join(observed))
            errors = self.run_cli("prototype_checks.py", "check", prd, report, code=1)
            for i in range(1, 17):
                self.assertIn(f"AC-{i:03}", errors)
            self.assertEqual(errors.count("须链接实际执行记录"), 16)

    def test_screenshot_must_decode_and_explicit_viewport_uses_the_selected_tc(self):
        self.prepare_package()
        image = self.report.parent / "screenshot-manager.png"
        original = image.read_bytes()
        for content in (b"picture", original[:len(original)//2]):
            image.write_bytes(content)
            self.assertIn("不是可解码的 PNG", self.handoff(code=1))
        image.write_bytes((self.report.parent / "screenshot-reserve.png").read_bytes())
        self.assertIn("3 项", self.handoff())  # The old plan never bound this PNG to a viewport.
        plan = json.loads(self.plan.read_text())
        plan["screenshot_viewports"] = {image.name: "TC-02"}
        also_manager = next(case for case in plan["scenarios"] if case["id"] == "TC-03")
        other_view = also_manager.pop("viewport")
        self.plan.write_text(json.dumps(plan))
        self.assertIn("约定视口为 1280×800", self.handoff(code=1))
        also_manager["viewport"] = other_view
        self.plan.write_text(json.dumps(plan))
        image.write_bytes(original)
        self.assertIn("3 项", self.handoff())
        plan["screenshot_viewports"][image.name] = "TC-01"
        self.plan.write_text(json.dumps(plan))
        self.assertIn("未覆盖该截图页面", self.handoff(code=1))

    def test_external_screenshots_must_be_restored_to_the_selected_round(self):
        project = self.root
        self.root = project / "knowledge/doc/v1"
        self.root.parent.mkdir(parents=True)
        self.prepare_package()
        plan = json.loads(self.plan.read_text())
        area = "knowledge/test/evidence/design-v1"
        plan.update(evidence_dir=area, screenshot_viewports={"screenshot-manager.png": "TC-02"})
        self.plan.write_text(json.dumps(plan))
        self.assertIn(area + "/screenshot-manager.png", self.handoff(code=1))
        evidence = project / area
        evidence.mkdir(parents=True)
        for image in self.report.parent.glob("*.png"):
            image.rename(evidence / image.name)
        self.assertIn("plan_sha256=", self.handoff())
        # The approved case links both its native run and the selected round's screenshot.
        original_notes = self.report.read_text()
        image = evidence / "screenshot-manager.png"
        relative = os.path.relpath(image, self.report.parent)
        table = self.checklist().replace("[运行](checks/TC-02.json)", f"[运行](checks/TC-02.json) [截图]({relative})")
        self.report.write_text(original_notes + "\n" + table)
        self.assertIn("3 条 AC", self.handoff())
        wrong = evidence.with_name("design-v2") / image.name
        wrong.parent.mkdir()
        shutil.copyfile(image, wrong)
        self.report.write_text(self.report.read_text().replace(relative, os.path.relpath(wrong, self.report.parent)))
        self.assertIn("本轮证据目录", self.handoff(code=1))
        self.report.write_text(original_notes)
        missing = evidence / "screenshot-reserve.png"
        missing.rename(self.report.parent / missing.name)
        self.assertIn(area + "/" + missing.name, self.handoff(code=1))
        missing.symlink_to(self.report.parent / missing.name)
        self.assertIn("越出证据目录", self.handoff(code=1))
        for invalid in ("../outside", "knowledge/test/reports/run1", "knowledge/test/evidence"):
            with self.subTest(invalid=invalid):
                plan["evidence_dir"] = invalid
                self.plan.write_text(json.dumps(plan))
                self.assertNotIn("plan_sha256=", self.handoff(code=1))

    def test_cloned_package_verifies_the_signed_default_screenshots(self):
        from PIL import Image
        project = self.root / "producer"
        self.root = project / "knowledge/doc/v1"
        self.root.parent.mkdir(parents=True)
        self.prepare_package()
        area = "knowledge/test/evidence/design-v1"
        image_dir = project / area
        image_dir.mkdir(parents=True)
        for image in self.report.parent.glob("*.png"):
            image.rename(image_dir / image.name)
        plan = json.loads(self.plan.read_text())
        plan["evidence_dir"] = area
        self.plan.write_text(json.dumps(plan))
        add_prd_bindings(self.prd)
        self.report.write_text(self.report.read_text() + "\n" + self.checklist())
        seal = self.plan.with_name("acceptance-sources.sha256")
        digest = seal.read_text().strip()
        old = "hlpm-v3 " + hashlib.sha256(("hlpm-v3\0" + digest).encode()).hexdigest()
        seal.write_text(old + "\n")
        self.run_cli("acceptance_plan.py", "freeze-sources", self.plan)
        self.assertEqual(seal.read_text().strip(), old)
        self.handoff()  # Revalidate a signed v3 package without adding fields.
        self.run_cli("acceptance_plan.py", "freeze-sources", self.plan, "--renew")
        self.assertIn("screenshot-hashes", self.handoff(code=1))
        before = self.plan.read_bytes()
        printed = self.run_cli("acceptance_plan.py", "screenshot-hashes", self.plan)
        self.assertEqual(self.plan.read_bytes(), before)
        self.plan.write_text(json.dumps(plan | json.loads(printed)))
        approved = self.handoff()
        seals = dict(re.findall(r"^(plan_sha256|spec_sha256)=(\w+)$", approved, re.M))
        (project / "knowledge/.gitignore").write_text("/test/evidence/\n")
        def git(*args):
            subprocess.run(["git", "-C", str(project), *args], check=True, capture_output=True)
        git("init", "-q")
        git("add", "knowledge")
        git("-c", "user.name=QA", "-c", "user.email=qa@example.test", "commit", "-qm", "签核材料预订")
        clone = project.with_name("receiver")
        git("clone", "--quiet", "--local", str(project), str(clone))
        root = clone / "knowledge/doc/v1"
        args = ("check-handoff.py", root, "--ui", "yes", "--screenshots", "yes", "--competitive", "no",
                "--spec-sha256", seals["spec_sha256"])
        self.assertIn("--plan-sha256", self.run_cli(*args, code=1))
        args += ("--plan-sha256", seals["plan_sha256"])
        self.assertIn("缺失或为空", self.run_cli(*args, code=1))
        shutil.copytree(image_dir, clone / area)
        self.run_cli(*args)
        name = "screenshot-manager.png"
        Image.new("RGB", (1280, 800), color="red").save(clone / area / name)
        self.assertIn(name, self.run_cli(*args, code=1))
        changed = json.loads((root / self.plan.name).read_text())
        changed["screenshot_sha256"][name] = hashlib.sha256((clone / area / name).read_bytes()).hexdigest()
        (root / self.plan.name).write_text(json.dumps(changed))
        self.assertIn("plan_sha256 与产品交接基线不符", self.run_cli(*args, code=1))

    def test_customer_specified_risk_sections_accept_content_and_check_status_and_acceptance(self):
        prd = self.root / "prd.md"
        template = self.root / "outline.md"
        chapters = [f"## {number:02} 客户章节{number}" for number in range(1, 17)]
        subhead = "### 16.1 上游审批迁移风险"
        template.write_text("\n".join([*chapters, subhead]))
        bodies = ["本期沿用已确认的退款规则。"] * 16
        bodies[6] = "### BL-1 退款\n| AC | 验收点 |\n|---|---|\n| AC-1 | 空原因提交后新增记录为零 |"
        bodies[13] = "| BL | AC | 验证方式 |\n|---|---|---|\n| BL-1 | AC-1 | 查询记录数 |"
        bodies[15] = subhead + "\n| 事项 | 状态 | 负责人 | 确认节点 |\n|---|---|---|---|\n| 审批迁移 | 待确认 | 财务主管 | 联调评审会 |"
        source = "\n".join(f"{heading}\n{body}" for heading, body in zip(chapters, bodies))
        args = ("handoff_trace.py", prd, "--outline", template)
        prd.write_text(source)
        self.assertIn("1 条验收条件", self.run_cli(*args))
        for before, after, error in ((subhead, "", "16.1"), ("联调评审会", "", "确认节点"),
                                      ("BL-1 | AC-1", "BL-1 | AC-2", "第 14 章")):
            with self.subTest(error=error):
                prd.write_text(source.replace(before, after))
                self.assertIn(error, self.run_cli(*args, code=1))
        prd.write_text(source.partition(subhead)[0] + subhead + "\n不适用。")
        self.assertIn("原因", self.run_cli(*args, code=1))
        prd.write_text(source.partition(subhead)[0] + subhead + "\n不适用。原因：该审批系统本期停用。")
        self.run_cli(*args)
        template.write_text("\n".join(chapters))
        self.assertIn("指定三栏", self.run_cli(*args, code=1))
        canonical = "| 未确认需求 | 外部依赖 | 后续优化事项 |\n|---|---|---|\n| 无 | 无 | 无 |"
        prd.write_text(source.replace(bodies[15], canonical))
        self.run_cli(*args)
        template.write_text("\n".join([*chapters, subhead]))
        prd.write_text(source.replace(bodies[15], subhead + "\n" + canonical))
        self.run_cli(*args)
        prd.write_text(prd.read_text().replace("| 无 | 无 | 无 |", "| 是否迁移旧审批？ | 无 | 无 |"))
        self.assertIn("负责人", self.run_cli(*args, code=1))
        ch14 = "### 14.1 退款验收索引"
        template.write_text("\n".join([*chapters[:14], ch14, *chapters[14:], subhead]))
        deferred = source.replace(bodies[13], "测试阶段生成\n" + ch14)
        prd.write_text(deferred)
        self.run_cli(*args)
        self.assertIn("14", self.run_cli(*args, "--stage", "test", code=1))
        prd.write_text(deferred.replace(ch14, ""))
        self.assertIn("14.1", self.run_cli(*args, code=1))
        prd.write_text(deferred.replace(bodies[6], "见下章。").replace(chapters[7], chapters[7] + "\n" + bodies[6]))
        self.assertIn("第 07 章", self.run_cli(*args, code=1))
        indexed = "| BL | AC | 验证方式 | TC |\n|---|---|---|---|\n| BL-1 | AC-1 | 查询记录数 | TC-1 |"
        final = source.replace(bodies[13], ch14 + "\n" + indexed).replace(
            bodies[6], "### BL-1 退款\n| AC | 验收点 | 可追溯测试 |\n|---|---|---|\n| AC-1 | 空原因提交后新增记录为零 | TC-1 |")
        (self.root / "test-cases.md").write_text("| TC | 关联 AC | 前置条件 | 输入与操作 | 预期结果 |\n"
                                                 "|---|---|---|---|---|\n| TC-1 | AC-1 | 已开票 | 提交空原因 | 新增记录为零 |")
        prd.write_text(final)
        self.run_cli(*args, "--stage", "test")
        prd.write_text(final.replace(indexed, indexed.replace("TC-1 |", "TC-2 |")))
        self.assertIn("TC", self.run_cli(*args, "--stage", "test", code=1))

    def test_customer_directory_traces_16_real_criteria_without_relaxing_enterprise(self):
        prd = self.root / "prd.md"
        template = self.root / "customer-outline.md"
        raw = customer_prd()
        head, *chapters = re.split(r"(?=^## \d{2} )", raw, flags=re.M)
        def renumber(section, old, new):
            return re.sub(rf"^(#{{2,6}} ){old}(?=[. ])", rf"\g<1>{new}", section, flags=re.M)
        chapters[11:13] = [renumber(chapters[12], "13", "12"), renumber(chapters[11], "12", "13")]
        document = head + "".join(chapters[:16])
        titles = re.findall(r"^## \d{2} .+$|^### 12\.\d+ .+$", document, re.M)
        template.write_text("\n".join(titles))
        select = json.loads(self.run_cli("version.py", "prd-form", "existing", "--delivery", "prd",
                                         "--outline", template))
        self.assertEqual(select["chapters"], list(range(1, 17)))
        document = document.replace("<!-- hlpm:enterprise -->", select["declaration"])
        prd.write_text(document)
        self.assertIn("2 张功能卡、16 条验收条件", self.run_cli("handoff_trace.py", prd, "--outline", template))
        self.assertIn("客户目录", self.run_cli("handoff_trace.py", prd))
        self.assertIn("冲突", self.run_cli("handoff_trace.py", prd, "--enterprise", code=1))
        prd.write_text(document.replace(select["declaration"], ""))
        self.assertIn("12 UI/UX", self.run_cli("handoff_trace.py", prd, "--enterprise", code=1))
        prd.write_text(re.sub(r"^### 12\.1 .+$", "### 12.1 遗漏原条目", document, flags=re.M))
        self.assertIn("12.1", self.run_cli("handoff_trace.py", prd, code=1))


if __name__ == "__main__":
    unittest.main()
