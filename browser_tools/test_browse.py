"""Offline acceptance test: runs a real, isolated Chromium on a local fixture."""
from functools import partial
from http.server import BaseHTTPRequestHandler, SimpleHTTPRequestHandler, ThreadingHTTPServer
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from threading import Thread
import unittest


SCRIPT = Path(__file__).resolve().with_name("browse.py")


class BrowserWorkflow(unittest.TestCase):
    def test_canary_samples_retain_screenshots_from_each_round(self):
        guide = SCRIPT.parents[1] / "hldeploy/SKILL.md"
        example, = [code for code in re.findall(r"```sh\n(.*?)\n```", guide.read_text(), re.S)
                    if "HEALTH_DETAIL_URL" in code]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "health").write_text("ok")
            (root / "detail").write_text('{"dependencies":{"database":"ready","cache":"ready"}}')
            handler = partial(SimpleHTTPRequestHandler, directory=tmp)
            with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
                Thread(target=server.serve_forever, daemon=True).start()
                url = f"http://127.0.0.1:{server.server_port}"
                env = dict(os.environ, HEALTH_URL=url + "/health", HEALTH_DETAIL_URL=url + "/detail",
                           CANARY_URL=url + "/orders.html", BROWSER_TOOLS_DIR=str(SCRIPT.parent),
                           RELEASE_SHA="b" * 40, PATH=str(Path(sys.executable).parent) + os.pathsep + os.environ["PATH"])
                evidence = root / "knowledge/test/evidence"
                previous = {}
                try:
                    for color in ("blue", "green"):
                        (root / "orders.html").write_text(
                            f'<link rel="icon" href="data:,"><style>body{{background:{color}}}</style><main>Orders</main>')
                        run = subprocess.run(["sh", "-c", example], cwd=root, env=env, text=True, capture_output=True)
                        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
                        current = {p: p.read_bytes() for p in evidence.rglob("*.png")}
                        fresh = current.keys() - previous.keys()
                        self.assertEqual(len(fresh), 3, "each sample must get its own three screenshots")
                        for path, original in previous.items():
                            self.assertEqual(current[path], original, "an earlier report must still resolve to its original image")
                        directory, = {p.parent for p in fresh}
                        self.assertIn(str(directory.relative_to(root)), run.stdout)
                        previous = current
                    for directory in {p.parent for p in previous}:
                        self.assertEqual((directory / "revision.txt").read_text().strip(), env["RELEASE_SHA"])
                finally:
                    server.shutdown()

    def test_appointment_demo_on_a_phone_saves_once_and_can_be_restarted(self):
        from playwright.sync_api import expect, sync_playwright

        demo = SCRIPT.parents[1] / "hlpm/examples/appointment-reschedule/design/appointment.html"
        with sync_playwright() as pw, pw.chromium.launch() as browser:
            page = browser.new_page(viewport={"width": 375, "height": 812}, offline=True)
            page.goto(demo.as_uri())
            expect(page.locator("#review")).to_be_hidden()
            cards = page.locator(".details > .card")
            self.assertGreater(cards.nth(1).bounding_box()["y"], cards.first.bounding_box()["y"])
            self.assertLessEqual(page.locator("html").evaluate("el => el.scrollWidth"), 375)
            page.get_by_role("button", name="调整时间").click()
            box = page.get_by_role("dialog").bounding_box()
            self.assertGreaterEqual(box["x"], 16)
            self.assertLessEqual(box["x"] + box["width"], 359)
            page.get_by_role("radio", name="15:00").check()
            page.get_by_role("button", name="保存改期").dblclick()
            expect(page.get_by_role("dialog")).to_be_hidden()
            expect(page.locator("#change-count")).to_have_text("1 次")
            page.reload()
            expect(page.locator("#booked-time")).to_have_text("15:00")
            page.goto(demo.as_uri() + "?bl-review=1")
            expect(page.get_by_role("link", name="查看 BL-1 交互与验收")).to_be_visible()
            page.get_by_role("link", name="重新开始演示").click()
            expect(page.locator("#change-count")).to_have_text("0 次")
            expect(page.locator("#booked-time")).to_have_text("13:30")
            expect(page.locator("#review")).to_be_hidden()

    def test_appointment_sample_replays_prd_and_distinguishes_layout_and_business_drift(self):
        example = SCRIPT.parents[1] / "hlpm/examples/appointment-reschedule"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            package = root / "sample"
            shutil.copytree(example, package)
            prototype = package / "design/appointment.html"
            recipe = prototype.parent / "checks/TC-01.recipe.json"
            script = SCRIPT.with_name("reference_check.py")

            def run(command, *args, code=0):
                result = subprocess.run([sys.executable, command, *args], capture_output=True, text=True)
                self.assertEqual(result.returncode, code, result.stdout + result.stderr)
                return result.stdout

            run(SCRIPT.parents[1] / "hlpm/prototype_evidence.py", "run", package, "TC-01")
            evidence = json.loads((recipe.parent / "TC-01.json").read_text())
            self.assertEqual(evidence["status"], "pass")
            self.assertEqual(evidence["viewport"], [1024, 768])
            self.assertIn("appointment.html", evidence["resources"])
            approved = recipe.parent / "approved"
            run(script, "capture", recipe, prototype, approved, "--prototype")
            baseline = approved / "observation.json"

            # A standalone signed candidate plan uses the same per-AC mapping as the published example.
            plan_path = package / "acceptance-plan.json"
            plan = json.loads(plan_path.read_text())
            plan["sources"][0]["prototype_ui"] = True
            outcomes = json.loads((recipe.parent / "TC-01.business.json").read_text())
            self.assertLessEqual({"取消后预约不变", "取消按钮保留原预约"}, set(outcomes["AC-01"]))
            self.assertLessEqual({"冲突原因", "冲突没有改期", "重新选择后可保存"}, set(outcomes["AC-02"]))
            self.assertLessEqual({"成功后时间", "成功后历史", "双击只写入一次", "刷新后时间",
                                  "重开默认新的预约时间"}, set(outcomes["AC-03"]))
            plan["scenarios"][0]["prototype_match"] = {
                "origin": "本次测试采集的原型基线",
                "recipe": str(recipe.relative_to(package)), "baseline": str(baseline.relative_to(package)),
                "sha256": hashlib.sha256(baseline.read_bytes()).hexdigest(),
                "business_checkpoints": outcomes,
            }
            plan_path.write_text(json.dumps(plan))
            revision = "a" * 40

            def score(directory, code):
                manifest = root / "manifest.json"
                manifest.write_text(json.dumps({"scope": plan["scope"], "reports": [directory + "/observation.json"]}))
                result = run(SCRIPT.parents[1] / "hltest/qa-score.py", manifest, "--plan", plan_path,
                             "--plan-sha256", hashlib.sha256(plan_path.read_bytes()).hexdigest(),
                             "--candidate", revision, code=code)
                return json.loads(result)

            source = prototype.read_text()
            candidate = root / "candidate.html"
            # A separately integrated header and trigger can still render and behave identically.
            equivalent = source.replace('<div class="page-head">', '<section class="page-head">')
            equivalent = equivalent.replace('</b></p></div>', '</b></p></section>')
            equivalent = equivalent.replace('"reschedule"', '"move-time"').replace("'reschedule'", "'move-time'")
            candidate.write_text(equivalent)
            mapping = root / "selectors.json"
            mapping.write_text(json.dumps({"trigger": "#move-time"}))
            options = ["--baseline", baseline, "--selectors", mapping, "--revision", revision]
            run(script, "compare", recipe, candidate, root / "matching", *options)
            self.assertEqual(score("matching", 0)["passed"], ["TC-01"])

            for name, before, after, checkpoint in (
                ("history", "byId('history-line').textContent =", "byId('history-line').dataset.stale =",
                 "成功后历史 · text"),
                ("keyboard", 'id="move-time"', 'id="move-time" tabindex="-1"', "键盘到达调整入口 · focused"),
            ):
                with self.subTest(name=name):
                    self.assertIn(before, equivalent)
                    candidate.write_text(equivalent.replace(before, after))
                    mismatch = run(script, "compare", recipe, candidate, root / name, *options, code=1)
                    self.assertIn(checkpoint, mismatch)
                    self.assertEqual(score(name, 1)["failed"], ["TC-01"])
            wrong_name = equivalent.replace('id="move-time"', 'id="move-time" aria-label="取消预约"')
            candidate.write_text(wrong_name.replace('id="save"', 'id="save" role="switch"'))
            semantics = run(script, "compare", recipe, candidate, root / "wrong-semantics", *options, code=1)
            self.assertIn("调整时间入口 · accessible_name", semantics)
            self.assertIn("未更改时禁止保存 · role", semantics)
            self.assertNotIn("screenshot：", semantics)
            changed = equivalent.replace("</style>", "#time-dialog { border-radius: 0; }</style>")
            changed = changed.replace("byId('booked-time').textContent = time", "byId('booked-time').textContent = '13:30'")
            candidate.write_text(changed)
            differences = run(script, "compare", recipe, candidate, root / "drift", *options, code=1)
            self.assertIn("时段弹窗 · css.border-radius", differences)
            self.assertIn("成功后时间 · text", differences)
            self.assertIn("刷新后时间 · text", differences)

    def test_reference_comparison_checks_menu_position_escape_and_focus_across_implementations(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = """<button id="open">操作</button><button hidden id="menu">导出订单</button>
              <style>#menu{position:absolute;left:40px;top:60px;background:blue}</style>
              <script>const trigger=document.querySelector('#open'), menu=document.querySelector('#menu');
              trigger.onclick=()=>{menu.hidden=false;menu.focus()};
              menu.onkeydown=e=>{if(e.key==='Escape'){menu.hidden=true;trigger.focus()}}</script>"""
            (root / "reference.html").write_text(source)
            (root / "bad.html").write_text(source.replace("40px", "300px").replace("e.key==='Escape'", "false"))
            (root / "branded.html").write_text(source.replace("blue", "red").replace("open", "filter"))
            (root / "mapping.json").write_text(json.dumps({"trigger": "#filter"}))
            plan = {"scope": "订单/v1", "tc": "TC-01", "viewport": [400, 300],
                    "elements": {"trigger": "#open", "menu": "#menu"}, "steps": [
                        {"action": ["click", "trigger"]},
                        {"name": "展开", "element": "menu", "visible": True, "focused": True,
                         "box": {"relative_to": "trigger", "x": 2, "width": 2}},
                        {"action": ["press", "Escape"]}, {"name": "关闭", "element": "menu", "visible": False},
                        {"name": "焦点归还", "element": "trigger", "focused": True}]}
            (root / "recipe.json").write_text(json.dumps(plan))

            def execute(mode, target, output, *options):
                return subprocess.run([sys.executable, SCRIPT.with_name("reference_check.py"), mode,
                                       "recipe.json", target, output, *options], cwd=root, capture_output=True, text=True)

            baseline = execute("capture", "reference.html", "ref")
            self.assertEqual(baseline.returncode, 0, baseline.stderr)
            reference = ("--baseline", "ref/observation.json")
            wrong = execute("compare", "bad.html", "wrong", *reference)
            self.assertEqual(wrong.returncode, 1, wrong.stderr)
            for difference in ("展开 · box.x", "关闭 · visible", "焦点归还 · focused"):
                self.assertIn(difference, wrong.stdout)
            branded = execute("compare", "branded.html", "current", *reference, "--selectors", "mapping.json")
            self.assertEqual(branded.returncode, 0, branded.stderr)
            unavailable = execute("capture", "http://127.0.0.1:1/menu?token=private-query", "unavailable")
            self.assertEqual(unavailable.returncode, 2)
            self.assertIn("打开目标页", unavailable.stderr)
            self.assertNotIn("private-query", unavailable.stderr)
            self.assertFalse((root / "unavailable/observation.json").exists())

    def test_export_must_be_clickable_at_the_viewport_in_the_approved_recipe(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            checks = root / "design/checks"
            checks.mkdir(parents=True)
            page = """<button id="toggle" onclick="menu.hidden=false">操作</button>
              <div id="menu" hidden style="position:relative;width:120px">
                <button id="export" onclick="done.hidden=false">导出</button></div>
              <output id="done" hidden>导出完成</output>"""
            reference = root / "reference.html"
            reference.write_text(page)
            candidate = root / "design/orders.html"
            candidate.write_text(page + """<style>@media (min-width:1000px) and (max-width:1100px) {
                #menu::after {content:'';position:absolute;inset:0;background:white}
              }</style>""")
            recipe = {"scope": "门店订单", "tc": "TC-1", "viewport": [1024, 768],
                      "elements": {key: "#" + key for key in ("toggle", "export", "done")},
                      "steps": [{"name": "尚未导出", "element": "done", "visible": False},
                                {"action": ["click", "toggle"]}, {"action": ["click", "export"]},
                                {"name": "导出完成", "element": "done", "visible": True}]}
            contract = root / "recipe.json"
            contract.write_text(json.dumps(recipe))
            script = SCRIPT.with_name("reference_check.py")
            captured = subprocess.run([sys.executable, script, "capture", contract, reference, root / "baseline"],
                                      capture_output=True, text=True)
            self.assertEqual(captured.returncode, 0, captured.stderr)
            comparison = subprocess.run([sys.executable, script, "compare", contract, candidate, root / "candidate",
                                         "--baseline", root / "baseline/observation.json"], capture_output=True, text=True)
            self.assertEqual(comparison.returncode, 2, comparison.stdout + comparison.stderr)
            self.assertIn("第 3 步 click export", comparison.stderr)
            self.assertFalse((root / "candidate/observation.json").exists())

            case = {"id": "TC-1", "acs": ["AC-1"], "pages": ["orders.html"]}
            plan = {"scope": recipe["scope"], "sources": [], "scenarios": [case]}
            (checks / "TC-1.steps").write_text("click #toggle\nclick #export\nexpect-visible-text #done 导出完成\n")

            def prototype(expected_code):
                (root / "acceptance-plan.json").write_text(json.dumps(plan))
                result = subprocess.run([sys.executable, SCRIPT.parents[1] / "hlpm/prototype_evidence.py",
                                         "run", root, "TC-1"], capture_output=True, text=True)
                self.assertEqual(result.returncode, expected_code, result.stderr)
                return json.loads((checks / "TC-1.json").read_text())

            self.assertEqual(prototype(0)["viewport"], [1280, 720])
            case["reference"] = {"mode": "browser", "recipe": contract.name}
            blocked = prototype(1)
            self.assertEqual(blocked["viewport"], [1024, 768])
            self.assertIn("第 2 行", blocked["error"])
            candidate.write_text(page)
            self.assertEqual(prototype(0)["viewport"], [1024, 768])

    def test_reference_detects_reset_filters_after_reopening(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = """<button id="toggle" onclick="panel.hidden=!panel.hidden">筛选</button>
              <p>订单列表</p><div id="panel" hidden>
              <select id="status"><option value="all">全部</option><option value="done">已完成</option></select>
              <input type="checkbox" id="mine">
              <button id="close" onclick="panel.hidden=true">收起</button></div>"""
            (root / "ref.html").write_text(source)
            (root / "current.html").write_text(source.replace("panel.hidden=true",
                "panel.hidden=true;document.querySelector('select').value='all';mine.checked=false"))
            plan = {"scope": "订单/v1", "tc": "TC-02", "viewport": [450, 300],
                    "elements": {name: "#" + name for name in ("toggle", "status", "mine", "close")},
                    "steps": [{"action": ["click", "toggle"]}, {"action": ["select", "status", "done"]},
                              {"action": ["click", "mine"]}, {"action": ["click", "close"]},
                              {"action": ["click", "toggle"]},
                              {"name": "筛选值保留", "element": "status", "value": "done"},
                              {"name": "勾选保留", "element": "mine", "checked": True}]}
            (root / "recipe.json").write_text(json.dumps(plan))

            def execute(mode, target, output, *options):
                return subprocess.run([sys.executable, SCRIPT.with_name("reference_check.py"), mode,
                                       "recipe.json", target, output, *options], cwd=root, capture_output=True, text=True)

            captured = execute("capture", "ref.html", "reference")
            self.assertEqual(captured.returncode, 0, captured.stderr)
            base = ("--baseline", "reference/observation.json")
            good = execute("compare", "ref.html", "good", *base)
            self.assertEqual(good.returncode, 0, good.stderr)
            bad = execute("compare", "current.html", "bad", *base)
            self.assertEqual(bad.returncode, 1, bad.stderr)
            self.assertIn("筛选值保留 · value", bad.stdout)
            self.assertIn("勾选保留 · checked", bad.stdout)
            saved = json.loads((root / "bad/observation.json").read_text())
            self.assertIs(saved["states"][0]["values"]["value"], False)

    def test_interaction_and_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fixture = root / "sample page.html"
            fixture.write_text("""<!doctype html><title>Local fixture</title>
            <form><input id="item" name="item"><button type="button"
              onclick="document.querySelector('output').textContent=document.querySelector('input').value">Save</button></form>
            <output>Waiting</output>""", encoding="utf-8")
            run = subprocess.run([
                sys.executable, str(SCRIPT), str(fixture), "snapshot", "fill #item Saved",
                "click button", "expect-text output Saved", "snapshot -D",
                "snapshot -a -o evidence/marked.png", "responsive evidence/layout", "pdf evidence/page.pdf",
                "forms", "newtab about:blank", "tab 0", "expect-text output Saved", "expect-clean"
            ], cwd=root, capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertIn("+", run.stdout)
            self.assertIn("Saved", run.stdout)
            self.assertIn('"name": "item"', run.stdout)
            evidence = root / "evidence"
            self.assertTrue((evidence / "page.pdf").read_bytes().startswith(b"%PDF-"))
            self.assertTrue((evidence / "marked.png").read_bytes().startswith(b"\x89PNG"))
            for name, w, h in [("mobile", 375, 812), ("tablet", 768, 1024), ("desktop", 1280, 720)]:
                image = evidence / f"layout-{name}-{w}x{h}.png"
                self.assertEqual(struct.unpack(">II", image.read_bytes()[16:24]), (w, h))

    def test_navigation_scoped_snapshot_and_viewport(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fixture = root / "scope demo.html"
            fixture.write_text("""<h1>Outside heading</h1>
                <main><input id="editor" oninput="document.querySelector('output').textContent=this.value">
                <output>Initial text</output></main><footer style="margin-top:2200px">Bottom</footer>""",
                               encoding="utf-8")
            run = subprocess.run([
                sys.executable, str(SCRIPT), "about:blank", 'load-html "scope demo.html"',
                "goto about:blank", "back", "wait main", "snapshot -s main", "click #editor",
                "type Edited", "expect-text output Edited", "snapshot -D -s main",
                "scroll footer", "screenshot --viewport", "accessibility", "forward", "url"
            ], cwd=root, capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertTrue(run.stdout.rstrip().endswith("about:blank"))
            self.assertEqual(run.stdout.count("Outside heading"), 1, run.stdout)
            self.assertRegex(run.stdout, r"(?m)^\+.*Edited")
            self.assertEqual(struct.unpack(">II", (root / "screenshot.png").read_bytes()[16:24]), (1280, 720))

    def test_network_reports_only_http_method_status_and_path(self):
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                if self.path == "/disconnect":
                    self.close_connection = True
                    return
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.send_header("Set-Cookie", "qa_info=COOKIE_FIXTURE")
                self.end_headers()
                self.wfile.write(b"""<main>Loading</main><script>
                    (async () => {
                      await fetch('/inspect?token=QUERY_FIXTURE#FRAGMENT_FIXTURE', {
                        method:'POST', headers:{'X-Probe':'HEADER_FIXTURE'}, body:'BODY_FIXTURE'});
                      try { await fetch('/disconnect'); } catch {}
                      document.querySelector('main').textContent='Done';
                    })()
                    </script>""")

            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                self.send_response(418)
                self.end_headers()

        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                run = subprocess.run([
                    sys.executable, str(SCRIPT), f"http://127.0.0.1:{server.server_port}/?mode=URL_FIXTURE",
                    "expect-text main Done", "network"
                ], capture_output=True, text=True)
            finally:
                server.shutdown()
                thread.join()
        self.assertEqual(run.returncode, 0, run.stderr)
        rows = json.loads(run.stdout.splitlines()[-1])
        self.assertIn({"method": "GET", "status": 200, "path": "/"}, rows)
        self.assertIn({"method": "POST", "status": 418, "path": "/inspect"}, rows)
        self.assertIn({"method": "GET", "status": "failed", "path": "/disconnect"}, rows)
        self.assertTrue(all(set(row) == {"method", "status", "path"} for row in rows))
        self.assertNotIn("FIXTURE", run.stdout + run.stderr)

    def test_design_marker_reports_skipped_navigation_and_visible_business_state(self):
        sample = SCRIPT.parents[1] / "hlpm/templates/bl-marker/bl-marker-template.html"
        run = subprocess.run([
            sys.executable, str(SCRIPT), sample.as_uri() + "?bl-test=1",
            'expect-text ".bl-test-panel h4" "钉点自测：已执行 9 项，通过 9 项，失败 0 项，跳过 1 项"',
            'expect-text ".bl-test-panel .skip" "跳过：页面无导航"',
            "goto " + sample.as_uri(),
            'expect-hidden [data-bl=bl1]', 'expect-hidden #bl-toggle',
            'select #order-state done', 'click #export', 'expect-visible-text #export-status "已导出 1 笔订单"',
            'select #order-state cancelled', 'expect-disabled #export', 'expect-visible-text #no-orders 没有符合条件的订单',
            'select #order-state all', 'expect-enabled #export', 'expect-visible-text #export-status 可导出当前筛选结果',
            "goto " + sample.as_uri() + "?bl-review=1", 'click [data-bl=bl1]',
            'click .bl-state-btn', 'expect-visible-text #export-status 无数据可导出', 'expect-clean',
        ], capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)

    def test_hidden_error_message_fails_visible_business_acceptance(self):
        template = SCRIPT.parents[1] / "hlpm/templates/bl-marker"
        with tempfile.TemporaryDirectory() as tmp:
            sample = shutil.copytree(template, Path(tmp) / "design") / "bl-marker-template.html"
            html = sample.read_text(encoding="utf-8")
            sample.write_text(html.replace("</body>", """<script>
                document.addEventListener('bl:state', () => {
                    document.querySelector('#export-status').hidden = true;
                });
            </script></body>"""), encoding="utf-8")
            run = subprocess.run([
                sys.executable, str(SCRIPT), sample.as_uri() + "?bl-review=1",
                'expect-visible-text #export-status 可导出当前筛选结果', 'click [data-bl=bl1]',
                'click .bl-state-btn', 'expect-text #export-status 无数据可导出',
                'expect-visible-text #export-status 无数据可导出', 'screenshot after.png',
            ], cwd=tmp, capture_output=True, text=True)
            self.assertEqual(run.returncode, 1, run.stdout)
            self.assertIn("第 5 条命令 (expect-visible-text)失败", run.stderr)
            self.assertFalse((Path(tmp) / "after.png").exists())

    def test_demo_downloads_only_the_visible_orders(self):
        from playwright.sync_api import sync_playwright

        template = SCRIPT.parents[1] / "hlpm/templates/bl-marker/bl-marker-template.html"
        with sync_playwright() as driver:
            browser = driver.chromium.launch(chromium_sandbox=True)
            page = browser.new_page(offline=True)
            page.goto(template.as_uri())
            page.keyboard.press("Tab")
            self.assertEqual(page.evaluate("document.activeElement.id"), "order-state")
            page.get_by_label("订单状态").select_option("done")
            with page.expect_download() as download:
                page.get_by_role("button", name="导出 CSV").click()
            self.assertEqual(download.value.suggested_filename, "orders.csv")
            self.assertEqual(download.value.path().read_text(encoding="utf-8-sig").splitlines(),
                             ["订单号,状态", "O-1024,已完成"])
            browser.close()

    def test_marker_detects_undefined_pin_and_leaves_real_links_for_browser(self):
        template = SCRIPT.parents[1] / "hlpm/templates/bl-marker"
        with tempfile.TemporaryDirectory() as tmp:
            sample = shutil.copytree(template, Path(tmp) / "design") / "bl-marker-template.html"
            sample.with_name("detail.html").write_text("<h1>发票详情</h1>")
            sample.write_text(sample.read_text().replace("</body>", """
                <button class="bl-pin" data-bl="bl99">99</button>
                <a id="detail" href="detail.html">查看详情</a></body>"""))
            run = subprocess.run([
                sys.executable, str(SCRIPT), sample.as_uri() + "?bl-test=1",
                'expect-visible-text "[data-check=TC08] .fail" "✗"',
                'expect-visible-text "[data-check=TC08] span:first-child" "TC08 需求和钉位双向对应 · 未定义 bl99"',
                'expect-visible-text ".bl-test-panel .skip" "跳过：使用交互用例实测导航"',
                'click #detail', 'expect-visible-text h1 发票详情'
            ], capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stderr)

    def test_prototype_handoff_replays_same_object_and_business_state(self):
        product = SCRIPT.parents[1] / "hlpm"
        sys.path.insert(0, str(product))
        try:
            import prototype_evidence as evidence
        finally:
            sys.path.pop(0)
        with tempfile.TemporaryDirectory() as tmp:
            package = Path(tmp)
            design = package / "design"
            (design / "checks").mkdir(parents=True)
            case = {"id": "TC-01", "acs": ["AC-01"], "object": "I-001",
                    "pages": ["list.html", "detail.html"]}
            source = {"id": "REQ-01", "origin": "确认稿第 1 条", "text": "作废后各页状态一致",
                      "acs": ["AC-01"]}
            plan = {"scope": "本期发票流程", "scenarios": [case], "sources": [source]}
            plan_file = package / "acceptance-plan.json"
            plan_file.write_text(json.dumps(plan))
            (design / "list.html").write_text("""
                <output id="id">I-001</output><output id="status">待开具</output>
                <button onclick="document.querySelector('#status').textContent='待确认';
                                 document.querySelector('a').href='detail.html?state=pending'">提交</button>
                <a href="detail.html">详情</a>
                <script>if (location.search === '?state=pending')
                    document.querySelector('#status').textContent='待确认'</script>""")
            detail = design / "detail.html"
            good = """<output id="id">I-001</output><output id="status">待开具</output>
                      <a id="return" href="list.html?state=pending">返回列表</a>
                      <script src="detail.js"></script>"""
            detail.write_text(good)
            js = design / "detail.js"
            pending = "if (location.search === '?state=pending') document.querySelector('#status').textContent='待确认'"
            js.write_text(pending)
            steps = design / "checks/TC-01.steps"
            steps.write_text("""expect-object #id I-001
click button
expect-visible-text #status 待确认
click a
expect-object #id I-001
expect-visible-text #status 待确认
reload
expect-object #id I-001
expect-visible-text #status 待确认
""")
            (design / "interaction-check.md").write_text("[TC-01 运行](checks/TC-01.json)")

            def run(expected):
                result = subprocess.run([sys.executable, str(product / "prototype_evidence.py"),
                                         "run", tmp, "TC-01"], text=True, capture_output=True)
                self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
                return json.loads((design / "checks/TC-01.json").read_text())

            self.assertEqual(run(0)["status"], "pass")
            evidence.check_interactions(design, [case])
            plan_file.write_text(json.dumps({**plan, "scope": "下期流程"}))
            with self.assertRaisesRegex(ValueError, "确认范围"):
                evidence.check_interactions(design, [case])
            plan_file.write_text(json.dumps(plan))
            js.write_text("// Removed the pending-state update")
            with self.assertRaisesRegex(ValueError, "detail.js"):
                evidence.check_interactions(design, [case])
            self.assertIn("第 6 行", run(1)["error"])
            with self.assertRaisesRegex(ValueError, "fail"):
                evidence.check_interactions(design, [case])
            js.write_text(pending)
            detail.write_text(good.replace("I-001", "I-002"))
            self.assertIn("第 5 行", run(1)["error"])
            detail.write_text(good)
            detail.write_text(good + '<img src="https://assets.invalid/invoice.png?private=test">')
            external_error = run(1)["error"]
            self.assertIn("外部资源", external_error)
            self.assertIn("/invoice.png", external_error)
            self.assertNotIn("private=test", external_error)
            template = SCRIPT.parents[1] / "hlpm/templates/bl-marker"
            for name in ("bl-marker.css", "bl-marker.js"):
                shutil.copy(template / name, design / name)
            with_pins = (template / "bl-marker-template.html").read_text().replace("</body>",
                good + '<button class="bl-pin" data-bl="bl99">99</button></body>')
            detail.write_text(with_pins)
            self.assertIn("未定义 bl99", run(1)["error"])
            detail.write_text(good)
            original_steps = steps.read_text()
            steps.write_text(original_steps.split("click a")[0])
            self.assertIn("detail.html", run(1)["error"])
            case["pages"].append("list.html")
            plan_file.write_text(json.dumps(plan))
            steps.write_text(original_steps)
            self.assertIn("第 3 个计划页面 list.html", run(1)["error"])
            steps.write_text(original_steps + "click #return\nexpect-visible-text #status 待确认\n")
            self.assertIn("对象 I-001", run(1)["error"])
            steps.write_text(steps.read_text() + "expect-object #id I-001\n")
            self.assertEqual(run(0)["status"], "pass")
            evidence.check_interactions(design, [case])

    def test_exact_frame_catches_one_changed_pixel_with_identical_control_and_geometry(self):
        from PIL import Image
        from reference_check import frame_difference

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # The indicator is outside the observed control. Only a full-frame comparison sees it.
            page = '<i style="position:fixed;left:212px;top:120px;width:1px;height:1px;background:red"></i><button>保存</button>'
            (root / "reference.html").write_text(page)
            (root / "candidate.html").write_text(page.replace("background:red", "background:blue"))
            plan = {"scope": "保存", "tc": "TC-1", "viewport": [320, 180], "elements": {"button": "button"},
                    "steps": [{"name": "初始画面", "element": "button", "text": "保存", "enabled": True, "screenshot": "exact"}]}
            (root / "recipe.json").write_text(json.dumps(plan))
            cli = [sys.executable, SCRIPT.with_name("reference_check.py")]
            capture = subprocess.run([*cli, "capture", "recipe.json", "reference.html", "ref"], cwd=root, capture_output=True, text=True)
            self.assertEqual(capture.returncode, 0, capture.stderr)
            profile = json.loads((root / "ref/observation.json").read_text())["pixel_environment"]
            self.assertTrue(profile["browser_version"])
            self.assertEqual(profile["viewport"], [320, 180])
            self.assertEqual(profile["dpr"], 1)
            self.assertTrue(profile["fonts"]["system-ui"])
            original = root / "ref/state-001.png"
            reencoded = root / "reencoded.png"
            with Image.open(original) as im:
                im.save(reencoded, compress_level=0)
            self.assertNotEqual(original.read_bytes(), reencoded.read_bytes())
            self.assertIsNone(frame_difference(original, reencoded))
            result = subprocess.run([*cli, "compare", "recipe.json", "candidate.html", "current",
                                     "--baseline", "ref/observation.json"], cwd=root, capture_output=True, text=True)
            self.assertEqual(result.returncode, 1, result.stderr + result.stdout)
            self.assertIn("(212, 120, 213, 121)", result.stdout)
            other_locale = "de-DE" if profile["locale"] != "de-DE" else "fr-FR"
            mismatch = subprocess.run([*cli, "compare", "recipe.json", "reference.html", "other-locale",
                                       "--locale", other_locale, "--baseline", "ref/observation.json"],
                                      cwd=root, capture_output=True, text=True)
            self.assertEqual(mismatch.returncode, 1, mismatch.stderr + mismatch.stdout)
            self.assertIn("整屏像素不可判定 · locale", mismatch.stdout)
            from reference_check import digest, verify_report
            comparison = root / "other-locale/observation.json"
            approved = digest(root / "ref/observation.json")
            self.assertIn("整屏像素不可判定 · locale", verify_report(
                comparison, approved, scope="保存", tc="TC-1")[0])
            data = json.loads(comparison.read_text())
            del data["pixel_environment"]
            comparison.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, "候选缺少.*渲染环境"):
                verify_report(comparison, approved, scope="保存", tc="TC-1")

    def test_failed_expectation_stops_later_steps(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = subprocess.run([sys.executable, str(SCRIPT), "about:blank", "snapshot", "snapshot -D -s main",
                                  "screenshot after.png"], cwd=tmp, capture_output=True, text=True)
            self.assertNotEqual(run.returncode, 0)
            self.assertIn("第 2 条命令", run.stderr)
            self.assertFalse((Path(tmp) / "after.png").exists())


if __name__ == "__main__":
    unittest.main()
