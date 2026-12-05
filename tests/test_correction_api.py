"""HTTP integration with synthetic images and disposable SQLite accounting only."""
from contextlib import ExitStack
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image
import main
from routes import correction_rpc as rpc, free_usage_gate as gate
from support_correction_ledger import TestCorrectionLedger, upload_binding


def photo(color):
    stream = BytesIO()
    Image.new("RGB", (20, 20), color).save(stream, "PNG")
    return ("test.png", stream.getvalue(), "image/png")


class CorrectionApiTests(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        root = Path(self.stack.enter_context(TemporaryDirectory()))
        self.ledger = TestCorrectionLedger(root / "usage.sqlite")
        self.now = datetime.now(timezone.utc)
        self.visitor = "a" * 32
        self.key = b"k" * 32
        self.original = [photo(c) for c in ("red","blue","green","yellow","gray","white")]
        self.corrected = self.original[:4] + [photo("purple"), photo("orange")]
        self.identity = {"status":"NON_BOARD_VIEW_REQUIRES_RETAKE","block_reconciliation":True,
                         "unsupported_views":[{"view":5,"mode":"unknown"},{"view":6,"mode":"unknown"}]}
        self.blocked = {"status":"case_identity_failed","grade":"UNRESOLVED",
                        "same_board_verification":self.identity}
        self.count = 0
        self.redemptions = 0
        self.claims = 0
        self.issues = 0

        def usage(allowed, reason):
            used = self.ledger.usage(visitor=self.visitor, now=self.now)
            return gate.GateDecision(allowed,self.visitor,used,1,1-used,
                                     self.now.date().isoformat(),reason)
        def check(request):
            allowed = self.ledger.usage(visitor=self.visitor, now=self.now) == 0
            return usage(allowed,"free_board_available" if allowed else "daily_free_board_limit_reached")
        def reserve(visitor):
            self.assertEqual(visitor,self.visitor)
            self.claims += 1
            claim = self.ledger.reserve_original(visitor=visitor, now=self.now)
            return usage(bool(claim),"recorded" if claim else "daily_free_board_limit_reached"), claim
        def issue(**kw):
            self.issues += 1
            receipt = self.ledger.issue(now=self.now,claim_day=self.now.date().isoformat(),**kw)
            return {"receipt":receipt,"expires_at":self.now.isoformat()} if receipt else None
        def redeem(**kw):
            result = self.ledger.redeem(now=self.now,**kw)
            if result:
                self.redemptions += 1
            return result
        def analyze(path):
            self.count += 1
            self.assertEqual(self.ledger.usage(visitor=self.visitor,now=self.now),1)
            if self.count > 6:
                self.assertEqual(self.redemptions,1,"correction must be redeemed before recognition")
            mode = "unknown" if Path(path).read_bytes() in [p[1] for p in self.original[4:]] else "board"
            return {"board_type":"Test","object_gate":{"mode":mode}}
        for module,name,value in [
            (main,"IMAGE_DIR",root/"images"),(main,"_is_authorized_tester",lambda r:False),
            (main,"check_free_board_allowance",check),(main,"analyze_board",analyze),
            (main,"load_reference_data",lambda:None),(main,"build_evidence_packet",lambda *a,**k:{}),
            (main,"examine_photo_overlap",lambda p:{}),(main,"reconcile_case",lambda *a,**k:self.blocked),
            (gate,"_visitor_id",lambda r:self.visitor),(gate,"_utc_day",lambda:self.now.date().isoformat()),
            (rpc,"enabled",lambda:True),(rpc,"reserve",reserve),(rpc,"issue",issue),(rpc,"redeem",redeem),
            (rpc,"bind_views",lambda paths:[upload_binding(self.key,p.read_bytes()) for p in paths])]:
            self.stack.enter_context(patch.object(module,name,value))
        self.client = self.stack.enter_context(TestClient(main.app))

    def post(self, photos=None, **data):
        return self.client.post("/analyze-case",
            files=[("files",p) for p in (photos or self.original)], data=data)

    def test_receipt_corrects_once_and_never_issues_again(self):
        initial = self.post()
        self.assertEqual(initial.status_code,200,initial.text)
        p = initial.json()
        self.assertEqual(p["correction"]["status"],"available")
        receipt = p["correction"]["receipt"]
        self.assertEqual(self.count,6)
        self.assertEqual(self.claims,1)
        self.assertEqual(self.issues,1)
        self.assertEqual(self.post(self.corrected).status_code,429)
        self.assertEqual(self.post(self.original,correction_receipt=receipt).status_code,403)
        self.assertEqual(self.post(self.corrected[:-1]+[self.corrected[0]],correction_receipt=receipt).status_code,422)
        self.assertEqual(self.post(self.corrected,item_kind="processor",correction_receipt=receipt).status_code,403)
        self.assertEqual(self.post(self.corrected,operator_same_board_confirmation="true",correction_receipt=receipt).status_code,403)
        self.assertEqual(self.count,6)
        retry = self.post(self.corrected,correction_receipt=receipt)
        self.assertEqual(retry.status_code,200,retry.text)
        self.assertEqual(retry.json()["correction"],{"status":"used"})
        self.assertEqual(retry.json()["free_usage"]["used_today"],1)
        self.assertEqual(retry.json()["combined"]["grade"],"UNRESOLVED")
        self.assertEqual(self.count,12)
        self.assertEqual(self.claims,1)
        self.assertEqual(self.issues,1)
        self.assertEqual(self.redemptions,1)
        self.assertEqual(self.post(self.corrected,correction_receipt=receipt).status_code,403)
        self.assertEqual(self.count,12)
        self.assertEqual(list(main.IMAGE_DIR.iterdir()),[])

    def test_disabled_or_unavailable_receipt_fails_before_analysis(self):
        with patch.object(rpc,"enabled",return_value=False):
            self.assertEqual(self.post(correction_receipt="x"*43).status_code,403)
        with patch.object(rpc,"reserve",side_effect=rpc.CorrectionUnavailable):
            self.assertEqual(self.post().status_code,503)
        self.assertEqual(self.count,0)
        self.assertEqual(self.issues,0)
