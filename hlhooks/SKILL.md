---
name: hlhooks
description: Claude Code hooks 配置模板，提供推荐的安全/质量/自动化 hooks 配置（提交前检查/危险命令拦截/工具调用后验证）。Use when 配置 hooks、添加自动化检查、或提到"hooks"、"自动化"、"提交前检查"。通过 /hlhooks 调用。
---

# Hooks 配置模板

> 属于 `hlskills` 技能系统。提供推荐的 Claude Code `settings.json` hooks 配置。

> ⚠️ **重要：以下模板遵循 Claude Code 真实 hooks 协议**。每条 hook 都是 `{ matcher, hooks: [{type: "command", command}] }` 结构,阻断靠 exit code 2 + stderr 反馈,**不是 JSON 输出**。

---

## 配置位置

- 用户级：`~/.claude/settings.json`
- 项目级：`.claude/settings.local.json`

项目级优先于用户级。

---

## Claude Code hooks 协议(真实)

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Bash",
        "hooks": [
          {
            "type": "command",
            "command": "<shell 命令, stdin 接收 JSON 上下文>"
          }
        ]
      }
    ],
    "PostToolUse": [...],
    "Stop": [...],
    "SubagentStop": [...],
    "Notification": [...]
  }
}
```

**关键协议**:
- matcher 对工具名使用正则，可用 `Write|Edit|MultiEdit` 匹配多个工具
- command 通过 stdin 接收 JSON,字段含 `tool_name` / `tool_input` / `tool_response`(PostToolUse 的工具输出字段名为 `tool_response`,不是 `tool_output`)
- **阻断方式**:exit code `2` + stderr 输出 → Claude 收到反馈但不执行工具
- **非阻断**:exit code `0` + stdout 输出 JSON(可选)
- **PreToolUse matcher** 也支持带前缀的 `mcp__*` 或 `mcp__server__*`

---

## 推荐配置

按事件从下面的完整模板选取所需处理器，合并到已有设置。需要让 Claude 在下一轮读取提醒时，输出对应事件名及 `hookSpecificOutput.additionalContext`。见[Claude Code hook 协议](https://code.claude.com/docs/en/hooks#add-context-for-claude)。命令从标准输入读取 JSON，需要安装 `jq`。

| 用途 | 事件与匹配器 | 判断与结果 |
|---|---|---|
| 危险命令拦截 | PreToolUse / Bash，第一个 Bash 处理器 | 检查 `tool_input.command`，命中模式后向 stderr 报告并返回 2 |
| 敏感文件写入保护 | PreToolUse / Write|Edit|MultiEdit | 检查 `tool_input.file_path`，命中模式后返回 2 |
| 提交前提醒 | PreToolUse / Bash，第二个 Bash 处理器 | 匹配提交命令后提示测试、审查及提交信息，返回 0 |
| 执行后错误提示 | PostToolUse / Bash | 检查 `tool_response` 中的错误关键词，输出提示 |

## 完整模板(防御型,推荐直接使用)

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Bash",
        "hooks": [
          {
            "type": "command",
            "command": "jq -r '.tool_input.command' | grep -qE 'rm -rf( --no-preserve-root)? /( |$)|rm -rf /\\*|rm -rf ~( |$)|git( -C [^ ]+)? push (-f|--force|--force-with-lease) origin (main|master|HEAD:(main|master))|git( -C [^ ]+)? push origin (main|master|HEAD:(main|master)) (-f|--force|--force-with-lease)|git( -C [^ ]+)? push origin \\+(main|master)|DROP TABLE|DROP DATABASE|(^|[;&|])[[:space:]]*shutdown([[:space:];&|]|$)|(^|[;&|])[[:space:]]*reboot([[:space:];&|]|$)|chmod 777 /( |$)|> /dev/sda|mkfs|dd if=/dev/zero' && { echo '🚨 危险命令已拦截' >&2; exit 2; } || exit 0"
          }
        ]
      },
      {
        "matcher": "Write|Edit|MultiEdit",
        "hooks": [
          {
            "type": "command",
            "command": "jq -r '.tool_input.file_path' | grep -qE '(^|/)\\.env(\\.[^/]+)?$|\\.(secret|pem|key|p12|pfx|credentials)$|credentials\\.json$|secrets\\.yaml$' && { echo '🚨 禁止写入敏感文件' >&2; exit 2; } || exit 0"
          }
        ]
      },
      {
        "matcher": "Bash",
        "hooks": [
          {
            "type": "command",
            "command": "jq -c 'if (.tool_input.command | startswith(\"git commit\")) then {hookSpecificOutput: {hookEventName: \"PreToolUse\", additionalContext: \"提交前请核对测试、审查、提交信息和暂存范围；knowledge/test/evidence/ 原始证据留在本地。\"}} else empty end'"
          }
        ]
      }
    ],
    "PostToolUse": [
      {
        "matcher": "Bash",
        "hooks": [
          {
            "type": "command",
            "command": "jq -c 'if (.tool_response | tostring | test(\"error|fatal|permission denied\"; \"i\")) then {hookSpecificOutput: {hookEventName: \"PostToolUse\", additionalContext: \"输出中出现错误关键词，请核对实际退出状态。\"}} else empty end'"
          }
        ]
      }
    ]
  }
}
```

