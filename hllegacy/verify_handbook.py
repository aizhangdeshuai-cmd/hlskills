"""Check mechanical G2/G3 requirements in one existing knowledge article or section."""
import argparse
from pathlib import Path
import re
import shlex
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'hlkb'))
from layout import private_or_snapshot

HEADING = re.compile(r'^ {0,3}(#{1,6})[ \t]+(.+?)\s*$')
FENCE = re.compile(r'^ {0,3}(`{3,}|~{3,})(.*)$')
PLACEHOLDER = re.compile(r'(?:[-—?？.…]+|TODO|TBD|待填(?:写)?|待补(?:充)?|待核|无|未核实|N/A)', re.I)
ANCHOR = re.compile(r'`[a-zA-Z_][^`\n]*`|\b\w+/[\w./-]+|\b\w+\.[a-zA-Z]+\b|\b[a-zA-Z]+_\w+\b')


def markdown_lines(text):
    """Keep physical line counts and omit headings, tables and check marks inside examples."""
    result = []
    fence = ''
    comment = False
    for raw in text.splitlines():
        mark = FENCE.match(raw)
        if fence:
            if mark and mark[1][0] == fence[0] and len(mark[1]) >= len(fence) and not mark[2].strip():
                fence = ''
            raw = ''
        elif mark and not comment:
            fence, raw = mark[1], ''
        else:
            visible = ''
            while raw:
                if comment:
                    _, end, raw = raw.partition('-->')
                    comment = not end
                else:
                    part, start, raw = raw.partition('<!--')
                    visible += part
                    comment = bool(start)
            raw = visible
        heading = HEADING.match(raw)
        result.append((len(heading[1]), re.sub(r'\s+#+$', '', heading[2]).strip())
                      if heading else (0, raw.strip()))
    return result


def section_end(lines, start):
    level = lines[start][0]
    return next((i for i in range(start + 1, len(lines)) if 0 < lines[i][0] <= level), len(lines))


def selected_lines(root, target):
    name, sep, title = target.partition('#')
    path = Path(name)
    if (path.is_absolute() or len(path.parts) < 2 or path.parts[0] != 'knowledge'
            or private_or_snapshot(path.relative_to('knowledge'))
            or any(p.startswith('.') for p in path.parts)
            or path.suffix.lower() != '.md'):
        raise ValueError('路径须为当前项目 knowledge/ 中的 Markdown 正文')
    full = root / path
    if any((root / parent).is_symlink() for parent in (path, *path.parents)):
        raise ValueError('知识正文不能经由符号链接')
    lines = markdown_lines(full.read_text(encoding='utf-8-sig'))
    if not sep:
        return lines
    matches = [i for i, (depth, text) in enumerate(lines) if depth and text == title]
    if len(matches) != 1:
        raise ValueError(f'标题「{title}」须唯一，实际匹配 {len(matches)} 处')
    start = matches[0]
    return lines[start:section_end(lines, start)]


def filled(value):
    value = value.strip().strip('`').strip()
    return bool(value) and not PLACEHOLDER.fullmatch(value)


def cells(row):
    return [cell.strip() for cell in re.split(r'(?<!\\)\|', row.strip().strip('|'))]


# Accept the original inline circled lists and ordinary Markdown numbered lists.
STEP = re.compile(r'[①-⑳]|(?:^|(?<=[。；;：:\s]))(?:\d+[.、)）](?!\d)|步骤\s*\d+[：:、.]?)\s*')
BOLD = re.compile(r'^\*\*(.+?)\*\*(.*)$')
GROUP = re.compile(r'配方(?:清单|集)?(?:[（(].*?[）)])?[：:。.\s]*$')
LETTERED = re.compile(r'^(?:[（(][A-Z][）)]|[A-Z](?:[.、：:）)·．]|\s))')
FILLER = re.compile(r'占位(?:符)?|待定|略|同上|见上|详见正文|待完善|<[^<>]+>|(?:问题|答案|任务|步骤|question|answer)\s*[A-Z0-9]*', re.I)
# A path and symbol must occur together, e.g. src/api.py:20#export or `api.py` 的 `export`.
FIRST_LOCATION = re.compile(
    r'(?<![a-zA-Z0-9_./-])(?:[\w.-]+/)*[\w-]+\.[a-zA-Z][a-zA-Z0-9_-]*(?::\d+)?'
    r'(?:#|::|`?\s*(?:的|中的|→|中)\s*|`\s+)`?([a-zA-Z_$][a-zA-Z0-9_.$]*)'
)
VERIFY_CONTEXT = re.compile(r'验证|验收|复跑|试运行|测试|命令|\b(?:verify|check|tests?|commands?)\b', re.I)


