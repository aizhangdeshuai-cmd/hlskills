"""Inspect the target project's two entry points and fill only explicitly selected gaps."""
import json
import os
from pathlib import Path
import stat
import subprocess
import shutil

if __package__:
    from .agent_rules import missing_rules, render_rules
    from .layout import (CATEGORIES, IGNORE_RULE, INDEX_ENTRIES, LOCAL_EVIDENCE, index_append,
                         pointer_entry, pointer_file, starter_files)
else:
    from agent_rules import missing_rules, render_rules
    from layout import (CATEGORIES, IGNORE_RULE, INDEX_ENTRIES, LOCAL_EVIDENCE, index_append,
                        pointer_entry, pointer_file, starter_files)


RULE_EXAMPLES = 'examples/agent-rule-examples.md'

PROJECT_ITEMS = ('agents', 'knowledge')
AGENTS_STARTER = """# 项目协作约定

修改前，核对目标模块已有的实现、业务规则和验证方式。项目已有知识库时，按本次任务检索相关条目，引用适用版本和证据。

## 🚨 完成前自检

运行与本次改动对应的验证，说明结果与未验证项。已启用知识库时，将变化的项目事实更新到原有条目。提交项目代码时，默认将 `knowledge/` 中可入库的新增、修改、改名和删除一并提交。本地原始证据位于 `knowledge/test/evidence/`，提交范围遵守项目忽略规则。
"""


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
    blocks = [] if existing.removeprefix('\ufeff').strip() else [AGENTS_STARTER.rstrip()]
    if blocks:
        workflow = Path(__file__).resolve().parent / 'templates/agent-workflows.md'
        blocks.append(workflow.read_text(encoding='utf-8').rstrip())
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


def fill_item(path, item, inherited=False, starter=None):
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
        if item in ('agents', 'index'):
            existing = stream.read()
            text = index_append(existing) if item == 'index' else agents_append(existing, inherited)
            if not text:
                return False
        elif item == 'ignore':
            existing = stream.read()
            lines = existing.splitlines()
            # A later negation may reverse an older copy of the same exclusion.
            effective = next((line for line in reversed(lines)
                              if line == IGNORE_RULE or line.startswith('!')), None)
            if effective == IGNORE_RULE:
                return False
            newline = '\r\n' if '\r\n' in existing else '\n'
            text = (newline if existing and not existing.endswith(('\r', '\n')) else '') + IGNORE_RULE + newline
        else:
            if has_content(stream):
                return False
            text = ('\n' if stream.tell() else '') + starter
        stream.seek(0, os.SEEK_END)
        stream.write(text)
        return True


def knowledge_plan(root):
    directory = root / 'knowledge'
    files = starter_files(root)
    directories = {directory, directory / LOCAL_EVIDENCE}
    for name in files:
        directories.update(parent for parent in (directory / name).parents if parent.is_relative_to(directory))
    for path in directories:
        if path.is_symlink() or (path.exists() and not path.is_dir()):
            raise ValueError(f'{path} 须为项目内的实际目录')
    for name in (*files, '.gitignore'):
        path = directory / name
        file_state(path, root)
        if name == '.gitignore' and path.exists() and path.stat().st_nlink > 1:
            raise ValueError(f'{path} 须为可独立补充的忽略规则文件')
    return directories, files


def fill_knowledge(root, plan):
    directories, files = plan
    created = False
    for path in sorted(directories, key=lambda path: len(path.parts)):
        if not path.exists():
            path.mkdir(exist_ok=True)
            created = True
    directory = root / 'knowledge'
    changed = fill_item(directory / '.gitignore', 'ignore') or created
    for name, starter in files.items():
        path = directory / name
        if name == 'README.md':
            changed = fill_item(path, 'index') or changed
        elif file_state(path, root) != 'present':
            changed = fill_item(path, 'knowledge', starter=starter) or changed
    return changed


