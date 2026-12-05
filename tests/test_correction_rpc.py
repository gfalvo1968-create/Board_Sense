from datetime import datetime, timezone, timedelta
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import os
import unittest
from unittest.mock import patch

from routes import correction_rpc as rpc


class CorrectionRpcTests(unittest.TestCase):
    def test_explicit_isolation_required_and_production_never_enabled(self):
        isolated = "https://aaaaaaaaaaaaaaaaaaaa.supabase.co"
        flags = {"BOARD_SENSE_CORRECTION_REVIEW_ENABLED": "true",
                 "RAILWAY_ENVIRONMENT_NAME": "staging", "BOARD_SENSE_ENV": "staging",
                 "BOARD_SENSE_CORRECTION_ISOLATED_URL": isolated, "SUPABASE_URL": isolated,
                 "BOARD_SENSE_VISITOR_SALT": "x" * 32,
                 "BOARD_SENSE_CORRECTION_BINDING_KEY": "y" * 32}
        with patch.dict(os.environ, flags, clear=True), \
             patch.object(rpc.gate, "SUPABASE_URL", isolated), \
             patch.object(rpc.gate, "DAILY_FREE_BOARD_LIMIT", 1), \
             patch.object(rpc.gate, "_supabase_ready", return_value=True):
            self.assertTrue(rpc.enabled())
            with TemporaryDirectory() as tmp:
                p = Path(tmp) / "a"
                p.write_bytes(b"synthetic")
                self.assertEqual(rpc.bind_views([p,p])[0], rpc.bind_views([p,p])[1])
            for key, value in (("BOARD_SENSE_ENV","production"),
                               ("RAILWAY_ENVIRONMENT_NAME","production"),
                               ("BOARD_SENSE_CORRECTION_ISOLATED_URL",rpc._PRODUCTION_URL),
                               ("SUPABASE_URL",rpc._PRODUCTION_URL),
                               ("BOARD_SENSE_CORRECTION_REVIEW_ENABLED","false"),
                               ("BOARD_SENSE_CORRECTION_BINDING_KEY","short")):
                with patch.dict(os.environ, {key:value}):
                    self.assertFalse(rpc.enabled())
                    with self.assertRaises(rpc.CorrectionUnavailable):
                        rpc._rpc("redeem_board_correction_receipt", {})

    def test_reserve_strict_and_denied_has_no_claim(self):
        visitor = "a"*32
        for allowed in (True, False):
            with patch.object(rpc, "_rpc", return_value=[{"allowed":allowed,"used_today":1,"claim_day":"2026-12-04"}]):
                usage, claim = rpc.reserve(visitor)
                self.assertIs(usage.allowed, allowed)
                self.assertEqual(usage.used_today, 1)
                self.assertEqual(bool(claim), allowed)
        for bad in ([], {}, [{"allowed":"false","used_today":1,"claim_day":"2026-12-04"}],
                    [{"allowed":True,"used_today":True,"claim_day":"2026-12-04"}]):
            with patch.object(rpc, "_rpc", return_value=bad):
                with self.assertRaises(rpc.CorrectionUnavailable):
                    rpc.reserve(visitor)

    def test_issue_and_redeem_send_digest_not_receipt(self):
        views = [format(i, "064x") for i in range(1,7)]
        identity = {"status":"NON_BOARD_VIEW_REQUIRES_RETAKE","block_reconciliation":True,
                    "unsupported_views":[{"view":5,"mode":"unknown"},{"view":6,"mode":"unknown"}]}
        args = dict(claim_id="server-claim", visitor="a"*32, identity=identity,
                    view_digests=views, view_modes=["board"]*4+["unknown"]*2)
        expiry = (datetime.now(timezone.utc)+timedelta(minutes=1)).isoformat()
        with patch.object(rpc, "_rpc", return_value=expiry) as call:
            result = rpc.issue(**args)
            receipt = result["receipt"]
            self.assertEqual(call.call_args.args[1]["p_receipt_digest"], sha256(receipt.encode()).hexdigest())
            self.assertNotIn(receipt, repr(call.call_args))
            call.reset_mock()
            self.assertIsNone(rpc.issue(**args, already_retried=True))
            call.assert_not_called()
        with patch.object(rpc, "_rpc", return_value=True) as call:
            self.assertTrue(rpc.redeem(visitor="a"*32,receipt=receipt,submitted=views))
            self.assertNotIn(receipt, repr(call.call_args))
        with patch.object(rpc, "_rpc", return_value="true"):
            with self.assertRaises(rpc.CorrectionUnavailable):
                rpc.redeem(visitor="a"*32,receipt=receipt,submitted=views)

    def test_all_quota_routes_fail_closed_on_invalid_review_configuration(self):
        gate = rpc.gate
        isolated = "https://aaaaaaaaaaaaaaaaaaaa.supabase.co"
        flags = {"BOARD_SENSE_CORRECTION_REVIEW_ENABLED": "true",
                 "RAILWAY_ENVIRONMENT_NAME": "staging", "BOARD_SENSE_ENV": "staging",
                 "BOARD_SENSE_CORRECTION_ISOLATED_URL": isolated,
                 "SUPABASE_URL": rpc._PRODUCTION_URL,
                 "BOARD_SENSE_VISITOR_SALT": "x"*32,
                 "BOARD_SENSE_CORRECTION_BINDING_KEY": "y"*32}
        with patch.dict(os.environ, flags, clear=True), \
             patch.object(gate,"SUPABASE_URL",rpc._PRODUCTION_URL), \
             patch.object(gate,"DAILY_FREE_BOARD_LIMIT",1), \
             patch.object(gate,"_supabase_ready",return_value=True), \
             patch.object(gate,"_is_authorized_tester",return_value=False), \
             patch.object(gate,"_visitor_id",return_value="a"*32), \
             patch.object(gate,"_supabase_get_used") as read, \
             patch.object(gate,"_supabase_claim") as claim, \
             patch.object(gate,"_local_check") as local_read, \
             patch.object(gate,"_local_claim") as local_claim:
            self.assertFalse(rpc.enabled())
            self.assertEqual(gate.check_free_board_allowance(None).reason,"usage_backend_unavailable")
            self.assertEqual(gate.record_free_board_use(None,"single_board").reason,"usage_backend_unavailable")
            for mocked in (read,claim,local_read,local_claim):
                mocked.assert_not_called()
            with patch.dict(os.environ,{"SUPABASE_URL":isolated}), \
                 patch.object(gate,"SUPABASE_URL",isolated):
                self.assertTrue(rpc.enabled())
                read.side_effect=TimeoutError
                claim.side_effect=TimeoutError
                self.assertEqual(gate.check_free_board_allowance(None).reason,"usage_backend_unavailable")
                self.assertEqual(gate.record_free_board_use(None,"multi_photo_one_board").reason,"usage_backend_unavailable")
                local_read.assert_not_called()
                local_claim.assert_not_called()
