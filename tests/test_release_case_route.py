import ast
import asyncio
import unittest
from pathlib import Path
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import Mock, patch
from fastapi.responses import JSONResponse
from starlette.datastructures import Headers
from routes.case_reservation_client import ReservationUnavailable


class PublicCaseRouteTests(unittest.TestCase):
    def run_case(self, *, blocked=False, multiple=False, duplicate=False, confirmed=False, completion=True, recovery=False, receipt="b"*64, ready=True, write=True):
        tree = ast.parse(Path("main.py").read_text())
        route = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "analyze_board_case_route")
        route.decorator_list = []
        route.args.defaults = []
        for arg in route.args.args:
            arg.annotation = None

        @contextmanager
        def validated(files, directory):
            yield ["a", "b"]

        legacy = Mock(side_effect=AssertionError("Legacy claim not allowed"))
        analyze = Mock(return_value={"valuable_report": True})
        identity = {"status": "MULTIPLE_BOARDS" if multiple else "IDENTITY_UNCERTAIN", "block_reconciliation": blocked}
        ns = dict(validated_board_images=validated, IMAGE_DIR=None,
                  JSONResponse=JSONResponse, _claim_or_block=legacy,
                  analyze_board=analyze, build_evidence_packet=lambda *a, **k: {},
                  reconcile_case=lambda *a, **k: {"same_board_verification": identity},
                  _economics_payload=lambda **k: {}, compare_paths=lambda **k: {})
        exec(compile(ast.Module(body=[route], type_ignores=[]), "main.py", "exec"), ns)
        kwargs = {arg.arg: None for arg in route.args.args}
        kwargs.update(request=SimpleNamespace(headers=Headers({"x-board-sense-recovery-receipt": receipt} if receipt is not None else {})), files=[SimpleNamespace(filename="a"), SimpleNamespace(filename="b")],
                      item_kind="auto", operator_same_board_confirmation=confirmed,
                      case_id="case" if confirmed else None)
        with patch.dict("os.environ", {"BOARD_SENSE_CASE_RESERVATIONS": "1", "BOARD_SENSE_REPORT_RECOVERY": "1" if recovery else "0"}), patch("routes.free_usage_gate._is_authorized_tester", return_value=False), patch("routes.case_binding.case_fingerprint", return_value="a"*64), patch("routes.photo_overlap_diagnostics.exact_duplicate_pairs", return_value=[[1,2]] if duplicate else []), patch("routes.photo_overlap_diagnostics.near_identical_jpeg_pairs", return_value=[]), patch("routes.case_lifecycle.client.reserve", return_value="case") as reserve, patch("routes.case_lifecycle.client.confirm", return_value=True) as confirm, patch("routes.case_lifecycle.client.transition", return_value=True) as transition, patch("routes.case_lifecycle.client.complete", return_value=completion) as complete, patch("routes.case_report_recovery_client.RecoverySession") as session:
            if not ready:
                session.return_value.require_ready.side_effect = ReservationUnavailable("Unavailable")
            if write:
                session.return_value.complete.side_effect = lambda case, fingerprint, payload: {**payload, "allowance_consumed": True}
            else:
                session.return_value.complete.side_effect = ReservationUnavailable("Ambiguous write")
            result = asyncio.run(ns[route.name](**kwargs))
        self.session = session
        legacy.assert_not_called()
        return result, reserve, confirm, transition, complete, analyze

    def test_public_duplicate_before_reservation(self):
        result, reserve, _, _, complete, analyze = self.run_case(duplicate=True)
        self.assertEqual(result.status_code, 422)
        reserve.assert_not_called()
        complete.assert_not_called()
        analyze.assert_not_called()

    def test_pause_withholds_report(self):
        result, reserve, _, transition, complete, _ = self.run_case(blocked=True)
        self.assertEqual(result["views"], [])
        self.assertEqual(result["case_id"], "case")
        self.assertFalse(result["allowance_consumed"])
        reserve.assert_called_once()
        self.assertEqual(transition.call_args.args[-1], "awaiting_confirmation")
        complete.assert_not_called()

    def test_multiple_boards_rejected(self):
        result, _, _, transition, complete, _ = self.run_case(blocked=True, multiple=True)
        self.assertIsNone(result["case_id"])
        self.assertEqual(transition.call_args.args[-1], "rejected")
        complete.assert_not_called()

    def test_confirmation_completes(self):
        result, reserve, confirm, _, complete, _ = self.run_case(confirmed=True)
        reserve.assert_not_called()
        confirm.assert_called_once()
        complete.assert_called_once()
        self.assertTrue(result["allowance_consumed"])

    def test_failed_completion_withholds_report(self):
        result, _, _, transition, complete, _ = self.run_case(completion=False)
        self.assertEqual(result.status_code, 409)
        self.assertNotIn(b"valuable_report", result.body)
        complete.assert_called_once()
        self.assertEqual(transition.call_args.args[-1], "rejected")


    def test_recovery_completion_only(self):
        result, reserve, _, _, complete, analyze = self.run_case(recovery=True)
        self.assertTrue(result["allowance_consumed"])
        self.session.return_value.require_ready.assert_called_once_with()
        self.session.return_value.complete.assert_called_once()
        complete.assert_not_called()
        reserve.assert_called_once()
        self.assertEqual(analyze.call_count, 2)

    def test_recovery_preflight_fail_closed(self):
        for receipt, ready, code in [(None, True, 400), ("invalid", True, 400), ("b"*64, False, 503)]:
            result, reserve, _, _, complete, analyze = self.run_case(recovery=True, receipt=receipt, ready=ready)
            self.assertEqual(result.status_code, code)
            reserve.assert_not_called()
            complete.assert_not_called()
            analyze.assert_not_called()
            self.session.return_value.complete.assert_not_called()

    def test_recovery_noncompleted_cases_never_store(self):
        for multiple in (False, True):
            result, _, _, _, complete, _ = self.run_case(recovery=True, blocked=True, multiple=multiple)
            self.assertFalse(result["allowance_consumed"])
            self.assertEqual(result["views"], [])
            complete.assert_not_called()
            self.session.return_value.complete.assert_not_called()

    def test_recovery_confirmation_uses_atomic_write(self):
        result, reserve, confirm, _, complete, _ = self.run_case(recovery=True, confirmed=True)
        self.assertTrue(result["allowance_consumed"])
        confirm.assert_called_once()
        reserve.assert_not_called()
        complete.assert_not_called()
        self.session.return_value.complete.assert_called_once()

    def test_recovery_ambiguous_write_withholds_report(self):
        result, _, _, transition, complete, _ = self.run_case(recovery=True, write=False)
        self.assertEqual(result.status_code, 503)
        self.assertNotIn(b"valuable_report", result.body)
        complete.assert_not_called()
        self.session.return_value.complete.assert_called_once()
        self.assertEqual(transition.call_args.args[-1], "rejected")
