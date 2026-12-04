---
name: hlrelease
description: 将版本、变更日志、通过的 CI 与 Git 标签绑定到同一提交，核实远端发布结果并交给部署。Use when 用户需要发布版本、推送标签或核对发布记录时调用。
---

# 发布流程

1. **确定发布目标。** 从项目配置和最近一次发布确定版本（不兼容改动升主版本、兼容功能升次版本、兼容修复升补丁）。先对照项目发布手册与生效的工作流确认目标仓库、分支、远端、版本来源，以及标签由发布者还是由流水线创建。沿用 [hldev](../hldev/SKILL.md) 交付的候选提交及未结风险。
2. **形成候选提交。** 按项目约定更新版本和发布输入。使用仓内 CHANGELOG 时核对本次条目与实际变更；由工作流生成说明时核对生成规则、版本范围和草稿发布步骤。以 `git rev-parse HEAD` 记录完整 SHA。仓内日志可用 `git show "$RELEASE_SHA:CHANGELOG.md"` 核对。分支合并、冲突处理、改版本或补日志产生了新 SHA 时，针对新 SHA 重新取得必需测试、CI 和适用的 UAT 结果。核对未解决的严重审查意见。本版有数据库迁移时，核对其回退证据。若可能丢失数据，须取得该迁移通过[数据恢复演练](../hldb/SKILL.md#数据恢复演练)的记录后再打标签。
3. **验证候选。** 在业务仓库根运行本技能的 [verify-release.py](verify-release.py)。从项目必需的 CI 工作流读取实际运行记录，逐个核对工作流名称和证据链接是否覆盖发布策略。脚本读取一个记录或记录数组；每项应含真实的 `workflowName`、`headSha`、`status` 和 `conclusion`。GitHub Actions 可用 `gh run view "$RUN_ID" --json workflowName,headSha,status,conclusion,url` 导出，其他平台从其运行结果映射等价字段。按项目发布策略逐个传入 `--require-workflow`；以下示例假设只有一个必需工作流。每个必需名称应只对应候选 SHA 的一份最终结果。重跑时取最近一次尝试；同名但不同的必需任务以配置路径或任务 ID 作为唯一名称，同时将导出的 workflowName 映射成该标识。CI 缺失、失败、仍在运行或与候选 SHA 不符即暂停。可在已验证的候选工作树中使用以下命令，各变量取本次实际值；先将 `HLRELEASE_DIR` 设为已加载的 hlrelease 技能真实目录，并确认其下有 `verify-release.py`。

   ```sh
   set -- --tag "$TAG" --commit "$RELEASE_SHA" \
     --version-file "$VERSION_FILE" --ci "$CI_EVIDENCE" --require-workflow "$REQUIRED_WORKFLOW"
   # 按下文选择参数并追加，例如生成说明使用：set -- "$@" --generated-notes "$NOTES_EVIDENCE"
   python3 "$HLRELEASE_DIR/verify-release.py" "$@"
   ```

   检查器核对候选树和可达历史中所有业务项目的 `knowledge/test/evidence/`。新标签默认核对全部历史。历史已有公开原件时，先选择目标远端仍持有的祖先引用，将 `--publication-remote "$REMOTE" --published-ref "$PUBLISHED_REF"` 加入上述共用参数。检查器从该远端的推送目的地核实基线，并检查基线之后的全部候选变更。浅检出无法覆盖此范围时补齐历史后复验。生成说明依赖流水线启动时，先运行 `python3 "$HLRELEASE_DIR/../hlgit/publication.py" "$RELEASE_SHA"` 检查待发布历史，需要基线时追加同样的远端及引用参数。通过后再触发流水线并等待 CI 及发布说明。

   脚本读取候选提交中的文件，支持 package.json、pyproject.toml 的 project.version（Python 3.11+）及纯文本版本文件。使用其他格式或动态版本的项目，从指向候选提交的干净工作树运行项目已有版本命令，将其真实输出作为 `--source-version`；采用仓内日志且已有上一发布时带上 `--previous-tag "$PREVIOUS_TAG"` 比对目标版本的说明正文。若上一发布已预写全部说明，在本版条目补记本次核实的改动或工单依据；首次发布时直接核对首个条目。CHANGELOG 位于其他路径时使用 `--changelog`。

   默认识别 Markdown 版本标题（如 `## [1.2.3] - 日期` 或 `# Release v1.2.3`）。项目使用其他版本标题格式时，可传入完整行模板，例如 `--changelog-entry '发布 {tag}'`。对于版本及说明同处一行的格式，将实际说明标成 `{note}`，例如 `--changelog-entry '{tag} | {note}'`。纯标题模板读取其下的正文。空勾选、TODO、TBD 等独立占位会被标为缺失。

   在本版章节内写清用户可见的变更，项目允许空发布时写明具体原因及可追溯依据。检查器会核对当前章节有正文，跳过分类标题、注释、链接定义和代码示例。发布者对照实际改动核实说明及依据，并核对 CI 记录来源与必需工作流清单。
   项目从流水线生成说明时，从指定提交的可信运行下载说明正文与元数据。用 `--generated-notes "$NOTES_EVIDENCE"` 替代仓内日志参数。JSON 对象含 `headSha`、`tag`、`workflowName`、`url` 和实际渲染的 `body`；`url` 使用生成任务所在的 CI 运行链接，同时将该运行加入 `--ci` 和 `--require-workflow`。从运行记录核实产物归属，逐条对照上次发布后的实际变更。生成前先核对项目要求的前置 CI；获准触发草稿后，等生成工作流成功再验说明、草稿内容及预期产物。直接发布的流水线在发布后复验这些结果。

4. **按项目触发发布。** 若手册指定发布者创建并推送标签，确认第 3 步成功后执行 `git tag -a "$TAG" "$RELEASE_SHA" -m "Release $TAG"`。重复发布时，先核对已有标签的对象和提交。仅在完全吻合时复用；发现同名冲突就报告并停止。
   标签由流水线创建时，按项目规定的发布分支或调度入口启动获准的流程。若分成生成草稿和公开发布两步，确认候选证据与该草稿一致后按授权发布。此路径跳过本地打标签与推标签命令；发布后用相同候选参数加 `--remote "$REMOTE" --pipeline-tag` 核对远端标签解引用到该提交，即使本地尚无此标签也可核验。

5. **推送与交接。** 向用户展示远端、版本、完整 SHA、日志摘要和必需 CI 结果，手动标签模式按对应授权执行以下推送。流水线管理标签时按第 4 步的工作流发布。

   ```sh
   TAG_OBJECT=$(git rev-parse --verify "refs/tags/$TAG") &&
     test "$(git rev-parse --verify "$TAG_OBJECT^{commit}")" = "$RELEASE_SHA" &&
     python3 "$HLRELEASE_DIR/verify-release.py" "$@" &&
     git push --no-follow-tags -- "$REMOTE" "$TAG_OBJECT:refs/tags/$TAG" &&
     python3 "$HLRELEASE_DIR/verify-release.py" "$@" --remote "$REMOTE"
   ```

   两次检查使用相同的版本与日志参数。发布由标签触发时，继续核对该提交的发布任务成功、预期产物存在；失败或未结束时记为发布未完成。同名远端标签冲突需人工决定，禁止强推覆盖。记录远端、标签、完整 SHA、CI 与发布记录，以及存在构建产物时的不可变标识（如镜像摘要）。发布记录归入 `knowledge/releases/`，复用已有记录并引用 `knowledge/test/reports/` 中本次验收结论。原始运行材料保存在本地 `knowledge/test/evidence/`。用户只选发布时交付这份记录。已选部署时，将成功发布的记录交给 [hldeploy](../hldeploy/SKILL.md)，由部署方核对目标环境与部署授权。
