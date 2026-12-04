"""Search the project's Markdown knowledge base and read small, citable excerpts."""
import argparse
from contextlib import closing
import hashlib
import heapq
from itertools import chain, islice
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import tempfile

if __name__ == '__main__':
    sys.dont_write_bytecode = True
if __package__:
    from .glossary import VERSION, expand_query, query_spans
    from .layout import POINTER_LINE, pointer_entry, pointer_file, pointer_target, private_or_snapshot
    from .project import project_setup
    from .source_check import check_sources, issues_for_lines, markdown_lines, reference_definitions, visible_lines
else:
    # The CLI is also launched with runpy.run_path by embedded hosts.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from glossary import VERSION, expand_query, query_spans
    from layout import POINTER_LINE, pointer_entry, pointer_file, pointer_target, private_or_snapshot
    from project import project_setup
    from source_check import check_sources, issues_for_lines, markdown_lines, reference_definitions, visible_lines


SEARCH_CHARS = 1100
READ_CHARS = 2000
TRUNCATED = '…（已截断）'
GLOSSARY = 'knowledge/glossary.md'
HANDOFF_INDEX = 'knowledge/doc/prd.md'
LEGACY_INDEX = 'knowledge/prd.md'
RECORD_START = re.compile(r'^\s*(?:[-*+]\s+|\d+[.)]\s+)?[*`]*((?:[a-z]+-)+)(\d+)(?![a-z0-9_-])', re.I)


def markdown_files(base):
    pending = [base]
    while pending:
        directory = pending.pop()
        with os.scandir(directory) as entries:
            for entry in entries:
                name = entry.name.casefold()
                if name.startswith('.'):
                    continue
                if entry.is_dir(follow_symlinks=False):
                    path = Path(entry.path)
                    if base.name != 'knowledge' or not private_or_snapshot(path.relative_to(base)):
                        pending.append(path)
                elif entry.name.lower().endswith('.md') and entry.is_file(follow_symlinks=False):
                    stat = entry.stat(follow_symlinks=False)
                    # Previous stamps indexed raw comments. Refresh those rows in place once.
                    stamp = f'2/{stat.st_ino}/{stat.st_size}/{stat.st_mtime_ns}/{stat.st_ctime_ns}'
                    yield Path(entry.path), stamp


def refresh(db, base, project, fts):
    # Serialize scanning with updating: an older concurrent scan cannot restore deleted files.
    db.execute('BEGIN IMMEDIATE')
    db.execute('CREATE TABLE IF NOT EXISTS docs(path TEXT UNIQUE, stamp TEXT, body TEXT)')
    if fts:
        db.execute("CREATE VIRTUAL TABLE IF NOT EXISTS terms USING fts5(value, tokenize='trigram')")
    else:
        db.execute('CREATE TABLE IF NOT EXISTS terms(value TEXT)')
    previous = {p: (i, s) for i, p, s in db.execute('SELECT rowid, path, stamp FROM docs')}
    for path, stamp in markdown_files(base):
        relative = path.relative_to(project).as_posix()
        rowid, old = previous.pop(relative, (None, None))
        if stamp == old:
            continue
        try:
            body = path.read_text(encoding='utf-8-sig')
        except UnicodeDecodeError as exc:
            raise ValueError(f'{relative} 不是有效的 UTF-8 Markdown 文件') from exc
        if rowid is None:
            rowid = db.execute('INSERT INTO docs VALUES (?, ?, ?)', (relative, stamp, body)).lastrowid
        else:
            db.execute('UPDATE docs SET stamp=?, body=? WHERE rowid=?', (stamp, body, rowid))
            db.execute('DELETE FROM terms WHERE rowid=?', (rowid,))
        indexed = body
        if '<!--' in body:
            indexed = '\n'.join(text for _, _, text in markdown_lines(enumerate(body.split('\n')), marker_identifier))
        value = (relative + '\n' + indexed).casefold()
        db.execute('INSERT INTO terms(rowid, value) VALUES (?, ?)', (rowid, value))
    stale = [(rowid,) for rowid, _ in previous.values()]
    db.executemany('DELETE FROM terms WHERE rowid=?', stale)
    db.executemany('DELETE FROM docs WHERE rowid=?', stale)
    db.commit()


