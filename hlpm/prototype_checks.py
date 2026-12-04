"""Generate and check the per-AC observations in a prototype interaction report."""
import argparse
from collections import Counter
from functools import lru_cache
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import re
from urllib.parse import unquote, urlsplit

from acceptance_plan import read_json
from handoff_trace import HEADING, PLACEHOLDER, cells, check_prd, read_markdown, tables
from reference_evidence import project_evidence


COLUMNS = ("BL", "AC", "PRD 验收点", "场景与操作", "交互实测", "数据实测", "异常恢复实测", "原型结论", "证据", "后续验证")
DIMENSIONS = COLUMNS[4:7]
STATUSES = ("通过", "模拟通过", "失败", "未测", "仅候选待验", "不适用")
N_A = re.compile(r"^(?:不适用|N/?A\b)(?:\s*[:：]\s*(.*))?", re.I)
BARE = {"无", "无异常", "正常", "成功", "通过", "符合预期", "已验证", "已测试", "已完成", "未测", "不适用", "原因",
        "不涉及", "无需验证", "无变化", "无数据变化", "按预期", "同上", "待验", "待验证", "待实测", "候选待验", "暂无"}
LINK = re.compile(r"\[[^\]\n]+\]\((?:<([^>]+)>|([^()\s]+))\)")
CASE_ID = re.compile(r"(?<![\w-])(?:AC|TC)-[0-9]+(?![A-Za-z0-9-])", re.ASCII)


class HtmlObservations(HTMLParser):
    """Collect visible text per report row or anchored section, without executing the document."""
    VOID = set("area base br col embed hr img input link meta param source track wbr".split())
    SIBLINGS = {"td": ({"td", "th"}, {"tr"}), "th": ({"td", "th"}, {"tr"}),
                "tr": ({"tr"}, {"table"}), "li": ({"li"}, {"ul", "ol"}), "p": ({"p"}, set())}

    def __init__(self):
        super().__init__()
        self.stack = []
        self.text = []
        self.records = []

    def handle_starttag(self, tag, attrs):
        if tag in self.SIBLINGS:
            self.finish_through(*self.SIBLINGS[tag])
        if tag in {"br", "td", "th", "li", "p"}:
            self.text.append(" ")
        if tag in self.VOID:
            return
        attrs = dict(attrs)
        hidden = (tag in {"head", "script", "style", "template"} or "hidden" in attrs
                  or attrs.get("aria-hidden") == "true" or bool(self.stack and self.stack[-1][1]))
        anchor = attrs.get("id", "")
        record = bool(anchor or tag in {"tr", "article", "section", "li", "p"})
        self.stack.append((tag, hidden, anchor, len(self.text) if record else None))

    def handle_endtag(self, tag):
        self.finish_through({tag}, set())

    def finish_through(self, tags, boundaries):
        for i in range(len(self.stack) - 1, -1, -1):
            tag = self.stack[i][0]
            if tag in boundaries:
                return
            if tag in tags:
                while len(self.stack) > i:
                    self.finish_element()
                return

    def finish_element(self):
        _, hidden, anchor, start = self.stack.pop()
        if not hidden and start is not None:
            content = " ".join("".join(self.text[start:]).split())
            ids = set(CASE_ID.findall(anchor + " " + content))
            if ids and content:
                self.records.append((anchor, ids, content))

    def handle_data(self, value):
        if self.stack and not self.stack[-1][1]:
            self.text.append(value)

    def close(self):
        super().close()
        while self.stack:
            self.finish_element()


def report_evidence(prd):
    @lru_cache(maxsize=1)
    def input_hashes():
        # These are delivered prototype pages, even if their UI itself displays AC or TC metadata.
        lines, _ = read_markdown(prd)
        links = (urlsplit(a or b) for a, b in LINK.findall("\n".join(lines)))
        paths = {(prd.parent / unquote(link.path)).resolve() for link in links
                 if not link.scheme and not link.netloc and link.path.lower().endswith((".html", ".htm"))
                 and Path(link.path).parts[:1] == ("design",)}
        plan_file = prd.with_name("acceptance-plan.json")
        if plan_file.is_file():
            from acceptance_plan import read_json
            # A prototype-only review may precede completion of the acceptance plan.
            for case in read_json(plan_file).get("scenarios", []):
                entries = [urlsplit(role["entry"]).path for role in case.get("roles", {}).values() if role.get("entry")]
                paths.update((prd.parent / "design" / page).resolve() for page in [*case.get("pages", []), *entries])
        return {hashlib.sha256(path.read_bytes()).digest() for path in paths
                if path.is_relative_to(prd.parent) and path.is_file()}

    @lru_cache(maxsize=None)
    def records(path, fragment=""):
        if path.suffix.lower() == ".md":
            return markdown_observations(path, fragment)
        content = path.read_bytes()
        if hashlib.sha256(content).digest() in input_hashes():
            return []
        parser = HtmlObservations()
        parser.feed(content.decode("utf-8-sig"))
        parser.close()
        return parser.records

    return records


