"""Install the selected checkout and reconcile links owned by earlier installs."""
import argparse
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile, TemporaryDirectory


def layout(host, home):
    base = home / ("." + host)
    skills = home / ".agents/skills" if host == "codex" else base / "skills"
    groups = {skills: "skills"}
    if host == "claude":
        groups.update({base / "commands": ".claude/commands", base / "agents": "agents"})
    return groups


def source_for(root, group, name):
    if group == "skills":
        if name == "hlskills":
            return root
        if name.startswith("hl"):
            return root / name
    elif name.endswith(".md"):
        return root / group / name
    return None


def expected(root, catalog, groups):
    links = {}
    for dest, group in groups.items():
        if group == "skills":
            links[dest / "hlskills"] = catalog
            files = [entry.parent for entry in root.glob("hl*/SKILL.md")]
        else:
            files = (root / group).glob("*.md")
        links.update((dest / entry.name, entry) for entry in files)
    return links


def catalog_links(root, catalog):
    # Only expose the index, its navigation targets, and the published skill directories.
    items = [root / "README.md", root / ".claude/commands",
             root / "docs/roles.md", root / "docs/upstreams.md", root / "agents"]
    items.extend(entry.parent for entry in root.glob("hl*/SKILL.md"))
    return {catalog / item.relative_to(root): item for item in items if item.exists()}


def reconcile_catalog(root, catalog, check):
    # Codex discovers regular SKILL.md files. Publish the index atomically with the
    # same relative navigation as the checkout, without granting discovery its whole tree.
    index = catalog / "SKILL.md"
    content = (root / "SKILL.md").read_bytes()
    if index.is_symlink():
        raise ValueError(f"目录入口来源冲突：{index}")
    if not index.exists() or index.read_bytes() != content:
        if check:
            raise ValueError(f"目录索引缺失或非当前版本：{index}")
        catalog.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=catalog, delete=False) as tmp:
            tmp.write(content)
        os.replace(tmp.name, index)
    wanted = catalog_links(root, catalog)
    for path, source in wanted.items():
        if direct_link(path, source):
            continue
        if path.is_symlink() or path.exists():
            raise ValueError(f"目录入口来源冲突：{path}")
        if check:
            raise ValueError(f"目录入口缺失：{path}")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.symlink_to(source, target_is_directory=source.is_dir())
    # Remove retired direct child links, leaving files or links supplied by the user alone.
    for path in catalog.glob("hl*"):
        if path not in wanted and direct_link(path, root / path.name):
            if check:
                raise ValueError(f"需清理旧入口：{path}")
            path.unlink()


def borrowed_catalog_is_clean(root):
    allowed = {root / "SKILL.md", *root.glob("hl*/SKILL.md")}
    return all(path in allowed for path in root.rglob("SKILL.md"))


def direct_link(path, target):
    # Compare the first hop, even for a retired source. Never claim an indirect alias.
    if target is None or not path.is_symlink():
        return False
    return points_directly_to(path.parent / os.readlink(path), target)


def points_directly_to(first_hop, target):
    entry = Path(os.path.abspath(first_hop))
    home = Path.home()
    if entry.is_relative_to(home):
        entry = home.resolve() / entry.relative_to(home)
    return entry == target and first_hop.resolve() == target


