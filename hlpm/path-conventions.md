---
name: hlpm-path-conventions
description: >-
  按阶段说明交付文档的位置、版本目录、命名与归档规则。产品分册随同版 PRD 存入选定版本目录，支持 knowledge/doc/vN/ 与 docs/vN/。用户询问输出路径、目录组织或文件命名时使用。
---

# 交付文档完整目录规范

产品、开发、测试和知识库技能共用此规范。启用知识库的项目按第二节查找资料。单版包继续沿用本节的发现、接收与复验流程。

---

## 零、版本目录与状态

### 0.1 发现版本

从目标项目根运行随技能分发的 [version.py](version.py)。`HLPM_DIR` 指向本次加载的 hlpm 目录。`list` 只读扫描 `knowledge/doc/` 和 `docs/` 下的 `vN` 子目录，N 是从 1 起的整数。输出 JSON 的 `versions` 按数值排序，每项有 `version`、相对于项目的 `path` 和 `state`；`next` 是默认输出到 `knowledge/doc/` 时的建议路径。

```sh
python3 "$HLPM_DIR/version.py" list .
# 继续现有包时使用选定的编号或路径；同号须指定路径
VERSION_DIR=$(python3 "$HLPM_DIR/version.py" resolve . docs/v7) || exit 1
```

### 0.2 选择版本

- 已指定版本目录时优先解析该目录。只给编号且两个根均有同号时，脚本列出两个实际目录并返回非零，待选定后继续。
- 创建产品版本时，有 ready 或 rejected 包就列出实际目录，让用户选续写或新建；accepted 表示开发正在使用，completed 和 archived 作为历史保留。新建时将命令返回的绝对路径用作 `VERSION_DIR`。使用知识库时运行 `python3 "$HLPM_DIR/version.py" new .`。按[项目启动检查](../hlkb/SKILL.md#项目启动检查)跳过建库时，优先复用已选的包或交付位置；需要新版本包时运行 `python3 "$HLPM_DIR/version.py" new "$PROJECT" --output-root docs`，创建 `docs/vN/`。编号取两根中的最大编号加 1，无历史版本时为 v1。
- 开发段接收已交接的明确路径。缺少路径时选本次任务对应的可接收包，如有歧义先核对。accepted 版本可续办开发。conflict 表示已有互斥标记并存，应保留现场并核实记录后再继续。
### 0.2.1 旧版本原地续写

在交付摘要写明版本目录和适用条件。后文用 `{version_dir}` 表示这一实际目录，`{ver}` 仅表示如 v7 的编号。续修的文档、拒收单和标记全部写回选定目录。启用知识库时，跨版本共享文档放在 `knowledge/`。跳过建库时，在已选交付位置保存本期必需的设计、测试及交付证据。

### 0.2.2 包身份与复盘

跳过建库时，将本期复盘写到所选包的 `$VERSION_DIR/retro.md`（或已约定的位置），产品与开发依次更新同一份记录。交接时给出实际路径。

使用知识库时，从项目根运行 `python3 "$HLPM_DIR/version.py" retro . "$VERSION_DIR"`。输出 `packages[0].package` 是包相对项目的路径，`report` 是该包唯一的复盘位置。新库在 `knowledge/releases/` 按包相对路径保存，例如 `docs/v7` 对应 `knowledge/releases/docs/v7.md`，`knowledge/doc/v7` 对应 `knowledge/releases/knowledge/doc/v7.md`。已有按包路径存放的 `knowledge/retro/` 记录在原处续写，同一包在两处都有记录时先核对现行原件。版本包内保留到所用报告的链接。创建父目录后在报告首部登记实际包路径，各阶段按同一包和章节更新。阶段结论关联本次修订、验证日期，开发完成时记录候选 SHA 与完成日期。

早期的 `knowledge/retro/v7.md` 保存在原处。命令在 `legacy` 中列出旧文件及其可能对应的包。首次续办时依据旧记录中的包路径、交接记录或提交确认归属，再把该包已有的阶段结果和旧文件引用记入对应 `report`。同号旧文件归属不明或混有多包时，只采用能确认来源的部分，其余列入待核。统计按 `package` 去重，产品和开发的同包记录算一期。

### 0.3 接收、拒收与复验

状态脚本只记录已经做出的决定。文件检查与人工内容验收见[产品交接清单](handoff-package.md)。

| list 输出 | 空标记 | 可做的工作 |
|---|---|---|
| ready | 无 | 待产品打包或开发接收，按条件继续。 |
| rejected | `.dev-rejected` | 开发在 `{version_dir}/handoff-rejection.md` 追加问题、定位与日期，再执行 `mark "$VERSION_DIR" reject`。产品追加修订证据，重新执行步骤 9.5、11 和 12，刷新摘要与哈希后将原包交回复验。 |
| accepted | `.dev-accepted` | 开发第 0 步对文件与适用内容均验收通过后执行 `mark "$VERSION_DIR" accept`。复验通过时替换拒收标记，拒收单和修订历史保留。 |
| completed | `.dev-completed` | 第 13 步验证开发成果后，由写入角色根据 verifier 结论执行 `mark "$VERSION_DIR" complete`。发布与部署有各自的证据。 |
| archived | `.product-archived` | 产品决定归档待接收或已拒收的包时执行 `mark "$VERSION_DIR" archive`。之后的发现操作仍展示历史状态。 |

```sh
# 命令格式。动作只选本次实际决定的一项。
python3 "$HLPM_DIR/version.py" mark "$VERSION_DIR" accept
```

重复同一动作可安全重试。无标记的新旧包均按 ready 处理。旧 `.dev-rejected` 可走同一复验流程，旧 `.dev-completed` 和 `.product-archived` 可直接识别。迁移前已进入开发但无 accepted 标记的版本，沿用原接收记录或复验后登记 accept。状态冲突、并发争用或目录错误会返回非零并说明原因。

### 0.4 完整目录结构（含版本目录）

完整知识库见下文第二节。每个版本包按交付终点使用同版文件。完整产品交接包含 PRD、用例快照、非功能需求、一致性矩阵、自检和验收计划及其来源摘要。涉及设计、竞品或选交分册时，在包内增加相应原件及引用。开发技术方案与其依据的同版 PRD 共用目录。

### 0.5 与"文档深度 ≤ 4 层"规则的关系

**标准路径的目录深度**：

- 旧路径(v12-v28)：`docs/v1/prd.md`（深度 2)
- 新路径(v29 起)：`knowledge/doc/v1/prd.md`（深度 3,**符合 ≤ 4 限制**）
- 设计稿：`knowledge/doc/v1/design/order-detail.html`（深度 4,**符合 ≤ 4 限制**）

