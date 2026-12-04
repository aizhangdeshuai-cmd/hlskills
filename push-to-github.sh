#!/usr/bin/env bash
# 一键推送到 GitHub 仓库
# 用法: ./push-to-github.sh [分支名]   默认 main
# 前提: 本机已配置 git 凭据(SSH key 或 credential helper) + 已用 `git remote add origin ...` 配好远程

set -e

BRANCH="${1:-main}"
TOOLS_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)

echo "=========================================="
echo "  hlskills 推送到 GitHub"
echo "=========================================="
echo ""

# 1. 自动检测仓库根(不再硬编码绝对路径)
if ! REPO_DIR="$(git rev-parse --show-toplevel 2>/dev/null)"; then
  echo "❌ 错误:当前目录不在 git 仓库内"
  echo "   请在仓库根目录运行此脚本,或先 `git init`"
  exit 1
fi
cd "$REPO_DIR"
echo "仓库目录: $REPO_DIR"

# 2. 检查远程配置。URL 可能包含认证信息。
if ! git remote get-url --push origin >/dev/null 2>&1; then
  echo ""
  echo "❌ 错误:未配置 origin 远程仓库"
  echo "   请先手动配置: git remote add origin <你的仓库地址>"
  echo "   例如:          git remote add origin git@github.com:<你的用户名>/hlskills.git"
  exit 1
fi
echo "远程仓库: origin"
echo "分支:     $BRANCH"
echo ""

# 3. 确认当前分支
current_branch=$(git symbolic-ref --short HEAD 2>/dev/null || echo "")
if [ "$current_branch" != "$BRANCH" ]; then
  echo "⚠️  当前分支 '$current_branch' 与目标分支 '$BRANCH' 不一致"
  echo "   本脚本不会自动 rename,先 `git checkout $BRANCH` 再跑"
  exit 1
fi
echo "当前分支: $current_branch ✅"

# 4. 推送前预览:显示未推送的 commit + 文件改动统计
echo ""
echo "[推送前预览]"
tracking_ref="refs/remotes/origin/$BRANCH"
candidate=$(git rev-parse --verify 'HEAD^{commit}')
pending=$candidate
tracking_commit=""
if git show-ref --verify --quiet "$tracking_ref"; then
  tracking_commit=$(git rev-parse --verify "$tracking_ref^{commit}")
  pending="$tracking_commit..$candidate"
  ahead=$(git rev-list --count "$pending")
  behind=$(git rev-list --count "$candidate..$tracking_commit")
  echo "本地领先跟踪分支: $ahead 个 commit"
  echo "跟踪分支领先本地: $behind 个 commit"
  git log --oneline "$pending"
  git diff --stat "$tracking_commit" "$candidate"
else
  echo "本地尚无 origin/$BRANCH 跟踪记录，展示该分支可达的提交和当前文件快照"
  git log --oneline "$candidate"
  git ls-tree -r --name-only "$candidate"
fi
echo ""

evidence_args=("$candidate")
if [ -n "$tracking_commit" ]; then
  evidence_args+=(--base "$tracking_commit")
fi
boundary=$(python3 -B "$TOOLS_DIR/hlgit/publication.py" "${evidence_args[@]}")
push_options=(--quiet --no-follow-tags)
if [ "$boundary" = "lease" ]; then
  push_options+=("--force-with-lease=refs/heads/$BRANCH:$tracking_commit")
fi

# 5. 用户确认
echo "将推送到: origin ($BRANCH 分支)"
read -r -p "确认推送? 输入 yes 继续,其他取消: " confirm
if [ "$confirm" != "yes" ]; then
  echo "已取消"
  exit 0
fi

# 6. 推送
echo ""
echo "[推送中]..."
if git push "${push_options[@]}" origin "$candidate:refs/heads/$BRANCH" >/dev/null 2>&1; then
  echo ""
  echo "=========================================="
  echo "  ✅ 推送成功"
  echo "=========================================="
else
  status=$?
  echo ""
  echo "=========================================="
  echo "  ❌ Git 推送失败（退出码 ${status}）"
  echo "=========================================="
  echo ""
  echo "可能原因:"
  echo "  1. 未配置 GitHub 凭据 (SSH key 或 PAT)"
  echo "  2. 远程仓库不存在或无写权限"
  echo "  3. 网络问题"
  echo ""
  echo "诊断命令:"
  echo "  git remote                       # 检查远端名称"
  echo "  ssh -T git@github.com            # 测试 SSH 连接"
  echo "  git config --global credential.helper    # 检查凭据 helper"
  echo ""
  exit 1
fi
