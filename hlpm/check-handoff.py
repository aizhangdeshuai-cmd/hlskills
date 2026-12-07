"""Check a version's files, confirmed acceptance plan, trace tables and prototype evidence."""
import argparse
import hashlib
from pathlib import Path
import re
import sys
from urllib.parse import unquote, urlsplit

from acceptance_plan import (SPEC_FILES, load_plan, planned_pages, read_json, role_entry_paths, scenario_viewport,
                             source_format, spec_digest, spec_supplements)
from enterprise_content import meaningful
from enterprise_prd import check_template_prompts
from handoff_trace import check_trace, read_markdown, tables
from reference_evidence import default_screenshots, project_evidence, screenshot_hashes


BASE_FILES = (*SPEC_FILES, "consistency-matrix.md", "handoff-self-check.md")


def page_path(value):
    path = Path(value)
    if path.is_absolute() or ".." in path.parts or path.suffix != ".html":
        raise argparse.ArgumentTypeError("页面须为相对 design/ 的 .html 文件")
    return path


def verify_screenshots(root, image_dir, images, plan):
    from prototype_evidence import local
    try:
        from PIL import Image
    except ImportError as exc:
        raise ValueError("解码必交 PNG 需要 Pillow，见 browser_tools/requirements.txt") from exc
    required = {path.resolve(): page for page, path in images.items()}
    declared = plan.get("screenshot_viewports", {})
    if not isinstance(declared, dict):
        raise ValueError("screenshot_viewports 须按截图目录内的 PNG 相对路径关联 TC")
    cases = {case["id"]: case for case in plan["scenarios"]}
    sizes = {}
    for name, key in declared.items():
        path = local(image_dir, name)
        case = cases.get(key) if isinstance(key, str) else None
        if path.suffix != ".png" or not case or not (view := scenario_viewport(root, case)):
            raise ValueError(f"{name} 的 screenshot_viewports 须关联有视口的有效 TC，实际为 {key}")
        if path in required and required[path] not in set(case["pages"]) | role_entry_paths(case):
            raise ValueError(f"{name} 的 {key} 未覆盖该截图页面 {required[path]}")
        sizes[path] = tuple(view)
    for path in required.keys() | sizes.keys():
        try:
            with Image.open(path, formats=["PNG"]) as image:
                image.verify()
            with Image.open(path, formats=["PNG"]) as image:
                image.load()
                size = image.size
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
            raise ValueError(f"{path.name} 不是可解码的 PNG：{exc}") from exc
        if path in sizes and size != sizes[path]:
            w, h = sizes[path]
            raise ValueError(f"{path.name} 为 {size[0]}×{size[1]}，约定视口为 {w}×{h}")


def check_nfr(path):
    """Reject placeholder-only non-functional requirements."""
    text = re.sub(r"<!--.*?(?:-->|\Z)", "", path.read_text(encoding="utf-8-sig"), flags=re.S)
    template = Path(__file__).with_name("templates") / "non-functional-requirements.md"
    template_text = template.read_text(encoding="utf-8")
    check_template_prompts(path, text.splitlines(), template_text)
    if re.search(r"\{\s*(?:TODO|TBD|待填(?:写)?|待补(?:充)?|待定)\s*\}", text, re.I):
        raise ValueError(f"{path.name} 仍有模板占位内容，请填写或写明不适用原因")
    # The template's PRD navigation and authoring instructions carry no requirement of their own.
    scaffold = {line.strip() for line in template_text.splitlines()}
    body = "\n".join("" if line.strip() in scaffold else line for line in text.splitlines())
    # A Markdown table header and its delimiter describe columns, even when there are no data rows.
    delimiter = r"[ \t]*:?-{3,}:?[ \t]*"
    body = re.sub(r"^[^|\n]*\|[^\n]*\n[ \t]*\|?" + delimiter + r"(?:\|" + delimiter + r")*\|?[ \t]*$",
                  "", body, flags=re.M)
    body = re.sub(r"^ {0,3}#{1,6}(?:[ \t].*)?$", "", body, flags=re.M)
    body = re.sub(r"[|*_>\-—–\s:：。，,.;；!！?？()（）\[\]]+", "", body)
    body = re.sub(r"(?i)TBD|TODO|N/?A|待填写?|待定|待补(?:充)?|待确认|暂无|无", "", body)
    if len(body) < 2 or not re.search(r"\w", body):
        raise ValueError(f"{path.name} 只有占位内容，请写适用的性能、安全与兼容性结论")