def inventory(root, catalog, host, home, ledger, uninstall, migrating, migrate_borrowed):
    groups = layout(host, home)
    wanted = expected(root, catalog, groups)
    old_skills = home / ".codex/skills"
    if host == "codex":
        groups[old_skills] = "skills"
    owned = {}
    old_anchor = home / ("." + host) / "skills/hlskills"
    # v1 installed the catalog and each skill (including hlsetup) together.
    # A user's standalone catalog shortcut does not identify a legacy installation.
    has_old_install = (ledger is None and direct_link(old_anchor, root)
                       and any(p != old_anchor and direct_link(p, source_for(root, "skills", p.name))
                               for p in old_anchor.parent.glob("hl*")))
    for directory, group in groups.items():
        if not directory.is_dir():
            continue
        for path in directory.iterdir():
            target = source_for(root, group, path.name)
            if group == "skills" and path.name == "hlskills" and direct_link(path, catalog):
                target = catalog
            if not direct_link(path, target):
                continue
            # The old installer created direct links in the host-specific directories.
            # Codex shared links pre-dating its new installer are borrowed.
            if ledger is None:
                managed = has_old_install and (host != "codex" or directory == old_skills)
            else:
                managed = str(path.relative_to(home)) in ledger
            if managed:
                owned[path] = target
    conflicts = []
    replacements = set()
    if not uninstall:
        shadow = {"codex": old_skills, "cursor": home / ".agents/skills"}.get(host)
        for path, src in wanted.items():
            for candidate in (path, shadow / path.name) if shadow else (path,):
                if not candidate.exists() and not candidate.is_symlink():
                    continue
                actual = candidate.resolve()
                if actual == src or candidate in migrating:
                    continue
                if src == catalog and actual == root:
                    if candidate in owned:
                        if candidate == path:
                            replacements.add(path)
                        continue
                    if candidate == path and migrate_borrowed and direct_link(path, root):
                        replacements.add(path)
                        continue
                    if borrowed_catalog_is_clean(root):
                        continue
                conflicts.append(candidate)
    missing = {p for p in wanted if not p.exists() and not p.is_symlink()}
    return wanted, owned, missing, replacements, conflicts


def load_manifest(path):
    if not path.exists():
        return None
    values = json.loads(path.read_text(encoding="utf8"))
    if not isinstance(values, list) or not all(isinstance(v, str) for v in values):
        raise ValueError(f"安装记录格式错误：{path}")
    return set(values)


def save(path, record):
    with NamedTemporaryFile("w", dir=path.parent, encoding="utf8", delete=False) as tmp:
        json.dump(record, tmp, ensure_ascii=False)
    os.replace(tmp.name, path)


def replace_catalog(path, source, target):
    if not direct_link(path, source):
        raise ValueError(f"目录入口已变化，请核对：{path}")
    with TemporaryDirectory(dir=path.parent) as stage:
        temporary = Path(stage) / path.name
        temporary.symlink_to(target, target_is_directory=True)
        os.replace(temporary, path)


def lock_state(stack, folder):
    # Serialize install/uninstall across hosts and checkouts. Read-only checks do not create state.
    folder.mkdir(parents=True, exist_ok=True)
    handle = stack.enter_context((folder / "install.lock").open("a+b"))
    if os.name == "nt":
        import msvcrt
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
    else:
        import fcntl
        fcntl.flock(handle, fcntl.LOCK_EX)


def print_capabilities(hosts):
    catalog = json.loads(Path(__file__).resolve().with_name("capabilities.json").read_text(encoding="utf8"))
    print("本库分发能力（当前会话的角色委派、项目 hook 和浏览器执行状态须分别实测）")
    for host in hosts:
        print(f"[{host}]")
        for item in catalog.values():
            mode = item["hosts"][host]
            print(f"  {item['label']}（{'、'.join(item['skills'])}）　{item['modes'][mode]}")


