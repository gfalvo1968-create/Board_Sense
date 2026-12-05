"""Explicit CI-only integration. Synthetic images; real REST and PostgreSQL.

Run only with the disposable loopback PostgREST service. Mock recognition
outcomes and staging configuration, NOT receipt, quota or REST operations.
No external project URL or credentials are accepted.
"""
import base64
from contextlib import ExitStack
from hashlib import sha256
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from urllib import request, error
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from PIL import Image
from unittest.mock import patch
import main
from routes import correction_rpc as rpc, free_usage_gate as gate

TARGET = "http://127.0.0.1:33000"
JWT_SECRET = b"disposable-correction-review-only-32bytes"


def jwt(role):
    def encode(value):
        return base64.urlsafe_b64encode(value).rstrip(b"=")
    data = encode(b'{"alg":"HS256","typ":"JWT"}') + b"." + encode(json.dumps({"role":role}).encode())
    return (data+b"."+encode(hmac.new(JWT_SECRET,data,sha256).digest())).decode()


class PrefixProxy(BaseHTTPRequestHandler):
    """Loopback-only Supabase-style /rest/v1 prefix. No request logging."""
    def log_message(self, *args):
        pass

    def relay(self):
        if not self.path.startswith("/rest/v1/"):
            self.send_error(404)
            return
        body = self.rfile.read(int(self.headers.get("Content-Length", "0"))) if self.command == "POST" else None
        headers = {k:self.headers[k] for k in ("Authorization","Content-Type","apikey") if k in self.headers}
        req = request.Request(TARGET+self.path[len("/rest/v1"):],data=body,headers=headers,method=self.command)
        try:
            res = request.urlopen(req,timeout=6)
        except error.HTTPError as exc:
            res = exc
        with res:
            payload=res.read()
            self.send_response(res.status)
            self.send_header("Content-Type",res.headers.get("Content-Type","application/json"))
            self.send_header("Content-Length",str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
    do_GET = relay
    do_POST = relay


def photo(color):
    out=BytesIO()
    Image.new("RGB",(20,20),color).save(out,"PNG")
    return ("test.png",out.getvalue(),"image/png")


class CorrectionPostgrestIntegration(unittest.TestCase):
    def test_http_route_persistent_receipt(self):
        with ExitStack() as stack:
            root=Path(stack.enter_context(TemporaryDirectory()))
            proxy=ThreadingHTTPServer(("127.0.0.1",0),PrefixProxy)
            thread=Thread(target=proxy.serve_forever,daemon=True)
            thread.start()
            stack.callback(proxy.server_close)
            stack.callback(proxy.shutdown)
            url="http://127.0.0.1:"+str(proxy.server_port)
            visitor="e"*32
            original=[photo(c) for c in ("red","blue","green","yellow","gray","white")]
            corrected=original[:4]+[photo("purple"),photo("orange")]
            identity={"status":"NON_BOARD_VIEW_REQUIRES_RETAKE","block_reconciliation":True,
                      "unsupported_views":[{"view":5,"mode":"unknown"},{"view":6,"mode":"unknown"}]}
            combined={"status":"case_identity_failed","grade":"UNRESOLVED","same_board_verification":identity}
            calls=[]
            def analyze(path):
                self.assertEqual(gate._supabase_get_used(gate._utc_day(),visitor),1)
                calls.append(1)
                mode="unknown" if Path(path).read_bytes() in [f[1] for f in original[4:]] else "board"
                return {"board_type":"Controlled fixture","object_gate":{"mode":mode}}
            # These mocks are confined to this test process. The actual RPC
            # HTTP client, bindings, eligibility, usage check and SQL run.
            for module,name,value in [
                (gate,"SUPABASE_URL",url),(gate,"SUPABASE_SECRET",jwt("service_role")),
                (gate,"DAILY_FREE_BOARD_LIMIT",1),(gate,"_visitor_id",lambda r:visitor),
                (gate,"_is_authorized_tester",lambda r:False),(main,"_is_authorized_tester",lambda r:False),
                (rpc,"enabled",lambda:True),(main,"IMAGE_DIR",root/"images"),
                (main,"load_reference_data",lambda:None),(main,"analyze_board",analyze),
                (main,"build_evidence_packet",lambda *a,**k:{}),
                (main,"examine_photo_overlap",lambda p:{}),(main,"reconcile_case",lambda *a,**k:combined)]:
                stack.enter_context(patch.object(module,name,value))
            stack.enter_context(patch.dict(os.environ,{"RAILWAY_ENVIRONMENT_NAME":"staging",
                "BOARD_SENSE_CORRECTION_REVIEW_ENABLED":"true","BOARD_SENSE_VISITOR_SALT":"s"*32,
                "BOARD_SENSE_CORRECTION_BINDING_KEY":"b"*32}))
            client=stack.enter_context(TestClient(main.app))
            def post(files,**data):
                return client.post("/analyze-case",files=[("files",p) for p in files],data=data)
            self.assertEqual(client.get("/free-usage").json()["free_usage"]["remaining"],1)
            first=post(original)
            self.assertEqual(first.status_code,200,first.status_code)
            offer=first.json().get("correction",{})
            self.assertEqual(offer.get("status"),"available")
            receipt=offer["receipt"]
            self.assertEqual(len(calls),6)
            self.assertEqual(client.get("/free-usage").json()["free_usage"]["remaining"],0)
            self.assertEqual(post(corrected).status_code,429)
            self.assertEqual(post(original,correction_receipt=receipt).status_code,403)
            self.assertEqual(len(calls),6)
            result=post(corrected,correction_receipt=receipt)
            self.assertEqual(result.status_code,200,result.status_code)
            self.assertEqual(result.json()["correction"],{"status":"used"})
            self.assertEqual(result.json()["free_usage"]["reason"],"correction_redeemed")
            self.assertEqual(result.json()["free_usage"]["used_today"],1)
            self.assertEqual(result.json()["combined"]["grade"],"UNRESOLVED")
            self.assertEqual(post(corrected,correction_receipt=receipt).status_code,403)
            self.assertEqual(len(calls),12)
            self.assertEqual(gate._supabase_get_used(gate._utc_day(),visitor),1)
            self.assertEqual(list(main.IMAGE_DIR.iterdir()),[])
            # Exercise the actual REST permission boundary with an anon role.
            forbidden=request.Request(TARGET+"/rpc/redeem_board_correction_receipt",
                data=json.dumps({"p_visitor_hash":visitor,"p_receipt_digest":"f"*64,"p_submitted":[]}).encode(),
                headers={"Content-Type":"application/json","Authorization":"Bearer "+jwt("anon")})
            with self.assertRaises(error.HTTPError) as denied:
                request.urlopen(forbidden,timeout=5)
            self.assertIn(denied.exception.code,(401,403,404))


if __name__=="__main__":
    if os.getenv("CORRECTION_DISPOSABLE_CI")!="yes" or os.getenv("GITHUB_ACTIONS")!="true":
        raise SystemExit("Disposable CI service required")
    unittest.main(verbosity=2)
