import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from routes.case_retry_policy import PendingCase, confirmation_allowed

class RetryPolicyTests(unittest.TestCase):
    def test_confirmation_boundaries(self):
        now = datetime(2026,12,13,22,tzinfo=timezone.utc)
        case = PendingCase("visitor-a", "photo-set-a", now)
        def allowed(c=case, visitor="visitor-a", fingerprint="photo-set-a", t=now, confirmed=True):
            return confirmation_allowed(c, visitor, fingerprint, t, confirmed)
        self.assertTrue(allowed())
        self.assertTrue(allowed(t=now+timedelta(minutes=14,seconds=59)))
        self.assertFalse(allowed(t=now+timedelta(minutes=15)))
        self.assertFalse(allowed(t=now-timedelta(seconds=1)))
        self.assertFalse(allowed(visitor="visitor-b"))
        self.assertFalse(allowed(fingerprint="photo-set-b"))
        self.assertFalse(allowed(confirmed=False))
        self.assertFalse(allowed(c=replace(case,state="consumed")))
        self.assertFalse(allowed(c=replace(case,state="processing")))
        self.assertFalse(allowed(t=now.replace(tzinfo=None)))