def trigram_supported():
    with closing(sqlite3.connect(':memory:')) as db:
        try:
            db.execute("CREATE VIRTUAL TABLE probe USING fts5(value, tokenize='trigram')")
        except sqlite3.OperationalError:
            return False
    return True


HEADING = re.compile(r'^ {0,3}(#{1,6})[ \t]+')
HEADING_STATUS = re.compile(r'[（(]([^（）()]+)[）)]\s*#*\s*$')
STATUS_FIELD = re.compile(r'^[ >*_-]*(?:状态|status)[*_ \t]*[:：][*_ \t]*', re.I)
STATUS = re.compile(
    r'(?:(?P<old>已废弃|已弃用|已失效|已过期|已(?:被)?(?:取代|替代)|历史(?:版本|规则)|deprecated|superseded|obsolete)'
    r'|(?P<pending>待裁决|proposed)|(?P<current>现行(?:规则)?|当前(?:生效|有效|规则)|已生效|current|active|accepted)'
    r'|(?P<label>计划中?|待核(?:实|验)?|待确认|未确认|待验证|按版本))'
    r'[`*_]*(?=$|[\s,，。;；:：（(/])', re.I)
STATUS_LABEL = {'old': '历史/已失效', 'pending': '待裁决', 'current': '现行'}
STATUS_RANK = {'现行': 1, '状态未注明': 0, '历史/已失效': -2}


def status(text, *, exact=False):
    value = text.strip(' >*`_\t')
    match = STATUS.fullmatch(value) if exact else STATUS.match(value)
    if match:
        return STATUS_LABEL.get(match.lastgroup, match['label'])


def declared_status(text):
    known = status(text)
    if known:
        return known
    # Only an explicit field or ADR status block can introduce a project-specific label.
    label = re.split(r'[，,;；:：。（(]', text, maxsplit=1)[0].strip(' >*`_\t.')
    if (re.fullmatch(r'[\w][\w /-]*', label)
            and not re.match(r'参照|参考|参见|详见|见|see\b|refer(?:s)?\b', label, re.I)):
        return excerpt(label, size=40)


def marker_identifier(line):
    """Return the machine identifier separately from the directive's hidden prose."""
    legacy = re.fullmatch(r' {0,3}#{1,6}\s+[^<]+<!--[ \t]*(hllegacy:[a-z]+)[ \t]*-->[ \t#]*', line)
    if legacy:
        return legacy[1]
    regression = re.fullmatch(r'[ \t]*<!--\s*hl-regression\s+(\{.+\})\s*-->[ \t]*', line)
    if regression:
        try:
            record = json.loads(regression[1])
        except (ValueError, RecursionError):
            return ''
        key = record.get('id') if isinstance(record, dict) else None
        if isinstance(key, str) and re.fullmatch(r'REG-[A-Za-z0-9][A-Za-z0-9._-]*', key):
            return key
    return ''


