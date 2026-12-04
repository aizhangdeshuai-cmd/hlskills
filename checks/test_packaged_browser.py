"""Exercise the shipped browser CLI against a deterministic local page."""
from pathlib import Path
import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest


BROWSE = Path(__file__).resolve().parents[1] / "browser_tools" / "browse.py"


class NetworkAssertion(unittest.TestCase):
    def test_viewport_sets_exact_css_size_and_rejects_invalid_dimensions(self):
        from unittest.mock import Mock
        spec = importlib.util.spec_from_file_location("browser_cli", BROWSE)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        page = Mock()
        session = module.Session.__new__(module.Session)
        session.page = page
        session.run(["viewport", "1024", "768"])
        page.set_viewport_size.assert_called_once_with({"width": 1024, "height": 768})
        with self.assertRaisesRegex(ValueError, "CSS 像素整数"):
            session.run(["viewport", "0", "768"])

    def test_failed_request_or_server_error_blocks_canary(self):
        spec = importlib.util.spec_from_file_location("browser_tools_cli", BROWSE)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        session = module.Session.__new__(module.Session)
        session.page = object()
        session.network = [{"method": "GET", "status": 200, "path": "/health"}]
        self.assertIsNone(session.run(["expect-network-clean"]))
        for status in ("failed", 503):
            session.network.append({"method": "GET", "status": status, "path": "/api"})
            with self.assertRaisesRegex(ValueError, "失败请求或 5xx"):
                session.run(["expect-network-clean"])
            session.network.pop()


class PackagedBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            from playwright.sync_api import Error, sync_playwright
        except ImportError as exc:
            if os.environ.get("CI"):
                raise
            raise unittest.SkipTest(f"Playwright 无法导入：{exc}") from exc
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch()
                browser.close()
        except Error as exc:
            if os.environ.get("CI"):
                raise
            raise unittest.SkipTest(f"Chromium 在当前环境不可启动：{exc}") from exc

    def test_click_changes_the_observed_state(self):
        with tempfile.TemporaryDirectory() as directory:
            page = Path(directory) / "order.html"
            page.write_text(
                '<meta charset="utf-8"><p id="state">待确认</p>'
                '<button onclick="document.querySelector(\'#state\').textContent=\'已确认\'">确认</button>',
                encoding="utf-8",
            )
            command = [sys.executable, "-B", str(BROWSE), str(page)]
            expected = "expect-visible-text #state 已确认"
            before = subprocess.run([*command, expected], capture_output=True, text=True)
            self.assertNotEqual(before.returncode, 0)
            after = subprocess.run(
                [*command, "expect-visible-text #state 待确认", "click button", expected],
                capture_output=True, text=True,
            )
            self.assertEqual(after.returncode, 0, after.stdout + after.stderr)
