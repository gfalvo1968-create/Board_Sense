import ast
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from routes.photo_overlap_diagnostics import examine_photo_overlap

class OverlapSafety(unittest.TestCase):
    def test_six_views_at_most_fifteen_pairs(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = []
            for i in range(7):
                p = Path(tmp) / str(i)
                p.write_bytes(bytes([i]))
                paths.append(p)
            with patch("routes.photo_overlap_diagnostics._features", return_value=None):
                result = examine_photo_overlap(paths)
            self.assertEqual(len(result["pairs"]), 15)
            self.assertFalse(result["independent_physical_identity_verified"])
            self.assertTrue(all(not p["independent_physical_identity_verified"] for p in result["pairs"]))

    def test_duplicate_not_independent_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "photo"
            p.write_bytes(b"same")
            with patch("routes.photo_overlap_diagnostics._features", return_value=None):
                result = examine_photo_overlap([p, p])
            self.assertEqual(result["duplicate_photo_pairs"], [[1, 2]])
            self.assertFalse(result["pairs"][0]["independent_physical_identity_verified"])

    def test_route_diagnostics_do_not_feed_reconciliation(self):
        tree = ast.parse(Path("main.py").read_text())
        route = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "analyze_board_case_route")
        calls = [n for n in ast.walk(route) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)]
        reconcile = next(n for n in calls if n.func.id == "reconcile_case")
        self.assertEqual(ast.unparse(reconcile), "reconcile_case(results, operator_same_board_confirmation=operator_same_board_confirmation)")
        authorized = next(n for n in ast.walk(route) if isinstance(n, ast.If) and ast.unparse(n.test) == "_is_authorized_tester(request)" and any(isinstance(c, ast.Call) and isinstance(c.func, ast.Name) and c.func.id == "examine_photo_overlap" for c in ast.walk(n)))
        self.assertTrue(any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "examine_photo_overlap" for n in ast.walk(authorized)))
        self.assertTrue(any(isinstance(n, ast.With) and any("validated_board_images" in ast.unparse(i.context_expr) for i in n.items) and authorized in list(ast.walk(n)) for n in ast.walk(route)))

    def test_duplicate_return_precedes_claim(self):
        import asyncio
        from contextlib import contextmanager
        from types import SimpleNamespace
        from fastapi.responses import JSONResponse
        import json
        tree = ast.parse(Path("main.py").read_text())
        route = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "analyze_board_case_route")
        route.decorator_list = []
        route.args.defaults = []
        for arg in route.args.args:
            arg.annotation = None
        @contextmanager
        def validated(files, directory):
            yield ["a", "b"]
        from unittest.mock import Mock
        claim = Mock(side_effect=AssertionError("Allowance must not be claimed"))
        ns = dict(_gate_or_block=lambda request: None, validated_board_images=validated,
                  IMAGE_DIR=None, JSONResponse=JSONResponse, _claim_or_block=claim)
        exec(compile(ast.Module(body=[route],type_ignores=[]),"main.py","exec"),ns)
        kwargs = {arg.arg: None for arg in route.args.args}
        kwargs.update(request=object(),files=[object(),object()],item_kind="auto")
        with patch("routes.free_usage_gate._is_authorized_tester",return_value=True), patch("routes.photo_overlap_diagnostics.exact_duplicate_pairs",return_value=[[1,2]]), patch("routes.photo_overlap_diagnostics.near_identical_jpeg_pairs",return_value=[]):
            response = asyncio.run(ns[route.name](**kwargs))
        self.assertEqual(response.status_code,422)
        body = json.loads(response.body)
        self.assertEqual(body["replace_views"],[2])
        self.assertFalse(body["allowance_consumed"])
        claim.assert_not_called()

if __name__ == "__main__":
    unittest.main()
