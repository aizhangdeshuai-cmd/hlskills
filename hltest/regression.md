# 按本次改动选历史回归

缺陷修复后，在原有踩坑正文中按[踩坑记录模板](../hlkb/templates/pitfall.md)登记稳定编号、适用路径、测试用例及运行方式。每个可独立复发的问题保留自己的编号。用项目正常测试入口收集可自动化的用例，记录用例在实际套件或 CI 中的位置。手工项保留复验条件和可观察结果。

## 开工与编写用例

从本次业务动作定位页面、接口、共享规则及调用方。将预计改动的项目根相对路径传给工具，可重复传入。登记路径可以是精确文件、同一层的 `*`，或以整段 `**` 匹配零到多层目录。

```sh
python3 "$HLTEST_DIR/regression.py" --root "$PROJECT" \
  --changed src/attendance/approval.py --changed src/balance/ledger.py
```

读取命中记录及对应测试，核对根因和断言。新入口或旧条目缺少可匹配路径时，用业务动作、错误码、代码符号查[项目知识库](../hlkb/SKILL.md#找回知识)。若共用同一条规则，把新发现的调用路径补到原条目，用同一对象重走受影响入口。仅含分类标题和入口链接的 README.md 用作导航；其中登记的真实回归仍参与选测。输出的未编目文件可按本次相关性补登。

## 候选测试与放行

在候选阶段用实际 Git 差异重选。正式业务验收在对应场景登记 `"regressions":["REG-LEDGER-REPLAY"]`，沿用该问题的稳定 TC，并核对 TC 仍验证相同业务结果。一个 TC 覆盖可独立漏测的条件时，沿用[必测变体](acceptance-reports.md#必测变体)分别核对。纯技术回归登记 `scope: suite`，走项目已有测试任务。

```sh
python3 "$HLTEST_DIR/regression.py" --root "$PROJECT" \
  --base "$BASE" --candidate "$CANDIDATE" --plan "$VERSION_DIR/acceptance-plan.json"
```

普通回归省略 `--plan`。候选模式从候选提交读取登记，按两分支共同祖先至候选的改动选测，重命名核对新旧路径。工具在 `selected` 列出用例及来源，在 `uncatalogued` 提示旧记录，指定计划后在 `plan_gaps` 列出漏选或错绑的编号。退出 1 表示已登记的业务回归与计划有缺口，2 表示输入无效。已签核计划需要修订时，带上缺口回原确认方，获确认后按新摘要验收。新增、缩小或删除适用范围时，评审对应代码和调用关系，核对迁移后的测试去向。

**选中后实际执行。** 将自动用例加入对应项目的常规测试发现或 CI 任务，运行候选上的可信测试入口，核对报告含本次选中的测试与结果。人工项按原步骤复演并保留证据。必测用例遗漏、跳过、失败或缺证据都记入现有 QA 记录并阻断该范围放行。正式验收继续用[候选验收](SKILL.md#正式验收)对账业务场景及原始报告。选测工具只读登记并核对范围，不执行文档中的命令。

项目套件产出 JUnit 时，在测试任务结束后对账实际报告，多个分片重复传 `--suite-junit`。报告由 runner 在 suite 或 testcase 的 properties 写入实际候选提交 `revision`。登记的 `test_id` 对应 testcase 的 `test_id` 属性项、唯一的测试名或 `classname::name`。不同套件有同名测试时使用唯一标识。

```sh
python3 "$HLTEST_DIR/regression.py" --root "$PROJECT" \
  --base "$BASE" --candidate "$CANDIDATE" --suite-junit "$QA_DIR/unit.xml"
```

`suite_results` 按编号给出命中的自动技术回归结果。漏跑、跳过、失败、重试掩盖的失败及候选不符返回 1。CI 同时保留原测试任务的失败状态。使用其他报告格式时，按相同标识回到原报告逐项核对并记录结果。
