"""Rehearse this Mini PRD against two committed versions of the example page."""
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import mkdtemp


EXAMPLE = Path(__file__).resolve().parent
HLPM = EXAMPLE.parents[1]
BROWSER = HLPM.parent / "browser_tools" / "browse.py"


def replay(project, evidence, expected_old_failure=False):
    evidence.mkdir()
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=project, text=True).strip()
    (evidence / "revision.txt").write_text(revision + "\n", encoding="utf-8")
    steps = (EXAMPLE / "TC-01.steps").read_text(encoding="utf-8")
    result = subprocess.run(
        [sys.executable, BROWSER, project / "orders.html"], cwd=evidence, input=steps,
        text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    )
    (evidence / "browser.log").write_text(result.stdout, encoding="utf-8")
    print(f"{evidence.name}  {revision}  浏览器退出码 {result.returncode}", flush=True)
    if expected_old_failure:
        assertion_line = next(i for i, step in enumerate(steps.splitlines(), 1)
                              if step.startswith('expect-visible-text "#empty"'))
        failed_at = f"第 {assertion_line} 条命令 (expect-visible-text)失败"
        if result.returncode == 1 and failed_at in result.stdout and "暂无数据。" in result.stdout.splitlines():
            return
        raise SystemExit(f"旧版应在空态文案断言失败。\n{result.stdout}")
    if result.returncode:
        raise SystemExit(f"候选回放失败。\n{result.stdout}")


def main():
    subprocess.run([sys.executable, HLPM / "handoff_trace.py", EXAMPLE / "prd.md",
                    "--stage", "prd", "--split-mini"], check=True)
    output = Path(mkdtemp(prefix="hl-order-empty-"))
    print(f"示例仓库、截图及日志保存在 {output}", flush=True)
    project = output / "project"
    subprocess.run(["git", "init", "-q", "--template=", project], check=True)
    git = ["git", "-C", str(project), "-c", "user.name=HL Example", "-c",
           "user.email=example@invalid.test", "-c", "commit.gpgSign=false", "-c", "core.hooksPath=/dev/null"]
    page = project / "orders.html"
    shutil.copyfile(EXAMPLE / page.name, page)
    subprocess.run([*git, "apply", EXAMPLE / "baseline.patch"], check=True)
    subprocess.run([*git, "add", page.name], check=True)
    subprocess.run([*git, "commit", "-qm", "初版订单列表"], check=True)
    replay(project, output / "baseline", expected_old_failure=True)

    shutil.copyfile(EXAMPLE / page.name, page)
    subprocess.run([*git, "commit", "-qam", "说明筛选结果为空及恢复入口"], check=True)
    replay(project, output / "candidate")
    print("TC-01 通过。候选的空状态和切回后的订单列表见 candidate/ 下的两张截图。")


if __name__ == "__main__":
    main()
