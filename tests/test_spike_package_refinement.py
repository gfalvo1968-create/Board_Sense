import unittest
from unittest.mock import patch
import cv2
import numpy as np
from routes.spike_package_refinement import refine, inspect_refinement

class TestRecoveredRefinement(unittest.TestCase):
    def setUp(self):
        self.image=np.full((1000,1000,3),(65,145,65),np.uint8)
        cv2.rectangle(self.image,(302,302),(341,341),(45,45,45),-1)
        self.mask=np.full(self.image.shape[:2],255,np.uint8)
        self.proposals=[[295,295,55,55]]
    def test_localization(self):
        boxes=refine(self.image,self.proposals,self.mask)
        self.assertTrue(boxes)
        self.assertTrue(all(0<=x<x+w<=1000 and 0<=y<y+h<=1000 for x,y,w,h in boxes))
    def test_no_mask_or_proposals(self):
        self.assertEqual(refine(self.image,self.proposals,None),[])
        self.assertEqual(refine(self.image,self.proposals,np.zeros_like(self.mask)),[])
        self.assertEqual(refine(self.image,[],self.mask),[])
        self.assertEqual(refine(self.image,self.proposals,self.mask,limit=0),[])
    def test_inspection_packet_never_claims_components(self):
        components={"ic_like":4,"diagnostics":{"rejected_package_regions":[dict(x=295,y=295,w=55,h=55)]}}
        with patch("routes.spike_package_refinement.cv2.imread",return_value=self.image), patch("routes.spike_package_refinement.board_region_mask",return_value=self.mask):
            result=inspect_refinement("unused",components)
        self.assertEqual(result["status"],"inspection_candidates")
        self.assertTrue(result["inspection_only"])
        self.assertTrue(all(c["confirmed"] is False for c in result["candidates"]))
        self.assertEqual(components["ic_like"],4)
        self.assertNotIn("grade",result)
    def test_outside_board(self):
        self.mask[:,:500]=0
        self.assertEqual(refine(self.image,self.proposals,self.mask),[])

if __name__=="__main__":unittest.main()
