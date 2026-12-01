"""Shared path and line checks for hllegacy evidence in project knowledge."""
import json
import linecache
from pathlib import Path
import re


BAD_CONTROL = re.compile(r'[\x00-\x08\x0e-\x1a\x1c-\x1f]')


def project_file(sources, name):
    label = ''
    if '//' in name:
        label, name = name.split('//', 1)
        if not label or label not in sources:
            raise ValueError('证据根未在 knowledge/hllegacy-sources.json 或 --source 中声明')
    part = Path(name)
    blocked_dirs = {'.git', '.ssh', '.aws', '.gnupg', '.kube', '.azure'}
    blocked_names = {'.env', '.netrc', '.npmrc', '.pypirc', 'credentials', 'id_rsa',
                     'id_dsa', 'id_ed25519', 'id_ecdsa'}
    lower = part.name.casefold()
    if (not name or part.is_absolute() or '..' in part.parts
            or any(c.casefold() in blocked_dirs for c in part.parts)
            or lower in blocked_names or lower.startswith('.env.')
            or part.suffix.casefold() in {'.pem', '.key', '.p12', '.pfx', '.jks'}):
        raise ValueError('须引用项目内非敏感的实际文件')
    path = sources[label] / part
    if path.resolve(strict=True) != path or not path.is_file():
        raise ValueError('须引用项目内普通文件，路径不能含符号链接')
    return path


def evidence_sources(root, overrides):
    """Project manifests may name bundled directories; selecting outside roots is an explicit CLI action."""
    sources = {'': root}
    manifest = root / 'knowledge' / 'hllegacy-sources.json'
    aliases = re.compile(r'[a-zA-Z][a-zA-Z0-9_-]*')
    if manifest.is_symlink():
        raise ValueError('证据根清单不能是符号链接')
    if manifest.exists():
        if not manifest.is_file():
            raise ValueError('证据根清单须为普通文件')
        def unique(pairs):
            if len(pairs) != len(dict(pairs)):
                raise ValueError('证据根清单内名称重复')
            return dict(pairs)

        mapping = json.loads(manifest.read_text(encoding='utf-8-sig'), object_pairs_hook=unique)
        if not isinstance(mapping, dict):
            raise ValueError('证据根清单须为名称到项目内目录的 JSON 对象')
        for label, directory in mapping.items():
            if not aliases.fullmatch(label) or not isinstance(directory, str) or not directory:
                raise ValueError('证据根清单中的名称或目录无效')
            part = Path(directory)
            if part.is_absolute() or any(p.startswith('.') for p in part.parts):
                raise ValueError('清单中的目录须位于项目内，外仓用 --source 显式指定')
            location = root / part
            if location.resolve() != location:
                raise ValueError('清单中的证据根不能经过符号链接')
            sources[label] = location
    explicit = set()
    for item in overrides:
        label, sep, directory = item.partition('=')
        if not sep or not directory or not aliases.fullmatch(label) or label in explicit:
            raise ValueError('--source 应为 NAME=DIR，名称唯一且以字母开头')
        selected_root = Path(directory)
        if selected_root.is_symlink() or not selected_root.is_dir():
            raise ValueError('--source 须指向本地实际目录')
        explicit.add(label)
        sources[label] = selected_root.resolve(strict=True)
    for label, location in sources.items():
        if not location.is_dir():
            raise ValueError(f'证据根 {label!r} 的目录不存在或不是目录')
    return sources


def line_index(path, cache):
    if path not in cache:
        line_count, blank = 0, set()
        try:
            with path.open(encoding='utf-8-sig') as stream:
                for line_count, text in enumerate(stream, 1):
                    if BAD_CONTROL.search(text):
                        raise ValueError('二进制控制字符')
                    if not text.strip():
                        blank.add(line_count)
            cache[path] = (line_count, blank)
        except (UnicodeError, ValueError):
            cache[path] = None
    if cache[path] is None:
        raise ValueError('引用须指向 UTF-8 文本文件中的实证行')
    return cache[path]


def check_evidence_line(path, line, symbol, lengths):
    line_count, blank = line_index(path, lengths)
    if not 1 <= line <= line_count:
        raise ValueError('引用行号超出文件范围')
    if line in blank:
        raise ValueError('引用行为空，请定位到实际证据')
    if symbol:
        source = linecache.getline(str(path), line)
        if not re.search(r'(?<!\w)' + re.escape(symbol) + r'(?!\w)', source):
            raise ValueError('所列符号与证据行不符，请复核版本和位置')
