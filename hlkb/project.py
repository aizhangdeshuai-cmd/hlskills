"""Inspect the target project's two entry points and fill only explicitly selected gaps."""
import json
import os
from pathlib import Path
import stat

if __package__:
    from .agent_rules import missing_rules, render_rules
else:
    from agent_rules import missing_rules, render_rules


RULE_EXAMPLES = 'examples/agent-rule-examples.md'

STARTERS = {
    'agents': """# 项目协作约定

修改前，核对目标模块已有的实现、业务规则和验证方式。项目已有知识库时，按本次任务检索相关条目，引用适用版本和证据。

## 🚨 完成前自检

运行与本次改动对应的验证，说明结果与未验证项。已启用知识库时，将变化的项目事实更新到原有条目。提交项目代码时，默认将 `knowledge/` 中可入库的新增、修改、改名和删除一并提交，遵守用户指定的排除范围。
""",
    'knowledge': """# 项目知识库

在本页或已有模块条目记录已确认的业务规则、技术决策和修复经验。每条附适用范围与来源，有模块明细时在本页链接原文。提交代码时，此目录中的正式条目和引用附件默认随代码一并入库。
""",
}


def has_content(stream):
    stream.seek(0)
    first = stream.read(2048).removeprefix('\ufeff')
    return bool(first.strip()) or any(chunk.strip() for chunk in iter(lambda: stream.read(2048), ''))


def file_state(path, root):
    if path.is_symlink():
        # An existing AGENTS.md may legitimately reference another rules file in this project.
        if path != root / 'AGENTS.md' or not path.resolve(strict=True).is_relative_to(root):
            raise ValueError(f'{path.name} 为链接，请核对其实际位置')
    elif not path.exists():
        return 'missing'
    if not path.is_file():
        raise ValueError(f'{path.name} 须为普通 Markdown 文件')
    with path.open(encoding='utf-8') as stream:
        if has_content(stream):
            return 'present'
    if path.is_symlink() or path.stat().st_nlink > 1:
        raise ValueError(f'{path.name} 为空且与其他路径共享，请核对后补充')
    return 'empty'


def inspect_item(root, item, markdown_files):
    path = root / ('AGENTS.md' if item == 'agents' else 'knowledge/README.md')
    relative = path.relative_to(root).as_posix()
    try:
        if item == 'agents':
            state = file_state(path, root)
        elif path.parent.is_symlink():
            raise ValueError('knowledge/ 为符号链接，请核对实际知识库位置')
        elif not path.parent.exists():
            state = 'missing'
        elif not path.parent.is_dir():
            raise ValueError('knowledge 路径已被普通文件占用')
        else:
            state = file_state(path, root)
            if state != 'present':
                problem = None
                for candidate, _ in markdown_files(path.parent):
                    if candidate == path:
                        continue
                    try:
                        if file_state(candidate, root) == 'present':
                            return {'status': 'present', 'path': candidate.relative_to(root).as_posix()}
                    except (OSError, ValueError) as exc:
                        problem = f'{candidate.relative_to(root)}：{exc}'
                if problem:
                    raise ValueError(problem)
                state = 'empty'
        return {'status': state, 'path': relative}
    except (OSError, ValueError, RuntimeError) as exc:
        return {'status': 'blocked', 'path': relative, 'reason': str(exc)}


def tool_rules_file(explicit, disabled):
    if disabled:
        return None, ''
    home = Path(os.environ.get('CODEX_HOME') or Path.home() / '.codex')
    candidates = [explicit.expanduser()] if explicit else [home / 'AGENTS.override.md', home / 'AGENTS.md']
    for path in candidates:
        try:
            mode = path.stat().st_mode
        except FileNotFoundError:
            if explicit or path.is_symlink():
                raise ValueError(f'开发工具规则文件不存在或链接失效：{path}')
            continue
        if not stat.S_ISREG(mode):
            raise ValueError(f'开发工具规则路径须为普通文件：{path}')
        try:
            text = path.read_text(encoding='utf-8-sig')
        except (OSError, UnicodeError) as exc:
            raise ValueError(f'无法读取开发工具规则文件 {path}：{exc}') from exc
        if text.strip() or explicit:
            return path, text
    return None, ''


