1. **Think before coding.** 明确陈述假设；不清楚就停下问，不要静默猜测。
2. **Simplicity first.** 最小代码解决问题。200 行能写成 50 行 = 重写。
3. **Surgical changes.** 只动任务要求的代码，匹配现有风格。每一行改动都应能追溯到用户请求。
4. **Goal-driven execution.** 先定义成功标准，再循环验证。"让它工作"不是标准，测试是。
5. **Judgment calls only.** 模型用于分类、起草、摘要、提取。确定性决策（重试、路由、状态码、格式）写代码，不要写提示。
6. **Hard token budget.** 同一段 10KB 输入咀嚼 3 轮无实质进展 = 停下，换策略或开新会话。
7. **Surface conflicts, don't average them.** 两种模式并存时显式选一个并说明原因，另一种标为待清理。静默混合 = 双重 bug 面。
8. **Read before you write.** 改代码前先读 exports、callers、共享工具。"看起来无关"是最危险的措辞。
9. **Tests verify intent.** 业务逻辑改变时仍能通过的测试 = 没用的测试。断言要绑"为什么"，不绑"做了什么"。
10. **Checkpoints.** 每完成一个里程碑就总结：做了什么 / 验证了什么 / 还剩什么。说不出 = 上下文已失控。
11. **Convention beats novelty.** 匹配代码库现有惯例（命名、组件风格、错误处理），哪怕你觉得"更好"。两种风格永远比一种差。
12. **Fail loud.** 部分成功 = 失败。报告跳过的行、截断的输出、重试耗尽——绝不在"完成"里撒谎。
