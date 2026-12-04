"""The project knowledge layout and the two supported locations for its handoff pointer."""
import os
import posixpath
from pathlib import Path
import re
from urllib.parse import unquote

if __package__:
    from .source_check import markdown_links, reference_definitions, visible_lines
else:
    from source_check import markdown_links, reference_definitions, visible_lines


# Directory names are relative to knowledge/. Each tracked category has an overview
# so that a fresh checkout keeps the navigation usable even before the first entry.
CATEGORIES = {
    'doc/user': '用户手册和操作说明',
    'standards': '开发规范，含编码、接口、数据、安全、提交与项目示例',
    'design': '设计规范，含组件、视觉、交互与页面状态',
    'architecture': '系统边界、模块职责、依赖关系与数据流',
    'security': '角色权限、敏感数据处理与审计要求',
    'pitfalls': '踩坑记录，含触发条件、根因、修复和防再发措施',
    'test': '测试资料统一入口',
    'test/standards': '测试规范和准入退出条件',
    'test/cases': '按模块长期维护的全部测试用例',
    'test/reports': '每轮测试报告与验收结论',
    'api': '项目实际提供的接口契约，含请求、响应、鉴权与错误处理',
    'db': '数据库表、字段、索引与迁移',
    'enums': '枚举值及业务含义',
    'adr': '技术决策及被替代决定的历史',
    'state-machines': '业务状态与转换规则',
    'error-codes': '错误码、触发条件与处理方式',
    'events': '异步消息与事件契约，含触发条件及订阅方',
    'integrations': '外部系统集成、对接契约与异常处理',
    'ops': '环境配置、部署回滚、监控告警与故障处置',
    'releases': '版本变更、兼容要求、已知问题与发布复盘',
}
INDEX_ENTRIES = {'glossary.md': '业务术语、别名与代码名称', 'doc/prd.md': '跨版本需求索引及当前交接包',
                 **{f'{directory}/README.md': description for directory, description in CATEGORIES.items()}}
LOCAL_EVIDENCE = 'test/evidence'
IGNORE_RULE = f'/{LOCAL_EVIDENCE}/'
POINTER_LINE = re.compile(r'\[当前交接包\]\(([^)\n]*)\)[ \t]*')
MAINTENANCE_COLUMNS = {'负责人': 'owner', '维护人': 'owner', 'owner': 'owner',
                       '现行版本': 'version', '当前版本': 'version', '版本': 'version', 'version': 'version'}


def private_or_snapshot(relative):
    """Paths relative to knowledge/ reserved for raw evidence or numbered packages."""
    parts = relative.parts
    return (tuple(name.casefold() for name in parts[:2]) == ('test', 'evidence')
            or (len(parts) >= 2 and parts[0].casefold() == 'doc' and
                re.fullmatch(r'v[1-9][0-9]*', parts[1]) is not None))


def pointer_file(project):
    canonical = project / 'knowledge/doc/prd.md'
    if canonical.exists() or canonical.is_symlink():
        return canonical
    return project / 'knowledge/prd.md'


def pointer_entry(body, legacy):
    links = [(number, match[1]) for number, line in visible_lines(enumerate(body.splitlines(), 1))
             if (match := POINTER_LINE.fullmatch(line))]
    prefixes = r'(?:doc/|\.\./docs/)' if legacy else r'(?:\.\./\.\./docs/)?'
    if len(links) == 1 and re.fullmatch(prefixes + r'v[1-9][0-9]*/prd\.md', links[0][1]):
        return links[0]


def pointer_target(project, index):
    if index.resolve() != index or not index.is_file():
        raise ValueError('缺少有效的交接包索引，可用 --handoff 指定版本目录')
    entry = pointer_entry(index.read_text(encoding='utf-8-sig'), index.parent == project / 'knowledge')
    if not entry:
        raise ValueError(f'请在 {index.relative_to(project)} 单独一行标出唯一的当前交接包，或用 --handoff 指定版本目录')
    return index.parent / entry[1]