def concrete(value):
    value = value.strip().strip(' \t`*_。.；;：:！!')
    return filled(value) and not FILLER.fullmatch(value)


def quick_rows(block):
    for i in range(len(block) - 1):
        header, rule = block[i][1], block[i + 1][1]
        if ('|' not in header or len(cells(header)) != 2 or len(cells(rule)) != 2
                or not all(re.fullmatch(r':?-{3,}:?', col) for col in cells(rule))):
            continue
        rows = []
        for depth, row in block[i + 2:]:
            if depth or '|' not in row:
                break
            rows.append(cells(row))
        return rows
    return []


def command_shape(command):
    """Recognize a command token, including a quoted executable or shell environment prefix."""
    try:
        words = shlex.split(command)
    except ValueError:
        return False
    for index, word in enumerate(words):
        if re.match(r'^[A-Za-z_]\w*=', word):
            continue
        return bool(concrete(word) and re.match(r'^[./~$A-Za-z_]', word) and
                    (index + 1 < len(words) or '/' in word or not Path(word).suffix))
    return False


def has_verify_command(question, answer):
    for match in re.finditer(r'`([^`]+)`', answer):
        command = match[1].strip()
        # A quoted test file or symbol on a "how to verify" row is only a reference.
        if not (VERIFY_CONTEXT.search(question) or re.search(r'(?:执行|运行|复跑|命令)[：:\s]*$', answer[:match.start()])):
            continue
        if command_shape(command):
            return True
    return False


def quick_errors(block, require_actions):
    rows = quick_rows(block)
    if not 8 <= len(rows) <= 10 or any(len(row) != 2 for row in rows):
        yield '速查须有 8–10 行非空的两列问答'
        return
    questions, answers = set(), set()
    for number, (question, answer) in enumerate(rows, 1):
        if not all(concrete(value) for value in (question, answer)):
            yield f'速查第 {number} 行有空白或占位问答'
        for value, seen, label in ((question, questions, '问题'), (answer, answers, '答案')):
            key = re.sub(r'[\s`*]+', '', value).strip('。.?？').casefold()
            if key in seen:
                yield f'速查第 {number} 行的{label}重复'
            seen.add(key)
    if require_actions:
        if not any(FIRST_LOCATION.search(answer) for _, answer in rows):
            yield '速查缺少同一答案中的首读文件和符号，如 src/orders.py#load_order'
        if not any(has_verify_command(q, a) for q, a in rows):
            yield '速查缺少验证命令，请在验证问答的答案中用反引号标出可复制命令'


def decision_label(depth, text):
    if depth:
        return text, ''
    label = BOLD.match(text)
    return (label[1], label[2]) if label else ('', '')


