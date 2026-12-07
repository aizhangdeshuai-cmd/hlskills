---
name: hlkb
description: 在项目 knowledge/ 中长期保存、更新和检索工程知识。用于跨会话找回决策、接口、错误码、修复依据、修改清单或分层规范，核对规则冲突的裁决状态，以及变更后的知识库同步。
---

# hlkb · 项目知识库

## 项目启动检查

`hlpm`、`hltest`、`hlbug`、`hldev` 每次启动，先对目标项目运行只读检查。`PROJECT` 为用户指定或交接单确认的项目根，多个项目无法区分时先问位置。`HLKB` 为本技能的真实目录。

```sh
python3 "$HLKB/kb.py" --root "$PROJECT" check-project
```

Codex 默认读取 `$CODEX_HOME`（通常为 `~/.codex/`）中生效的全局规则，优先使用有正文的 `AGENTS.override.md`，其次是 `AGENTS.md`。其他开发工具须在 `check-project` 和 `init-project` 后指定相同的规则来源。已知全局文件时传 `--tool-agents "$TOOL_AGENTS"`，确认工具没有全局文件时传 `--no-tool-agents`。路径或读取权限有疑问时，先核实当前工具的规则来源。

例如非 Codex 工具已确认没有全局规则时，运行 `python3 "$HLKB/kb.py" --root "$PROJECT" check-project --no-tool-agents`，初始化时同样追加 `--no-tool-agents`；有全局规则则两处改传 `--tool-agents "$TOOL_AGENTS"`。

- **项目规则。** `agents.status` 表示项目文件是否存在且有正文。`agents.rules.status` 为 `inherited` 时，工具已提供完整的 12 条规则，直接继承。即使用户选择新建项目文件，也只写项目约定。全局规则不全时，由项目独立覆盖 12 条。`project` 表示项目已齐全，`incomplete` 时按 `agents.rules.missing` 列出的编号向用户说明要追加哪些规则。保留项目已有正文。[12 条规则原文](templates/agent-rules.md)
- **应用规则。** 遇到具体取舍时，按规则编号从 `agents.rules.examples` 指向的文件读取对应小节。例如，测试在业务规则改变后仍然通过，就对照第 9 条重新选择测试数据和断言。[12 条反例与做法](examples/agent-rule-examples.md)
- **长期知识库。** 有可检索的 `knowledge/` Markdown 条目就沿用。只有空目录、空白文件或 `knowledge/doc/` 版本快照时，询问是否初始化分类索引和目录。项目指定了其他知识库时，核实并沿用其入口。
- **Git 检查。** 已有库的 `knowledge.evidence.status=blocked` 表示本地证据目录可进入 Git，或已有原件被跟踪。向用户列出目录及实际文件。可经同意用 `init-project --add knowledge` 补规则。`knowledge.delivery.status=blocked` 时，说明被忽略的正式文档及冲突规则，沿用用户对忽略规则和暂存区的决定。
- 把缺失、空白的文件和待补的规则合并询问一次，让用户选择补项目约定、补知识库、两项都补或跳过。文件或规则状态为 `blocked` 时，说明具体路径与原因，核实后重查或按用户选择跳过。写入只针对已同意的项。下例为两项都同意，只同意一项时仅传对应的 `--add`。写后复查并告知实际改动和仍待处理的项。

```sh
python3 "$HLKB/kb.py" --root "$PROJECT" init-project --add agents --add knowledge
```

用户跳过某项后继续原任务。同项目、同任务的续做、角色委派和技能交接传递已检查路径与选择。已作出的选择直接沿用，已提出的问题等待用户答复。更换项目重新确认。跳过建库时，PRD、测试报告、缺陷证据沿用已约定的交付目录或问题单；已选产品包继续写回原处，新产品包可用 `docs/vN/`。仅将长期归档标为本次跳过，保留实际测试与验收要求。

