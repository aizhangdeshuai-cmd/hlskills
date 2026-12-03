"""Exercise upgrade ownership and actual Codex user-scope discovery in isolated homes."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Timer
import unittest


REPO = Path(__file__).resolve().parents[1]


class InstallLifecycle(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name).resolve()
        self.home = self.base / "clean home"
        self.home.mkdir()
        self.project = self.base / "empty project"
        self.project.mkdir()
        self.env = {"HOME": str(self.home), "PATH": os.environ["PATH"], "TMPDIR": str(self.base)}
        self.root = self.base / "checkout"
        (self.root / "hlsetup").mkdir(parents=True)
        shutil.copyfile(REPO / "hlsetup/install.py", self.root / "hlsetup/install.py")
        for source in ("SKILL.md", "hlsetup/SKILL.md", "hlpm/SKILL.md", ".claude/commands/hlpm.md",
                       "agents/verifier.md", "agents/critic.md"):
            file = self.root / source
            file.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(REPO / source, file)

    def install(self, *args, code=0):
        proc = subprocess.run([sys.executable, self.root / "hlsetup/install.py", *args], cwd=self.project,
                              env=self.env, capture_output=True, text=True)
        self.assertEqual(proc.returncode, code, proc.stdout + proc.stderr)
        return proc

    def test_removed_renamed_and_reassigned_entries(self):
        self.install("all")
        (self.root / "agents/verifier.md").rename(self.root / "agents/renamed.md")
        (self.root / "agents/critic.md").unlink()
        user_owned = self.home / ".claude/agents/critic.md"
        user_owned.unlink()
        user_owned.write_text("my independent role")
        old = self.home / ".claude/agents/verifier.md"
        self.assertIn(str(old), self.install("claude", "--check", code=1).stderr)
        self.assertTrue(old.is_symlink())
        self.install("all")
        self.install("all", "--check")
        self.assertFalse(old.is_symlink())
        new = self.home / ".claude/agents/renamed.md"
        self.assertEqual(new.resolve(), self.root / "agents/renamed.md")
        (self.root / "agents/renamed.md").unlink()
        self.install("claude", "--uninstall")
        self.assertFalse(new.is_symlink())
        self.assertEqual(user_owned.read_text(), "my independent role")
        self.install("cursor", "--check")
        self.install("codex", "--check")

    def test_codex_migrates_legacy_aliases_and_preserves_borrowed_shared_links(self):
        old = self.home / ".codex/skills"
        old.mkdir(parents=True)
        retired = old / "hlretired"
        for name, target in {"hlskills": self.root, "hlpm": self.root / "hlpm",
                             retired.name: self.root / retired.name}.items():
            (old / name).symlink_to(target)
        shared = self.home / ".agents/skills"
        shared.mkdir(parents=True)
        (shared / "hlskills").symlink_to(self.root)  # linked by another tool
        shadow = old / "hlsetup"
        shadow.symlink_to(self.base / "different missing target")
        self.assertIn(str(shadow), self.install("codex", code=1).stderr)
        self.assertFalse((shared / "hlpm").exists())
        self.assertTrue(retired.is_symlink())
        shadow.unlink()
        self.install("codex")
        self.install("codex", "--check")
        self.assertEqual(list(old.iterdir()), [])
        self.assertEqual((shared / "hlpm").resolve(), self.root / "hlpm")
        self.install("codex", "--uninstall")
        self.install("codex", "--uninstall")
        self.assertEqual(list(shared.iterdir()), [shared / "hlskills"])

    def test_shadow_copy_or_dangling_link_blocks_install_before_modification(self):
        shared = self.home / ".agents/skills"
        shared.mkdir(parents=True)
        bad = shared / "hlpm"
        bad.symlink_to(self.base / "missing")
        self.assertIn(str(bad), self.install("all", code=1).stderr)
        self.assertFalse((self.home / ".claude/skills/hlpm").exists())
        self.assertTrue(bad.is_symlink())

    def test_preexisting_catalog_shortcut_survives_repeated_uninstall(self):
        private = self.home / ".claude/skills"
        private.mkdir(parents=True)
        shortcut = private / "hlskills"
        shortcut.symlink_to(self.root)
        self.install("claude")
        self.install("claude", "--uninstall")
        self.install("claude", "--uninstall")
        self.assertEqual(list(private.iterdir()), [shortcut])

    @unittest.skipUnless(shutil.which("codex"), "requires Codex CLI for host discovery")
    def test_codex_catalog_lists_packed_skills_once_and_drops_uninstalled_entries(self):
        for source in REPO.glob("hl*/SKILL.md"):
            target = self.root / source.relative_to(REPO)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
        self.install("codex")
        expected = {"hlskills": self.root / "SKILL.md"}
        expected.update({p.parent.name: self.root / p.relative_to(REPO) for p in REPO.glob("hl*/SKILL.md")})
        skills = self.codex_skills()
        actual = [(s["name"], Path(s["path"]).resolve()) for s in skills if s["name"] in expected]
        self.assertCountEqual(actual, expected.items())
        self.install("codex", "--uninstall")
        self.assertFalse(expected.keys() & {s["name"] for s in self.codex_skills()})

    def codex_skills(self):
        with subprocess.Popen(["codex", "app-server"], cwd=self.project, env=self.env, text=True,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
            deadline = Timer(30, proc.kill)
            deadline.start()
            def send(message):
                proc.stdin.write(json.dumps({"jsonrpc": "2.0", **message}) + "\n")
                proc.stdin.flush()
            def ask(ident, method, params):
                send({"id": ident, "method": method, "params": params})
                for line in proc.stdout:
                    reply = json.loads(line)
                    if reply.get("id") == ident:
                        self.assertNotIn("error", reply)
                        return reply["result"]
                self.fail(f"Codex app-server exited before replying to {method}")
            try:
                ask(1, "initialize", {"clientInfo": {"name": "hlskills-check", "version": "1"}})
                send({"method": "initialized", "params": {}})
                result = ask(2, "skills/list", {"cwds": [str(self.project)], "forceReload": True})
                catalog = result["data"][0]
                self.assertEqual(catalog["errors"], [])
                return catalog["skills"]
            finally:
                deadline.cancel()
                if proc.poll() is None:
                    proc.kill()


if __name__ == "__main__":
    unittest.main()
