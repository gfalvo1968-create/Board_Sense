"""Offline gate/route tests; no real photos, archive, secrets, or external calls."""
import ast
import asyncio
import os
import sys
import unittest
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace, ModuleType
from unittest.mock import Mock, patch
from fastapi.responses import JSONResponse
from starlette.datastructures import Headers
from routes.reference_inspection_gate import rejection_status, staging_enabled
from routes import recovered_library_status as status

ENV = {"BOARD_SENSE_REFERENCE_INSPECTION": "1", "RAILWAY_ENVIRONMENT_NAME": "staging",
       "BOARD_SENSE_ENV": "staging", "BOARD_SENSE_CASE_RESERVATIONS": "1"}
REQ = SimpleNamespace(headers=Headers({}))

class GateTests(unittest.TestCase):
    def test_disabled_by_default(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertFalse(staging_enabled())
            self.assertEqual(rejection_status(REQ), 404)
    def test_production_denied_even_with_flag_and_tester(self):
        with patch.dict(os.environ, {**ENV, "BOARD_SENSE_ENV": "production"}, clear=True), patch("routes.free_usage_gate._is_authorized_tester", return_value=True):
            self.assertEqual(rejection_status(REQ), 404)
    def test_not_staging_denied(self):
        with patch.dict(os.environ, {**ENV, "RAILWAY_ENVIRONMENT_NAME": "production"}, clear=True):
            self.assertEqual(rejection_status(REQ), 404)
    def test_public_denied(self):
        with patch.dict(os.environ, ENV, clear=True), patch("routes.free_usage_gate._is_authorized_tester", return_value=False):
            self.assertEqual(rejection_status(REQ), 403)
    def test_authorized_staging(self):
        with patch.dict(os.environ, ENV, clear=True), patch("routes.free_usage_gate._is_authorized_tester", return_value=True):
            self.assertIsNone(rejection_status(REQ))
    def test_verify_unauthorized_no_archive_read(self):
        with patch.dict(os.environ, ENV, clear=True), patch("routes.free_usage_gate._is_authorized_tester", return_value=False):
            response = status.verify_reference_library(REQ)
            self.assertEqual(response.status_code, 403)
            self.assertIn("no-store", response.headers["cache-control"])
    def test_verify_counts_only_and_cached(self):
        loader = ModuleType("routes.recovered_library_loader")
        loader.read_staging_bucket = Mock(return_value={"verified_count":325, "approved_count":0, "records":["private"]})
        with patch.dict(sys.modules, {loader.__name__:loader}), patch.dict(os.environ, ENV, clear=True), patch("routes.free_usage_gate._is_authorized_tester", return_value=True), patch.object(status,"_last_attempt",None), patch.object(status,"_cached",None):
            a=status.verify_reference_library(REQ)
            b=status.verify_reference_library(REQ)
            self.assertEqual(a.status_code,200)
            self.assertNotIn(b"private", a.body)
            self.assertIn(b'"cached":true', b.body)
            loader.read_staging_bucket.assert_called_once_with(approved_ids=())
    def test_verify_failure_does_not_leak_exception(self):
        loader=ModuleType("routes.recovered_library_loader")
        loader.read_staging_bucket=Mock(side_effect=RuntimeError("private"))
        with patch.dict(sys.modules, {loader.__name__:loader}), patch.dict(os.environ, ENV, clear=True), patch("routes.free_usage_gate._is_authorized_tester", return_value=True), patch.object(status,"_last_attempt",None), patch.object(status,"_cached",None):
            r=status.verify_reference_library(REQ)
            self.assertEqual(r.status_code,503)
            self.assertNotIn(b"private",r.body)

class RouteTests(unittest.TestCase):
    def run_route(self, *, authorized=True, enabled=True, blocked=False, duplicate=False,
                  opt_in=True, kind="auto", failure=False):
        route=next(n for n in ast.parse(Path("main.py").read_text()).body if isinstance(n,ast.AsyncFunctionDef) and n.name=="analyze_board_case_route")
        route.decorator_list=[]; route.args.defaults=[]
        for arg in route.args.args: arg.annotation=None
        @contextmanager
        def validated(*args):
            yield ["a","b"]
        validate=Mock(side_effect=validated)
        analyze=Mock(return_value={"grade":"MEDIUM"})
        combined={"grade":"MEDIUM", "same_board_verification":{"block_reconciliation":blocked}}
        reconcile=Mock(return_value=combined)
        evidence={"status":"inspection_complete","inspection_only":True,"grade_authority":False}
        inspect=Mock(side_effect=RuntimeError("private") if failure else None,return_value=evidence)
        overlap=ModuleType("routes.photo_overlap_diagnostics")
        overlap.exact_duplicate_pairs=Mock(return_value=[[1,2]] if duplicate else [])
        overlap.near_identical_jpeg_pairs=Mock(return_value=[])
        overlap.examine_photo_overlap=Mock(return_value={})
        inspection=ModuleType("routes.recovered_live_inspection");inspection.inspect_case=inspect
        ns=dict(JSONResponse=JSONResponse,validated_board_images=validate,IMAGE_DIR=None,
                _gate_or_block=lambda r:None,_claim_or_block=lambda *a:(None,None),
                _attach_usage=lambda p,u:p,analyze_board=analyze,build_evidence_packet=lambda *a,**k:{},
                reconcile_case=reconcile,_economics_payload=lambda **k:{},compare_paths=lambda **k:{})
        exec(compile(ast.Module(body=[route],type_ignores=[]),"main.py","exec"),ns)
        kwargs={arg.arg:None for arg in route.args.args}
        kwargs.update(request=REQ,files=[SimpleNamespace(filename="a"),SimpleNamespace(filename="b")],
                      item_kind=kind,reference_inspection=opt_in)
        with patch.dict(os.environ,{**ENV,"BOARD_SENSE_REFERENCE_INSPECTION":"1" if enabled else "0"},clear=True), patch("routes.free_usage_gate._is_authorized_tester",return_value=authorized), patch.dict(sys.modules,{overlap.__name__:overlap,inspection.__name__:inspection}):
            result=asyncio.run(ns[route.name](**kwargs))
        return result,inspect,validate,reconcile
    def test_disabled_preflight(self):
        r,i,v,_=self.run_route(enabled=False)
        self.assertEqual(r.status_code,404);i.assert_not_called();v.assert_not_called()
    def test_public_preflight(self):
        r,i,v,_=self.run_route(authorized=False)
        self.assertEqual(r.status_code,403);i.assert_not_called();v.assert_not_called()
    def test_processor_preflight(self):
        r,i,v,_=self.run_route(kind="processor")
        self.assertEqual(r.status_code,422);i.assert_not_called();v.assert_not_called()
    def test_duplicate_no_reference(self):
        r,i,_,_=self.run_route(duplicate=True)
        self.assertEqual(r.status_code,422);i.assert_not_called()
    def test_blocked_no_reference(self):
        r,i,_,_=self.run_route(blocked=True)
        self.assertEqual(r["mode"],"multi_photo_identity_blocked");i.assert_not_called()
        self.assertNotIn("reference_inspection",r)
    def test_accepted_reference_is_advisory_only(self):
        r,i,_,rec=self.run_route()
        i.assert_called_once_with(["a","b"])
        self.assertEqual(r["combined"]["grade"],"MEDIUM")
        self.assertTrue(r["reference_inspection"]["inspection_only"])
        self.assertNotIn("reference_inspection",r["combined"])
        self.assertTrue(all("reference_inspection" not in v for v in rec.call_args.args[0]))
    def test_reference_failure_keeps_grade(self):
        r,_,_,_=self.run_route(failure=True)
        self.assertEqual(r["combined"]["grade"],"MEDIUM")
        self.assertEqual(r["reference_inspection"]["status"],"unavailable")
    def test_regular_case_never_scans(self):
        r,i,_,_=self.run_route(opt_in=False)
        i.assert_not_called();self.assertNotIn("reference_inspection",r)

if __name__=="__main__":
    unittest.main()
