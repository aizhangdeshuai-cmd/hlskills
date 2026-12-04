"""Behavior checks for release notes, history windows and push previews."""
import json
import os
import re
import shlex
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


ROOT = Path(__file__).resolve().parents[1]


class GitToolChecks(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.repo = self.base / "work"
        self.repo.mkdir()
        self.env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        self.git("init", "-q")
        self.git("symbolic-ref", "HEAD", "refs/heads/topic")
        self.git("config", "user.name", "Tester")
        self.git("config", "user.email", "tester@example.invalid")

    def run_command(self, *cmd, **kwargs):
        return subprocess.run(cmd, cwd=self.repo, env=self.env, capture_output=True, text=True, **kwargs)

    def git(self, *args):
        return self.run_command("git", *args, check=True).stdout.strip()

    def commit(self, name, content, date=None):
        (self.repo / name).write_text(content, encoding="utf-8")
        self.git("add", "--", name)
        if date:
            self.env.update(GIT_AUTHOR_DATE=date, GIT_COMMITTER_DATE=date)
        self.git("commit", "-qm", name)
        return self.git("rev-parse", "HEAD")

    def verify_release(self, *options):
        sha = self.git("rev-parse", "HEAD")
        ci = self.base / "ci.json"
        ci.write_text(json.dumps({"workflowName": "unit", "headSha": sha,
                                  "status": "completed", "conclusion": "success"}))
        return self.run_command(sys.executable, "-B", ROOT / "hlrelease/verify-release.py",
                                "--tag", "v2.0", "--commit", sha, "--ci", ci,
                                "--version-file", "VERSION", "--require-workflow", "unit", *options)

    def test_prepared_notes_check_target_body_against_previous_tag(self):
        self.commit("VERSION", "2.0\n")
        notes = "## [2.0]\n- Added exports.\n- Added reports.\n## [1.0]\n- Original.\n"
        self.commit("CHANGELOG.md", notes)
        self.git("tag", "old")
        self.assertEqual(self.verify_release().returncode, 0)
        self.commit("CHANGELOG.md", notes.replace("Original", "Earlier correction"))
        result = self.verify_release("--previous-tag", "old")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("v2.0 的正文", result.stderr)

        self.commit("CHANGELOG.md", notes.replace("Added reports.", "Added reports. Shipped in #27."))
        self.assertEqual(self.verify_release("--previous-tag", "old").returncode, 0)

    def test_custom_inline_notes_and_first_changelog_in_existing_project(self):
        self.commit("VERSION", "2.0\n")
        self.git("tag", "no-log")
        notes = "v2.0 | Order report\nv1.0 | Older report\n"
        self.commit("CHANGELOG.md", notes)
        self.git("tag", "prewritten")
        template = ("--changelog-entry", "{tag} | {note}")
        self.assertEqual(self.verify_release(*template, "--previous-tag", "no-log").returncode, 0)
        self.commit("CHANGELOG.md", notes.replace("Older report", "Corrected old note"))
        self.assertNotEqual(self.verify_release(*template, "--previous-tag", "prewritten").returncode, 0)
        self.commit("CHANGELOG.md", notes.replace("Order report", "Order report including taxes"))
        self.assertEqual(self.verify_release(*template, "--previous-tag", "prewritten").returncode, 0)

    def test_custom_inline_note_also_checks_new_section_body(self):
        self.commit("VERSION", "2.0\n")
        old = "v2.0 | Maintenance\n- Fixed old issue.\nv1.0 | Older report\n"
        self.commit("CHANGELOG.md", old)
        self.git("tag", "before-body")
        self.commit("CHANGELOG.md", old.replace("Fixed old issue.", "Fixed old issue and callback retry."))
        result = self.verify_release("--changelog-entry", "{tag} | {note}", "--previous-tag", "before-body")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_profile_includes_window_edges_across_an_older_child(self):
        self.commit("before", "file", "2024-05-31T23:59:59Z")
        self.commit("first", "file", "2024-06-01T00:00:00Z")
        self.commit("old-child", "file", "2024-05-01T12:00:00Z")
        self.commit("last", "file", "2024-06-30T23:59:59Z")
        self.commit("after", "file", "2024-07-01T00:00:00Z")
        result = self.run_command(sys.executable, "-B", ROOT / "hllegacy/git_profile.py",
                                  "--root", self.repo, "--since", "2024-06-01",
                                  "--until", "2024-06-30", check=True)
        for row in ("全部提交 | 2", "非合并提交 | 2", "| first | 1 |", "| last | 1 |"):
            self.assertIn(row, result.stdout)
        for name in ("before", "old-child", "after"):
            self.assertNotIn(f"| {name} |", result.stdout)

    def test_shallow_boundary_cannot_count_snapshot_as_changed_files(self):
        self.commit("inherited", "never changed again", "2024-06-01T00:00:00Z")
        self.commit("middle", "boundary", "2024-06-02T00:00:00Z")
        self.commit("leaf", "visible change", "2024-06-03T00:00:00Z")
        shallow = self.base / "shallow"
        self.git("clone", "-q", "--depth=2", self.repo.as_uri(), str(shallow))
        command = [sys.executable, "-B", ROOT / "hllegacy/git_profile.py", "--root", shallow,
                   "--since", "2024-06-01", "--until", "2024-06-03"]
        output = self.run_command(*command, check=True).stdout
        for row in ("1 个浅边界", "全部提交 | 2", "可核算的非合并提交 | 1", "文件改动次数 | 1", "| leaf | 1"):
            self.assertIn(row, output)
        self.assertNotIn("| inherited |", output)
        self.assertNotIn("| middle |", output)
        boundary_only = self.run_command(*command, "--ref", "HEAD~1", check=True).stdout
        self.assertIn("改动规模未知", boundary_only)
        self.assertNotIn("| 热点文件", boundary_only)

    def test_documented_knowledge_stage_keeps_evidence_local_in_first_and_later_commits(self):
        guide = (ROOT / "hlgit/SKILL.md").read_text()
        command = shlex.split(re.search(r"`(git add -A -- knowledge/ [^`]+)`", guide)[1])
        kb = self.repo / "apps/shop/knowledge"
        raw = kb / "test/evidence"
        raw.mkdir(parents=True)
        (kb / ".gitignore").write_text("/test/evidence/\n")
        old = kb / "old.md"
        old.write_text("canonical note")
        for populated in (False, True):
            if populated:
                (raw / "sample.txt").write_text("fixture")
            result = subprocess.run(command, cwd=kb.parent, env=self.env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(set(self.git("diff", "--cached", "--name-only").splitlines()),
                             {"apps/shop/knowledge/.gitignore", "apps/shop/knowledge/old.md"})
        self.git("commit", "-qm", "initial book")
        raw_file = raw / "sample.txt"
        self.git("add", "-f", "--", str(raw_file))
        self.git("commit", "-qm", "legacy tracked sample")
        raw_file.write_text("local edit")
        self.git("add", "-u", "--", str(raw_file))
        staged = self.git("rev-parse", ":apps/shop/knowledge/test/evidence/sample.txt")
        raw_file.write_text("another local edit")
        old.rename(kb / "new.md")
        result = subprocess.run(command, cwd=kb.parent, env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.git("rev-parse", ":apps/shop/knowledge/test/evidence/sample.txt"), staged)
        self.assertEqual(set(self.git("ls-files").splitlines()), {
            "apps/shop/knowledge/.gitignore", "apps/shop/knowledge/new.md", "apps/shop/knowledge/test/evidence/sample.txt"})

    def test_new_branch_preview_checks_every_projects_reachable_history(self):
        self.git("remote", "add", "origin", str(self.base / "unused-remote"))
        raw = Path("apps/shop/knowledge/test/evidence/r1/mock.txt")
        (self.repo / raw.parent).mkdir(parents=True)
        exposed = self.commit(raw, "fixture")
        cmd = ("bash", ROOT / "push-to-github.sh", "topic")
        current = self.run_command(*cmd, input="no\n")
        self.assertNotEqual(current.returncode, 0)
        self.assertIn(str(raw), current.stderr)
        self.git("rm", "--", str(raw))
        self.git("commit", "-qm", "remove local fixture")
        cleaned = self.run_command(*cmd, input="no\n")
        self.assertNotEqual(cleaned.returncode, 0)
        self.assertIn(exposed, cleaned.stderr)

    def test_publication_needs_a_verified_base_covering_shallow_history(self):
        self.commit("seed", "original")
        base = self.commit("change", "boundary")
        candidate = self.commit("new", "new change")
        shallow = self.base / "shallow"
        self.git("clone", "-q", "--depth=2", self.repo.resolve().as_uri(), str(shallow))
        check = [sys.executable, "-B", ROOT / "hlgit/publication.py", candidate]
        def run(*args):
            return subprocess.run([*check, *args], cwd=shallow, env=self.env, text=True, capture_output=True)
        self.assertIn("浅克隆", run().stderr)
        verified = run("--base", base)
        self.assertEqual(verified.returncode, 0, verified.stderr)
        self.assertEqual(verified.stdout.strip(), "lease")

    def test_push_rejects_raw_evidence_even_when_deleted_in_a_later_commit(self):
        base = self.commit("initial", "project")
        remote = self.base / "remote.git"
        self.git("init", "--bare", "-q", str(remote))
        self.git("remote", "add", "origin", str(remote))
        self.git("push", "-q", "origin", "topic")
        evidence = "knowledge/test/evidence/capture.png"
        (self.repo / evidence).parent.mkdir(parents=True)
        exposed = self.commit(evidence, "raw capture")
        cmd = ("bash", ROOT / "push-to-github.sh", "topic")
        self.assertNotEqual(self.run_command(*cmd, input="yes\n").returncode, 0)
        self.git("rm", "-q", evidence)
        self.git("commit", "-qm", "remove capture")
        result = self.run_command(*cmd, input="yes\n")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("knowledge/test/evidence/", result.stderr)
        self.assertEqual(self.git("--git-dir", str(remote), "rev-parse", "refs/heads/topic"), base)

        # If only the deletion is outgoing, allow the cleanup and its formal report.
        self.git("push", "-q", "origin", f"{exposed}:refs/heads/topic")
        report = "knowledge/test/reports/round-1.md"
        (self.repo / report).parent.mkdir(parents=True)
        clean = self.commit(report, "verification summary")
        # A removed remote branch would receive the entire history, including the capture.
        self.git("--git-dir", str(remote), "update-ref", "-d", "refs/heads/topic")
        self.assertNotEqual(self.run_command(*cmd, input="yes\n").returncode, 0)
        self.assertNotEqual(self.run_command("git", "--git-dir", str(remote), "show-ref",
                                             "--verify", "refs/heads/topic").returncode, 0)
        self.git("--git-dir", str(remote), "update-ref", "refs/heads/topic", exposed)
        result = self.run_command(*cmd, input="yes\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.git("--git-dir", str(remote), "rev-parse", "refs/heads/topic"), clean)

    def test_push_previews_both_branch_states_and_hides_transport_output(self):
        old = self.commit("initial", "contents")
        self.commit("added", "new")
        self.git("remote", "add", "origin", "https://example.invalid/private-url-marker")
        shim = self.base / "git"
        shim.write_text("#!/bin/sh\n"
                        'if [ "$1" = push ]; then\n'
                        '  echo "transport-error-marker" >&2\n'
                        '  exit 17\nfi\n'
                        'exec "$REAL_GIT" "$@"\n')
        shim.chmod(0o755)
        self.env["REAL_GIT"] = shutil.which("git")
        self.env["PATH"] = os.pathsep.join((str(self.base), self.env["PATH"]))
        cmd = ("bash", ROOT / "push-to-github.sh", "topic")
        new = self.run_command(*cmd, input="no\n", check=True)
        self.assertIn("尚无 origin/topic 跟踪记录", new.stdout)
        self.assertIn("initial", new.stdout)
        self.assertIn("已取消", new.stdout)
        self.assertNotIn("private-url-marker", new.stdout + new.stderr)
        self.git("update-ref", "refs/remotes/origin/topic", old)
        failure = self.run_command(*cmd, input="yes\n")
        self.assertNotEqual(failure.returncode, 0)
        self.assertIn("本地领先跟踪分支: 1", failure.stdout)
        self.assertIn("退出码 17", failure.stdout)
        self.assertNotIn("transport-error-marker", failure.stdout + failure.stderr)
        self.assertNotIn("private-url-marker", failure.stdout + failure.stderr)


if __name__ == "__main__":
    unittest.main()
