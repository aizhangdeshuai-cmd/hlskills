# hlskills

> HL 项目开发技能合集 — 29 项子技能 + 19 个 Agent,覆盖产品→开发→测试→发布→部署全流程

## 快速上手

按本次要交付的结果选择技能。下表以订单导出为例。

| 本次目标 | 调用示例 |
|---|---|
| 澄清需求、写 PRD 或准备开发交接包 | `Skill hlpm "为订单列表增加 CSV 导出，准备开发交接包"` |
| 按已确认的产品包开发 | `Skill hldev "实现 knowledge/doc/v1/ 中约定的导出功能"` |
| 验收候选版本 | `Skill hltest "按已确认的用例验证候选提交的导出结果"` |
| 排查已有功能缺陷 | `Skill hlbug "导出结果缺少筛选后的最后一条订单"` |
| 查询项目知识和依据 | `Skill hlkb "订单导出有哪些已确认的限制？找出现行规则和证据位置"` |

一个人只改订单列表的空态文案并自行验证，可以用一页 Mini PRD，在旧版和候选上复跑同一条用户路径。从需求开始，若本次要落实“客服可导出、财务只读”，或要交给独立 QA 验收，就准备正式交接包。只委托写 PRD 时，在文档里写清两个角色各自的预期即可。[单人小改示例](hlpm/examples/order-list-empty/README.md) · [选择交付终点](hlpm/SKILL.md#选择本次交付终点)

`hlpm`、`hldev`、`hltest`、`hlbug` 启动时检查项目 `AGENTS.md` 和长期知识库。开发工具的全局 `AGENTS.md` 已有完整的 12 条规则时，项目直接继承。全局规则不全时，经用户同意，只向项目文件追加它自身缺少的条目，使项目独立具备全部 12 条。同一任务交接时沿用用户的选择。每条规则的反例与做法可按编号查阅。[项目启动检查](hlkb/SKILL.md#项目启动检查) · [12 条反例与做法](hlkb/examples/agent-rule-examples.md)

项目知识库从 `knowledge/README.md` 进入，查看各分类、负责人和现行版本。`knowledge/doc/prd.md` 指向当前交接包，每版的方案、PRD、原型和用例快照在 `knowledge/doc/vN/`，用户手册在 `knowledge/doc/user/`。[建库与检索](hlkb/SKILL.md) · [项目路径规范](hlpm/path-conventions.md)

测试资料统一从 `knowledge/test/` 进入，其中 `standards/` 放测试规范，`cases/` 放长期用例，`reports/` 放每轮报告。正式文档随代码提交，截图、录屏等测试原始证据保存在本地 `evidence/`，从提交与推送范围排除。[代码与知识库一起提交](hlgit/SKILL.md#代码与知识库一起提交)

一次请求可以指定多个阶段。例如「先澄清订单导出需求，确认后实现，独立测试通过就把候选版本交给我」。执行者依次使用 `hlpm`、`hldev` 和 `hltest`，在约定的终点交付。准备发布时由 `hlrelease` 核对候选和发布授权，部署由 `hldeploy` 核对远端发布记录及目标环境授权。其他任务见[子技能速览](#子技能速览)。

## 旧名迁移

`hlquickstart`、`hl-flow`、`hlchain` 已退役。已有脚本或项目说明如调用这些入口，请按实际交付目标更新。v15 及更早版本的 `hlpm` 曾负责单人全流程，当前同名技能只负责产品段。旧名 `hlpm-product` 对应当前的 `hlpm`，`hlpm-dev` 对应 `hldev`。`hlpmnew` 和 `hlnew` 已移除。

## ⚠️ 能力边界声明(请先读)

`hlskills` **本质是一份写得扎实的开发工作流 SOP 手册(以 Markdown 文本形式存在),而不是一套带 hook / runtime / 编排器的运行时**。了解这一点对正确使用本库至关重要:

- ✅ **流程纪律是文本**:产品、开发与缺陷修复流程、"硬性关卡"、"三项强同步"、"角色边界铁律"——这些都是 Markdown 文档,**Claude Code 不会机械地强制执行**。它们靠 Agent 加载后**自觉遵守**。
- **角色权限**。Claude 原生角色声明的 `disallowedTools: Write, Edit` 限制这两种工具。Bash 构建或测试仍可能写入文件，执行只读评审时应使用隔离副本或临时输出目录。其他宿主遵循其实际工具权限。
- **评审记录**。按实际参与者写明独立委派、人工签核或同一会话的多个视角。只有实际发生的独立审查才能登记为独立签核。
- **需求验收**：产品交接核对已确认约束、AC、TC 和适用原型；开发从同一计划核对候选测试报告。有指定竞品时，可从参考画面或实际操作建立基线，把采用的交互及品牌差异关联到原型和候选测试。[竞品 UI 还原](hlpm/competitor-ui.md)
- ⚠️ **hooks 模板需自测**:`hlhooks/SKILL.md` 提供的 hook 模板已对齐 Claude Code 真实协议,但启用后请按模板"验证"段实测一次,确认真的生效。

**对你的实际影响**:
- 你能让 Agent **照着文档一步步做**,但 Agent 不会因为漏一步就"无法进入下一步"
- `hl-permission` 写入项目权限；安装 `hlkb-hooks` 后，Claude Code 可在提交前按暂存路径检查知识库同步。内容质量仍需评审。
- 单独调用产品、开发或测试技能时，按本次 checkout 加载所需角色，角色出处可在交接中复核。[角色加载方式](SKILL.md#agent-使用方式)
- 多角色协作(`hlpm` + `hldev`)适合流程引导,**不适合把多 Agent 协作当流水线调度器**

## 简介

`hlskills` 是面向 AI 编码 Agent(如 Claude Code / Codex / Cursor)的**结构化开发工作流技能库**,把"从需求到上线"的完整流程拆解为可执行的子技能。每个子技能都按"阶段 + 评审 + 产出物"的方式组织,适合单人小团队或多角色协作场景。

## 核心特性

- **29 项子技能**覆盖需求分析、PRD、设计、开发、测试、发布、部署、Git 规范、API 设计、数据库迁移、错误处理、编码标准、无障碍和架构决策记录等任务。
- **19 个 Agent**:analyst / executor / code-reviewer / security-reviewer / verifier / designer / test-engineer 等专业角色
- **多角色协作**:`hlpm` （产品段，含交付后复盘） + `hldev` (开发段 15 步),支持"产品+开发"分工 + 重量评审会签 + 三项强同步 + 拒收机制
- **一体化保障**:按条件核对产品交付物，通过一致性矩阵追踪业务规则、状态机、权限、非功能要求与代码实现

## 子技能速览

| 场景 | 技能 | 命令 |
|------|------|------|
| 产品需求与交接 | `hlpm` | `Skill hlpm`（PRD 成稿默认由开发、测试、UI 检查文档缺项，可指定角色或免审。原型和用例按各阶段选择评审） |
| 接收交接包并开发 | `hldev` | `Skill hldev` (15 步, 含 4 维防御) |
| 旧项目分析/重构/Bug 修复 | `hllegacy` / `hlrefactor` / `hlbug` | — |
| UI 设计与指定竞品还原 | [hldesign](./hldesign/SKILL.md) | `/hldesign` |
| 审查/无障碍 | `hlreview` / `hla11y` | — |
| 代码质量与性能专项审查 | [hlquality](./hlquality/SKILL.md) | `Skill hlquality` |
| 硬编码凭证专项扫描 | [hlsecrets](./hlsecrets/SKILL.md) | `Skill hlsecrets` |
| 测试/发布/部署 | `hltest` / `hlrelease` / `hldeploy` | — |
| Git/API/DB/错误/编码 | `hlgit` / `hlapi` / `hldb` / `hlerror` / `hlcode` | — |
| 基础设施 | `hlsetup` / `hlhooks` / `hl-permission` / `hlmemory` / `hlkb` | — |
| 市场与竞品调研 | [hlresearch](./hlresearch/SKILL.md) | `Skill hlresearch` |
| 录屏分析与演示交付 | [hlmedia](./hlmedia/SKILL.md) | `Skill hlmedia` |
| 规划、基准测试与文档等 16 项专项流程 | [hltoolbox](./hltoolbox/SKILL.md) | `Skill hltoolbox` |
| 架构决策记录 | `hladr` | — |

## 详细说明

主入口见 [`SKILL.md`](./SKILL.md)。

## 版本演进

- **v1-v4**:基础工作流(单技能 `hlpm`)
- **v5**:三项强同步(PRD/设计/用例) + 一致性矩阵
- **v6**:非功能需求细分(性能/安全/兼容 3 个子表) + 自检报告模板
- **v7-v9**:微调
- **v10**:4 维防御机制(步骤 4.5 PRD 逐项勾选 / 7.5 PRD 走查 / 12.5 PRD 覆盖率审计 / 第 5 矩阵代码实现追踪)
- **v11**:角色边界铁律(产品不写代码) + 6 条件路径
- **v12**:版本目录管理(`docs/vN/`) + 开发完成/拒收标记文件
- **v13**:评审模式可选(分阶段评审 / 集中评审)
- **v14**:设计规范硬性约束 + 已有页面微调 diff 规范
- **v15**:多平台诚实声明 + 清理断链外部依赖 + agent 字段健康化(面向公开发布)
- **v16**:评审模式改名(联合评审 → 分阶段评审 / 3 合 1 → 集中评审) + 集中评审补全 5 角色(补回 architect/executor 视角)

- **hlpm v31**：该版引入信息架构附录。当前版本的 PRD 选型和启动分工见[产品段入口](./hlpm/SKILL.md#启动与选版)。

- **hlpm v32–v33**：增加踩坑记录、版本复盘和跨需求的全局约束去重。五项必交、三项按条件交付的校验规则见 [hlpm](./hlpm/handoff-package.md)。

本库内含各项流程、19 份角色定义和浏览器工具。内部浏览器工具需要 Playwright 和 Chromium，本地视频抽帧和剪辑需要 FFmpeg。上游及采用范围见[升级记录](./docs/upstreams.md)。

## 平台支持分级与安装

从要使用的 **hlskills 仓库根目录** 运行 `python3 hlsetup/install.py all --capabilities`，可在安装前查看三种宿主的技能入口、角色、项目 hook 和浏览器取证条件。查询和安装后的 `--check` 共用[宿主能力清单](./hlsetup/capabilities.json)。项目 hook 是否触发、角色是否独立参与和浏览器操作结果，须在实际任务中验证。

| 平台 | 安装命令 |
|------|----------|
| Claude Code | `python3 hlsetup/install.py claude` |
| Codex | `python3 hlsetup/install.py codex` |
| Cursor | `python3 hlsetup/install.py cursor` |

安装器打印实际来源。修改已链接的专项技能、角色和命令后，宿主可直接读到新内容。安装后用同一命令加 `--check` 核对入口的来源、缺失、退役情况及总索引是否与当前源码一致。修改根 `SKILL.md`、新增或退役技能后，重跑安装更新导航。来源冲突、卸载及候选归档验证步骤见 [hlsetup](./hlsetup/SKILL.md)。

## 许可证

本项目自有内容沿用原授权限制。第三方角色文件及其衍生内容保留[上游 MIT 许可](./agents/LICENSE-OMC)。