SELF_CHECKS = {"1": "PRD", "2": "设计", "3": "测试用例", "4": "验收条件", "5": "非功能",
               "6": "一致性矩阵", "6.5": "代码实现追踪", "7": "版本一致性"}


def review_evidence(record, path):
    """Accept a record ID or URL, or verify the local file and its Markdown anchor."""
    from prototype_checks import LINK, markdown_section

    record = record.strip().strip("`")
    if not meaningful(record):
        return False
    if re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*#?\d+", record):
        return True
    targets = [angle or plain for angle, plain in LINK.findall(record)] or [record]
    for target in targets:
        link = urlsplit(target)
        if link.scheme in {"https", "http"} and link.hostname:
            continue
        if link.scheme or link.netloc:
            return False
        local = path.parent / unquote(link.path) if link.path else path
        if not local.is_file() or not local.stat().st_size or not (link.path or link.fragment):
            return False
        if link.fragment:
            if local.suffix.lower() not in {".md", ".markdown"}:
                return False
            lines, _ = read_markdown(local, parse_declaration=False)
            if markdown_section(lines, unquote(link.fragment)) is None:
                return False
    return True


def check_review(path, *, required, ui, screenshots, competitive):
    """Use the self-check and delivery overview tables; prose can describe earlier reviews."""
    planned = {"PRD", "测试用例"} | ({"设计稿"} if ui else set())
    expected_checks = set(SELF_CHECKS) if ui else set(SELF_CHECKS) - {"2"}
    checked = set()
    deliveries = planned | {"非功能需求", "一致性矩阵", "自检报告"}
    if screenshots:
        deliveries.add("设计稿截图")
    if competitive:
        deliveries.add("竞品分析")
    listed = set()
    reviewed = set()
    pending = []
    for header, cells, _, location in tables(path):
        if "自检状态" in header:
            state_column = "自检状态"
        elif "状态" in header and header[0].startswith(("检查对象", "检查项", "交付物")):
            state_column = "状态"
        else:
            continue
        if len(header) != len(cells) or len(set(header)) != len(header):
            raise ValueError(f"{location} 自检表列数不符或表头重复")
        row = dict(zip(header, cells))
        item = cells[0].strip("* ")
        state = row[state_column].strip("* ")
        review = row.get("评审记录", "").strip("* ")
        if header[0].startswith(("检查对象", "检查项")):
            number = re.match(r"^(6\.5|[1-7])(?=$|[.、\s])", item)
            check = number[1] if number else next((key for key, name in SELF_CHECKS.items() if name == item), None)
            if check is not None:
                checked.add(check)
                if check in expected_checks and check != "5" and state == "不适用":
                    pending.append(f"{location} {item} 为本次必查项")
                if state == "通过" and not any(meaningful(value) for field, value in row.items() if "证据" in field):
                    pending.append(f"{location} {item} 缺少自检证据")
        if header[0].startswith("交付物"):
            listed.add(item)
        if state in {"失败", "已审需修改"} or review in {"失败", "已审需修改"}:
            raise ValueError(f"{location} {item} 自检或评审未通过：{state} {review}")
        if state not in {"通过", "不适用"} or (state == "不适用" and item in deliveries and item != "非功能需求"):
            pending.append(f"{location} {item} 自检状态为 {state or '空'}")
        if "评审记录" in row and (item in planned or review):
            reviewed.add(item)
            if review not in {"用户免审", "已审通过", "不适用"} or (item in planned and review == "不适用"):
                pending.append(f"{location} {item} 评审状态为 {review or '空'}")
        if review == "已审通过":
            for field in ("实际参与者", "评审方式"):
                if not meaningful(row.get(field, "")):
                    pending.append(f"{location} {item} 缺少{field}")
            if not review_evidence(row.get("记录位置", ""), path):
                pending.append(f"{location} {item} 缺少可回查的记录位置")
        if state == "不适用" or review in {"用户免审", "不适用"}:
            explanation = [value for field, value in row.items()
                           if any(word in field for word in ("原因", "依据", "证据", "说明"))]
            if not any(meaningful(value) for value in explanation) and not review_evidence(row.get("记录位置", ""), path):
                pending.append(f"{location} {item} 缺少免审依据或不适用原因")
    if deliveries - listed:
        pending.append("交付包总览缺少适用项：" + "、".join(sorted(deliveries - listed)))
    if expected_checks - checked:
        pending.append("缺少自检项：" + "、".join(f"{key} {SELF_CHECKS[key]}" for key in sorted(expected_checks - checked)))
    if planned - reviewed:
        pending.append("缺少评审记录：" + "、".join(sorted(planned - reviewed)))
    if pending:
        message = "自检或评审尚未核实：" + "；".join(pending)
        if required:
            raise ValueError(message)
        print("注意：" + message)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version_dir", type=Path)
    for option in ("ui", "screenshots", "competitive"):
        parser.add_argument("--" + option, choices=("yes", "no"), required=True)
    parser.add_argument("--page", action="append", default=[], type=page_path,
                        help="预期交付的 HTML，相对于 design/，可重复传入")
    parser.add_argument("--files-only", action="store_true", help="仅盘点既有文件，不验证验收计划或交接")
    parser.add_argument("--spec-sha256", help="接收方从产品交接记录取得的定稿文档摘要")
    parser.add_argument("--plan-sha256", help="接收方从产品交接记录取得的验收计划摘要")
    parser.add_argument("--require-reviewed", action="store_true",
                        help="自检和适用评审记录齐全后才能交接")
    args = parser.parse_args()
    if args.files_only and (args.spec_sha256 is not None or args.plan_sha256 is not None or args.require_reviewed):
        parser.error("--plan-sha256、--spec-sha256 和 --require-reviewed 需要正式交接检查")
    if args.ui == "no" and (args.screenshots == "yes" or args.page):
        parser.error("页面或截图要求本次涉及 UI")
    root = args.version_dir.resolve()
    plan_path = root / "acceptance-plan.json"
    plan = {}
    required = [root / filename for filename in BASE_FILES]
    if args.files_only and (root / "prd.md").is_file():
        required.extend(root / name for name in spec_supplements(root, (root / "prd.md").read_bytes()))
    plan_pages = set()
    if not args.files_only:
        digest = hashlib.sha256(plan_path.read_bytes()).hexdigest()
        if args.plan_sha256 is not None and args.plan_sha256 != digest:
            raise ValueError("plan_sha256 与产品交接基线不符，请复核签认计划")
        plan = load_plan(plan_path)
        format_version = source_format(plan_path, plan)
        if (format_version >= 4 and args.screenshots == "yes" and args.spec_sha256 is not None
                and args.plan_sha256 is None):
            raise ValueError("接收本版必交截图须传入产品签认的 --plan-sha256")
        plan_pages = planned_pages(plan)
        if (args.ui == "yes") != bool(plan_pages):
            raise ValueError("--ui 与确认计划中场景的 pages 不一致")
        if plan.get("screenshot_viewports") and args.screenshots == "no":
            raise ValueError("--screenshots no 与计划中已约定的视口截图不一致")
        if "screenshot_sha256" in plan and args.screenshots == "no":
            raise ValueError("--screenshots no 与计划中已登记的必交截图摘要不一致")
        uncovered = set(args.page) - plan_pages
        if uncovered:
            raise ValueError("交接清单中的页面缺少验收场景：" + "、".join(str(p) for p in sorted(uncovered)))
    elif args.screenshots == "yes" and plan_path.is_file():
        try:
            inventory = read_json(plan_path)
            if isinstance(inventory, dict):
                plan = inventory
            else:
                raise ValueError("计划顶层须为 JSON 对象")
        except ValueError as exc:
            print(f"盘点沿用旧包截图位置，无法读取计划中的证据目录：{exc}", file=sys.stderr)
    if args.competitive == "yes":
        required.append(root / "analysis/competitive-analysis.md")
    missing = []
    screenshots = {}
    if args.ui == "yes":
        design = root / "design"
        image_dir = project_evidence(root, plan["evidence_dir"]) if "evidence_dir" in plan else design
        pages = {path for path in design.rglob("*.html") if path.is_file()}
        if not args.files_only:
            orphaned = {p.relative_to(design) for p in pages} - plan_pages
            if orphaned:
                raise ValueError("设计包中的 HTML 缺少场景：" + "、".join(str(p) for p in sorted(orphaned)))
        pages.update(design / relative for relative in args.page)
        pages.update(design / relative for relative in plan_pages)
        if not args.files_only:
            required.append(design / "interaction-check.md")
        if not pages:
            missing.append("design/**/*.html")
            if args.screenshots == "yes":
                missing.append(f"{image_dir}/**/screenshot-*.png")
        required.extend(sorted(pages))
        if args.screenshots == "yes":
            screenshots = default_screenshots(design, image_dir, {page.relative_to(design) for page in pages})
            required.extend(screenshots.values())
    for path in required:
        if not path.is_file() or path.stat().st_size == 0:
            missing.append(str(path.relative_to(root) if path.is_relative_to(root) else path))
    if missing:
        raise SystemExit("缺失或为空：" + "、".join(missing))
    if not args.files_only:
        check_nfr(root / "non-functional-requirements.md")
    categories = len(BASE_FILES) + sum(v == "yes" for v in (args.ui, args.screenshots, args.competitive))
    if args.files_only:
        print(f"{root}：{categories} 类适用交付物文件已盘点；尚未验证需求、用例或交互")
        return
    spec = spec_digest(root, args.spec_sha256)
    outcome_count = check_trace(root, plan, require_prd_results=format_version >= 3)
    check_review(root / "handoff-self-check.md", required=args.require_reviewed, ui=bool(plan_pages),
                 screenshots=args.screenshots == "yes", competitive=args.competitive == "yes")
    if plan_pages:
        from prototype_checks import check, observation_table
        from prototype_evidence import check_interactions
        from reference_evidence import check_reference_handoff
        if screenshots:
            verify_screenshots(root, image_dir, screenshots, plan)
            if format_version >= 4 or "screenshot_sha256" in plan:
                signed = plan.get("screenshot_sha256")
                if not isinstance(signed, dict):
                    raise ValueError("计划须在签认前用 screenshot-hashes 登记必交截图的 screenshot_sha256")
                actual = screenshot_hashes(image_dir, screenshots)
                changed = [name for name in sorted(actual.keys() | signed.keys())
                           if name not in actual or actual[name] != signed.get(name)]
                if changed:
                    raise ValueError("必交截图与计划的路径或 SHA-256 不符：" + "、".join(changed))
        report = root / "design" / "interaction-check.md"
        check_interactions(report.parent, plan["scenarios"])
        check_reference_handoff(root, plan)
        if format_version >= 2 or any(observation_table(header) for header, *_ in tables(report, include_headers=True)):
            print(check(root / "prd.md", report))
    if hashlib.sha256(plan_path.read_bytes()).hexdigest() != digest:
        raise ValueError("验收计划在交接检查期间发生变化，请重新检查")
    spec_digest(root, spec)
    print(f"{root}：{categories} 类交付物、来源关联和适用的原型证据已核对")
    if outcome_count:
        print(f"已逐值核对用例与断言的关键预期：{outcome_count} 项")
    else:
        print("未登记 case_assertions：本次未逐值核对数值")
    if plan.get("assertions_waiver"):
        print("数值断言豁免：" + plan["assertions_waiver"]["reason"])
    compared = [case["id"] for case in plan["scenarios"] if "reference" in case]
    if compared:
        print("已核对竞品与原型：" + "、".join(compared))
    approved = [case["id"] for case in plan["scenarios"] if "prototype_match" in case]
    if approved:
        print("已核对供开发还原的原型基线：" + "、".join(approved))
    print(f"plan_sha256={digest}")
    print(f"spec_sha256={spec}")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError) as exc:
        sys.exit(str(exc))
