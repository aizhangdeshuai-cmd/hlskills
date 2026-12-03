"""Offline replay checks for candidate acceptance against a separately approved UI observation."""
import base64
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "browser_tools"))
try:
    import reference_check as check
finally:
    sys.path.pop(0)


PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a2xkAAAAASUVORK5CYII=")
SHA = "b" * 40


class UIReference(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.recipe = self.root / "recipe.json"
        self.plan = {"scope": "订单/v1", "tc": "TC-01", "viewport": [1, 1],
                     "elements": {"menu": "#menu", "trigger": {"reference": "#open", "candidate": "#filter"}},
                     "steps": [{"action": ["click", "trigger"]}, {"name": "打开", "element": "menu", "visible": True,
                               "box": {"x": 2, "relative_to": "trigger"}},
                               {"action": ["press", "Escape"]}, {"name": "关闭", "element": "menu", "visible": False},
                               {"name": "焦点", "element": "trigger", "focused": True}]}
        self.recipe.write_text(json.dumps(self.plan))
        self.entry = self.root / "menu.html"
        self.entry.write_text("<button>菜单</button>")
        self.css = self.root / "menu.css"
        self.css.write_text("button { color: blue }")
        self.baseline = self.observe("baseline", [{"visible": True, "box.x": 0}, {"visible": False}, {"focused": True}])
        self.approved = check.digest(self.baseline)

    def observe(self, name, readings):
        folder = self.root / name
        folder.mkdir(exist_ok=True)
        states = []
        for i, (label, values) in enumerate(zip(("打开", "关闭", "焦点"), readings), 1):
            screenshot = folder / f"state-{i:03}.png"
            screenshot.write_bytes(PNG)
            states.append({"name": label, "present": True, "values": values, "screenshot": screenshot.name,
                           "sha256": check.digest(screenshot)})
        record = {"kind": check.BASELINE if name == "baseline" else check.COMPARISON,
                  "tc": "TC-01", "scope": self.plan["scope"], "contract": "../recipe.json",
                  "contract_sha256": check.digest(self.recipe), "states": states, "differences": []}
        if name != "baseline":
            record.update(baseline="../baseline/observation.json", baseline_sha256=self.approved, revision=SHA,
                          target_file="../menu.html", resources={"../menu.html": check.digest(self.entry),
                                                               "../menu.css": check.digest(self.css)})
        report = folder / "observation.json"
        report.write_text(json.dumps(record))
        return report

    def verify(self, path, **kwargs):
        args = dict(tc="TC-01", scope="订单/v1", revision=SHA)
        return check.verify_report(path, self.approved, **(args | kwargs))

    def test_capture_coverage_reports_only_contracted_dimensions_for_each_observed_state(self):
        opening = self.plan["steps"][1]
        opening.update(css=["border-radius"], screenshot="exact")
        self.recipe.write_text(json.dumps(self.plan))
        readings = [{"visible": True, "box.x": 0, "css.border-radius": "8px"},
                    {"visible": False}, {"focused": True}]
        self.observe("baseline", readings)
        command = [sys.executable, "-S", check.__file__, "coverage", self.recipe, self.baseline]
        report = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual(report.returncode, 0, report.stderr)
        self.assertEqual(report.stdout.splitlines(), [
            "TC-01 · 1×1 · 已采集 3 个检查点 · 契约约定 1 个整屏像素对照",
            "旧观察未记录渲染环境，按原有像素契约核验",
            "打开 · visible, css.border-radius, box.x, 整屏像素",
            "关闭 · visible", "焦点 · focused"])
        (self.baseline.parent / "state-003.png").write_bytes(b"edited")
        invalid = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual(invalid.returncode, 2)
        self.assertIn("截图不完整或已变更", invalid.stderr)
        self.assertEqual(invalid.stdout, "")

    def test_relative_geometry_esc_and_focus_are_separate_observable_requirements(self):
        candidate = self.observe("candidate", [{"visible": True, "box.x": 260}, {"visible": True}, {"focused": False}])
        differences = self.verify(candidate, target=self.entry)
        self.assertEqual(len(differences), 3)
        self.assertIn("260", differences[0])
        self.assertIn("关闭", differences[1])
        self.assertIn("焦点", differences[2])
        candidate = self.observe("candidate", [{"visible": True, "box.x": 2}, {"visible": False}, {"focused": True}])
        self.assertEqual(self.verify(candidate), [])

    def test_scope_conditions_and_both_original_and_candidate_evidence_must_match(self):
        candidate = self.observe("candidate", [{"visible": True, "box.x": 1}, {"visible": False}, {"focused": True}])
        for override in ({"revision": "a" * 40}, {"scope": "另一项目"}, {"tc": "TC-02"},
                         {"target": self.root / "other.html"}, {"baseline_path": candidate},
                         {"contract_path": self.root / "other.json"}):
            with self.subTest(override=override), self.assertRaises(ValueError):
                self.verify(candidate, **override)
        self.css.write_text("button { color: red }")
        with self.assertRaisesRegex(ValueError, "menu.css"):
            self.verify(candidate, target=self.entry)
        self.baseline.with_name("state-001.png").write_bytes(b"new")
        with self.assertRaisesRegex(ValueError, "截图"):
            self.verify(candidate)
        self.baseline.with_name("state-001.png").write_bytes(PNG)
        candidate.with_name("state-002.png").unlink()
        with self.assertRaises(ValueError):
            self.verify(candidate)

    def test_prototype_resources_and_screenshots_resolve_inside_the_delivered_directories(self):
        candidate = self.observe("candidate", [{"visible": True, "box.x": 1}, {"visible": False}, {"focused": True}])
        self.assertEqual(self.verify(candidate, target=self.entry, resource_root=self.root), [])
        outside = TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        external_file = Path(outside.name) / "style.css"
        external_file.write_bytes(self.css.read_bytes())
        self.css.unlink()
        self.css.symlink_to(external_file)
        with self.assertRaisesRegex(ValueError, "越出设计目录"):
            self.verify(candidate, target=self.entry, resource_root=self.root)
        shot = candidate.with_name("state-001.png")
        external_shot = Path(outside.name) / "state-001.png"
        external_shot.write_bytes(shot.read_bytes())
        shot.unlink()
        shot.symlink_to(external_shot)
        with self.assertRaisesRegex(ValueError, "截图不在报告目录"):
            self.verify(candidate)

    def test_cannot_shrink_observation_after_approval(self):
        candidate = self.observe("candidate", [{"visible": True, "box.x": 1}, {"visible": False}, {"focused": True}])
        data = check.load(candidate)
        del data["states"][0]["values"]["box.x"]
        candidate.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, "读数"):
            self.verify(candidate)
        del self.plan["steps"][1]["box"]
        self.recipe.write_text(json.dumps(self.plan))
        with self.assertRaisesRegex(ValueError, "契约"):
            self.verify(candidate)

    def test_unmapped_selectors_and_unmeasured_checkpoints_are_rejected(self):
        mapped = check.selectors_for(self.plan, "candidate", {"trigger": "#prototype-trigger"})
        self.assertEqual(mapped["trigger"], "#prototype-trigger")
        with self.assertRaises(ValueError):
            check.selectors_for(self.plan, "candidate", {"wrong": "#other"})
        self.plan["steps"][-1] = {"name": "无测量", "element": "trigger"}
        self.recipe.write_text(json.dumps(self.plan))
        with self.assertRaisesRegex(ValueError, "缺少验收维度"):
            check.recipe(self.recipe)

    def test_value_matching_keeps_actual_input_out_of_the_report(self):
        self.plan["steps"][1] = {"name": "打开", "element": "menu", "value": "done", "checked": True}
        self.recipe.write_text(json.dumps(self.plan))
        self.baseline = self.observe("baseline", [{"value": True, "checked": True},
                                                 {"visible": False}, {"focused": True}])
        self.approved = check.digest(self.baseline)
        candidate = self.observe("candidate", [{"value": False, "checked": False},
                                               {"visible": False}, {"focused": True}])
        self.assertEqual(len(self.verify(candidate)), 2)
        candidate = self.observe("candidate", [{"value": "actual-private-value", "checked": True},
                                               {"visible": False}, {"focused": True}])
        self.assertNotIn("actual-private-value", str(self.verify(candidate)))

    def test_explicitly_followed_brand_color_is_compared(self):
        self.plan["steps"][1] = {"name": "打开", "element": "menu", "css": ["background-color"]}
        self.recipe.write_text(json.dumps(self.plan))
        self.baseline = self.observe("baseline", [{"css.background-color": "rgb(22, 93, 255)"},
                                                 {"visible": False}, {"focused": True}])
        self.approved = check.digest(self.baseline)
        candidate = self.observe("candidate", [{"css.background-color": "rgb(176, 58, 40)"},
                                               {"visible": False}, {"focused": True}])
        self.assertIn("background-color", self.verify(candidate)[0])

    def test_formal_qa_recomputes_browser_evidence_for_its_candidate(self):
        case = {"id": "TC-01", "pages": ["menu.html"], "acs": ["AC-01"], "visual_only": True,
                "reference": {"mode": "browser", "origin": "订单展示环境",
                              "baseline": "baseline/observation.json", "sha256": self.approved,
                              "recipe": "recipe.json", "adaptation": "沿用项目色"}}
        plan = self.root / "acceptance-plan.json"
        plan.write_text(json.dumps({"scope": self.plan["scope"], "scenarios": [case],
                                    "sources": [{"id": "REQ-01", "origin": "已审订单需求", "text": "菜单对齐并支持 Esc",
                                                 "reference_ui": True, "acs": ["AC-01"]}]}))
        manifest = self.root / "run.json"
        manifest.write_text(json.dumps({"scope": self.plan["scope"], "reports": ["candidate/observation.json"]}))
        cli = Path(__file__).resolve().parents[1] / "hltest/qa-score.py"
        for left, revision, code, status in [(0, SHA, 0, "passed"), (260, SHA, 1, "failed"),
                                              (0, "f" * 40, 1, "invalid_evidence")]:
            with self.subTest(left=left, revision=revision):
                self.observe("candidate", [{"visible": True, "box.x": left}, {"visible": False}, {"focused": True}])
                run = subprocess.run([sys.executable, cli, manifest, "--plan", plan, "--plan-sha256",
                                      check.digest(plan), "--candidate", revision], capture_output=True, text=True)
                self.assertEqual(run.returncode, code, run.stderr or run.stdout)
                report = json.loads(run.stdout)
                self.assertEqual(report[status], ["TC-01"])
                self.assertEqual(report["reference_checks"]["TC-01"]["status"], status)

        self.plan["steps"][1]["screenshot"] = "exact"
        self.recipe.write_text(json.dumps(self.plan))
        self.observe("baseline", [{"visible": True, "box.x": 0}, {"visible": False}, {"focused": True}])
        environment = {"locale": "zh-CN", "channel": "chrome", "dpr": 1, "viewport": [1, 1],
                       "browser_version": "120.0", "platform": "test",
                       "fonts": {family: ["sample"] for family in check.FONT_PROBES}}
        self.baseline.write_text(json.dumps({**check.load(self.baseline), "pixel_environment": environment}))
        self.approved = check.digest(self.baseline)
        package = json.loads(plan.read_text())
        package["scenarios"][0]["reference"]["sha256"] = self.approved
        plan.write_text(json.dumps(package))
        for focused, status in [(True, "invalid_evidence"), (False, "failed")]:
            with self.subTest(focused=focused):
                candidate = self.observe("candidate", [{"visible": True, "box.x": 0}, {"visible": False},
                                                        {"focused": focused}])
                candidate.write_text(json.dumps({**check.load(candidate),
                                                 "pixel_environment": {**environment, "locale": "en-US"}}))
                command = [sys.executable, cli, manifest, "--plan", plan, "--plan-sha256",
                           check.digest(plan), "--candidate", SHA]
                run = subprocess.run(command, capture_output=True, text=True)
                self.assertEqual(run.returncode, 1, run.stderr + run.stdout)
                report = json.loads(run.stdout)
                self.assertEqual(report[status], ["TC-01"])
                self.assertEqual(report["reference_checks"]["TC-01"]["status"], status)
                summary = subprocess.run([*command, "--summary"], capture_output=True, text=True)
                self.assertIn("整屏像素不可判定 · locale", summary.stdout)
                self.assertEqual("焦点 · focused" in summary.stdout, not focused)

    def test_confirmed_prototype_and_competitor_are_independent_candidate_requirements(self):
        # Competitor and approved project design have different menu offsets on the same TC.
        design = self.root / "design"
        design.mkdir()
        prototype = design / "menu.html"
        prototype.write_text("<button>已确认的菜单</button>")
        style = design / "menu.css"
        style.write_text(".menu { left: 6px; }")
        own_dir = design / "checks" / "approved"
        own_dir.mkdir(parents=True)
        own_path = own_dir / "observation.json"
        own = check.load(self.baseline)
        own.update(prototype=True, contract="../../../recipe.json", target_file="../../menu.html",
                   resources={"../../menu.html": check.digest(prototype), "../../menu.css": check.digest(style)})
        own["states"][0]["values"]["box.x"] = 6
        own_path.write_text(json.dumps(own))
        for shot in self.baseline.parent.glob("*.png"):
            (own_dir / shot.name).write_bytes(shot.read_bytes())
        case = {"id": "TC-01", "pages": ["menu.html"], "acs": ["AC-1"], "visual_only": True, "prototype_match": {
            "origin": "产品确认记录 M-17", "recipe": "recipe.json",
            "baseline": "design/checks/approved/observation.json", "sha256": check.digest(own_path)}}
        source = {"id": "REQ-1", "origin": "需求单 §2", "text": "还原确认的菜单", "acs": ["AC-1"], "prototype_ui": True}
        plan = {"scope": self.plan["scope"], "scenarios": [case], "sources": [source]}
        plan_path = self.root / "acceptance-plan.json"
        manifest = self.root / "runs.json"
        qa = Path(__file__).resolve().parents[1] / "hltest/qa-score.py"

        def accept(reports, code):
            plan_path.write_text(json.dumps(plan))
            manifest.write_text(json.dumps({"scope": plan["scope"], "reports": reports}))
            result = subprocess.run([sys.executable, qa, manifest, "--plan", plan_path, "--plan-sha256",
                                     check.digest(plan_path), "--candidate", SHA], text=True, capture_output=True)
            self.assertEqual(result.returncode, code, result.stderr + result.stdout)
            return json.loads(result.stdout)

        original = self.observe("competitor-run", [{"visible": True, "box.x": 0}, {"visible": False}, {"focused": True}])
        actual = self.observe("project-run", [{"visible": True, "box.x": 6}, {"visible": False}, {"focused": True}])
        candidate = check.load(actual)
        candidate.update(baseline="../design/checks/approved/observation.json", baseline_sha256=check.digest(own_path))
        actual.write_text(json.dumps(candidate))
        reports = [actual.relative_to(self.root).as_posix()]
        self.assertEqual(accept(reports, 0)["prototype_checks"]["TC-01"]["status"], "passed")
        for artifact in (self.entry, self.css):
            with self.subTest(changed=artifact.name):
                content = artifact.read_bytes()
                artifact.write_bytes(b"replacement under the same commit")
                result = accept(reports, 1)
                self.assertEqual(result["invalid_evidence"], ["TC-01"])
                self.assertIn(artifact.name, str(result["report_errors"]))
                artifact.write_bytes(content)
        local = {k: v for k, v in candidate.items() if k not in ("resources", "target_file")}
        actual.write_text(json.dumps({**local, "source": self.entry.name}))
        self.assertIn("本地候选", str(accept(reports, 1)["report_errors"]))
        actual.write_text(json.dumps({**local, "source": "https://example.test/menu"}))
        self.assertEqual(accept(reports, 0)["passed"], ["TC-01"])
        actual.write_text(json.dumps(candidate))
        sys.path.insert(0, str(qa.parent.parent / "hlpm"))
        try:
            from reference_evidence import check_reference_handoff
        finally:
            sys.path.pop(0)
        check_reference_handoff(self.root, plan)
        style.write_text(".menu { left: -6px; }")
        with self.assertRaisesRegex(ValueError, "menu.css"):
            check_reference_handoff(self.root, plan)
        style.write_text(".menu { left: 6px; }")
        with TemporaryDirectory() as new_workspace:
            moved = Path(new_workspace) / "交付包"
            shutil.copytree(self.root, moved)
            result = subprocess.run([sys.executable, qa, moved / manifest.name, "--plan", moved / plan_path.name,
                                     "--plan-sha256", check.digest(plan_path), "--candidate", SHA],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        candidate["target_file"] = "../design/menu.html"
        actual.write_text(json.dumps(candidate))
        self.assertIn("候选报告测试了产品原型", str(accept(reports, 1)["report_errors"]))
        candidate["target_file"] = "../menu.html"
        candidate["states"][0]["values"]["box.x"] = 0
        actual.write_text(json.dumps(candidate))
        self.assertEqual(accept(reports, 1)["failed"], ["TC-01"])
        summary = subprocess.run([sys.executable, qa, manifest, "--plan", plan_path, "--plan-sha256",
                                  check.digest(plan_path), "--candidate", SHA, "--summary"], capture_output=True, text=True)
        self.assertEqual(summary.returncode, 1, summary.stderr)
        self.assertIn("确认原型有 1 项差异，首项为 打开 · box.x", summary.stdout)
        candidate["states"][0]["values"]["box.x"] = 6
        actual.write_text(json.dumps(candidate))
        source["reference_ui"] = True
        case["reference"] = {"mode": "browser", "origin": "竞品菜单", "recipe": "recipe.json",
                             "baseline": "baseline/observation.json", "sha256": self.approved}
        reports.append(original.relative_to(self.root).as_posix())
        self.assertEqual(accept(reports, 0)["passed"], ["TC-01"])
        self.assertEqual(accept(reports[:1], 1)["reference_checks"]["TC-01"]["status"], "not_run")
        self.assertEqual(accept(reports[1:], 1)["prototype_checks"]["TC-01"]["status"], "not_run")
        style.write_text(".menu { left: 7px; }")
        self.assertIn("menu.css", str(accept(reports, 1)["report_errors"]))

    def test_formal_qa_requires_each_planned_viewport_on_its_own_candidate_case(self):
        plan = self.root / "acceptance-plan.json"
        plan.write_text(json.dumps({"scope": "导出订单", "sources": [
            {"id": "REQ-1", "origin": "门店终端和桌面", "text": "均能导出", "acs": ["AC-1"]}],
            "scenarios": [{"id": "TC-1", "pages": ["orders.html"], "acs": ["AC-1"], "viewport": [1024, 768]},
                          {"id": "TC-2", "pages": ["orders.html"], "acs": ["AC-1"], "viewport": [1280, 720]}]}))
        manifest = self.root / "run.json"
        manifest.write_text(json.dumps({"scope": "导出订单", "reports": ["run.xml"]}))
        cli = Path(__file__).resolve().parents[1] / "hltest/qa-score.py"
        cmd = [sys.executable, cli, manifest, "--plan", plan, "--plan-sha256", check.digest(plan), "--candidate", SHA]
        native = self.root / "run.xml"
        suite = (f'<testsuite><properties><property name="revision" value="{SHA}"/>'
                 '<property name="scope" value="导出订单"/><property name="viewport" value="1280x720"/></properties>'
                 '<testcase name="TC-1">{}</testcase><testcase name="TC-2"/></testsuite>')
        native.write_text(suite.format(""))
        wrong = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(wrong.returncode, 1, wrong.stderr)
        result = json.loads(wrong.stdout)
        self.assertEqual(result["invalid_evidence"], ["TC-1"])
        self.assertEqual(result["passed"], ["TC-2"])
        native.write_text(suite.format('<properties><property name="viewport" value="1024x768"/></properties>'))
        good = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(good.returncode, 0, good.stderr + good.stdout)

        def testcase(name, viewport=None):
            view = f'<property name="viewport" value="{viewport}"/>' if viewport else ""
            return (f'<testcase classname="orders" name="{name}"><properties>'
                    f'<property name="scenario" value="TC-1"/>{view}</properties></testcase>')

        # No suite viewport: the service-level test shares the TC but exercises no browser.
        base = suite.format("").replace('<property name="viewport" value="1280x720"/>', "")
        base = base.replace('<testcase name="TC-2"/>', '<testcase name="TC-2"><properties>'
                            '<property name="viewport" value="1280x720"/></properties></testcase>')
        runs = testcase("test_menu", "1024x768") + testcase("test_export", "1280x720") + testcase("test_api")
        for extra, expected in [("", 1), (testcase("test_export", "1024x768"), 0)]:
            with self.subTest(export_at_required_size=bool(extra)):
                native.write_text(base.replace('<testcase name="TC-1"></testcase>', runs + extra))
                execution = subprocess.run(cmd, capture_output=True, text=True)
                self.assertEqual(execution.returncode, expected, execution.stderr + execution.stdout)
                if expected:
                    report = json.loads(execution.stdout)
                    self.assertEqual(report["invalid_evidence"], ["TC-1"])
                    self.assertIn("test_export", " ".join(report["report_errors"]))

        manual = {"id": "TC-1", "status": "pass", "executor": "店员", "when": "2026-11-23",
                  "expected": "导出完成", "actual": "终端显示导出完成"}
        native.write_text(suite.format("").replace('<testcase name="TC-1"></testcase>', ''))
        manifest.write_text(json.dumps({"scope": "导出订单", "reports": ["run.xml", "manual.json"]}))
        for viewport, code in [(None, 1), ("1024x768", 0)]:
            manual["viewport"] = viewport
            (self.root / "manual.json").write_text(json.dumps({"kind": "manual", "revision": SHA,
                "scope": "导出订单", "records": [manual]}))
            run = subprocess.run(cmd, capture_output=True, text=True)
            self.assertEqual(run.returncode, code, run.stderr + run.stdout)


if __name__ == "__main__":
    unittest.main()
