"""按变更路径选择历史回归用例，并可核对验收计划中的 REG → TC 对应关系。"""
import argparse
from fnmatch import fnmatchcase
import json
from pathlib import Path
import re
import subprocess
import sys
from xml.etree import ElementTree as ET

from acceptance import combined_status, junit_outcome, load_object, properties

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "hlpm"))
from acceptance_plan import REGRESSION_ID, records, regression_bindings, text


PITFALLS = Path("knowledge/pitfalls")
MARKER = re.compile(r"<!--\s*hl-regression\b")


def check_path(value):
    if (not text(value) or not value.isprintable() or "\\" in value or re.match(r"[A-Za-z]:", value)
            or any(part in {"", ".", ".."} for part in value.split("/"))):
        raise ValueError(f"需要项目根目录下的相对 POSIX 路径：{value!r}")


def glob_segments(value):
    check_path(value)
    parts = value.split("/")
    for part in parts:
        if part != "**" and "**" in part:
            raise ValueError(f"** 必须独占路径段：{value!r}")
    # Project paths commonly include literal [id] segments. Only * and ** are wildcards.
    return [part.replace("[", "[[]").replace("?", "[?]") for part in parts]


def path_matches(pattern, name):
    parts = name.split("/")
    offsets = {0}
    for segment in pattern:
        if not offsets:
            return False
        if segment == "**":
            offsets = range(min(offsets), len(parts) + 1)
        else:
            offsets = {i + 1 for i in offsets if i < len(parts) and fnmatchcase(parts[i], segment)}
    return len(parts) in offsets


