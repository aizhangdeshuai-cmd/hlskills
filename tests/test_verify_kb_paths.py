import os
from pathlib import Path
import subprocess
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "hlkb-hooks" / "verify-paths.sh"
KB = "knowledge/"


class KnowledgePathCheck(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.project = Path(temp.name) / "project with spaces"
        self.project.mkdir()

    def put(self, name, content):
        path = self.project / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        return path

    def check(self, *arguments, env=None):
        return subprocess.run(
            ["bash", SCRIPT, *arguments], cwd=self.project, capture_output=True, text=True, env=env
        )

    def test_every_path_rule_reports_by_default_and_fails_in_strict_mode(self):
        for index, (prefix, ext) in enumerate([(".hl/", "md"), ("src/", "tsx"), ("docs/", "md"), (".", "yaml")]):
            name = f"nested folder/item {index}.{ext}"
            with self.subTest(prefix=prefix):
                file = self.put(name, "# intro\n" + prefix + KB + "orders")
                for args, code in [([self.project], 0), (["--strict", self.project], 1)]:
                    result = self.check(*args)
                    self.assertEqual(result.returncode, code, result.stderr)
                    self.assertIn(f"{name}:2", result.stdout)
                    self.assertIn("发现 1 处", result.stdout)
                file.unlink()

    def test_all_findings_including_the_eleventh_are_counted(self):
        self.put("config.json", (f'  ".{KB}orders"\n' * 13))
        result = self.check("--strict")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("config.json:13", result.stdout)
        self.assertIn("发现 13 处", result.stdout)

    def test_scopes_keep_only_the_documented_exceptions(self):
        for name in ["CLAUDE.md", "AGENTS.md", "knowledge/adr/README.md",
                     "knowledge/adr/0002-paths.md", "knowledge/test/evidence/run1/log.md", "hlkb/SKILL.md", "hlkb-hooks/SKILL.md"]:
            self.put(name, "docs/" + KB)
        for name in ["notes.py", "nested project/AGENTS.md", "knowledge/adr/unreviewed.md"]:
            self.put(name, "docs/" + KB)
        self.put("good.md", "docs/knowledgeable/ and src/knowledge-base/\n" + KB + "README.md")
        self.put(".hl/memory/working.md", "work")
        result = self.check("--strict")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("nested project/AGENTS.md:1", result.stdout)
        self.assertIn("knowledge/adr/unreviewed.md:1", result.stdout)
        self.assertIn("发现 2 处", result.stdout)
        self.assertIn("knowledge/ 存在（3 个", result.stdout)
        self.assertIn(".hl/memory/ 存在（1 个", result.stdout)

    def test_scan_prunes_each_nested_knowledge_evidence_directory(self):
        self.put("packages/shop/knowledge/test/evidence/r1/note.md", "docs/" + KB)
        report = "packages/shop/knowledge/test/reports/r1/note.md"
        self.put(report, "docs/" + KB)
        result = self.check("--strict")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn(report, result.stdout)
        self.assertIn("发现 1 处", result.stdout)
        self.assertNotIn("/evidence/", result.stdout)

    def test_enumeration_and_read_errors_are_not_reported_as_a_clean_scan(self):
        self.put("targets.md", "ordinary file")
        for program in ["find", "awk"]:
            with self.subTest(program=program):
                fake = self.put("tools/" + program, "#!/bin/sh\necho fixture-scan-error >&2\nexit 2\n")
                fake.chmod(0o755)
                env = dict(os.environ, PATH=str(fake.parent) + os.pathsep + os.environ["PATH"])
                for args in [[], ["--strict"]]:
                    result = self.check(*args, env=env)
                    self.assertEqual(result.returncode, 2, result.stderr)
                    self.assertIn("fixture-scan-error", result.stderr)
                    self.assertNotIn("检查通过", result.stdout)
                fake.unlink()

    def test_missing_optional_directories_do_not_fail_strict_mode(self):
        result = self.check("--strict")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("尚未创建", result.stdout)
        self.assertIn("未使用", result.stdout)


if __name__ == "__main__":
    unittest.main()
