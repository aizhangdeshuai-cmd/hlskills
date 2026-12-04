import base64
import hashlib
import json
from pathlib import Path
import subprocess
import shutil
import sys
from tempfile import TemporaryDirectory
import unittest


PRODUCT = Path(__file__).resolve().parents[1] / "hlpm"
sys.path.insert(0, str(PRODUCT))
from acceptance_plan import freeze, load_plan, scenario_viewport, verify_sources
from prototype_evidence import check_steps, plan_revision
from reference_evidence import baseline_file, check_reference_handoff, verify_manual_artifact


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class ProductReference(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.file = self.root / "acceptance-plan.json"
        self.baseline = self.put("analysis/menu-notes.md", "用演示账号打开菜单后，按 Esc 关闭。")
        self.ref = {"mode": "manual", "kind": "observation", "dimension": "interaction",
                    "origin": "订单演示 v1，2026-11-20 桌面站店员", "baseline": "analysis/menu-notes.md",
                    "sha256": digest(self.baseline)}
        self.case = {"id": "TC-1", "acs": ["AC-1"], "pages": ["menu.html"], "reference": self.ref}
        self.source = {"id": "REQ-1", "text": "采用参考菜单关闭行为", "origin": "设计确认第2条",
                       "acs": ["AC-1"], "reference_ui": True}
        self.plan = {"scope": "菜单/v1", "sources": [self.source], "scenarios": [self.case]}
        self.save()
        freeze(self.file, False)

    def put(self, name, content):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def save(self):
        self.put("acceptance-plan.json", json.dumps(self.plan))

    def test_cannot_drop_comparison_when_the_source_is_still_approved(self):
        self.case.pop("reference")
        self.save()
        with self.assertRaisesRegex(ValueError, "AC-1"):
            load_plan(self.file)
        self.source.pop("reference_ui")
        self.save()
        with self.assertRaisesRegex(ValueError, "基线"):
            verify_sources(self.file, load_plan(self.file))

    def test_project_viewport_applies_to_ui_and_a_reference_recipe_is_authoritative(self):
        self.assertIsNone(scenario_viewport(self.root, self.case))
        self.case["viewport"] = [1024, 768]
        self.save()
        case = load_plan(self.file)["scenarios"][0]
        self.assertEqual(scenario_viewport(self.root, case), [1024, 768])
        self.ref.update(mode="browser", recipe="analysis/recipe.json")
        self.put(self.ref["recipe"], json.dumps({"viewport": [375, 812]}))
        self.save()
        with self.assertRaisesRegex(ValueError, "TC-1.*不一致"):
            load_plan(self.file)
        del self.case["viewport"]
        self.assertEqual(scenario_viewport(self.root, self.case), [375, 812])
        for invalid in ([True, 768], [0, 768], "1024x768", None):
            with self.subTest(view=invalid), self.assertRaisesRegex(ValueError, "正整数"):
                scenario_viewport(self.root, {"id": "TC-2", "pages": ["store.html"], "viewport": invalid})
        with self.assertRaisesRegex(ValueError, "UI 页面"):
            scenario_viewport(self.root, {"id": "TC-3", "pages": [], "viewport": [1024, 768]})

    def test_approved_requirement_survives_dropped_prototype_or_viewport(self):
        self.case.pop("reference")
        self.source.pop("reference_ui")
        self.source["prototype_ui"] = True
        self.save()
        freeze(self.file, True)
        with self.assertRaisesRegex(ValueError, "TC-1.*prototype_match"):
            load_plan(self.file)
        self.case["prototype_match"] = {"origin": "确认记录 A-1", "recipe": "design/recipe.json",
                                        "baseline": "design/baseline.json", "sha256": "a" * 64}
        self.put("design/recipe.json", json.dumps({"viewport": [375, 812]}))
        self.save()
        self.assertEqual(scenario_viewport(self.root, load_plan(self.file)["scenarios"][0]), [375, 812])
        self.plan["scenarios"].append({"id": "TC-2", "acs": ["AC-1"], "pages": ["menu.html"], "viewport": [1024, 768]})
        self.save()
        with self.assertRaisesRegex(ValueError, "TC-2.*prototype_match"):
            load_plan(self.file)
        self.plan["scenarios"].pop()
        self.case["viewport"] = [1024, 768]
        self.save()
        with self.assertRaisesRegex(ValueError, "不一致"):
            load_plan(self.file)
        self.source.pop("prototype_ui")
        self.case.pop("prototype_match")
        self.save()
        with self.assertRaisesRegex(ValueError, "基线"):
            verify_sources(self.file, load_plan(self.file))

    def test_legacy_prototype_report_can_only_prove_its_original_default_viewport(self):
        self.ref.update(mode="browser", recipe="analysis/recipe.json")
        html = self.put("design/menu.html", "<main>菜单已关闭</main>")
        steps = self.put("design/checks/TC-1.steps", "expect-visible-text main 菜单已关闭")
        record = {"scenario": self.case, "plan_revision": plan_revision(self.plan, self.case),
                  "step_pages": ["menu.html"], "resources": {"menu.html": digest(html)},
                  "steps_sha256": digest(steps), "status": "pass"}
        design = html.parent.resolve()
        self.put(self.ref["recipe"], json.dumps({"viewport": [1280, 720]}))
        check_steps(design, self.plan, self.case, record)
        self.put(self.ref["recipe"], json.dumps({"viewport": [1024, 768]}))
        with self.assertRaisesRegex(ValueError, "1024×768"):
            check_steps(design, self.plan, self.case, record)
        check_steps(design, self.plan, self.case, {**record, "viewport": [1024, 768]})

    def test_image_cannot_close_an_unseen_behavior(self):
        self.ref["kind"] = "screenshot"
        self.save()
        with self.assertRaisesRegex(ValueError, "单张截图"):
            load_plan(self.file)
        self.ref.update(kind="observation", baseline="analysis/menu.png")
        self.baseline.rename(self.root / self.ref["baseline"])
        with self.assertRaisesRegex(ValueError, "单张静态图"):
            baseline_file(self.root, self.case)
        self.case["reference"] = {"mode": "pending", "origin": "演示首页", "reason": "缺店员角色"}
        self.save()
        with self.assertRaisesRegex(ValueError, "TC-1.*缺店员角色"):
            check_reference_handoff(self.root, load_plan(self.file))

    def test_baseline_must_be_the_reviewed_file_inside_the_package(self):
        self.baseline.write_text("改成弹窗保持展开")
        with self.assertRaisesRegex(ValueError, "证据已变"):
            baseline_file(self.root, self.case)
        self.ref["baseline"] = "../evidence/other.md"
        self.save()
        with self.assertRaisesRegex(ValueError, "相对文件路径"):
            load_plan(self.file)
        self.ref["baseline"] = "outside.md"
        (self.root / "outside.md").symlink_to(PRODUCT / "handoff-package.md")
        with self.assertRaisesRegex(ValueError, "包内证据"):
            baseline_file(self.root, self.case)

    def test_originals_and_comparison_are_verified_from_the_declared_project_paths(self):
        project = self.root
        area = "knowledge/test/evidence/v2-design"
        report = project / area / "TC-1.reference/observation.json"
        report.parent.mkdir(parents=True)
        original = project / "knowledge/test/evidence/v1-source/menu-notes.md"
        original.parent.mkdir(parents=True)
        self.baseline.rename(original)
        self.ref["baseline"] = original.relative_to(project).as_posix()
        self.plan["evidence_dir"] = area
        for package in ("docs/v2", "knowledge/doc/v2"):
            with self.subTest(package=package):
                self.root = project / package
                self.save()
                plan = load_plan(self.root / "acceptance-plan.json")
                self.assertEqual(baseline_file(self.root, self.case), original.resolve())
                proto = self.put("design/checks/TC-1.json", "当前版本操作记录")
                receipt = {"scenario": "TC-1", "status": "pass", "reviewer": "设计师", "when": "本轮",
                           "expected": "按 Esc 关闭", "actual": "已关闭", "baseline_sha256": digest(original),
                           "prototype_sha256": digest(proto)}
                self.put("design/checks/TC-1.reference/observation.json", json.dumps(receipt))
                with self.assertRaisesRegex(ValueError, "缺失"):
                    check_reference_handoff(self.root, plan)
                report.write_text(json.dumps(receipt))
                check_reference_handoff(self.root, plan)
                report.unlink()
        original.unlink()
        original.symlink_to(PRODUCT / "handoff-package.md")
        with self.assertRaisesRegex(ValueError, "实际位置"):
            baseline_file(self.root, self.case)

    def test_media_evidence_requires_matching_reference_and_actual_files(self):
        self.ref.update(kind="screenshot", dimension="appearance")
        with self.assertRaisesRegex(ValueError, "未识别为截图"):
            baseline_file(self.root, self.case)
        photo = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a2xkAAAAASUVORK5CYII=")
        self.baseline.write_bytes(photo)
        self.ref["sha256"] = digest(self.baseline)
        baseline_file(self.root, self.case)
        report = self.put("checks/manual.json", "{}")
        actual = report.with_name("current.png")
        actual.write_bytes(photo)
        with self.assertRaisesRegex(ValueError, "actual_artifact"):
            verify_manual_artifact(self.case, {}, report)
        rec = {"actual_artifact": actual.name, "actual_sha256": digest(actual)}
        verify_manual_artifact(self.case, rec, report)
        actual.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "摘要不符"):
            verify_manual_artifact(self.case, rec, report)
        rec["actual_sha256"] = digest(actual)
        with self.assertRaisesRegex(ValueError, "未识别"):
            verify_manual_artifact(self.case, rec, report)
        rec["actual_artifact"] = "../" + self.ref["baseline"]
        with self.assertRaisesRegex(ValueError, "相对文件路径"):
            verify_manual_artifact(self.case, rec, report)

    @unittest.skipUnless(shutil.which("ffprobe"), "验证短录屏需 ffprobe")
    def test_one_frame_cannot_prove_motion_on_either_side(self):
        self.ref.update(kind="recording", dimension="motion")
        report = self.put("checks/manual.json", "{}")
        clip = report.with_name("menu.gif")
        single = base64.b64decode("R0lGODlhAgACAIEAAP///wAAAAAAAAAAACH5BAAZAAAALAAAAAACAAIAAAgGAAEIBBAQADs=")
        animated = base64.b64decode("R0lGODlhAgACAIEAAP///wAAAAAAAAAAACH5BAAZAAAALAAAAAACAAIAAAgGAAEIBBAQACH5BAEZAAEALAAAAAACAAIAgf8AAAAAAAAAAAAAAAgGAAEIBBAQADs=")
        for content in (single, animated):
            self.baseline.write_bytes(content)
            self.ref["sha256"] = digest(self.baseline)
            clip.write_bytes(content)
            actual = {"actual_artifact": clip.name, "actual_sha256": digest(clip)}
            if content == single:
                with self.assertRaisesRegex(ValueError, "两帧"):
                    baseline_file(self.root, self.case)
                with self.assertRaisesRegex(ValueError, "两帧"):
                    verify_manual_artifact(self.case, actual, report)
            else:
                baseline_file(self.root, self.case)
                verify_manual_artifact(self.case, actual, report)

    def test_formal_handoff_requires_comparison_of_current_prototype(self):
        self.put("prd.md", "## BL-1 筛选菜单\n| AC | 验收点 | 可追溯测试 |\n|---|---|---|\n"
                 "| AC-1 | Esc 关闭菜单 | TC-1 |")
        self.put("test-cases.md", "| TC | 关联 AC | 前置条件 | 输入与操作 | 预期结果 |\n"
                 "|---|---|---|---|---|\n| TC-1 | AC-1 | 菜单已展开 | 按 Esc | 菜单关闭 |")
        self.put("consistency-matrix.md", "| AC | 所属 BL 及规则位置 | 设计页面或 N/A 原因 | 关联 TC | 验收方法 |\n"
                 "|---|---|---|---|---|\n| AC-1 | BL-1 | menu.html | TC-1 | 检查菜单 |\n\n"
                 "| AC | 关联 TC | 实现状态 |\n|---|---|---|\n| AC-1 | TC-1 | 待开发 |")
        self.put("non-functional-requirements.md", "桌面浏览器适配")
        self.put("handoff-self-check.md", "交互评审依据见运行记录")
        html = self.put("design/menu.html", "<main>菜单</main>")
        steps = self.put("design/checks/TC-1.steps", "expect-hidden #menu")
        self.put("design/interaction-check.md",
                 "| BL | AC | PRD 验收点 | 场景与操作 | 交互实测 | 数据实测 | 异常恢复实测 | 原型结论 | 证据 | 后续验证 |\n"
                 "|---|---|---|---|---|---|---|---|---|---|\n"
                 "| BL-1 | AC-1 | Esc 关闭菜单 | 展开后按 Esc | 菜单收起 | 不适用：此操作只切换显示 | "
                 "不适用：此步骤不触发提交 | 通过 | [TC-1](checks/TC-1.json) | 无 |\n")
        proto = self.put("design/checks/TC-1.json", json.dumps({
            "scenario": self.case, "plan_revision": plan_revision(self.plan, self.case),
            "step_pages": ["menu.html"], "resources": {"menu.html": digest(html)},
            "steps_sha256": digest(steps), "status": "pass"}))
        command = [sys.executable, PRODUCT / "check-handoff.py", self.root, "--ui", "yes",
                   "--screenshots", "no", "--competitive", "no"]

        def handoff(code, expected):
            run = subprocess.run(command, text=True, capture_output=True)
            self.assertEqual(run.returncode, code, run.stdout + run.stderr)
            self.assertIn(expected, run.stdout + run.stderr)

        handoff(1, "TC-1.reference/observation.json")
        receipt = {"scenario": "TC-1", "status": "pass", "reviewer": "产品 A", "when": "2026-11-20",
                   "expected": "按 Esc 后关闭", "actual": "面板已关闭", "baseline_sha256": digest(self.baseline),
                   "prototype_sha256": digest(proto)}
        name = "design/checks/TC-1.reference/observation.json"
        self.put(name, json.dumps(receipt))
        handoff(0, "plan_sha256=")
        receipt["status"] = "fail"
        self.put(name, json.dumps(receipt))
        handoff(1, "人工对照记录")
        receipt["status"] = "pass"
        self.put(name, json.dumps(receipt))
        proto.write_text(proto.read_text() + "\n")
        handoff(1, "原型运行记录已变")


if __name__ == "__main__":
    unittest.main()
