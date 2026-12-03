import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


REPO = Path(__file__).resolve().parents[1]


class SkillWorkflows(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.project = Path(temp.name).resolve() / "project with spaces"
        self.project.mkdir()
        self.settings = self.project / ".claude/settings.local.json"
        self.call("git", "init", "-q")

    def call(self, *args, code=0, **kwargs):
        kwargs.setdefault("cwd", self.project)
        result = subprocess.run(args, capture_output=True, text=True, **kwargs)
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        return result

    def put(self, relative, content):
        path = self.project / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        return path

    def test_hooks_preserve_independent_rules_across_install_update_and_uninstall(self):
        group = {"matcher": "Bash", "hooks": [{"type": "command", "command": "echo existing"}]}
        original = {"hooks": {"PreToolUse": [group], "PostToolUse": [group], "Stop": [group]}}
        self.put(".claude/settings.local.json", json.dumps(original))
        self.put(".hlskills", "project-owned")
        install = ("bash", REPO / "hlkb-hooks/install.sh")
        self.call(*install)
        self.call(*install, "--preset=java")
        installed = json.loads(self.settings.read_text())
        for event in ("PreToolUse", "PostToolUse"):
            self.assertEqual(installed["hooks"][event][:-1], [group])
        backup = self.settings.with_suffix(".json.hlkb-hooks.bak")
        self.assertEqual(json.loads(backup.read_text()), original)

        cmd = installed["hooks"]["PreToolUse"][-1]["hooks"][0]["command"]
        def commit_check(code):
            self.call("sh", "-c", cmd, input=json.dumps({"tool_input": {"command": "git commit -m test"}}), code=code)
        self.put("src/api/orders.ts", "orders")
        self.call("git", "add", "src")
        commit_check(2)
        self.put("knowledge/api/orders.md", "Orders API")
        self.call("git", "add", "knowledge")
        commit_check(0)

        installed["permissions"] = {"allow": ["Read"]}
        self.settings.write_text(json.dumps(installed))
        self.call(*install, "--uninstall")
        self.call(*install, "--uninstall")
        self.assertEqual(json.loads(self.settings.read_text()), dict(original, permissions={"allow": ["Read"]}))
        self.assertEqual((self.project / ".hlskills").read_text(), "project-owned")

    def test_hook_dry_run_and_bad_preset_do_not_write(self):
        install = ("bash", REPO / "hlkb-hooks/install.sh")
        self.call(*install, "--dry-run")
        self.call(*install, "--preset=missing", code=2)
        self.assertFalse(self.settings.parent.exists())
        self.assertFalse((self.project / ".hlskills").exists())

    def test_revoke_from_subdirectory_preserves_existing_grants(self):
        rules = [f"Read({self.project}/**)", "Read(example)"]
        original = {"permissions": {"allow": rules, "deny": ["Write(secrets)"]}}
        self.put(".claude/settings.local.json", json.dumps(original))
        sub = self.project / "src"
        sub.mkdir()
        run = (sys.executable, REPO / "hl-permission/permissions.py")
        for args in [(), (), ("--off",), ("--off",)]:
            self.call(*run, *args, cwd=sub, env=dict(os.environ, PROJECT_ROOT="/wrong"))
            if not args:
                absolute = f"//{self.project.as_posix().lstrip('/')}/**"
                self.assertIn(f"Edit({absolute})", json.loads(self.settings.read_text())["permissions"]["allow"])
        self.assertEqual(json.loads(self.settings.read_text()), original)
        self.assertFalse((sub / ".claude").exists())

    def test_old_permission_install_can_be_revoked_directly(self):
        root = self.project
        rules = [f"Edit({root}/**)", f"Write({root}/**)", f"Bash(*:{root}*)", f"Read({root}/**)"]
        self.put(".claude/settings.local.json", json.dumps({"permissions": {"allow": ["Read(example)"] + rules}}))
        script = (sys.executable, REPO / "hl-permission/permissions.py")
        self.call(*script, "--off")
        self.assertEqual(json.loads(self.settings.read_text())["permissions"]["allow"], ["Read(example)"])

    def test_handoff_depends_on_product_scope(self):
        check = (sys.executable, REPO / "hlpm/check-handoff.py", self.project, "--files-only")
        for file in ("prd.md", "test-cases.md", "non-functional-requirements.md", "consistency-matrix.md", "handoff-self-check.md"):
            self.put(file, "v1")
        self.call(*check, "--ui", "no", "--screenshots", "no", "--competitive", "no")
        full = ("--ui", "yes", "--screenshots", "yes", "--competitive", "yes")
        missing = self.call(*check, *full, code=1).stderr
        for pattern in ("*.html", "*.png", "competitive-analysis.md"):
            self.assertIn(pattern, missing)
        self.put("design/order.html", "design")
        self.put("design/screenshot-order.png", "sample")
        self.put("analysis/competitive-analysis.md", "research")
        self.call(*check, *full)
        self.put("prd.md", "")
        self.assertIn("prd.md", self.call(*check, *full, code=1).stderr)

    def test_install_uses_checkout_and_refuses_conflicting_copy(self):
        env = dict(os.environ, HOME=str(self.project))
        script = (sys.executable, REPO / "hlsetup/install.py")
        self.call(*script, "all", env=env)
        self.call(*script, "all", "--check", env=env)
        link = self.project / ".claude/skills/hlpm"
        self.assertEqual(link.resolve(), REPO / "hlpm")
        self.assertEqual((self.project / ".claude/commands/hlpm.md").resolve(), REPO / ".claude/commands/hlpm.md")
        roles = sorted((REPO / "agents").glob("*.md"))
        registered = self.project / ".claude/agents"
        self.assertEqual({p.resolve() for p in registered.glob("*.md")}, set(roles))
        for host in ("claude", "codex", "cursor"):
            base = ".agents" if host == "codex" else f".{host}"
            entry = self.project / base / "skills/hlpm/SKILL.md"
            checkout = entry.resolve().parents[1]
            for role in roles:
                self.assertEqual((checkout / "agents" / role.name).resolve(), role)
            if host != "claude":
                self.assertFalse((self.project / f".{host}/agents").exists())
        self.call(*script, "all", "--uninstall", env=env)
        self.assertFalse(link.is_symlink())
        copy = self.put(".agents/skills/hlskills/SKILL.md", "another checkout")
        self.call(*script, "all", env=env, code=1)
        self.assertFalse(link.is_symlink())
        self.assertEqual(copy.read_text(), "another checkout")


if __name__ == "__main__":
    unittest.main()
