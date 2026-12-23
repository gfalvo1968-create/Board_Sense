import tempfile
import unittest
from paid_staging_preflight import check


class PreflightTests(unittest.TestCase):
    def setUp(self):
        self.env = {"BOARD_SENSE_PAID_LIFECYCLE_PILOT":"1", "BOARD_SENSE_PAID_RECOVERY_PILOT":"1",
                    "BOARD_SENSE_PAID_BRIDGE_SECRET":"x"*40}

    def test_board(self):
        self.env.update(BOARD_SENSE_ENV="staging", RAILWAY_ENVIRONMENT_NAME="staging",
                        BOARD_SENSE_PAID_REVIEW="1", BOARD_SENSE_REPORT_RECOVERY_KEY="ab"*32,
                        SCRAPRADAR_PILOT_ORIGIN="https://market.example.org")
        self.assertEqual(check(self.env, "board"), [])
        self.env["RAILWAY_ENVIRONMENT_NAME"] = "production"
        self.assertTrue(check(self.env, "board"))
        self.env["RAILWAY_ENVIRONMENT_NAME"] = "staging"
        self.env["SCRAPRADAR_PILOT_ORIGIN"] = "https://user@market.example.org"
        self.assertTrue(check(self.env, "board"))

    def test_market(self):
        with tempfile.TemporaryDirectory() as directory:
            self.env.update(PAYPAL_ENVIRONMENT="sandbox", SCRAPRADAR_DB_PATH=directory+"/pilot.db")
            self.assertEqual(check(self.env, "market"), [])
            self.env["PAYPAL_ENVIRONMENT"] = "live"
            self.assertTrue(check(self.env, "market"))

    def test_missing(self):
        self.assertTrue(check({}, "board"))
        self.assertTrue(check({}, "market"))
