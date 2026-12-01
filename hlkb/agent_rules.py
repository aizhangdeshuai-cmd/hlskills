"""Recognize and render the shared project rules from one canonical Markdown list."""
from functools import lru_cache
from pathlib import Path
import re
import unicodedata

if __package__:
    from .source_check import markdown_lines
else:
    from source_check import markdown_lines


TEMPLATE = Path(__file__).with_name('templates') / 'agent-rules.md'
LIST_MARK = re.compile(r'^ {0,3}(?:\d+[.)、]|[-*+])[ \t]+')


@lru_cache(maxsize=1)
def rule_lines():
    lines = TEMPLATE.read_text(encoding='utf-8').splitlines()
    if len(lines) != 12 or any(not line.startswith(f'{n}. **') for n, line in enumerate(lines, 1)):
        raise ValueError('十二条协作规则模板缺项或编号有误')
    return lines


def normalized(text):
    text = unicodedata.normalize('NFKC', text).casefold()
    return ''.join(ch for ch in text if ch.isalnum() or ch in '=<>≠!')


def list_lines(text):
    """Unwrap Markdown list markers and their continuation indentation before parsing."""
    indent = 0
    for line in text.splitlines():
        marker = LIST_MARK.match(line)
        if marker:
            indent = marker.end()
            line = line[indent:]
        elif indent and line.startswith(' ' * indent):
            line = line[indent:]
        elif line.strip():
            indent = 0
        yield line


def missing_rules(text):
    parts = []
    boundaries = {0}
    end = 0
    for _, prose, _ in markdown_lines(enumerate(list_lines(text))):
        # Exclude examples and keep their hidden content from joining unrelated fragments.
        part = '\0' if prose is None else normalized(prose)
        parts.append(part)
        end += len(part)
        boundaries.add(end)
    visible = ''.join(parts)
    missing = []
    for number, line in enumerate(rule_lines(), 1):
        _, title, body = line.split('**', 2)
        rule = f'(?:{normalized(title)})?{normalized(body)}'
        if not any(m.start() in boundaries and m.end() in boundaries for m in re.finditer(rule, visible)):
            missing.append(number)
    return missing


def render_rules(numbers):
    selected = set(numbers)
    return '\n'.join(line for n, line in enumerate(rule_lines(), 1) if n in selected)
