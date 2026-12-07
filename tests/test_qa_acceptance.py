import base64
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from xml.etree import ElementTree as ET


SCRIPT = Path(__file__).resolve().parents[1] / "hltest" / "qa-score.py"
CANDIDATE = "c" * 40


class CandidateAcceptance(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.scope = "发票/v1"
        self.plan = self.root / "acceptance-plan.json"
        self.manifest = self.root / "run.json"
        self.data = {
            "scope": self.scope,
            "sources": [{"id": "REQ-01", "origin": "客服确认纪要第 1 条",
                         "text": "作废的不同回执均应在两处展示", "acs": ["AC-01", "AC-02"]}],
            "scenarios": [{"id": f"TC-0{i}", "acs": [f"AC-0{i}"], "pages": []} for i in (1, 2)],
        }
        self.plan.write_text(json.dumps(self.data))
        self.digest = hashlib.sha256(self.plan.read_bytes()).hexdigest()

    def junit(self, name, outcomes, revision=CANDIDATE, scope=None):
        suite = ET.Element("testsuite", name="发票")
        props = ET.SubElement(suite, "properties")
        for key, value in (("revision", revision), ("scope", scope or self.scope)):
            ET.SubElement(props, "property", name=key, value=value)
        for key, result in outcomes:
            case = ET.SubElement(suite, "testcase", name=f"test_void[{key}]")
            if result:
                ET.SubElement(case, result)
        ET.ElementTree(suite).write(self.root / name, encoding="utf-8")

    def run_checks(self, reports, expected, *extra):
        self.manifest.write_text(json.dumps({"scope": self.scope, "reports": reports}))
        proc = subprocess.run([sys.executable, SCRIPT, self.manifest, "--candidate", CANDIDATE,
                               "--plan", self.plan, "--plan-sha256", self.digest, *extra],
                              text=True, capture_output=True)
        self.assertEqual(proc.returncode, expected, proc.stdout + proc.stderr)
        if expected >= 2:
            return proc.stderr
        self.assertTrue(proc.stdout, proc.stderr)
        return proc.stdout if "--summary" in extra else json.loads(proc.stdout)

    def approve(self):
        self.plan.write_text(json.dumps(self.data))
        self.digest = hashlib.sha256(self.plan.read_bytes()).hexdigest()

    def test_developer_summary_uses_native_junit_details_only_for_verified_failures(self):
        self.junit("native.xml", [("TC-01", "failure"), ("TC-02", "")])
        report = self.root / "native.xml"
        xml = ET.parse(report)
        case = xml.find("testcase")
        props = ET.SubElement(case, "properties")
        ET.SubElement(props, "property", name="rerun_command", value="pytest -k TC-01")
        failure = case.find("failure")
        failure.set("message", "重开筛选\nassert 'all' == 'done'\n  - done\n  + all")
        failure.text = "E   AssertionError: 重开筛选\n\ntest_filter.py:17: AssertionError"
        xml.write(report, encoding="utf-8")
        summary = self.run_checks([report.name], 1, "--summary")
        for term in ("通过 1/2", "TC-01 失败", "重开筛选", "'all' == 'done'", "native.xml",
                     "test_filter.py:17", "pytest -k TC-01", CANDIDATE):
            self.assertIn(term, summary)
        machine = self.run_checks([report.name], 1)
        self.assertEqual(machine["evidence"]["TC-01"], [
            {"status": "failed", "artifact": "native.xml", "case": "test_void[TC-01]"}])

        failure.set("message", "Authorization: Bearer session-value")
        case.set("name", "test_void[TC-01-user@example.net]")
        xml.write(report, encoding="utf-8")
        summary = self.run_checks([report.name], 1, "--summary")
        self.assertIn("[已隐藏敏感内容]", summary)
        for private in ("user@example.net", "session-value"):
            self.assertNotIn(private, summary)

        failure.text = None
        failure.attrib = {"expected": "valueOne", "actual": "valueTwo"}
        props.find("property").set("value", "pytest -k valueTwo")
        for case_name, message in (("test_password[TC-01-valueTwo]", "mismatch"),
                                   ("test_compare[TC-01-valueTwo]", "token mismatch")):
            with self.subTest(case_name=case_name):
                case.set("name", case_name)
                failure.set("message", message)
                xml.write(report, encoding="utf-8")
                summary = self.run_checks([report.name], 1, "--summary")
                self.assertIn("TC-01 失败", summary)
                self.assertIn("native.xml", summary)
                self.assertNotIn("valueOne", summary)
                self.assertNotIn("valueTwo", summary)

        case.set("name", "test_void[TC-01]")
        failure.attrib = {"message": "HTTP 503"}
        xml.write(report, encoding="utf-8")
        summary = self.run_checks([report.name], 1, "--summary")
        self.assertIn("HTTP 503", summary)
        self.assertNotIn("预期", summary)
        self.assertNotIn("实测", summary)

        failure.attrib = {"expected": "done", "actual": "all"}
        xml.write(report, encoding="utf-8")
        self.assertIn("预期 done，实测 all", self.run_checks([report.name], 1, "--summary"))
        xml.find("properties/property[@name='revision']").set("value", "a" * 40)
        case.set("name", "test_void[TC-01-privateValue]")
        xml.write(report, encoding="utf-8")
        stale = self.run_checks([report.name], 1, "--summary")
        self.assertIn("TC-01 证据失效", stale)
        self.assertNotIn("预期 done", stale)
        self.assertNotIn("privateValue", stale)

    def test_summary_preserves_missing_skipped_report_errors_and_passed_verdict(self):
        self.junit("partial.xml", [("TC-01", "skipped")])
        blocked = self.run_checks(["partial.xml", "missing.xml"], 1, "--summary")
        for term in ("阻断场景 2", "TC-01 跳过", "TC-02 缺测", "missing.xml"):
            self.assertIn(term, blocked)
        self.junit("pass.xml", [("TC-01", ""), ("TC-02", "")])
        self.assertIn("验收通过 · 通过 2/2", self.run_checks(["pass.xml"], 0, "--summary"))
        self.assertIn("sha256", self.run_checks(["pass.xml"], 2, "--summary", "--plan-sha256", "0" * 64))

    def test_plan_is_independent_of_executed_subset_and_candidate(self):
        self.junit("actual.xml", [("TC-01", "")])
        self.assertEqual(self.run_checks(["actual.xml"], 1)["not_run"], ["TC-02"])
        self.junit("actual.xml", [("TC-01", ""), ("TC-02", "")])
        self.assertEqual(self.run_checks(["actual.xml"], 0)["passed"], ["TC-01", "TC-02"])
        self.junit("actual.xml", [("TC-01", ""), ("TC-02", "")], revision="a" * 40)
        result = self.run_checks(["actual.xml"], 1)
        self.assertEqual(result["invalid_evidence"], ["TC-01", "TC-02"])
        self.assertTrue(result["report_errors"])
        self.data["scenarios"].pop()
        self.plan.write_text(json.dumps(self.data))
        self.assertIn("sha256", self.run_checks(["actual.xml"], 2))

    def test_missing_wrong_and_empty_reports_block(self):
        self.junit("good.xml", [("TC-01", ""), ("TC-02", "")])
        self.junit("other.xml", [("navigation", "")])
        (self.root / "empty.xml").write_text("<testsuites/>")
        for name in ("missing.xml", "other.xml", "empty.xml", "./good.xml"):
            with self.subTest(report=name):
                result = self.run_checks(["good.xml", name], 1)
                self.assertTrue(result["report_errors"])
                self.assertEqual(result["acceptance"], "blocked")

    def test_deleting_a_branch_cannot_redefine_the_approved_scope(self):
        # Two independent scenarios verify the same product rule.
        self.data["scenarios"].append({"id": "TC-03", "acs": ["AC-01"], "pages": []})
        self.plan.write_text(json.dumps(self.data))
        self.digest = hashlib.sha256(self.plan.read_bytes()).hexdigest()
        self.junit("partial.xml", [("TC-01", ""), ("TC-02", "")])
        self.assertEqual(self.run_checks(["partial.xml"], 1)["not_run"], ["TC-03"])
        self.data["scenarios"].pop()
        self.plan.write_text(json.dumps(self.data))
        self.assertIn("sha256", self.run_checks(["partial.xml"], 2))
        result = subprocess.run([sys.executable, SCRIPT, self.manifest, "--plan", self.plan,
                                 "--candidate", CANDIDATE], text=True, capture_output=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn("--plan-sha256", result.stderr)

    def test_cross_role_result_must_come_from_one_candidate_run_and_its_viewport(self):
        case = self.data["scenarios"][0]
        case.update(object="INV-42", pages=["staff.html", "manager.html", "staff.html"], viewport=[800, 600],
                    roles={"staff": {"entry": "staff.html", "identity": ["#actor", "林沐"]},
                           "manager": {"entry": "manager.html", "identity": ["#actor", "陈岚"]}})
        outcomes = [("staff", "待审批"), ("manager", "已通过"), ("staff", "已通过")]
        case["visits"] = [{"role": role, "object_at": "#id", "expect": {"#status": status}}
                          for role, status in outcomes]
        self.plan.write_text(json.dumps(self.data))
        self.digest = hashlib.sha256(self.plan.read_bytes()).hexdigest()
        visits = [{"role": role, "page": page, "identity": case["roles"][role]["identity"][1],
                   "object": "INV-42", "results": {"#status": state}}
                  for (role, state), page in zip(outcomes, case["pages"])]
        self.junit("both.xml", [("TC-01", ""), ("TC-02", "")])
        xml = ET.parse(self.root / "both.xml")
        props = ET.SubElement(xml.find("testcase"), "properties")
        ET.SubElement(props, "property", name="viewport", value="800x600")
        xml.write(self.root / "both.xml")
        missing = self.run_checks(["both.xml"], 1)
        self.assertEqual(missing["invalid_evidence"], ["TC-01"])
        self.assertIn("role_visits", str(missing["report_errors"]))

        record = {"id": "TC-01", "status": "pass", "executor": "QA", "when": "run-1",
                  "expected": "双方同单", "actual": "读数见逐端记录", "viewport": "375x812", "role_visits": visits}
        report = {"kind": "manual", "scope": self.scope, "revision": CANDIDATE, "records": [record]}
        manual = self.root / "actual.json"
        manual.write_text(json.dumps(report))
        self.assertEqual(self.run_checks(["both.xml", manual.name], 1)["invalid_evidence"], ["TC-01"])
        record["viewport"] = "800x600"
        manual.write_text(json.dumps(report))
        self.assertEqual(self.run_checks(["both.xml", manual.name], 0)["passed"], ["TC-01", "TC-02"])

        field = ET.SubElement(props, "property", name="role_visits", value=json.dumps(visits))
        xml.write(self.root / "both.xml")
        self.assertEqual(self.run_checks(["both.xml"], 0)["evidence"]["TC-01"][0]["verified_visits"], 3)
        field.set("value", json.dumps(visits[:-1]))
        xml.write(self.root / "both.xml")
        self.assertEqual(self.run_checks(["both.xml", manual.name], 1)["invalid_evidence"], ["TC-01"])
        visits[-1]["results"]["#status"] = "待审批"
        field.set("value", json.dumps(visits))
        xml.write(self.root / "both.xml")
        stale = self.run_checks(["both.xml", manual.name], 1)
        self.assertEqual(stale["failed"], ["TC-01"])
        self.assertIn("待审批", str(stale["report_errors"]))

    def test_failed_and_skipped_cases_remain_blocked_with_passing_results(self):
        self.junit("core.xml", [("TC-01", ""), ("TC-02", "")])
        self.junit("branches.xml", [("TC-01", "failure"), ("TC-02", "skipped")])
        for order in (["core.xml", "branches.xml"], ["branches.xml", "core.xml"]):
            result = self.run_checks(order, 1)
            self.assertEqual(result["failed"], ["TC-01"])
            self.assertEqual(result["skipped"], ["TC-02"])
            self.assertEqual(len(result["evidence"]["TC-01"]), 2)

    def test_single_role_itinerary_checks_detail_and_return_on_the_same_object(self):
        case = self.data["scenarios"][0]
        case.update(pages=["list.html", "detail.html", "list.html"], object="I-004")
        self.approve()
        self.junit("candidate.xml", [("TC-01", ""), ("TC-02", "")])
        self.assertIn("page_visits", str(self.run_checks(["candidate.xml"], 1)["report_errors"]))
        xml = ET.parse(self.root / "candidate.xml")
        field = ET.SubElement(ET.SubElement(xml.find("testcase"), "properties"), "property", name="page_visits")
        visits = [{"page": page, "object": "I-004", "results": {"#status": state}, "expect": {"#status": state}}
                  for page, state in zip(case["pages"], ["待审批", "已通过", "已通过"])]

        def run(observed, code):
            field.set("value", json.dumps(observed))
            xml.write(self.root / "candidate.xml")
            return self.run_checks(["candidate.xml"], code)

        self.assertEqual(run(visits, 0)["evidence"]["TC-01"][0]["verified_visits"], 3)
        for missing in (1, 2):
            self.assertIn("TC-01", run([v for i, v in enumerate(visits) if i != missing], 1)["invalid_evidence"])
        self.assertIn("TC-01", run([visits[1], visits[0], visits[2]], 1)["invalid_evidence"])
        self.assertIn("I-099", str(run([visits[0], dict(visits[1], object="I-099"), visits[2]], 1)["report_errors"]))
        self.assertIn("TC-01", run([*visits[:-1], dict(visits[-1], results={"#status": "待审批"})], 1)["failed"])
        case["visits"] = [{"expect": visit.pop("expect")} for visit in visits]
        self.approve()
        self.assertIn("TC-01", run(visits, 0)["passed"])
        visits[-1].update(expect={"#status": "待审批"}, results={"#status": "待审批"})
        self.assertIn("TC-01", run(visits, 1)["failed"])
        case.pop("object")
        case["no_object_reason"] = "帮助目录导航"
        for visit in visits:
            visit.pop("object")
        visits[-1]["results"]["#status"] = "已通过"
        self.approve()
        self.assertIn("TC-01", run(visits, 0)["passed"])
        self.assertIn("TC-01", run(visits[:1], 1)["invalid_evidence"])

        case["required_variants"] = ["via-menu", "via-search"]
        self.approve()
        props = xml.find("testcase/properties")
        ET.SubElement(props, "property", name="variant", value="via-menu")
        second = ET.SubElement(xml.getroot(), "testcase", name="test_search[TC-01]")
        props = ET.SubElement(second, "properties")
        ET.SubElement(props, "property", name="variant", value="via-search")
        self.assertIn("via-search", str(run(visits, 1)["report_errors"]))
        ET.SubElement(props, "property", name="page_visits", value=json.dumps(visits))
        self.assertIn("TC-01", run(visits, 0)["passed"])

    def test_same_named_ui_variants_each_need_the_agreed_viewport(self):
        case = self.data["scenarios"][0]
        case.update(required_variants=["empty", "rows"], pages=["list.html"], viewport=[1024, 768])
        self.approve()
        self.junit("variants.xml", [("TC-01", ""), ("TC-01", ""), ("TC-02", "")])
        xml = ET.parse(self.root / "variants.xml")
        for test, variant in zip(xml.findall("testcase"), case["required_variants"]):
            props = ET.SubElement(test, "properties")
            ET.SubElement(props, "property", name="variant", value=variant)
            if variant == "empty":
                ET.SubElement(props, "property", name="viewport", value="1024x768")
        xml.write(self.root / "variants.xml")
        self.assertIn("rows", str(self.run_checks(["variants.xml"], 1)["report_errors"]))
        view = ET.SubElement(props, "property", name="viewport", value="375x812")
        xml.write(self.root / "variants.xml")
        self.assertIn("rows", str(self.run_checks(["variants.xml"], 1)["report_errors"]))
        view.set("value", "1024x768")
        xml.write(self.root / "variants.xml")
        self.assertIn("TC-01", self.run_checks(["variants.xml"], 0)["passed"])

    def test_approved_export_variants_must_arrive_even_if_the_tc_appears_in_a_passing_shard(self):
        self.data["scenarios"][0]["required_variants"] = ["csv-empty", "export::test_rows[TC-01]"]
        self.plan.write_text(json.dumps(self.data))
        self.digest = hashlib.sha256(self.plan.read_bytes()).hexdigest()
        self.junit("rows.xml", [("TC-01", ""), ("TC-02", "")])
        rows = ET.parse(self.root / "rows.xml")
        case = rows.find("testcase")
        case.set("classname", "export")
        case.set("name", "test_rows[TC-01]")
        rows.write(self.root / "rows.xml")

        partial = self.run_checks(["rows.xml"], 1)
        self.assertEqual(partial["not_run"], ["TC-01"])
        self.assertIn("csv-empty", str(partial["report_errors"]))
        self.junit("empty.xml", [("TC-01", "failure")])
        empty = ET.parse(self.root / "empty.xml")
        case = empty.find("testcase")
        prop = ET.SubElement(ET.SubElement(case, "properties"), "property", name="variant", value="csv-empty")
        empty.write(self.root / "empty.xml")
        self.assertEqual(self.run_checks(["rows.xml", "empty.xml"], 1)["failed"], ["TC-01"])
        case.remove(case.find("failure"))
        empty.write(self.root / "empty.xml")
        self.assertEqual(self.run_checks(["empty.xml", "rows.xml"], 0)["passed"], ["TC-01", "TC-02"])
        skipped = ET.SubElement(case, "skipped")
        empty.write(self.root / "empty.xml")
        self.assertEqual(self.run_checks(["empty.xml", "rows.xml"], 1)["skipped"], ["TC-01"])
        case.remove(skipped)
        case.set("name", "test_other[TC-02]")
        empty.write(self.root / "empty.xml")
        self.assertEqual(self.run_checks(["empty.xml", "rows.xml"], 1)["not_run"], ["TC-01"])
        case.set("name", "test_empty[TC-01]")
        prop.set("value", "other-variant")
        empty.write(self.root / "empty.xml")
        self.assertEqual(self.run_checks(["empty.xml", "rows.xml"], 1)["not_run"], ["TC-01"])

    def test_variant_list_rejects_empty_ambiguous_and_duplicate_ids(self):
        for invalid in ([], "csv-empty", [" "], ["empty", "empty"], [None], ["empty", " rows"]):
            with self.subTest(invalid=invalid):
                self.data["scenarios"][0]["required_variants"] = invalid
                self.plan.write_text(json.dumps(self.data))
                self.digest = hashlib.sha256(self.plan.read_bytes()).hexdigest()
                self.assertIn("required_variants", self.run_checks([], 2))

    def test_native_junit_reports_unstable_pass_as_a_distinct_release_blocker(self):
        self.junit("retried.xml", [("TC-01", "flakyFailure"), ("TC-02", "")])
        result = self.run_checks(["retried.xml"], 1)
        self.assertEqual(result["failed"], ["TC-01"])
        self.assertTrue(result["evidence"]["TC-01"][0]["flaky"])
        self.assertIn("重试后通过", self.run_checks(["retried.xml"], 1, "--summary"))
        path = self.root / "retried.xml"
        xml = ET.parse(path)
        ET.SubElement(xml.find("testcase"), "failure", message="最终重试仍失败")
        xml.write(path, encoding="utf-8")
        summary = self.run_checks([path.name], 1, "--summary")
        self.assertIn("最终重试仍失败", summary)
        self.assertNotIn("重试后通过", summary)

    def test_native_per_case_identity_binds_the_actual_revision_and_cannot_override_a_stale_suite(self):
        self.junit("playwright.xml", [("TC-01", ""), ("TC-02", "")])
        path = self.root / "playwright.xml"
        xml = ET.parse(path)
        suite = xml.getroot()
        revision = suite.find("properties/property[@name='revision']")
        suite.find("properties").remove(revision)
        for case in suite.findall("testcase"):
            prop = ET.SubElement(ET.SubElement(case, "properties"), "property", name="revision", value=CANDIDATE)
        xml.write(path)
        self.assertEqual(self.run_checks([path.name], 0)["passed"], ["TC-01", "TC-02"])
        prop.set("value", "b" * 40)
        xml.write(path)
        self.assertEqual(self.run_checks([path.name], 1)["invalid_evidence"], ["TC-02"])
        revision.set("value", "b" * 40)
        suite.find("properties").append(revision)
        xml.write(path)
        self.assertEqual(self.run_checks([path.name], 1)["invalid_evidence"], ["TC-01", "TC-02"])

    def test_case_reference_and_suite_totals_must_agree_with_run(self):
        self.junit("suite.xml", [("TC-01", ""), ("TC-02", "")])
        path = self.root / "suite.xml"
        xml = ET.parse(path)
        first = xml.getroot().find("testcase")
        props = ET.SubElement(first, "properties")
        ET.SubElement(props, "property", name="scenario", value="TC-02")
        xml.write(path, encoding="utf-8")
        result = self.run_checks([path.name], 1)
        self.assertEqual(result["not_run"], ["TC-01"])
        self.assertTrue(result["report_errors"])
        first.remove(props)
        for counter in ("errors", "skipped", "disabled"):
            with self.subTest(counter=counter):
                xml.getroot().set(counter, "1")
                xml.write(path, encoding="utf-8")
                self.assertTrue(self.run_checks([path.name], 1)["report_errors"])
                del xml.getroot().attrib[counter]

    def test_independent_reports_reject_stale_or_conflicting_declared_plan(self):
        self.junit("tests.xml", [("TC-01", ""), ("TC-02", "")])
        path = self.root / "tests.xml"
        xml = ET.parse(path)
        props = xml.find("properties")
        plan = ET.SubElement(props, "property", name="plan_sha256", value=self.digest)
        xml.write(path)
        self.assertEqual(self.run_checks([path.name], 0)["passed"], ["TC-01", "TC-02"])
        plan.set("value", "0" * 64)
        for case in xml.findall("testcase"):
            ET.SubElement(ET.SubElement(case, "properties"), "property", name="plan_sha256", value=self.digest)
        xml.write(path)
        self.assertEqual(self.run_checks([path.name], 1)["invalid_evidence"], ["TC-01", "TC-02"])
        ET.SubElement(props, "property", name="plan_sha256", value=self.digest)
        xml.write(path)
        self.assertIn("声明冲突", str(self.run_checks([path.name], 1)["report_errors"]))

    def test_manual_result_requires_real_candidate_and_record_fields(self):
        self.junit("auto.xml", [("TC-01", "")])
        record = {"id": "TC-02", "status": "pass", "expected": "读屏依次播报两项",
                  "when": "2026-11-20T11:00:00+08:00", "actual": "两项按顺序播报"}
        data = {"kind": "manual", "scope": self.scope, "revision": CANDIDATE, "records": [record]}
        path = self.root / "manual.json"
        path.write_text(json.dumps(data))
        self.assertEqual(self.run_checks(["auto.xml", path.name], 1)["invalid_evidence"], ["TC-02"])
        record["executor"] = "当班验收人"
        path.write_text(json.dumps(data))
        self.assertEqual(self.run_checks(["auto.xml", path.name], 0)["acceptance"], "passed")

    def test_manual_business_verdict_checks_typed_values_and_measured_object(self):
        self.data["scenarios"][0]["object"] = "D-1"
        values = {"after_clear": 0, "approved": False, "state": "完成"}
        self.data["case_assertions"] = {"TC-01": {"values": values}}
        self.approve()
        report = self.root / "manual-business.json"
        # A second, passing run cannot erase a bad manual observation for this TC.
        self.junit("native.xml", [("TC-01", ""), ("TC-02", "")])
        record = {"id": "TC-01", "status": "pass", "executor": "QA", "when": "本次执行",
                  "expected": "已清空", "actual": "读取本次草稿数及审批结果", "object": "D-1"}

        def run(overrides, group):
            report.write_text(json.dumps({"kind": "manual", "scope": self.scope, "revision": CANDIDATE,
                                          "records": [{**record, **overrides}]}))
            return self.run_checks([report.name, "native.xml"], 0 if group == "passed" else 1)[group]

        self.assertIn("TC-01", run({"observed_values": values}, "passed"))
        for measured in ({**values, "after_clear": 1}, {**values, "approved": 0},
                         {**values, "after_clear": "0"}, {"approved": True}):
            with self.subTest(measured=measured):
                self.assertEqual(run({"observed_values": measured}, "failed"), ["TC-01"])
        for wrong in ({}, {"observed_values": {"after_clear": 0}}, {"observed_values": []},
                      {"object": "D-2", "observed_values": values}):
            self.assertEqual(run(wrong, "invalid_evidence"), ["TC-01"])
        self.assertEqual(run({"status": "fail", "observed_values": values}, "failed"), ["TC-01"])
        self.assertEqual(run({"status": "skipped"}, "skipped"), ["TC-01"])
        run({"observed_values": values}, "passed")
        report.write_text(report.read_text().replace('"after_clear": 0', '"after_clear": 1, "after_clear": 0'))
        self.assertIn("重复字段", str(self.run_checks([report.name, "native.xml"], 1)["report_errors"]))

    def test_default_invocation_cannot_treat_health_score_as_acceptance(self):
        proc = subprocess.run([sys.executable, SCRIPT, self.manifest], capture_output=True)
        self.assertEqual(proc.returncode, 2)
        result = self.run_checks([], 1)
        self.assertEqual(result["not_run"], ["TC-01", "TC-02"])

    def test_manual_mixed_ui_steps_and_values_use_signed_tc_and_exact_phase(self):
        sys.path.insert(0, str(SCRIPT.parent.parent / "hlpm"))
        from acceptance_plan import spec_digest

        self.data["sources"][0]["acs"] = ["AC-01"]
        self.data["scenarios"] = [{"id": "TC-01", "acs": ["AC-01"], "pages": ["leave.html"],
                                   "object": "L-2"}]
        self.data["case_assertions"] = {"TC-01": {"steps": ["L3", "L6-L8"], "values": {"writes": 1}}}
        self.approve()
        for name in ("prd.md", "non-functional-requirements.md"):
            (self.root / name).write_text("已确认本期范围")
        cases = self.root / "test-cases.md"
        cases.write_text("| TC | 预期结果 |\n| --- | --- |\n| TC-01 | 主管速览 |\n\n"
                         "| TC | 关联 AC | 前置条件 | 输入与操作 | 预期结果 |\n"
                         "| --- | --- | --- | --- | --- |\n| TC-01 | AC-01 | 年假已申请 | 批准 | 入账前 "
                         "[待批](design/checks/TC-01.steps#L3)，批准后余额 "
                         "[0 / 0 / 8](design/checks/TC-01.steps#L6-L8) |\n")
        spec = spec_digest(self.root)
        record = {"id": "TC-01", "status": "pass", "expected": "正常入账一次", "actual": "核对同单余额",
                  "executor": "QA", "when": "本次执行", "object": "L-2", "observed_values": {"writes": 1}}
        good = {"L3": "待批", "L6-L8": "0 / 0 / 8"}
        report = {"kind": "manual", "scope": self.scope, "revision": CANDIDATE, "records": [record],
                  "plan_sha256": self.digest, "spec_sha256": spec}
        def check(group):
            path = self.root / "new.json"
            path.write_text(json.dumps(report))
            result = self.run_checks([path.name], 0 if group == "passed" else 1, "--spec-sha256", spec)
            self.assertEqual(result[group], ["TC-01"])

        check("invalid_evidence")
        record["observed_steps"] = good
        check("passed")
        record["observed_steps"] = {"L3": "0 / 0 / 8", "L6-L8": "待批"}
        check("failed")
        record["object"] = "L-3"
        check("invalid_evidence")
        record["object"] = "L-2"
        record["observed_values"] = {"writes": 0}
        del record["observed_steps"]
        check("failed")
        # An independent plan with no signed visible step expectations cannot vouch for these values.
        record.update(observed_steps=good, observed_values={"writes": 1})
        del report["spec_sha256"]
        path = self.root / "new.json"
        path.write_text(json.dumps(report))
        self.assertEqual(self.run_checks([path.name], 1)["invalid_evidence"], ["TC-01"])

    def reference_plan(self, reference, *, visual_only=False):
        self.data["sources"][0].update(reference_ui=True, acs=["AC-01"])
        self.data["scenarios"] = [{"id": "TC-01", "acs": ["AC-01"], "pages": ["menu.html"],
                                   "reference": reference, "visual_only": visual_only}]
        self.plan.write_text(json.dumps(self.data))
        self.digest = hashlib.sha256(self.plan.read_bytes()).hexdigest()
        self.junit("green.xml", [("TC-01", "")])

    def test_reference_needs_the_agreed_method_even_when_business_tests_pass(self):
        origin = "演示环境/订单/查看者"
        self.reference_plan({"mode": "pending", "origin": origin, "reason": "尚未观察到取消后的状态"})
        result = self.run_checks(["green.xml"], 1)
        self.assertEqual(result["not_run"], ["TC-01"])
        self.assertIn("尚未观察", result["report_errors"][0])

        self.reference_plan({"mode": "browser", "origin": origin, "baseline": "baseline.json",
                             "sha256": "a" * 64, "recipe": "recipe.json"})
        self.assertEqual(self.run_checks(["green.xml"], 1)["not_run"], ["TC-01"])

    def test_manual_comparison_with_separate_business_assertions(self):
        material = self.root / "original.txt"
        material.write_text("焦点回原按钮")
        digest = hashlib.sha256(material.read_bytes()).hexdigest()
        self.reference_plan({"mode": "manual", "origin": "关闭弹窗", "kind": "observation",
                             "dimension": "interaction", "baseline": material.name,
                             "sha256": digest, "adaptation": "使用本库标题"})
        self.data["case_assertions"] = {"TC-01": {"values": {"writes": 0}}}
        self.approve()
        record = {"id": "TC-01", "baseline_sha256": digest, "status": "pass", "expected": "取消",
                  "actual": "焦点回原按钮", "executor": "QA", "when": "本次执行"}
        path = self.root / "compared.json"
        report = {"kind": "manual", "scope": self.scope, "revision": CANDIDATE, "records": [record]}
        path.write_text(json.dumps(report))
        self.assertEqual(self.run_checks([path.name], 1)["not_run"], ["TC-01"])
        self.assertEqual(self.run_checks([path.name, "green.xml"], 0)["passed"], ["TC-01"])
        record["observed_values"] = {"writes": 1}
        path.write_text(json.dumps(report))
        self.assertEqual(self.run_checks([path.name, "green.xml"], 1)["failed"], ["TC-01"])
        record["observed_values"] = {"writes": 0}
        path.write_text(json.dumps(report))
        self.assertEqual(self.run_checks([path.name], 0)["passed"], ["TC-01"])

        # The desktop reference cannot authenticate mobile-only business measurements.
        self.data["scenarios"][0]["viewport"] = [1280, 800]
        self.approve()
        record.pop("observed_values")
        record["viewport"] = "1280x800"
        mobile = {**record, "observed_values": {"writes": 0}, "viewport": "375x812"}
        del mobile["baseline_sha256"]
        report["records"].append(mobile)
        path.write_text(json.dumps(report))
        self.assertEqual(self.run_checks([path.name], 1)["invalid_evidence"], ["TC-01"])
        report["records"].append({**mobile, "viewport": "1280x800"})
        path.write_text(json.dumps(report))
        self.assertEqual(self.run_checks([path.name], 0)["passed"], ["TC-01"])

    def test_manual_visit_and_business_verdicts_keep_independent_failures(self):
        self.data["sources"][0]["acs"] = ["AC-01"]
        self.data["scenarios"] = [{"id": "TC-01", "acs": ["AC-01"], "pages": ["list.html", "detail.html"],
                                   "object": "D-1", "visits": [{"expect": {"#s": "待批"}}, {"expect": {"#s": "通过"}}]}]
        self.data["case_assertions"] = {"TC-01": {"values": {"writes": 1}}}
        self.approve()
        visits = [{"page": page, "object": "D-1", "results": {"#s": "待批"}} for page in ("list.html", "detail.html")]
        record = {"id": "TC-01", "object": "D-1", "page_visits": visits, "status": "pass", "expected": "审批已通过",
                  "actual": "原单仍待批", "executor": "QA", "when": "本次执行"}
        report = {"kind": "manual", "scope": self.scope, "revision": CANDIDATE, "records": [record]}
        path = self.root / "two-phases.json"
        path.write_text(json.dumps(report))
        self.assertEqual(self.run_checks([path.name], 1)["failed"], ["TC-01"])
        record.pop("executor")
        path.write_text(json.dumps(report))
        self.assertEqual(self.run_checks([path.name], 1)["invalid_evidence"], ["TC-01"])
        record.update(executor="QA", observed_values={"writes": 0}, page_visits=[])
        path.write_text(json.dumps(report))
        self.assertEqual(self.run_checks([path.name], 1)["failed"], ["TC-01"])

    def test_comparison_covers_business_only_when_approved_outcomes_are_replayed(self):
        png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a2xkAAAAASUVORK5CYII=")
        recipe = {"tc": "TC-01", "scope": self.scope, "viewport": [1, 1],
                  "elements": {"status": "#status", "save": "#save"},
                  "steps": [{"name": "初始状态", "element": "status", "text": "待保存"},
                            {"action": ["click", "save"]}, {"name": "保存后状态", "element": "status", "text": "已保存"}]}
        contract = self.root / "recipe.json"
        contract.write_text(json.dumps(recipe))
        states = []
        for i, name in enumerate(["初始状态", "保存后状态"], 1):
            shot = self.root / f"state-{i:03}.png"
            shot.write_bytes(png)
            states.append({"name": name, "present": True, "values": {"text": True},
                           "screenshot": shot.name, "sha256": hashlib.sha256(png).hexdigest()})
        baseline = self.root / "baseline.json"
        base = {"kind": "ui-reference-baseline", "scope": self.scope, "tc": "TC-01", "contract": contract.name,
                "contract_sha256": hashlib.sha256(contract.read_bytes()).hexdigest(), "states": states}
        baseline.write_text(json.dumps(base))
        sha = hashlib.sha256(baseline.read_bytes()).hexdigest()
        report = dict(base, kind="ui-reference-comparison", revision=CANDIDATE, baseline=baseline.name,
                      baseline_sha256=sha, source="https://candidate.example.test/invoices")
        candidate = self.root / "compared.json"
        candidate.write_text(json.dumps(report))
        self.reference_plan({"mode": "browser", "origin": "保存后状态确认", "recipe": contract.name,
                             "baseline": baseline.name, "sha256": sha})
        case = self.data["scenarios"][0]
        visual = self.run_checks([candidate.name], 1)
        self.assertEqual(visual["reference_checks"]["TC-01"]["status"], "passed")
        self.assertEqual(visual["not_run"], ["TC-01"])
        self.assertIn("TC-01", self.run_checks([candidate.name, "green.xml"], 0)["passed"])

        case["viewport"] = recipe["viewport"]
        self.approve()
        xml = ET.parse(self.root / "green.xml")  # Includes a service check with no viewport.

        def browser_run(classname, viewport):
            test = ET.SubElement(xml.getroot(), "testcase", name="test_save[TC-01]", classname=classname)
            ET.SubElement(ET.SubElement(test, "properties"), "property", name="viewport", value=viewport)

        browser_run("Menu", "1x1")
        browser_run("Export", "375x812")
        xml.write(self.root / "business.xml", encoding="utf-8")
        reports = [candidate.name, "business.xml"]
        wrong = self.run_checks(reports, 1)
        self.assertEqual(wrong["invalid_evidence"], ["TC-01"])
        self.assertIn("Export.test_save[TC-01]", " ".join(wrong["report_errors"]))
        browser_run("Export", "1x1")
        xml.write(self.root / "business.xml", encoding="utf-8")
        self.assertEqual(self.run_checks(reports, 0)["passed"], ["TC-01"])

        case["reference"]["business_checkpoints"] = {"AC-01": ["保存后状态"]}
        self.approve()
        self.assertEqual(self.run_checks([candidate.name], 0)["passed"], ["TC-01"])
        states[-1]["values"]["text"] = False
        candidate.write_text(json.dumps(report))
        self.assertEqual(self.run_checks([candidate.name, "green.xml"], 1)["failed"], ["TC-01"])
        for mapping in ({"AC-01": ["初始状态"]}, {"AC-02": ["保存后状态"]}, {"AC-01": ["不存在"]}):
            case["reference"]["business_checkpoints"] = mapping
            self.approve()
            self.assertIn("business_checkpoints", self.run_checks([candidate.name], 2))
        del case["reference"]["business_checkpoints"]
        case["visual_only"] = True
        case["object"] = "I-004"
        self.approve()
        self.assertIn("visual_only", self.run_checks([candidate.name], 2))

    def test_manual_comparison_uses_the_approved_original(self):
        material = self.root / "observation.txt"
        material.write_text("按 Esc 后弹层消失，焦点回到订单操作按钮。")
        digest = hashlib.sha256(material.read_bytes()).hexdigest()
        self.reference_plan({"mode": "manual", "origin": "演示/订单/查看者，第 2 步",
                             "kind": "observation", "dimension": "interaction",
                             "baseline": material.name, "sha256": digest, "adaptation": "沿用本项目品牌色"}, visual_only=True)
        record = {"id": "TC-01", "status": "pass", "executor": "验收人", "when": "候选验收当日",
                  "expected": "关闭后焦点回按钮", "actual": "焦点已回到订单操作按钮"}
        report = {"kind": "manual", "scope": self.scope, "revision": CANDIDATE, "records": [record]}
        path = self.root / "manual.json"
        path.write_text(json.dumps(report))
        self.assertEqual(self.run_checks([path.name], 1)["not_run"], ["TC-01"])
        record["baseline_sha256"] = "f" * 64
        path.write_text(json.dumps(report))
        self.assertEqual(self.run_checks([path.name], 1)["invalid_evidence"], ["TC-01"])
        record["baseline_sha256"] = digest
        path.write_text(json.dumps(report))
        passed = self.run_checks([path.name], 0)
        self.assertEqual(passed["passed"], ["TC-01"])
        self.assertEqual(passed["reference_checks"]["TC-01"]["adaptation"], "沿用本项目品牌色")
        material.write_text("另一场演示的记录")
        self.assertEqual(self.run_checks([path.name], 1)["invalid_evidence"], ["TC-01"])

    def test_screenshot_review_keeps_candidate_frame_with_report(self):
        png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a2xkAAAAASUVORK5CYII=")
        baseline = self.root / "original.png"
        baseline.write_bytes(png)
        sha = hashlib.sha256(png).hexdigest()
        self.reference_plan({"mode": "manual", "origin": "订单页，菜单展开态",
                             "kind": "screenshot", "dimension": "appearance",
                             "baseline": baseline.name, "sha256": sha}, visual_only=True)
        folder = self.root / "proof"
        folder.mkdir()
        shot = folder / "candidate.png"
        shot.write_bytes(png)
        record = {"id": "TC-01", "status": "pass", "executor": "审核人", "when": "2026-11-20",
                  "expected": "菜单左沿对齐", "actual": "两个左沿对齐", "baseline_sha256": sha,
                  "actual_artifact": shot.name, "actual_sha256": sha}
        (folder / "manual.json").write_text(json.dumps({"kind": "manual", "scope": self.scope,
                                                       "revision": CANDIDATE, "records": [record]}))
        reports = ["proof/manual.json"]
        self.assertEqual(self.run_checks(reports, 0)["passed"], ["TC-01"])
        shot.unlink()
        self.assertEqual(self.run_checks(reports, 1)["invalid_evidence"], ["TC-01"])


if __name__ == "__main__":
    unittest.main()
