"""Install and remove only the hook handlers owned by hlkb-hooks."""
import argparse
import fcntl
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "hlsetup"))
from project_scope import project_root

TAG = "# hlkb-hooks managed command\n"
SENTINEL_TEXT = "Created by hlkb-hooks\n"

# Exact command fingerprints of the untagged default, java and ehr hooks.
# Old installs must remain identifiable even after the active presets change.
LEGACY_HASHES = {
    "PreToolUse": {
        "7a01ff16d32d1ed180f0b8fdbbe283204d6cf6c860c6dd24341e1735967531c4",
        "b22e7551fba9a60b56383af5328899289adced4a0fbb5e7144199594f64fea58",
        "ed825f4448760403231500e73a9ced3767e103490ad0dd79366f7e2a5450e237",
    },
    "PostToolUse": {
        "c26cf2b38f1c7db3bbc95dca2061c78378f6b6c91c7794873fb3692fd3bfbf76",
        "09efcd10c610f308e52ad647759d47dc8b33965a22410aa3d48c61cbb2d99e0a",
        "c3738e5fc3d578d8ed137363bf49d70f48aac37b6c22f9a96543c2dc7d59faad",
    },
}


def commands(p, *, built_in=False):
    # Preserve the supported preset syntax in both handlers.
    for key, pattern in p.items():
        if not re.fullmatch(r"[A-Za-z0-9_./*?|()+^-]+", pattern):
            raise ValueError(f"Unsupported path pattern in {key}: {pattern!r}")
        if key.endswith("_globs") and not re.fullmatch(r"[A-Za-z0-9_./*?^-]+(?:\|[A-Za-z0-9_./*?^-]+)*", pattern):
            raise ValueError(f"Invalid shell glob in {key}: {pattern!r}")
    kinds = ("api", "db", "enum", "error")
    kinds = ("test", *kinds) if built_in else (*kinds, "test")
    rules = [("err" if kind == "error" else kind, p[f"{kind}_globs"], p[f"sync_{kind}_dir"])
             for kind in kinds]
    # Installed hooks stay self-contained if the source checkout moves.
    handler = Path(__file__).with_name("check_staged.py").read_text(encoding="utf-8")
    command = ["python3", "-c", handler, str(Path.cwd()), p["root_dirs"], json.dumps(rules)]
    return {event: (matcher, shlex.join([*command, event]))
            for event, matcher in (("PreToolUse", "Bash"), ("PostToolUse", "Write|Edit|MultiEdit"))}



def is_legacy_hook(event, handler):
    command = handler.get("command")
    return (handler.get("type") == "command" and isinstance(command, str)
            and hashlib.sha256(command.encode()).hexdigest() in LEGACY_HASHES[event])


def update(settings, previous, desired):
    hooks = settings.get("hooks", {})
    if not desired and not hooks:
        return
    settings["hooks"] = hooks
    for event in LEGACY_HASHES:
        groups = hooks.get(event, [])
        kept = []
        found_old = False
        for group in groups:
            handlers = []
            for handler in group["hooks"]:
                command = handler.get("command", "")
                if is_legacy_hook(event, handler):
                    found_old = True
                elif not (handler.get("type") == "command" and command.startswith(TAG)):
                    handlers.append(handler)
            if handlers or not group["hooks"]:
                kept.append(dict(group, hooks=handlers))
        if found_old:
            # Old installers overwrote this event. Recover its original groups when available.
            for group in previous.get("hooks", {}).get(event, []):
                if group not in kept and not any(is_legacy_hook(event, h) for h in group["hooks"]):
                    kept.append(group)
        if event in desired:
            matcher, command = desired[event]
            kept.append({"matcher": matcher, "hooks": [{"type": "command", "command": TAG + command}]})
        was_empty = previous.get("hooks", {}).get(event) == []
        if kept or (event in hooks and (not groups or was_empty)):
            hooks[event] = kept
        else:
            hooks.pop(event, None)
    if not hooks and previous.get("hooks") != {}:
        settings.pop("hooks")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--preset", default="default")
    parser.add_argument("--uninstall", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--root", type=Path, help="明确指定目标业务项目")
    parser.add_argument("--verify-paths", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    try:
        root = project_root(args.root)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    if args.preset not in ("default", "java", "ehr"):
        args.preset = str(Path(args.preset).resolve())
    os.chdir(root)

    settings = Path(".claude/settings.local.json")
    backup = settings.with_suffix(".json.hlkb-hooks.bak")
    sentinel = Path(".hlskills")
    presets = json.loads(Path(__file__).with_name("presets.json").read_text())
    desired = {}
    if not args.uninstall:
        if args.preset in presets:
            desired = commands(presets[args.preset]["patterns"], built_in=True)
        elif Path(args.preset).is_file():
            desired = commands(json.loads(Path(args.preset).read_text())["patterns"])
        else:
            parser.error("未知 preset: " + args.preset)

    lock = os.open(".", os.O_RDONLY)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        apply(settings, backup, sentinel, desired, args)
    finally:
        os.close(lock)
    if args.verify_paths and not (args.dry_run or args.uninstall):
        verify = Path(__file__).with_name("verify-paths.sh")
        subprocess.run(["bash", verify, root], check=True)


def apply(settings, backup, sentinel, desired, args):
    original = settings.read_text() if settings.exists() else "{}"
    data = json.loads(original)
    previous = json.loads(backup.read_text()) if backup.is_file() else {}
    update(data, previous, desired)
    changed = data != json.loads(original)
    if args.dry_run:
        print("dry-run:", settings.resolve(), "配置将更新" if changed else "配置无变化")
        return
    if changed:
        settings.parent.mkdir(parents=True, exist_ok=True)
        if settings.is_file() and not backup.exists():
            shutil.copy2(settings, backup)
        with tempfile.NamedTemporaryFile(mode="w", dir=settings.parent, delete=False) as tmp:
            json.dump(data, tmp, ensure_ascii=False, indent=2)
            tmp.write("\n")
        Path(tmp.name).replace(settings)
    if args.uninstall:
        if sentinel.is_file() and sentinel.read_bytes() == SENTINEL_TEXT.encode():
            sentinel.unlink()
    elif not sentinel.exists():
        sentinel.write_text(SENTINEL_TEXT)
    print("已卸载 hlkb-hooks" if args.uninstall else "已安装 hlkb-hooks", settings.resolve())


if __name__ == "__main__":
    main()
