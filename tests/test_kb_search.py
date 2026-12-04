import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


CLI = Path(__file__).resolve().parents[1] / "hlkb" / "kb.py"
LOCATION = re.compile(r"^(knowledge/.+?\.md):(\d+)\b", re.MULTILINE)


class KnowledgeRecall(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.project = self.work / "project with spaces"
        (self.project / "knowledge").mkdir(parents=True)
        self.cache = self.work / "cache"

    def write(self, path, content, project=None):
        file = (project or self.project) / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(content, encoding="utf-8")
        return file

    def call(self, *args, project=None, code=0):
        result = subprocess.run([sys.executable, CLI, "--root", project or self.project, *args],
                                cwd=self.work, env={**os.environ, "XDG_CACHE_HOME": str(self.cache)},
                                text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        return result.stdout if code < 2 else result.stderr

    def test_new_session_finds_language_and_identifiers_then_reads_source(self):
        path = "knowledge/api/refunds.md"
        source = ("# 退款接口\n\n## 取消受理\n"
                  "超过冷静期的订单不得撤销，返回 E_REFUND_LOCKED。\n"
                  "来源 contracts/refund.yaml L27。\n"
                  "## 支付渠道\n本文末尾另列渠道费率。\n")
        self.write(path, source)
        self.write("knowledge/adr/payment.md", "# 裁决\n备选方案曾考虑冷静期。\n")
        for query in ("不得撤销", "E_REFUND_LOCKED", "contracts/refund.yaml", "冷静期 E_REFUND_LOCKED"):
            with self.subTest(query=query):
                hits = self.call("search", query, "--limit", "1")
                [(found, line)] = LOCATION.findall(hits)
                self.assertEqual(found, path)
                quoted = source.splitlines()[int(line) - 1]
                self.assertTrue(any(term in quoted for term in query.split()), hits)
                result = self.call("read", found, line, "--lines", "1")
                self.assertIn(quoted, result)
                self.assertNotIn("渠道费率", result)

    def test_same_code_recalls_current_evidence_and_keeps_old_only_records_searchable(self):
        path = "knowledge/error-codes/README.md"
        code = "E_RECEIPT_WAIT"
        old = ("# 收单错误码\n## v1 处理办法（已废弃）\n"
               f"{code} 需要人工导出。\n来源 contracts/v1/receipt.yaml。\n")
        self.write(path, old)
        [(found, line)] = LOCATION.findall(self.call("search", code, "--limit", "1"))
        self.assertIn("contracts/v1/receipt.yaml", self.call("read", found, line))

        other = "## 其他错误码\n" + "".join(f"E_OTHER_{i} 见渠道对照表。\n" for i in range(40))
        current = ("## v3 处理办法（现行）\n"
                   f"{code} 应查询原交易。\n来源 contracts/v3/reconcile.yaml。\n")
        self.write(path, old + other + current)
        [(found, line)] = LOCATION.findall(self.call("search", code, "--limit", "1"))
        self.assertEqual(found, path)
        excerpt = self.call("read", found, line)
        self.assertIn("应查询原交易", excerpt)
        self.assertIn("contracts/v3/reconcile.yaml", excerpt)
        self.assertNotIn("人工导出", excerpt)

    def test_refund_rule_spans_heading_and_body_and_can_be_looked_up_by_version(self):
        for version in (1, 2, 3):
            self.write(f"knowledge/refunds/v{version}.md",
                       f"# v{version} 退款回执（已废弃）\n退款 超时后重新提交。\n")
        self.write("knowledge/refunds/v4.md", "# v4 退款回执（现行）\n## 处理办法\n"
                   "超时后按原操作号核对，避免重复写入。v1 见旧记录。\n")
        # A similarly named version and an unrelated current section must not win.
        self.write("knowledge/settlement/v10.md",
                   "# v10 清算\n## 退款冲正\n参照原交易。\n## 入账（现行）\n超时后重跑。\n")

        hits = self.call("search", "退款 超时").splitlines()
        self.assertIn("knowledge/refunds/v4.md:3", hits[0])
        for text in ("[现行]", "v4", "按原操作号核对"):
            self.assertIn(text, hits[0])
        self.assertIn("已废弃", hits[1])
        history = self.call("search", "v1 退款 超时", "--limit", "1")
        for text in ("knowledge/refunds/v1.md:2", "已废弃", "重新提交"):
            self.assertIn(text, history)
        self.assertNotIn("v10.md", self.call("search", "v1"))
        self.assertNotIn("v10.md", self.call("search", "v1 退款 超时", "--limit", "10"))

        self.write("knowledge/glossary.md", "# 回冲\n标准码 REC_WAIT_V4。\n")
        self.call("search", "回冲 超时", code=1)
        self.assertIn("REC_WAIT_V4", self.call("search", "回冲"))
        self.write("knowledge/refunds/v4.md",
                   "# v4 退款回执（现行）\n超时后按原操作号核对。\n规则编号：REC_WAIT_V4\n")
        result = self.call("search", "REC_WAIT_V4 超时", "--limit", "1")
        self.assertIn("按原操作号核对", result)
        self.assertIn("规则编号：REC_WAIT_V4", result)

    def test_status_references_in_subheadings_do_not_override_version(self):
        self.write("knowledge/v1.md", "# v1（已废弃）\n## 与现行规则的差异\nRETRY_WAIT 自动重试。\n")
        self.write("knowledge/v2.md", "# v2（现行）\n## 与历史规则的差异\nRETRY_WAIT 查询原交易。\n")
        hits = self.call("search", "RETRY_WAIT").splitlines()
        self.assertIn("knowledge/v2.md:3 [现行]", hits[0])
        self.assertIn("knowledge/v1.md:3 [历史/已失效]", hits[1])
        history = self.call("search", "v1 RETRY_WAIT", "--limit", "1")
        self.assertIn("knowledge/v1.md:3 [历史/已失效]", history)

    def test_only_declared_status_overrides_inheritance(self):
        self.write("knowledge/adr.md", "# 缓存\n> **状态**: Accepted\n"
                   "## 迁移备注（历史规则的差异）\n状态：参照已废弃的方案。\nADR_CHECK\n"
                   "## v1\n### Status\nSuperseded by [0002](0002.md)\n### 表格\n"
                   "| 枚举 | 说明 | 状态 |\n|---|---|---|\n"
                   "| ACTIVE | ENUM_CHECK | 待裁决 |\n| ACTIVE | CHECK_ENUM | 待核 |\n"
                   "\nSUPERSEDED_POLICY 保留旧决策。\n")
        for query, expected in (("ADR_CHECK", "[现行]"), ("ENUM_CHECK", "[待裁决]"),
                                ("CHECK_ENUM", "[待核]"), ("SUPERSEDED_POLICY", "[历史/已失效]")):
            with self.subTest(query=query):
                self.assertIn(expected, self.call("search", query, "--limit", "1"))

    def test_annotated_state_ignores_comments_and_documentation_examples(self):
        self.write("knowledge/v1.md", "# v1（已废弃，见 v2）\n<!--\n状态：现行\n-->\n"
                   "    状态：现行\n## 比较（current behavior）\nOLD_ACTION 仅供历史复查。\n"
                   "```md\n接口 | 状态\n--- | ---\nEXAMPLE_ROW | 现行\n```\n")
        self.assertIn("[历史/已失效]", self.call("search", "OLD_ACTION", "--limit", "1"))
        self.assertIn("[历史/已失效]", self.call("search", "EXAMPLE_ROW", "--limit", "1"))

    def test_custom_status_fields_and_adr_status_versus_references(self):
        self.write("knowledge/adr/cache.md", "# 缓存（现行）\n"
                   "## 预览\n状态：试运行\nTRIAL_CACHE\n"
                   "## 拟议的写策略\n### Status\nDraft\n### 依据\nDRAFT_CACHE\n"
                   "## 对照（Draft）\n状态：参照已废弃的方案。\nREFERENCE_CACHE\n")
        for query, label in (("TRIAL_CACHE", "试运行"), ("DRAFT_CACHE", "Draft"),
                             ("REFERENCE_CACHE", "现行")):
            with self.subTest(query=query):
                self.assertIn(f"[{label}]", self.call("search", query, "--limit", "1"))

    def test_table_rows_keep_their_own_status_and_relevance(self):
        self.write("knowledge/error-codes/receipt.md",
                   "# 回执定义\n| 错误码 | 状态 | 处理方式 |\n|---|---|---|\n"
                   "| ERR_WAIT | 已废弃 | 人工导出 |\n| ERR_WAIT | 现行 | 查询原交易 |\n")
        old = self.call("search", "ERR_WAIT 人工导出", "--limit", "1")
        self.assertIn("人工导出", old)
        self.assertIn("已废弃", old)
        self.assertNotIn("查询原交易", old)
        current = self.call("search", "回执 ERR_WAIT", "--limit", "1")
        self.assertIn("查询原交易", current)
        self.assertNotIn("人工导出", current)

    def test_status_declarations_keep_unverified_entries_out_of_current_results(self):
        self.write("knowledge/api/billing.md", "# 账单（现行）\n"
                   "接口 | 状态及依据\n:--- | ---:\n"
                   "PLAN_ROUTE | 计划，排期见需求\nREVIEW_ROUTE | 待核\n"
                   "CUSTOM_ROUTE | 沙箱试用\n\n"
                   "## 审批（待确认）\nAPPROVAL_RULE\n"
                   "## 对账\n状态：**待核**。需实测\nRECONCILE_RULE\n"
                   "## 现有入口\nLIVE_ROUTE\n")
        for query, label in (("PLAN_ROUTE", "计划"), ("REVIEW_ROUTE", "待核"),
                             ("CUSTOM_ROUTE", "沙箱试用"), ("APPROVAL_RULE", "待确认"),
                             ("RECONCILE_RULE", "待核"), ("LIVE_ROUTE", "现行")):
            with self.subTest(query=query):
                self.assertIn(f"[{label}]", self.call("search", query, "--limit", "1"))

    def test_borderless_table_rows_do_not_share_sources(self):
        self.write("knowledge/api/billing.md", "# 账单\n接口 | 依据\n--- | ---\n"
                   "LIVE_ROUTE | 已测试\nOLD_ROUTE | [旧设计](missing.md)\n")
        self.assertNotIn("来源待复核", self.call("search", "LIVE_ROUTE"))
        self.assertIn("来源待复核 L5", self.call("search", "OLD_ROUTE"))

    def test_pending_rule_conflict_under_current_policy_retains_its_own_status(self):
        path = "knowledge/README.md"
        self.write(path, "# 订单导出规范（现行）\n"
                   "已批准 ExportService 统一生成导出记录。\n"
                   "## 与现行约定冲突的旧版适配器（待裁决）\n"
                   "LegacyExport 直接读库，两方依据见导出约定和适配器实现。\n"
                   "## 其他约束\n"
                   "OrderView 只读已生成的导出记录。\n")
        for term, label in (("LegacyExport", "[待裁决]"), ("ExportService", "[现行]"),
                            ("OrderView", "[现行]")):
            with self.subTest(term=term):
                hit = self.call("search", term, "--limit", "1")
                self.assertIn(label, hit)
                [(found, line)] = LOCATION.findall(hit)
                self.assertIn(term, self.call("read", found, line, "--lines", "1"))

    def test_changes_same_size_atomic_replace_rename_and_removal(self):
        old = "knowledge/pitfalls/worker.md"
        new = "knowledge/pitfalls/manual.md"
        file = self.write(old, "JOB-A01\n")
        self.assertIn(old, self.call("search", "JOB-A01"))
        previous = file.stat()
        updated = self.write("knowledge/pitfalls/edit.tmp", "JOB-B02\n")
        os.utime(updated, ns=(previous.st_atime_ns, previous.st_mtime_ns))
        updated.replace(file)
        self.assertIn(old, self.call("search", "JOB-B02"))
        self.assertIn("未命中", self.call("search", "JOB-A01", code=1))
        file.rename(self.project / new)
        hits = self.call("search", "JOB-B02")
        self.assertIn(new, hits)
        self.assertNotIn(old, hits)
        (self.project / new).unlink()
        self.assertIn("未命中", self.call("search", "JOB-B02", code=1))

    def test_current_project_only_and_source_survives_cache_loss(self):
        name = "knowledge/adr/storage.md"
        other = self.work / "other project"
        source = "# 存储策略\n留存凭单 STRG-701。\n"
        self.write(name, source)
        self.write(name, "# 存储策略\n留存凭单 STRG-808。\n", project=other)
        self.assertIn(name, self.call("search", "STRG-701"))
        self.assertIn(name, self.call("search", "STRG-808", project=other))
        self.call("search", "STRG-701", code=1, project=other)
        self.call("search", "STRG-808", code=1)
        self.cache = self.work / "fresh cache"
        self.assertIn(f"{name}:2", self.call("search", "STRG-701"))
        self.assertEqual((self.project / name).read_text(), source)

    @unittest.skipUnless(hasattr(os, "getuid"), "私有临时目录使用 POSIX 所有者权限")
    def test_sandboxed_default_cache_persists_between_processes(self):
        name = "knowledge/glossary.md"
        self.write(name, "出账批次 BILL_CYCLE。\n")
        blocked = self.work / "blocked"
        blocked.touch()  # A regular file makes its cache subdirectory unwritable for any user.
        private = self.work / "private-temp"
        private.mkdir(mode=0o700)
        driver = """\
import runpy, sys
from pathlib import Path
from unittest.mock import patch
blocked, script, *args = sys.argv[1:]
sys.argv = [script, *args]
with patch.object(Path, "home", return_value=Path(blocked)):
    runpy.run_path(script, run_name="__main__")
"""
        env = {**os.environ, "XDG_CACHE_HOME": "", "TMPDIR": str(private)}
        for _ in range(2):
            result = subprocess.run([sys.executable, "-c", driver, blocked, CLI, "--root",
                                     self.project, "search", "BILL_CYCLE"],
                                    env=env, capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(f"{name}:1", result.stdout)
            self.assertTrue(any(p.is_file() and p.stat().st_size for p in private.rglob("*")),
                            "受限宿主应在私有临时目录保留索引供下个进程复用")

    def test_scoped_search_and_read_exclude_snapshots_and_external_files(self):
        external = self.write("private/source.md", "unpublished-keynote\n")
        kb = self.project / "knowledge"
        (kb / "leak.md").symlink_to(external)
        (kb / "linked").symlink_to(external.parent, target_is_directory=True)
        self.write("knowledge/doc/v2/prd.md", "unpublished-keynote\n")
        self.write("knowledge/.scratch/notes.md", "unpublished-keynote\n")
        self.assertIn("未命中", self.call("search", "unpublished-keynote", code=1))
        for name in ("knowledge/leak.md", "knowledge/linked/source.md", "knowledge/../private/source.md",
                     "knowledge/doc/v2/prd.md", "knowledge/.scratch/notes.md"):
            with self.subTest(name=name):
                error = self.call("read", name, "1", code=2)
                self.assertTrue(error.strip())
                self.assertNotIn("unpublished-keynote", error)

    def test_long_lines_and_many_matches_stay_within_output_budget(self):
        marker = "E_LATE_RECONCILE"
        for i in range(7):
            self.write(f"knowledge/tests/settlement-{i}.md",
                       "# 交接记录\n" + "前" * 7000 + marker + "后" * 6000 + "\n" + "尾" * 3000)
        hits = self.call("search", marker)
        found = LOCATION.findall(hits)
        self.assertEqual(len(found), 3)
        self.assertEqual(len({path for path, _ in found}), 3)
        self.assertLessEqual(len(hits), 1100)
        for record in hits.splitlines():
            if LOCATION.match(record):
                self.assertIn(marker, record)
        path, line = found[0]
        self.assertEqual(line, "2")
        window = self.call("read", path, line)
        self.assertIn(f"{path}:2", window)
        self.assertLessEqual(len(window), 2000)

    def test_empty_library_and_out_of_range_read(self):
        self.assertIn("未命中", self.call("search", "不存在", code=1))
        self.write("knowledge/glossary.md", "有效术语\n")
        self.assertIn("knowledge/glossary.md:1", self.call("search", "有效术语"))
        self.assertTrue(self.call("read", "knowledge/glossary.md", "2", code=2).strip())

    def test_new_knowledge_index_manual_and_handoff_have_distinct_scopes(self):
        self.write("knowledge/doc/prd.md", "# 已确认需求总表\n[当前交接包](v3/prd.md)\n")
        self.write("knowledge/doc/user/start.md", "使用入门操作说明。\n")
        self.write("knowledge/doc/v3/prd.md", "AC-103 当前包待验收的条款。\n")
        self.write("knowledge/doc/v4/prd.md", "AC-104 晚于现行包的草稿。\n")
        self.write("knowledge/prd.md", "[当前交接包](doc/v4/prd.md)\n")
        self.write("knowledge/test/evidence/page.md", "截图中临时的本地记录。\n")
        self.assertIn("doc/prd.md", self.call("search", "已确认需求总表"))
        self.assertIn("入门操作", self.call("read", "knowledge/doc/user/start.md", "1"))
        self.assertIn("doc/user/start.md", self.call("search", "操作说明"))
        self.call("search", "AC-103", code=1)
        self.call("search", "本地记录", code=1)
        self.call("read", "knowledge/test/evidence/page.md", "1", code=2)
        self.assertIn("当前包待验收", self.call("search", "AC-103", "--handoff"))
        self.call("search", "AC-104", "--handoff", code=1)
        self.write("docs/v5/prd.md", "AC-195 之前的布局。\n")
        self.write("knowledge/doc/prd.md", "[当前交接包](../../docs/v5/prd.md)\n")
        self.assertIn("之前的布局", self.call("search", "AC-195", "--handoff"))

    def test_nonversion_legacy_manual_remains_visible_to_all_knowledge_commands(self):
        name = "knowledge/doc/操作手册.md"
        manual = self.write(name, "# 对账\n对账权限见[实现](../../src/reconcile.py)。\n")
        self.assertIn('"status": "present"', self.call("check-project", "--no-tool-agents"))
        self.call("init-project", "--add", "knowledge", "--no-tool-agents")
        self.assertIn(f"{name}:2", self.call("search", "对账权限"))
        self.assertIn("对账权限", self.call("read", name, "2"))
        self.assertIn(f"{name}:2", self.call("check-sources", code=1))
        self.assertIn("对账权限", manual.read_text())

    def test_regular_search_ranks_real_current_pointer_before_examples_and_marks_legacy_history(self):
        old = self.write("knowledge/prd.md", "# 交接\n[当前交接包](doc/v1/prd.md)\n对账历史保留。\n")
        self.write("knowledge/doc/v1/prd.md", "AC-01 旧版\n")
        self.call("init-project", "--add", "knowledge", "--no-tool-agents")
        canonical = self.project / "knowledge/doc/prd.md"
        canonical.write_text(canonical.read_text().replace("(v1/prd.md)", "(v2/prd.md)"))
        self.write("knowledge/doc/v2/prd.md", "AC-01 现版\n")
        first = self.call("search", "当前交接包", "--limit", "1")
        self.assertIn("[现行]", first)
        self.assertIn("[当前交接包](v2/prd.md)", first)
        self.assertNotIn("vN/prd.md", first)
        self.assertIn("现版", self.call("search", "AC-01", "--handoff"))
        history = self.call("search", "当前交接包 v1")
        self.assertIn("[历史/已失效]", history)
        self.assertIn("knowledge/prd.md", self.call("search", "对账历史保留"))
        self.assertIn("[当前交接包](doc/v1/prd.md)", old.read_text())

    def test_selected_handoff_is_scoped_even_with_a_newer_draft_and_an_old_layout(self):
        self.write("knowledge/prd.md", "[当前交接包](doc/v2/prd.md)\n[历史](../docs/v2/prd.md)\n")
        self.write("knowledge/doc/v2/prd.md", "# 评审\n| 待决事项 | 责任方 |\n|---|---|\n"
                   "| D20 | 与年结无关 |\n| D2 年度结账 | 待 HR 决定 |\n")
        self.write("knowledge/doc/v9/prd.md", "# 新草稿\nD2 自动结转。")
        self.write("docs/v2/prd.md", "# 历史\nD2 旧年冻结。")
        hit = self.call("search", "D2", "--handoff", "--limit", "1")
        for expected in ("knowledge/doc/v2/prd.md:5", "待确认", "待 HR 决定"):
            self.assertIn(expected, hit)
        self.assertIn("待 HR 决定", self.call("read", "knowledge/doc/v2/prd.md", "5", "--handoff"))
        self.call("read", "docs/v2/prd.md", "2", "--handoff", code=2)
        self.call("search", "D2", code=1)
        self.call("search", "D2", "--handoff", "v2", code=2)
        self.write("knowledge/prd.md", "[当前交接包](../docs/v2/prd.md)\n")
        self.assertIn("旧年冻结", self.call("search", "D2", "--handoff"))

    def test_only_a_pointer_in_visible_prose_selects_the_current_handoff(self):
        self.write("knowledge/doc/v4/prd.md", "AC-01 本期定义。")
        self.write("knowledge/doc/v2/prd.md", "AC-01 历史定义。")
        old = "[当前交接包](doc/v2/prd.md)"
        current = "[当前交接包](doc/v4/prd.md)"
        examples = f"\ufeff# 使用说明\n````md\n```\n{old}\n````\n~~~md\n{old}\n~~~\n<!--\n{old}\n-->\n"
        self.write("knowledge/prd.md", examples + current)
        self.assertIn("本期定义", self.call("search", "AC-01", "--handoff"))
        self.assertIn("本期定义", self.call("read", "knowledge/doc/v4/prd.md", "1", "--handoff"))
        for index in (examples, examples + current + "\n" + old):
            with self.subTest(index=index):
                self.write("knowledge/prd.md", index)
                self.assertIn("唯一", self.call("search", "AC-01", "--handoff", code=2))

    def test_missing_or_conflicting_handoff_pointer_never_selects_latest(self):
        self.write("knowledge/doc/v3/prd.md", "# 草案\nAC-05 仍在讨论。")
        for index in ("[草案](doc/v3/prd.md)",
                      "[当前交接包](doc/v3/prd.md)\n[当前交接包](../elsewhere/prd.md)"):
            with self.subTest(index=index):
                self.write("knowledge/prd.md", index)
                self.call("search", "AC-05", "--handoff", code=2)
                self.assertIn("仍在讨论", self.call("search", "AC-05", "--handoff", "knowledge/doc/v3"))

    def test_hidden_drafts_never_become_evidence_in_either_search(self):
        body = ("# 假期池（现行） <!-- 暗语：旧审批 -->\n"
                "<!--\nAC-17 撤销不返还。\n-->\n"
                "## 撤销\nAC-17 撤销成功立即返还。<!-- 人工恢复 -->\n"
                "示例代码见下一行。\n```python\nreturn credited_balance\n```\n")
        self.write("knowledge/prd.md", "[当前交接包](doc/v3/prd.md)\n")
        for path, args in (("knowledge/rules.md", ()), ("knowledge/doc/v3/prd.md", ("--handoff",))):
            self.write(path, body)
            hits = self.call("search", "AC-17", *args)
            self.assertEqual(len(hits.splitlines()), 1, hits)
            self.assertIn(f"{path}:6", hits)
            self.assertIn("立即返还", hits)
            for hidden in ("旧审批", "不返还", "人工恢复"):
                self.assertNotIn(hidden, hits)
                self.call("search", hidden, *args, code=1)
            self.assertIn(f"{path}:9", self.call("search", "credited_balance", *args))
            self.assertIn("人工恢复", self.call("read", path, "6", "--lines", "1", *args))

    def test_machine_markers_can_be_found_by_identifier_without_exposing_hidden_prose(self):
        self.write("knowledge/api.md", "# 规则（现行）\n## 端点 <!-- hllegacy:api -->\n实际端点清单。\n"
                   "<!-- hl-regression {\"id\":\"REG-LEAVE\",\"steps\":\"保留旧测试备注\"} -->\n"
                   "```md\n## 示例 <!-- hllegacy:ui -->\n```\n")
        self.assertIn("knowledge/api.md:2", self.call("search", "hllegacy:api"))
        result = self.call("search", "REG-LEAVE")
        self.assertIn("knowledge/api.md:4", result)
        self.assertNotIn("steps", result)
        for hidden in ("保留旧测试备注", "hllegacy:ui"):
            self.call("search", hidden, code=1)

    def test_old_cache_drops_hidden_words_from_candidate_selection_after_upgrade(self):
        source = self.write("knowledge/rules.md", "# 规则\n<!-- OLD_RULE -->\n审批后返还。\n"
                            "文档用 `<!--` 举例。\nLIVE_RULE 仍需可检索。\n")
        self.call("search", "LIVE_RULE")
        cache, = self.cache.glob("hlkb/*.sqlite3")
        stat = source.stat()
        old_stamp = f"{stat.st_ino}/{stat.st_size}/{stat.st_mtime_ns}/{stat.st_ctime_ns}"
        with sqlite3.connect(cache) as db:
            db.execute("UPDATE docs SET stamp=?", (old_stamp,))
            db.execute("UPDATE terms SET value=?", (source.read_text().casefold(),))
        self.call("search", "OLD_RULE 返还", code=1)
        self.assertIn("knowledge/rules.md:5", self.call("search", "LIVE_RULE"))

    def test_exact_tracking_numbers_in_both_libraries(self):
        self.write("knowledge/prd.md", "[当前交接包](doc/v2/prd.md)\n")
        body = ("# 用例（现行）\n| 编号 | 预期 |\n|---|---|\n"
                "| TC-020 AC-0120 BL-010 | 余额到期 |\n"
                "| TC-02 AC-012 BL-01 | 审批才扣 |\n")
        for path, args in (("knowledge/tests/leave.md", ()), ("knowledge/doc/v2/prd.md", ("--handoff",))):
            self.write(path, body)
            for term in ("TC-02", "AC-012", "BL-01"):
                hits = self.call("search", term, *args)
                self.assertIn(f"{path}:5", hits)
                self.assertNotIn("余额到期", hits)
            self.write(path, body.replace("| TC-02 AC-012 BL-01 | 审批才扣 |", ""))
            self.call("search", "TC-02", *args, code=1)
            self.call("search", "TC-02 余额到期", *args, code=1)
            self.write(path, "# 用例\n- TC-020 余额到期\n- TC-02 审批才扣\n")
            partial = self.call("search", "TC-02 余额到期", *args)
            self.assertIn("[部分命中]", partial)
            self.assertIn("审批才扣", partial)
            self.assertNotIn("TC-020", partial)


if __name__ == "__main__":
    unittest.main()
