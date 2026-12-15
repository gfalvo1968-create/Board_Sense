"""Manage a single public analysis attempt; never authorize a report on failure."""
from routes import case_reservation_client as client


class CaseDenied(RuntimeError):
    pass


class CaseLifecycle:
    def __init__(self, request, fingerprint, *, case_id=None, confirmed=False,
                 attempt_limit=3):
        self.request = request
        self.fingerprint = fingerprint
        self.case_id = case_id
        self.confirmed = confirmed
        self.attempt_limit = attempt_limit
        self.active = False

    def __enter__(self):
        if self.case_id is not None:
            if not self.confirmed:
                raise CaseDenied("Explicit confirmation required")
            if not client.confirm(self.request, self.case_id, self.fingerprint):
                raise CaseDenied("Confirmation unavailable")
        else:
            if self.confirmed:
                raise CaseDenied("Confirmation requires an existing case")
            self.case_id = client.reserve(self.request, self.fingerprint,
                                          self.attempt_limit)
            if self.case_id is None:
                raise CaseDenied("Reservation unavailable")
        self.active = True
        return self

    def pause(self):
        if not self.active or self.confirmed:
            raise CaseDenied("Case cannot be paused")
        if not client.transition(self.request, self.case_id, self.fingerprint,
                                 "awaiting_confirmation"):
            raise CaseDenied("Case pause failed")
        self.active = False
        return self.case_id

    def complete(self):
        if not self.active:
            raise CaseDenied("No active reservation")
        if not client.complete(self.request, self.case_id, self.fingerprint):
            raise CaseDenied("Case completion failed")
        self.active = False

    def complete_with_recovery(self, recovery_session, payload):
        """Complete through the verified atomic recovery path or remain active."""
        if not self.active:
            raise CaseDenied("No active reservation")
        report = recovery_session.complete(self.case_id, self.fingerprint, payload)
        self.active = False
        return report

    def __exit__(self, exc_type, exc, traceback):
        if self.active:
            try:
                client.transition(self.request, self.case_id, self.fingerprint,
                                  "rejected")
            except client.ReservationUnavailable:
                # The database expiry is the fallback; never return a report.
                pass
            finally:
                self.active = False
        return False

