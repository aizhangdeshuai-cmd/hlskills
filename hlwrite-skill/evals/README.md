# 技能改版对照评测

## 执行预算与版本固定

- 开跑前固定两版提交或文件摘要、题集摘要、宿主与模型。路由题和交付题分别按下文准备会话。宿主自动注入的上下文另记为环境因素。
- 确定性回归用脚本集中执行。小改动先选受影响题；默认最多两个答题会话并发，每题仍使用独立会话。扩大题量或并发前记录质量目的、时间与调用预算。角色自审不替代独立签核。
- 每题结束即保存答案、原始日志、退出码与用量来源。中断后核对版本及已完成题，只续跑缺项；版本漂移则分开记录，失败重试原记录保留。
- 记录provider实际输入、缓存及输出字段的含义和采样截止点；累计请求量不是单次上下文大小。按实际请求去重，保留重试费用，继承日志不重复累计。字段缺失或失败时宿主填的全零占位不作已证实的零费用。扩展账单明细另存旁车文件，`metrics`沿用下文五字段。
- 将业务执行与评测、复核开销分开报告。只在同题、同环境的配对实测中比较用量；单轮小样本只报观察结果，质量下降或缺计量时不宣称节省。需要稳定性结论时增加重复轮次并保留分布。

## 题集与运行

从 hlskills 源码仓库根目录运行以下命令。`SUITE` 指向 UTF-8 JSON 题集，`SCOPE` 选择 `routing`（入口）、`delivery`（交付）或 `all`（两类）。每个选中的类别至少有一道题。两版用同一题集、模型和宿主，每位答题者只接触一个版本。比率只代表这组样本。

| 题集字段 | 每道题的格式 |
|---|---|
| `routing` | 数组，每题四项依次为题号、题面、统计分组、期望技能名。前三项为文字，无需调用技能时第四项填 JSON `null`。 |
| `delivery` | 数组，每题为含 `id`、`prompt`、`criteria` 的对象。前两项为文字，`criteria` 将每个判据编号映射到可核验的预期结果。 |

同类题号须唯一。同时评测两类时，交付题号与路由统计分组也须分别命名。省略 `--cases` 时使用评分脚本旁的 [cases.json](cases.json)。

复测上线成效回访、动态分页和赢输单归因，使用[技能场景题集](skill-methods.json)。其中 `routing` 检查选择入口，`delivery` 检查给产品、开发或 QA 的实际结论。

复测产品评审后的续办，使用[同一委派下的两道交付题](product-review-continuation.json)。按相同口径记录额外补问次数，并核对交付终点和需要本人决定的事项。

复测随库角色时可选用[角色交付题集](role-methods.json)。题号末尾数字之前是本题使用的角色名。分别运行两道预约变更题，检验角色能否按产品包的实际接收状态选对交接版本。

以下示例联合评测入口与交付。自定义题集时将 `SUITE` 换成实际路径。想分开测时，为每个范围分别发题、记分。只含交付题的题集（如 `role-methods.json`）选择 `SCOPE=delivery`。

```sh
SUITE=hlwrite-skill/evals/cases.json
SCOPE=all
python3 hlwrite-skill/evals/evaluate.py --cases "$SUITE" blind "$SCOPE"
```

1. **路由题。** 两版保持相同的可选技能集合，仅切换待测版本。逐题新开会话，只发这一题的题面，观察宿主首先实际选中的技能名。实际未触发记 JSON `null`。若只测模型根据描述选择技能，两版提供各自完整的候选描述清单，在 `host` 注明“描述分类”。
2. **交付题。** 向每题的独立会话提供本题和对应版本的技能，保留完整输出及实际产生的证据。复核人单独运行 `python3 hlwrite-skill/evals/evaluate.py --cases "$SUITE" rubric` 取得评分条件。将两版输出随机打乱，移去版本、路径等身份信息，交给看不到版本的复核人逐条判断。通过项附原文引句，必要时核对实际产物与命令记录。失败项写明遗漏或相反证据。将匿名记录映射回对应版本后评分。
3. 用相同范围的两份 JSON 作对比。未知技能名会作为误选保留，缺题、未复核、通过却缺少原文引句会列为 `incomplete` 并返回非零。已有可核查的失败记作有效评测结果。命令只核对记录、证据引句和归集分数，业务判定由独立复核人负责。

将两版记录分别保存为 `baseline-all.json` 和 `candidate-all.json`，均填本次 `blind all` 输出的 `suite_sha256`。分开测时，路由记录用 `baseline-routing.json`、`candidate-routing.json` 及 `blind routing` 的摘要，交付记录用 `baseline-delivery.json`、`candidate-delivery.json` 及 `blind delivery` 的摘要。

`routing` 中按题号填实际技能名或 `null`。省略题号、填空串或全空白都会计入 `incomplete`。在 `delivery` 中按题号填实际回答及逐条判断。每份记录标明确切版本或工作区指纹、宿主及模型。下例列出默认题集的部分字段，实际记录应填齐所选范围的题目和判据。

```json
{
  "suite_sha256": "<blind 输出的摘要>",
  "revision": "<本次版本>",
  "host": "<宿主及测量方式>",
  "model": "<实际模型>",
  "routing": {"R01": "<实际选择>", "R03": null},
  "delivery": {
    "D02": {
      "output": "<完整交付原文>",
      "checks": {
        "mapping": {"pass": true, "evidence": "<从交付原文摘录的依据>"},
        "reuse": {"pass": false, "evidence": "<指出仍然重复映射的位置>"}
      }
    }
  },
  "metrics": {"input_tokens": null, "cached_input_tokens": null, "output_tokens": null, "elapsed_seconds": null, "followups": null}
}
```

```sh
python3 hlwrite-skill/evals/evaluate.py --cases "$SUITE" score "$SCOPE" "baseline-$SCOPE.json" "candidate-$SCOPE.json"
```

只传一份记录时可先查遗漏。报告中的 `baseline` 和 `candidate` 各自保留所测范围 `suite` 及已校验的 `suite_sha256`，可和盲题包对照。路由按分组统计答对数与总数，交付按题统计通过的判据数。两份记录均有版本标识、同范围题目全部完成且宿主和模型可识别并分别匹配时，评分器才计算差额。宿主或模型缺失、全空白或标为 `unknown` 时，保留各版原始分数，比较项显示 `comparable: false`。费用字段只填宿主真实用量，缓存输入如为输入的子集，照原字段分别登记。没有计量时留空或填 `null`。每项用量差额还需要双方均有该项实测值。耗时与补问次数也需对两版采用相同的采集口径。