def prototype_resources(root, design):
    """Read the design-relative resource names recorded during prototype playback."""
    checks = design / 'checks'
    if checks.resolve() != checks or not checks.is_dir():
        return
    for report in checks.glob('TC-*.json'):
        if not report.stem[3:].isdigit():
            continue
        if report.is_symlink() or not report.is_file():
            raise ValueError(f'{report} 须为项目内的普通原型运行记录')
        try:
            record = json.loads(report.read_text(encoding='utf-8-sig'))
        except ValueError as exc:
            raise ValueError(f'{report} 原型运行记录无法解析：{exc}') from exc
        resources = record.get('resources', {}) if isinstance(record, dict) else None
        if not isinstance(resources, dict):
            raise ValueError(f'{report} 的 resources 须按原型相对路径登记')
        for name in resources:
            relative = Path(name)
            target = design / relative
            resolved = target.resolve()
            if relative.is_absolute() or '..' in relative.parts or design not in resolved.parents:
                raise ValueError(f'{report} 的原型资源须位于 design/ 内：{name}')
            yield resolved.relative_to(root).as_posix()
            if target != resolved:
                link = next(p for p in [target, *target.parents] if p.is_symlink())
                yield link.relative_to(root).as_posix()


def check_knowledge_git(root, entry):
    if not shutil.which('git'):
        entry['evidence'] = {'status': 'unchecked', 'reason': 'Git 未安装，无法核对证据跟踪状态'}
        return True
    git = ['git', '--no-optional-locks', '-C', str(root)]
    worktree = subprocess.run([*git, 'rev-parse', '--is-inside-work-tree'], capture_output=True)
    if worktree.returncode or worktree.stdout.strip() != b'true':
        entry['evidence'] = {'status': 'no-worktree'}
        return True

    def ls_files(*args):
        found = subprocess.run([*git, 'ls-files', '-z', *args], capture_output=True)
        if found.returncode:
            raise ValueError('Git 无法核对知识库文件的跟踪状态')
        return [os.fsdecode(path) for path in found.stdout.split(b'\0') if path]

    scope = f'knowledge/{LOCAL_EVIDENCE}'
    tracked = ls_files('--', scope)
    exposed = ls_files('--others', '--exclude-standard', '--', scope)
    check_ignore = [*git, 'check-ignore', '--no-index']
    checked = subprocess.run([*check_ignore, '-q', '--', scope], capture_output=True)
    if checked.returncode not in (0, 1):
        raise ValueError('Git 无法核对原始证据目录的忽略规则')
    ignored = checked.returncode == 0
    if not ignored and not (root / scope).exists():
        # A clone lacks this local directory. A trailing slash can also match a child
        # wildcard (evidence/*), so accept only a positive directory-only rule here.
        as_directory = subprocess.run([*check_ignore, '-v', '-z', '--stdin'],
                                      input=os.fsencode(scope + '/') + b'\0', capture_output=True)
        if as_directory.returncode not in (0, 1):
            raise ValueError('Git 无法核对缺省证据目录的忽略规则')
        if as_directory.returncode == 0:
            rule = as_directory.stdout.split(b'\0')[2]
            ignored = rule.endswith(b'/') and not rule.startswith(b'!')
    if tracked or exposed or not ignored:
        entry['evidence'] = {'status': 'blocked', 'path': scope, 'ignored': ignored,
                             'tracked': tracked, 'unignored': exposed,
                             'reason': '请核对证据目录的有效忽略规则、已跟踪或可暂存的原件'}
    else:
        entry['evidence'] = {'status': 'ignored'}

    official = {f'knowledge/{name}' for name in ('README.md', '.gitignore', *INDEX_ENTRIES)
                if (root / 'knowledge' / name).is_file()}
    # A tracked homepage can coexist with ignored new reports or cases. Restrict
    # discovery to formal document types and exclude raw evidence at the Git boundary.
    paths = [f':(glob,icase)knowledge/{directory}/**/*.md' for directory in CATEGORIES if directory != 'test']
    paths.append(':(glob,icase)knowledge/test/reports/**/*.json')
    index = pointer_file(root)
    if index.resolve() == index and index.is_file():
        official.add(index.relative_to(root).as_posix())
        current = pointer_entry(index.read_text(encoding='utf-8-sig'), index.parent == root / 'knowledge')
        if current:
            prd = Path(os.path.normpath(index.parent / current[1])).relative_to(root)
            official.add(prd.as_posix())  # A fresh checkout may already be missing the ignored PRD.
            package = prd.parent.as_posix()
            patterns = ('*.md', 'acceptance-plan.json', 'acceptance-sources.sha256', 'analysis/competitive-analysis.md',
                        'design/interaction-check.md', 'design/**/*.html', 'design/**/*.js', 'design/**/*.css',
                        'design/checks/*.steps', 'design/checks/TC-*.json')
            paths.extend(f':(glob,icase){package}/{pattern}' for pattern in patterns)
            official.update(prototype_resources(root, root / package / 'design'))
    for name in ls_files('--others', '--ignored', '--exclude-standard', '--', *paths):
        if not any(part.startswith('.') or part in ('__pycache__', 'node_modules') for part in Path(name).parts):
            official.add(name)
    # Default check-ignore excludes already tracked files. Verbose output also includes negations.
    files = b''.join(os.fsencode(path) + b'\0' for path in sorted(official))
    checked = subprocess.run([*git, 'check-ignore', '-z', '-v', '--stdin'], input=files, capture_output=True)
    if checked.returncode not in (0, 1):
        raise ValueError('Git 无法核对知识库正式文件的忽略规则')
    fields = iter(checked.stdout.split(b'\0')[:-1])
    conflicts = [{'path': os.fsdecode(path), 'rule': f'{os.fsdecode(source)}:{os.fsdecode(number)}:{os.fsdecode(rule)}'}
                 for source, number, rule, path in zip(fields, fields, fields, fields) if not rule.startswith(b'!')]
    if conflicts:
        entry['delivery'] = {'status': 'blocked', 'ignored': conflicts, 'reason': '正式知识文件被有效规则忽略'}
    return not conflicts and entry['evidence']['status'] != 'blocked'


