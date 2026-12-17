"""Approval-gated Test 130 orchestration. Run as python -m scripts.staging_verification_runner."""
import argparse
import contextlib
from dataclasses import asdict
import fcntl
import getpass
import hashlib
import json
import os
from pathlib import Path
import secrets
import signal
import subprocess
import stat
import sys
import time
import warnings

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from scripts.staging_single_case_transport import OneCaseAnalysisHTTP
from scripts.verify_staging_report_recovery import (
    CheckFailure, EvidenceMismatch, StagingRecoveryHTTP, report_sha256,
    verify_existing_report, verify_six_previews,
)

PROJECT = "2234d220-b18a-4581-9043-9fd779677cc6"
ENVIRONMENT = "848c24a5-ae95-4dbd-ad1e-63b05172304a"
SERVICE = "d6bd8435-f7df-4364-9d3d-54f603a1b775"
COMMIT = "d4ab82d4c6541d5a7bb79b7f3ce05aae88c1c291"
LIMIT = "BOARD_SENSE_DAILY_FREE_BOARD_LIMIT"
SCOPE = ["--project", PROJECT, "--environment", ENVIRONMENT, "--service", SERVICE]
PHOTO_HASHES = (
    "4cc0a28fc49cbda552aa7d285fbe3a5b4d965d7b2b063ba0d698739ca35db0bb",
    "ebbbeef2dc33eb6e64bf4ef5afcd2ee9358f857274c047dd96be8209760b9ec4",
    "41eeac3f9d4ebc7b2b065e35fd5a086b6e6c560022a3e24016a5700f3c39d432",
    "e79a62a8b60b0af0dede79eddc59a63c7d375926a9e8f918865fbaaad746ac34",
    "7754ac1420d0a17ca1ee6caa672447f61cf6b118ebd8465f352f936e3822d4da",
    "551ee42e0876e81ce4a1036068626408e18591d98123783a2fd07a0e8450c624",
)
PREVIEW_HASHES = (
    "fbbccfd00612243219c79339eb15bc8c271ea053ee928fe63ec44705396afe8b",
    "10cfdb897338caecc0f498fd18beeadbb2eaa188f51c51dc69ad8b9a4ed7fa0a",
    "3abc5fbc9df18f0f44cb1c425b4f6d0febd462c68b534bc001a6221ec7408370",
    "5ca5cf9c21bb31eb8ebea77c6466e824d798fa1cda9ef3bf2f5842fd7007d7d2",
    "c72bbc4be612946613ba6511f6a04c6193829a64c1c9feb718afd55a8d1b5f0a",
    "eecda3f58f2826122ade41dfaa8ad34aa6c9ac9ee7df1f21153c9f2e34d3ff85",
)


