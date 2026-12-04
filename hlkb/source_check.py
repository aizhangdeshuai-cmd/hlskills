"""Read-only checks for explicit local citations in knowledge Markdown."""
import os
from pathlib import Path
import re
import subprocess
from typing import NamedTuple
from urllib.parse import unquote

if __package__:
    from .evidence_paths import check_evidence_line, evidence_sources, project_file
else:
    from evidence_paths import check_evidence_line, evidence_sources, project_file


# Keep unmarked prose, API routes, placeholders and commands out of the path grammar.
FILE = r'(?:\.{1,2}/)*(?:[\w.-]+/)*[\w.-]+\.[A-Za-z][A-Za-z0-9]*'
LOCATION = r'(?::L?|#L|[ \t]+L)(\d+)(?:-L?(\d+))?'
LABEL = r'(?:来源|出处|证据|\bsource\b|\bevidence\b)[ \t*:：]*'
# Legacy templates kept the section title or list of clauses inside the file's code span.
SECTION = r'[ \t]+§[^\n]+'
CITATION = re.compile(r'(?P<file>' + FILE + r')(?:(?P<location>' + LOCATION + r')|' + SECTION + r')?')
ALIAS = r'[a-zA-Z][a-zA-Z0-9_-]*//'
NAMED = re.compile(r'(?P<name>' + ALIAS + r'[\w./ -]+)(?::(?P<line>\d+)(?:#(?P<symbol>[\w.$-]+))?)?')
DEFINITION = re.compile(r' {0,3}\[(?!\^)([^\[\]\n]+)\]:[ \t]*(.*)')
DESTINATION = re.compile(r"""(?:<([^>\n]+)>|([^\s<>]+))(?:[ \t]+(?:"[^"]*"|'[^']*'|\([^()]*\)))?[ \t]*""")
LINK = (r'(?<!\\)(?P<image>!?)\[(?P<caption>[^\[\]\n]*)\]'
        r'(?:\(\s*(?:<(?P<angle>[^>\n]+)>|(?P<link>[^()\s]+))(?:\s+"[^"\n]*")?\s*\)'
        r'|\[(?P<ref>[^\]\n]*)\])?')
TOKEN = re.compile(
    LINK +
    r'|(?:https?://|\w+://|mailto:|//)\S+'
    r'|(?:' + LABEL + r'|(?<![\w/:]))(?P<named>' + ALIAS + r'[\w./-]+(?::\d+(?:#[\w.$-]+)?)?)'
    r'|(?P<label>' + LABEL + r')?(?P<ticks>`+)(?P<code>[^`]+?)(?P=ticks)(?P<after>[ \t]+L\d+(?:-L?\d+)?)?'
    r'|' + LABEL + r'(?P<labelled>' + FILE + r'(?:' + LOCATION + r')?)'
    r'|(?<![\w/.:~])(?P<located>' + FILE + LOCATION + r')', re.I)
SCHEME = re.compile(r'^[A-Za-z][A-Za-z0-9+.-]*:')


class NamedEvidence(NamedTuple):
    name: str
    line: str
    symbol: str


COMMENT_OR_CODE = re.compile(r'(?<!`)(`+)(?!`).*?(?<!`)\1(?!`)|<!--')


def markdown_lines(numbered_lines, marker_text_for=None):
    """Yield (line number, structural prose or None, searchable text) without renumbering."""
    fence = ''
    comment = False
    for number, line in numbered_lines:
        if fence:
            if re.fullmatch(r' {0,3}' + fence[0] + '{' + str(len(fence)) + r',}\s*', line):
                fence = ''
            yield number, None, '' if marker_text_for and '<!--' in line else line
            continue
        marker = re.match(r'^ {0,3}(`{3,}|~{3,})', line)
        if marker and not comment:
            fence = marker[1]
            yield number, None, line
            continue
        if not comment and line.startswith(('    ', '\t')):
            yield number, None, '' if marker_text_for and '<!--' in line else line
            continue
        if not comment and '<!--' not in line:
            yield number, line, line
            continue
        lookup = marker_text_for(line) if marker_text_for and not comment else ''
        visible = []
        while line:
            if comment:
                _, end, line = line.partition('-->')
                comment = not end
            else:
                start = COMMENT_OR_CODE.search(line)
                if not start:
                    visible.append(line)
                    break
                if start[1]:
                    visible.append(line[:start.end()])
                else:
                    visible.append(line[:start.start()])
                    comment = True
                line = line[start.end():]
        prose = ''.join(visible)
        yield number, prose, prose.rstrip() + ' ' + lookup if lookup else prose


