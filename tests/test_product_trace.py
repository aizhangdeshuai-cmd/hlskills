import hashlib
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


SKILL = Path(__file__).resolve().parents[1] / "hlpm"
LEAVE_POOL = SKILL.parent / "deliverables/leave-pool/knowledge/doc"


class ProductAcceptance(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.plan = {
            "scope": "退款命令/v1",
            "sources": [
                {"id": "REQ-1", "origin": "确认消息第1条", "text": "必须填写原因", "acs": ["AC-1"]},
                {"id": "REQ-2", "origin": "确认消息第2条", "text": "超时核对原单", "acs": ["AC-2"]},
            ],
            "scenarios": [
                {"id": "TC-1", "acs": ["AC-1"], "pages": []},
                {"id": "TC-2", "acs": ["AC-1", "AC-2"], "pages": []},
            ],
        }
        self.save()
        self.call("acceptance_plan.py", "freeze-sources", self.root / "acceptance-plan.json")
        self.put("prd.md", """## §1 BL-1 退款
| AC | 验收点 | 可追溯测试 |
|---|---|---|
| AC-1 | 原因必填 | TC-1、TC-2 |
| AC-2 | 超时查询原操作号 | TC-2 |
""")
        self.put("test-cases.md", """| TC | 关联 AC | 前置条件 | 输入与操作 | 预期结果 |
|---|---|---|---|---|
| TC-1 | AC-1 | 已开具 | 空原因提交 | 写入零次 |
| TC-2 | AC-1, AC-2 | 已写入一次 | 按原单号查询 | 仍只有一笔 |
""")
        self.put("consistency-matrix.md", """| AC | 所属 BL 及规则位置 | 设计页面或 N/A 原因 | 关联 TC | 验收方法 |
|---|---|---|---|---|
| AC-1 | BL-1 §1 | N/A 纯命令行 | TC-1, TC-2 | 查写入次数 |
| AC-2 | BL-1 §1 | N/A 纯命令行 | TC-2 | 查操作号 |

| AC | 关联 TC | 实现状态 |
|---|---|---|
| AC-1 | TC-1 TC-2 | 待开发 |
| AC-2 | TC-2 | 待开发 |
""")
        self.put("non-functional-requirements.md", "沿用既有 SLO")
        self.put("handoff-self-check.md", "证据见确认记录")

    def put(self, name, content):
        (self.root / name).write_text(content, encoding="utf-8")

    def save(self):
        self.put("acceptance-plan.json", json.dumps(self.plan, ensure_ascii=False))

    def call(self, name, *args, code=0):
        run = subprocess.run([sys.executable, SKILL / name, *args], capture_output=True, text=True)
        self.assertEqual(run.returncode, code, run.stderr + run.stdout)
        return run.stderr + run.stdout

    def check(self, *extra, ui="no", code=0):
        return self.call("check-handoff.py", self.root, "--ui", ui, "--screenshots", "no",
                         "--competitive", "no", *extra, code=code)

    def test_selected_and_full_handoff_reject_the_same_case_placeholders(self):
        path = self.root / "test-cases.md"
        selected = ("handoff_trace.py", self.root / "prd.md", "--cases", path)
        content = path.read_text()
        self.call(*selected)
        self.check()
        for field, good, placeholder in (("前置条件", "已开具", "待填写"), ("输入与操作", "空原因提交", "TODO"),
                                         ("预期结果", "写入零次", "`TBD`")):
            with self.subTest(field=field):
                self.put("test-cases.md", content.replace(good, placeholder))
                for rejection in (self.call(*selected, code=1), self.check(code=1)):
                    self.assertIn(f"TC-1 的「{field}」仍是占位内容", rejection)

    def test_handoff_inventory_and_qa_bind_only_declared_split_documents(self):
        sys.path.insert(0, str(SKILL))
        self.addCleanup(sys.path.remove, str(SKILL))
        from acceptance_plan import SPEC_FILES, spec_digest
        old = hashlib.sha256()
        for name in SPEC_FILES:
            old.update(name.encode() + b"\0" + hashlib.sha256((self.root / name).read_bytes()).digest())
        self.assertEqual(spec_digest(self.root), old.hexdigest())
        prd = (self.root / "prd.md").read_text()
        labels = {"08 数据需求设计": "data-requirements.md", "09 接口需求设计": "interface-requirements.md",
                  "14 测试及验收标准": "acceptance-criteria.md"}
        table = "| 内容 | 产品阶段安排 |\n|---|---|\n" + "\n".join(
            f"| {label} | [{label}]({name}) |" for label, name in labels.items())
        for name in labels.values():
            self.put(name, "方案中限制在本项目范围内")
        for profile, heading in (("split", "## 17 附录"), ("split-mini", "## 附录")):
            source = f"# 退款\n<!-- hlpm:{profile} -->\n{prd}\n{heading}\n{table}\n"
            self.put("prd.md", source)
            baseline = spec_digest(self.root)
            self.check("--files-only")
            for name in labels.values():
                with self.subTest(profile=profile, name=name):
                    self.put(name, "方案修改为所有项目均可查看")
                    self.assertIn("spec_sha256", self.check("--spec-sha256", baseline, code=1))
                    plan = self.root / "acceptance-plan.json"
                    self.assertIn("spec_sha256", self.call(SKILL.parent / "hltest/qa-score.py",
                        self.root / "run.json", "--candidate", "c" * 40, "--plan", plan,
                        "--plan-sha256", hashlib.sha256(plan.read_bytes()).hexdigest(),
                        "--spec-sha256", baseline, code=2))
                    (self.root / name).unlink()
                    self.assertIn(name, self.check("--files-only", code=1))
                    self.put(name, "方案中限制在本项目范围内")
            source = source.replace("[08 数据需求设计](data-requirements.md)", "开发阶段编写，数据库组实施前确认")
            self.put("prd.md", source)
            selected = spec_digest(self.root)
            (self.root / "data-requirements.md").unlink()
            self.assertEqual(spec_digest(self.root), selected)
            self.check("--files-only")
            self.put("data-requirements.md", "方案中限制在本项目范围内")

    def test_prd_only_compares_the_independent_value_at_the_correct_outcome(self):
        path = self.root / "prd.md"
        original = path.read_text()
        expected = str(3 + 5)
        context = "批准后已用 {} 天。"

        def verify(result, *, code=0):
            self.put("prd.md", original.replace("原因必填", result))
            return self.call("handoff_trace.py", path, "--expect-ac", "AC-1", context, expected, code=code)

        verify("年度总额 8 天。批准后已用 8 天。")
        for wrong in ("7", "80"):
            self.assertIn(f"正文为「{wrong}」", verify(f"年度总额 8 天。批准后已用 {wrong} 天。", code=1))
        self.assertIn("唯一定位", verify("批准后已用 8 天。批准后已用 7 天。", code=1))
        self.assertIn("AC-1", verify("年度总额 8 天。", code=1))
        self.assertIn("复算", self.call("handoff_trace.py", path, "--expect-ac", "AC-1", "年度总额", "8", code=1))
        self.assertIn("AC-99", self.call("handoff_trace.py", path, "--expect-ac", "AC-99", context, expected, code=1))

    def test_prd_value_delimiters_cannot_truncate_decimal_or_grouped_amounts(self):
        path = self.root / "prd.md"
        original = path.read_text()
        for number, context, wrong in (("8.5", "Balance {}.", "8"), ("1,000", "Balance {},", "1"),
                                       ("-8.5", "Balance -{}.", "8.5")):
            with self.subTest(number=number, context=context):
                end = context[-1]
                self.put("prd.md", original.replace("原因必填", f"Balance {number}{end}"))
                self.call("handoff_trace.py", path, "--expect-ac", "AC-1", f"Balance {{}}{end}", number)
                self.assertIn("AC-1", self.call("handoff_trace.py", path, "--expect-ac",
                                                "AC-1", context, wrong, code=1))

    def test_confirmed_sources_can_be_frozen_before_design_and_fed_to_qa(self):
        plan_path = self.root / "acceptance-plan.json"
        final = plan_path.read_text()
        self.put("acceptance-plan.json", json.dumps({"scope": self.plan["scope"], "sources": [
            {k: v for k, v in row.items() if k != "acs"} for row in self.plan["sources"]]}))
        self.call("acceptance_plan.py", "freeze-sources", plan_path)
        self.put("acceptance-plan.json", final)
        self.assertIn("plan_sha256=" + hashlib.sha256(plan_path.read_bytes()).hexdigest(), self.check())

    def test_service_roles_handoff_and_candidate_use_one_observed_transaction(self):
        self.plan["sources"][1]["cross_role"] = True
        case = self.plan["scenarios"][1]
        case.update(object="R-2", roles={"buyer": {"identity": ["subject", "B-1"]},
                                        "finance": {"identity": ["subject", "F-1"]}},
                    visits=[
                        {"role": "buyer", "operation": "POST /refunds", "object_at": "id", "expect": {"state": "open"}},
                        {"role": "finance", "operation": "refund approve R-2", "object_at": "id", "expect": {"writes": 1}},
                        {"role": "buyer", "operation": "GET /refunds/R-2", "object_at": "id", "expect": {"state": "done"}},
                    ])
        self.save()
        plan = self.root / "acceptance-plan.json"
        self.call("acceptance_plan.py", "freeze-sources", plan, "--renew")
        handoff = self.check()
        baseline = dict(line.split("=", 1) for line in handoff.splitlines() if "_sha256=" in line)
        self.assertFalse((self.root / "design").exists())
        header = dict(scope=self.plan["scope"], revision="c" * 40, **baseline)
        record = dict(id="TC-1", status="pass", when="run", executor="QA", expected="拒绝", actual="拒绝")
        readings = [
            {"role": "buyer", "operation": "POST /refunds", "identity": "B-1", "object": "R-2", "results": {"state": "open"}},
            {"role": "finance", "operation": "refund approve R-2", "identity": "F-1", "object": "R-2", "results": {"writes": 1}},
            {"role": "buyer", "operation": "GET /refunds/R-2", "identity": "B-1", "object": "R-2", "results": {"state": "done"}},
        ]
        self.put("run.json", json.dumps({"scope": self.plan["scope"], "reports": ["qa.json"]}))
        def evaluate(visits, code):
            self.put("qa.json", json.dumps(dict(header, kind="manual", records=[
                record, dict(record, id="TC-2", role_visits=visits)])))
            return json.loads(self.call(SKILL.parent / "hltest/qa-score.py", self.root / "run.json",
                                        "--candidate", header["revision"], "--plan", plan, "--plan-sha256",
                                        baseline["plan_sha256"], "--spec-sha256", baseline["spec_sha256"], code=code))

        self.assertEqual(evaluate(readings, 0)["passed"], ["TC-1", "TC-2"])
        for wrong, state in ((readings[:2], "invalid_evidence"),
                             ([dict(readings[0], identity="F-1"), *readings[1:]], "invalid_evidence"),
                             ([dict(readings[0], operation="GET /refunds"), *readings[1:]], "invalid_evidence"),
                             ([*readings[:2], dict(readings[2], object="R-9")], "failed"),
                             ([*readings[:2], dict(readings[2], results={"state": "open"})], "failed"),
                             ([readings[0], dict(readings[1], results={"writes": True}), readings[2]], "failed")):
            with self.subTest(wrong=wrong):
                self.assertEqual(evaluate(wrong, 1)[state], ["TC-2"])

    def test_cli_expected_result_comes_from_the_same_typed_value_as_candidate_tests(self):
        self.plan["case_assertions"] = {"TC-1": {"values": {"writes": 0}}}
        self.save()
        target = "acceptance-plan.json#/case_assertions/TC-1/values/writes"
        prd = (self.root / "prd.md").read_text()
        cases = (self.root / "test-cases.md").read_text()
        linked = cases.replace("写入零次", f"新增 [0]({target}) 笔")
        self.put("test-cases.md", linked)
        self.assertIn("AC-1", self.check(code=1))
        self.put("prd.md", prd.replace("原因必填", f"`[0]({target})`"))
        self.assertIn("缺少已登记", self.check(code=1))
        self.put("prd.md", prd.replace("原因必填", f"原因必填，拒绝后新增 [1]({target}) 笔"))
        self.assertIn("与 TC-1 的「0」不符", self.check(code=1))
        self.put("prd.md", prd.replace("超时查询原操作号", f"超时查询原操作号，新增 [0]({target}) 笔"))
        self.assertIn("AC-2 引用了未关联的 TC-1", self.check(code=1))
        self.put("prd.md", prd.replace("原因必填", f"原因必填，拒绝后新增 [0]({target}) 笔"))
        self.assertIn("关键预期：1 项", self.check())
        for cell in (f"新增 [1]({target}) 笔", "新增 0 笔", f"`[0]({target})`",
                     f"新增 [0]({target.replace('TC-1', 'TC-2')}) 笔"):
            with self.subTest(cell=cell):
                self.put("test-cases.md", cases.replace("写入零次", cell))
                self.assertIn("TC-1", self.check(code=1))

    @unittest.skipUnless(LEAVE_POOL.is_dir(), "需要本地 deliverables/leave-pool 样例包")
    def test_leave_pool_first_handoff_rejects_wrong_post_submission_balance_or_missing_binding(self):
        import shutil

        sample = SKILL.parent / "deliverables/leave-pool/knowledge/doc/v2"
        package = self.root / "leave-pool"
        shutil.copytree(sample, package)
        args = ("check-handoff.py", package, "--ui", "yes", "--screenshots", "yes",
                "--competitive", "no", "--page", "leave-pool.html", "--page", "manager.html")
        approved = self.call(*args)
        self.assertIn("关键预期：22 项", approved)
        note = (package / "handoff-self-check.md").read_text()
        for line in approved.splitlines():
            if line.startswith(("plan_sha256=", "spec_sha256=")):
                self.assertIn(line.split("=")[1], note)

        path = package / "test-cases.md"
        original = path.read_text()
        balance = "[7 / 2 / 3](design/checks/TC-01.steps#L20-L22)"
        for new, issue in ((balance.replace("7 / 2 / 3", "7 / 0 / 5"), "#frozen=2"),
                           ("7 / 2 / 3", "缺少"),
                           (balance.replace("TC-01.steps", "TC-03.steps"), "未登记")):
            with self.subTest(new=new):
                path.write_text(original.replace(balance, new))
                error = self.call(*args, code=1)
                self.assertIn("TC-01", error)
                self.assertIn(issue, error)
        status = "[待审批](design/checks/TC-01.steps#L19)"
        path.write_text(original.replace(status, "@@slot@@").replace(balance, status).replace("@@slot@@", balance))
        self.assertIn("顺序", self.call(*args, code=1))

        path.write_text(original)
        source = package / "design/checks/TC-01.steps"
        source.write_text(source.read_text().replace('expect-visible-text "#available" "7"', 'click "#available"'))
        self.assertIn("须是业务断言", self.call(*args, code=1))

    def test_dropping_source_from_every_document_still_disagrees_with_approved_inputs(self):
        self.plan["sources"].pop()
        self.plan["scenarios"].pop()
        self.save()
        for filename in ("prd.md", "test-cases.md", "consistency-matrix.md"):
            path = self.root / filename
            surviving = [line for line in path.read_text().splitlines()
                         if not line.startswith(("| AC-2 |", "| TC-2 |"))]
            self.put(filename, "\n".join(surviving).replace("、TC-2", "").replace(", TC-2", "")
                     .replace("TC-1 TC-2", "TC-1"))
        self.assertIn("基线不一致", self.check(code=1))
        self.assertIn("原始约束发生变化", self.call("acceptance_plan.py", "freeze-sources",
                                           self.root / "acceptance-plan.json", code=1))
        self.call("acceptance_plan.py", "freeze-sources", self.root / "acceptance-plan.json", "--renew")
        self.check()  # The shortened documents agree; only the original source baseline caught the loss.

    def test_handoff_and_qa_verify_the_same_reviewed_requirements(self):
        approved = dict(line.split("=", 1) for line in self.check().splitlines() if "=" in line)
        spec_arg = ("--spec-sha256", approved["spec_sha256"])
        self.check(*spec_arg)
        candidate = "c" * 40
        self.put("run.xml", f"""<testsuite><properties>
            <property name="revision" value="{candidate}"/><property name="scope" value="{self.plan['scope']}"/>
            <property name="plan_sha256" value="{approved['plan_sha256']}"/>
            <property name="spec_sha256" value="{approved['spec_sha256']}"/>
            </properties><testcase name="TC-1"/><testcase name="TC-2"/></testsuite>""")
        self.put("run.json", json.dumps({"scope": self.plan["scope"], "reports": ["run.xml"]}))
        qa = (SKILL.parent / "hltest/qa-score.py", self.root / "run.json", "--plan", self.root / "acceptance-plan.json",
              "--plan-sha256", approved["plan_sha256"], "--candidate", candidate)
        self.assertIn("--spec-sha256", self.call(*qa, code=2))
        self.assertEqual(json.loads(self.call(*qa, *spec_arg))["spec_sha256"], approved["spec_sha256"])
        for name, before, after in (("test-cases.md", "写入零次", "写入一次"),
                                    ("prd.md", "原因必填", "原因可为空"),
                                    ("non-functional-requirements.md", "既有 SLO", "全新 SLO")):
            with self.subTest(document=name):
                original = (self.root / name).read_text()
                self.put(name, original.replace(before, after))
                self.assertIn("spec_sha256", self.check(*spec_arg, code=1))
                self.assertIn("spec_sha256", self.call(*qa, *spec_arg, code=2))
                revised = dict(line.split("=", 1) for line in self.check().splitlines() if "=" in line)
                stale = json.loads(self.call(*qa, "--spec-sha256", revised["spec_sha256"], code=1))
                self.assertEqual(stale["invalid_evidence"], ["TC-1", "TC-2"])
                self.assertIn("spec_sha256", str(stale["report_errors"]))
                self.put(name, original)
        matrix = self.root / "consistency-matrix.md"
        self.put(matrix.name, matrix.read_text().replace("待开发", "验证通过"))
        self.check(*spec_arg)
        self.assertEqual(json.loads(self.call(*qa, *spec_arg))["acceptance"], "passed")
        xml = (self.root / "run.xml").read_text()
        self.put("run.xml", xml.replace(f'<property name="spec_sha256" value="{approved["spec_sha256"]}"/>', ""))
        missing = json.loads(self.call(*qa, *spec_arg, code=1))
        self.assertIn("spec_sha256", str(missing["report_errors"]))
        self.assertEqual(missing["passed"], [])

        manual = {"kind": "manual", "scope": self.plan["scope"], "revision": candidate, **approved,
                  "records": [{"id": tc, "status": "pass", "when": "本次验收", "executor": "QA",
                               "expected": "原因必填，重试只保留一笔", "actual": "原因校验及原单核对符合预期"}
                              for tc in ("TC-1", "TC-2")]}
        self.put("run.json", json.dumps({"scope": self.plan["scope"], "reports": ["manual.json"]}))
        self.put("manual.json", json.dumps(manual))
        self.assertEqual(json.loads(self.call(*qa, *spec_arg))["passed"], ["TC-1", "TC-2"])
        manual["records"][0]["plan_sha256"] = "0" * 64
        self.put("manual.json", json.dumps(manual))
        mixed = json.loads(self.call(*qa, *spec_arg, code=1))
        self.assertIn("plan_sha256", str(mixed["report_errors"]))
        self.assertEqual(mixed["invalid_evidence"], ["TC-1"])
        self.assertEqual(mixed["passed"], ["TC-2"])

    def test_confirmed_source_cannot_disappear_from_derived_cases(self):
        self.plan["scenarios"][1]["acs"] = ["AC-1"]
        self.save()
        self.assertIn("AC-2", self.check(code=1))
        self.plan["sources"][1]["acs"] = []
        self.save()
        self.assertIn("REQ-2", self.check(code=1))

    def test_approved_out_of_scope_requirement_retains_owner_reason_and_origin(self):
        self.plan["sources"].append({"id": "REQ-3", "origin": "工单第3条", "text": "导出旧记录",
                                     "acs": [], "waiver": {"origin": "工单第12条范围确认", "reason": "下期实施"}})
        self.save()
        plan_path = self.root / "acceptance-plan.json"
        self.assertIn("基线", self.check(code=1))
        self.call("acceptance_plan.py", "freeze-sources", plan_path, "--renew")
        self.check()
        self.plan["sources"][2]["waiver"].pop("origin")
        self.save()
        self.assertIn("REQ-3", self.check(code=1))

    def test_prd_accepts_early_criteria_without_tests_and_ignores_index_or_example_refs(self):
        path = self.root / "draft.md"
        path.write_text("""# 退款
## 07 功能需求详细设计
### 7.1 功能模块总览
#### BL-01 可用操作索引
### 7.2 BL-01 发起退款
#### 7.2.10 BL-01 输出及验收
| AC | 测试场景 | 前置条件 | 操作步骤 | 验收点 |
|---|---|---|---|---|
| AC-01 | 超时恢复 | 银行已受理 | 按原单号查询 | 显示原退款单及当前进度 |
## 14 测试及验收标准
### BL-01 发起退款
| AC | 验收位置 |
|---|---|
| AC-01 | 参见 7.2.10 |
## 17 附录
### BL-01 发起退款
## 示例
### BL-01 发起退款
""", encoding="utf-8")
        self.assertIn("1 张功能卡、1 条验收条件", self.call("handoff_trace.py", path))
        index = path.read_text()
        for id_, error in (("AC-01", "重复的 AC"), ("AC-02", "索引只引用编号")):
            with self.subTest(index_ac=id_):
                path.write_text(index.replace("| AC | 验收位置 |", "| AC | 验收点 |")
                                .replace("AC-01 | 参见 7.2.10", f"{id_} | 新建另一笔退款"))
                self.assertIn(error, self.call("handoff_trace.py", path, code=1))

    def test_both_gates_reject_duplicate_cards_uncovered_cards_and_invalid_ac(self):
        path = self.root / "prd.md"
        original = path.read_text()
        for draft, issue in ((original + "## BL-1 另一项退款\n", "重复功能编号 BL-1"),
                             (original + "## 7.3 BL-3 审核\n参见 AC-1\n", "BL-3"),
                             (original.replace("原因必填", "TBD"), "AC-1"),
                             (original.replace("原因必填", "TBD（负责人张三，周五确认）"), "AC-1"),
                             (original.replace("原因必填", "N/A + 本期不涉及银行流水"), "AC-1"),
                             (original + "## BL-3 审核\n" + original.split("\n", 1)[1], "重复的 AC")):
            with self.subTest(issue=issue):
                self.put("prd.md", draft)
                self.assertIn(issue, self.call("handoff_trace.py", path, code=1))
                self.assertIn(issue, self.check(code=1))

    def test_mini_prd_can_define_results_before_tc_numbers_are_assigned(self):
        self.put("prd.md", """## §1 BL-1 退款
### 测试及验收标准
| AC | 验收点 |
|---|---|
| AC-1 | 空原因保存不会写入 |
| AC-2 | 待确认状态显示“TBD”，查询沿用原申请编号 |
""")
        self.assertIn("2 条验收条件", self.call("handoff_trace.py", self.root / "prd.md"))
        self.assertIn("可追溯测试", self.check(code=1))

    def test_fenced_and_commented_material_keeps_source_locations_and_cannot_activate_enterprise(self):
        path = self.root / "prd.md"
        prefix = """# 草稿
~~~md
<!-- hlpm:enterprise -->
<!--
## BL-1 围栏中的示例
~~~
<!-- 历史版本
<!-- hlpm:enterprise -->
"""
        path.write_text(prefix + path.read_text() + "## BL-3 空卡\n")
        self.assertIn("BL-3（prd.md:14）", self.call("handoff_trace.py", path, code=1))
        path.write_text(path.read_text().replace("## BL-3 空卡\n", ""))
        self.assertIn("1 张功能卡", self.call("handoff_trace.py", path))

    @unittest.skipUnless(LEAVE_POOL.is_dir(), "需要本地 deliverables/leave-pool 样例包")
    def test_enterprise_opt_in_applies_to_prd_and_full_handoff(self):
        path = self.root / "prd.md"
        original = path.read_text()
        self.assertIn("企业目录", self.call("handoff_trace.py", path, "--enterprise", code=1))
        path.write_text("# 退款需求\n<!-- hlpm:enterprise -->\n" + original)
        self.assertIn("企业目录", self.call("handoff_trace.py", path, code=1))
        self.assertIn("企业目录", self.check(code=1))
        # The former 17-chapter leave-pool draft has no numbered 1.1. Formal intake
        # must now stop on that gap, even though the old chapter-only check passed.
        old_enterprise = SKILL.parent / "deliverables/leave-pool/knowledge/doc/v3/prd.md"
        path.write_text(old_enterprise.read_text(encoding="utf-8"), encoding="utf-8")
        self.assertIn("1.1", self.check(code=1))
        path.write_text(original + "\n<!-- hlpm:enterprise -->\n")
        self.check()

    def test_dangling_wrong_and_duplicate_definitions_do_not_count(self):
        path = self.root / "test-cases.md"
        initial = path.read_text()
        first, last = initial.rsplit("| TC-2", 1)
        for malformed in (first + "\n稍后填写 TC-2；参见 AC-2。", initial.replace("AC-1, AC-2", "AC-1"),
                          initial + "| TC-2" + last,
                          first + "\n```markdown\n" + initial + "```\n",
                          first + "\n<!--\n" + initial + "-->\n",
                          first + "\n## 示例\n" + initial):
            with self.subTest(malformed=malformed):
                self.put("test-cases.md", malformed)
                self.assertIn("TC-2", self.check(code=1))

    def test_implementation_matrix_cannot_shrink_or_change_owner(self):
        path = self.root / "consistency-matrix.md"
        original = path.read_text()
        self.put(path.name, original.replace("| AC-2 | TC-2 | 待开发 |", ""))
        self.assertIn("AC-2", self.check(code=1))
        self.put(path.name, original.replace("BL-1 §1", "BL-8 §1", 1))
        self.assertIn("BL-1", self.check(code=1))

    def test_ui_scope_and_evidence_are_required_only_for_ui_scenarios(self):
        self.check()
        self.plan["scenarios"][1]["pages"] = ["detail.html"]
        self.save()
        self.assertIn("--ui", self.check(code=1))
        self.assertIn("design/detail.html", self.check(ui="yes", code=1))
        (self.root / "design").mkdir()
        self.put("design/detail.html", "<main>详情</main>")
        self.assertIn("interaction-check.md", self.check(ui="yes", code=1))
        self.assertIn("list.html", self.check("--page", "list.html", ui="yes", code=1))

    def test_legacy_inventory_does_not_issue_plan_digest(self):
        (self.root / "acceptance-plan.json").unlink()
        self.assertIn("acceptance-plan.json", self.check(code=1))
        self.assertNotIn("plan_sha256", self.check("--files-only"))

    def test_multiple_page_identity_or_reviewed_reason_precedes_ui_evidence(self):
        case = self.plan["scenarios"][0]
        case["pages"] = ["list.html", "help.html", "list.html"]
        self.save()
        self.assertIn("no_object_reason", self.check(ui="yes", code=1))
        for field, value in (("object", "INV-01"), ("no_object_reason", "帮助适用于所有发票")):
            case[field] = value
            self.save()
            self.assertIn("design/help.html", self.check(ui="yes", code=1))
            del case[field]
        case["pages"] = ["list.html", "list.html"]  # Reloading one page needs no navigation waiver.
        self.save()
        self.assertIn("design/list.html", self.check(ui="yes", code=1))


if __name__ == "__main__":
    unittest.main()
