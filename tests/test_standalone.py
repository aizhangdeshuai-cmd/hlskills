import re
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
SKILLS = {path.parent.name: path for path in ROOT.glob("hl*/SKILL.md")}


class StandaloneSkills(unittest.TestCase):
    def test_role_catalog_and_role_handoffs_use_bundled_files(self):
        entry = (ROOT / "SKILL.md").read_text()
        catalog_path = ROOT / "docs/roles.md"
        self.assertIn("](docs/roles.md)", entry)
        catalog = catalog_path.read_text()
        roles = {p.stem: p for p in (ROOT / "agents").glob("*.md")}
        catalog_rows = re.findall(r"(?m)^\| \[([a-z-]+)\]\(\.\./agents/([a-z-]+)\.md\) \|", catalog)
        self.assertCountEqual(catalog_rows, [(name, name) for name in roles])
        for name, path in roles.items():
            with self.subTest(role=name):
                source = path.read_text()
                self.assertRegex(source, rf"\A---\nname: {re.escape(name)}\n")
                for target in re.findall(r"\]\(([^\s)#]+\.md)(?:#[^\s)]*)?\)", source):
                    if "://" not in target:
                        self.assertTrue((path.parent / target).is_file(), target)

    def test_catalog_points_to_every_bundled_skill(self):
        index = (ROOT / "SKILL.md").read_text().split("## 使用场景选择")[0]
        for name, entry in SKILLS.items():
            with self.subTest(skill=name):
                self.assertIn(f"name: {name}\n", entry.read_text())
                self.assertRegex(index, rf"(?m)^\|.*(?:`{name}`|\[{name}\]).*\|$")
        self.assertIn(f"{len(SKILLS)} 项子技能", index)

    def test_workflow_calls_only_bundled_skills(self):
        files = [ROOT / "SKILL.md", *(ROOT / ".claude/commands").glob("*.md")]
        for entry in SKILLS.values():
            files.extend(entry.parent.rglob("*.md"))
        for path in files:
            if "references" in path.parts:
                continue
            with self.subTest(file=path.relative_to(ROOT)):
                source = path.read_text()
                for target in re.findall(r"\bSkill\s+([a-z][a-z0-9-]*)", source):
                    if target != "hlxxx":  # The documentation template's placeholder
                        self.assertIn(target, SKILLS)
                self.assertNotRegex(source, r"(?:\$B\s+(?:goto|screenshot|snapshot)|[.](?:claude|agents)/skills/gstack/|[.]gstack/learnings[.]jsonl)")
                for link in re.findall(r"\]\(([^\s)#]+\.md)(?:#[^\s)]*)?\)", source):
                    if "://" not in link and (link.endswith("/SKILL.md") or link.startswith("../agents/")):
                        self.assertTrue((path.parent / link).is_file(), link)

    def test_legacy_task_names_resolve_in_local_toolbox(self):
        expected = set("""office-hours plan-ceo-review plan-eng-review autoplan retro design-consultation
                       design-review design-shotgun benchmark land-and-deploy document-generate
                       document-release scrape make-pdf setup-deploy learn""".split())
        actual = set(re.findall(r"(?m)^\| ([a-z][a-z-]+) \|", SKILLS["hltoolbox"].read_text()))
        self.assertEqual(expected, actual)

    def test_knowledge_templates_start_without_project_records(self):
        for filename in ("api.md", "state-machine.md"):
            with self.subTest(template=filename):
                lines = (ROOT / "hlkb/templates" / filename).read_text().splitlines()
                separators = [i for i, line in enumerate(lines) if re.fullmatch(r"[| :\-]+", line) and "|" in line]
                self.assertTrue(separators)
                for index in separators:
                    data = lines[index + 1:index + 2]
                    self.assertFalse(data and data[0].startswith("|"), "空白模板预填了业务数据行")


if __name__ == "__main__":
    unittest.main()
