"""Check a Git publication candidate for local-only knowledge evidence."""
import argparse
import os
from pathlib import Path
import subprocess
import sys


EVIDENCE = (":(top,glob)**/knowledge/test/evidence", ":(top,glob)**/knowledge/test/evidence/**")


def git(*args, stdin=None):
    result = subprocess.run(["git", *args], input=stdin, capture_output=True)
    if result.returncode:
        raise ValueError(f"Git 无法核对发布范围（{args[0]}，退出码 {result.returncode}）")
    return result.stdout


def ancestor(older, newer):
    result = subprocess.run(["git", "merge-base", "--is-ancestor", older, newer], capture_output=True)
    if result.returncode not in (0, 1):
        raise ValueError("无法确认候选提交和已发布基线的祖先关系")
    return result.returncode == 0


def evidence_change(revisions):
    return git("log", "--full-history", "--root", "-m", "--no-renames", "--diff-filter=AMT",
               "-1", "--format=%H", revisions, "--", *EVIDENCE).strip().decode("ascii")


def check_publication(candidate, base=None):
    """Return whether a push depends on the base remaining published at its destination."""
    candidate = git("rev-parse", "--verify", "--end-of-options", candidate + "^{commit}").strip().decode("ascii")
    empty = git("hash-object", "-t", "tree", "--stdin", stdin=b"").strip().decode("ascii")
    entries = git("diff", "--name-only", "--no-relative", "--no-renames", "-z", empty, candidate, "--", *EVIDENCE)
    if entries:
        first_path = os.fsdecode(entries.partition(b"\0")[0])
        raise ValueError(f"候选包含本地原始证据：{first_path}")
    if base:
        base = git("rev-parse", "--verify", "--end-of-options", base + "^{commit}").strip().decode("ascii")
        if not ancestor(base, candidate):
            raise ValueError("候选未继承已发布基线，请核对远端引用")
    uses_shallow_base = False
    if git("rev-parse", "--is-shallow-repository").strip() == b"true":
        shallow = Path(os.fsdecode(git("rev-parse", "--git-path", "shallow").rstrip(b"\n")))
        for boundary in shallow.read_text(encoding="ascii").splitlines():
            if ancestor(boundary, candidate):
                if not base or not ancestor(boundary, base):
                    raise ValueError("待发布历史跨过浅克隆边界，请取得完整历史或核实已发布基线")
                uses_shallow_base = True
    changed = evidence_change(f"{base}..{candidate}" if base else candidate)
    if changed:
        raise ValueError(f"待发布提交 {changed} 包含本地原始证据 knowledge/test/evidence/")
    return bool(base and (uses_shallow_base or evidence_change(base)))


def remote_refs(remote, ref):
    # Named remotes may have different fetch and push destinations. Query the publication target.
    target = os.fsencode(remote)
    if target in git("remote").splitlines():
        destinations = git("remote", "get-url", "--push", "--all", "--", remote).splitlines()
        if len(destinations) != 1:
            raise ValueError("请分别核实每个发布目的地的远端引用")
        target = destinations[0]
    rows = git("ls-remote", "--", os.fsdecode(target), ref, ref + "^{}")
    return {name: sha for sha, name in (line.decode("utf-8").split("\t") for line in rows.splitlines())}


def published_base(remote, ref):
    if not ref.startswith(("refs/heads/", "refs/tags/")):
        raise ValueError("已发布基线须使用完整的分支或标签引用")
    git("check-ref-format", ref)
    refs = remote_refs(remote, ref)
    if ref not in refs:
        raise ValueError("发布目的地缺少指定的基线引用")
    return refs.get(ref + "^{}", refs[ref])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate")
    boundary = parser.add_mutually_exclusive_group()
    boundary.add_argument("--base", help="供分支推送脚本与精确租约一起使用的本地跟踪提交")
    boundary.add_argument("--published-ref", help="目标远端的完整已发布分支或标签引用")
    parser.add_argument("--publication-remote", help="已发布引用的目标远端")
    args = parser.parse_args()
    if bool(args.published_ref) != bool(args.publication_remote):
        parser.error("--publication-remote 与 --published-ref 需要同时指定")
    try:
        base = published_base(args.publication_remote, args.published_ref) if args.published_ref else args.base
        if check_publication(args.candidate, base) and args.base:
            print("lease")
    except (OSError, ValueError) as exc:
        sys.exit(f"已停止推送：{exc}")