def inspect_rules(root, entry, tool_agents, no_tool_agents):
    details = {'examples': str(Path(__file__).resolve().parent / RULE_EXAMPLES)}
    try:
        source, global_text = tool_rules_file(tool_agents, no_tool_agents)
        details['tool_path'] = str(source) if source else None
        if not missing_rules(global_text):
            return {**details, 'status': 'inherited', 'missing': []}
        if entry['status'] == 'blocked':
            raise ValueError(entry['reason'])
        path = root / entry['path']
        existing = path.read_text(encoding='utf-8-sig') if entry['status'] == 'present' else ''
        missing = missing_rules(existing)
        if missing and entry['status'] in ('present', 'empty'):
            if path.is_symlink() or path.stat().st_nlink > 1 or (source and path.samefile(source)):
                raise ValueError(f'{path} 与其他规则文件共享，请指定可独立补充的项目文件')
        return {**details, 'status': 'incomplete' if missing else 'project', 'missing': missing}
    except (OSError, ValueError, RuntimeError) as exc:
        return {**details, 'status': 'blocked', 'reason': str(exc)}


def agents_append(existing, inherited):
    """Build only the additional text; existing project instructions stay byte-for-byte intact."""
    blocks = [] if existing.removeprefix('\ufeff').strip() else [STARTERS['agents'].rstrip()]
    missing = [] if inherited else missing_rules(existing)
    if missing:
        blocks.append('## 工程协作规则\n\n' + render_rules(missing).rstrip())
        if RULE_EXAMPLES not in existing:
            blocks.append(f'遇到具体取舍时，按规则编号查阅 hlkb 技能目录中的 `{RULE_EXAMPLES}`，对照反例与做法。')
    if not blocks:
        return ''
    newline = '\r\n' if '\r\n' in existing else '\n'
    separator = ''
    if existing:
        separator = newline if existing.endswith(('\n', '\r')) else newline * 2
    text = separator + ('\n\n'.join(blocks) + '\n').replace('\n', newline)
    if missing and missing_rules(existing + text):
        raise ValueError('AGENTS.md 的 Markdown 结构会隐藏补充的规则，请先核对正文')
    return text


def fill_item(path, item, inherited):
    """Decide what is still missing under the lock, preserving concurrent additions."""
    flags = os.O_RDWR | os.O_CREAT | os.O_APPEND | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
    if os.open in os.supports_dir_fd:
        parent = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fd = os.open(path.name, flags, 0o666, dir_fd=parent)
        finally:
            os.close(parent)
    else:
        if path.resolve() != path:
            raise ValueError(f'{path} 为链接，无法初始化')
        fd = os.open(path, flags, 0o666)
    with os.fdopen(fd, 'r+', encoding='utf-8', newline='') as stream:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError(f'{path} 须为独立的普通文件')
        if os.name == 'nt':
            import msvcrt
            stream.seek(0)
            msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_EX)
        stream.seek(0)
        if item == 'agents':
            text = agents_append(stream.read(), inherited)
            if not text:
                return False
        else:
            if has_content(stream):
                return False
            text = ('\n' if stream.tell() else '') + STARTERS[item]
        stream.seek(0, os.SEEK_END)
        stream.write(text)
        return True


def project_setup(root, selected, markdown_files, tool_agents=None, no_tool_agents=False):
    if not root.is_dir():
        raise ValueError('请选择实际的目标项目目录')
    result = {item: inspect_item(root, item, markdown_files) for item in STARTERS}
    result['agents']['rules'] = inspect_rules(root, result['agents'], tool_agents, no_tool_agents)
    rules = result['agents']['rules']
    selected = tuple(dict.fromkeys(selected))
    checked = selected or tuple(STARTERS)
    failed = any(result[item]['status'] == 'blocked' for item in checked) or (
        'agents' in checked and rules['status'] == 'blocked')
    if selected and not failed:
        for item in selected:
            entry = result[item]
            if entry['status'] == 'present' and (item != 'agents' or rules['status'] != 'incomplete'):
                continue
            path = root / entry['path']
            try:
                if item == 'knowledge':
                    path.parent.mkdir(exist_ok=True)
                wrote = fill_item(path, item, rules['status'] == 'inherited')
                result[item] = inspect_item(root, item, markdown_files)
                if wrote:
                    result[item]['written'] = True
                if result[item]['status'] != 'present':
                    raise ValueError('写入后未找到有效条目，请检查目标目录')
                if item == 'agents':
                    verified = inspect_rules(root, result[item], tool_agents, no_tool_agents)
                    result[item]['rules'] = verified
                    if verified['status'] not in ('inherited', 'project'):
                        raise ValueError(verified.get('reason', '写入后仍有缺少的规则，请重新检查'))
            except (OSError, ValueError) as exc:
                result[item].update(status='blocked', reason=str(exc))
                failed = True
                break
    print(json.dumps(result, ensure_ascii=False))
    return 2 if failed else 0