测试证据按轮次及工具原有结构存放，复盘按包路径区分同号版本。这两类目录保留可复算的相对引用。

---

## 一、根级规则

### 1.1 项目根目录定位

- **项目地址已知**（`.hl/memory/` 存在 或 用户已指定）→ 输出到项目根目录的对应子目录
- **项目地址未知** → 🚨 **立即向用户提问**："请指定项目根目录地址"，用户回复后再输出文件
- **严禁**将文件输出到 `/tmp`、`~` 等临时或个人目录

### 1.2 命名规范（强制）

| 规则 | 说明 | 唯一例外 |
|------|------|---------|
| 文件名 | 新文档优先用小写和短横线 | 索引、已有模板、工具产物及项目约定沿用原名 |
| 路径深度 | 普通交付文档保持在 4 层以内 | 原型组件、测试证据和按包归档的复盘见 §0.5 |
| 文件后缀 | 依据实际内容选用 Markdown、HTML 或 JSON 等 | 截图、录屏和原生报告保留原格式 |
| 目录名 | 知识库分类沿用第二节固定名称 | 已有项目路径见 §0.2.1 |

### 1.3 特殊根目录文件（不在 `knowledge/` 下）

| 文件 | 路径 | 原因 |
|------|------|------|
| `CHANGELOG.md` | 项目根目录 | 业界惯例（GitHub / npm / Cargo 等放根目录） |
| `DESIGN.md` | 项目根目录 | 6a.1 步骤的跨目录兜底（项目级而非文档级） |
| `knowledge/` | 项目根目录 | 新知识库目录见第二节。可入库文档随代码提交，原始测试证据本地保存。 |
| `.hl/memory/` | 项目根目录 | hlskills 体系约定的 AI 跨会话工作记忆目录(hlmemory 维护)。点开头隐藏,因属工具内部状态非正式交付 |

