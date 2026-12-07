"""Structural checks for the skill library."""
import re
import unittest
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]
SKILL_DIRS = sorted(p.parent for p in ROOT.glob("hl*/SKILL.md"))
COMMANDS = {p.stem for p in (ROOT / ".claude/commands").glob("*.md")}
FENCE = chr(96) * 3
TICK = chr(96)


def frontmatter(path):
    text = path.read_text(encoding="utf-8")
    match = re.match(r"^---\n(.*?)\n---", text, re.S)
    if not match:
        raise AssertionError(f"{path} 缺少 frontmatter")
    data = {}
    for line in match.group(1).splitlines():
        key, sep, value = line.partition(":")
        if sep:
            data[key.strip()] = value.strip()
    return data


def strip_code(text):
    text = re.sub(FENCE + r".*?" + FENCE, "", text, flags=re.S)
    return re.sub(TICK + r"[^" + TICK + r"\n]*" + TICK, "", text)


def headings(path):
    text = path.read_text(encoding="utf-8")
    return [
        re.sub(r"[^\w\u4e00-\u9fff]+", "", name.lower())
        for name in re.findall(r"^#{1,6}\s+(.+)$", text, re.M)
    ]


def norm(text):
    return re.sub(r"[^\w\u4e00-\u9fff]+", "", text.lower())


class SkillStructure(unittest.TestCase):
    def test_index_lists_every_skill_once(self):
        index = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        linked = re.findall(r"\]\((hl[a-z0-9-]+)/SKILL\.md\)", index)
        self.assertEqual(sorted(linked), [path.name for path in SKILL_DIRS])
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        for filename, source in (("SKILL.md", index), ("README.md", readme)):
            with self.subTest(filename=filename):
                counts = re.findall(r"(\d+)\s*项子技能", source)
                self.assertTrue(counts, f"{filename} 缺少子技能总数")
                for count in counts:
                    self.assertEqual(int(count), len(SKILL_DIRS), f"{filename} 声明的子技能数与实际目录不符")

    def test_frontmatter_and_trigger(self):
        for folder in SKILL_DIRS:
            data = frontmatter(folder / "SKILL.md")
            self.assertEqual(data.get("name"), folder.name)
            description = data.get("description", "")
            self.assertTrue(description, f"{folder.name} 缺 description")
            self.assertRegex(
                description,
                r"Use when|用于|调用",
                f"{folder.name} 的 description 缺可判定触发语",
            )

    def test_claimed_commands_exist(self):
        for folder in SKILL_DIRS:
            description = frontmatter(folder / "SKILL.md").get("description", "")
            for command in re.findall(r"通过\s*/(hl[a-z0-9-]+)\s*调用", description):
                self.assertIn(command, COMMANDS, f"{folder.name} 承诺 /{command} 但无命令壳")

    def test_no_dead_command_links(self):
        for folder in SKILL_DIRS:
            text = (folder / "SKILL.md").read_text(encoding="utf-8")
            self.assertNotIn("## 关联命令", text, f"{folder.name} 仍使用关联命令标题")
            for section in re.findall(r"## 相关技能\n(.*?)(?=\n## |\Z)", text, re.S):
                for command in re.findall(TICK + r"/(hl[a-z0-9-]+)" + TICK, section):
                    self.assertIn(
                        command,
                        COMMANDS,
                        f"{folder.name} 的相关技能仍把 /{command} 当命令",
                    )

    def test_path_norm_block_at_end(self):
        for folder in SKILL_DIRS:
            lines = [
                line.strip()
                for line in (folder / "SKILL.md").read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            for index, line in enumerate(lines):
                if "路径规范" in line and line.startswith(">"):
                    self.assertGreaterEqual(
                        index,
                        len(lines) - 2,
                        f"{folder.name} 的路径规范块不在文末",
                    )

    def test_local_links_and_anchors_resolve(self):
        files = [ROOT / "SKILL.md", ROOT / "README.md"]
        files += [path / "SKILL.md" for path in SKILL_DIRS]
        files += sorted((ROOT / "agents").glob("*.md"))
        files += [ROOT / "docs/roles.md", ROOT / "docs/upstreams.md"]
        for source in files:
            text = strip_code(source.read_text(encoding="utf-8"))
            for target in re.findall(r"\]\(([^)\s]+)\)", text):
                if re.match(r"^(https?:|mailto:|#)", target):
                    continue
                file_part, _, anchor = target.partition("#")
                destination = (source.parent / unquote(file_part)).resolve()
                self.assertTrue(
                    destination.exists(),
                    f"{source.relative_to(ROOT)} 链接不存在：{target}",
                )
                if anchor and destination.suffix == ".md" and not anchor.startswith("L"):
                    self.assertIn(
                        norm(unquote(anchor)),
                        headings(destination),
                        f"{source.relative_to(ROOT)} 锚点不存在：{target}",
                    )

    def test_prd_template_anchors(self):
        for name in ("enterprise-prd.md", "product-prd.md"):
            text = (ROOT / "hlpm/templates" / name).read_text(encoding="utf-8")
            for anchor in re.findall(r"\]\(#([a-z-]+)\)", text):
                self.assertIn(
                    'id="' + anchor + '"',
                    text,
                    f"{name} 的锚点 #{anchor} 没有对应 id",
                )

    def test_roles_and_agents_match(self):
        roles = (ROOT / "docs/roles.md").read_text(encoding="utf-8")
        listed = sorted(re.findall(r"\]\(\.\./agents/([a-z-]+)\.md\)", roles))
        actual = sorted(path.stem for path in (ROOT / "agents").glob("*.md"))
        self.assertEqual(listed, actual)
        self.assertEqual(len(actual), 19)


if __name__ == "__main__":
    unittest.main()
