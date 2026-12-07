---
name: hldeploy
description: 部署规范，覆盖CI/CD流水线（lint→typecheck→test→build→deploy）、部署策略（滚动/蓝绿/金丝雀）、Docker多阶段构建、健康检查（/health+/health/detail）、部署后金丝雀监控（控制台错误/性能回归/页面故障检测）、应用回滚和数据库恢复。Use when 用户需要 CI/CD 部署或发布后金丝雀监控时调用。
---

# 部署规范

> ## ⚠️ 能力边界声明
>
> 本技能"硬性关卡/强同步/会签"是**文档纪律**,靠 Agent 自觉 + 用户手动打断,**非** Claude Code runtime 强制(漏一步不自动阻断;Agent 模型弱或 prompt 冲突时关卡可能失效,需手动打断重读)。详见 [能力边界声明](../README.md#能力边界声明请先读) 「⚠️ 能力边界声明」。

## 接收发布版本

从 [hlrelease](../hlrelease/SKILL.md) 或项目现行发布系统取得远端、标签、完整提交、必需 CI、发布任务结果与构建产物标识。在部署前以对应远端核对标签解引用到的 SHA，确认镜像摘要／软件包就是该次成功发布的产物；仅有本地标签或候选分支时返回发布段。重部署历史版本沿用该版本的发布记录。只对已获授权的环境和产物执行操作。

标签由流水线创建时，复用交接记录中的版本、CI、必需工作流及说明参数，运行 [verify-release.py](../hlrelease/verify-release.py) 并追加 `--remote "$REMOTE" --pipeline-tag`。这条只读检查直接读取远端标签，适用于部署工作区没有本地标签的情形。对照同次成功发布的产物摘要，检查草稿已按项目约定发布，再进入环境检查。

## 通用纪律

🚨 **部署前用户确认（硬性关卡）**
- CI/CD 流水线（lint→typecheck→test→build）可自动执行
- **deploy 步骤前必须等待用户确认**，向用户展示：
  - 部署策略（滚动/蓝绿/金丝雀）
  - 目标环境（staging/production）
  - 当前与上一版本的不可变标识，及发布记录中对应的 SHA
  - 回滚方案
- 用户确认后方可执行部署，**严禁自动部署**

---

## CI/CD 流水线

```
lint → typecheck → test → build → deploy
```
- 任一阶段失败即停止，不继续后续阶段
- 部署前核对既有必需流水线，与发布记录中的 SHA 和产物绑定；按项目约定对目标环境运行部署前检查。

---

## 部署策略

| 策略 | 适用场景 | 特点 |
|------|---------|------|
| **滚动更新** | 常规发布 | 逐步替换实例，无额外资源消耗 |
| **蓝绿部署** | 需要瞬时切换/回滚 | 两套环境，切换瞬间完成 |
| **金丝雀发布** | 高风险变更 | 逐步放量，先小比例验证 |

---

## Docker 规范

- 使用**多阶段构建**（multi-stage build）减小镜像体积
- 不在镜像中硬编码密钥，通过环境变量注入
- 使用非 root 用户运行应用
- 基础镜像使用 `alpine` 或 `slim` 版本

---

## 健康检查

HTTP 服务按项目已有契约选定探活和依赖就绪检查。例如：

| 端点 | 用途 | 响应 |
|------|------|------|
| `/health` | 简单探活 | 200 OK |
| `/health/detail` | 依赖可达性 | JSON：各依赖状态 |

**启动顺序**：应用启动 → 健康检查通过 → 开始接收流量

---

## 部署后金丝雀监控

部署前记录当前版本与正常健康响应。纯 API 或 CLI 使用真实接口请求或命令验收及对应运行指标；UI 服务另记录关键页面标志和同环境下的性能基线。部署后在授权的环境执行只读冒烟。UI 冒烟优先用当前开发工具自带的浏览器。缺少控制台、视口截图或导航耗时等证据时，先用项目已有工具，仍有缺项再用 [内部浏览器工具](../browser_tools/README.md) 补测。

以下示例适用于两个端点均约定返回 200、详情包含 database 与 cache 依赖的服务。按项目修改端点、期望状态码及 JSON 断言，覆盖每项必需依赖。CLI 使用项目的命令冒烟。UI 服务继续运行最后的浏览器步骤，把选择器换成能证明核心功能就绪的元素。

```sh
set -eu
# HEALTH_URL 与 HEALTH_DETAIL_URL 指向本次部署的健康端点。
detail=$(mktemp)
trap 'rm -f "$detail"' EXIT
check_status() {
  code=$(curl --disable --silent --show-error --max-time 10 --output "$3" --write-out '%{http_code}' -- "$1") || return 1
  if [ "$code" != "$2" ]; then
    echo "健康检查失败，期望 HTTP $2，实际 $code" >&2
    return 1
  fi
}
check_status "$HEALTH_URL" 200 /dev/null
check_status "$HEALTH_DETAIL_URL" 200 "$detail"
python3 - "$detail" <<'PY'
import json
import sys

with open(sys.argv[1], encoding="utf-8") as response:
    dependencies = json.load(response)["dependencies"]
for name in ("database", "cache"):
    if dependencies.get(name) != "ready":
        sys.exit(f"必需依赖 {name} 未就绪")
PY
# UI 服务继续核对关键页面；BROWSER_TOOLS_DIR 为本库 browser_tools 目录。
: "${RELEASE_SHA:?请设置已核对的发布提交 SHA}"
mkdir -p knowledge/test/evidence
sample_dir=$(mktemp -d knowledge/test/evidence/canary-XXXXXXXX)
printf '%s\n' "$RELEASE_SHA" > "$sample_dir/revision.txt"
printf '本轮 UI 证据目录 %s\n' "$sample_dir"
python3 "$BROWSER_TOOLS_DIR/browse.py" "$CANARY_URL" \
  'visible main' 'console --errors' 'perf' "responsive $sample_dir/layout" 'expect-clean' 'expect-network-clean'
```

1. 在部署约定的启动窗口内分别核对探活和依赖健康的 HTTP 状态；按项目定义逐项判读依赖 JSON 的就绪字段。任一必需依赖降级、重定向或超时，不能按健康通过记录。
2. 在相同的关键页面核对控制台、三种视口截图和导航耗时。每次采样都会输出独立的证据目录，内含本次发布的提交 SHA。将该目录和采样时间记入本轮报告。性能告警用项目阈值与部署前基线判断；缺少基线时只报告测量值。
3. 在约定的观察窗口内复查错误率、延迟与核心路径。记录采样时间、版本和异常，达到发布计划的回滚条件时按该计划处理。一次截图或一次成功响应只证明该次采样。

---

## 回滚策略

- 每次部署前记录当前版本号和回滚步骤
- 应用版本回滚以发起回滚到旧版本关键路径恢复为计时区间，目标少于 5 分钟，记录起止时间。需要恢复数据库时，按项目约定的数据恢复时限核对实际耗时。超时或未完成冒烟时如实报告，不标记回滚成功
- 本版有数据库迁移时，按 [hldb 的回退条件与数据恢复演练](../hldb/SKILL.md#数据恢复演练)核对迁移与回退应用版本。可能丢失数据时，在部署前确认演练通过，并核对目标环境的迁移前备份、恢复点及后续写入安排。
- 回滚后运行冒烟测试确认服务正常

### 回滚操作

Kubernetes 回滚到上一修订：

```bash
kubectl rollout undo deployment/<service>
kubectl rollout status deployment/<service> --timeout=300s
```

Compose 沿用部署时的 Docker context、项目名、Compose 文件组合及环境。下例适用于目标服务的 `image` 由项目变量 `API_IMAGE` 提供的项目。按已有部署机制恢复该变量或配置文件中的镜像引用，并同步到持久的部署配置。将 `SERVICE` 设为服务名，将 `PREVIOUS_IMAGE` 设为上一成功发布记录中的完整镜像摘要引用。演练时先运行配置核对部分。

```bash
(
  set -eu -o pipefail
  : "${SERVICE:?请设置目标服务名}" "${PREVIOUS_IMAGE:?请设置镜像名@sha256:摘要}"
  [[ "$PREVIOUS_IMAGE" =~ ^.+@sha256:[0-9a-f]{64}$ ]] || { echo "需要不可变镜像引用" >&2; exit 1; }
  export API_IMAGE="$PREVIOUS_IMAGE"
  resolved=$(docker compose config --format json "$SERVICE" |
    python3 -c 'import json,sys; print(json.load(sys.stdin)["services"][sys.argv[1]]["image"])' "$SERVICE")
  [[ "$resolved" == "$PREVIOUS_IMAGE" ]] || { echo "服务配置仍指向 $resolved" >&2; exit 1; }

  # 在已授权环境执行回滚
  docker compose up -d --no-deps --no-build --wait --wait-timeout 300 "$SERVICE"
  expected_id=$(docker image inspect --format '{{.Id}}' "$PREVIOUS_IMAGE")
  containers=$(docker compose ps --all --quiet "$SERVICE")
  [[ -n "$containers" ]] || { echo "没有找到服务容器" >&2; exit 1; }
  while IFS= read -r container; do
    actual=$(docker inspect --format '{{.State.Status}} {{.Image}}' "$container")
    printf '%s %s\n' "$container" "$actual"
    [[ "$actual" == "running $expected_id" ]] || { echo "容器状态或镜像 ID 不符" >&2; exit 1; }
  done <<< "$containers"
)
```

核对副本数与部署计划、服务健康状态和关键路径，记录环境、上一发布摘要、实际容器与冒烟结果。任一步失败时保留失败记录，回滚继续待验。

---

## 相关技能
- [hlrelease](../hlrelease/SKILL.md) — 发布流程
- [hldb](../hldb/SKILL.md) — 数据库迁移规范

---

## 交接段

向用户交付目标环境、实际运行版本或不可变产物标识，与获准发布记录逐项核对。记录发布计划要求的健康检查、观察时间、关键路径结果及回滚点。必需检查未完成时报告执行中或异常。线上故障按原事件保留证据，已委派排查或修复时交给 [hlbug](../hlbug/SKILL.md)。

部署记录与回滚步骤归入 `knowledge/ops/`，对应发布记录归入 `knowledge/releases/`。每轮验收结论归入 `knowledge/test/reports/`；原始截图、录屏和探测输出留在本地 `knowledge/test/evidence/`，报告引用本轮证据。已有项目可继续回读旧 `knowledge/qa/` 记录。

若产品约定了[上线成效回访](../hlpm/SKILL.md#上线成效回访)，把本次运行版本、用户实际获得功能的时间和覆盖范围连同依据交给取数负责人。功能开关晚于部署或分批开放时，逐批记录开关生效时间。指标若从用户首次看到入口起算，取数时用实际曝光事件对齐观察窗。曝光数据缺失的批次单列待核。

---

> **路径规范**：本文件涉及的 `knowledge/` 路径命名遵循 `hlpm/path-conventions.md` 中央规范。