def outline(prd_path):
    prd, owners, _ = check_prd(prd_path, stage="prd")
    rows = [COLUMNS, ["---"] * len(COLUMNS)]
    for ac, (row, _, _) in prd.items():
        scenario = "；".join(row[k] for k in ("前置条件", "操作步骤") if row.get(k))
        rows.append((owners[ac], ac, row["验收点"], scenario or row.get("测试场景", ""), "", "", "", "未测", "", ""))
    return "\n".join("| " + " | ".join(row) + " |" for row in rows)


def concrete(value):
    return bool(value and value.rstrip("。.") not in BARE and not PLACEHOLDER.fullmatch(value))


def observation_table(header):
    return ("PRD 验收点" in header
            or {"BL", "AC"}.issubset(header) and bool(set(DIMENSIONS).intersection(header)))


def markdown_section(lines, fragment):
    """Resolve an optional heading or explicit HTML id to its Markdown section."""
    start, stop = 0, len(lines)
    if fragment:
        for i, line in enumerate(lines):
            heading = HEADING.match(line)
            explicit = re.search(r"""<[^>]+\bid\s*=\s*["']""" + re.escape(fragment) + r"""["']""", line)
            if explicit or (heading and re.sub(r"[^\w\s-]", "", heading[2]).strip().lower().replace(" ", "-") == fragment):
                start = i
                # A separate HTML anchor immediately before a heading belongs to that heading.
                if explicit and not heading:
                    following = next((n for n in range(i + 1, stop) if lines[n].strip()), stop)
                    if following < stop and HEADING.match(lines[following]):
                        start = following
                        heading = HEADING.match(lines[following])
                depth = len(heading[1]) if heading else 6
                stop = next((n for n in range(start + 1, stop)
                             if (h := HEADING.match(lines[n])) and len(h[1]) <= depth), stop)
                break
        else:
            return None
    return start, stop


def markdown_observations(path, fragment):
    """Keep a Markdown observation with its own row or case-labelled heading."""
    lines, _ = read_markdown(path)
    section = markdown_section(lines, fragment)
    if section is None:
        return None
    start, stop = section
    table_rows = {int(loc.rsplit(":", 1)[1]) - 1: (cols, row)
                  for cols, row, _, loc in tables(path, lines=lines)}
    def visible(value):
        labels = LINK.sub(lambda match: match[0].partition("](")[0][1:], value)
        return re.sub(r"<[^>]+>", "", labels).replace("`", "")

    headings, records = [], []
    for i, line in enumerate(lines[:stop]):
        heading = HEADING.match(line)
        if heading:
            while headings and headings[-1][0] >= len(heading[1]):
                headings.pop()
            headings.append((len(heading[1]), CASE_ID.findall(visible(heading[2]))))
            continue
        if i < start or not line.strip():
            continue
        if line.lstrip().startswith("|"):
            if fragment and "PRD 验收点" in cells(line):
                return []
            cols, row = table_rows.get(i, ([], []))
            if "PRD 验收点" in cols or "原型结论" in cols:
                continue
            # A planned or expected result in another column does not establish an observation.
            content = " ".join(v for k, v in zip(cols, row)
                               if k == "结果" or re.search(r"实测|实际|观察|读数|回显|实录", k))
        else:
            parts = re.split(r"(预期(?:结果)?|期望结果|验收点|实际(?:结果)?|实测(?:结果)?|观察|读数)\s*[：:]", line)
            content = line if len(parts) == 1 else " ".join(
                v for k, v in zip(parts[1::2], parts[2::2]) if not k.startswith(("预期", "期望", "验收点")))
        ids = set(CASE_ID.findall(visible(line)))
        ids.update(next((keys for _, keys in reversed(headings) if keys), []))
        ids.update(CASE_ID.findall(fragment.upper()))
        if ids and content:
            records.append((fragment, ids, " ".join(visible(content).split())))
    return records