def sections(body, marker_terms=()):
    """Resolve explicit section/ADR status before emitting even the entry's title."""
    lines = body.split('\n')
    starts = [(0, 0, '')]
    states = ['状态未注明']
    stack = [(0, 0)]  # heading level and section index
    status_owner = None
    def requested_marker(line):
        key = marker_identifier(line)
        return key if key.casefold() in marker_terms else ''

    for i, line, searchable in markdown_lines(enumerate(lines), requested_marker if marker_terms else None):
        lines[i] = searchable
        if line is None:
            continue
        stripped = line.strip()
        heading = HEADING.match(line)
        if heading:
            level = len(heading[1])
            while stack[-1][0] >= level:
                stack.pop()
            parent = stack[-1][1]
            stack.append((level, len(starts)))
            name = line[heading.end():].strip(' #')
            starts.append((i, parent, name))
            title = name.casefold()
            suffix = HEADING_STATUS.search(title)
            # A declaration may include a note, e.g. （已废弃，见 v2）.
            label = re.split(r'[,，;；:：]|\s+by\s+', suffix[1], maxsplit=1)[0] if suffix else title
            states.append(status(label, exact=True))
            status_owner = parent if title in ('状态', 'status') else None
        elif status_owner is not None and stripped:
            declared = declared_status(stripped)
            if declared:
                states[status_owner] = declared
            status_owner = None
        elif field := STATUS_FIELD.match(line):
            declared = declared_status(line[field.end():])
            if declared:
                states[-1] = declared

    titles = ['']
    for i, (start, parent, title) in enumerate(starts):
        states[i] = states[i] or states[parent]
        if i:
            titles.append(' › '.join(filter(None, (titles[parent], title))))
        end = starts[i + 1][0] if i + 1 < len(starts) else len(lines)
        if start < end:
            yield states[i], titles[i], start, lines[start:end]


def excerpt(line, focus='', size=155):
    start = max(0, line.casefold().find(focus) - 30) if focus else 0
    return ('…' if start else '') + line[start:start + size] + ('…' if start + size < len(line) else '')


def table_rows(lines):
    """Map each Markdown table line to its header index and cells."""
    rows = {}
    header = None
    previous = []
    for index, prose, _ in markdown_lines(enumerate(lines)):
        value = prose.strip() if prose else ''
        cells = ([c.strip() for c in re.split(r'(?<!\\)\|', value.removeprefix('|').removesuffix('|'))]
                 if '|' in value else [])
        if not cells:
            header = None
        elif len(previous) == len(cells) and all(re.fullmatch(r':?-+:?', c) for c in cells):
            header = index - 1
            rows[header] = header, previous
        if header is not None:
            rows[index] = header, cells
        previous = cells
    return rows


