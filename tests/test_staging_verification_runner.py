"""Offline orchestration checks. No live network, Railway CLI, or real secret."""
import contextlib
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import staging_verification_runner as runner
from scripts.verify_staging_report_recovery import Allowance, Response, TransportFailure, report_sha256, verify_six_previews
from test_staging_recovery_harness import make_six_preview_fixture, VISITOR

DAY = "2026-12-16"
PASSPHRASE = "offline-only-passphrase"

class Fake:
    def __init__(self, fail=None):
        self.used, self.limit, self.calls, self.reads = 3, 1, 0, 0
        self.fail = fail
        self.pending_case = "bound-case"
        self.report = make_six_preview_fixture()
        self.body = json.dumps(self.report, separators=(",", ":")).encode()
        self.receipt = None
        self.limits = []

    def preflight(self):
        pass

    def allowance(self):
        return Allowance(VISITOR, DAY, self.used, self.limit, max(0, self.limit-self.used))

    def set_limit(self, limit):
        self.limits.append(limit)
        self.limit = limit
        if self.fail == "raise" and limit == 4:
            raise TransportFailure("simulated partial mutation")
        if self.fail == "restore" and limit == 1:
            raise TransportFailure("simulated restore failure")

    def analyze(self, receipt, case_id=None):
        self.calls += 1
        self.receipt = receipt
        if self.calls == 1:
            return Response(200, {"cache-control": "no-store"}, b"{}"), {
                "mode": "multi_photo_identity_blocked", "allowance_consumed": False}
        assert case_id == self.pending_case
        self.used += 1
        if self.fail == "analysis":
            raise TransportFailure("uncertain write")
        if self.fail == "signal":
            raise KeyboardInterrupt
        return Response(200, {"cache-control": "private, no-store"}, self.body), self.report

    def recover(self, receipt):
        assert self.receipt == receipt
        self.reads += 1
        if self.fail == "read_error":
            raise TransportFailure("uncertain read")
        if self.fail == "deduct":
            self.used += 1
        body = self.body if self.fail != "mismatch" else self.body + b" "
        return Response(200, {"cache-control": "private, no-store"}, body)