def visible_lines(numbered_lines):
    for number, prose, _ in markdown_lines(numbered_lines):
        if prose is not None:
            yield number, prose


class ReferenceDefinitions(NamedTuple):
    targets: dict
    lines: set


def reference_definitions(visible_rows):
    targets, lines = {}, set()
    pending = None
    for number, line in visible_rows:
        text = line.rstrip('\r\n')
        definition = DEFINITION.fullmatch(text)
        if definition:
            label, destination = definition.groups()
            first = number
            if not destination.strip():
                pending = (label, first)
                continue
        elif pending and number == pending[1] + 1:
            label, first = pending
            destination = text.lstrip(' ')
        else:
            pending = None
            continue
        pending = None
        match = DESTINATION.fullmatch(destination)
        if match:
            targets.setdefault(' '.join(label.split()).casefold(), match[1] or match[2])
            lines.update((first, number))
    return ReferenceDefinitions(targets, lines)


def citation_tokens(line, definitions):
    """Consume brackets as Markdown links only when their reference is defined."""
    position = 0
    while token := TOKEN.search(line, position):
        position = token.end()
        target = token['angle'] or token['link']
        if target is None and token['caption'] is not None:
            label = token['ref'] or token['caption']
            target = definitions.targets.get(' '.join(label.split()).casefold())
            if target is None:
                # Plain brackets may contain a source citation or precede a real link.
                position = token.start('caption')
                continue
        yield token, target


def markdown_links(line, definitions, *, images=True):
    for token, target in citation_tokens(line, definitions):
        if target is not None and (images or not token['image']):
            yield target


def references(project, article, line, definitions):
    for token, link in citation_tokens(line, definitions):
        if link is not None:
            if link.startswith(('#', '/', '?')) or SCHEME.match(link):
                continue
            target, _, fragment = link.partition('#')
            name = unquote(target.split('?', 1)[0])
            anchor = re.fullmatch(r'L(\d+)(?:-L?(\d+))?', fragment)
            yield link, article.parent / name, anchor.groups() if anchor else ()
        else:
            value = token['named'] or token['labelled'] or token['located'] or token['code']
            if not value:
                continue
            value += token['after'] or ''
            for item in value.split('；'):
                item = item.strip()
                named = NAMED.fullmatch(item)
                if named:
                    yield item, NamedEvidence(*named.groups()), ()
                    continue
                match = CITATION.fullmatch(item)
                if not match or ('/' not in item and not (match['location'] or token['label'] or token['labelled'])):
                    continue
                if '...' in Path(match['file']).parts:
                    continue
                yield item, project / match['file'], match.groups()[2:] if match['location'] else ()


def source_issue(project, path, lines, changes, counts):
    resolved = path.resolve()
    if not resolved.is_relative_to(project):
        return '指向项目外，未读取'
    relative = Path(os.path.normpath(path)).relative_to(project)
    change = None if changes is None else changes.get(relative) or changes.get(resolved.relative_to(project))
    if not resolved.exists():
        return '来源不存在，可能已删除或改名' + (f'（{change}）' if change else '')
    if lines:
        if not resolved.is_file():
            return '行号须指向普通文件'
        if resolved not in counts:
            with resolved.open(encoding='utf-8', errors='replace') as stream:
                counts[resolved] = sum(1 for _ in stream)
        first, last = (int(line or lines[0]) for line in lines)
        if not 1 <= first <= last <= counts[resolved]:
            return f'行号越界或范围无效（来源共 {counts[resolved]} 行）'
    return change