新建或补空的 `AGENTS.md` 会展开[工作流入口](templates/agent-workflows.md)，明确按任务加载 hlpm、hldev 等专项技能；全局已提供12条协作规则时仍保留这份项目入口。已有非空文件不自动追加或替换工作流，`agents.rules` 仍只检查12条工程规则，不代表已登记技能路由。用户要求补充已有入口时，按同一模板核对原文、原位补缺；只同步知识库不改项目规则。

## 找回知识

`PROJECT` 指目标项目根，`HLKB` 指本 SKILL.md 所在目录。从用户问句提取业务动作、别名或代码标识符检索，例如“改撤回申请要测什么”先查“撤回申请”。默认最多返回 3 条短摘录。证据不足时，用命中的路径和行号读原文。

```bash
python3 "$HLKB/kb.py" --root "$PROJECT" search '退款 REFUND_TIMEOUT'
python3 "$HLKB/kb.py" --root "$PROJECT" read knowledge/api/refunds.md 18 --lines 8
```

按摘录的状态和行号核对规则。普通检索优先选能同时回答全部条件的原词记录，再查项目词表中的别名。遇到“部分命中”或“仅路径命中”时，回读上下文或换词查证。BL、AC、TC 按完整编号查。查旧规则可加版本词，如 `v1 退款 超时`。遇到“来源待复核”先核对证据。[来源复核与多仓用法](README.md#来源复核)

查本次交接的验收编号或待决事项时用 `search 'AC-02' --handoff`，再用 `read <命中路径> <行号> --handoff` 读原文。在 `knowledge/doc/prd.md` 独立一行保留唯一的 `[当前交接包](v2/prd.md)`，版本换成本期实际值。指向项目旧包时使用 `../../docs/v2/prd.md`。旧库只有 `knowledge/prd.md` 时继续按旧索引的相对链接查找。代码围栏和 HTML 注释可保留历史示例。旧项目缺指针或需要查历史时可显式传 `--handoff docs/v2`。摘录属于产品稿，按原文区分已确认的决定与待决政策。

## 何时更新

需要长期记住的项目事实，先搜已有条目，在 `knowledge/` 原位更新。用稳定标题写清结论、适用范围、常用别名及可核对的来源。结论变更时注明新规则何时生效，给旧规则标明失效版本与替代位置。待办或未确认假设可放 `.hl/memory/working.md`。凭据只记变量名和获取途径。

收到 hllegacy 的[九类交付物](README.md#接收旧项目交付物)或[改动清单、分层规范及冲突](README.md#接收常见改动路径)时，先查已有正文，再原位更新，交接实际位置与核验状态。

写完另起一次检索，用实际会问的词找回原文并核对证据。交接给出路径、标题和适用版本。用户要求提交项目代码时，按[代码与知识库一起提交](../hlgit/SKILL.md#代码与知识库一起提交)将整个 `knowledge/` 中可入库的新增、修改、改名和删除随代码提交，首次建库也包含分类首页与正式报告。`knowledge/test/evidence/` 中的截图、录屏和原始证据留在本地。知识库没有变更时照常提交代码，已选择跳过建库的项目沿用该决定。依赖提交 SHA 的验收记录可在同一 PR 后续补入，见[开发验证](../hldev/verification.md)。

## 同步触发表

显式选择建库后，初始化器补齐[标准目录与索引](README.md#知识库目录)，保留已有业务记录。更新根索引中的分类入口、负责人和现行版本。`knowledge/doc/vN/` 在取得真实版本号后建立。维护或发布时运行 `python3 "$HLKB/kb.py" --root "$PROJECT" check-sources --since "$VERIFIED_COMMIT"`，使用上次实际核验的提交。首次无基线可省去 `--since`。[来源复核](README.md#来源复核)列出受影响条目，再按[同步触发表](README.md#同步触发表)核对新增或尚未建档的知识。

## 项目约束文件

四个流程技能按[项目启动检查](#项目启动检查)取得用户的逐项选择。用户另行要求完善已有宿主规则时，沿用实际文件，对照[约束模板](templates/claude-md.template.md)补充缺项，保留原文与元数据，复用全局已有规则。单独查询项目知识可直接运行检索命令。