def project_setup(root, selected, markdown_files, tool_agents=None, no_tool_agents=False):
    if not root.is_dir():
        raise ValueError('请选择实际的目标项目目录')
    result = {item: inspect_item(root, item, markdown_files) for item in PROJECT_ITEMS}
    result['agents']['rules'] = inspect_rules(root, result['agents'], tool_agents, no_tool_agents)
    rules = result['agents']['rules']
    selected = tuple(dict.fromkeys(selected))
    checked = selected or PROJECT_ITEMS
    failed = any(result[item]['status'] == 'blocked' for item in checked) or (
        'agents' in checked and rules['status'] == 'blocked')
    if 'knowledge' in selected and not failed:
        try:
            plan = knowledge_plan(root)
        except (OSError, ValueError, RuntimeError) as exc:
            result['knowledge'].update(status='blocked', reason=str(exc))
            failed = True
    if selected and not failed:
        for item in selected:
            entry = result[item]
            if item == 'agents' and entry['status'] == 'present' and rules['status'] != 'incomplete':
                continue
            path = root / entry['path']
            try:
                if item == 'knowledge':
                    wrote = fill_knowledge(root, plan)
                else:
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
    kb_status = result['knowledge']['status']
    if 'knowledge' in checked and (kb_status == 'present' or
                                  (kb_status == 'empty' and (root / 'knowledge' / LOCAL_EVIDENCE).is_dir())):
        try:
            if not check_knowledge_git(root, result['knowledge']):
                failed = True
        except (OSError, ValueError) as exc:
            result['knowledge'].update(status='blocked', reason=str(exc))
            failed = True
    print(json.dumps(result, ensure_ascii=False))
    return 2 if failed else 0
