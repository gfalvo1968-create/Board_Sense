"""TEST HARNESS ONLY. Never import from API routes or use for production quota.

SQLite exercises the proposed receipt lifecycle and race conditions without
touching Supabase or any live ledger. A production implementation must use
its own persistent database transaction and verified original claim.
"""
from contextlib import closing
from datetime import datetime, timezone, timedelta
from hashlib import sha256
import hmac
import json
import re
import secrets
import sqlite3

from routes.correction_policy import CorrectionPlan, matches_correction, plan_correction

RECEIPT_PATTERN = re.compile(r"[A-Za-z0-9_-]{43}")
VISITOR_PATTERN = re.compile(r"[0-9a-f]{32}")
CLAIM_PATTERN = re.compile(r"[A-Za-z0-9_-]{16,128}")


def upload_binding(secret, content):
    if not isinstance(secret, bytes) or len(secret) < 32:
        raise ValueError("A private binding key of at least 32 bytes is required")
    return hmac.new(secret, b"board-correction-v1\0" + content, sha256).hexdigest()


def _utc(now):
    if not isinstance(now, datetime) or now.tzinfo is None:
        raise ValueError("An aware server clock is required")
    return now.astimezone(timezone.utc)


def _valid_visitor(visitor):
    return isinstance(visitor, str) and VISITOR_PATTERN.fullmatch(visitor)


def _digest(receipt):
    return sha256(receipt.encode("ascii")).hexdigest()


class TestCorrectionLedger:
    """Isolated simulation of server-issued single-use correction receipts."""

    def __init__(self, path):
        self.path = path
        with closing(self._connect()) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS original_claims (
                    claim_id TEXT PRIMARY KEY,
                    visitor TEXT NOT NULL,
                    utc_day TEXT NOT NULL,
                    mode TEXT NOT NULL,
                    UNIQUE(visitor, utc_day)
                );
                CREATE TABLE IF NOT EXISTS corrections (
                    receipt_digest TEXT PRIMARY KEY,
                    claim_id TEXT NOT NULL UNIQUE,
                    visitor TEXT NOT NULL,
                    utc_day TEXT NOT NULL,
                    expires_at REAL NOT NULL,
                    retained TEXT NOT NULL,
                    rejected TEXT NOT NULL,
                    view_count INTEGER NOT NULL,
                    consumed_at REAL,
                    UNIQUE(visitor, utc_day),
                    FOREIGN KEY(claim_id) REFERENCES original_claims(claim_id)
                );
            """)

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        db.execute("PRAGMA foreign_keys = ON")
        return db

    def reserve_original(self, *, visitor, now, mode="auto_case"):
        """Simulate one atomic original allowance claim per UTC day."""
        now = _utc(now)
        if not _valid_visitor(visitor) or mode not in ("auto_case", "single_board", "processor"):
            return None
        claim_id = secrets.token_urlsafe(24)
        with closing(self._connect()) as db:
            try:
                db.execute("BEGIN IMMEDIATE")
                db.execute("INSERT INTO original_claims VALUES (?, ?, ?, ?)",
                           (claim_id, visitor, now.date().isoformat(), mode))
                db.commit()
            except sqlite3.IntegrityError:
                db.rollback()
                return None
        return claim_id

    def usage(self, *, visitor, now):
        """Test-only daily count; redemption never increments it."""
        with closing(self._connect()) as db:
            return db.execute("SELECT count(*) FROM original_claims WHERE visitor=? AND utc_day=?",
                              (visitor, _utc(now).date().isoformat())).fetchone()[0]

    def issue(self, *, visitor, claim_id, claim_day, now, identity, view_digests,
              view_modes, already_retried=False):
        """Verify the original simulated reservation in the issue transaction.

        Production must independently enforce this on its persistent ledger.
        """
        now = _utc(now)
        day = now.date().isoformat()
        if (not _valid_visitor(visitor) or not isinstance(claim_id, str)
                or not CLAIM_PATTERN.fullmatch(claim_id) or claim_day != day):
            return None
        plan = plan_correction(identity=identity, view_digests=view_digests,
                               view_modes=view_modes, already_retried=already_retried)
        if plan is None:
            return None
        midnight = datetime.combine(now.date() + timedelta(days=1),
                                    datetime.min.time(), tzinfo=timezone.utc)
        expiry = min(midnight, now + timedelta(minutes=30))
        receipt = secrets.token_urlsafe(32)
        with closing(self._connect()) as db:
            try:
                db.execute("BEGIN IMMEDIATE")
                original = db.execute("""SELECT 1 FROM original_claims
                    WHERE claim_id=? AND visitor=? AND utc_day=? AND mode='auto_case'""",
                    (claim_id, visitor, day)).fetchone()
                if original is None:
                    db.rollback()
                    return None
                db.execute("""INSERT INTO corrections
                    (receipt_digest, claim_id, visitor, utc_day, expires_at,
                     retained, rejected, view_count)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (_digest(receipt), claim_id, visitor, day, expiry.timestamp(),
                     json.dumps(plan.retained), json.dumps(plan.rejected), plan.view_count))
                db.commit()
            except sqlite3.IntegrityError:
                db.rollback()
                return None
        return receipt

    def redeem(self, *, receipt, visitor, now, submitted, item_kind="auto"):
        now = _utc(now)
        if (not _valid_visitor(visitor) or not isinstance(receipt, str)
                or not RECEIPT_PATTERN.fullmatch(receipt) or item_kind != "auto"):
            return False
        token = _digest(receipt)
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("""SELECT retained, rejected, view_count
                FROM corrections WHERE receipt_digest = ? AND visitor = ?
                AND utc_day = ? AND expires_at > ? AND consumed_at IS NULL""",
                (token, visitor, now.date().isoformat(), now.timestamp())).fetchone()
            if row is None:
                db.rollback()
                return False
            plan = CorrectionPlan(tuple(json.loads(row[0])), tuple(json.loads(row[1])), row[2])
            if not matches_correction(plan, submitted):
                db.rollback()
                return False
            changed = db.execute("""UPDATE corrections SET consumed_at = ?
                WHERE receipt_digest = ? AND consumed_at IS NULL
                AND visitor = ? AND utc_day = ? AND expires_at > ?""",
                (now.timestamp(), token, visitor, now.date().isoformat(),
                 now.timestamp())).rowcount
            db.commit()
            return changed == 1
