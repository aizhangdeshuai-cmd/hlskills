# 踩坑记录模板(pitfalls)

> 复制本文件, 重命名为 `{slug}.md` 放到 `knowledge/pitfalls/`。
> 本类别是**失败知识**(negative knowledge):踩过什么坑、根因是什么、以后怎么避——
> 与 ADR 的分工: ADR 记"选了什么、为什么", pitfalls 记"什么失败了、别再犯"。
> 维护: hlbug 步骤 14(修 bug 强制沉淀,与修复同 commit); hlpm/hldev 复盘(12.5/15.5)发现的坑同步进来。
> 跨版本复盘时，按 hldev 的 `delivery.md` 步骤 15.5 将重复出现的根因与对应版本的记录一起核对。

## 条目格式(每个坑一节)

### {slug}: {一句话说清坑是什么}

- **场景**: {在什么操作/版本/模块下踩到的}
- **现象**: {表现出来的症状(报错/行为异常/返工)}
- **根因**: {为什么发生——写到最底层原因,不停在症状}
- **怎么避**: {以后的具体做法/检查点,可执行、可核对}
- **同根因入口**: {触发缺陷的入口、共享代码与相邻调用方路径，逐项写适用条件、核对结果及待补项}
- **引入版本**: {vN,首次踩到的版本}
- **修复版本**: {vN,修复落地的版本;未修复写"未修复"}
- **关联**: {原报障或 QA 报告、相关 ADR / PRD 条款、模块测试库条目及实际测试文件或函数}
- **回归证据**: {修前版本、复现命令或人工步骤、实际失败断言；修后候选、同一检查的实际结果、原始报告位置。自动用例写日常发现它的套件或 CI 任务及对应报告项。人工项写执行人、环境和实测记录。缺证据写明原因}

## 修复后的回归登记

每项独立回归检查在所属根因条目中登记一次。先查已有稳定 `REG-…` 和用例编号，再新增或更新。模块测试库、原报障和验收计划引用同一条登记。将下面对应的单行 JSON 注释换成项目实值，写到 Markdown 代码围栏**外**。选测工具忽略围栏内的示例。

```html
<!-- hl-regression {"id":"REG-ORDER-EXPORT","paths":["src/orders/export.py","src/orders/filters.py"],"test_id":"TC-021","mode":"auto","command":"python3 -m pytest tests/orders/test_export.py::test_export_filtered"} -->
<!-- hl-regression {"id":"REG-ORDER-SPACING","paths":["src/orders/cards/**","src/styles/cards.css"],"test_id":"TC-022","mode":"manual","steps":"Safari 14.0 打开含两条订单的列表，确认两张卡片间距与设计稿一致并保存截图。"} -->
```

- `paths` 填项目根相对的文件或路径模式，覆盖触发缺陷的源码、共享依赖及相关入口。按实际调用关系确定范围。
- `mode:auto` 的 `command` 填在项目根实际跑过的命令。`mode:manual` 的 `steps` 填可复跑的条件、操作和预期。原始运行证据在正文引用。
- `scope` 省略时为 `acceptance`，`test_id` 填实际业务用例 `TC-数字`。正式计划在相同 TC 的 `regressions` 数组关联此 `REG-…`。缺少场景或关联时先修订并重新确认计划及摘要。纯技术约束填 `"scope":"suite"`，`test_id` 引用项目已有测试点（如 `UT-BL-003`），随该测试套件提交运行证据。后续选测方法见当前加载的 hltest 技能内的 `regression.md`。

## 示例

### safari-flex-gap: Safari 下 flex gap 不生效导致布局错乱

- **场景**: v2 订单列表页在 Safari 14 下卡片间距消失
- **现象**: 页面挤成一团, Chrome 正常
- **根因**: Safari 14 不支持 flex 容器的 `gap` 属性, 设计稿默认按现代浏览器写
- **怎么避**: 涉及间距一律用 margin 或查 caniuse; 设计稿评审(6b.6)加"目标浏览器矩阵"核对项
- **引入版本**: v2
- **修复版本**: v2(hotfix)
- **关联**: `knowledge/doc/v2/prd.md` §非功能需求-兼容