def section_hits(path, body, words, phrase, *, handoff=False, aliases=None, pointer=None):
    versions = {w: re.compile(r'(?<![a-z0-9])' + re.escape(w) + r'(?![a-z0-9]|\.\d)')
                for w in words if VERSION.fullmatch(w)}

    identifiers = dict(versions)
    terms = set(words)
    if aliases:
        terms.update(name for names in aliases.values() for name in names)
    for term in terms:
        if term not in versions and re.fullmatch(r'(?:[a-z]+-)*[a-z]+-?\d+|reg-[a-z0-9][a-z0-9._-]*', term):
            end = r'(?![a-z0-9_-]|\.[a-z0-9])' if term.startswith('reg-') else r'(?![a-z0-9_-])'
            identifiers[term] = re.compile(r'(?<![a-z0-9_-])' + re.escape(term) + end)
    required_ids = identifiers.keys() & set(words)
    marker_terms = {w for w in words if w.startswith(('hllegacy:', 'reg-'))}

    def contains(term, folded):
        return term in folded and (term not in identifiers or identifiers[term].search(folded))

    def matched(folded):
        hits = {w for w in words if contains(w, folded)}
        if aliases:
            hits.update(w for w, names in aliases.items()
                        if w not in required_ids and any(contains(name, folded) for name in names))
        return hits

    def focus_term(hits, folded):
        if aliases:
            hits = (name for word in hits for name in aliases.get(word, (word,)) if contains(name, folded))
        return max(hits, key=lambda term: (len(term), term))

    path_terms = matched(path.casefold()) | matched(Path(path).stem.casefold())
    any_hit = False
    first = None
    for inherited, title, offset, lines in sections(body, marker_terms):
        title_terms = matched(title.casefold())
        named_versions = len(versions.keys() & (title_terms | path_terms))
        best = {}
        pending_table = False
        status_column = None
        rows = table_rows(lines)
        for index, line in enumerate(lines):
            line = line.strip()
            state = inherited
            if index in rows:
                header, cells = rows[index]
                if index == header:
                    pending_table = handoff and bool(re.search(r'待决|待确认|未确认', cells[0]))
                    status_column = next((i for i, cell in enumerate(cells)
                                          if cell.strip(' *`').casefold() in
                                          ('状态', '状态及依据', '生效状态', 'status')), None)
                if pending_table:
                    state = '待确认'
                if index > header + 1 and status_column is not None and status_column < len(cells):
                    value = cells[status_column].strip(' *`')
                    state = status(value) or excerpt(value, size=40) or state
            if not line:
                continue
            number = offset + index + 1
            current = pointer == (path, number)
            if current:
                state = '现行'
            elif pointer and pointer[0] == HANDOFF_INDEX and path == LEGACY_INDEX and POINTER_LINE.fullmatch(line):
                state = '历史/已失效'
            if first is None:
                first = number, f'[{"交接稿 · " if handoff else ""}{state}] {excerpt(line)}'
            folded = line.casefold()
            hits = matched(folded)
            if not hits:
                continue
            # Count the heading and this record together. Sibling sections and separate
            # table rows cannot contribute missing terms to this record's relevance.
            heading = index == 0 and bool(title)
            contextual = hits | title_terms
            neighbor = None
            extra = set()
            if len(contextual) < len(words) and not heading and index not in rows:
                current_record = RECORD_START.match(line)
                for other in (index - 1, index + 1):
                    if not (0 <= other < len(lines)) or other in rows:
                        continue
                    other_record = RECORD_START.match(lines[other]) if current_record else None
                    if (other_record and current_record[1].casefold() == other_record[1].casefold()
                            and current_record[2] != other_record[2]):
                        continue
                    added = matched(lines[other].casefold()) - contextual
                    if len(added) > len(extra):
                        neighbor, extra = other, added
                contextual |= extra
            if required_ids and not required_ids <= (contextual | path_terms):
                continue
            subject = rows[index][1][0].casefold() if handoff and index in rows else ''
            primary = handoff and Path(path).name in ('prd.md', 'test-cases.md')
            covered = len(contextual | path_terms)
            complete = covered == len(words)
            score = (complete, int(current and '当前交接包' in phrase), len(contextual), covered,
                     len(matched(subject)), int(primary), named_versions, STATUS_RANK.get(state, -1), len(hits),
                     int(not heading), int(phrase in folded), sum(map(len, hits)))
            if state in best and score <= best[state][0]:
                continue
            focus = focus_term(hits, folded)
            snippet = excerpt(line, focus)
            if heading:
                for following, detail in enumerate(lines[1:], number + 1):
                    if following - offset - 1 in rows:
                        break
                    if detail.strip() and not STATUS_FIELD.match(detail):
                        snippet += f' · L{following} {excerpt(detail.strip(), size=100)}'
                        break
            elif title:
                snippet = f'{excerpt(title, size=80)} · {snippet}'
            if neighbor is not None:
                term = focus_term(extra, lines[neighbor].casefold())
                snippet += f' · L{offset + neighbor + 1} {excerpt(lines[neighbor].strip(), term, size=100)}'
            snippet = f'[{"交接稿 · " if handoff else ""}{state}] {snippet}'
            if not complete:
                snippet = '[部分命中] ' + snippet
            best[state] = score, number, snippet
        for score, number, snippet in best.values():
            any_hit = True
            yield tuple(-part for part in score), path, number, snippet
    if not any_hit and first and len(path_terms) == len(words):
        number, snippet = first
        yield (0, 0, 0, -len(path_terms), 0, 0, 0, 0, 0, 0, 0, 0), path, number, '[仅路径命中] ' + snippet


