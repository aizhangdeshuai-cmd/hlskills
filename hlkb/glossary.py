"""Resolve explicit names in the project's glossary tables."""
from collections import defaultdict
import re

if __package__:
    from .source_check import visible_lines
else:
    from source_check import visible_lines


STANDARD = {'标准词', '标准名称', '标准名', '标准术语', '术语'}
ALIASES = {'别名', '同义词', '弃用叫法', '同义词/弃用叫法', '常用别名'}
CODE = {'代码', '代码名', '代码名称', '代码命名', '代码标识', '代码标识符', '变量/函数命名', '文件命名', '表/字段'}
VERSION = re.compile(r'v\d+(?:\.\d+)*')
WORDS = re.compile(r'[\w/#.{][\w./:{}#-]*')


def query_spans(phrase):
    # Separate a Latin identifier immediately followed by Chinese text as well.
    for chunk in re.finditer(r'[\u3400-\u9fff]+|[^\u3400-\u9fff]+', phrase):
        for word in WORDS.finditer(chunk[0]):
            yield chunk.start() + word.start(), chunk.start() + word.end()


def names(cell, column):
    for item in re.split(r'[,，、;；]|\s+/\s+', cell):
        item = re.sub(r'[（(](?:已)?(?:弃用|停用)[)）]\s*$', '', item).strip()
        if column in CODE:
            item = re.sub(r'(?<=`)[ \t]*(?:表|字段)$', '', item)
        item = item.strip(' "`\'“”‘’').casefold()
        if re.search(r'\w', item) and item not in {'无', '暂无', 'n/a'} and not VERSION.fullmatch(item):
            yield item


def vocabulary(body):
    concepts = defaultdict(set)
    header = previous = []
    previous_line = -1
    for number, line in visible_lines(enumerate(body.splitlines())):
        if number != previous_line + 1:
            header = previous = []
        previous_line = number
        cells = line.strip().removeprefix('|').removesuffix('|')
        row = ([cell.strip().strip('*') for cell in re.split(r'(?<!\\)\|', cells)]
               if '|' in line and not line.startswith(('    ', '\t')) else [])
        if row and all(re.fullmatch(r':?-{3,}:?', cell) for cell in row):
            header = previous if len(previous) == len(row) else []
        elif not row:
            header = []
        elif header and len(row) == len(header):
            standard = [term for key, value in zip(header, row) if key in STANDARD for term in names(value, key)]
            if len(standard) == 1:
                terms = concepts[standard[0]]
                terms.add(standard[0])
                for key, value in zip(header, row):
                    if key in ALIASES or key in CODE:
                        terms.update(names(value, key))
        previous = row

    owners = defaultdict(set)
    for canonical, terms in concepts.items():
        for term in terms:
            owners[term].add(canonical)
    # Keep ambiguous phrases recognizable so their component words cannot trigger a different mapping.
    alternatives = {name: () for name, keys in owners.items() if len(keys) > 1}
    for terms in concepts.values():
        unique = tuple(sorted(term for term in terms if len(owners[term]) == 1))
        if len(unique) > 1:
            alternatives.update(dict.fromkeys(unique, unique))
    return alternatives


def expand_query(body, phrase):
    """Group a whole glossary name (possibly several words) as one search condition."""
    vocabulary_by_name = vocabulary(body)
    if not vocabulary_by_name:
        return {}
    spans = list(query_spans(phrase))
    groups = {}
    index = 0
    while index < len(spans):
        start, end = spans[index]
        for last in range(len(spans) - 1, index - 1, -1):
            name = phrase[start:spans[last][1]]
            if name in vocabulary_by_name:
                words = [phrase[a:b] for a, b in spans[index:last + 1]]
                if vocabulary_by_name[name] and not any(VERSION.fullmatch(word) for word in words):
                    groups[name] = vocabulary_by_name[name]
                else:
                    groups.update((word, (word,)) for word in words)
                index = last + 1
                break
        else:
            word = phrase[start:end]
            groups[word] = (word,)
            index += 1
    return groups if any(len(terms) > 1 for terms in groups.values()) else {}
