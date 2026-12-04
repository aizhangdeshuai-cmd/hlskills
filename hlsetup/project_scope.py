"""Resolve the business project before changing its local Claude settings."""
from pathlib import Path
import subprocess


PROJECT_FILES = ("package.json", "pyproject.toml", "Cargo.toml", "go.mod", "pom.xml",
                 "build.gradle", "build.gradle.kts", "AGENTS.md", "CLAUDE.md")


def project_root(explicit):
    cwd = Path.cwd()
    if explicit is not None:
        root = explicit.expanduser().resolve(strict=True)
    else:
        git = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True)
        root = Path(git.stdout.rstrip("\n")).resolve() if git.returncode == 0 else cwd
        nested = cwd
        while nested != root and root in nested.parents:
            if any((nested / name).is_file() for name in PROJECT_FILES):
                break
            nested = nested.parent
        if nested != root or root in (Path.home().resolve(), Path(root.anchor)):
            raise ValueError(f"当前目录 {cwd}，推导根目录 {root}，请用 --root 明确指定业务项目目录。")
    if not root.is_dir():
        raise ValueError(f"项目目录不存在：{root}")
    if not (root / ".claude").resolve().is_relative_to(root):
        raise ValueError(f"{root}/.claude 指向项目之外，请核对设置位置。")
    return root