def query_hits(db, fts, words, phrase, limit, *, handoff=False, aliases=None, prefer_body=False, pointer=None):
    conditions = []
    params = []
    scan_groups = []
    if aliases:
        conditions.append('path != ?')
        params.append(GLOSSARY)
    for word in words:
        names = aliases.get(word, (word,)) if aliases else (word,)
        if fts and len(names) <= 24 and all(len(name) >= 3 for name in names):
            conditions.append('terms MATCH ?')
            params.append(' OR '.join('"' + name.replace('"', '""') + '"' for name in names))
        elif len(names) == 1:
            conditions.append('instr(value, ?) > 0')
            params.append(word)
        else:
            scan_groups.append(names)
    if scan_groups:
        # Short names cannot use trigrams. Match even large groups without expanding SQL combinations.
        def has_names(text):
            return all(any(name in text for name in names) for names in scan_groups)

        db.create_function('has_glossary_names', 1, has_names)
        conditions.append('has_glossary_names(value)')
    sql = 'SELECT path, body FROM terms JOIN docs ON docs.rowid=terms.rowid WHERE '
    rows = db.execute(sql + ' AND '.join(conditions), params)
    hits = (hit for path, body in rows
            for hit in section_hits(path, body, words, phrase, handoff=handoff, aliases=aliases, pointer=pointer))
    # Keep the dictionary as a fallback without letting it hide literal body hits below --limit.
    key = (lambda hit: (hit[1] == GLOSSARY, hit)) if prefer_body else None
    return heapq.nsmallest(limit, hits, key=key)


def matches(db, base, project, fts, words, phrase, limit):
    refresh(db, base, project, fts)
    db.execute('BEGIN')
    handoff = base != project / 'knowledge'
    if handoff:
        return query_hits(db, fts, words, phrase, limit, handoff=True)
    index = db.execute('SELECT path, body FROM docs WHERE path IN (?, ?) ORDER BY path = ? DESC LIMIT 1',
                       (HANDOFF_INDEX, LEGACY_INDEX, HANDOFF_INDEX)).fetchone()
    pointer = None
    if index:
        path, body = index
        selection = pointer_entry(body, path == LEGACY_INDEX)
        pointer = (path, selection[0] if selection else None)
    row = db.execute('SELECT body FROM docs WHERE path=?', (GLOSSARY,)).fetchone()
    groups = expand_query(row[0], phrase) if row else {}
    # A registered multi-word name is a single condition in both passes.
    hits = query_hits(db, fts, groups or words, phrase, limit, prefer_body=bool(groups), pointer=pointer)
    if groups and (not hits or hits[0][1] == GLOSSARY or hits[0][0][0] == 0):
        aliases = {word: names for word, names in groups.items() if len(names) > 1}
        expanded = query_hits(db, fts, groups, phrase, limit, aliases=aliases, pointer=pointer)
        if expanded and (not hits or hits[0][1] == GLOSSARY or expanded[0][0] < hits[0][0]):
            hits = expanded
    return flag_missing_sources(db, project, hits)


def flag_missing_sources(db, project, hits):
    """Annotate shortlisted excerpts using the same indexed revision as the search."""
    warnings = {}
    by_path = {}
    counts = {}
    for _, path, line, _ in hits:
        by_path.setdefault(path, set()).add(line)
    for path, wanted in by_path.items():
        body, = db.execute('SELECT body FROM docs WHERE path = ?', (path,)).fetchone()
        definitions = reference_definitions(visible_lines(enumerate(body.splitlines(), 1)))
        for _, _, offset, block in sections(body):
            lines = {n for n in wanted if offset < n <= offset + len(block)}
            if not lines:
                continue
            rows = table_rows(block)
            candidates = ((offset + i + 1, text) for i, text in enumerate(block)
                          if i not in rows or offset + i + 1 in lines)
            checked = issues_for_lines(project, project / path, candidates, counts=counts, definitions=definitions)
            for number, reference, reason in checked:
                # Table rows are independent records. A broken citation in another row
                # does not invalidate this row's rule.
                table_row = number - offset - 1 in rows
                affected = lines & {number} if table_row else lines.copy()
                for n in affected:
                    warnings[path, n] = f'[来源待复核 L{number} · {excerpt(reference, size=55)} · {reason}] '
                lines -= affected
                if not lines:
                    break
    return [(score, path, line, warnings.get((path, line), '') + snippet)
            for score, path, line, snippet in hits]


