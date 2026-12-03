# 一个开发者改订单列表的空状态

店主点“待发货”看到“暂无数据。”，误以为所有订单都没了。本次只换这句提示。可以直接打开[示例页面](orders.html)，在“待发货”和“全部订单”之间切换。

| 阶段 | 单人如何办理 | 交给下一步什么 |
|---|---|---|
| 产品 | 按 `existing --scale micro` 写[一页 Mini PRD](prd.md)。把准确文案和切回后的预期写在[同一条浏览器用例](TC-01.steps)中，由 AC 引用。 | 一张功能卡、两条 AC、一条能重走的用户路径 |
| 开发 | 在旧版上跑用例，核对它在空态文案处失败。沿用订单列表和筛选事件，只改提示文字。 | 可查看差异的候选提交 |
| 验证 | 在候选上运行原用例。打开列表、筛出空结果、切回全部，核对订单重现且提示隐藏。 | 候选完整 SHA、浏览器退出码、实测画面和运行日志 |

在仓库根目录运行下列命令。需要 Git 和[已装好 Chromium 的浏览器工具](../../../browser_tools/README.md#命令行工具准备)。

```sh
python3 hlpm/examples/order-list-empty/replay.py
```

回放先检查 Mini PRD，再在临时目录建立独立 Git 仓库。脚本会打印保存路径。打开 `baseline/empty.png` 和 `candidate/empty.png` 比较同一操作的两个结果，`candidate/orders.png` 是切回后的画面。各目录的 `revision.txt` 和 `browser.log` 可核对版本与实测输出。用 `git -C 临时目录/project show HEAD` 查看这次代码改动。

本例使用本地脱敏订单，回放覆盖这个页面的前端行为。实际项目进入正式交接时，选择 `--delivery handoff`，将这两条 AC 和回放步骤放入本版验收计划，按[交付清单](../../handoff-package.md)补齐 Mini 分册、原型证据、矩阵与自检。开发从签收包实施，正式 QA 在真实候选上按[确认计划和交接摘要](../../../hltest/SKILL.md#正式验收)复验。