def contains_readout(content, value):
    if not value:
        return False
    start = r"(?<![\d.+−-])" if value[0].isdigit() else ""
    end = r"(?!\d|[.．,，]\d)" if value[-1].isdigit() else ""
    return bool(re.search(start + re.escape(value) + end, content))


def native_evidence(package):
    """Resolve the ACs actually exercised when a link points to a hlpm browser run."""
    from acceptance_plan import load_plan
    from prototype_evidence import check_steps

    design = (package / "design").resolve()

    @lru_cache(maxsize=1)
    def scenarios():
        plan = load_plan(package / "acceptance-plan.json")
        return plan, {case["id"]: case for case in plan["scenarios"]}

    @lru_cache(maxsize=None)
    def verified(path):
        canonical = path.parent == design / "checks" and re.fullmatch(r"TC-\d+", path.stem)
        record = json.loads(path.read_text(encoding="utf-8"))
        if not canonical and not (isinstance(record, dict)
                                  and "steps_sha256" in record and "scenario" in record):
            return None
        scenario = record.get("scenario") if isinstance(record, dict) else None
        key = scenario.get("id") if isinstance(scenario, dict) else None
        plan, cases = scenarios()
        if not isinstance(key, str) or key not in cases or (canonical and key != path.stem):
            raise ValueError(f"{path.name} 所属 TC 与本版计划或文件名不符")
        check_steps(design, plan, cases[key], record)
        return cases[key]["acs"]

    return verified


def check_evidence(row, report, prd, executed, expected_cases, verify_native, report_records, evidence_dir):
    value, ac = row["证据"], row["AC"]
    links = [one or two for one, two in LINK.findall(value)]
    if not links:
        if executed or (value and value != "无"):
            raise ValueError("证据须链接到本版本的实测记录")
        return
    has_record = False
    for link in links:
        target = urlsplit(link)
        name = Path(unquote(target.path))
        if target.scheme or target.netloc or name.is_absolute():
            raise ValueError(f"证据须使用本版本内的相对链接：{link}")
        path = (report.parent / name).resolve() if target.path else report
        in_scope = path.is_relative_to(prd.parent) or (evidence_dir and path.is_relative_to(evidence_dir))
        if not in_scope or not path.is_file() or not path.stat().st_size:
            raise ValueError(f"找不到本版本内的非空证据文件（可引用已登记的本轮证据目录）：{link}")
        if path.suffix.lower() in {".md", ".html", ".htm"}:
            fragment = unquote(target.fragment)
            if path.suffix.lower() == ".md":
                records = report_records(path, fragment)
                if records is None:
                    raise ValueError(f"证据小节不存在：{link}")
                if path == prd or (path == report and not fragment) or path.name in {
                    "test-cases.md", "acceptance-criteria.md", "consistency-matrix.md", "handoff-self-check.md",
                    "data-requirements.md", "interface-requirements.md", "non-functional-requirements.md",
                }:
                    continue
            else:
                records = report_records(path)
            matches = set()
            for key in DIMENSIONS:
                value = row[key]
                if concrete(value) and not N_A.match(value):
                    matches.add(" ".join(value.strip("。.!！").split()))
                    matches.update(quote for quote in re.findall(r"`([^`]+)`", value) if concrete(quote))
            for anchor, ids, content in records:
                if ((not fragment or anchor == fragment) and ids <= expected_cases
                        and any(contains_readout(content, value) for value in matches)):
                    has_record = True
                    break
            continue
        if (path != prd and (path != report or target.fragment)
                and path.name != "acceptance-plan.json" and not path.name.endswith((".recipe.json", ".business.json"))
                and path.suffix.lower() not in {".steps", ".py", ".js", ".mjs", ".ts", ".sh", ".css"}):
            if path.suffix.lower() == ".json" and executed:
                try:
                    covered = verify_native(path)
                except (ValueError, OSError, KeyError, TypeError) as error:
                    raise ValueError(f"{path.name} 实测记录无效：{error}") from error
                if covered is not None and ac not in covered:
                    raise ValueError(f"{path.name} 未执行 {ac}")
            has_record = True
    if executed and not has_record:
        raise ValueError("须链接实际执行记录；原型入口、步骤、脚本和计划只用于定位操作")


