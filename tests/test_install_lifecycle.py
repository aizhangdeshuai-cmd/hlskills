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
        for source in ("README.md", "SKILL.md", "hlsetup/SKILL.md", "hlsetup/capabilities.json",
                       "hlpm/SKILL.md", ".claude/commands/hlpm.md",
                       "agents/verifier.md", "agents/critic.md"):
            file = self.root / source
            file.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(REPO / source, file)

    def install(self, *args, code=0):
        proc = subprocess.run([sys.executable, self.root / "hlsetup/install.py", *args], cwd=self.project,
                              env=self.env, capture_output=True, text=True)
        self.assertEqual(proc.returncode, code, proc.stdout + proc.stderr)
        return proc

    def test_capability_query_is_read_only_and_check_still_rejects_missing_or_conflicting_links(self):
        query = self.install("codex", "--capabilities").stdout
        self.assertIn("[codex]", query)
        self.assertNotIn("[claude]", query)
        self.assertNotIn("[cursor]", query)
        self.assertEqual(list(self.home.iterdir()), [])
        missing = self.install("codex", "--check", code=1)
        self.assertIn(query, missing.stdout)
        self.assertIn("缺失：", missing.stderr)
        self.assertEqual(list(self.home.iterdir()), [])

        self.install("codex")
        self.assertIn(query, self.install("codex", "--check").stdout)
        link = self.home / ".agents/skills/hlpm"
        link.unlink()
        link.symlink_to(self.project)
        conflict = self.install("codex", "--check", code=1)
        self.assertIn(query, conflict.stdout)
        self.assertIn(f"来源冲突：{link}", conflict.stderr)
        self.assertEqual(link.resolve(), self.project)

    def test_host_capabilities_match_installed_entries_and_navigation(self):
        source = self.root / "hlsetup/capabilities.json"
        capabilities = json.loads(source.read_text(encoding="utf8"))
        self.install("all")
        for host in ("claude", "codex", "cursor"):
            with self.subTest(host=host):
                report = self.install(host, "--check").stdout
                for feature in ("entries", "roles", "project_hooks", "browser_evidence"):
                    item = capabilities[feature]
                    self.assertIn(item["modes"][item["hosts"][host]], report)
                native = capabilities["roles"]["hosts"][host] == "native"
                roles = self.home / f".{host}/agents"
                self.assertEqual((roles / "verifier.md").is_file(), native)
                commands = self.home / f".{host}/commands"
                self.assertEqual((commands / "hlpm.md").is_file(), host == "claude")
                scope = ".agents" if host == "codex" else f".{host}"
                self.assertIn(f"~/{scope}/skills/", report)
                index = self.home / scope / "skills/hlskills"
                self.assertIn("(./hlsetup/capabilities.json)", (index / "README.md").read_text())
                self.assertTrue((index / "hlsetup/capabilities.json").samefile(source))
                self.assertTrue((index / "agents/verifier.md").samefile(self.root / "agents/verifier.md"))

        self.assertEqual(list(self.project.iterdir()), [])  # project hooks are a separate opt-in

    def test_entry_checks_still_work_with_a_legacy_standalone_installer(self):
        (self.root / "hlsetup/capabilities.json").unlink()
        query = self.install("codex", "--capabilities", code=1)
        self.assertIn("capabilities.json", query.stderr)
        missing = self.install("codex", "--check", code=1)
        self.assertIn("能力清单缺失", missing.stderr)
        self.assertIn(f"缺失：{self.home}/.agents/skills/hlpm", missing.stderr)
        self.install("codex")
        installed = self.install("codex", "--check")
        self.assertIn("仅核对安装入口", installed.stderr)
        self.assertIn("已核对", installed.stdout)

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

    def test_linked_home_checks_and_removes_current_and_previous_catalog_links(self):
        alias = self.base / "linked home"
        alias.symlink_to(self.home, target_is_directory=True)
        self.env["HOME"] = str(alias)
        self.install("all")
        self.install("all", "--check")
        anchors = [self.home / host / "skills/hlskills" for host in (".claude", ".cursor", ".agents")]
        for anchor in anchors:
            previous = alias / anchor.resolve().relative_to(self.home)
            anchor.unlink()
            anchor.symlink_to(previous, target_is_directory=True)
        self.install("all", "--check")
        self.install("all", "--uninstall")
        for anchor in anchors:
            self.assertFalse(anchor.is_symlink())
            self.assertFalse((anchor.parent / "hlpm").is_symlink())

    def test_uninstall_preserves_link_retargeted_through_a_user_checkout_alias(self):
        self.install("codex")
        checkout_alias = self.home / "current-checkout"
        checkout_alias.symlink_to(self.root, target_is_directory=True)
        entry = self.home / ".agents/skills/hlpm"
        entry.unlink()
        entry.symlink_to(checkout_alias / "hlpm", target_is_directory=True)
        self.install("codex", "--uninstall")
        self.assertEqual(os.readlink(entry), str(checkout_alias / "hlpm"))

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

    def test_all_upgrades_owned_catalog_links_and_validates_index_changes(self):
        self.install("all")
        for host in (".claude", ".agents", ".cursor"):
            link = self.home / host / "skills/hlskills"
            link.unlink()
            link.symlink_to(self.root)  # Previous installer registered these same paths.
        snapshot = self.root / "outputs/history/hlpm/SKILL.md"
        snapshot.parent.mkdir(parents=True)
        shutil.copyfile(self.root / "hlpm/SKILL.md", snapshot)
        self.install("all", "--check", code=1)
        self.install("all")
        self.install("all", "--check")
        for host in (".claude", ".agents", ".cursor"):
            index = self.home / host / "skills/hlskills"
            self.assertFalse((index / "outputs").exists())
            self.assertEqual((index / "hlpm/SKILL.md").resolve(), self.root / "hlpm/SKILL.md")
        (self.root / "SKILL.md").write_text((self.root / "SKILL.md").read_text() + "\n更新导航\n")
        self.install("all", "--check", code=1)
        self.install("all")
        self.assertIn("更新导航", (index / "SKILL.md").read_text())
        self.install("all", "--uninstall")
        self.assertFalse(index.is_symlink())

    def test_borrowed_catalog_with_nested_skills_is_reported_and_preserved(self):
        shared = self.home / ".agents/skills/hlskills"
        shared.parent.mkdir(parents=True)
        original_target = os.path.relpath(self.root, shared.parent)
        shared.symlink_to(original_target)
        snapshot = self.root / "outputs/before/hlpm/SKILL.md"
        snapshot.parent.mkdir(parents=True)
        shutil.copyfile(self.root / "hlpm/SKILL.md", snapshot)
        self.assertIn(str(shared), self.install("all", code=1).stderr)
        self.assertEqual(shared.resolve(), self.root)
        self.assertFalse((shared.parent / "hlpm").exists())
        self.install("all", "--migrate-borrowed")
        self.install("all", "--check")
        self.assertFalse((shared / "outputs").exists())
        self.install("all")
        self.install("codex", "--uninstall")
        self.install("cursor", "--check")
        self.assertFalse((shared / "outputs").exists())
        self.install("cursor", "--uninstall")
        self.assertEqual(os.readlink(shared), original_target)
        self.assertFalse((shared.parent / "hlpm").exists())
        self.install("codex", "--migrate-borrowed")
        shared.unlink()
        shared.symlink_to(self.project)
        self.install("codex", "--uninstall")
        self.assertEqual(shared.resolve(), self.project)

    @unittest.skipUnless(shutil.which("codex"), "requires Codex CLI for host discovery")
    def test_codex_catalog_lists_packed_skills_once_and_drops_uninstalled_entries(self):
        for source in REPO.glob("hl*/SKILL.md"):
            target = self.root / source.relative_to(REPO)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
        snapshot = self.root / "outputs/regression/snapshot/hlpm/SKILL.md"
        snapshot.parent.mkdir(parents=True)
        shutil.copyfile(self.root / "hlpm/SKILL.md", snapshot)
        self.install("codex")
        index = (self.home / ".agents/skills/hlskills/SKILL.md").resolve()
        self.assertEqual(index.read_bytes(), (self.root / "SKILL.md").read_bytes())
        self.assertEqual((index.parent / "hlpm/SKILL.md").resolve(), self.root / "hlpm/SKILL.md")
        expected = {"hlskills": index}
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
                try:
                    # Let the CLI and its app-server finish using the temporary home.
                    proc.stdin.close()
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.terminate()
                    proc.wait(timeout=5)
                finally:
                    deadline.cancel()
                    if proc.poll() is None:
                        proc.kill()


if __name__ == "__main__":
    unittest.main()
