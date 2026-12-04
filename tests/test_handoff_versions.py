import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


HLPM = Path(__file__).resolve().parents[1] / "hlpm"


class VersionedHandoff(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.project = Path(temp.name).resolve() / "project with spaces"
        self.project.mkdir()

    def call(self, script, *args, code=0):
        result = subprocess.run([sys.executable, HLPM / script, *args], cwd=self.project,
                                text=True, capture_output=True)
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        return result

    def versions(self):
        return json.loads(self.call("version.py", "list", ".").stdout)

    def retros(self, *selection):
        return json.loads(self.call("version.py", "retro", ".", *selection).stdout)

    def test_prd_form_uses_explicit_choice_then_project_state(self):
        for state, options, expected in (
            ("existing", [], "prd-mini.md"),
            ("new", [], "prd-cards.md"),
            ("unknown", [], "ask"),
            ("existing", ["--form", "standard"], "prd-cards.md"),
            ("new", ["--form", "iteration"], "prd-mini.md"),
            ("unknown", ["--form", "mini"], "prd-mini.md"),
        ):
            with self.subTest(state=state, options=options):
                actual = self.call("version.py", "prd-form", state, *options).stdout.strip()
                self.assertEqual(actual, expected)
                if expected != "ask":
                    self.assertTrue((HLPM / actual).is_file())

    def test_delivery_endpoint_depends_on_requested_scope_not_prd_form(self):
        for delivery, stop_after in (("prd", "4.5"), ("prototype", "6b.6"), ("workflow", "8.5"), ("handoff", "12.5")):
            for state, guide in (("new", "prd-cards.md"), ("existing", "prd-mini.md"), ("unknown", "ask")):
                with self.subTest(delivery=delivery, state=state):
                    result = self.call("version.py", "prd-form", state, "--delivery", delivery)
                    value = json.loads(result.stdout)
                    self.assertEqual((value["guide"], value["stop_after"]), (guide, stop_after))
                    if delivery in ("workflow", "handoff"):
                        self.assertEqual(value["test_stage_files"], ["acceptance-criteria.md", "test-cases.md"])
                    else:
                        self.assertNotIn("test_stage_files", value)
                    if guide == "ask":
                        self.assertNotIn("declaration", value)
                    else:
                        self.assertNotIn("required_companion", value)
                        self.assertEqual(value["ask_separately"], ["data-requirements.md", "interface-requirements.md"])
        override = self.call("version.py", "prd-form", "existing", "--form", "standard", "--delivery", "prd")
        self.assertEqual(json.loads(override.stdout)["declaration"], "<!-- hlpm:split -->")
        invalid = self.call("version.py", "prd-form", "existing", "--delivery", "all", code=2)
        self.assertEqual(invalid.stdout, "")
        self.assertEqual(list(self.project.iterdir()), [])

    def test_explicit_scale_selects_chapter_coverage_independently_of_delivery(self):
        full = [1, 2, 3, 4, 5, 6, 7, 10, 11, 12, 13, 16, 17]
        tiny = [1, 2, 4, 7]
        mini = [1, 2, 3, 4, 7, 16]
        for scale, form, chapters in (
            ("micro", None, tiny), ("iteration", None, mini), ("module", None, full),
            ("product", None, full), ("rebuild", None, full), ("micro", "standard", full),
            ("module", "iteration", mini), ("product", "mini", mini), ("rebuild", "mini", mini),
        ):
            with self.subTest(scale=scale, form=form):
                args = ["--form", form] if form else []
                result = self.call("version.py", "prd-form", "existing", "--scale", scale, *args,
                                   "--delivery", "prototype")
                value = json.loads(result.stdout)
                self.assertEqual(value["chapters"], chapters)
                self.assertEqual(value["stop_after"], "6b.6")
                self.assertEqual(value["guide"], "prd-cards.md" if chapters == full else "prd-mini.md")
                self.assertEqual(value["declaration"], "<!-- hlpm:split -->" if chapters == full else "<!-- hlpm:split-mini -->")
                self.assertNotIn("test_stage_files", value)
                self.assertEqual(value["ask_separately"], ["data-requirements.md", "interface-requirements.md"])

    def test_single_prd_selection_cannot_lose_a_requested_delivery(self):
        result = self.call("version.py", "prd-form", "new", "--single")
        plan = json.loads(result.stdout)
        self.assertEqual((plan["guide"], plan["declaration"], plan["stop_after"]),
                         ("prd-mini.md", "<!-- hlpm:single -->", "4.5"))
        self.assertNotIn("ask_separately", plan)
        self.assertNotIn("test_stage_files", plan)
        for delivery in ("workflow", "handoff", "prototype"):
            self.call("version.py", "prd-form", "new", "--single", "--delivery", delivery, code=2)

    def test_discovery_accepts_either_root_preserves_legacy_and_sorts_by_number(self):
        self.assertEqual(self.versions(), {"versions": [], "next": "knowledge/doc/v1"})
        old = self.project / "docs/v12"
        old.mkdir(parents=True)
        self.assertEqual(self.versions()["next"], "knowledge/doc/v13")
        self.assertEqual(self.call("version.py", "resolve", ".", "v12").stdout.strip(), str(old))
        for directory in ["knowledge/doc/v2", "docs/v0", "docs/v-old", "docs/v02"]:
            (self.project / directory).mkdir(parents=True)
        self.assertEqual([row["version"] for row in self.versions()["versions"]], ["v2", "v12"])
        self.assertEqual(self.call("version.py", "new", ".").stdout.strip(), str(self.project / "knowledge/doc/v13"))
        (self.project / "knowledge/doc/v12").mkdir()
        ambiguous = self.call("version.py", "resolve", ".", "v12", code=1).stderr
        self.assertIn("docs/v12", ambiguous)
        self.assertIn("knowledge/doc/v12", ambiguous)
        self.assertEqual(self.call("version.py", "resolve", ".", "docs/v12").stdout.strip(), str(old))

    def test_revised_legacy_package_is_accepted_then_completed_in_place(self):
        old = self.project / "docs/v7"
        old.mkdir(parents=True)
        report = old / "handoff-rejection.md"
        report.write_text("Rejected for missing AC-1; supplied in revision 2.")
        for _ in range(2):
            self.call("version.py", "mark", old, "reject")
        check = ("check-handoff.py", old, "--files-only", "--ui", "no", "--screenshots", "no", "--competitive", "no")
        self.call(*check, code=1)
        self.call("version.py", "mark", old, "complete", code=1)
        for file in ("prd.md", "test-cases.md", "consistency-matrix.md",
                     "non-functional-requirements.md", "handoff-self-check.md"):
            (old / file).write_text("v7 — requirement AC-1")
        self.call(*check)
        self.assertTrue((old / ".dev-rejected").is_file())
        for action in ("accept", "accept", "complete", "complete"):
            self.call("version.py", "mark", old, action)
        self.assertEqual(self.versions()["versions"], [{"version": "v7", "path": "docs/v7", "state": "completed"}])
        self.assertEqual(list(old.glob(".dev-*")), [old / ".dev-completed"])
        self.assertIn("AC-1", report.read_text())
        self.assertFalse((self.project / "knowledge/doc/v7").exists())
        self.call("version.py", "mark", old, "reject", code=1)

    def test_docs_handoff_keeps_evidence_without_creating_knowledge(self):
        version = Path(self.call("version.py", "new", ".", "--output-root", "docs").stdout.strip())
        self.assertEqual(version, self.project / "docs/v1")
        for name in ("prd.md", "test-cases.md", "consistency-matrix.md",
                     "non-functional-requirements.md", "handoff-self-check.md"):
            (version / name).write_text("v1")
        self.call("check-handoff.py", version, "--files-only", "--ui", "no",
                  "--screenshots", "no", "--competitive", "no")
        self.call("version.py", "mark", version, "accept")
        self.call("version.py", "mark", version, "complete")
        self.assertEqual(self.call("version.py", "resolve", ".", "v1").stdout.strip(), str(version))
        self.assertTrue((version / "test-cases.md").is_file())
        self.assertFalse((self.project / "knowledge").exists())

    def test_new_version_allocates_across_both_roots(self):
        default = Path(self.call("version.py", "new", ".").stdout.strip())
        self.assertEqual(default, self.project / "knowledge/doc/v1")
        selected = Path(self.call("version.py", "new", ".", "--output-root", "docs").stdout.strip())
        self.assertEqual(selected, self.project / "docs/v2")
        self.assertEqual(self.versions()["next"], "knowledge/doc/v3")
        self.call("version.py", "new", ".", "--output-root", "../outside", code=2)
        self.assertFalse((self.project.parent / "outside").exists())

    def test_retro_tracks_package_identity_when_another_root_gains_same_version(self):
        old = self.project / "docs/v7"
        old.mkdir(parents=True)
        retro = self.project / "knowledge/retro"
        retro.mkdir(parents=True)
        legacy = retro / "v7.md"
        legacy.write_text("原 v7 的产品段记录")

        before = self.retros("v7")
        self.assertEqual(before["legacy"][0]["candidates"], ["docs/v7"])
        self.assertEqual(before["packages"][0]["report"], "knowledge/releases/docs/v7.md")
        old_report = self.project / "knowledge/retro/docs/v7.md"
        old_report.parent.mkdir(parents=True)
        old_report.write_text("产品段；来源 docs/v7，关联 v7.md")
        (self.project / "knowledge/doc/v7").mkdir(parents=True)
        self.call("version.py", "retro", ".", "v7", code=1)

        for action in ("accept", "complete"):
            self.call("version.py", "mark", old, action)
        result = self.retros()
        by_package = {r["package"]: r for r in result["packages"]}
        self.assertEqual(by_package["docs/v7"], dict(package="docs/v7", state="completed",
                         report="knowledge/retro/docs/v7.md", exists=True))
        new = by_package["knowledge/doc/v7"]
        self.assertEqual(new["report"], "knowledge/releases/knowledge/doc/v7.md")
        self.assertFalse(new["exists"])
        self.assertEqual(self.retros(old)["packages"], [by_package["docs/v7"]])
        self.assertEqual(self.retros("knowledge/doc/v7")["legacy"], [
            {"report": "knowledge/retro/v7.md", "candidates": ["docs/v7", "knowledge/doc/v7"]}])
        self.assertEqual(legacy.read_text(), "原 v7 的产品段记录")
        self.assertEqual(old_report.read_text(), "产品段；来源 docs/v7，关联 v7.md")

    def test_two_retros_for_the_same_package_need_an_explicit_reconciliation(self):
        (self.project / "docs/v2").mkdir(parents=True)
        for area in ("releases", "retro"):
            report = self.project / f"knowledge/{area}/docs/v2.md"
            report.parent.mkdir(parents=True)
            report.write_text(f"复盘原件 {area}")
        error = self.call("version.py", "retro", ".", "docs/v2", code=1).stderr
        self.assertIn("两份复盘", error)
        self.assertIn("releases", error)
        self.assertIn("retro", error)
        (self.project / "docs/v3").mkdir()
        self.assertEqual(self.retros("docs/v3")["packages"][0]["report"], "knowledge/releases/docs/v3.md")

    def test_archived_and_contradictory_packages_do_not_enter_development(self):
        v1 = Path(self.call("version.py", "new", ".").stdout.strip())
        self.call("version.py", "mark", v1, "complete", code=1)
        self.call("version.py", "mark", v1, "archive")
        self.call("version.py", "mark", v1, "archive")
        self.call("version.py", "mark", v1, "accept", code=1)
        v2 = Path(self.call("version.py", "new", ".").stdout.strip())
        for marker in (".dev-rejected", ".dev-completed"):
            (v2 / marker).touch()
        self.assertEqual([r["state"] for r in self.versions()["versions"]], ["archived", "conflict"])
        self.call("version.py", "mark", v2, "accept", code=1)
        self.assertTrue((v2 / ".dev-completed").exists())

    def test_conflicting_mark_retries_after_interrupted_owner(self):
        version = Path(self.call("version.py", "new", ".").stdout.strip())
        holder = """
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from version import locked_directory
with locked_directory(Path(sys.argv[2])):
    print("locked", flush=True)
    sys.stdin.read()
"""
        with subprocess.Popen([sys.executable, "-c", holder, str(HLPM), str(version)],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as child:
            try:
                self.assertEqual(child.stdout.readline().strip(), "locked")
                self.call("version.py", "mark", version, "accept", code=1)
            finally:
                child.kill()
                child.wait()
        self.call("version.py", "mark", version, "accept")
        self.assertEqual(self.versions()["versions"][0]["state"], "accepted")

    def test_new_and_mark_refuse_redirected_roots(self):
        external = self.project.parent / "external"
        (external / "v4").mkdir(parents=True)
        (self.project / "docs").symlink_to(external, target_is_directory=True)
        self.call("version.py", "new", ".", code=1)
        self.call("version.py", "new", ".", "--output-root", "docs", code=1)
        self.call("version.py", "resolve", ".", "docs/v4", code=1)
        self.call("version.py", "mark", self.project / "docs/v4", "accept", code=1)
        self.call("version.py", "mark", external / "v4", "reject", code=1)
        self.assertEqual(list((external / "v4").iterdir()), [])
        self.assertFalse((self.project / "knowledge").exists())

    def test_page_evidence_tracks_nested_and_missing_pages(self):
        version = self.project / "docs/v1"
        design = version / "design"
        (design / "components").mkdir(parents=True)
        for file in ("prd.md", "test-cases.md", "consistency-matrix.md",
                     "non-functional-requirements.md", "handoff-self-check.md"):
            (version / file).write_text("v1")
        check = ("check-handoff.py", version, "--files-only", "--ui", "yes", "--screenshots", "yes", "--competitive", "no")
        (design / "components/cart.html").write_text("cart component")
        (version / "acceptance-plan.json").write_text("{")  # Existing inventory needs no valid plan.
        # Existing packages can keep uniquely named screenshots at the design root.
        (design / "screenshot-cart.png").write_bytes(b"sample")
        self.call(*check, "--page", "components/cart.html")
        (design / "cart.html").write_text("cart page")
        self.assertIn("design/components/screenshot-cart.png", self.call(*check, code=1).stderr)
        (design / "components/screenshot-cart.png").write_bytes(b"sample")
        self.call(*check)
        expected = ("--page", "components/cart.html", "--page", "flows/pay.diff.html")
        self.assertIn("design/flows/pay.diff.html", self.call(*check, *expected, code=1).stderr)
        (design / "flows").mkdir()
        (design / "flows/pay.diff.html").write_text("payment flow")
        (design / "flows/screenshot-pay.diff-error.png").write_bytes(b"error state")
        self.assertIn("design/flows/screenshot-pay.diff.png", self.call(*check, *expected, code=1).stderr)
        (design / "flows/screenshot-pay.diff.png").write_bytes(b"default state")
        self.call(*check, *expected)
        self.call(*check, "--page", "../outside.html", code=2)


if __name__ == "__main__":
    unittest.main()
