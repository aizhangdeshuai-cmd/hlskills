"""PreToolUse handler embedded in the project settings when installed."""
from fnmatch import fnmatchcase
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory


def without_data_heredocs(command):
    """Remove plain cat/tee input before shlex interprets quotes in its data."""
    # Restrict this shortcut to simple commands. Shell programs and substitutions
    # can execute commands from their input and must still reach the commit check.
    header = re.compile(r"""(?mx)
        ^(?P<head>[ \t]*(?:[-\w./]+/)?(?:cat|tee)(?=[ \t>]|<<)[^;&|`()<\n#]*)
        <<(?P<tabs>-?)[ \t]*(?P<quote>['"]?)(?P<end>[\w.-]+)(?P=quote)
        (?P<tail>(?:[ \t>][^;&|`()<\n#]*)?)\n""")
    parts = []
    start = 0
    for match in header.finditer(command):
        if match.start() < start:
            continue
        before = command[start:match.start()]
        try:
            shlex.split(before, comments=True)
            shlex.split(match["head"])
            shlex.split(match["tail"])
        except ValueError:  # The command or redirection can occur inside a quoted argument.
            continue
        indent = r"\t*" if match["tabs"] else ""
        end = re.compile("^" + indent + re.escape(match["end"]) + r"(?:\n|$)", re.M).search(command, match.end())
        if end is None:
            continue
        body = command[match.end():end.start()]
        if not match["quote"] and ("$(" in body or "`" in body):
            continue
        parts.extend((before, ";\n"))
        start = end.end()
    return "".join(parts) + command[start:]


def tokens_for(command):
    if "\n" in command:
        if "<<" in command:
            command = without_data_heredocs(command)
        # shlex merges unquoted newlines with spaces. Keep new commands distinct
        # while preserving multiline quotes and shell line continuations.
        shell_text = r'''(?<!\S)\#[^\n]*|'[^']*'|"(?:\\[\s\S]|[^"\\])*"|\\[\s\S]|\n'''
        separators = {"\n": "\n ; \n", "\\\n": ""}
        command = re.sub(shell_text, lambda match: separators.get(match[0], match[0]), command)
    lexer = shlex.shlex(command, posix=True, punctuation_chars=";&|")
    lexer.whitespace_split = True
    return list(lexer)


def commits_in(command):
    # shlex can join quoted or escaped word fragments to spell the git executable.
    if "git" not in command.translate(str.maketrans("", "", "'\"\\\n")):
        return [], False
    tokens = tokens_for(command)
    commits = []
    prior_add = False
    for index, token in enumerate(tokens):
        if Path(token).name in {"sh", "bash"}:
            pos = index + 1
            if pos + 1 < len(tokens) and tokens[pos].startswith("-") and "c" in tokens[pos][1:]:
                nested, nested_add = commits_in(tokens[pos + 1])
                commits.extend(nested)
                prior_add = prior_add or nested_add
        if Path(token).name != "git":
            continue
        pos = index + 1
        options = []
        while pos < len(tokens):
            option = tokens[pos]
            if option in {"-C", "-c", "--git-dir", "--work-tree"} and pos + 1 < len(tokens):
                options.extend(tokens[pos:pos + 2])
                pos += 2
            elif option.startswith(("--git-dir=", "--work-tree=")) or option in {"--no-pager", "--literal-pathspecs"}:
                options.append(option)
                pos += 1
            else:
                break
        if pos < len(tokens) and tokens[pos] == "add":
            prior_add = True
        if pos < len(tokens) and tokens[pos] == "commit":
            args = tokens[pos + 1:]
            args = args[:next((i for i, item in enumerate(args) if item in {"&&", ";", "||", "|"}), len(args))]
            commits.append((options, args))
    return commits, prior_add


def category(path, root_dirs, rules):
    if re.match(f"(?:{root_dirs})/", path):
        for label, globs, sync_dir in rules:
            if any(fnmatchcase(path, glob) for glob in globs.split("|")):
                return label, sync_dir
    return None


def commit_scope(args):
    """Read file-selection options only. Scan conservatively on unfamiliar options."""
    paths = []
    modes = []
    uncertain = False
    i = 0
    while i < len(args):
        word = args[i]
        i += 1
        if word == "--":
            paths.extend(args[i:])
            break
        if not word.startswith("-"):
            paths.append(word)
            continue
        if word.startswith("--"):
            flag, equal, _ = word.partition("=")
            if flag in {"--message", "--file", "--author", "--date", "--cleanup", "--template",
                        "--reuse-message", "--reedit-message", "--fixup", "--squash", "--trailer"}:
                if not equal:
                    i += 1
            elif flag in {"--all", "--include", "--only", "--amend"}:
                modes.append(flag)
            elif flag not in {"--no-edit", "--no-verify", "--allow-empty", "--quiet",
                              "--verbose", "--signoff", "--no-gpg-sign", "--gpg-sign"}:
                uncertain = True
            continue
        for index, mark in enumerate(word[1:], 2):
            if mark in "mFCct":
                if index == len(word):
                    i += 1
                break
            if mark == "S":  # GPG signing key, if supplied, is attached to -S.
                break
            if mark in "aio":
                modes.append("-" + mark)
            elif mark not in "qvnse":
                uncertain = True
    return paths, modes, uncertain


def name_status(prefix, *args):
    output = subprocess.check_output([*prefix, "diff", "--no-relative", "--no-renames",
                                      "--name-status", "-z", *args])
    fields = os.fsdecode(output).split("\0")
    return list(zip(fields[::2], fields[1::2]))