def recipe_errors(lines):
    labels = [decision_label(d, t) for d, t in lines]
    recipes = {i for i, (title, _) in enumerate(labels) if '配方' in title}
    if not recipes:
        yield '缺少有编号步骤的「配方」'
        return
    for i in sorted(recipes):
        if not GROUP.search(labels[i][0]):
            continue
        depth = lines[i][0]
        if depth:
            end = section_end(lines, i)
        else:
            enclosing = next((d for d, _ in reversed(lines[:i]) if d), 0)
            end = next((j for j in range(i + 1, len(lines))
                        if 0 < lines[j][0] <= enclosing or
                        (not lines[j][0] and labels[j][0] and not LETTERED.match(labels[j][0])
                         and '配方' not in labels[j][0])), len(lines))
        # Only direct child headings name recipes. Their own evidence/acceptance sections are content.
        child_depth = min((d for d, _ in lines[i + 1:end] if d), default=None)
        children = [j for j in range(i + 1, end) if lines[j][0] == child_depth
                    or (not lines[j][0] and (LETTERED.match(labels[j][0]) or '配方' in labels[j][0]))]
        if children:
            recipes.discard(i)
            recipes.update(children)

    for i in sorted(recipes):
        title, inline = labels[i]
        end = section_end(lines, i) if lines[i][0] else next(
            (j for j in range(i + 1, len(lines)) if lines[j][0] or labels[j][0]), len(lines))
        body = [inline]
        for j in range(i + 1, end):
            if j in recipes:
                break
            if not lines[j][0]:
                body.append(lines[j][1])
        steps = [part for line in body for part in STEP.split(line)[1:]]
        if not steps or not all(concrete(step) for step in steps):
            yield f'「{title}」须有带操作内容的编号步骤，空项或占位步骤不可交付'


def decision_errors(lines, require_actions=False):
    heads = [i for i, (depth, _) in enumerate(lines) if depth]
    quick = next((i for i in heads if '速查' in lines[i][1]), None)
    if quick is None or any(lines[i][0] >= lines[quick][0] for i in heads if i < quick):
        yield '手册的首个主题须为速查'
    else:
        yield from quick_errors(lines[quick + 1:section_end(lines, quick)], require_actions)
    yield from recipe_errors(lines)
    for title in ('规范冲突处理', '一句话原则'):
        for i, (depth, text) in enumerate(lines):
            label, inline = decision_label(depth, text)
            if title not in label:
                continue
            if depth:
                body = [t for d, t in lines[i + 1:section_end(lines, i)] if not d]
            else:
                body = [inline]
                for d, t in lines[i + 1:]:
                    if d or BOLD.match(t):
                        break
                    body.append(t)
            if any(concrete(t) for t in body):
                break
        else:
            yield f'缺少有正文的「{title}」'


def example_errors(lines):
    """Check a replay record without executing commands taken from documentation."""
    required = ('工作目录', '样例输入', '复跑命令', '预期结果', '复跑结果')
    values = {}
    for depth, text in lines:
        if depth:
            continue
        parts = re.split('[：:]', text, maxsplit=1)
        if len(parts) != 2 or parts[0] not in required:
            continue
        key, value = parts[0], parts[1].strip()
        if key in values:
            yield f'复跑字段「{key}」重复，请选取单个示例章节'
        values[key] = value
    for key in required:
        value = values.get(key, '')
        if key == '工作目录' and value.strip('`') == '.':
            continue
        if not concrete(value):
            yield f'缺少有效的「{key}」'
        elif key == '复跑命令' and not command_shape(value.strip('`')):
            yield '复跑命令须给出可复制的命令行'
    if concrete(values.get('复跑结果', '')):
        result = re.split(r'[｜|]', values['复跑结果'], maxsplit=2)
        if len(result) != 3 or result[0].strip() != '通过' or not all(concrete(v) for v in result[1:]):
            yield '复跑未通过或记录不完整，须填写「通过｜执行者｜实际结果或运行记录」'


