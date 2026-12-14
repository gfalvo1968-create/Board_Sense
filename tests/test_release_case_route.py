import ast
import asyncio
import unittest
from pathlib import Path
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import Mock, patch
from fastapi.responses import JSONResponse


class PublicCaseRouteTests(unittest.TestCase):
    def run_case(self, *, blocked=False, multiple=False, duplicate=False, confirmed=False, completion=True):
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
        kwargs.update(request=object(), files=[SimpleNamespace(filename="a"), SimpleNamespace(filename="b")],
                      item_kind="auto", operator_same_board_confirmation=confirmed,
                      case_id="case" if confirmed else None)
        with patch.dict("os.environ", {"BOARD_SENSE_CASE_RESERVATIONS": "1"}), patch("routes.free_usage_gate._is_authorized_tester", return_value=False), patch("routes.case_binding.case_fingerprint", return_value="a"*64), patch("routes.photo_overlap_diagnostics.exact_duplicate_pairs", return_value=[[1,2]] if duplicate else []), patch("routes.photo_overlap_diagnostics.near_identical_jpeg_pairs", return_value=[]), patch("routes.case_lifecycle.client.reserve", return_value="case") as reserve, patch("routes.case_lifecycle.client.confirm", return_value=True) as confirm, patch("routes.case_lifecycle.client.transition", return_value=True) as transition, patch("routes.case_lifecycle.client.complete", return_value=completion) as complete:
            result = asyncio.run(ns[route.name](**kwargs))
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
