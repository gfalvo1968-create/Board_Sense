import unittest
import cv2
import numpy as np
from routes.large_package_inspection import large_package_leads
from routes.ic_marking_inspection import interpret_markings

class LargePackageInspectionTests(unittest.TestCase):
    def test_large_hidden_pin_candidate_and_mask(self):
        image=np.full((600,800,3),(45,105,45),dtype=np.uint8)
        mask=np.full((600,800),255,dtype=np.uint8)
        cv2.rectangle(image,(100,120),(290,310),(35,35,35),-1)
        cv2.rectangle(image,(440,160),(540,260),(45,35,48),-1)
        leads=large_package_leads(image,mask)
        self.assertTrue(any(abs(r['x']-100)<8 and abs(r['w']-191)<12 for r in leads))
        self.assertTrue(any(abs(r['x']-440)<8 for r in leads))
        self.assertTrue(all(r['inspection_only'] and r['confidence'] is None for r in leads))
        mask[:,400:]=0
        self.assertFalse(any(r['x']>400 for r in large_package_leads(image,mask)))
    def test_round_feature_and_blank_surface(self):
        image=np.full((600,800,3),(45,105,45),dtype=np.uint8)
        mask=np.full((600,800),255,dtype=np.uint8)
        self.assertEqual(large_package_leads(image,mask),[])
        cv2.circle(image,(400,300),85,(30,30,30),-1)
        self.assertEqual(large_package_leads(image,mask),[])
    def test_readability_is_not_image_quality_or_verified_identity(self):
        weak=interpret_markings('OF fe / j / 3 BE i')
        self.assertEqual(weak['marking_readability'],'insufficient')
        self.assertEqual(weak['manufacturer_text_candidates'],[])
        good=interpret_markings('AMD\nAM123456')
        self.assertEqual(good['manufacturer_text_candidates'],['AMD'])
        self.assertEqual(good['marking_readability'],'text_candidates')
        self.assertFalse(good['manufacturer_verified'])
        self.assertFalse(good['exact_part_verified'])
