import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


VERIFY = Path(__file__).resolve().parents[1] / "hlrelease" / "verify-release.py"


class MigrationRecoveryHandoff(unittest.TestCase):
    def test_risky_migrations_follow_the_same_recovery_policy_through_deployment(self):
        root = VERIFY.parents[1]
        anchor = "数据恢复演练"
        self.assertIn(f"\n## {anchor}\n", (root / "hldb/SKILL.md").read_text())
        for guide in ("hldev/delivery.md", "hlreview/SKILL.md", "hlrelease/SKILL.md", "hldeploy/SKILL.md"):
            with self.subTest(guide=guide):
                content = (root / guide).read_text()
                directions = [line for line in content.splitlines() if f"../hldb/SKILL.md#{anchor}" in line]
                self.assertTrue(any("丢失数据" in line for line in directions),
                                "应向有数据丢失风险的迁移交接同一份恢复演练依据")
                self.assertNotRegex(content, r"数据库迁移必须[^。\n]*DOWN",
                                    "仅支持前向执行的项目可通过备份恢复验证")


class ReleaseVerification(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.repo = root / "work"
        self.repo.mkdir()
        self.ci = root / "ci.json"
        self.env = dict(os.environ, GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        self.git("init", "-q")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.invalid")
        self.git("init", "--bare", "-q", str(root / "remote.git"))
        self.git("remote", "add", "origin", str(root / "remote.git"))
        self.prepare("1.0.0")
        self.old = self.commit()
        self.git("tag", "v1.0.0")
        self.prepare("1.1.0")
        self.sha = self.commit()
        self.evidence(self.sha)

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.repo, env=self.env, text=True).strip()

    def prepare(self, version):
        (self.repo / "package.json").write_text(json.dumps({"version": version}))
        (self.repo / "CHANGELOG.md").write_text(f"# Release {version}\n修复订单 CSV 导出\n")

    def commit(self):
        self.git("add", ".")
        self.git("commit", "-qm", "release files")
        return self.git("rev-parse", "HEAD")

    def evidence(self, sha, conclusion="success", status="completed"):
        row = dict(workflowName="unit", headSha=sha, conclusion=conclusion, status=status)
        self.ci.write_text(json.dumps([row]))

    def verify(self, *extra, sha=None, success, previous=False, required=("unit",)):
        result = subprocess.run(
            [sys.executable, str(VERIFY), "--tag", "v1.1.0", "--commit", sha or self.sha,
             "--ci", str(self.ci), "--version-file", "package.json",
             *(value for workflow in required for value in ("--require-workflow", workflow)),
             *(["--previous-tag", "v1.0.0"] if previous else []), *extra],
            cwd=self.repo, env=self.env, text=True, capture_output=True,
        )
        self.assertEqual(result.returncode == 0, success, result.stderr + result.stdout)
        return result

    def test_candidate_must_include_release_version_and_current_changelog(self):
        self.verify(success=True)
        self.evidence(self.old)
        self.verify(sha=self.old, success=False)
        self.evidence(self.sha)
        (self.repo / "CHANGELOG.md").write_text("uncommitted release notes")
        self.verify(success=False)
        (self.repo / "CHANGELOG.md").write_text(self.git("show", self.old + ":CHANGELOG.md") + "\n")
        stale = self.commit()
        self.evidence(stale)
        self.verify(sha=stale, success=False)
        self.verify(sha=stale, previous=True, success=False)

    def test_changelog_uses_the_projects_version_entry(self):
        for heading in ("## [1.1.0-beta]", "## 1.1.01", "## Version 1.1.1 released (replaces 1.1.0)"):
            (self.repo / "CHANGELOG.md").write_text(heading)
            candidate = self.commit()
            self.evidence(candidate)
            self.verify(sha=candidate, success=False)
        (self.repo / "CHANGELOG.md").write_text("版本 1.1.0 的发布记录\n订单 CSV 修复\n")
        custom = self.commit()
        self.evidence(custom)
        self.verify("--changelog-entry", "版本 {version} 的发布记录", sha=custom, success=True)
        self.verify("--changelog-entry", "Release {tag}", sha=custom, success=False)

    def test_only_notes_in_the_requested_release_section_count(self):
        for notes, success in [
            ("## [1.1.0]\n", False),
            ("## [1.1.0]\n### Fixed\n<!-- note -->\n---\n[1.1.0]: /compare\n", False),
            ("## [1.1.0]\n- TODO\n- [ ] **TBD**\n- [x]\n- 待补充。\nNo changes.\n", False),
            ("## [1.1.0]\n### Fixed\n## [1.0.0]\n修复旧导出行为\n", False),
            ("~~~md\n## [1.1.0]\n演示文档的版本格式\n~~~\n", False),
            ("## [1.1.0]\n### Changed\n- 新增订单导出\n## [1.0.0]\n", True),
            ("## [1.1.0]\n由于签名到期，本次用新签名重发同一功能版本。\n", True),
            ("## [1.1.0]\n- #412\n", True),
        ]:
            with self.subTest(notes=notes):
                (self.repo / "CHANGELOG.md").write_text(notes)
                candidate = self.commit()
                self.evidence(candidate)
                self.verify(sha=candidate, previous=True, success=success)

    def test_custom_changelog_stops_at_the_next_release(self):
        for text, success in [("", False), ("重建相同源码以更新签名", True)]:
            with self.subTest(text=text):
                (self.repo / "CHANGELOG.md").write_text(f"发布 v1.1.0\n{text}\n发布 v1.0.0\n上一版的修改\n")
                candidate = self.commit()
                self.evidence(candidate)
                self.verify("--changelog-entry", "发布 {tag}", sha=candidate, previous=True, success=success)

    def test_custom_inline_changelog_verifies_the_notes_field(self):
        for note, success in [("TBD", False), ("#417", True)]:
            with self.subTest(note=note):
                (self.repo / "CHANGELOG.md").write_text(f"v1.1.0 | {note}\nv1.0.0 | 旧版说明\n")
                candidate = self.commit()
                self.evidence(candidate)
                self.verify("--changelog-entry", "{tag} | {note}", sha=candidate, success=success)

    @unittest.skipIf(sys.version_info < (3, 11), "pyproject.toml 解析需要 Python 3.11+")
    def test_static_python_version_cannot_be_overridden_by_a_reported_value(self):
        manifest = self.repo / "pyproject.toml"
        manifest.write_text('[project]\nversion = "1.0.0"\n')
        candidate = self.commit()
        self.evidence(candidate)
        options = ("--version-file", manifest.name, "--source-version", "1.1.0")
        self.verify(*options, sha=candidate, success=False)
        manifest.write_text('[project]\ndynamic = ["version"]\n')
        candidate = self.commit()
        self.evidence(candidate)
        self.verify(*options, sha=candidate, success=True)

    def test_required_ci_must_succeed_on_the_same_sha(self):
        for sha, conclusion, status in [(self.old, "success", "completed"), (self.sha, "failure", "completed"),
                                        (self.sha, "success", "in_progress")]:
            with self.subTest(sha=sha, conclusion=conclusion, status=status):
                self.evidence(sha, conclusion, status)
                self.verify(success=False)
        self.ci.write_text("[]")
        self.verify(success=False)

    def test_all_required_workflows_have_one_result(self):
        unit = json.loads(self.ci.read_text())[0]
        integration = dict(unit, workflowName="integration")
        self.verify("--require-workflow", "unit", success=False)
        for records, success in [([unit], False), ([unit, integration], True),
                                 ([unit, integration, integration], False),
                                 ([unit, dict(integration, headSha=self.old)], False)]:
            with self.subTest(records=records):
                self.ci.write_text(json.dumps(records))
                self.verify("--require-workflow", "integration", success=success)

    def test_missing_policy_or_anonymous_ci_cannot_certify_candidate(self):
        self.verify(required=(), success=False)
        unit = json.loads(self.ci.read_text())[0]
        for missing in (None, "", "  "):
            self.ci.write_text(json.dumps([unit, dict(unit, workflowName=missing)]))
            self.verify(success=False)

    def test_pipeline_notes_belong_to_successful_run_for_same_tag_and_commit(self):
        (self.repo / "CHANGELOG.md").unlink()
        candidate = self.commit()
        self.evidence(candidate)
        run = dict(json.loads(self.ci.read_text())[0], url="https://ci.example/runs/123")
        self.ci.write_text(json.dumps([run]))
        notes = self.ci.with_name("notes.json")
        exported = dict(headSha=candidate, tag="v1.1.0", workflowName="unit",
                        url=run["url"], body="## What's changed\n- Export includes inactive orders.")
        notes.write_text(json.dumps(exported))
        self.verify("--generated-notes", str(notes), sha=candidate, success=True)
        for invalid in (dict(headSha=self.old), dict(tag="v1.0.0"), dict(url="other"),
                        dict(workflowName="unknown"), dict(body="## Heading\n- TODO"),
                        dict(body="release {version}")):
            with self.subTest(invalid=invalid):
                notes.write_text(json.dumps(dict(exported, **invalid)))
                self.verify("--generated-notes", str(notes), sha=candidate, success=False)
        for name in ({"name": "unit"}, ["unit"]):
            with self.subTest(workflowName=name):
                notes.write_text(json.dumps(dict(exported, workflowName=name)))
                result = self.verify("--generated-notes", str(notes), sha=candidate, success=False)
                self.assertIn("有效的工作流身份", result.stderr)

    def test_tag_checks_nested_candidate_and_unpublished_history_at_the_push_destination(self):
        raw = self.repo / "packages/shop/knowledge/test/evidence/round/sample.txt"
        raw.parent.mkdir(parents=True)
        raw.write_text("legacy fixture")
        exposed = self.commit()
        self.evidence(exposed)
        rejected = self.verify(sha=exposed, success=False)
        self.assertIn("packages/shop/knowledge/test/evidence/", rejected.stderr)
        raw.unlink()
        cleaned = self.commit()
        self.evidence(cleaned)
        self.assertIn(exposed, self.verify(sha=cleaned, success=False).stderr)
        pipeline_check = subprocess.run([sys.executable, "-B", VERIFY.parents[1] / "hlgit/publication.py", cleaned],
                                        cwd=self.repo, env=self.env, text=True, capture_output=True)
        self.assertNotEqual(pipeline_check.returncode, 0)
        self.assertIn(exposed, pipeline_check.stderr)
        # The named remote's fetch and push destinations may differ.
        push_repo = self.repo.parent / "publishing.git"
        self.git("init", "--bare", "-q", str(push_repo))
        self.git("remote", "set-url", "--add", "--push", "origin", str(push_repo))
        ref = "refs/heads/published"
        options = ("--publication-remote", "origin", "--published-ref", ref)
        self.git("--git-dir", str(self.repo.parent / "remote.git"), "fetch", "-q", str(self.repo), exposed + ":" + ref)
        self.git("update-ref", "refs/remotes/origin/published", exposed)
        self.verify(*options, sha=cleaned, success=False)
        self.git("--git-dir", str(push_repo), "fetch", "-q", str(self.repo), exposed + ":" + ref)
        self.verify(*options, sha=cleaned, success=True)
        self.git("--git-dir", str(push_repo), "fetch", "-q", str(self.repo), cleaned + ":refs/tags/v1.1.0")
        self.verify(*options, "--remote", "origin", "--pipeline-tag", sha=cleaned, success=True)
        self.git("--git-dir", str(push_repo), "update-ref", "-d", ref)
        self.verify(*options, sha=cleaned, success=False)

    def test_pipeline_tag_is_checked_at_origin_without_local_tag(self):
        self.verify("--remote", "origin", "--pipeline-tag", success=False)
        self.git("push", "-q", "origin", self.sha + ":refs/tags/v1.1.0")
        self.verify("--remote", "origin", "--pipeline-tag", success=True)
        self.verify("--remote", "origin", success=False)
        self.git("push", "-q", "--force", "origin", self.old + ":refs/tags/v1.1.0")
        self.verify("--remote", "origin", "--pipeline-tag", success=False)

    def test_local_tag_is_not_a_deployable_release(self):
        self.git("tag", "-a", "v1.1.0", self.sha, "-m", "v1.1.0")
        self.verify("--remote", "origin", success=False)
        tag_object = self.git("rev-parse", "--verify", "refs/tags/v1.1.0")
        self.git("push", "-q", "origin", tag_object + ":refs/tags/v1.1.0")
        self.verify("--remote", "origin", success=True)
        self.git("tag", "-fa", "v1.1.0", self.sha, "-m", "different local object")
        self.verify("--remote", "origin", success=False)


if __name__ == "__main__":
    unittest.main()