def issues_for_lines(project, article, numbered_lines, *, definitions, changes=None, counts=None, sources=None,
                     evidence_lengths=None):
    """Yield (article line number, original citation, reason) for visible local references."""
    counts = {} if counts is None else counts
    evidence_lengths = {} if evidence_lengths is None else evidence_lengths
    for number, line in visible_lines(numbered_lines):
        if number in definitions.lines:
            continue
        for reference, path, lines in references(project, article, line, definitions):
            try:
                if isinstance(path, NamedEvidence):
                    if sources is None:
                        sources = evidence_sources(project, ())
                    target = project_file(sources, path.name)
                    if path.line is not None:
                        check_evidence_line(target, int(path.line), path.symbol, evidence_lengths)
                    reason = None
                    if changes is not None:
                        reason = (changes.get(target.relative_to(project)) if target.is_relative_to(project)
                                  else '项目的 --since 基线未覆盖此外仓，请按外仓版本复核')
                        if not reason and Path('knowledge/hllegacy-sources.json') in changes:
                            reason = '证据根清单已修改，请复核来源映射'
                else:
                    reason = source_issue(project, path, lines, changes, counts)
            except FileNotFoundError:
                reason = '来源不存在，可能已删除或改名'
            except (OSError, RuntimeError, ValueError) as exc:
                reason = f'无法核对来源（{exc}）'
            if reason:
                yield number, reference, reason


def changed_sources(project, since):
    def git(*args):
        result = subprocess.run(['git', '--no-optional-locks', '-C', project, *args], capture_output=True)
        if result.returncode:
            detail = os.fsdecode(result.stderr).strip()
            raise ValueError(f'无法核对 Git 基线 {since!r}：{detail}')
        return result.stdout

    if not since or since.startswith('-'):
        raise ValueError('请提供有效的上次核验提交')
    baseline = git('rev-parse', '--verify', since + '^{commit}').decode('ascii').strip()
    changed = {}
    for reason, args in [('基线之后已提交修改', [baseline, 'HEAD']),
                         ('来源有已暂存修改', ['--cached', 'HEAD']),
                         ('来源有未暂存修改', [])]:
        fields = iter(os.fsdecode(git('diff', '--no-ext-diff', '--relative', '-M', '--name-status', '-z',
                                      *args, '--', '.')).split('\0')[:-1])
        for status in fields:
            path = Path(next(fields))
            if status.startswith('R'):
                new = Path(next(fields))
                changed[path] = f'{reason}，改名为 {new.as_posix()}'
                changed[new] = reason
            else:
                changed[path] = reason
    for name in os.fsdecode(git('ls-files', '--others', '--exclude-standard', '-z', '--', '.')).split('\0')[:-1]:
        changed[Path(name)] = '来源尚未被 Git 跟踪'
    return changed


def check_sources(project, files, since=None, overrides=()):
    sources = evidence_sources(project, overrides)
    changes = changed_sources(project, since) if since is not None else None
    counts, evidence_lengths = {}, {}
    articles = findings = 0
    for article, _ in sorted(files):
        articles += 1
        with article.open(encoding='utf-8-sig') as stream:
            definitions = reference_definitions(visible_lines(enumerate(stream, 1)))
            stream.seek(0)
            for number, reference, reason in issues_for_lines(project, article, enumerate(stream, 1),
                                                              definitions=definitions,
                                                              changes=changes, counts=counts, sources=sources,
                                                              evidence_lengths=evidence_lengths):
                print(f'{article.relative_to(project).as_posix()}:{number} {reference} — {reason}')
                findings += 1
    print(f'已扫描 {articles} 个条目，发现 {findings} 处需复核的本地引用。')
    if since is None:
        print('未指定 --since，仅核对引用路径与行号，未比较来源内容变化。')
    return int(bool(findings))