def unique_fields(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("登记 JSON 含重复字段")
    return result


def read_marker(line):
    match = re.fullmatch(r"[ \t]*<!--\s*hl-regression\s+(.+?)\s*-->[ \t]*", line)
    if not match:
        raise ValueError("登记注释须独占一行并包含 JSON 对象")
    row = json.loads(match[1], object_pairs_hook=unique_fields)
    if not isinstance(row, dict) or not text(row.get("id")) or not REGRESSION_ID.fullmatch(row["id"]):
        raise ValueError("回归编号须为稳定的 REG- 标识")
    paths = row.get("paths")
    if not isinstance(paths, list) or not paths:
        raise ValueError("paths 须列出至少一项影响路径")
    patterns = [glob_segments(path) for path in paths]
    scope = row.setdefault("scope", "acceptance")
    test = row.get("test_id")
    if (scope not in ("acceptance", "suite") or not text(test) or not test.isprintable() or test != test.strip()
            or scope == "acceptance" and not re.fullmatch(r"TC-[0-9]+", test)):
        raise ValueError("scope 须为 acceptance（对应 TC-数字）或 suite（对应项目测试标识）")
    field = {"auto": "command", "manual": "steps"}.get(str(row.get("mode")))
    if not field or not text(row.get(field)):
        raise ValueError("mode 为 auto 时须提供 command 字符串，为 manual 时须提供 steps 字符串")
    extra = row.keys() - {"id", "paths", "test_id", "mode", "scope", field}
    if extra:
        raise ValueError(f"登记项含额外字段：{sorted(extra)}")
    return row, patterns


def select(documents, changed):
    selected, uncatalogued, seen = [], [], {}
    for path, content in documents:
        fence = ""
        section = None
        sections, catalogued = [], set()
        for number, line in enumerate(content.splitlines(), 1):
            delimiter = re.match(r"^ {0,3}(`{3,}|~{3,})(.*)$", line)
            if delimiter:
                if not fence:
                    fence = delimiter[1]
                elif delimiter[1].startswith(fence) and not delimiter[2].strip():
                    fence = ""
                continue
            if fence:
                continue
            if re.match(r"^ {0,3}###\s+\S", line):
                section = number
                sections.append(number)
            if not MARKER.search(line):
                continue
            location = f"{path}:{number}"
            try:
                row, patterns = read_marker(line)
            except ValueError as exc:
                raise ValueError(f"{location}: {exc}") from exc
            key = row["id"]
            if key in seen:
                raise ValueError(f"{location}: {key} 与 {seen[key]} 重复")
            seen[key] = location
            catalogued.add(section)
            matches = [name for name in changed
                       if name == path or any(path_matches(pattern, name) for pattern in patterns)]
            if matches:
                selected.append({**row, "source": path, "line": number, "matched_paths": matches})
        if not catalogued:
            if path == (PITFALLS / "README.md").as_posix() and all(
                re.fullmatch(r"(?:#{1,2} +.*|(?:[-*] +)?\[[^\]]+\]\([^)]+\))?", line.strip())
                for line in content.splitlines()
            ):
                continue
            uncatalogued.append(path)
        else:
            uncatalogued.extend(f"{path}:{line}" for line in sections if line not in catalogued)
    return {"changed": changed, "selected": sorted(selected, key=lambda row: row["id"]),
            "uncatalogued": sorted(uncatalogued)}


def git(root, *args):
    proc = subprocess.run(["git", "-C", root, *args], capture_output=True)
    if proc.returncode:
        raise ValueError(proc.stderr.decode(errors="replace").strip() or f"git {args[0]} 执行失败")
    return proc.stdout


def candidate_documents(root, candidate):
    for entry in git(root, "ls-tree", "-z", candidate, "--", PITFALLS.as_posix() + "/").split(b"\0"):
        if not entry:
            continue
        meta, raw_path = entry.split(b"\t", 1)
        mode, kind, oid = meta.split()
        path = raw_path.decode()
        if kind == b"tree" or not path.endswith(".md"):
            continue
        if mode not in (b"100644", b"100755"):
            raise ValueError(f"{path} 需要常规 Markdown 文件")
        yield path, git(root, "cat-file", "blob", oid).decode("utf-8-sig")


def working_documents(root):
    directory = root / PITFALLS
    if directory.resolve() != directory:
        raise ValueError(f"{directory} 需要实际项目目录")
    if directory.exists():
        for path in sorted(directory.iterdir()):
            if path.suffix != ".md" or path.is_dir():
                continue
            if path.is_symlink() or not path.is_file():
                raise ValueError(f"{path} 需要常规 Markdown 文件")
            yield path.relative_to(root).as_posix(), path.read_text(encoding="utf-8-sig")


def suite_results(root, reports, candidate, selected):
    required = [row for row in selected if row["scope"] == "suite" and row["mode"] == "auto"]
    found = {row["test_id"]: [] for row in required}
    short_names = {}

    def visit(suite, revisions, artifact):
        metadata = properties(suite, {"revision"})
        if "revision" in metadata:
            revisions = revisions | {metadata["revision"]}
        for case in suite.findall("testcase"):
            metadata = properties(case, {"test_id", "revision"})
            name, status, failure = junit_outcome(case)
            native = f"{case.get('classname')}::{name}" if case.get("classname") else name
            if "test_id" in metadata:
                key = metadata["test_id"]
            else:
                if name in found:
                    short_names.setdefault(name, set()).add(native)
                key = native if native in found else name
            if key not in found:
                continue
            row = {"artifact": artifact, "case": native, "status": status}
            actual = revisions | {metadata["revision"]} if "revision" in metadata else revisions
            if actual != {candidate}:
                row.update(status="invalid_evidence", reason="revision 缺失、冲突或与候选不符")
            elif failure is not None:
                row["result_tag"] = failure.tag
            found[key].append(row)
        for child in suite:
            if child.tag in ("testsuite", "testsuites"):
                visit(child, revisions, artifact)

    for report in sorted(set(reports)):
        try:
            suite = ET.parse(root / report).getroot()
            if suite.tag not in ("testsuite", "testsuites"):
                raise ValueError("需要 JUnit testsuite 或 testsuites")
            visit(suite, set(), str(report))
        except (ET.ParseError, ValueError) as exc:
            raise ValueError(f"{report}: {exc}") from exc
    results = []
    for row in required:
        key = row["test_id"]
        evidence = found[key]
        result = {"id": row["id"], "test_id": key, "evidence": evidence,
                  "status": combined_status({case["status"] for case in evidence})}
        if len(short_names.get(key, ())) > 1:
            result.update(status="invalid_evidence", reason="同名用例来自多个类，请用 classname::name 或 test_id")
        results.append(result)
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("."), help="项目根目录")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--changed", action="append", metavar="PATH", help="工作树变更路径，可重复")
    source.add_argument("--base", help="候选分支的比较基线，与 --candidate 合用")
    parser.add_argument("--candidate", help="候选 Git 提交，从该提交读取登记并按三点 diff 选例")
    parser.add_argument("--plan", type=Path, help="核对指定计划，路径相对于项目根目录")
    parser.add_argument("--suite-junit", type=Path, action="append", metavar="PATH",
                        help="核对项目级自动回归的候选 JUnit，路径相对于项目根目录，可重复")
    args = parser.parse_args()
    if (args.base is None) != (args.candidate is None):
        parser.error("--base 与 --candidate 必须一起使用")
    if args.suite_junit and args.candidate is None:
        parser.error("--suite-junit 需要 --base 与 --candidate")
    root = args.root.resolve()
    if not root.is_dir():
        parser.error(f"--root 目录不存在：{root}")
    try:
        if args.changed is not None:
            for name in args.changed:
                check_path(name)
            result = select(working_documents(root), sorted(set(args.changed)))
        else:
            base, candidate = [git(root, "rev-parse", "--verify", "--end-of-options", rev + "^{commit}")
                               .decode().strip() for rev in (args.base, args.candidate)]
            # Disable rename collapsing to retain both paths, including moves across the project boundary.
            diff = git(root, "diff", "--relative", "--no-ext-diff", "--no-renames", "--name-only", "-z",
                       base + "..." + candidate, "--", ".")
            changed = sorted({name.decode() for name in diff.split(b"\0") if name})
            result = select(candidate_documents(root, candidate), changed)
            result.update(base=base, candidate=candidate)
        if args.plan:
            plan = load_object(root / args.plan)
            bindings = regression_bindings(records(plan, "scenarios", "TC"))
            result["plan_gaps"] = [{"id": row["id"], "test_id": row["test_id"],
                                    "plan_test_id": bindings.get(row["id"])}
                                   for row in result["selected"] if row["scope"] == "acceptance"
                                   and bindings.get(row["id"]) != row["test_id"]]
        if args.suite_junit:
            result["suite_results"] = suite_results(root, args.suite_junit, result["candidate"], result["selected"])
    except (ValueError, OSError) as exc:
        parser.exit(2, f"{exc}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return int(bool(result.get("plan_gaps")) or any(r["status"] != "passed" for r in result.get("suite_results", [])))


if __name__ == "__main__":
    sys.exit(main())