def navigation_metadata(existing):
    lines = list(visible_lines(enumerate(existing.splitlines())))
    definitions = reference_definitions(lines)

    def targets_in(text):
        return {posixpath.normpath(unquote(re.split(r'[#?]', link, 1)[0])).removesuffix('/README.md')
                for link in markdown_links(text, definitions, images=False)}

    linked = set()
    metadata = {}
    header = []
    for number, line in lines:
        if number in definitions.lines:
            continue
        targets = targets_in(line)
        linked.update(targets)
        cells = [cell.strip() for cell in re.split(r'(?<!\\)\|', line.strip().strip('|'))]
        names = [cell.strip('*` ').casefold() for cell in cells]
        if len(cells) > 1 and any(cell in MAINTENANCE_COLUMNS for cell in names):
            header = [MAINTENANCE_COLUMNS.get(cell, cell) for cell in names]
            continue
        owner = version = ''
        if len(cells) < 2:
            header = []
            # Older bullet lists sometimes label the fields next to the category link.
            fields = dict(re.findall(r'(负责人|现行版本)[：:]\s*(.*?)(?=\s*(?:[，,；;。]|负责人[：:]|现行版本[：:]|$))',
                                     line))
            owner, version = fields.get('负责人', ''), fields.get('现行版本', '')
        elif header:
            fields = dict(zip(header, cells))
            owner, version = fields.get('owner', ''), fields.get('version', '')
            category = next((fields[key] for key in ('分类入口', '分类', '目录', '入口', 'category')
                             if key in fields), cells[0])
            # Links in the description or owner cell do not identify the owner of their targets.
            targets = targets_in(category)
            # An already linked category gets a plain path in its supplemental row.
            if not targets and '分类入口' in fields:
                targets = {category.removesuffix('/README.md')}
        elif len(cells) == 3 and re.fullmatch(r'v[0-9][\w.-]*', cells[2], re.I):
            # Older project indexes have compact rows: | category link | owner | vN |.
            owner, version = cells[1:]
            targets = targets_in(cells[0])
        owner = owner if owner.strip(' -—') else ''
        version = version if version.strip(' -—') else ''
        for target in targets:
            previous = metadata.get(target, ('', ''))
            metadata[target] = (owner or previous[0], version or previous[1])
    return linked, metadata


def index_append(existing):
    linked, metadata = navigation_metadata(existing)
    rows = []
    for name, description in INDEX_ENTRIES.items():
        directory = name.removesuffix('/README.md')
        owner, version = metadata.get(directory, ('', ''))
        if directory not in linked or not (owner and version):
            entry = name if directory in linked else f'[{name}]({name})'
            rows.append(f"| {entry} | {description} | {owner or '待指定'} | {version or '待确认'} |")
    if not rows:
        return ''
    heading = '## 分类入口' if existing.lstrip('\ufeff').strip() else '# 项目知识库'
    table = '| 分类入口 | 内容 | 负责人 | 现行版本 |\n|---|---|---|---|'
    text = (heading + '\n\n' + table + '\n' + '\n'.join(rows) + '\n')
    if existing:
        text = ('\n' if existing.endswith(('\n', '\r')) else '\n\n') + text
    visible = {line for _, line in visible_lines(enumerate((existing + text).splitlines()))}
    if not set(rows).issubset(visible):
        raise ValueError('knowledge/README.md 中未结束的 Markdown 区块会隐藏新增导航，请先核对原文')
    return text.replace('\n', '\r\n') if '\r\n' in existing else text


def starter_files(project):
    kb = project / 'knowledge'
    files = {
        'README.md': None,  # Filled by index_append under the file lock.
        'glossary.md': ('# 业务术语表\n\n| 标准名称 | 定义 | 别名 | 代码名称 | 来源 |\n'
                        '|---|---|---|---|---|\n'),
        'doc/prd.md': ('# 跨版本需求索引\n\n实际版本目录保存该版技术方案、PRD、原型、用例及交接材料。'
                       '确认当前包后，单独一行填写 `[当前交接包](vN/prd.md)`，将 N 替换为实际版本号。\n\n'
                       '| 版本 | 需求范围 | 生效状态 | 版本材料 |\n|---|---|---|---|\n'),
    }
    legacy = kb / 'prd.md'
    # The starter is used only if the destination is still missing or blank at write time.
    canonical = kb / 'doc/prd.md'
    if (legacy.is_file() and not legacy.is_symlink() and canonical.resolve() == canonical
            and (not canonical.exists() or (canonical.is_file() and not canonical.read_text(encoding='utf-8-sig').strip()))):
        files['doc/prd.md'] += '\n[历史需求索引](../prd.md)\n'
        try:
            target = pointer_target(project, legacy)
        except ValueError:
            files['doc/prd.md'] += '\n旧索引缺少唯一有效指针，请核对当前包。\n'
        else:
            relative = Path(os.path.relpath(target, kb / 'doc')).as_posix()
            files['doc/prd.md'] += f'\n[当前交接包]({relative})\n'
    files.update({f'{directory}/README.md': f'# {description}\n' for directory, description in CATEGORIES.items()})
    files['test/README.md'] += ('\n[测试规范](standards/README.md) · [长期用例](cases/README.md) · '
                                '[测试报告](reports/README.md)\n\n`evidence/` 仅存本地原始截图和录屏。\n')
    return files
