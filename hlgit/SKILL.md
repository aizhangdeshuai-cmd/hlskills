---
name: hlgit
description: 提交项目代码时同步知识库，核对暂存和待推送范围。用于按项目规范组织 Git 提交、编写 Conventional Commits 和 OMC 提交信息、选择分支名称。
---

# Git 规范

项目已有的分支模型、提交规范和 hooks 优先；与本技能默认值冲突时，沿用项目约定并在交接中注明。

## 代码与知识库一起提交

用户要求提交项目代码时，默认将项目根 `knowledge/` 中可入库的变更和代码放进同一次提交。首次建库包含首页和全部正式条目，后续包含新增、修改、改名和删除，正式交付引用的附件按项目归属核对。`knowledge/test/evidence/` 下的截图、录屏、日志、JSON、文本及其他原始材料只在本地保存，报告可以引用路径和摘要。项目另有明确的仓内知识库位置，就替换下面的路径。知识库没有变更时照常提交代码。

1. 从含本项目 `knowledge/` 的业务根运行 `git status --short --untracked-files=all -- knowledge/`，同时用 `git diff --cached --name-status` 核对整仓已有暂存内容。用 `git ls-files -- knowledge/test/evidence/` 查历史已跟踪项，用 `git diff --cached --no-renames --name-status -- knowledge/test/evidence/` 查已暂存的新增、修改、改名或删除。忽略规则只对未跟踪项生效。
2. 按用户明确的排除范围和项目忽略规则筛选，剔除本地缓存、临时试跑产物和凭据。清单全部可提交、没有分块暂存且还有待暂存项时，从同一业务根执行 `git add -A -- knowledge/ ':(exclude,glob)**/knowledge/test/evidence' ':(exclude,glob)**/knowledge/test/evidence/**'`。另有排除项或部分暂存的文件时，保留原切片，其他获准文件逐项用 `git --literal-pathspecs add -A -- "$path"` 加入。改名核对新旧路径。预期入库的新文件未显示时，用 `git check-ignore -v -- "$path"` 定位规则并说明遗漏原因。
3. 将本次代码加入暂存区后，用 `git diff --cached --name-status` 和 `git diff --cached` 核对内容。若原始证据已暂存，保留文件和用户的暂存选择；仅提交其他获准文件时使用隔离暂存区，从同一基线准备并核对候选。发现已经跟踪的原件，报告路径和状态，将停止跟踪或清理历史作为独立决定。若用户已授权停止跟踪，可保留磁盘原件，用普通暂存区提交核对过的删除记录。指定文件的 `git commit --only` 会从工作树取内容，可能把原件重新写入候选。整个暂存区都属于本次提交且证据路径没有变更时，用普通 `git commit` 保留已选分块。若混有其他任务的暂存内容，单独准备本次提交，保留原有暂存状态。仅当清单中的文件均获准整份提交时才可按路径提交，清单须包含获准的知识库路径。
4. 提交后用 `git show --name-status --format=oneline HEAD` 核对实际 SHA、代码和知识库路径。用户同时要求推送时，按下节从远端基线核查全部待推历史中的 `knowledge/test/evidence/`。原件在中间提交出现而后续已删除，仍需暂停推送，保留本地材料，单独准备干净候选。

## 提交信息格式（Conventional Commits）

```
<type>(<scope>): <subject>

[body]

[OMC trailers]
```

### Type 类型

| Type | 用途 |
|------|------|
| `feat` | 新功能 |
| `fix` | Bug修复 |
| `docs` | 文档变更 |
| `refactor` | 重构（不改变行为） |
| `test` | 测试相关 |
| `chore` | 构建/工具/依赖 |
| `style` | 格式（不影响逻辑） |
| `perf` | 性能优化 |
| `ci` | CI/CD变更 |

### 规则
- 主题行使用祈使语气，首字母小写，不超过 50 字符，**不加句号**
- 正文解释 **为什么** 做这个变更，而非做了什么
- 一个提交只做一件事

---

## OMC 提交协议（保留决策上下文）

在提交信息尾部添加以下标记：

```
Constraint: <活跃约束>
Rejected: <备选方案 | 原因>
Confidence: high | medium | low
Scope-risk: narrow | moderate | broad
Not-tested: <已知验证缺口>
```

示例：
```
feat(auth): add OAuth2 login flow

Constraint: Must support both Google and GitHub providers
Rejected: Custom JWT-only approach | increases maintenance burden
Confidence: high
Scope-risk: narrow
Not-tested: Token refresh with expired provider tokens
```

---

## 分支命名

| 类型 | 格式 | 示例 |
|------|------|------|
| 新功能 | `feature/<描述>` | `feature/user-authentication` |
| Bug修复 | `fix/<描述>` | `fix/login-redirect-loop` |
| 紧急修复 | `hotfix/<描述>` | `hotfix/critical-security-patch` |
| 发布 | `release/<版本>` | `release/1.2.0` |

---

## 禁止事项

- **禁止**直接提交到 main 分支
- **禁止**对已推送的共享分支执行 rebase
- 强制推送使用 `--force-with-lease`
- 默认不跳过 Git hooks；紧急修复按项目 hook 策略显式放行并记录原因。`--no-gpg-sign` 只控制签名，按项目签名政策处理
- 建议配置 `/hlhooks` 中的 force push 拦截 hook，自动阻止 `git push --force` 到 main/master

---

## 相关技能
- [hlrelease](../hlrelease/SKILL.md) — 发布流程
- [hlreview](../hlreview/SKILL.md) — 代码审查

## 核对待推历史

用户指定排除范围时，先核实目标远端分支的提交和候选 SHA，再在仓库根目录检查候选差异以及远端基线之后的全部可达提交。下例假设本次排除 tests/ 和所有 ZIP，实际路径按本次授权替换；原始证据目录始终加入核查清单，包含仓内每个嵌套项目。

```sh
git diff --name-status --no-renames "$remote_sha" "$candidate_sha" -- ':(top,glob)**/knowledge/test/evidence' ':(top,glob)**/knowledge/test/evidence/**' tests/ ':(glob)**/*.zip'
git log --full-history -m --root --no-renames --format='commit %H' --name-status "$remote_sha..$candidate_sha" -- ':(top,glob)**/knowledge/test/evidence' ':(top,glob)**/knowledge/test/evidence/**' tests/ ':(glob)**/*.zip'
```

命令成功后读取其输出。新增、修改或改名移入被排除路径的内容，都应定位到首次出现的提交；仅删除远端已存在文件的记录，按本次范围核对。新分支没有远端基线时，以候选 SHA 检查其全部可达历史。发现不该发布的内容时，保留本地工作，基于已确认的基线重新准备候选，再核查和验证。已进入共享历史的内容沿用项目的处理决定。

---

> **路径规范**：本文件涉及的 `knowledge/` 路径命名遵循 `hlpm/path-conventions.md` 中央规范。