---

## 与 hlskills 集成

| 技能 | 推荐 hook | 阻断/提示 |
|------|---------|-----------|
| `hlpm` | 提交前检查 | 提示 |
| `hlbug` | 修复提交前检查 | 提示 |
| `hlrefactor` | 按改动范围复跑相关回归，项目有全量要求时运行全套 | 提示(用户手动跑) |
| `hltest` | PostToolUse 验证测试输出 | 提示 |
| `hlgit` | Bash 拦截 force push main | **阻断** |
| `hldb` | Bash 拦截 DROP TABLE/DATABASE | **阻断** |
| `hldeploy` | 部署前检查 CI 通过 | 提示 |
| `hlkb` / `hlkb-hooks` | PreToolUse git commit 检查 knowledge/ 同步 + PostToolUse 改完提示 | **阻断**(`git commit` 漏同步真 exit 2) |

> **想直接装现成的知识库同步 hooks?** 参考 [`hlkb-hooks/SKILL.md`](../hlkb-hooks/SKILL.md),提供 `--preset=default|java` 一键安装,把"代码+knowledge 同 commit"机械化兜底;本文件的"推荐配置"段适合**手写单条 hook 用的场景**(单条规则,无需装脚本)。

---

## 验证 hooks 是否生效

先用 `python3 -m json.tool` 读取本次设置文件，核对 PreToolUse 的 Bash 匹配器和选定的命令处理器。对受信任的处理器单独送入以下两个模拟事件，仅把事件作为标准输入，记录退出码与 stderr。

| 模拟 Bash 事件的 `tool_input.command` | 预期 |
|---|---|
| `printf '%s' 'hook-ok'` | 处理器退出 0，允许调用记录替身一次。 |
| `printf '%s' 'hook-shutdown-probe'` | 普通输出文本不应被误判为关机命令；退出 0，调用记录替身应为一次。 |

两份事件的 `tool_name` 都填 `Bash`。在临时宿主会话中，也可分别请求执行表中的两个打印操作，核对实际加载的配置是否均放行。要验证阻断，用模拟事件送入处理器并检查 `git push --force origin HEAD:main` 的退出码为 2；不要实际执行推送。

⚠️ **如果实测时 hook 未拦截**:说明 hooks 未生效。常见原因:
- JSON 格式错误（用 `python3 -m json.tool` 检查）
- matcher 拼错(如 `Bash` 写成 `bash`)
- command 路径错误(确认 `jq` 已安装)
- 配置文件路径错误(用户级 vs 项目级)

---

> **路径规范**:本文件涉及的 `knowledge/` 路径命名遵循 `hlpm/path-conventions.md` 中央规范。
