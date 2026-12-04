"""Manage the documented project rules in .claude/settings.local.json."""
import argparse
import fcntl
import json
import os
import sys
import tempfile
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "hlsetup"))
from project_scope import project_root


def save(path, data):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as tmp:
        json.dump(data, tmp, ensure_ascii=False, indent=2)
        tmp.write("\n")
    Path(tmp.name).replace(path)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--off", action="store_true")
    parser.add_argument("--root", type=Path, help="明确指定目标业务项目")
    args = parser.parse_args()
    try:
        root = project_root(args.root)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    lock = os.open(root, os.O_RDONLY)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        update(root, args.off)
    finally:
        os.close(lock)


def update(root, off):
    settings = root / ".claude/settings.local.json"
    state = settings.with_name(".hl-permission.json")
    data = json.loads(settings.read_text()) if settings.exists() else {}
    allow = data.get("permissions", {}).get("allow", [])
    absolute = f"//{root.as_posix().lstrip('/')}/**"
    rules = [f"Edit({absolute})", f"Read({absolute})"]
    legacy = [f"Edit({root}/**)", f"Write({root}/**)",
              f"Bash(*:{root}*)", f"Read({root}/**)"]
    owned = json.loads(state.read_text()) if state.exists() else []

    if off:
        # Legacy installs had no ownership record. --off retains their exact-match removal.
        remove = owned if state.exists() else legacy + rules
        remaining = [rule for rule in allow if rule not in remove]
        if remaining != allow:
            data["permissions"]["allow"] = remaining
            save(settings, data)
        if state.exists() and owned:
            save(state, [])
        print(f"已移除 {len(allow) - len(remaining)} 项授权：{settings}")
    else:
        settings.parent.mkdir(parents=True, exist_ok=True)
        # Replace the old, ineffective rules while preserving unrelated permissions.
        stale = [rule for rule in legacy if rule in allow and rule in owned]
        allow = [rule for rule in allow if rule not in stale]
        added = [rule for rule in rules if rule not in allow]
        if added or not state.exists():
            save(state, list(dict.fromkeys(owned + added)))
        if added or stale:
            data.setdefault("permissions", {})["allow"] = allow + added
            save(settings, data)
        print(f"已添加 {len(added)} 项文件授权、移除 {len(stale)} 项旧规则：{settings}")
        print(f"匹配范围：{absolute}；Bash 命令仍按宿主权限逐项确认")


if __name__ == "__main__":
    main()
