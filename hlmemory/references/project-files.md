# 项目记忆建档模板

在 `.hl/memory/` 内按实际需要选用以下文件。填写已核实的项目内容，已有长期记录时引用原文位置。

## project.md

```markdown
# 项目记忆

## 基本信息
- 项目名称、目标、关键干系人、约束条件

## 当前阶段
- 阶段、活跃分支、最近里程碑及依据
```

## techstack.md

```markdown
# 技术栈

## 前端
- 框架、UI 库、状态管理及版本依据

## 后端
- 语言与框架、数据库、ORM 及版本依据

## 基础设施
- 部署、CI/CD、监控及配置位置
```

## architecture.md

```markdown
# 架构决策

## 模块划分
- 模块职责、入口目录及调用关系

## 关键 ADR
- 决策主题及生效范围，引用 knowledge/adr/ 中的原件

## 数据流
- 一条实际业务路径经过的组件与数据存储
```

## conventions.md

```markdown
# 约定与规范

## Git
- 提交、分支及合并约定

## API
- 命名、错误格式及鉴权

## 数据库
- 迁移和兼容要求

## 编码
- 项目已有的命名与静态检查规则

## 部署
- 交付检查和健康检查入口
```

## 工作区与证据核对示例

保存进度和续做时都在任务所在目录核对。以下示例在仓库根运行，路径换成会影响本次结论的实现、用例和输入。

```sh
git rev-parse --show-toplevel
git branch --show-current
git rev-parse --verify HEAD
git status --short --untracked-files=all -- src/export.py tests/test_export.py
```

分离 HEAD 时分支名为空，记下实际提交。新仓库尚无提交时注明“尚无提交”。状态首列是暂存区，次列是工作树，`??` 是未跟踪文件。已修改或未跟踪的普通文件，用 `git hash-object --no-filters -- src/export.py` 记录验证所读工作树内容的标识。验证针对暂存版本时，用 `git rev-parse --verify :src/export.py` 取暂存内容的标识。路径删除时记录删除状态。只填实际核对过的对象。

| 续做时观察到的情况 | 该怎样继续 |
|---|---|
| 同一 HEAD 上，上次用于验证导出的 `src/export.py` 仍显示 ` M`，但工作树内容标识不同 | 上轮结果只对应旧内容。在当前工作树重跑导出用例，把实测结果与新标识记入同一个 `working.md`。 |
| 在无 Git 的目录继续校对产品手册，旧记录只写“章节已核对” | 打开本次手册和原始资料，复核下一段依赖的结论，补记文档版本、章节及结果。原件缺失时标记受阻范围。 |