def check(prd_path, report_path):
    prd_path, report_path = prd_path.resolve(), report_path.resolve()
    prd, owners, _ = check_prd(prd_path, stage="prd")
    seen = set()
    counts = Counter()
    errors = []
    covered = set()
    verify_native = native_evidence(prd_path.parent)
    report_records = report_evidence(prd_path)
    plan_path = prd_path.with_name("acceptance-plan.json")
    evidence_dir = None
    if plan_path.is_file():
        plan = read_json(plan_path)
        if isinstance(plan, dict) and "evidence_dir" in plan:
            evidence_dir = project_evidence(prd_path.parent, plan["evidence_dir"])
    for header, fields, _, location in tables(report_path):
        if not observation_table(header):
            continue
        if set(COLUMNS) - set(header) or len(set(header)) != len(header) or len(header) != len(fields):
            raise ValueError(f"{location} 核对表缺列、表头重复或列数不符，应包括 {'、'.join(COLUMNS)}")
        row = dict(zip(header, fields))
        ac, scenario, status = row["AC"], row["场景与操作"], row["原型结论"]
        label = f"{location} {ac}（{scenario or '未填场景'}）"
        if ac not in prd:
            errors.append(f"{label} 当前 PRD 无此 AC")
            continue
        if row["BL"] != owners[ac]:
            errors.append(f"{label} 所属功能应为 {owners[ac]}")
        if row["PRD 验收点"] != prd[ac][0]["验收点"] and not (row["PRD 验收点"] == "同上" and ac in covered):
            errors.append(f"{label} 验收点与当前 PRD 原文不符")
        covered.add(ac)
        if not concrete(scenario) or (ac, scenario) in seen:
            errors.append(f"{label} 场景与操作缺失或重复")
        seen.add((ac, scenario))
        if status not in STATUSES:
            errors.append(f"{label} 未知原型结论 {status!r}，可选 {'、'.join(STATUSES)}")
            continue
        counts[status] += 1
        executed = status in ("通过", "模拟通过", "失败")
        if executed:
            observed = False
            for key in DIMENSIONS:
                value = row[key]
                exemption = N_A.match(value)
                if exemption and concrete(exemption[1]):
                    continue
                if not exemption and concrete(value):
                    observed = True
                else:
                    errors.append(f"{label} {key}须填具体观察或“不适用：原因”")
            if not observed:
                errors.append(f"{label} 实测结论至少要有一项适用观察")
        if status != "通过" and not concrete(row["后续验证"]):
            errors.append(f"{label} 后续验证须写适用边界、未验原因或复验动作")
        if status in ("失败", "未测"):
            errors.append(f"{label} 原型{status}，{row['后续验证'] or '须补验'}")
        try:
            expected_cases = {ac, *CASE_ID.findall(prd[ac][0].get("可追溯测试", ""))}
            check_evidence(row, report_path, prd_path, executed, expected_cases, verify_native, report_records,
                           evidence_dir)
        except ValueError as error:
            errors.append(f"{label} {error}")
    for ac in sorted(prd.keys() - covered):
        errors.append(f"{report_path.name} 缺少 {owners[ac]} / {ac} 的核对记录")
    if errors:
        raise ValueError("\n".join(errors))
    summary = "，".join(f"{status} {counts[status]}" for status in STATUSES if counts[status])
    return f"已核对 {len(covered)} 条 AC、{sum(counts.values())} 条场景记录：{summary}。"


def main():
    parser = argparse.ArgumentParser(description="从当前 PRD 生成或核对原型逐 AC 实测表")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("outline", help="向标准输出写空表，可追加到现有实测记录").add_argument("prd", type=Path)
    verify = commands.add_parser("check", help="核对原型实测表的覆盖、归属、适用性和证据链接")
    verify.add_argument("prd", type=Path)
    verify.add_argument("report", type=Path)
    args = parser.parse_args()
    try:
        print(outline(args.prd) if args.command == "outline" else check(args.prd, args.report))
    except (ValueError, OSError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