def cache_dirs(project):
    configured = os.environ.get('XDG_CACHE_HOME')
    if configured:
        yield Path(configured) / 'hlkb'
        return
    yield Path.home() / ('Library/Caches' if sys.platform == 'darwin' else '.cache') / 'hlkb'
    if hasattr(os, 'getuid'):
        try:
            private = Path(tempfile.gettempdir()).resolve(strict=True)
            info = private.stat()
        except OSError:
            return
        directory = private / 'hlkb'
        if (info.st_uid == os.getuid() and not info.st_mode & 0o077 and not directory.is_symlink()
                and directory != project and project not in directory.parents):
            yield directory


def cached_matches(base, project, fts, words, phrase, limit):
    kind = 'fts' if fts else 'plain'
    key = project if base == project / 'knowledge' else base
    digest = hashlib.sha256(os.fsencode(key)).hexdigest()
    for index, directory in enumerate(cache_dirs(project)):
        try:
            directory.mkdir(mode=0o700, parents=True, exist_ok=True)
            db = sqlite3.connect(directory / f'{digest}-v1-{kind}.sqlite3', timeout=10)
        except (OSError, sqlite3.Error) as exc:
            reason = exc
            continue
        with closing(db):
            try:
                hits = matches(db, base, project, fts, words, phrase, limit)
            except sqlite3.DatabaseError as exc:
                reason = exc
                continue
        if index:
            print(f'使用私有临时缓存：{directory}', file=sys.stderr)
        return hits
    print(f'缓存不可用，使用内存索引：{reason}', file=sys.stderr)
    with closing(sqlite3.connect(':memory:')) as temporary:
        return matches(temporary, base, project, fts, words, phrase, limit)


def search(base, project, query, limit):
    phrase = query.casefold().strip()
    words = list(dict.fromkeys(phrase[start:end] for start, end in query_spans(phrase)))
    if not words or len(phrase) > 400 or len(words) > 24:
        raise ValueError('请提供 1 至 24 个关键词，总长最多 400 字符')
    fts = trigram_supported()
    hits = cached_matches(base, project, fts, words, phrase, limit)
    if not hits:
        print('未命中。可改用业务关键词、别名、接口路径或错误码。')
        return 1
    print_excerpt(((path, number, snippet) for _, path, number, snippet in hits), SEARCH_CHARS)
    return 0


def print_excerpt(rows, budget):
    remaining = budget
    reserve = len(TRUNCATED) + 1
    for path, number, value in rows:
        prefix = f'{path}:{number} '
        available = remaining - len(prefix) - 1 - reserve
        if available < 1:
            if remaining == budget:
                raise ValueError('文件路径超过输出预算，无法显示完整引用')
            print(TRUNCATED)
            return
        print(prefix + value[:available])
        if len(value) > available:
            print(TRUNCATED)
            return
        remaining -= len(prefix) + len(value) + 1


def read(base, project, relative, start, count):
    part = Path(relative)
    scope = base.relative_to(project)
    if (not part.is_relative_to(scope) or (scope == Path('knowledge') and private_or_snapshot(part.relative_to(scope)))
            or part.suffix.lower() != '.md'
            or any(p.startswith('.') for p in part.parts)):
        raise ValueError('请选择本次查询范围内的 Markdown 条目')
    path = project / part
    if path.resolve(strict=True) != path or not path.is_file():
        raise ValueError('请选择实际 Markdown 文件，路径中不能含符号链接')
    with path.open(encoding='utf-8-sig') as stream:
        window = islice(stream, start - 1, start - 1 + count)
        first = next(window, None)
        if first is None:
            raise ValueError(f'指定行 {start} 超出文件范围')
        lines = enumerate(chain([first], window), start)
        print_excerpt(((part.as_posix(), i, line.rstrip('\n')) for i, line in lines), READ_CHARS)