def layer_errors(lines, prefix):
    bans = [i for i, (d, text) in enumerate(lines) if d and '禁止事项' in text]
    if not any(any(filled(t) for d, t in lines[i + 1:section_end(lines, i)] if not d) for i in bans):
        yield '须有含正文的禁止事项小节'
    checks = [i for i, (d, text) in enumerate(lines) if d and '覆盖自检' in text]
    if len(checks) != 1:
        yield '须有唯一覆盖自检小节'
        return
    start = checks[0]
    check_body = lines[start + 1:section_end(lines, start)]
    if not any(filled(t) for d, t in check_body if not d):
        yield '覆盖自检须有正文'
    if any('❌' in re.sub(r'❌\s*数\s*[：:]\s*0\b', '', text) for _, text in check_body):
        yield '覆盖自检报告存在未核项'
    if not prefix:
        return
    ids = {f'{prefix}{n}' for n in range(1, 13)}
    evidence_sections = set()
    for i, (depth, title) in enumerate(lines[:start]):
        if not depth:
            continue
        for first, last in re.findall(rf'(?<![A-Z0-9]){prefix}(\d+)(?:\s*[-–—~至]\s*{prefix}?(\d+))?(?![A-Z0-9])', title):
            end = int(last or first)
            if 1 <= int(first) <= end <= 12:
                body = ' '.join(t for d, t in lines[i + 1:min(start, section_end(lines, i))] if not d)
                if ANCHOR.search(body):
                    evidence_sections.update(f'{prefix}{n}' for n in range(int(first), end + 1))
    seen = set()
    for _, text in check_body:
        for key, status in re.findall(rf'(?<![A-Z0-9])({prefix}\d+)(?:\s*\|)?\s*(✅|❌)', text):
            if status != '✅' or key in seen or key not in ids:
                yield f'{key} 失败、重复或超出本层编号范围'
            seen.add(key)
            if text.startswith('|'):
                row = cells(text)
                if len(row) != 3 or row[:2] != [key, '✅'] or not filled(row[2]) or not ANCHOR.search(row[2]):
                    yield f'{key} 缺少证据锚点'
            elif key not in evidence_sections:
                yield f'{key} 缺少含源码锚点的对应小节'
    missing = sorted(ids - seen, key=lambda key: int(key[1:]))
    if missing:
        yield '覆盖自检缺少 ' + '、'.join(missing)


ORDINAL = r'[一二三四五六七八九十百零〇0-9]+'


def has_topic_body(lines, start, mapping_rows):
    end = section_end(lines, start)
    for i in range(start + 1, end):
        depth, text = lines[i]
        if depth or i in mapping_rows:
            continue
        # A table header and its delimiter describe the columns, not any business rule.
        if '|' in text and i + 1 < end and all(
                re.fullmatch(r':?-{3,}:?', col) for col in cells(lines[i + 1][1])):
            continue
        for value in cells(text):
            value = re.sub(r'^(?:>\s*|[-*+]\s+|\d+[.、)]\s*|\[[ xX]\]\s*)+', '', value)
            value = value.strip(' \t*_~`。.:：')
            if (re.search(r'\w', value) and filled(value)
                    and not re.fullmatch(r'占位(?:符)?|待定|暂无|未填写|FIXME|<[^<>]+>', value, re.I)):
                return True
    return False


