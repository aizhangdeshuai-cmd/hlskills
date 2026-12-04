"""Small synthetic product package for exercising the distributed evidence readers."""
import json
from pathlib import Path
import sys

from PIL import Image


HLPM = Path(__file__).resolve().parents[1] / "hlpm"
sys.path.insert(0, str(HLPM))
from acceptance_plan import source_digest, spec_digest
from prototype_evidence import digest, plan_revision


STATUS = "[预订中](design/checks/TC-01.steps#L2)"
BALANCE = "[7 / 2 / 3](design/checks/TC-01.steps#L3-L5)"
MANAGER = "[确认](design/checks/TC-02.steps#L2)"


def write_package(root):
    root.mkdir(exist_ok=True)
    design = root / "design"
    checks = design / "checks"
    checks.mkdir(parents=True)
    plan = {
        "scope": "测试用材料预订/v1",
        "sources": [{"id": "REQ-1", "origin": "回归夹具", "text": "预订时冻结两件材料，管理员可确认。",
                     "acs": ["AC-01", "AC-02", "AC-03"]}],
        "scenarios": [{"id": "TC-01", "acs": ["AC-01"], "pages": ["reserve.html"], "viewport": [320, 480]},
                      {"id": "TC-02", "acs": ["AC-02"], "pages": ["manager.html"], "viewport": [1280, 800]},
                      {"id": "TC-03", "acs": ["AC-03"], "pages": ["manager.html"], "viewport": [320, 480]}],
        "case_assertions": {"TC-01": {"steps": ["L2", "L3-L5"]}, "TC-02": {"steps": ["L2"]}},
    }
    (root / "acceptance-plan.json").write_text(json.dumps(plan))
    (root / "acceptance-sources.sha256").write_text(source_digest(plan) + "\n")
    (root / "prd.md").write_text("""## BL-1 预订材料
| AC | 验收点 | 可追溯测试 |
|---|---|---|
| AC-01 | 预订后状态预订中，可用、冻结、已领用为 7 / 2 / 3 | TC-01 |
| AC-02 | 管理员确认后显示确认 | TC-02 |
| AC-03 | 窄屏可以看到待确认的预订 | TC-03 |
""")
    (root / "test-cases.md").write_text(f"""| TC | 关联 AC | 前置条件 | 输入与操作 | 预期结果 |
|---|---|---|---|---|
| TC-01 | AC-01 | 可预订 | 点击预订 | 状态{STATUS}，库存{BALANCE} |
| TC-02 | AC-02 | 有预订 | 点击确认 | 显示{MANAGER} |
| TC-03 | AC-03 | 窄屏 | 打开待办 | 显示待确认 |
""")
    (root / "consistency-matrix.md").write_text("""| AC | 所属 BL 及规则位置 | 设计页面或 N/A 原因 | 关联 TC | 验收方法 |
|---|---|---|---|---|
| AC-01 | BL-1 | reserve.html | TC-01 | 点预订 |
| AC-02 | BL-1 | manager.html | TC-02 | 点确认 |
| AC-03 | BL-1 | manager.html | TC-03 | 查看待办 |

| AC | 关联 TC | 实现状态 |
|---|---|---|
| AC-01 | TC-01 | 待开发 |
| AC-02 | TC-02 | 待开发 |
| AC-03 | TC-03 | 待开发 |
""")
    (root / "non-functional-requirements.md").write_text("管理员页面须支持窄屏。")
    (root / "handoff-self-check.md").write_text(
        f"旧版包校验夹具，plan_sha256={digest(root / 'acceptance-plan.json')}\nspec_sha256={spec_digest(root)}\n")
    (design / "reserve.html").write_text("""<button id="book" onclick="result.hidden=false">预订</button>
<div id="result" hidden><span id="status">预订中</span><b id="available">7</b>
<b id="frozen">2</b><b id="used">3</b></div>""")
    (design / "manager.html").write_text("""<button id="confirm" onclick="this.textContent='确认'">待确认</button>""")
    for name, size in (("reserve", (320, 480)), ("manager", (1280, 800))):
        Image.new("RGB", size, color="white").save(design / f"screenshot-{name}.png")
    steps = [
        ['click "#book"', 'expect-visible-text "#status" "预订中"', 'expect-visible-text "#available" "7"',
         'expect-visible-text "#frozen" "2"', 'expect-visible-text "#used" "3"'],
        ['click "#confirm"', 'expect-visible-text "#confirm" "确认"'],
        ['expect-visible-text "#confirm" "待确认"'],
    ]
    links = []
    for case, commands in zip(plan["scenarios"], steps):
        tc = case["id"]
        source = checks / f"{tc}.steps"
        source.write_text("\n".join(commands) + "\n")
        page = case["pages"][0]
        # Simulate the native report format, including all input digests.
        record = {"status": "pass", "scenario": case, "plan_revision": plan_revision(plan, case),
                  "steps_sha256": digest(source), "step_pages": [page] * len(commands),
                  "viewport": case["viewport"], "resources": {page: digest(design / page)}}
        (checks / f"{tc}.json").write_text(json.dumps(record))
        links.append(f"[{tc} 模拟报告](checks/{tc}.json)")
    (design / "interaction-check.md").write_text("\n".join(links))


def add_prd_bindings(prd):
    source = prd.read_text().replace("状态预订中", f"状态{STATUS}").replace("7 / 2 / 3", BALANCE)
    prd.write_text(source.replace("后显示确认", f"后显示{MANAGER}"))
