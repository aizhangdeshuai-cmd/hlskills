---
name: hlcode
description: 编码约定，检查命名、类型、可变状态、重复业务逻辑和错误处理。Use when 编写、修改或审查代码，需要按项目规范核对实现时。
---

# 编码标准

---

## 命名与可读性

遵循目标语言和项目的 lint 配置、命名及组织惯例。下表为 JavaScript / TypeScript 示例。

| 类型 | 规范 | 示例 |
|------|------|------|
| 变量/函数 | camelCase | `getUserById`、`handleSubmit` |
| 组件/类 | PascalCase | `UserProfile`、`OrderService` |
| 常量 | UPPER_SNAKE_CASE | `MAX_RETRY_COUNT`、`API_BASE_URL` |

- 命名表达意图，**避免缩写**：`getUserById` 而非 `getUsr`
- 函数职责明确；超过 **50 行**时检查是否混入多个职责，按实际影响决定是否拆分
- 嵌套超过 **4 层**时检查阅读和测试成本，确认有影响再建议早返回或提取函数

---

## 不可变性与类型安全

### 不可变模式
- 优先使用展开运算符等不可变模式
- **避免直接修改**原数据

```typescript
// 好
const updated = { ...user, name: 'new' };

// 差
user.name = 'new';
```

### 类型安全（TypeScript）
- **禁止使用 `any`**，使用 `unknown` + 类型守卫替代
- 使用接口配合**可辨识联合**（discriminated union）处理多态数据

```typescript
// 好
type Shape = 
  | { kind: 'circle'; radius: number }
  | { kind: 'rectangle'; width: number; height: number };
```

---

## 文件组织

按功能模块组织：

```
src/
├── components/   # UI组件
├── hooks/        # 自定义Hooks
├── lib/          # 工具函数
├── types/        # 类型定义
└── api/          # API调用
```

- 项目已有文件规模约定时优先沿用。手写业务代码超过 300 行时检查职责并考虑拆分；生成文件、声明文件和迁移文件按其用途评估

---

## 代码味道清单

按 [hlquality 的 CQ001–CQ005](../hlquality/SKILL.md#规则清单) 核对长函数、重复代码、未处理错误、深层嵌套和魔法数字；只有证实实际影响时给出审查意见。复杂三元表达式另按项目可读性约定检查。

---

## 相关技能
- [hlreview](../hlreview/SKILL.md) — 代码审查规范
- [hlerror](../hlerror/SKILL.md) — 错误处理规范

---

> **路径规范**：本文件涉及的 `knowledge/` 路径命名遵循 `hlpm/path-conventions.md` 中央规范。
