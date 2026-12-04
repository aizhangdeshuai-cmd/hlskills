import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from xml.etree import ElementTree as ET


SCRIPT = Path(__file__).resolve().parents[1] / "hltest" / "regression.py"


class RegressionSelection(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.doc = self.root / "knowledge/pitfalls/order.md"
        self.doc.parent.mkdir(parents=True)
        self.path = self.doc.relative_to(self.root).as_posix()
        self.row = {"id": "REG-expiry", "test_id": "TC-01", "mode": "auto",
                    "paths": ["src/shared/**", "pages/*/submit", "app/[id]/**/page.ts"],
                    "command": "touch this-command-must-stay-inert"}

    def marker(self, **changes):
        return "<!-- hl-regression " + json.dumps({**self.row, **changes}) + " -->"

    def select(self, *args, status=0):
        result = subprocess.run([sys.executable, SCRIPT, "--root", self.root, *args],
                                capture_output=True, text=True, cwd=self.root)
        self.assertEqual(result.returncode, status, result.stderr + result.stdout)
        return result.stderr if status == 2 else json.loads(result.stdout)

    def test_globs_are_root_relative_and_only_double_star_crosses_directories(self):
        self.doc.write_text(self.marker())
        hits = ["app/[id]/child/page.ts", "app/[id]/page.ts", "pages/buy/submit", "src/shared/a/b.py"]
        misses = ["app/i/page.ts", "else/src/shared/a", "pages/a/b/submit", "src/shared_old/a"]
        args = [part for name in hits + misses for part in ("--changed", name)]
        result = self.select(*args)
        self.assertEqual(result["selected"][0]["matched_paths"], sorted(hits))
        self.assertEqual(result["changed"], sorted(hits + misses))
        self.assertFalse((self.root / "this-command-must-stay-inert").exists())

    def test_fenced_examples_and_unregistered_pitfalls(self):
        self.doc.write_text("### old issue\n~~~~example\n~~~\n" + self.marker() + "\n~~~~\n"
                            + "### fixed issue\n" + self.marker())
        old = self.doc.with_name("legacy.md")
        old.write_text("previous bug, no index yet\n")
        result = self.select("--changed", self.path)
        self.assertEqual([r["id"] for r in result["selected"]], [self.row["id"]])
        self.assertEqual(result["uncatalogued"], ["knowledge/pitfalls/legacy.md", self.path + ":1"])

    def test_navigation_index_does_not_create_a_phantom_pitfall(self):
        index = self.doc.with_name("README.md")
        index.write_text("# 踩坑记录、根因、修复及复验方法\n\n- [订单](order.md)\n")
        self.assertEqual(self.select("--changed", "src/shared/a.py")["uncatalogued"], [])
        index.write_text("# 订单问题\n保存时可能重复写入。")
        self.assertEqual(self.select("--changed", "src/shared/a.py")["uncatalogued"], ["knowledge/pitfalls/README.md"])
        index.write_text("# 订单问题\n" + self.marker())
        selected = self.select("--changed", "src/shared/a.py")
        self.assertEqual([row["id"] for row in selected["selected"]], [self.row["id"]])
        self.assertEqual(selected["uncatalogued"], [])

    def test_malformed_registry_is_reported_even_for_unrelated_diff(self):
        for invalid in ("broken " + self.marker(), "<!-- hl-regression {", self.marker(id="bad"),
                        self.marker(mode="manual"), self.marker(scope="typo"),
                        self.marker(paths=[None]), self.marker(paths=["a//b"]), self.marker(paths=["/abs"]),
                        self.marker(paths=["a/../b"]), self.marker(paths=["a**b"]), self.marker(paths=["C:/dir"]),
                        self.marker(test_id="TC-abc"), self.marker() + "\n" + self.marker(),
                        self.marker().replace('"paths":', '"mode":"auto", "paths":')):
            with self.subTest(invalid=invalid):
                self.doc.write_text(invalid)
                self.assertIn(self.path + ":", self.select("--changed", "other", status=2))

    def test_formal_plan_checks_stable_regression_to_case_mapping(self):
        manual = {**self.row, "id": "REG-refund", "mode": "manual", "steps": "重试后核对一次退款"}
        del manual["command"]
        self.doc.write_text("\n".join([self.marker(), "<!-- hl-regression " + json.dumps(manual) + " -->",
                                       self.marker(id="REG-round", scope="suite", test_id="test_rounding")]))
        plan = self.root / "acceptance-plan.json"
        args = ["--changed", "src/shared/x", "--plan", plan.name]
        rows = [{"id": "TC-01", "regressions": ["REG-expiry"]}, {"id": "TC-02"}]
        for assigned in (None, "TC-02", "TC-01"):
            with self.subTest(assigned=assigned):
                if assigned:
                    next(row for row in rows if row["id"] == assigned).setdefault("regressions", []).append("REG-refund")
                original = json.dumps({"scenarios": rows})
                plan.write_text(original)
                correct = assigned == "TC-01"
                result = self.select(*args, status=0 if correct else 1)
                self.assertEqual(plan.read_text(), original)
                self.assertEqual([r["id"] for r in result["selected"]], ["REG-expiry", "REG-refund", "REG-round"])
                self.assertEqual(result["plan_gaps"], [] if correct else
                                 [{"id": "REG-refund", "test_id": "TC-01", "plan_test_id": assigned}])
                if assigned:
                    next(row for row in rows if row["id"] == assigned)["regressions"].remove("REG-refund")

    def git(self, *args):
        return subprocess.check_output(["git", "-C", self.root, "-c", "user.name=Test",
                                        "-c", "user.email=test@example.invalid", *args], text=True).strip()

    def test_candidate_uses_its_own_catalogue_and_both_sides_of_rename(self):
        self.git("init", "-q")
        self.doc.write_text(self.marker(paths=["old name.py"]) + "\n" +
                            self.marker(id="REG-new", paths=["new name.py"]) + "\n" +
                            self.marker(id="REG-base-only", paths=["base-only.py"]))
        (self.root / "old name.py").write_text("contents")
        self.git("add", ".")
        self.git("commit", "-qm", "initial")
        self.git("branch", "candidate")
        (self.root / "base-only.py").write_text("")
        self.git("add", ".")
        self.git("commit", "-qm", "target change")
        base = self.git("rev-parse", "HEAD")
        self.git("checkout", "-q", "candidate")
        self.git("mv", "old name.py", "new name.py")
        self.git("commit", "-qm", "rename")
        candidate = self.git("rev-parse", "HEAD")
        self.doc.write_text("working tree no longer contains these records")
        result = self.select("--base", base, "--candidate", "HEAD")
        self.assertEqual(result["candidate"], candidate)
        self.assertEqual(result["changed"], ["new name.py", "old name.py"])
        self.assertEqual([r["id"] for r in result["selected"]], ["REG-expiry", "REG-new"])
        self.assertEqual(self.select("--base", "HEAD", "--candidate", "HEAD")["selected"], [])

    def prepare_suite(self, *test_ids):
        self.git("init", "-q")
        self.git("commit", "-qm", "baseline", "--allow-empty")
        rows = [self.marker(id=f"REG-suite-{i}", test_id=key, scope="suite") for i, key in enumerate(test_ids)]
        rows.append(self.marker())
        manual = {**self.row, "id": "REG-hand", "test_id": "smoke", "mode": "manual",
                  "steps": "smoke test", "scope": "suite"}
        del manual["command"]
        rows.append("<!-- hl-regression " + json.dumps(manual) + " -->")
        self.doc.write_text("\n".join(rows))
        self.git("add", ".")
        self.git("commit", "-qm", "candidate")
        return self.git("rev-parse", "HEAD")

    def junit(self, path, rows, *, revision=None):
        suite = ET.Element("testsuite")
        if revision:
            ET.SubElement(ET.SubElement(suite, "properties"), "property", name="revision", value=revision)
        for attrs, props, tag in rows:
            case = ET.SubElement(suite, "testcase", attrs)
            properties = ET.SubElement(case, "properties")
            for key, value in props:
                ET.SubElement(properties, "property", name=key, value=value)
            if tag:
                ET.SubElement(case, tag)
        ET.ElementTree(suite).write(self.root / path)

    def test_suite_reports_require_selected_automatic_cases_in_candidate_execution(self):
        revision = self.prepare_suite("UT-17", "Calc::round", "test_replay")
        self.junit("unit.xml", [({"name": "round", "classname": "Calc"}, [], None),
                                ({"name": "native"}, [("test_id", "UT-17")], None)], revision=revision)
        self.junit("integration.xml", [({"name": "test_replay"}, [("revision", revision)], None)])
        options = ["--base", "HEAD^", "--candidate", "HEAD", "--suite-junit", "unit.xml"]
        rows = self.select(*options, status=1)["suite_results"]
        self.assertEqual([(r["test_id"], r["status"]) for r in rows],
                         [("UT-17", "passed"), ("Calc::round", "passed"), ("test_replay", "not_run")])
        complete = self.select(*options, "--suite-junit", "integration.xml")["suite_results"]
        self.assertEqual([r["status"] for r in complete], ["passed"] * 3)
        self.assertEqual(complete[1]["evidence"][0]["case"], "Calc::round")
        self.assertEqual(complete[2]["evidence"][0]["artifact"], "integration.xml")
        self.assertNotIn("suite_results", self.select("--base", "HEAD^", "--candidate", "HEAD"))
        self.assertIn("--base", self.select("--changed", self.path, "--suite-junit", "unit.xml", status=2))

    def test_suite_rejects_failed_retries_skips_and_stale_or_ambiguous_identity(self):
        revision = self.prepare_suite("test_total")
        old = self.git("rev-parse", "HEAD^")
        run = ["--base", "HEAD^", "--candidate", "HEAD", "--suite-junit", "unit.xml"]
        for suite_revision, case_props, attrs, tag, expected in [
            (revision, [], {}, "failure", "failed"), (revision, [], {}, "flakyError", "failed"),
            (revision, [], {}, "rerunFailure", "failed"), (revision, [], {}, "skipped", "skipped"),
            (revision, [], {"status": "disabled"}, None, "skipped"), (old, [], {}, None, "invalid_evidence"),
            (old, [("revision", revision)], {}, None, "invalid_evidence"),
            (revision, [("revision", old)], {}, None, "invalid_evidence"), (None, [], {}, None, "invalid_evidence"),
            (revision, [("test_id", "other")], {}, None, "not_run"),
        ]:
            with self.subTest(tag=tag, case_props=case_props, suite_revision=suite_revision, attrs=attrs):
                self.junit("unit.xml", [({"name": "test_total", **attrs}, case_props, tag)], revision=suite_revision)
                self.assertEqual(self.select(*run, status=1)["suite_results"][0]["status"], expected)
        self.junit("unit.xml", [({"name": "test_total", "classname": c}, [], None) for c in ("A", "B")],
                   revision=revision)
        self.assertEqual(self.select(*run, status=1)["suite_results"][0]["status"], "invalid_evidence")
        self.junit("unit.xml", [({"name": "test_total"}, [], "failure"), ({"name": "test_total"}, [], None)],
                   revision=revision)
        self.assertEqual(self.select(*run, status=1)["suite_results"][0]["status"], "failed")
        self.junit("unit.xml", [({"name": "test_total"}, [("revision", revision), ("revision", old)], None)])
        self.assertIn("冲突", self.select(*run, status=2))
        (self.root / "unit.xml").write_text("<bad")
        self.assertIn("unit.xml", self.select(*run, status=2))


if __name__ == "__main__":
    unittest.main()