def handoff_directory(project, selector):
    # Use exactly the same accepted versions and ambiguity rules as product handoff.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'hlpm'))
    from version import discover, resolve_version
    if selector == 'current':
        pointer = pointer_target(project, pointer_file(project))
        target = pointer.resolve(strict=True)
        source_dir = pointer.parent
        package = resolve_version(project, discover(project), str(source_dir))
        if target != package / 'prd.md' or not target.is_file() or (source_dir / 'prd.md').is_symlink():
            raise ValueError('当前交接包指针须指向版本内实际的 prd.md')
        return package
    return resolve_version(project, discover(project), selector)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', help='项目根目录；项目启动检查和初始化须显式指定')
    commands = parser.add_subparsers(dest='command', required=True)
    check = commands.add_parser('check-project', help='只读检查项目 AGENTS.md 和长期知识库')
    init = commands.add_parser('init-project', help='补充用户已同意添加的缺项')
    for command in (check, init):
        source = command.add_mutually_exclusive_group()
        source.add_argument('--tool-agents', type=Path, metavar='PATH',
                            help='指定当前开发工具实际生效的全局 AGENTS.md，默认检查 Codex 配置')
        source.add_argument('--no-tool-agents', action='store_true', help='当前工具没有全局 AGENTS.md')
    init.add_argument('--add', choices=('agents', 'knowledge'), action='append', required=True,
                      help='只添加指定项目，可重复传入')
    find = commands.add_parser('search', help='按关键词查询当前知识库')
    find.add_argument('query')
    find.add_argument('--limit', type=int, default=3, metavar='1..10')
    view = commands.add_parser('read', help='从指定行读取 Markdown 原文')
    view.add_argument('path')
    view.add_argument('line', type=int)
    view.add_argument('--lines', type=int, default=8, metavar='1..40')
    audit = commands.add_parser('check-sources', help='只读核对知识条目的本地来源，列出待复核项')
    audit.add_argument('--since', metavar='提交', help='同时检查自上次核验提交以来变化的来源')
    audit.add_argument('--source', action='append', default=[], metavar='NAME=DIR',
                       help='为本次核验显式绑定证据根，可重复指定')
    for command in (find, view):
        command.add_argument('--handoff', nargs='?', const='current', metavar='版本或目录',
                             help='限定到当前交接包，亦可显式指定版本或版本目录')
    args = parser.parse_args()
    try:
        if args.command in ('check-project', 'init-project'):
            if not (args.root and args.root.strip()):
                parser.error('项目启动检查和初始化须用 --root 指定目标项目')
            return project_setup(Path(args.root).resolve(strict=True), getattr(args, 'add', ()),
                                 markdown_files, args.tool_agents, args.no_tool_agents)
        project = Path(args.root or Path.cwd()).resolve(strict=True)
        base = handoff_directory(project, args.handoff) if getattr(args, 'handoff', None) else project / 'knowledge'
        if base.is_symlink() or not base.is_dir():
            raise ValueError('项目中缺少实际的 knowledge/ 目录')
        if args.command == 'check-sources':
            return check_sources(project, markdown_files(base), args.since, args.source)
        if args.command == 'search':
            if not 1 <= args.limit <= 10:
                raise ValueError('--limit 必须在 1 到 10 之间')
            return search(base, project, args.query, args.limit)
        if args.line < 1 or not 1 <= args.lines <= 40:
            raise ValueError('行号须为正数，--lines 必须在 1 到 40 之间')
        read(base, project, args.path, args.line, args.lines)
    except (OSError, UnicodeError, sqlite3.Error, ValueError) as exc:
        print(f'知识库错误：{exc}', file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