class RunnerTests(unittest.TestCase):
    def exercise(self, fail=None, expected_used=3, expected_day=DAY, wrong_preview=False):
        fake = Fake(fail)
        with tempfile.TemporaryDirectory() as directory:
            journal = runner.Journal(Path(directory)/"private", create=True)
            try:
                hashes = tuple(x[1] for x in verify_six_previews(fake.report))
                if wrong_preview:
                    hashes = ("0"*64,)*6
                stream = io.StringIO()
                with contextlib.redirect_stdout(stream), contextlib.redirect_stderr(stream):
                    result = runner.execute(fake, fake, fake, journal, PASSPHRASE,
                                            expected_used, expected_day, hashes)
                self.assertEqual(result, json.loads((journal.folder/"evidence.json").read_text()))
                self.assertNotIn(fake.receipt or "not-generated", (journal.folder/"evidence.json").read_text())
                self.assertNotIn(fake.receipt or "not-generated", stream.getvalue())
                encrypted = journal.folder/"receipt.enc"
                if result["result"] == "pass":
                    self.assertFalse(encrypted.exists())
                else:
                    self.assertTrue(encrypted.exists())
                    self.assertEqual(encrypted.stat().st_mode & 0o777, 0o600)
                    recovered = journal.open_receipt(PASSPHRASE)
                    self.assertNotIn(recovered["receipt"].encode(), encrypted.read_bytes())
                    if fake.receipt:
                        self.assertEqual(recovered["receipt"], fake.receipt)
                    with self.assertRaises(Exception):
                        journal.open_receipt("bad passphrase")
                return fake, result
            finally:
                journal.close()

    def test_complete_two_exact_reads_and_one_deduction(self):
        fake, result = self.exercise()
        self.assertEqual(result["result"], "pass")
        self.assertEqual(fake.limits, [4,1])
        self.assertEqual((fake.calls, fake.reads, fake.used), (2,2,4))
        self.assertEqual(result["original_sha256"], report_sha256(fake.report))
        self.assertEqual(result["original_raw_sha256"], hashlib.sha256(fake.body).hexdigest())
        self.assertEqual(result["recovered_raw_sha256"], [result["original_raw_sha256"]]*2)
        self.assertEqual(len(result["per_recovery_allowance"]), 2)
        for read in result["per_recovery_allowance"]:
            self.assertEqual(read["before"], read["after"])
            self.assertEqual(read["before"]["used_today"], 4)
        self.assertEqual(len(result["original_previews"]), 6)
        self.assertFalse(result["restore_pending"])

    def test_uncertain_quota_mutation_restores(self):
        fake, result = self.exercise("raise")
        self.assertEqual((fake.calls, fake.reads, fake.limit), (0,0,1))
        self.assertFalse(result["restore_pending"])

    def test_uncertain_analysis_never_retried(self):
        fake, result = self.exercise("analysis")
        self.assertEqual((fake.calls, fake.reads, fake.limit, fake.used), (2,0,1,4))
        self.assertEqual(result["result"], "incomplete")

    def test_interrupt_restores(self):
        fake, result = self.exercise("signal")
        self.assertEqual((fake.calls, fake.reads, fake.limit), (2,0,1))
        self.assertEqual(result["test_failure"], "KeyboardInterrupt")

    def test_wrong_original_preview_preserves_digest_and_receipt(self):
        fake, result = self.exercise(wrong_preview=True)
        self.assertEqual((fake.reads, fake.limit), (0,1))
        self.assertEqual(result["original_sha256"], report_sha256(fake.report))

    def test_bad_recovery_body_does_not_pass_or_retry(self):
        fake, result = self.exercise("mismatch")
        self.assertEqual((fake.reads, fake.limit), (1,1))
        self.assertEqual(result["result"], "incomplete")

    def test_uncertain_recovery_no_retry(self):
        fake, result = self.exercise("read_error")
        self.assertEqual(result["recovery_attempts"], 1)
        self.assertEqual((fake.reads, fake.limit), (1,1))

    def test_recovery_deduction_detected(self):
        fake, result = self.exercise("deduct")
        self.assertEqual(result["result"], "incomplete")
        self.assertEqual(fake.limit, 1)

    def test_restore_failure_preserves_pending_journal(self):
        fake, result = self.exercise("restore")
        self.assertTrue(result["restore_pending"])
        self.assertEqual(result["result"], "incomplete")

    def test_wrong_baseline_never_mutates(self):
        fake = Fake()
        with tempfile.TemporaryDirectory() as folder:
            journal = runner.Journal(Path(folder)/"private", create=True)
            try:
                with self.assertRaises(runner.EvidenceMismatch):
                    runner.execute(fake, fake, fake, journal, PASSPHRASE, 2, DAY)
                self.assertEqual(fake.limits, [])
                self.assertEqual(fake.calls, 0)
            finally:
                journal.close()

    def test_interrupted_original_can_resume_without_another_analysis(self):
        fake = Fake()
        with tempfile.TemporaryDirectory() as folder:
            journal = runner.Journal(Path(folder)/"private", create=True)
            try:
                state = runner.execute(fake, fake, fake, journal, PASSPHRASE, 3, DAY, ("0"*64,)*6)
                hashes = tuple(x[1] for x in verify_six_previews(fake.report))
                self.assertEqual((fake.calls, fake.reads, fake.limit), (2,0,1))
                # Re-open from disk like a different process; use original secret and hash.
                state = json.loads((journal.folder/"evidence.json").read_text())
                result = runner.resume_recovery(fake, journal, state, PASSPHRASE, hashes)
                self.assertEqual(result["result"], "pass")
                self.assertEqual((fake.calls, fake.reads, fake.used), (2,2,4))
                self.assertFalse((journal.folder/"receipt.enc").exists())
            finally:
                journal.close()

    def test_resume_refuses_ambiguous_prior_read(self):
        fake = Fake("read_error")
        with tempfile.TemporaryDirectory() as folder:
            journal = runner.Journal(Path(folder)/"private", create=True)
            try:
                hashes = tuple(x[1] for x in verify_six_previews(fake.report))
                state = runner.execute(fake, fake, fake, journal, PASSPHRASE, 3, DAY, hashes)
                with self.assertRaises(runner.EvidenceMismatch):
                    runner.resume_recovery(fake, journal, state, PASSPHRASE, hashes)
                self.assertEqual((fake.calls, fake.reads, fake.limit), (2,1,1))
            finally:
                journal.close()

    def test_normal_quota_success_never_mutates_railway(self):
        fake = Fake()
        fake.used = 0
        quota = runner.NormalLimitQuota(fake)
        with tempfile.TemporaryDirectory() as folder:
            journal = runner.Journal(Path(folder)/"private", create=True)
            try:
                hashes = tuple(x[1] for x in verify_six_previews(fake.report))
                with patch.object(runner.subprocess, "run", side_effect=AssertionError("No Railway CLI allowed")):
                    state = runner.execute(quota, fake, fake, journal, PASSPHRASE, 0, DAY, hashes)
                self.assertEqual(state["result"], "pass")
                self.assertEqual(state["quota_mode"], "read_only_normal_limit")
                self.assertEqual((fake.used, fake.limit, fake.calls, fake.reads), (1,1,2,2))
                self.assertEqual(fake.limits, [])
            finally:
                journal.close()

    def test_normal_quota_failure_and_restore_no_mutation(self):
        fake = Fake("signal")
        fake.used = 0
        quota = runner.NormalLimitQuota(fake)
        with tempfile.TemporaryDirectory() as folder:
            journal = runner.Journal(Path(folder)/"private", create=True)
            try:
                hashes = tuple(x[1] for x in verify_six_previews(fake.report))
                state = runner.execute(quota, fake, fake, journal, PASSPHRASE, 0, DAY, hashes)
                self.assertEqual(state["result"], "incomplete")
                self.assertEqual((fake.used, fake.limit, fake.reads), (1,1,0))
                self.assertEqual(fake.limits, [])
                self.assertFalse(state["restore_pending"])
                self.assertTrue((journal.folder/"receipt.enc").exists())
            finally:
                journal.close()

    def test_normal_quota_refuses_used_case_or_increase(self):
        fake = Fake()
        quota = runner.NormalLimitQuota(fake)
        with self.assertRaises(runner.EvidenceMismatch):
            quota.preflight()
        with self.assertRaises(runner.EvidenceMismatch):
            quota.set_limit(4)
        self.assertEqual(fake.limits, [])

    def test_key_file_permissions_and_symlink(self):
        with tempfile.TemporaryDirectory() as folder:
            key = Path(folder)/"key"
            key.write_text(PASSPHRASE)
            key.chmod(0o600)
            self.assertEqual(runner.read_passphrase_file(key), PASSPHRASE)
            link = Path(folder)/"alias"
            link.symlink_to(key)
            with self.assertRaises(OSError):
                runner.read_passphrase_file(link)
            key.chmod(0o644)
            with self.assertRaises(runner.EvidenceMismatch):
                runner.read_passphrase_file(key)

    def test_cli_rejects_wrong_runtime(self):
        quota = runner.RailwayQuota(Fake())
        with patch.object(quota, "cli", return_value=b'[{"meta":{"commitHash":"wrong"},"status":"SUCCESS"}]'):
            with self.assertRaises(runner.EvidenceMismatch):
                quota.preflight()

    def test_cli_commands_pinned_to_staging(self):
        quota = runner.RailwayQuota(Fake())
        with patch.object(runner.subprocess, "run") as process:
            process.return_value.returncode = 0
            process.return_value.stdout = b"[]"
            quota.cli("deployment", "list", "--json")
            args = process.call_args.args[0]
            self.assertEqual(args[-6:], runner.SCOPE)
            self.assertNotIn("production", args)

if __name__ == "__main__":
    unittest.main()