---

## 二、完整目录结构

新库采用以下默认结构。分类入口列出项目已采用的内容，具体方案、用例、报告和交接材料按本期实际工作生成。

```text
knowledge/
├── README.md                 # 全库目录，含分类入口、负责人和现行版本
├── glossary.md               # 业务术语、别名和代码名称
├── doc/
│   ├── prd.md                # 跨版本需求索引，单独一行指向当前交接包
│   ├── user/                 # 用户手册和操作说明
│   └── vN/                   # 第 N 版方案、PRD、原型、用例和交接材料
├── standards/                # 开发规范和项目示例
├── design/                   # 项目设计规范
├── architecture/             # 系统边界、模块、依赖和数据流
├── security/                 # 访问控制、敏感数据和审计
├── pitfalls/                 # 踩坑记录、根因和复验
├── test/                     # 测试资料统一入口
│   ├── standards/            # 测试规范、准入和退出条件
│   ├── cases/                # 按模块长期维护的全部测试用例及其自动化位置
│   ├── reports/              # 每轮测试报告与验收结论
│   └── evidence/             # 截图、录屏等原始证据，本地留存，不推送到仓库
├── api/                      # 接口契约
├── db/                       # 数据库与迁移
├── enums/                    # 枚举和取值
├── adr/                      # 架构决策
├── state-machines/           # 状态与转换
├── error-codes/              # 错误码及处理
├── events/                   # 业务及系统事件
├── integrations/             # 外部系统集成
├── ops/                      # 环境、配置、运行及回滚
└── releases/                 # 版本变化、兼容、已知问题及该版复盘
```

`knowledge/doc/prd.md` 以稳定需求 ID 关联版本，当前版本写作 `[当前交接包](v2/prd.md)`。继续项目根下的 `docs/v2/` 时，链接为 `[当前交接包](../../docs/v2/prd.md)`。旧库仅有 `knowledge/prd.md` 时，沿用该文件相对链接 `doc/v2/prd.md` 或 `../docs/v2/prd.md`。历史版本保留普通链接。

同版包内的 `tech-design.md`、`prd.md`、`design/`、`test-cases.md` 和交接清单互相引用。长期用例在 `test/cases/` 以 TC、模块、引入版本关联本版快照；每轮结论在 `test/reports/` 记录候选 SHA、通过和未测项，以及证据的轮次、位置或制品号。原型 HTML 及运行所需字体、图标和交互配方属于设计源文件。原始截图、录屏及带帧的采集目录完整留在 `test/evidence/<轮次>/`，交接提供获准的制品位置和已有摘要。换工作区时按记录恢复原件、保持目录关系，再执行交接或评分命令；必需原件缺失时记录待补。

已有 `knowledge/tests/`、`knowledge/qa/`、`knowledge/user/` 等历史资料可在新入口关联，已验收包继续使用其实际位置、报告和摘要。历史全局技术方案按其适用版本注明来源，新的技术方案随本版交付。

---

## 三、14 项交付物完整路径映射

### 3.1 产品段交付物（5 类必交及 3 类按需交，归入所选版本目录）