def integration_mapping(lines, target, sources):
    """Compare chapter identities, independent of the numbers claimed by the view."""
    errors, totals = [], []
    def chapters(article, name):
        depth = article[0][0] + 1 if '#' in name and article else 2
        headings = [(text, i) for i, (level, text) in enumerate(article) if level == depth]
        positions = dict(headings)
        if not positions or len(positions) != len(headings):
            errors.append(f'{name} 的直接子标题为空或重复')
        return positions

    dest = chapters(lines, target)
    aliases = {}
    for title in dest:
        match = re.match(rf'^({ORDINAL})[、.．]\s*', title)
        if match:
            num = match[1]
            aliases[num] = None if num in aliases else title
    expected = {name: chapters(article, name) for name, article in sources.items()}
    # The original package uses doc/std/foo.md where existing knowledge uses knowledge/std/foo.md.
    names = {re.sub(r'^knowledge/', '', name): name for name in sources}
    valid_rows = {name: {} for name in expected}
    tables = set()
    maps = [i for i, (d, title) in enumerate(lines) if d and '来源映射' in title]
    if len(maps) != 1:
        return ['须有唯一来源映射小节'], []
    mapping_rows = range(maps[0], section_end(lines, maps[0]))
    business = {title for title, start in dest.items()
                if start not in mapping_rows and has_topic_body(lines, start, mapping_rows)}
    block = lines[maps[0] + 1:mapping_rows.stop]
    for i, (_, raw) in enumerate(block):
        header = cells(raw)
        if len(header) != 2 or not header[0].endswith('二级标题'):
            continue
        key = header[0][:-4].strip().strip('`')
        name = names.get(re.sub(r'^(?:doc|knowledge)/', '', key))
        if not name or name in tables:
            errors.append(f'映射表来源未声明或重复：{key}')
            continue
        tables.add(name)
        if (header[1] != '本篇位置' or i + 1 >= len(block)
                or not re.fullmatch(r'\|?\s*:?-{3,}:?\s*\|\s*:?-{3,}:?\s*\|?', block[i + 1][1])):
            errors.append(f'{name} 缺少两列来源映射表')
            continue
        for depth, row in block[i + 2:]:
            if depth or '|' not in row:
                break
            fields = cells(row)
            if len(fields) != 2:
                errors.append(f'{name} 映射行须为两列')
                continue
            src, dests = fields
            if src not in expected[name] or src in valid_rows[name]:
                errors.append(f'{name} 来源标题未知或重复：{src}')
                valid_rows[name][src] = False
                continue
            if re.fullmatch(rf'{ORDINAL}(?:、{ORDINAL})*', dests):
                targets = [aliases.get(n) for n in dests.split('、')]
            else:
                targets = [t.strip() for t in re.split('[；;]', dests)]
            if any(t not in dest for t in targets) or len(set(targets)) != len(targets):
                errors.append(f'{name}「{src}」落点缺失、歧义或重复：{dests}')
                valid_rows[name][src] = False
            else:
                invalid = [t for t in targets if t not in business]
                valid_rows[name][src] = not invalid
                for t in invalid:
                    errors.append(f'{name}「{src}」落点「{t}」须位于来源映射以外并含业务正文')
    for name, titles in expected.items():
        missing = titles.keys() - valid_rows[name].keys()
        if missing:
            errors.append(f'{name} 漏映射：' + '、'.join(sorted(missing)))
        totals.append(f'{name} {sum(valid_rows[name].values())}/{len(titles)}')
    return errors, totals


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path.cwd(), help='项目根目录')
    parser.add_argument('kind', choices=('decision', 'example', 'standard', 'data', 'remote', 'integration'))
    parser.add_argument('target', help='knowledge/文件.md 或 knowledge/文件.md#精确标题')
    parser.add_argument('--source', action='append', default=[], help='集成视图的规范正文或章节，可重复')
    parser.add_argument('--require-quick-actions', action='store_true', help='新交接决策手册的速查须含定位和命令线索')
    args = parser.parse_args()
    if args.require_quick_actions and args.kind != 'decision':
        parser.error('--require-quick-actions 仅用于 decision')
    if (args.kind == 'integration') != bool(args.source):
        parser.error('integration 必须提供 --source，其他模式不接受 --source')
    if len(set(args.source)) != len(args.source) or args.target in args.source:
        parser.error('来源须独立且唯一')
    try:
        root = args.root.resolve()
        lines = selected_lines(root, args.target)
        sources = {name: selected_lines(root, name) for name in args.source}
    except (OSError, UnicodeError, ValueError) as error:
        parser.exit(2, f'{args.target}：{error}\n')
    totals = []
    if args.kind == 'integration':
        errors, totals = integration_mapping(lines, args.target, sources)
    elif args.kind == 'example':
        errors = list(example_errors(lines))
    else:
        decision = args.kind == 'decision'
        limit = 800 if decision else 200
        prefix = {'data': 'D', 'remote': 'F'}.get(args.kind)
        errors = list(decision_errors(lines, args.require_quick_actions) if decision else layer_errors(lines, prefix))
        if len(lines) > limit:
            errors.append(f'{len(lines)} 行超过 {limit} 行上限')
    if errors:
        for error in errors:
            print(f'{args.target}：{error}', file=sys.stderr)
        return 1
    if args.kind == 'example':
        print(f'{args.target}：复跑记录结构核验通过。实际执行结果以接手者的观察或运行记录为准。')
        return 0
    if totals:
        print('来源映射：' + '，'.join(totals))
    print(f'{args.target}（{len(lines)} 行）结构核验通过。证据含义、历史需求盲验与负责人确认另行记录。')
    return 0


if __name__ == '__main__':
    sys.exit(main())
