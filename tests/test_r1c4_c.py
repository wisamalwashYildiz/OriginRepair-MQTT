import unittest
from originrepair.retained_lifecycle import RetainedState, Retained
from experiments.run_r1c4_c import retained_config

class RetainedTests(unittest.TestCase):
    def setUp(self):
        self.s=RetainedState()
        self.route=(("B0","edge/t"),("B1","core/t"))
        self.s.apply(self.route,"bad","old",True)
    def test_seed(self):
        self.assertEqual(self.s.get("B1","core/t"),Retained("bad","old"))
    def test_source_restart(self):
        self.s.restart("B0")
        self.assertIsNone(self.s.get("B0","edge/t"))
        self.assertEqual(self.s.get("B1","core/t"),Retained("bad","old"))
    def test_denied_write(self):
        self.s.apply(self.route,"bad","new",False)
        self.assertEqual(self.s.get("B1","core/t"),Retained("bad","old"))
    def test_clear(self):
        self.s.apply(self.route,"good",None,True)
        self.assertEqual(self.s.snapshot(),[])
    def test_denied_clear(self):
        self.s.apply(self.route,"bad",None,False)
        self.assertEqual(len(self.s.snapshot()),2)
    def test_restore(self):
        self.s.apply(self.route,"good","new",True)
        self.assertEqual(self.s.get("B1","core/t"),Retained("good","new"))
    def test_isolation(self):
        self.s.apply((("B1","other"),),"good","extra",True)
        self.s.apply(self.route,"good",None,True)
        self.assertEqual(self.s.get("B1","other"),Retained("good","extra"))
    def test_config(self):
        text='persistence false\ntry_private false\nbridge_protocol_version mqttv311\ntopic a out 0 "" ""\n'
        for version in ("311","50"):
            for check in (False,True):
                out=retained_config(text,version,1,check)
                self.assertIn("try_private true\nbridge_outgoing_retain true\n",out)
                self.assertIn("bridge_protocol_version mqttv"+version,out)
                self.assertIn("topic a out 1",out)
                self.assertIn("check_retain_source "+str(check).lower(),out)
