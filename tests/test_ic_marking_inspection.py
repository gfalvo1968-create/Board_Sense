import unittest
from routes.ic_marking_inspection import interpret_markings

class ICMarkingInspectionTests(unittest.TestCase):
    def test_historical_prefix_is_not_confirmation(self):
        result=interpret_markings("SN7400N\n8412")
        self.assertEqual(result["manufacturer_prefix_hints"][0]["possible_manufacturers"],["Texas Instruments"])
        self.assertFalse(result["manufacturer_verified"])
        self.assertFalse(result["exact_part_verified"])
        self.assertTrue(result["inspection_only"])
    def test_date_code_is_ambiguous(self):
        result=interpret_markings("A5\n2145\n2359")
        self.assertEqual(result["possible_year_week_codes"],["2145"])
        self.assertIn("2145",result["possible_device_or_lot_codes"])
        self.assertIn("2359",result["possible_device_or_lot_codes"])
    def test_short_marking_does_not_invent_manufacturer(self):
        self.assertEqual(interpret_markings("A5")["manufacturer_prefix_hints"],[])
    def test_empty_read(self):
        self.assertEqual(interpret_markings("")["status"],"unresolved")
    def test_multiple_candidates_remain_unverified(self):
        result=interpret_markings("LM358\nMC14001")
        self.assertEqual(len(result["manufacturer_prefix_hints"]),2)
        self.assertFalse(result["manufacturer_verified"])

if __name__=="__main__":
    unittest.main()