def run(args):
    root = Path(__file__).resolve().parents[1]
    hosts = ("claude", "codex", "cursor") if args.host == "all" else [args.host]
    print("技能来源：", root)
    if args.capabilities:
        print_capabilities(hosts)
        return 0
    if args.check:
        try:
            print_capabilities(hosts)
        except FileNotFoundError as exc:
            print(f"能力清单缺失：{exc.filename}。本次仅核对安装入口；查询分发能力请使用完整 checkout。", file=sys.stderr)
        print("安装自检核对宿主入口的来源、缺失、退役情况和导航索引。")
    home = Path.home().resolve()
    state = home / ".local/state/hlskills"
    key = hashlib.sha256(os.fsencode(root)).hexdigest()
    catalog = state / "catalogs" / key
    with ExitStack() as stack:
        if not args.check:
            lock_state(stack, state)
        plans = []
        errors = []
        total = 0
        backups_file = state / f"borrowed-{key}.json"
        backups = json.loads(backups_file.read_text(encoding="utf8")) if backups_file.exists() else {}
        # Codex and Cursor both discover the shared user skills directory.
        consumers = {".agents/skills/hlskills": ("codex", "cursor"),
                     ".claude/skills/hlskills": ("claude",), ".cursor/skills/hlskills": ("cursor",)}
        if not isinstance(backups, dict) or any(
                name not in consumers or not isinstance(raw, str) or
                not points_directly_to((home / name).parent / raw, root) for name, raw in backups.items()):
            raise ValueError(f"借用链接记录格式错误：{backups_file}")
        migrating = set()
        for host in hosts:
            manifest = state / f"{host}-{key}.json"
            ledger = load_manifest(manifest)
            anchor = next(directory for directory, group in layout(host, home).items() if group == "skills") / "hlskills"
            anchor_name = anchor.relative_to(home).as_posix()
            wanted, owned, missing, replacements, conflicts = inventory(
                root, catalog, host, home, ledger, args.uninstall, migrating, args.migrate_borrowed or anchor_name in backups)
            if anchor in replacements and anchor not in owned:
                backups.setdefault(anchor_name, os.readlink(anchor))
            migrating.update(replacements)
            errors.extend(f"来源冲突：{p}" for p in conflicts)
            retired = owned.keys() - wanted.keys()
            if args.check:
                errors.extend(f"需升级目录入口：{p}" for p in sorted(replacements))
                errors.extend(f"缺失：{p}" for p in sorted(missing))
                errors.extend(f"需清理旧入口：{p}" for p in sorted(retired))
            plans.append((manifest, wanted, owned, missing, replacements, retired))
            total += len(wanted)
        if errors:
            print("\n".join(errors), file=sys.stderr)
            return 1
        if not args.uninstall:
            reconcile_catalog(root, catalog, args.check)
        if not args.check:
            if backups:
                save(backups_file, backups)
            for manifest, wanted, owned, missing, replacements, retired in plans:
                # Save intent before touching files so an interrupted upgrade can be retried.
                tracked = set(owned) if args.uninstall else owned.keys() | missing
                tracked = {str(path.relative_to(home)) for path in tracked
                           if path.relative_to(home).as_posix() not in backups}
                save(manifest, sorted(tracked))
                if not args.uninstall:
                    for path in sorted(replacements):
                        replace_catalog(path, root, wanted[path])
                    for path in sorted(missing):
                        path.parent.mkdir(parents=True, exist_ok=True)
                        path.symlink_to(wanted[path], target_is_directory=wanted[path].is_dir())
                for path in sorted(owned if args.uninstall else retired):
                    if direct_link(path, owned[path]):
                        path.unlink()
                if args.uninstall:
                    manifest.unlink()
                else:
                    save(manifest, sorted(tracked - {str(path.relative_to(home)) for path in retired}))
            if args.uninstall and backups:
                for name, raw_target in list(backups.items()):
                    if any((state / f"{host}-{key}.json").exists() for host in consumers[name]):
                        continue
                    path = home / name
                    if direct_link(path, catalog):
                        replace_catalog(path, catalog, raw_target)
                    del backups[name]
                if backups:
                    save(backups_file, backups)
                else:
                    backups_file.unlink()
    print("已卸载本副本的链接" if args.uninstall else f"已核对 {total} 个入口")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", choices=["claude", "codex", "cursor", "all"])
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--capabilities", action="store_true", help="只读查看本库对所选宿主提供的能力")
    mode.add_argument("--uninstall", action="store_true")
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--migrate-borrowed", action="store_true",
                      help="迁移用户借用的同源总链接，卸载时恢复原目标")
    try:
        sys.exit(run(parser.parse_args()))
    except (OSError, ValueError, RuntimeError) as exc:
        sys.exit(str(exc))
