import base64
import json
from pathlib import Path
import subprocess
import sys
import unittest
from tempfile import TemporaryDirectory


CLI = Path(__file__).resolve().parents[1] / "hllegacy" / "verify-deliverables.py"

# One small orders application with an HTTP entry, a DB, a view, and a known debt.
# The source inventory stays outside the deliverable so the two sets can disagree.
REPORTS = {
    "stack": ("项目技术栈清单", "标识|类别|版本依据|用途|证据",
              ["SQLite|数据库|3.40（运行快照）|持久化订单|environment.txt:1"]),
    "modules": ("模块架构说明", "标识|职责|边界与依赖|入口|证据",
                ["orders|读取订单|向存储层查询|list_orders|orders.py:1"]),
    "architecture": ("逻辑架构图", "标识|起点|终点|数据或动作|证据",
                     ["list-orders|API|Storage|查询订单编号|orders.py:2"]),
    "database": ("ER 图与数据库设计", "标识|实体与键|关系或约束|迁移或索引|证据",
                 ["orders|orders.id 主键|单表主键唯一|初始迁移创建主键索引|schema.sql:1"]),
    "api": ("API 端点清单", "标识|调用方|输入|输出|权限|证据",
            ["GET /orders|订单列表页|账户编号|订单编号列表|登录可读|routes.txt:1",
             "GET /orders/{id}|订单详情页|订单编号|订单名称|仅所属账户可读|routes.txt:2"]),
    "ui": ("前端设计规范", "标识|状态|样式值|交互|截图|证据",
           ["order-list|加载完成|间距 8px|点选行进入详情|list.png|design.css:1"]),
    "quality": ("代码质量基线", "标识|口径|实测结果|方法|证据",
                ["order-tests|订单读取用例|2 项通过|运行 unittest|review.log:1"]),
    "security": ("安全基线", "标识|检查范围|方法|发现与影响|处置|证据",
                 ["ownership|订单详情权限|核对账户隔离测试|其他账户访问被拒绝|维持隔离回归|review.log:2"]),
    "debt": ("技术债清单", "标识|严重性|影响|改进与验收|证据",
             ["order-pagination|重要|订单多时全量读取|加入分页并验证每页固定条数|orders.py:2"]),
}

DIAGRAMS = {
    "architecture": "```mermaid\nflowchart LR\n    API --> Storage\n```",
    "database": "```mermaid\nerDiagram\n    ORDERS {\n        int id PK\n    }\n```",
}


