"""End-to-end behavior tests for the read-only skill audit CLI."""

from __future__ import annotations

import csv
import json
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
AS_OF = "2026-11-12T00:00:00Z"


def epoch(day: int) -> int:
    return int(datetime(2026, 11, day, tzinfo=timezone.utc).timestamp())


class SkillAuditCliTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.workspace = Path(self.temporary.name)
        self.skills_root = self.workspace / "skills"
        self.skills_root.mkdir()

    def add_skill(self, name: str) -> None:
        folder = self.skills_root / name
        folder.mkdir()
        (folder / "SKILL.md").write_text("# Example skill\n", encoding="utf-8")

    def invoke(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(ROOT / "skill_audit.py"),
             "--skills-root", str(self.skills_root),
             "--as-of", AS_OF, *args],
            capture_output=True, text=True, check=False,
        )

    def test_mixed_executor_logs_count_observations_without_claiming_complete_coverage(self) -> None:
        """A valid event in each adapter must be counted, never presented as full usage."""
        self.add_skill("research")
        self.add_skill("writer")
        claude = self.workspace / "claude.log"
        claude.write_text(
            f"{epoch(10)}\tSkill\tresearch\n"
            f"{epoch(11)}\tSkill\tresearch\n", encoding="utf-8",
        )
        other = self.workspace / "other.csv"
        with other.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(["timestamp", "executor", "skill"])
            writer.writerow(["2026-11-11T12:00:00Z", "Codex", "writer"])

        result = self.invoke(
            "--claude-log", str(claude), "--event-csv", str(other),
            "--expect-executor", "Claude", "--expect-executor", "Codex",
            "--format", "json",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        skills = {item["name"]: item for item in data["skills"]}
        self.assertEqual(data["observed_calls"], 3)
        self.assertEqual(skills["research"]["by_executor"], {"Claude": 2, "Codex": 0})
        self.assertEqual(skills["writer"]["by_executor"], {"Claude": 0, "Codex": 1})
        self.assertEqual(data["executors"]["Codex"]["status"], "log_supplied")
        self.assertFalse(data["coverage_verified"])

    def test_missing_executor_stays_unknown_not_zero(self) -> None:
        """A missing source cannot turn a skill into a verified zero-use skill."""
        self.add_skill("rare-protection")
        claude = self.workspace / "claude.log"
        claude.write_text("", encoding="utf-8")

        result = self.invoke(
            "--claude-log", str(claude),
            "--expect-executor", "Claude", "--expect-executor", "Codex",
            "--format", "json",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        skill = data["skills"][0]
        self.assertEqual(skill["by_executor"]["Claude"], 0)
        self.assertIsNone(skill["by_executor"]["Codex"])
        self.assertEqual(data["executors"]["Codex"]["status"], "unknown")
        self.assertEqual(data["executors"]["Claude"]["status"], "log_supplied")
        self.assertNotIn("safe_to_delete", json.dumps(data))

    def test_dates_malformed_rows_and_unmatched_events_are_counted_honestly(self) -> None:
        """Only in-window valid events for inventoried skills add to the total."""
        self.add_skill("audit")
        claude = self.workspace / "claude.log"
        claude.write_text(
            f"{epoch(10)}\tSkill\taudit\n"
            f"{epoch(10)}\tSkill\tnot-installed\n"
            f"{epoch(1)}\tSkill\taudit\n"  # in range (30 days)
            f"{epoch(10)}\tbroken\n"
            "garbage\tSkill\taudit\n"
            f"{epoch(12) + 60}\tSkill\taudit\n",  # future
            encoding="utf-8",
        )
        result = self.invoke("--claude-log", str(claude), "--days", "5", "--format", "json")
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(data["observed_calls"], 1)
        self.assertEqual(data["unmatched_events"], 1)
        self.assertEqual(data["invalid_rows"], 2)

    def test_markdown_does_not_expose_input_paths_or_confuse_missing_logs_with_zero(self) -> None:
        """Published excerpts must not leak local paths or present missing data as zero."""
        self.add_skill("task|helper")
        claude = self.workspace / "private-name.log"
        claude.write_text(f"{epoch(10)}\tSkill\ttask|helper\n", encoding="utf-8")
        result = self.invoke(
            "--claude-log", str(claude), "--expect-executor", "Codex",
            "--format", "markdown",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("task\\|helper", result.stdout)
        self.assertIn("未知", result.stdout)
        self.assertNotIn(str(self.workspace), result.stdout)
        self.assertNotIn("private-name.log", result.stdout)
        self.assertIn("不等于真实零调用", result.stdout)

    def test_unreadable_requested_log_fails_instead_of_silently_reporting_zero(self) -> None:
        """An invalid log path must fail closed, not produce an empty clean audit."""
        self.add_skill("test")
        result = self.invoke("--claude-log", str(self.workspace / "missing.log"))
        self.assertEqual(result.returncode, 2)
        self.assertIn("无法读取", result.stderr)
        self.assertEqual(result.stdout, "")

    def test_mixed_encoding_claude_log_requires_explicit_partial_mode(self) -> None:
        self.add_skill("research")
        self.add_skill("中文技能")
        claude = self.workspace / "private-name.log"
        payload = (
            b"\xef\xbb\xbf" + f"{epoch(10)}\tSkill\tresearch\r\n".encode()
            + f"{epoch(10)}\tSkill\t".encode() + b"research\xff\n"
            + b"malformed row\n"
            + f"{epoch(11)}\tSkill\t中文技能\n".encode()
        )
        claude.write_bytes(payload)
        strict = self.invoke("--claude-log", str(claude), "--format", "json")
        self.assertEqual(strict.returncode, 2, strict.stderr)
        self.assertEqual(strict.stdout, "")

        result = self.invoke("--claude-log", str(claude), "--allow-partial-claude-log",
                             "--format", "json")
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(data["observed_calls"], 2)
        self.assertEqual(data["invalid_rows"], 2)
        self.assertEqual(data["invalid_encoding_rows"], 1)
        self.assertFalse(data["coverage_verified"])
        self.assertEqual(data["executors"]["Claude"]["status"], "log_partial")
        self.assertTrue(all(row["next_step"] == "先补齐跨执行器证据" for row in data["skills"]))
        self.assertNotIn(str(self.workspace), result.stdout)
        self.assertEqual(claude.read_bytes(), payload)

    def test_partial_log_without_valid_rows_explicitly_reports_incomplete_coverage(self) -> None:
        self.add_skill("protection")
        claude = self.workspace / "damaged.log"
        claude.write_bytes(b"\xff\n\xfe\n")
        result = self.invoke("--claude-log", str(claude), "--allow-partial-claude-log",
                             "--format", "json")
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(data["executors"]["Claude"]["status"], "log_partial")
        self.assertEqual(data["invalid_encoding_rows"], 2)
        self.assertEqual(data["skills"][0]["next_step"], "先补齐跨执行器证据")
        self.assertFalse(data["coverage_verified"])
        markdown = self.invoke("--claude-log", str(claude), "--allow-partial-claude-log")
        self.assertEqual(markdown.returncode, 0, markdown.stderr)
        self.assertIn("部分可读", markdown.stdout)
        self.assertIn("编码损坏行：2", markdown.stdout)
        self.assertNotIn("damaged.log", markdown.stdout)

    def test_partial_mode_keeps_clean_log_counts_and_missing_paths_strict(self) -> None:
        self.add_skill("research")
        claude = self.workspace / "clean.log"
        claude.write_text(f"{epoch(10)}\tSkill\tresearch\n", encoding="utf-8")
        result = self.invoke("--claude-log", str(claude), "--allow-partial-claude-log",
                             "--format", "json")
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(data["observed_calls"], 1)
        self.assertEqual(data["invalid_encoding_rows"], 0)
        self.assertEqual(data["executors"]["Claude"]["status"], "log_supplied")
        missing = self.invoke("--claude-log", str(self.workspace / "missing.log"),
                              "--allow-partial-claude-log")
        self.assertEqual(missing.returncode, 2)
        self.assertEqual(missing.stdout, "")

    def test_partial_claude_mode_does_not_relax_csv_decoding(self) -> None:
        self.add_skill("research")
        other = self.workspace / "other.csv"
        other.write_bytes(b"timestamp,executor,skill\n2026-11-11T12:00:00Z,Codex,\xff\n")
        result = self.invoke("--event-csv", str(other), "--allow-partial-claude-log",
                             "--format", "json")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        self.assertIn("CSV", result.stderr)

    def test_skills_installed_as_directory_symlinks_are_inventoried(self) -> None:
        """Linked installations must not disappear from a user's Skill inventory."""
        original = self.workspace / "shared" / "linked-tool"
        original.mkdir(parents=True)
        (original / "SKILL.md").write_text("# Linked skill\n", encoding="utf-8")
        (self.skills_root / "linked-tool").symlink_to(original, target_is_directory=True)
        result = self.invoke("--format", "json")
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(data["skills_detected"], 1)
        self.assertEqual(data["skills"][0]["name"], "linked-tool")

    def test_orphan_skill_refs_report_missing_hook_and_config_targets(self) -> None:
        """Hook/config refs to absent Skills are listed; present refs are not orphans."""
        self.add_skill("research")
        self.add_skill("incident-response")
        refs = self.workspace / "skill-refs.csv"
        with refs.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(["kind", "skill"])
            writer.writerow(["hook", "research"])
            writer.writerow(["hook", "retired-responder"])
            writer.writerow(["hook", "retired-responder"])
            writer.writerow(["config", "incident-response"])
            writer.writerow(["config", "gone-helper"])
            writer.writerow(["rule", "research"])
            writer.writerow(["hook", ""])
            writer.writerow(["", "mystery"])

        result = self.invoke("--skill-ref", str(refs), "--format", "json")
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        orphans = {(item["kind"], item["skill"]): item["occurrences"] for item in data["orphan_references"]}
        self.assertEqual(orphans, {("hook", "retired-responder"): 2, ("config", "gone-helper"): 1})
        self.assertEqual(data["invalid_skill_ref_rows"], 3)
        self.assertNotIn("safe_to_delete", json.dumps(data))

        markdown = self.invoke("--skill-ref", str(refs))
        self.assertEqual(markdown.returncode, 0, markdown.stderr)
        self.assertIn("孤儿引用", markdown.stdout)
        self.assertIn("hook → retired-responder（2）", markdown.stdout)
        self.assertIn("config → gone-helper（1）", markdown.stdout)
        self.assertNotIn(str(self.workspace), markdown.stdout)
        self.assertNotIn("skill-refs.csv", markdown.stdout)

    def test_without_skill_ref_orphan_detection_is_not_claimed(self) -> None:
        """Omitting --skill-ref must not imply zero orphan references were verified."""
        self.add_skill("research")
        result = self.invoke("--format", "json")
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertNotIn("orphan_references", data)
        self.assertNotIn("invalid_skill_ref_rows", data)
        markdown = self.invoke()
        self.assertEqual(markdown.returncode, 0, markdown.stderr)
        self.assertNotIn("孤儿引用", markdown.stdout)

    def test_skill_ref_file_missing_fails_closed(self) -> None:
        self.add_skill("research")
        result = self.invoke("--skill-ref", str(self.workspace / "missing-refs.csv"))
        self.assertEqual(result.returncode, 2)
        self.assertIn("无法读取", result.stderr)
        self.assertEqual(result.stdout, "")

    def test_all_present_skill_refs_yield_empty_orphan_list(self) -> None:
        self.add_skill("research")
        refs = self.workspace / "clean-refs.csv"
        with refs.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(["kind", "skill"])
            writer.writerow(["HOOK", "research"])
            writer.writerow(["Config", "research"])
        result = self.invoke("--skill-ref", str(refs), "--format", "json")
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(data["orphan_references"], [])
        self.assertEqual(data["invalid_skill_ref_rows"], 0)

    def test_default_audit_does_not_write_html_unless_requested(self) -> None:
        """Omitting --html-report keeps the CLI read-only with respect to local files."""
        self.add_skill("research")
        before = {path.name for path in self.workspace.iterdir()}
        result = self.invoke("--format", "json")
        self.assertEqual(result.returncode, 0, result.stderr)
        after = {path.name for path in self.workspace.iterdir()}
        self.assertEqual(before, after)
        self.assertNotIn("html-report", result.stdout)

    def test_html_report_writes_escaped_local_dashboard(self) -> None:
        """Explicit --html-report writes a self-contained dashboard and escapes names."""
        self.add_skill("task<script>")
        self.add_skill("research")
        claude = self.workspace / "claude.log"
        claude.write_text(
            f"{epoch(10)}\tSkill\tresearch\n"
            f"{epoch(11)}\tSkill\tresearch\n",
            encoding="utf-8",
        )
        report = self.workspace / "out" / "audit.html"
        result = self.invoke(
            "--claude-log", str(claude),
            "--expect-executor", "Claude",
            "--expect-executor", "Codex",
            "--html-report", str(report),
            "--format", "json",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(data["observed_calls"], 2)
        self.assertTrue(report.is_file())
        content = report.read_text(encoding="utf-8")
        self.assertIn("<!DOCTYPE html>", content)
        self.assertIn("Skill Audit", content)
        self.assertIn("task&lt;script&gt;", content)
        self.assertNotIn("<script>", content)
        self.assertIn("调用热度", content)
        self.assertIn("跨次审计趋势", content)
        self.assertIn("至少两个", content)
        self.assertNotIn(str(self.workspace), content)
        self.assertNotIn("claude.log", content)

    def test_html_history_enables_trend_and_requires_report_flag(self) -> None:
        """History snapshots feed the trend panel and cannot be used without a write path."""
        self.add_skill("research")
        claude = self.workspace / "claude.log"
        claude.write_text(f"{epoch(10)}\tSkill\tresearch\n", encoding="utf-8")
        prior = self.workspace / "prior.json"
        prior.write_text(
            json.dumps({
                "as_of_utc": "2026-10-12T00:00:00Z",
                "observed_calls": 5,
                "skills": [{"name": "research", "observed_calls": 5}],
            }),
            encoding="utf-8",
        )
        missing_flag = self.invoke(
            "--claude-log", str(claude),
            "--html-history", str(prior),
        )
        self.assertNotEqual(missing_flag.returncode, 0)
        self.assertIn("--html-report", missing_flag.stderr)

        report = self.workspace / "trend.html"
        result = self.invoke(
            "--claude-log", str(claude),
            "--html-report", str(report),
            "--html-history", str(prior),
            "--format", "markdown",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        content = report.read_text(encoding="utf-8")
        self.assertIn('class="line"', content)
        self.assertIn("2026-10-12", content)
        self.assertIn("不等于真实零调用", result.stdout)

    def test_html_history_rejects_invalid_snapshots(self) -> None:
        self.add_skill("research")
        bad = self.workspace / "bad.json"
        bad.write_text('{"observed_calls": 1}', encoding="utf-8")
        report = self.workspace / "fail.html"
        result = self.invoke("--html-report", str(report), "--html-history", str(bad))
        self.assertEqual(result.returncode, 2)
        self.assertIn("历史快照", result.stderr)
        self.assertFalse(report.exists())

    def _write_baseline(self, path: Path, skills: list[tuple[str, int]], *,
                        as_of: str = "2026-10-12T00:00:00Z", window_days: int = 30) -> None:
        payload = {
            "schema_version": 1,
            "as_of_utc": as_of,
            "window_days": window_days,
            "skills": [{"name": name, "observed_calls": calls} for name, calls in skills],
        }
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def test_baseline_diff_highlights_added_removed_and_call_deltas(self) -> None:
        """An explicit baseline must surface inventory and observed-call changes."""
        self.add_skill("research")
        self.add_skill("writer")
        claude = self.workspace / "claude.log"
        claude.write_text(
            f"{epoch(10)}\tSkill\tresearch\n"
            f"{epoch(11)}\tSkill\tresearch\n"
            f"{epoch(11)}\tSkill\twriter\n",
            encoding="utf-8",
        )
        baseline = self.workspace / "baseline.json"
        self._write_baseline(baseline, [
            ("research", 1),
            ("retired-helper", 2),
        ])

        result = self.invoke(
            "--claude-log", str(claude),
            "--baseline", str(baseline),
            "--format", "json",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        diff = data["baseline_diff"]
        self.assertEqual(diff["added_skills"], ["writer"])
        self.assertEqual(diff["removed_skills"], ["retired-helper"])
        self.assertEqual(
            diff["call_deltas"],
            [{"name": "research", "previous": 1, "current": 2, "delta": 1}],
        )
        self.assertEqual(diff["unchanged_skills"], 0)
        self.assertFalse(diff["window_mismatch"])
        self.assertNotIn("safe_to_delete", json.dumps(data))

        markdown = self.invoke("--claude-log", str(claude), "--baseline", str(baseline))
        self.assertEqual(markdown.returncode, 0, markdown.stderr)
        self.assertIn("相对上次基线的变化", markdown.stdout)
        self.assertIn("新增 Skill：writer", markdown.stdout)
        self.assertIn("清单中已不存在：retired-helper", markdown.stdout)
        self.assertIn("research：1 → 2（+1）", markdown.stdout)
        self.assertNotIn(str(self.workspace), markdown.stdout)
        self.assertNotIn("baseline.json", markdown.stdout)

    def test_without_baseline_diff_is_not_claimed(self) -> None:
        """Omitting --baseline must not imply zero drift was verified."""
        self.add_skill("research")
        result = self.invoke("--format", "json")
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertNotIn("baseline_diff", data)
        markdown = self.invoke()
        self.assertEqual(markdown.returncode, 0, markdown.stderr)
        self.assertNotIn("相对上次基线的变化", markdown.stdout)

    def test_missing_or_invalid_baseline_fails_closed(self) -> None:
        self.add_skill("research")
        missing = self.invoke("--baseline", str(self.workspace / "missing-baseline.json"))
        self.assertEqual(missing.returncode, 2)
        self.assertIn("无法读取指定基线快照", missing.stderr)
        self.assertEqual(missing.stdout, "")

        broken = self.workspace / "broken-baseline.json"
        broken.write_text('{"schema_version": 1, "skills": "nope"}\n', encoding="utf-8")
        invalid = self.invoke("--baseline", str(broken), "--format", "json")
        self.assertEqual(invalid.returncode, 2)
        self.assertIn("基线快照", invalid.stderr)
        self.assertEqual(invalid.stdout, "")

    def test_write_baseline_is_opt_in_and_keeps_audit_inputs_untouched(self) -> None:
        """Default runs stay read-only; --write-baseline only creates the asked snapshot."""
        self.add_skill("research")
        claude = self.workspace / "claude.log"
        payload = f"{epoch(10)}\tSkill\tresearch\n".encode()
        claude.write_bytes(payload)
        skill_body = (self.skills_root / "research" / "SKILL.md").read_bytes()
        out = self.workspace / "saved-baseline.json"

        plain = self.invoke("--claude-log", str(claude), "--format", "json")
        self.assertEqual(plain.returncode, 0, plain.stderr)
        self.assertFalse(out.exists())

        written = self.invoke(
            "--claude-log", str(claude),
            "--write-baseline", str(out),
            "--format", "json",
        )
        self.assertEqual(written.returncode, 0, written.stderr)
        self.assertTrue(out.is_file())
        snapshot = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(snapshot["schema_version"], 1)
        self.assertEqual(snapshot["as_of_utc"], AS_OF)
        self.assertEqual(snapshot["window_days"], 30)
        self.assertEqual(snapshot["skills"], [{"name": "research", "observed_calls": 1}])
        self.assertEqual(claude.read_bytes(), payload)
        self.assertEqual((self.skills_root / "research" / "SKILL.md").read_bytes(), skill_body)

    def test_compare_then_write_same_baseline_path(self) -> None:
        """Reading a baseline then rewriting it must use the previous snapshot for diff."""
        self.add_skill("research")
        claude = self.workspace / "claude.log"
        claude.write_text(f"{epoch(10)}\tSkill\tresearch\n", encoding="utf-8")
        baseline = self.workspace / "rolling-baseline.json"
        self._write_baseline(baseline, [("research", 0), ("gone", 1)], window_days=7)

        result = self.invoke(
            "--claude-log", str(claude),
            "--baseline", str(baseline),
            "--write-baseline", str(baseline),
            "--format", "json",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertTrue(data["baseline_diff"]["window_mismatch"])
        self.assertEqual(data["baseline_diff"]["removed_skills"], ["gone"])
        self.assertEqual(
            data["baseline_diff"]["call_deltas"],
            [{"name": "research", "previous": 0, "current": 1, "delta": 1}],
        )
        saved = json.loads(baseline.read_text(encoding="utf-8"))
        self.assertEqual(saved["skills"], [{"name": "research", "observed_calls": 1}])
        self.assertEqual(saved["window_days"], 30)

    def test_identical_baseline_reports_no_material_changes(self) -> None:
        self.add_skill("research")
        claude = self.workspace / "claude.log"
        claude.write_text(f"{epoch(10)}\tSkill\tresearch\n", encoding="utf-8")
        baseline = self.workspace / "same.json"
        self._write_baseline(baseline, [("research", 1)], as_of=AS_OF)
        result = self.invoke(
            "--claude-log", str(claude),
            "--baseline", str(baseline),
            "--format", "json",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        diff = json.loads(result.stdout)["baseline_diff"]
        self.assertEqual(diff["added_skills"], [])
        self.assertEqual(diff["removed_skills"], [])
        self.assertEqual(diff["call_deltas"], [])
        self.assertEqual(diff["unchanged_skills"], 1)
        markdown = self.invoke("--claude-log", str(claude), "--baseline", str(baseline))
        self.assertIn("均无变化", markdown.stdout)

if __name__ == "__main__":
    unittest.main()
