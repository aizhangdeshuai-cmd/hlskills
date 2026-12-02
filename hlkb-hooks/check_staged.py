"""PreToolUse handler embedded in the project settings when installed."""
from fnmatch import fnmatchcase
import json
import os
from pathlib import Path
import re
import subprocess
import sys


def main():
    command = json.load(sys.stdin)["tool_input"]["command"]
    if not re.match(r"^\s*git commit", command):
        return 0
    if "no-verify" in command or "[skip-kb-sync]" in command:
        return 0
    if not (Path(".hlskills").is_file() or Path("knowledge").is_dir()):
        return 0

    root_dirs, rules = sys.argv[1:]
    diff = subprocess.run(["git", "diff", "--cached", "--name-only", "-z"], stdout=subprocess.PIPE)
    if diff.returncode:
        print("无法读取 Git 暂存路径", file=sys.stderr)
        return 2
    paths = [os.fsdecode(raw) for raw in diff.stdout.split(b"\0") if raw]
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


if __name__ == "__main__":
    sys.exit(main())
