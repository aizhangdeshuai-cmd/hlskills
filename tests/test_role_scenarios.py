import copy
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "hlpm"))
from acceptance_plan import RoleOutcomeMismatch, check_role_observations, freeze, load_plan, verify_sources
from prototype_evidence import check_steps, digest, plan_revision


class RoleScenarios(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.design = self.root / "design"
        (self.design / "checks").mkdir(parents=True)
        (self.design / "work.html").write_text("<main>工单</main>")
        self.plan_path = self.root / "acceptance-plan.json"
        self.case = {
            "id": "TC-1", "acs": ["AC-1"], "object": "I-1", "pages": ["work.html"] * 3,
            "roles": {
                "customer": {"entry": "work.html?user=lin", "identity": ["#me", "林"]},
                "operator": {"entry": "work.html?user=zhou", "identity": ["#me", "周"]},
            },
            "visits": [
                {"role": "customer", "object_at": "#id", "expect": {"#state": "待办"}},
                {"role": "operator", "object_at": "#id", "expect": {"#state": "办结"}},
                {"role": "customer", "object_at": "#id", "expect": {"#state": "办结"}},
            ],
        }
        self.plan = {"scope": "工单", "sources": [{"id": "REQ-1", "text": "申请人收到结案结果",
                     "origin": "已确认工单", "acs": ["AC-1"], "cross_role": True}], "scenarios": [self.case]}
        self.steps = self.design / "checks/TC-1.steps"
        self.steps.write_text("role customer\ncheckpoint\nrole operator\ncheckpoint\nrole customer\ncheckpoint\n")
        self.observations = [
            {"role": role, "identity": person, "object": "I-1", "page": "work.html", "results": {"#state": state}}
            for role, person, state in (("customer", "林", "待办"), ("operator", "周", "办结"), ("customer", "林", "办结"))
        ]
        self.record = {"status": "pass", "scenario": self.case, "plan_revision": plan_revision(self.plan, self.case),
                       "steps_sha256": digest(self.steps), "step_pages": ["work.html"] * 6,
                       "resources": {"work.html": digest(self.design / "work.html")}, "checkpoints": self.observations}

    def save(self):
        self.plan_path.write_text(json.dumps(self.plan, ensure_ascii=False))
        return load_plan(self.plan_path)

    def test_source_prevents_replacing_one_handoff_with_independent_role_tests(self):
        freeze_plan = self.save()
        freeze(self.plan_path, False)
        verify_sources(self.plan_path, freeze_plan)
        del self.case["roles"], self.case["visits"]
        self.plan["scenarios"].append(dict(self.case, id="TC-2"))
        with self.assertRaisesRegex(ValueError, "REQ-1.*AC-1"):
            self.save()
        self.plan["sources"][0].pop("cross_role")
        with self.assertRaisesRegex(ValueError, "基线"):
            verify_sources(self.plan_path, self.save())

    def test_split_business_and_visual_cases_cover_the_selected_role_page_and_viewport(self):
        source = self.plan["sources"][0]
        source["prototype_ui"] = True
        recipe = self.design / "checks/TC-2.recipe.json"
        desktop = {"scope": "工单", "tc": "TC-2", "viewport": [1024, 768], "elements": {"actor": "#me"},
                   "steps": [{"name": "申请端身份", "element": "actor", "text": "林"}]}
        recipe.write_text(json.dumps(desktop))
        visual = {"id": "TC-2", "acs": ["AC-1"], "pages": ["work.html"], "visual_only": True,
                  "prototype_match": {"origin": "申请端桌面确认记录", "recipe": "design/checks/TC-2.recipe.json",
                                      "baseline": "design/checks/approved/observation.json", "sha256": "b" * 64}}
        self.plan["scenarios"].append(visual)
        self.case["pages"][1] = "team.html"
        self.save()  # Only the customer visits work.html, so existing cases need no role field.
        self.case["viewport"] = [375, 812]
        with self.assertRaisesRegex(ValueError, "TC-1.*视口"):
            self.save()
        del self.case["viewport"]
        self.case["pages"][1] = "work.html"
        with self.assertRaisesRegex(ValueError, "TC-1.*prototype_match.role"):
            self.save()
        visual["prototype_match"]["role"] = "customer"
        self.save()
        source["prototype_views"] = [{"role": "customer", "page": "work.html", "viewport": [1024, 768]}]
        self.save()
        freeze(self.plan_path, False)
        source["prototype_views"].append({"role": "operator", "page": "work.html", "viewport": [375, 812]})
        with self.assertRaisesRegex(ValueError, "operator.*375.*prototype_match"):
            self.save()
        other_recipe = self.design / "checks/TC-3.recipe.json"
        mobile = {**desktop, "tc": "TC-3", "viewport": [375, 812]}
        other_recipe.write_text(json.dumps(mobile))
        other = copy.deepcopy(visual)
        other.update(id="TC-3")
        other["prototype_match"].update(role="customer", recipe="design/checks/TC-3.recipe.json")
        self.plan["scenarios"].append(other)
        with self.assertRaisesRegex(ValueError, "operator.*375.*prototype_match"):
            self.save()
        other["prototype_match"]["role"] = "operator"
        with self.assertRaisesRegex(ValueError, "operator.*identity"):
            self.save()
        mobile["steps"] = [{"name": "办理端身份", "element": "actor", "text": "周"}]
        other_recipe.write_text(json.dumps(mobile))
        with self.assertRaisesRegex(ValueError, "基线"):
            verify_sources(self.plan_path, self.save())
        self.plan["scenarios"] = [self.case]
        with self.assertRaisesRegex(ValueError, "prototype_match"):
            self.save()

    def test_same_page_requires_distinct_visible_identity_and_business_values(self):
        self.save()
        config = self.case["roles"]["operator"]
        config["identity"][1] = "林"
        with self.assertRaisesRegex(ValueError, "身份"):
            self.save()
        config["identity"][1] = "周"
        self.case["visits"][0]["expect"] = {"#id": "I-1"}
        with self.assertRaisesRegex(ValueError, "业务结果"):
            self.save()

    def test_service_calls_have_distinct_accounts_operations_and_business_readings(self):
        self.case["pages"] = []
        for config in self.case["roles"].values():
            del config["entry"]
        for visit, operation in zip(self.case["visits"], ("submit I-1", "resolve I-1", "show I-1")):
            visit["operation"] = operation
        self.save()
        for owner, field, value, error in (
            (self.case["roles"]["operator"], "identity", ["other-subject", "林"], "身份"),
            (self.case["visits"][0], "operation", None, "operation"),
            (self.case["visits"][0], "object_at", "", "object_at"),
            (self.case["visits"][0], "expect", {"#id": "I-1"}, "业务结果"),
            (self.case, "visits", self.case["visits"][:1], "至少两个"),
            (self.case, "visits", [], "visits"),
        ):
            previous = owner[field]
            with self.subTest(field=field, value=value):
                owner[field] = value
                with self.assertRaisesRegex(ValueError, error):
                    self.save()
            owner[field] = previous

        # A separate display can be signed off for the same AC as the service workflow.
        self.plan["sources"][0]["prototype_ui"] = True
        with self.assertRaisesRegex(ValueError, "prototype_match"):
            self.save()
        (self.design / "checks/view.json").write_text(json.dumps({"viewport": [800, 600]}))
        self.plan["scenarios"].append({"id": "TC-2", "acs": ["AC-1"], "pages": ["work.html"],
                                      "prototype_match": {"origin": "已确认页面", "recipe": "design/checks/view.json",
                                                          "baseline": "design/checks/approved.json", "sha256": "a" * 64}})
        self.save()

    def test_role_entry_before_first_business_page_requires_fresh_file_digest(self):
        self.case["roles"]["operator"]["entry"] = "team.html?user=zhou"
        entry = self.design / "team.html"
        entry.write_text("<b id='me'>周</b><a id='order' href='work.html'>打开工单</a>")
        self.steps.write_text(self.steps.read_text().replace("role operator\n", "role operator\nclick #order\n"))
        self.record["steps_sha256"] = digest(self.steps)
        self.record["step_pages"][2:3] = ["team.html", "work.html"]
        self.record["plan_revision"] = plan_revision(self.plan, self.case)
        with self.assertRaisesRegex(ValueError, "缺实际页面来源.*team.html"):
            check_steps(self.design, self.plan, self.case, self.record)
        self.record["resources"]["team.html"] = digest(entry)
        check_steps(self.design, self.plan, self.case, self.record)
        entry.write_text("<a href='work.html'>打开其他账户</a>")
        with self.assertRaisesRegex(ValueError, "设计文件已变.*team.html"):
            check_steps(self.design, self.plan, self.case, self.record)

    def test_missing_or_misattributed_evidence_is_distinct_from_observed_wrong_outcome(self):
        check_role_observations(self.case, self.observations)
        for change in ({"role":"operator"}, {"page":"home.html"}, {"identity":"周"}, {"results":{}}, {"object":None}):
            with self.subTest(change=change):
                observed = copy.deepcopy(self.observations)
                observed[-1].update(change)
                with self.assertRaises(ValueError) as raised:
                    check_role_observations(self.case, observed)
                self.assertNotIsInstance(raised.exception, RoleOutcomeMismatch)
        for change in ({"object":"I-2"}, {"results":{"#state":"待办"}}):
            with self.subTest(change=change):
                observed = copy.deepcopy(self.observations)
                observed[-1].update(change)
                with self.assertRaisesRegex(RoleOutcomeMismatch, "第 3 次访问 customer/work.html"):
                    check_role_observations(self.case, observed)
        with self.assertRaisesRegex(ValueError, "全部 3 次"):
            check_role_observations(self.case, self.observations[:-1])

    def test_offline_handoff_rejects_wrong_tab_and_return_omitted_even_when_files_share_a_path(self):
        check_steps(self.design, self.plan, self.case, self.record)
        for replacement in ("role operator\ncheckpoint\n", "tab 0\ncheckpoint\n", "role customer\nwait #id\n"):
            with self.subTest(replacement=replacement):
                self.steps.write_text("role customer\ncheckpoint\nrole operator\ncheckpoint\n" + replacement)
                self.record["steps_sha256"] = digest(self.steps)
                with self.assertRaises(ValueError):
                    check_steps(self.design, self.plan, self.case, self.record)


    def test_single_role_replay_checks_the_approved_result_on_each_visit(self):
        self.plan["sources"][0].pop("cross_role")
        del self.case["roles"]
        self.case["visits"] = [{"expect": {"#state": state}} for state in ("待办", "办结", "办结")]
        self.save()
        steps = ["expect-object #id I-1", "expect-visible-text #state 待办", "reload",
                 "expect-object #id I-1", "expect-visible-text #state 办结", "reload",
                 "expect-object #id I-1", "expect-visible-text #state 办结"]
        self.record.update(plan_revision=plan_revision(self.plan, self.case), step_pages=["work.html"] * len(steps))
        for final_value in ("办结", "待办"):
            steps[-1] = f"expect-visible-text #state {final_value}"
            self.steps.write_text("\n".join(steps))
            self.record["steps_sha256"] = digest(self.steps)
            if final_value == "办结":
                check_steps(self.design, self.plan, self.case, self.record)
            else:
                with self.assertRaisesRegex(ValueError, "第 3 个计划页面.*#state.*办结"):
                    check_steps(self.design, self.plan, self.case, self.record)


if __name__ == "__main__":
    unittest.main()
