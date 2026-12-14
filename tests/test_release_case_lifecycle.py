import unittest
from unittest.mock import patch
from routes import case_lifecycle as life


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        self.request = object()
        self.fp = "a" * 64
        p = patch.object(life, "client")
        self.client = p.start()
        self.addCleanup(p.stop)
        self.client.ReservationUnavailable = RuntimeError
        self.client.reserve.return_value = "case"
        self.client.confirm.return_value = True
        self.client.transition.return_value = True
        self.client.complete.return_value = True

    def test_complete(self):
        with life.CaseLifecycle(self.request, self.fp) as case:
            case.complete()
        self.client.reserve.assert_called_once_with(self.request, self.fp, 3)
        self.client.complete.assert_called_once_with(self.request, "case", self.fp)
        self.client.transition.assert_not_called()

    def test_pause(self):
        with life.CaseLifecycle(self.request, self.fp) as case:
            self.assertEqual(case.pause(), "case")
        self.client.transition.assert_called_once_with(self.request, "case", self.fp, "awaiting_confirmation")
        self.client.complete.assert_not_called()

    def test_confirmation(self):
        with life.CaseLifecycle(self.request, self.fp, case_id="case", confirmed=True) as case:
            case.complete()
        self.client.confirm.assert_called_once_with(self.request, "case", self.fp)
        self.client.reserve.assert_not_called()

    def test_confirmation_requires_binding(self):
        for kwargs in ({"confirmed": True}, {"case_id": "case"}):
            with self.assertRaises(life.CaseDenied):
                with life.CaseLifecycle(self.request, self.fp, **kwargs):
                    self.fail("Unexpected analysis")
        self.client.reserve.assert_not_called()
        self.client.confirm.assert_not_called()

    def test_denied_reservation(self):
        self.client.reserve.return_value = None
        with self.assertRaises(life.CaseDenied):
            with life.CaseLifecycle(self.request, self.fp):
                self.fail("Unexpected analysis")
        self.client.complete.assert_not_called()

    def test_denied_confirmation(self):
        self.client.confirm.return_value = False
        with self.assertRaises(life.CaseDenied):
            with life.CaseLifecycle(self.request, self.fp, case_id="case", confirmed=True):
                self.fail("Unexpected analysis")
        self.client.transition.assert_not_called()

    def test_analysis_failure_releases(self):
        with self.assertRaisesRegex(ValueError, "analysis failed"):
            with life.CaseLifecycle(self.request, self.fp):
                raise ValueError("analysis failed")
        self.client.transition.assert_called_once_with(self.request, "case", self.fp, "rejected")
        self.client.complete.assert_not_called()

    def test_completion_denied_releases(self):
        self.client.complete.return_value = False
        with self.assertRaises(life.CaseDenied):
            with life.CaseLifecycle(self.request, self.fp) as case:
                case.complete()
        self.client.transition.assert_called_once_with(self.request, "case", self.fp, "rejected")

    def test_cleanup_outage_preserves_original_error(self):
        self.client.transition.side_effect = RuntimeError("offline")
        with self.assertRaisesRegex(ValueError, "original"):
            with life.CaseLifecycle(self.request, self.fp):
                raise ValueError("original")

    def test_no_second_completion(self):
        with life.CaseLifecycle(self.request, self.fp) as case:
            case.complete()
            with self.assertRaises(life.CaseDenied):
                case.complete()
        self.client.complete.assert_called_once()

    def test_confirmation_cannot_pause_again(self):
        with self.assertRaises(life.CaseDenied):
            with life.CaseLifecycle(self.request, self.fp, case_id="case", confirmed=True) as case:
                case.pause()
        self.client.transition.assert_called_once_with(self.request, "case", self.fp, "rejected")
