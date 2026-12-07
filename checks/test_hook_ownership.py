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

    def test_upgrade_reports_unowned_legacy_grants_after_enable_and_revoke(self):
        legacy = [f"Bash(*:{self.project}*)", f"Write({self.project}/**)"]
        original = {"permissions": {"allow": ["Read(example)", *legacy]}}
        self.settings.write_text(json.dumps(original))
        for options in ([], ["--off"]):
            output = self.call(sys.executable, ROOT / "hl-permission/permissions.py", *options).stdout
            self.assertIn(str(self.settings), output)
            self.assertIn("permissions.allow", output)
            for rule in legacy:
                self.assertIn(rule, output)
        self.assertEqual(json.loads(self.settings.read_text()), original)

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

    def test_multiline_heredocs_keep_data_separate_from_real_commits(self):
        self.call(sys.executable, ROOT / "hlkb-hooks/configure.py")
        hook = json.loads(self.settings.read_text())["hooks"]["PreToolUse"][-1]["hooks"][0]["command"]
        self.stage("src/api/order.py")

        def check(script, code=0):
            self.call("bash", "-n", "-c", script)
            return self.call("sh", "-c", hook, payload={"tool_input": {"command": script}}, code=code)

        check("python3 - <<'PY'\nprint(\"It's ready\")\nPY")
        for head, indent in (("cat <<'NOTE'", ""), ('cat <<-"NOTE"', "\t"), ("tee notes.txt <<NOTE", ""),
                             ("""cat > "release notes.md" <<'NOTE'""", ""),
                             ("""/bin/cat <<'NOTE' > "release notes.md" """, "")):
            data = head + "\n" + indent + "It's an example: git commit -m docs\n" + indent + "NOTE\n"
            check(data)
            blocked = check(data + "git commit -m actual", code=2)
            self.assertIn("api:src/api/order.py", blocked.stderr)
        check("bash <<'SH'\ngit commit -m actual\nSH", code=2)
        check("git -C . \\\n commit -m 'two\nlines'", code=2)

    def test_canonical_cases_sync_new_projects_and_legacy_cases_still_work(self):
        route = "src/api/query.ts"
        code_test = "src/orders/query.test.ts"
        for preset in ("default", "java", "ehr"):
            with self.subTest(preset=preset):
                self.call(sys.executable, ROOT / "hlkb-hooks/configure.py", "--preset", preset)
                hooks = json.loads(self.settings.read_text())["hooks"]
                post = hooks["PostToolUse"][-1]["hooks"][0]["command"]
                pre = hooks["PreToolUse"][-1]["hooks"][0]["command"]
                event = {"tool_input": {"command": "git commit -m cases"}}
                edit = {"tool_input": {"file_path": code_test}}
                hint = self.call("sh", "-c", post, payload=edit).stdout
                self.assertIn("knowledge/test/cases/", hint)
                for directory in ("knowledge/test/cases", "knowledge/tests"):
                    self.call("git", "read-tree", "--empty")
                    self.stage(route, code_test, directory + "/orders.md")
                    self.call("sh", "-c", pre, payload=event)

    def test_test_sources_use_cases_even_in_api_and_model_directories(self):
        paths = ("src/models/order.test.ts", "tests/test_orders.py", "src/api/order.spec.ts")
        model = "src/models/order.ts"
        event = {"tool_input": {"command": "git commit -m orders"}}
        for preset in ("default", "java", "ehr"):
            with self.subTest(preset=preset):
                self.call(sys.executable, ROOT / "hlkb-hooks/configure.py", "--preset", preset)
                hooks = json.loads(self.settings.read_text())["hooks"]
                post = hooks["PostToolUse"][-1]["hooks"][0]["command"]
                pre = hooks["PreToolUse"][-1]["hooks"][0]["command"]
                self.call("git", "read-tree", "--empty")
                self.stage(*paths, model)
                missing = self.call("sh", "-c", pre, payload=event, code=2).stderr
                for path in paths:
                    self.assertIn("test:" + path, missing)
                    edited = self.call("sh", "-c", post, payload={"tool_input": {"file_path": path}})
                    self.assertIn("knowledge/test/cases/", edited.stdout)
                self.stage("knowledge/test/cases/orders.md")
                missing = self.call("sh", "-c", pre, payload=event, code=2).stderr
                self.assertIn("db:" + model, missing)
                self.assertNotIn("test:", missing)
                self.stage("knowledge/db/orders.md")
                self.call("sh", "-c", pre, payload=event)
                self.call("git", "read-tree", "--empty")
                self.stage("src/api/orders.spec.yaml", "knowledge/api/orders.md")
                self.call("sh", "-c", pre, payload=event)

    def test_custom_preset_preserves_existing_overlap_precedence(self):
        custom = json.loads((ROOT / "hlkb-hooks/presets.json").read_text())["default"]
        config = self.project / "custom.json"
        config.write_text(json.dumps(custom))
        self.call(sys.executable, ROOT / "hlkb-hooks/configure.py", "--preset", config)
        pre = json.loads(self.settings.read_text())["hooks"]["PreToolUse"][-1]["hooks"][0]["command"]
        self.stage("src/models/order.test.ts", "knowledge/db/orders.md")
        self.call("sh", "-c", pre, payload={"tool_input": {"command": "git commit -m orders"}})

    def test_raw_evidence_is_local_even_when_tracked_or_pre_staged(self):
        self.call(sys.executable, ROOT / "hlkb-hooks/configure.py")
        pre = json.loads(self.settings.read_text())["hooks"]["PreToolUse"][-1]["hooks"][0]["command"]
        local = "knowledge/test/evidence/round one/payload.txt"
        self.stage(local)
        for command in ("git commit -qm one", "git commit --no-verify", "git commit -m '[skip-kb-sync]'"):
            self.assertIn(local, self.call("sh", "-c", pre, payload={"tool_input": {"command": command}}, code=2).stderr)
        self.assertEqual(self.call("git", "diff", "--cached", "--name-only").stdout.strip(), local)
        self.stage("knowledge/test/reports/r1.md")
        selected = "git commit --only -- knowledge/test/reports/r1.md"
        self.call("sh", "-c", pre, payload={"tool_input": {"command": selected}})
        self.assertIn(local, self.call("sh", "-c", pre, code=2,
                      payload={"tool_input": {"command": selected.replace("--only", "--include")}}).stderr)
        self.call("git", "-c", "user.name=Test", "-c", "user.email=t@example.org", "commit", "-qm", "old project")
        self.stage("knowledge/test/reports/r2.md")
        (self.project / local).write_text("working evidence")
        self.call("sh", "-c", pre, payload={"tool_input": {"command": "git commit -m report"}})
        for command in ("git commit -am update", "git commit -m '--' -a", f"git commit -- '{local}'"):
            self.assertIn(local, self.call("sh", "-c", pre, payload={"tool_input": {"command": command}}, code=2).stderr)
        self.assertEqual((self.project / local).read_text(), "working evidence")
        self.assertEqual(self.call("git", "diff", "--cached", "--name-only").stdout.strip(), "knowledge/test/reports/r2.md")

    def test_evidence_cleanup_checks_the_candidate_and_keeps_original_file_and_index(self):
        self.call(sys.executable, ROOT / "hlkb-hooks/configure.py")
        pre = json.loads(self.settings.read_text())["hooks"]["PreToolUse"][-1]["hooks"][0]["command"]
        raw = "knowledge/test/evidence/log.txt"
        original = self.project / raw
        def check(statement, expected):
            before = self.call("git", "ls-files", "-s").stdout
            result = self.call("sh", "-c", pre, payload={"tool_input": {"command": statement}}, code=expected)
            self.assertEqual(self.call("git", "ls-files", "-s").stdout, before)
            if expected:
                self.assertIn(raw, result.stderr)
        self.stage(raw)
        self.call("git", "-c", "user.name=Test", "-c", "user.email=t@example.org", "commit", "-qm", "legacy")
        self.call("git", "rm", "--cached", "--", raw)
        original.write_text("changed private content after removal\n")
        oid = self.call("git", "hash-object", raw).stdout.strip()
        check("git commit -m stop-tracking", 0)
        check("git commit -am stop-tracking", 0)
        # Git --only explicitly selects the HEAD path from disk and would put the changed bytes back.
        check("git commit --only -- " + raw, 2)
        self.call("git", "cat-file", "-e", oid, code=1)
        self.call("git", "-c", "user.name=Test", "-c", "user.email=t@example.org", "commit", "-qm", "authorized removal")
        self.assertEqual(original.read_text(), "changed private content after removal\n")
        # A newly staged blob is present in an ordinary commit even when its worktree file is gone.
        self.call("git", "add", raw)
        original.unlink()
        self.stage("knowledge/test/reports/r.md")
        check("git commit -m report", 2)
        check("git commit -am report", 0)
        check("git commit --include -- knowledge/test/reports/r.md", 2)
        check("git commit --only -- knowledge/test/reports/r.md", 0)

    def test_scope_rejects_implicit_parent_and_enforces_explicit_nested_project(self):
        component = self.project / "components/nested"
        component.mkdir(parents=True)
        (component / "package.json").write_text("{}")
        other = self.project / "src/api/other.ts"
        other.parent.mkdir(parents=True)
        other.write_text("other")
        self.call("git", "add", "--", str(other))
        hook = ("bash", ROOT / "hlkb-hooks/install.sh")
        perm = (sys.executable, ROOT / "hl-permission/permissions.py")
        for cmd in (hook, perm):
            result = subprocess.run(cmd, cwd=component, capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(str(component), result.stderr)
            self.assertIn(str(self.project), result.stderr)
            self.assertFalse(self.settings.exists())
            self.call(*cmd, "--root", component)
        settings = json.loads((component / ".claude/settings.local.json").read_text())
        self.assertEqual(settings["permissions"]["allow"], [
            f"Edit(/{component}/**)", f"Read(/{component}/**)"])
        pre = settings["hooks"]["PreToolUse"][-1]["hooks"][0]["command"]
        event = {"tool_input": {"command": "git commit -m sample"}}
        self.call("sh", "-c", pre, payload=event)
        route = "components/nested/apps/service/routes/list.ts"
        self.stage(route)
        self.assertIn("apps/service/routes/list.ts", self.call("sh", "-c", pre, payload=event, code=2).stderr)
        self.stage("components/nested/knowledge/api/list.md")
        self.call("sh", "-c", pre, payload=event)
        self.call(*perm, "--root", component, "--off")
        self.call(*hook, "--root", component, "--uninstall")
        self.assertFalse(self.settings.exists())

    def test_home_git_root_requires_explicit_project_even_without_markers(self):
        child = self.project / "Documents/tool"
        child.mkdir(parents=True)
        for cmd in (("bash", ROOT / "hlkb-hooks/install.sh", "--dry-run"),
                    (sys.executable, ROOT / "hl-permission/permissions.py")):
            run = subprocess.run(cmd, cwd=child, env={**os.environ, "HOME": str(self.project)},
                                 capture_output=True, text=True)
            self.assertNotEqual(run.returncode, 0)
            self.assertIn("--root", run.stderr)
        self.assertFalse(self.settings.exists())
        self.assertFalse((self.project / ".hlskills").exists())

    def test_monorepo_route_has_same_scope_after_an_unrelated_file_is_staged(self):
        self.call(sys.executable, ROOT / "hlkb-hooks/configure.py")
        hooks = json.loads(self.settings.read_text())["hooks"]
        pre = hooks["PreToolUse"][-1]["hooks"][0]["command"]
        post = hooks["PostToolUse"][-1]["hooks"][0]["command"]
        route = "apps/v4/server/routes/init.get.ts"
        event = {"tool_input": {"command": "git commit -m sample"}}
        edited = {"tool_input": {"file_path": str(self.project / route)}}
        context = json.loads(self.call("sh", "-c", post, payload=edited).stdout)["hookSpecificOutput"]
        self.assertEqual(context["hookEventName"], "PostToolUse")
        self.assertIn("api", context["additionalContext"])
        excluded = "vendor/server/routes/test.ts"
        self.stage(excluded)
        self.call("sh", "-c", pre, payload=event)
        self.assertEqual(self.call("sh", "-c", post, payload={"tool_input": {"file_path": excluded}}).stdout, "")
        self.stage(route)
        for extra in (None, "src/entry.ts"):
            if extra:
                self.stage(extra)
            blocked = self.call("sh", "-c", pre, payload=event, code=2)
            self.assertIn(route, blocked.stderr)
            self.assertNotIn(excluded, blocked.stderr)
        self.stage("knowledge/api/routes.md")
        self.call("sh", "-c", pre, payload=event)

    def test_defensive_hook_example_accepts_and_blocks_harmless_event_text(self):
        guide = (ROOT / "hlhooks/SKILL.md").read_text()
        template = guide.split("## 完整模板", 1)[1]
        settings = json.loads(re.search(r"```json\n(.*?)\n```", template, re.S)[1])
        for event, index, payload in (("PreToolUse", 2, {"tool_input": {"command": "git commit -m sample"}}),
                                      ("PostToolUse", 0, {"tool_response": {"stderr": "Error: unavailable"}})):
            cmd = settings["hooks"][event][index]["hooks"][0]["command"]
            context = json.loads(self.call("sh", "-c", cmd, payload=payload).stdout)["hookSpecificOutput"]
            self.assertEqual(context["hookEventName"], event)
            self.assertTrue(context["additionalContext"])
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
