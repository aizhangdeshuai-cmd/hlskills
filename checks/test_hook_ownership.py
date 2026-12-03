import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock


ROOT = Path(__file__).resolve().parents[1]


class HookOwnership(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.project = Path(temp.name).resolve()
        self.settings = self.project / ".claude/settings.local.json"
        self.state = self.settings.with_name(".hl-permission.json")
        self.settings.parent.mkdir()
        self.call("git", "init", "-q")

    def call(self, *args, code=0, payload=None):
        result = subprocess.run(args, cwd=self.project, capture_output=True, text=True,
                                input=json.dumps(payload) if payload is not None else None)
        self.assertEqual(result.returncode, code, result.stderr)
        return result

    def test_permissions_owned_by_project_survive_enable_then_revoke(self):
        rules = [f"Edit(//{self.project.as_posix().lstrip('/')}/**)",
                 f"Read(//{self.project.as_posix().lstrip('/')}/**)"]
        script = (sys.executable, ROOT / "hl-permission/permissions.py")
        for original in (rules, rules[:2]):
            with self.subTest(original=original):
                self.state.unlink(missing_ok=True)
                data = {"permissions": {"allow": ["Read(example)", *original], "deny": ["Write(secret)"]}}
                self.settings.write_text(json.dumps(data))
                self.call(*script)
                self.call(*script)
                self.call(*script, "--off")
                self.call(*script, "--off")
                self.assertEqual(json.loads(self.settings.read_text()), data)

    def test_permissions_use_absolute_file_rules_without_unscoped_bash(self):
        self.call(sys.executable, ROOT / "hl-permission/permissions.py")
        rules = json.loads(self.settings.read_text())["permissions"]["allow"]
        absolute = f"//{self.project.as_posix().lstrip('/')}/**"
        self.assertEqual(rules, [f"Edit({absolute})", f"Read({absolute})"])

    def test_revoke_legacy_install_without_new_ownership_state(self):
        preserved = "Read(other-project)"
        self.settings.write_text(json.dumps({"permissions": {"allow": [
            f"Read({self.project}/**)", f"Write({self.project}/**)", preserved
        ]}}))
        self.call(sys.executable, ROOT / "hl-permission/permissions.py", "--off")
        self.assertEqual(json.loads(self.settings.read_text())["permissions"]["allow"], [preserved])

    def stage(self, *paths):
        for name in paths:
            path = self.project / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("sample\n")
        self.call("git", "add", "--", *paths)

    def test_staged_paths_are_preserved_for_install_update_and_revoke(self):
        event = {"tool_name": "Bash", "tool_input": {"command": "git commit -m sample"}}
        group = {"matcher": "Bash", "hooks": [{"type": "command", "command": "echo independent"}]}
        original = {"hooks": {"PreToolUse": [group]}}
        self.settings.write_text(json.dumps(original))
        install = (sys.executable, ROOT / "hlkb-hooks/configure.py")
        names = ["src/api/订单复核.ts", "src/api/order summary.ts", "src/api/order\nnotes.ts"]
        self.call(*install)
        command = json.loads(self.settings.read_text())["hooks"]["PreToolUse"][-1]["hooks"][0]["command"]
        self.stage(names[0])
        self.assertIn(names[0], self.call("sh", "-c", command, payload=event, code=2).stderr)
        self.stage(*names[1:])
        for preset in ("default", "java", "ehr"):
            with self.subTest(preset=preset):
                self.call(*install, "--preset", preset)
                groups = json.loads(self.settings.read_text())["hooks"]["PreToolUse"]
                self.assertEqual(groups[:-1], [group])
                command = groups[-1]["hooks"][0]["command"]
                result = self.call("sh", "-c", command, payload=event, code=2)
                for name in names:
                    self.assertIn(name, result.stderr)
        self.stage("knowledge/api/订单 说明.md")
        self.call("sh", "-c", command, payload=event)
        self.call(*install, "--uninstall")
        self.assertEqual(json.loads(self.settings.read_text()), original)

    def test_commit_forms_do_not_silently_bypass_sync_check(self):
        self.call(sys.executable, ROOT / "hlkb-hooks/configure.py")
        command = json.loads(self.settings.read_text())["hooks"]["PreToolUse"][-1]["hooks"][0]["command"]
        self.stage("src/api/order.py")
        for statement in ("git -C . commit -m x", 'git commit -m "document no-verify"',
                          "git -c user.name=a commit -m x", "git --git-dir=.git commit -m x",
                          "git --work-tree=. commit -m x", "git --no-pager commit -m x",
                          "/usr/bin/git commit -m x", 'bash -lc "git commit -m x"'):
            with self.subTest(statement=statement):
                event = {"tool_input": {"command": statement}}
                self.call("sh", "-c", command, payload=event, code=2)
        event = {"tool_input": {"command": "git add -A && git commit -m x"}}
        self.assertIn("单独执行 git add", self.call("sh", "-c", command, payload=event, code=2).stderr)
        self.call("git", "-c", "user.name=Test", "-c", "user.email=t@example.org", "commit", "-qm", "seed")
        (self.project / "src/api/order.py").write_text("changed\n")
        event = {"tool_input": {"command": "git commit -am x"}}
        self.assertIn("api:src/api/order.py", self.call("sh", "-c", command, payload=event, code=2).stderr)

    def test_missing_jq_fails_post_hook_loudly(self):
        self.call(sys.executable, ROOT / "hlkb-hooks/configure.py")
        command = json.loads(self.settings.read_text())["hooks"]["PostToolUse"][-1]["hooks"][0]["command"]
        event = {"tool_input": {"file_path": "src/api/order.py"}}
        result = subprocess.run(["/bin/sh", "-c", command], cwd=self.project,
                                input=json.dumps(event), text=True, capture_output=True,
                                env={**os.environ, "PATH": "/nonexistent"})
        self.assertEqual(result.returncode, 2)
        self.assertIn("jq 不可用", result.stderr)

    def test_defensive_hook_example_accepts_and_blocks_harmless_event_text(self):
        guide = (ROOT / "hlhooks/SKILL.md").read_text()
        template = guide.split("## 完整模板", 1)[1]
        settings = json.loads(re.search(r"```json\n(.*?)\n```", template, re.S)[1])
        guard = settings["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
        validation = guide.split("## 验证 hooks 是否生效", 1)[1]
        probes = re.findall(r"^\| `([^`]+)` \|", validation, re.M)
        self.assertEqual(probes, ["printf '%s' 'hook-ok'", "printf '%s' 'hook-shutdown-probe'"])
        for probe, expected in zip(probes, (0, 0)):
            tool = Mock()
            event = {"tool_name": "Bash", "tool_input": {"command": probe}}
            decision = self.call("sh", "-c", guard, payload=event, code=expected)
            if decision.returncode == 0:
                tool()
            else:
                self.assertIn("已拦截", decision.stderr)
            self.assertEqual(tool.call_count, 1 if expected == 0 else 0)
        for statement in ("git push -f origin main", "git push origin master --force-with-lease",
                          "git push --force origin HEAD:main", "git push origin +main",
                          "git -C . push --force origin main", "rm -rf --no-preserve-root /"):
            event = {"tool_name": "Bash", "tool_input": {"command": statement}}
            self.call("sh", "-c", guard, payload=event, code=2)
        for statement in ("printf '%s' reboot", "# reboot planned", "git status # reboot planned"):
            event = {"tool_name": "Bash", "tool_input": {"command": statement}}
            self.call("sh", "-c", guard, payload=event)
        write_guard = settings["hooks"]["PreToolUse"][1]["hooks"][0]["command"]
        self.call("sh", "-c", write_guard, payload={"tool_input": {"file_path": ".env.local"}}, code=2)


if __name__ == "__main__":
    unittest.main()
