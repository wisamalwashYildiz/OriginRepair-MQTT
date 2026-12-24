import unittest
import json
from originrepair.mqtt5_features import *
from experiments.run_r1c4_e import summarize, FEATURES

class FeatureTests(unittest.TestCase):
    def test_shared(self):
        self.assertEqual(shared_count(True,2),1)
        self.assertEqual(shared_count(False,2),0)
    def test_shared_invalid(self):
        with self.assertRaises(ValueError):
            shared_count(True,0)
    def test_alias_reachability(self):
        self.assertEqual(multiplicity(True),1)
        self.assertEqual(multiplicity(False),0)
    def test_no_local(self):
        self.assertFalse(no_local(True,True,True))
        self.assertTrue(no_local(True,False,True))
        self.assertFalse(no_local(False,False,True))
    def test_retain_handling(self):
        self.assertTrue(retained_at_subscribe(0,True))
        self.assertTrue(retained_at_subscribe(1,False))
        self.assertFalse(retained_at_subscribe(1,True))
        self.assertFalse(retained_at_subscribe(2,False))
    def test_retain_as_published(self):
        self.assertTrue(live_retain_flag(True,True))
        self.assertFalse(live_retain_flag(True,False))
    def test_expiry(self):
        self.assertEqual(surviving_queue((("short",2,True),("long",60,True),("denied",60,False)),4),("long",))
    def test_session_expiry(self):
        self.assertEqual(surviving_queue((("a",None,True),),5,False),())
    def test_summary(self):
        rows=[{"passed":True,"features":[{"feature":name,"passed":True,"checks":[{"passed":True}]} for name in FEATURES]}]
        result=summarize(rows,"2.1.2")
        self.assertEqual(result["feature_agreements"],8)
        self.assertEqual(result["passed_assertions"],8)
        self.assertEqual(json.loads(json.dumps(result)),result)