| # | 交付物 | 路径 | Agent | 步骤 |
|---|--------|------|-------|------|
| 1 | 竞品分析报告（选择竞品范围时） | `{version_dir}/analysis/competitive-analysis.md` | `analyst` 核证，主代理形成建议并写入 | 需求澄清步骤 2；PRD 步骤 4 写入同版目录 |
| 2 | PRD 及已选产品分册 | `{version_dir}/prd.md` 和 08、09 已选文件 | `analyst` 生成 → 写入文件 | 4 |
| 3 | 设计稿 | `{version_dir}/design/<相对页面路径>.html` | `designer` | 6b |
| 4 | 设计稿截图 | `knowledge/test/evidence/<轮次>/<页面父目录>/screenshot-<文件主名>.png` | `designer` 优先用开发工具自带浏览器 | [6b.5](design-stage.md#6b5-截图与回填) |
| 5 | 验收标准与用例快照 | `{version_dir}/acceptance-criteria.md`（分册版）、`{version_dir}/test-cases.md` | `test-engineer`（产品验收用例） | 8 |
| 6 | 非功能需求 | `{version_dir}/non-functional-requirements.md` | `analyst` 生成 → 写入文件 | 4 起草、10 交接复核 |
| 7 | 一致性矩阵（关联验收编号与验证方法） | `{version_dir}/consistency-matrix.md` | `analyst` 生成 + `verifier` 验证 | 9.5 |
| 8 | 自检报告 | `{version_dir}/handoff-self-check.md` | `analyst` 生成 → 写入文件 | 11 |

一致性矩阵的机器可读附件是同目录的 `acceptance-plan.json` 和来源摘要 `acceptance-sources.sha256`。自检报告保存本次交接输出的 `plan_sha256`（验收计划）与 `spec_sha256`（PRD 及其已选分册、用例和非功能需求）。涉及 UI 时，交接同包的 `design/interaction-check.md` 及其引用的实际运行证据。[交接格式](handoff-package.md)

每个约定提供截图的页面在本轮证据目录按 `design/` 的相对层级保存，例如 `components/cart.html` 对应 `components/screenshot-cart.png`，`orders.diff.html` 对应 `screenshot-orders.diff.png`。在验收计划登记项目相对的 `evidence_dir`。旧包未登记该字段时从 `design/` 读取，同名页面唯一时也支持旧版集中截图。

### 3.2 开发段交付物（6 项，hldev 步骤 13 验收）

| # | 文档 | 路径 | 负责 Agent | 步骤 |
|---|------|------|-----------|------|
| 9 | 技术设计文档 | `{version_dir}/tech-design.md` | `architect` | 3 |
| 10 | 架构决策记录 | `knowledge/adr/NNNN-<slug>.md` | `architect` | 3 |
| 11 | 用户操作手册 | `knowledge/doc/user/manual.md` | `writer` | 13 |
| 12 | 帮助文档 | `knowledge/doc/user/help.md` | `writer` | 13 |
| 13 | 变更日志 | `CHANGELOG.md`（根目录） | `executor` | 13 |
| 14 | 回滚方案 | `knowledge/ops/rollback.md` | `architect` | 13 |

开发段步骤 10 另行更新跨版本的总测试库 `knowledge/test/cases/{module}.md`，其内容按 hlkb 的总测试库规范验收。

### 3.3 项目记忆（1 项，可选，由 hlmemory 技能管理）

| # | 文档 | 路径 | 负责 Agent |
|---|------|------|-----------|
| 15 | 项目记忆文件 | `.hl/memory/*.md` | 详见 hlmemory 技能 |

---

## 四、关键路径的细化规则

### 4.1 设计稿命名（knowledge/doc/{ver}/design/*.html）

**kebab-case + 单数**，示例（来自 `consistency-rules.md` 矩阵）：

```
knowledge/doc/{ver}/design/order-detail.html
knowledge/doc/{ver}/design/refund.html
knowledge/doc/{ver}/design/cart.html
knowledge/doc/{ver}/design/register.html
knowledge/doc/{ver}/design/login.html
```

**反例（不允许）**：
- `knowledge/doc/{ver}/design/order_detail.html`（下划线）
- `knowledge/doc/{ver}/design/orders.html`（复数）
- `knowledge/doc/{ver}/design/pages/order-detail.html`（路径深度 > 4）

### 4.2 设计规范文件查找优先级（6a.1 步骤）

按以下顺序回读实际内容。采用第一份对本项目生效、给出已确认视觉或交互要求的规范。只有分类标题、导航或占位文字时继续下一项，索引指向有效规范时跟随其链接。

```
1. knowledge/design/spec.md       ← 主规范
2. knowledge/design/SKILL.md      ← 次规范
3. knowledge/design/ 内含适用设计要求的条目
4. 项目根目录 DESIGN.md            ← 跨目录兜底
5. hlkb 搜索 hllegacy:ui          ← 已归档在其他知识条目中的前端规范章节，回读适用范围与核验状态
```

如全部未找到，输出"未发现设计规范"报告，继续后续步骤。

### 4.3 ADR 命名（knowledge/adr/NNNN-*.md）

**NNNN = 4 位顺序编号**（如 `0001-use-postgresql.md` / `0002-adopt-microservices.md`）

- 编号递增，不重用
- 删除 ADR 不重排编号（保留历史）
- 取代时新建 ADR 并在旧 ADR 中标注"已被 NNNN 取代"

### 4.4 一致性矩阵版本号（knowledge/doc/{ver}/consistency-matrix.md）

**文件内版本号 ≠ 文件路径**：路径始终是 `consistency-matrix.md`（无版本号），版本号在文件内部标记。

```
PRD v2 / 设计 v2 / 用例 v2  → 一致性矩阵 v2
```

---

## 五、与现有文件的引用关系

| 引用方 | 引用内容 | 引用位置 |
|--------|---------|---------|
| `SKILL.md`（主入口） | "所有产出文件路径详见 `hlpm/path-conventions.md`" | 「通用规则：文件输出路径」 |
| `hlpm/SKILL.md` | 引用产品交接清单 | 「11、12. 自检与打包」 |
| `hlpm/handoff-package.md` | 8 项交付清单 + 交付包总览 | 顶部交付清单 + 交付包总览段 |
| `hlpm/consistency-rules.md` | 设计稿 HTML 路径示例 | 「业务规则覆盖矩阵」 |
| `hldev/SKILL.md` | 6 项补充交付物路径 | 「交付文档清单（开发段补充）」 |

**维护原则**：本规范是**单一可信源**。如其他文件的路径与本规范冲突，**以本规范为准**；其他文件应在评审时同步更新。

---

## 六、变更管理

修改本规范需同步更新：
1. `SKILL.md`（如修改根级规则）
2. `hlpm/SKILL.md`（如修改产品段路径）
3. `hldev/SKILL.md`（如修改开发段路径）
4. `handoff-package.md`（如修改产品段交付清单）
5. `consistency-rules.md`（如修改设计稿命名）

变更记录：
- v8：新建本规范文档，解决"路径散落 3 文件 + 不完整 5 问题"
- v12：新增"零、版本目录管理"章节，每次产品段流程产出 8 项交付物到独立 `docs/vN/` 目录；启动时自动扫描历史未开发版本并询问用户。**所有 3 个引用方文件必须同步更新路径**（含 `{ver}` 占位符）
- v18：产品段交付物由 8 项扩为 9 项(新增"设计稿截图" `screenshot-<page-name>.png`,6b.5 触发)；交付物总数 14 → 15。**所有引用方文件同步更新计数与表格**
- v19：验收标准合并入一致性矩阵 §1"业务规则覆盖矩阵"的"验收方法"列,原独立文档 `acceptance-criteria.md` 取消；产品段交付物由 9 项减为 8 项(5 必出 + 3 条件出),交付物总数 15 → 14。**所有引用方文件同步更新计数与表格**
- v23：设计稿单文件化（单文件 .html + bl-marker 钉点）；接入时 `cp hlpm/templates/bl-marker/bl-marker.{css,js} docs/{ver}/design/`，`docs/{ver}/design/` 目录新增 `bl-marker.css` / `bl-marker.js` 两个资产文件
- v24：PRD 附录 A-G；附录 G 在 `prd.md` 内部，无新增文件，无路径影响
- v25：取消需求规模（轻量/标准/复杂）选择，一律按复杂需求标准；无路径影响
- v29：生成文档根 `docs/` → `knowledge/`,版本快照 `docs/vN/` → `knowledge/doc/vN/`;全局文档 `docs/{design,adr,user,qa}` → `knowledge/` 同名目录,`docs/tech-design.md` / `docs/rollback.md` → `knowledge/` 下;深度规则 ≤ 3 → ≤ 4(快照区多一层);0.2 扫描双读兼容老 `docs/v*/`,新写入只进 `knowledge/`;既有版本按原目录续写(§0.2.1)
- v31：PRD 附录 A-H;附录 H 信息架构在 `prd.md` 内部,无新增文件,无路径影响
- v32：知识库新增 `knowledge/pitfalls/`(踩坑记录,hlbug 步骤 14 强制)与 `knowledge/retro/v{N}.md`(版本复盘,hlpm 12.5 + hldev 15.5);两者归 hlkb 13 类总库,目录树同步