def require(condition, message):
    if not condition:
        raise EvidenceMismatch(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def public(snapshot):
    return {k: v for k, v in asdict(snapshot).items() if k != "visitor_id"}


def same(before, after, increment=0, limit=None):
    limit = before.limit if limit is None else limit
    require((after.visitor_id, after.day_utc, after.used_today, after.limit, after.remaining) ==
            (before.visitor_id, before.day_utc, before.used_today + increment, limit,
             max(0, limit - before.used_today - increment)), "Allowance or visitor/day changed unexpectedly")


def verify_inputs(paths):
    require(len(paths) == 6 and tuple(sha(p.read_bytes()) for p in paths) == PHOTO_HASHES,
            "Only the six original Test 130 photos in verified order are allowed")


class Journal:
    """Atomic, fsynced, owner-only checkpoint. Encrypted receipt never in logs or argv."""
    def __init__(self, folder, create=False):
        self.folder = Path(folder).expanduser().absolute()
        if create:
            self.folder.mkdir(mode=0o700, parents=False, exist_ok=False)
        info = self.folder.lstat()
        require(not self.folder.is_symlink() and self.folder.is_dir() and
                info.st_uid == os.getuid() and info.st_mode & 0o077 == 0,
                "Private owner-only journal directory required")
        self.lock = os.open(self.folder / "lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BaseException:
            os.close(self.lock)
            raise

    def close(self):
        os.close(self.lock)

    def write(self, name, data):
        temp = self.folder / (".tmp-" + secrets.token_hex(12))
        fd = os.open(temp, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp, self.folder / name)
            self.sync()
        finally:
            if temp.exists():
                temp.unlink()

    def sync(self):
        dfd = os.open(self.folder, os.O_DIRECTORY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)

    def evidence(self, state):
        self.write("evidence.json", json.dumps(state, sort_keys=True, indent=2).encode())

    def checkpoint(self, receipt, visitor, passphrase):
        salt, nonce = secrets.token_bytes(16), secrets.token_bytes(12)
        key = hashlib.scrypt(passphrase.encode(), salt=salt, n=2**15, r=8, p=1, dklen=32, maxmem=64*1024*1024)
        body = json.dumps({"receipt": receipt, "visitor": visitor}).encode()
        self.write("receipt.enc", salt + nonce + AESGCM(key).encrypt(nonce, body, b"board-sense-staging-v1"))

    def open_receipt(self, passphrase):
        data = (self.folder / "receipt.enc").read_bytes()
        key = hashlib.scrypt(passphrase.encode(), salt=data[:16], n=2**15, r=8, p=1, dklen=32, maxmem=64*1024*1024)
        return json.loads(AESGCM(key).decrypt(data[16:28], data[28:], b"board-sense-staging-v1"))

    def discard_receipt(self):
        (self.folder / "receipt.enc").unlink(missing_ok=True)
        self.sync()


class RailwayQuota:
    """Scoped CLI adapter. No source deploys, quota variable only; fail closed."""
    def __init__(self, http):
        self.http = http

    def cli(self, *parts):
        try:
            result = subprocess.run(["railway", *parts, *SCOPE], capture_output=True,
                                    timeout=90, check=False, stdin=subprocess.DEVNULL)
        except (OSError, subprocess.TimeoutExpired):
            raise CheckFailure("Railway CLI unavailable or timed out") from None
        require(result.returncode == 0, "Scoped Railway CLI command failed")
        return result.stdout

    def latest(self):
        result = json.loads(self.cli("deployment", "list", "--limit", "1", "--json"))
        require(isinstance(result, list) and len(result) == 1, "Unexpected deployment listing")
        row = result[0]
        require(row.get("meta", {}).get("commitHash") == COMMIT, "Unexpected runtime commit; stop")
        return row

    def preflight(self):
        require(self.latest().get("status") == "SUCCESS", "Verified staging commit is not healthy")

    def set_limit(self, limit):
        require(type(limit) is int and limit >= 1, "Invalid limit")
        # On restoration set the safe configured value even if deployment metadata
        # is temporarily unavailable; do not deploy unverified code.
        if limit == 1:
            self.cli("variable", "set", f"{LIMIT}=1", "--skip-deploys")
        previous = self.latest()
        # Never use --from-source: the existing verified build must be reused.
        if limit != 1:
            self.cli("variable", "set", f"{LIMIT}={limit}", "--skip-deploys")
        self.cli("redeploy", "--yes")
        deadline = time.monotonic() + 300
        while time.monotonic() < deadline:
            row = self.latest()
            if row.get("id") != previous.get("id") and row.get("status") == "SUCCESS":
                if self.http.allowance().limit == limit:
                    return
            elif row.get("id") != previous.get("id") and row.get("status") in ("FAILED", "CRASHED", "NEEDS_APPROVAL"):
                raise CheckFailure("Staging redeploy did not succeed")
            time.sleep(5)
        raise CheckFailure("Staging limit read-back not verified")


class NormalLimitQuota:
    """Safest mode: require the existing one-case quota; never mutate Railway."""
    def __init__(self, http):
        self.http = http

    def preflight(self):
        snapshot = self.http.allowance()
        require(snapshot.limit == 1 and snapshot.used_today == 0 and snapshot.remaining == 1,
                "Normal-limit mode requires an unused daily case")

    def set_limit(self, limit):
        require(type(limit) is int and limit == 1, "Normal-limit mode cannot change quota")
        require(self.http.allowance().limit == 1, "Normal staging limit no longer verified")


class ExactReads:
    def __init__(self, http, expected_raw, journal, state):
        self.http, self.expected_raw, self.journal, self.state = http, expected_raw, journal, state

    def allowance(self):
        return self.http.allowance()

    def recover(self, receipt):
        # Count attempts BEFORE network IO, including an ambiguous timeout.
        before = self.http.allowance()
        self.state["recovery_attempts"] += 1
        audit = {"read": self.state["recovery_attempts"], "before": public(before)}
        self.state.setdefault("per_recovery_allowance", []).append(audit)
        self.journal.evidence(self.state)
        try:
            response = self.http.recover(receipt)
            raw = sha(response.body)
            audit["http"] = response.status
            require(response.status == 200 and raw == self.expected_raw
                    and "no-store" in response.headers.get("cache-control", "").lower(),
                    "Recovery HTTP, cache or raw checksum mismatch")
            self.state["recovered_raw_sha256"].append(raw)
            self.journal.evidence(self.state)
        finally:
            after = self.http.allowance()
            audit["after"] = public(after)
            self.journal.evidence(self.state)
            same(before, after)
        return response


def restore(quota, http, journal, state):
    # Persist unresolved restoration if CLI, readback, or host fails.
    # Retrying only the idempotent safe quota restoration is allowed.
    for attempt in range(2):
        try:
            quota.set_limit(1)
            snap = http.allowance()
            require(snap.limit == 1, "Normal limit not verified")
            break
        except Exception:
            if attempt == 1:
                raise
    state["restored"] = public(snap)
    state["restore_pending"] = False
    journal.evidence(state)
    return snap


def execute(quota, http, analysis, journal, passphrase, expected_used, expected_day,
            preview_hashes=PREVIEW_HASHES):
    baseline = http.allowance()
    require((baseline.used_today, baseline.day_utc, baseline.limit) ==
            (expected_used, expected_day, 1), "Expected normal-limit ledger not present")
    quota.preflight()
    receipt = secrets.token_hex(32)
    journal.checkpoint(receipt, baseline.visitor_id, passphrase)
    state = {"scope": "staging", "baseline": public(baseline), "restore_pending": True,
             "quota_mode": "read_only_normal_limit" if isinstance(quota, NormalLimitQuota) else "scoped_mutation",
             "analysis_posts": 0, "recovery_attempts": 0, "recovered_raw_sha256": [],
             "receipt_sha256": sha(bytes.fromhex(receipt)), "result": "incomplete"}
    journal.evidence(state)  # durable before any quota mutation
    completed = False
    failure = None
    try:
        quota.set_limit(expected_used + 1)
        raised = http.allowance()
        same(baseline, raised, limit=expected_used + 1)
        require(raised.remaining == 1, "Exactly one available case required")
        state["analysis_posts"] += 1
        journal.evidence(state)
        response, report = analysis.analyze(receipt)
        if report.get("mode") == "multi_photo_identity_blocked":
            require(analysis.pending_case and report.get("allowance_consumed") is False,
                    "Identity gate is not eligible for bound confirmation")
            same(raised, http.allowance())
            state["analysis_posts"] += 1
            journal.evidence(state)
            response, report = analysis.analyze(receipt, analysis.pending_case)
        require(response.status == 200 and "no-store" in response.headers.get("cache-control", "").lower()
                and report.get("status") == "success" and report.get("mode") == "same_board_multi_photo"
                and report.get("allowance_consumed") is True, "Original completed report not delivered")
        state.update(original_sha256=report_sha256(report), original_raw_sha256=sha(response.body))
        journal.evidence(state)  # independent original before any subsequent request/check
        after = http.allowance()
        same(raised, after, increment=1)
        state["after_analysis"] = public(after)
        journal.evidence(state)
        previews = verify_six_previews(report)
        require(tuple(row[1] for row in previews) == preview_hashes, "Original preview hash mismatch")
        state["original_previews"] = [list(row) for row in previews]
        journal.evidence(state)
        observed = ExactReads(http, state["original_raw_sha256"], journal, state)
        evidence = verify_existing_report(observed, receipt, state["original_sha256"], baseline.visitor_id)
        require(evidence["recoveries"] == 2 and evidence["preview_count"] == 6, "Recovery count mismatch")
        same(after, http.allowance())
        state["recovery_evidence"] = evidence
        journal.evidence(state)
        completed = True
    except BaseException as exc:
        failure = type(exc).__name__
    finally:
        # Normal failure and handled SIGINT/SIGTERM must not interrupt restoration.
        with cleanup_signals():
            try:
                restored = restore(quota, http, journal, state)
                require(restored.visitor_id == baseline.visitor_id and restored.day_utc == baseline.day_utc,
                        "Restoration occurred on a different visitor/day")
                require(restored.used_today in (baseline.used_today, baseline.used_today + 1),
                        "Unexpected ledger increase")
                if completed:
                    same(baseline, restored, increment=1, limit=1)
            except BaseException as exc:
                state["cleanup_failure"] = type(exc).__name__
                completed = False
            state["result"] = "pass" if completed and not failure else "incomplete"
            if failure:
                state["test_failure"] = failure
            journal.evidence(state)
            if state["result"] == "pass":
                journal.discard_receipt()
    return state


def resume_recovery(http, journal, state, passphrase, preview_hashes=PREVIEW_HASHES):
    """Resume only before any recovery attempt, while the original receipt is valid."""
    require(state.get("scope") == "staging" and state.get("result") == "incomplete"
            and state.get("restore_pending") is False and state.get("recovery_attempts") == 0
            and state.get("original_sha256") and state.get("original_raw_sha256"),
            "Recovery resume unsafe or missing independent evidence")
    saved = journal.open_receipt(passphrase)
    require(sha(bytes.fromhex(saved["receipt"])) == state["receipt_sha256"], "Wrong retained receipt")
    before = http.allowance()
    baseline = state["baseline"]
    require((before.visitor_id, before.day_utc, before.used_today, before.limit) ==
            (saved["visitor"], baseline["day_utc"], baseline["used_today"] + 1, 1),
            "Original visitor/day/ledger or normal limit mismatch")

    class ResumeReads(ExactReads):
        def recover(self, receipt):
            response = super().recover(receipt)
            previews = verify_six_previews(response.payload())
            require(tuple(x[1] for x in previews) == preview_hashes, "Preview hash mismatch")
            state["original_previews"] = [list(x) for x in previews]  # exact raw original digest established earlier
            journal.evidence(state)
            return response

    observed = ResumeReads(http, state["original_raw_sha256"], journal, state)
    result = verify_existing_report(observed, saved["receipt"], state["original_sha256"], saved["visitor"])
    same(before, http.allowance())
    require(result["recoveries"] == 2 and result["preview_count"] == 6, "Recovery count mismatch")
    state["recovery_evidence"] = result
    state["result"] = "pass"
    state["resumed_recovery"] = True
    journal.evidence(state)
    journal.discard_receipt()
    return state


@contextlib.contextmanager
def cleanup_signals():
    old = {sig: signal.signal(sig, signal.SIG_IGN) for sig in (signal.SIGINT, signal.SIGTERM)}
    try:
        yield
    finally:
        for sig, handler in old.items():
            signal.signal(sig, handler)


def interrupt(sig, frame):
    raise KeyboardInterrupt


def secret_prompt(prompt):
    # Never allow getpass's echoing fallback.
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        return getpass.getpass(prompt)


def read_passphrase_file(path):
    """Allow a trusted local executor to supply its private key without logging it."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
                and info.st_mode & 0o077 == 0 and 16 <= info.st_size <= 256,
                "Private owner-only key file required")
        value = stream.read(257).decode("utf-8").rstrip("\r\n")
    require(16 <= len(value) <= 256, "Invalid private key file")
    return value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--journal", required=True, type=Path)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--restore-only", action="store_true")
    modes.add_argument("--recover-only", action="store_true")
    parser.add_argument("--approve-one-live-case", action="store_true")
    parser.add_argument("--normal-limit-only", action="store_true",
                        help="Do not change any Railway configuration; use the existing unused daily case")
    parser.add_argument("--private-key-file", type=Path,
                        help="Owner-only persistent key file; never printed or passed as a secret argument")
    parser.add_argument("--expected-used", type=int)
    parser.add_argument("--expected-day")
    parser.add_argument("photos", nargs="*", type=Path)
    args = parser.parse_args()
    if args.restore_only or args.recover_only:
        if args.approve_one_live_case or args.photos:
            parser.error("Restore-only never accepts analysis arguments")
    elif not (args.approve_one_live_case and args.expected_used is not None and args.expected_day and len(args.photos) == 6):
        parser.error("Fresh explicit approval, expected ledger and six verified photos required")
    if args.normal_limit_only and not (args.approve_one_live_case and args.expected_used == 0):
        parser.error("Normal-limit-only requires explicit approval and expected used=0")
    if args.private_key_file and (args.restore_only or not (args.normal_limit_only or args.recover_only)):
        parser.error("Private-key-file mode only allowed for normal-limit or recovery-only operation")
    if not args.restore_only and not args.private_key_file and not sys.stdin.isatty():
        parser.error("Interactive owner approval and encryption passphrase required")
    journal = None
    try:
        if not (args.restore_only or args.recover_only):
            verify_inputs(args.photos)
            analysis = OneCaseAnalysisHTTP(args.photos)
            if args.private_key_file:
                passphrase = read_passphrase_file(args.private_key_file)
            else:
                if input("Type APPROVE ONE STAGING CASE after Jerry authorizes this run: ") != "APPROVE ONE STAGING CASE":
                    raise CheckFailure("Approval declined")
                passphrase = secret_prompt("Private receipt encryption passphrase (retain securely): ")
                require(len(passphrase) >= 16 and passphrase == secret_prompt("Confirm passphrase: "), "Passphrase mismatch or too short")
        journal = Journal(args.journal, create=not (args.restore_only or args.recover_only))
        http = StagingRecoveryHTTP()
        quota = NormalLimitQuota(http) if args.normal_limit_only else RailwayQuota(http)
        if args.restore_only:
            state = json.loads((journal.folder / "evidence.json").read_bytes())
            require(state.get("scope") == "staging" and state.get("restore_pending") is True, "No unresolved staging restoration")
            if state.get("quota_mode") == "read_only_normal_limit":
                quota = NormalLimitQuota(http)
            with cleanup_signals():
                restore(quota, http, journal, state)
            print("Normal staging limit confirmed; no analysis or recovery attempted.")
            return 0
        if args.recover_only:
            state = json.loads((journal.folder / "evidence.json").read_bytes())
            passphrase = read_passphrase_file(args.private_key_file) if args.private_key_file else secret_prompt("Private receipt encryption passphrase: ")
            state = resume_recovery(http, journal, state, passphrase)
            print(json.dumps(state, sort_keys=True))
            return 0
        for sig in (signal.SIGINT, signal.SIGTERM):
            signal.signal(sig, interrupt)
        state = execute(quota, http, analysis, journal, passphrase, args.expected_used, args.expected_day)
        print(json.dumps(state, sort_keys=True))
        return 0 if state["result"] == "pass" else 1
    except BaseException as exc:
        print("Stopped:", type(exc).__name__, "(details suppressed; inspect private journal)", file=sys.stderr)
        return 1
    finally:
        if journal is not None:
            journal.close()


if __name__ == "__main__":
    sys.exit(main())