class LegacyDeliverables(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.root = self.work / "orders project"
        self.report = self.root / "knowledge" / "README.md"
        self.report.parent.mkdir(parents=True)
        sources = {
            "orders.py": "def list_orders(store):\n    return store.read_orders()\n",
            "schema.sql": "CREATE TABLE orders (id INTEGER PRIMARY KEY);\n",
            "design.css": ".orders { gap: 8px; }\n",
            "environment.txt": "SQLite 3.40\n",
            "routes.txt": "GET /orders\nGET /orders/{id}\n",
            "review.log": "orders suite: 2 passed\nforeign account denied: passed\n",
            "inventory.txt": "\n".join(f"{kind}: " + ", ".join(row.split("|", 1)[0] for row in rows)
                                       for kind, (_, _, rows) in REPORTS.items()),
        }
        for name, content in sources.items():
            (self.root / name).write_text(content, encoding="utf-8")
        # A decodable 1x1 PNG, so a check for real assets has a genuine positive case.
        (self.root / "list.png").write_bytes(base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nG"
            "PocFkFAALOAXesW+ROAAAAAElFTkSuQmCC"))

    def section(self, kind, *, status="完成", reason="", rows=None, inventory=None):
        title, header, defaults = REPORTS[kind]
        source = f"inventory.txt:{list(REPORTS).index(kind) + 1}"
        lines = [
            f"## {title} <!-- hllegacy:{kind} -->",
            "范围：商家订单仓库的本地快照",
            "版本：订单回归快照 v1",
            f"状态：{status}",
            "核验：对照注册清单与源码，核实所列条目和适用范围。",
            f"反查依据：{source}",
        ]
        if reason:
            lines.append(f"理由：{reason}")
        if status == "完成":
            ids = [row.split("|", 1)[0] for row in defaults]
            lines.append("反查清单：" + ("；".join(ids) if inventory is None else inventory))
            lines.extend(["", f"| {header} |", "|" + "---|" * len(header.split("|"))])
            lines.extend(f"|{row}|" for row in (defaults if rows is None else rows))
            if kind in DIAGRAMS:
                lines.extend(["", DIAGRAMS[kind]])
        return "\n".join(lines) + "\n"

    def write(self, *sections, path=None):
        (path or self.report).write_text("# 订单交接\n\n" + "\n".join(sections), encoding="utf-8")

    def verify(self, *kinds, succeeds, sources=()):
        args = [sys.executable, "-B", str(CLI), "--root", str(self.root)]
        for kind in kinds:
            args.extend(["--only", kind])
        for source in sources:
            args.extend(["--source", source])
        run = subprocess.run(args, cwd=self.work, capture_output=True, text=True, timeout=10)
        output = run.stdout + run.stderr
        self.assertNotIn("Traceback", output)
        if succeeds:
            self.assertEqual(run.returncode, 0, output)
        else:
            self.assertNotEqual(run.returncode, 0, output)
            self.assertTrue(output.strip(), "a failed check must produce diagnostics")
        return output

    def test_all_nine_can_share_existing_knowledge_without_new_outputs(self):
        sections = [self.section(kind) for kind in REPORTS]
        self.write(*sections)
        original = self.report.read_bytes()
        self.verify(succeeds=True)
        self.assertEqual([self.report], list(self.report.parent.rglob("*")))
        self.assertEqual(original, self.report.read_bytes())
        self.write(*sections[:-1])
        self.verify(succeeds=False)
        self.verify("api", "modules", succeeds=True)

    def test_subset_still_requires_every_selected_kind_and_unique_current_sections(self):
        api = self.section("api")
        self.write(api)
        self.verify("api", succeeds=True)
        self.verify("api", "modules", succeeds=False)
        (self.report.parent / "modules.md").write_text(self.section("modules"), encoding="utf-8")
        self.verify("api", "modules", succeeds=True)
        self.write(api + "\n" + api)
        self.verify("api", succeeds=False)

    def test_missing_local_ui_binding_only_affects_its_consumers(self):
        self.report.with_name("hllegacy-sources.json").write_text('{"screens":"knowledge/test/evidence/ui"}')
        self.write(self.section("api"), self.section("ui").replace("list.png", "screens//list.png"))
        self.verify("api", succeeds=True)
        self.assertIn("目录不存在", self.verify("ui", succeeds=False))
        target = self.report.parent / "test/evidence/ui/list.png"
        target.parent.mkdir(parents=True)
        target.write_bytes((self.root / "list.png").read_bytes())
        self.verify("api", "ui", succeeds=True)

    def test_same_size_wrong_inventory_and_duplicate_ids_block(self):
        rows = REPORTS["api"][2]
        for change in (dict(inventory="GET /orders；GET /returns"),
                       dict(rows=[rows[0], rows[0]]),
                       dict(inventory="GET /orders；GET /orders")):
            with self.subTest(change=change):
                self.write(self.section("api", **change))
                self.verify("api", succeeds=False)

    def test_fenced_example_and_snapshots_do_not_count_as_current_knowledge(self):
        archive = self.report.parent / "doc" / "v1"
        archive.mkdir(parents=True)
        self.write(self.section("api"), path=archive / "archive.md")
        self.write("```markdown\n" + self.section("api") + "```")
        self.verify("api", succeeds=False)

    def test_named_source_anchor_must_still_be_on_the_quoted_line(self):
        self.write(self.section("modules").replace("orders.py:1", "orders.py:1#list_orders"))
        self.verify("modules", succeeds=True)
        source = self.root / "orders.py"
        source.write_text("def list_orders_v2(store):\n    return store.read_orders()\n", encoding="utf-8")
        self.verify("modules", succeeds=False)

    def test_image_signature_alone_does_not_prove_a_screenshot_exists(self):
        self.write(self.section("ui"))
        (self.root / "list.png").write_bytes(b"\x89PNG\r\n\x1a\n")
        self.verify("ui", succeeds=False)

    def test_placeholder_missing_column_and_out_of_range_line_block(self):
        normal = self.section("api")
        for old, new in (("订单列表页", "TODO"), ("|输入|输出|", "|额外|输出|"),
                         ("routes.txt:2", "routes.txt:20"),
                         ("反查依据：inventory.txt:5", "反查依据：inventory.txt:99"),
                         ("状态：完成", "状态：未完成")):
            with self.subTest(new=new):
                self.assertIn(old, normal)
                self.write(normal.replace(old, new))
                self.verify("api", succeeds=False)

    def test_na_needs_evidence_and_absence_cannot_be_used_for_mandatory_artifacts(self):
        # In this variant the storage adapter belongs to another project.
        (self.root / "schema.sql").unlink()
        (self.root / "inventory.txt").write_text(
            "orders manifest inspected\nmodules inspected\narchitecture inspected\n"
            "repository scan: external store, no migrations or local tables\n"
            "api inspected\nui inspected\nquality inspected\nsecurity inspected\n"
            "issue review: pagination is implemented; no open debt in this snapshot\n",
            encoding="utf-8")
        (self.root / "orders.py").write_text(
            "def list_orders(store):\n    return store.read_page(limit=40)\n", encoding="utf-8")
        waived = self.section("database", status="不适用", reason="本范围仅消费外部接口，无本地持久化。")
        self.write(waived)
        self.verify("database", succeeds=True)
        self.write(waived.replace("inventory.txt:4", "inventory.txt:40"))
        self.verify("database", succeeds=False)
        self.write(self.section("database", status="不适用"))
        self.verify("database", succeeds=False)
        self.write(self.section("modules", status="不适用", reason="本范围仅消费外部接口。"))
        self.verify("modules", succeeds=False)
        self.write(self.section("debt", status="无发现", reason="核对本期修复和诊断记录，范围内未发现遗留项。"))
        self.verify("debt", succeeds=True)
        self.write(self.section("security", status="无发现", reason="运行通过。"))
        self.verify("security", succeeds=False)

    def test_waiver_must_agree_with_any_submitted_rows_and_inventory(self):
        for kind, state in (("database", "不适用"), ("debt", "无发现")):
            reviewed = self.section(kind, status=state, reason="抽查结果记在项目复核日志中。")
            rows_only = self.section(kind).split("\n\n", 1)[1]
            item = REPORTS[kind][2][0].split("|", 1)[0]
            for trail in (f"反查清单：{item}", rows_only):
                with self.subTest(kind=kind, trail=trail):
                    self.write(reviewed + "\n" + trail)
                    self.verify(kind, succeeds=False)

    def test_wrong_diagram_kind_bogus_screenshot_and_unrecognized_debt_severity_block(self):
        for kind, old, new in (("architecture", "flowchart LR", "pie"),
                               ("database", "erDiagram", "flowchart LR"),
                               ("ui", "list.png", "fake.png"),
                               ("debt", "|重要|", "|未分级|")):
            with self.subTest(kind=kind):
                (self.root / "fake.png").write_text("actually text", encoding="utf-8")
                text = self.section(kind)
                self.assertIn(old, text)
                self.write(text.replace(old, new))
                self.verify(kind, succeeds=False)

    def test_diagram_endpoints_and_er_entities_must_match_the_table(self):
        for kind, old, new in (("architecture", "API --> Storage", "Storage --> API"),
                               ("architecture", "API --> Storage", "API --> Billing"),
                               ("database", "ORDERS {", "CUSTOMERS {")):
            with self.subTest(kind=kind, new=new):
                valid = self.section(kind)
                self.assertIn(old, valid)
                self.write(valid.replace(old, new))
                self.verify(kind, succeeds=False)

    def test_report_cannot_prove_itself_or_refer_outside_project(self):
        outside = self.work / "outside.txt"
        outside.write_text("external evidence must remain private\n", encoding="utf-8")
        (self.root / "outside-link").symlink_to(outside)
        for ref in ("knowledge/README.md:3", "../outside.txt:1", "outside-link:1"):
            with self.subTest(ref=ref):
                self.write(self.section("api").replace("routes.txt:1", ref))
                diagnostic = self.verify("api", succeeds=False)
                self.assertNotIn("external evidence must remain private", diagnostic)

        # A real existing contract outside the generated section remains usable.
        self.write("已批准契约 API-09 规定订单列表供商家只读。\n",
                   self.section("api").replace("routes.txt:1", "knowledge/README.md:3"))
        self.verify("api", succeeds=True)

    def test_source_lines_must_be_nonempty_text(self):
        evidence = self.root / "evidence.log"
        for blob in (b"notes\n  \t\n", b"\x00\xff\xfe\n\x00b\n"):
            with self.subTest(blob=blob):
                evidence.write_bytes(blob)
                self.write(self.section("api").replace("routes.txt:1", "evidence.log:2"))
                self.verify("api", succeeds=False)

    def test_secret_shaped_fixture_is_blocked_without_echoing_it_in_diagnostics(self):
        fixture = "ghp_" + "A" * 36
        self.write(self.section("security") + f"\n```text\nAuthorization: Bearer {fixture}\n```\n")
        diagnostic = self.verify("security", succeeds=False)
        self.assertNotIn(fixture, diagnostic)

    def test_multirepo_evidence_requires_explicit_source_and_stays_inside_its_root(self):
        service = self.work / "service repo"
        service.mkdir()
        (service / "routes.txt").write_text("GET /orders\nGET /orders/{id}\n", encoding="utf-8")
        source = [f"service={service}"]
        api = self.section("api")
        self.write(api.replace("routes.txt:", "service//routes.txt:"))
        self.verify("api", succeeds=False)
        self.verify("api", succeeds=True, sources=source)
        (self.work / "private.log").write_text("private note outside both roots\n", encoding="utf-8")
        self.write(api.replace("routes.txt:1", "service//../private.log:1"))
        self.verify("api", succeeds=False, sources=source)

    def test_line_list_file_and_document_command_are_read_only(self):
        (self.root / "api-ids.txt").write_text("GET /orders\nGET /orders/{id}\n", encoding="utf-8")
        api = self.section("api", inventory="@api-ids.txt")
        sentinel = self.work / "SHOULD_NOT_RUN"
        self.write(api.replace("核验：对照注册清单与源码，核实所列条目和适用范围。",
                               f'核验：touch "{sentinel}"'))
        self.verify("api", succeeds=True)
        self.assertFalse(sentinel.exists())
        (self.root / "api-ids.txt").write_text("GET /orders\nGET /returns\n", encoding="utf-8")
        self.verify("api", succeeds=False)

    def test_openapi_reverse_lookup_detects_an_equal_count_route_substitution(self):
        spec = self.root / "openapi.json"
        document = {"openapi": "3.0.3", "info": {"title": "Orders", "version": "1"},
                    "paths": {"/orders": {"get": {"responses": {"200": {"description": "OK"}}}},
                              "/orders/{id}": {
                                  "parameters": [{"name": "id", "in": "path", "required": True,
                                                  "schema": {"type": "string"}}],
                                  "get": {"responses": {"200": {"description": "OK"}}}}}}
        spec.write_text(json.dumps(document), encoding="utf-8")
        self.write(self.section("api", inventory="@openapi-json:openapi.json"))
        self.verify("api", succeeds=True)
        document["paths"]["/returns/{id}"] = document["paths"].pop("/orders/{id}")
        spec.write_text(json.dumps(document), encoding="utf-8")
        self.verify("api", succeeds=False)

    def test_openapi_static_mount_prefix_is_part_of_public_route_identity(self):
        document = {"openapi": "3.0.3", "info": {"title": "Orders", "version": "1"},
                    "servers": [{"url": "/v1"}], "paths": {
                        path: {"get": {"responses": {"200": {"description": "OK"}}}}
                        for path in ("/orders", "/orders/{id}")}}
        (self.root / "openapi.json").write_text(json.dumps(document), encoding="utf-8")
        local_routes = self.section("api", inventory="@openapi-json:openapi.json")
        self.write(local_routes)
        self.verify("api", succeeds=False)
        self.write(local_routes.replace("GET /orders", "GET /v1/orders"))
        self.verify("api", succeeds=True)


if __name__ == "__main__":
    unittest.main()
