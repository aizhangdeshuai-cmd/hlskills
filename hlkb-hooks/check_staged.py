"""PreToolUse handler embedded in the project settings when installed."""
from fnmatch import fnmatchcase
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys


def tokens_for(command):
    lexer = shlex.shlex(command, posix=True, punctuation_chars=";&|")
    lexer.whitespace_split = True
    return list(lexer)


def commits_in(command):
    tokens = tokens_for(command)
    commits = []
    prior_add = False
    for index, token in enumerate(tokens):
        if Path(token).name in {"sh", "bash"}:
            pos = index + 1
            if pos + 1 < len(tokens) and tokens[pos].startswith("-") and "c" in tokens[pos][1:]:
                nested, nested_add = commits_in(tokens[pos + 1])
                commits.extend(nested)
                prior_add = prior_add or nested_add
        if Path(token).name != "git":
            continue
        pos = index + 1
        options = []
        while pos < len(tokens):
            option = tokens[pos]
            if option in {"-C", "-c", "--git-dir", "--work-tree"} and pos + 1 < len(tokens):
                options.extend(tokens[pos:pos + 2])
                pos += 2
            elif option.startswith(("--git-dir=", "--work-tree=")) or option == "--no-pager":
                options.append(option)
                pos += 1
            else:
                break
        if pos < len(tokens) and tokens[pos] == "add":
            prior_add = True
        if pos < len(tokens) and tokens[pos] == "commit":
            args = tokens[pos + 1:]
            args = args[:next((i for i, item in enumerate(args) if item in {"&&", ";", "||", "|"}), len(args))]
            commits.append((options, args))
    return commits, prior_add


def check_commit(options, args, root_dirs, rules):
    messages = [args[i + 1] for i, arg in enumerate(args[:-1]) if arg in {"-m", "--message"}]
    messages.extend(arg.split("=", 1)[1] for arg in args if arg.startswith("--message="))
    if "--no-verify" in args or any("[skip-kb-sync]" in message for message in messages):
        return 0
    prefix = ["git", *options]
    worktree = subprocess.run([*prefix, "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    if worktree.returncode:
        print("无法确定 Git 项目根目录", file=sys.stderr)
        return 2
    root = Path(worktree.stdout.strip())
    if not ((root / ".hlskills").is_file() or (root / "knowledge").is_dir()):
        return 0
    diff = subprocess.run([*prefix, "diff", "--cached", "--name-only", "-z"], stdout=subprocess.PIPE)
    if diff.returncode:
        print("无法读取 Git 暂存路径", file=sys.stderr)
        return 2
    paths = [os.fsdecode(raw) for raw in diff.stdout.split(b"\0") if raw]
    if any(arg in {"-a", "--all"} or (arg.startswith("-") and not arg.startswith("--") and "a" in arg[1:]) for arg in args):
        unstaged = subprocess.run([*prefix, "diff", "--name-only", "-z"], stdout=subprocess.PIPE)
        if unstaged.returncode:
            print("无法读取 Git 未暂存路径", file=sys.stderr)
            return 2
        paths.extend(os.fsdecode(raw) for raw in unstaged.stdout.split(b"\0") if raw)
    if not any(re.match(f"(?:{root_dirs})/", path) for path in paths):
        return 0

    checks = []
    for label, globs, sync_dir in json.loads(rules):
        synced = any(re.match(f"(?:{sync_dir})/", path) for path in paths)
        checks.append((label, globs.split("|"), synced))
    missing = []
    for path in paths:
        for label, globs, synced in checks:
            if any(fnmatchcase(path, glob) for glob in globs):
                if not synced:
                    missing.append(f"{label}:{path}")
                break
    if missing:
        print("🚨 知识库未同步:", *missing, sep="\n", file=sys.stderr)
        print("请同步 knowledge/ 或 git commit --no-verify / commit message 加 [skip-kb-sync]", file=sys.stderr)
        return 2
    return 0


def main():
    command = json.load(sys.stdin)["tool_input"]["command"]
    try:
        commits, prior_add = commits_in(command)
    except ValueError:
        print("无法解析 Git 提交命令，请拆分执行", file=sys.stderr)
        return 2
    if not commits:
        return 0
    if prior_add:
        print("请先单独执行 git add，再执行 git commit，以便检查实际暂存文件", file=sys.stderr)
        return 2
    root_dirs, rules = sys.argv[1:]
    for options, args in commits:
        status = check_commit(options, args, root_dirs, rules)
        if status:
            return status
    return 0


if __name__ == "__main__":
    sys.exit(main())