def preview_selection(prefix, modes, selected):
    # Even commit --dry-run may store worktree blobs. Isolate both the index and object writes.
    def git_path(name):
        out = subprocess.check_output([*prefix, "rev-parse", "--path-format=absolute", "--git-path", name])
        return Path(os.fsdecode(out).removesuffix("\n"))

    index = git_path("index")
    objects = str(git_path("objects"))
    with TemporaryDirectory() as tmp:
        scratch = Path(tmp)
        (scratch / "objects").mkdir()
        if index.exists():
            shutil.copyfile(index, scratch / "index")
        alternates = [json.dumps(objects, ensure_ascii=False)]
        if os.environ.get("GIT_ALTERNATE_OBJECT_DIRECTORIES"):
            alternates.append(os.environ["GIT_ALTERNATE_OBJECT_DIRECTORIES"])
        env = dict(os.environ, GIT_INDEX_FILE=str(scratch / "index"), GIT_OBJECT_DIRECTORY=str(scratch / "objects"),
                   GIT_ALTERNATE_OBJECT_DIRECTORIES=os.pathsep.join(alternates))
        cmd = [*prefix, "-c", "core.hooksPath=" + os.devnull, "-c", "status.renames=false",
               "commit", "--dry-run", "--porcelain", "-z", "--untracked-files=no", *modes]
        if selected:
            cmd.extend(["--", *selected])
        result = subprocess.run(cmd, env=env, stdout=subprocess.PIPE)
        if result.returncode not in (0, 1):  # git commit --dry-run returns 1 for an empty candidate.
            raise ValueError("无法预览指定的提交范围")
        return [(row[0], row[3:]) for row in os.fsdecode(result.stdout).split("\0") if row and row[0] != " "]


def check_commit(options, args, project, root_dirs, rules):
    messages = [args[i + 1] for i, arg in enumerate(args[:-1]) if arg in {"-m", "--message"}]
    messages.extend(arg.split("=", 1)[1] for arg in args if arg.startswith("--message="))
    skip_sync = "--no-verify" in args or any("[skip-kb-sync]" in message for message in messages)
    prefix = ["git", *options]
    worktree = subprocess.run([*prefix, "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    if worktree.returncode:
        print("无法确定 Git 项目根目录", file=sys.stderr)
        return 2
    root = Path(worktree.stdout.strip())
    if not project.is_relative_to(root):
        return 0
    selected, modes, uncertain = commit_scope(args)
    try:
        if uncertain:
            # Interactive and unfamiliar selections have no predetermined candidate.
            # Require a separate staged commit when such a selection could include raw evidence.
            changes = name_status(prefix, "--cached")
            evidence_changes = changes + name_status(prefix)
        elif selected or modes:
            changes = preview_selection(prefix, modes, selected)
            evidence_changes = changes
        else:
            changes = name_status(prefix, "--cached")
            evidence_changes = changes
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        print(f"无法核对 Git 候选提交：{error}", file=sys.stderr)
        return 2
    paths = [path for _, path in changes]
    evidence_prefix = (project.relative_to(root) / "knowledge/test/evidence").as_posix()
    raw = [path for status, path in evidence_changes if (status != "D" or uncertain)
           and (path == evidence_prefix or path.startswith(evidence_prefix + "/"))]
    if raw:
        print("原始测试证据仅本地保留，请单独准备可提交内容，保留现有文件和暂存状态：",
              *raw, sep="\n", file=sys.stderr)
        return 2
    if project != root:
        relative = project.relative_to(root).as_posix() + "/"
        paths = [path[len(relative):] for path in paths if path.startswith(relative)]
    if skip_sync:
        return 0
    synced = {label for label, _, directory in rules
              if any(re.match(f"(?:{directory})/", path) for path in paths)}
    missing = []
    for path in paths:
        match = category(path, root_dirs, rules)
        if match and match[0] not in synced:
            missing.append(f"{match[0]}:{path}")
    if missing:
        print("🚨 知识库未同步:", *missing, sep="\n", file=sys.stderr)
        print("请同步 knowledge/ 或 git commit --no-verify / commit message 加 [skip-kb-sync]", file=sys.stderr)
        return 2
    return 0


def main():
    project_arg, root_dirs, rules_json, event = sys.argv[1:]
    project = Path(project_arg)
    if not ((project / ".hlskills").is_file() or (project / "knowledge").is_dir()):
        return 0
    rules = json.loads(rules_json)
    payload = json.load(sys.stdin)
    if event == "PostToolUse":
        path = (Path(payload.get("cwd", os.getcwd())) / payload["tool_input"]["file_path"]).resolve()
        if path.is_relative_to(project):
            match = category(path.relative_to(project).as_posix(), root_dirs, rules)
            if match:
                directories = match[1].split("|")
                if all(re.fullmatch(r"[\w/-]+", name) for name in directories):
                    targets = " 或 ".join(name + "/" for name in directories
                                        if name != "knowledge/tests" or (project / name).is_dir())
                else:
                    targets = match[1]
                print(json.dumps({"hookSpecificOutput": {
                    "hookEventName": event, "additionalContext": f"{match[0]} 文件变更，请核对同步目录 {targets or match[1]}。"
                }}, ensure_ascii=False))
        return 0
    command = payload["tool_input"]["command"]
    try:
        commits, prior_add = commits_in(command)
    except ValueError:
        print("无法解析 Git 提交命令，请拆分执行", file=sys.stderr)
        return 2
    if not commits:
        return 0
    if prior_add:
        print("请先单独执行 git add，再执行 git commit，以便检查实际暂存文件", file=sys.stderr)
        return 2
    for options, args in commits:
        status = check_commit(options, args, project, root_dirs, rules)
        if status:
            return status
    return 0


if __name__ == "__main__":
    sys.exit(main())
