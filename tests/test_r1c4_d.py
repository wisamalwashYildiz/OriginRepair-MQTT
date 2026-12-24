import json
import unittest
from originrepair.session_lifecycle import OfflineSession, QueuedMessage
from experiments.run_r1c4_d import session_options, summarize

class SessionTests(unittest.TestCase):
    def test_persistent(self):
        s=OfflineSession(True)
        s.publish("bad","old",True)
        s.publish("good","new",True)
        self.assertEqual(s.resume(),(True,(QueuedMessage("bad","old"),QueuedMessage("good","new"))))
    def test_denied(self):
        s=OfflineSession(True)
        s.publish("bad","denied",False)
        self.assertEqual(s.resume(),(True,()))
    def test_clean(self):
        s=OfflineSession(False)
        s.publish("bad","old",True)
        self.assertEqual(s.resume(),(False,()))
    def test_reset(self):
        s=OfflineSession(True)
        s.publish("good","old",True)
        s.publish("bad","oldbad",True)
        self.assertEqual(s.resume(True),(False,()))
    def test_double_resume(self):
        s=OfflineSession(True)
        s.resume()
        with self.assertRaises(ValueError):
            s.resume()
    def test_online_publish(self):
        s=OfflineSession(True)
        s.resume()
        with self.assertRaises(ValueError):
            s.publish("good","new",True)
    def test_v311_options(self):
        self.assertEqual(session_options("311",True,True),({"clean_session":False},{}))
        self.assertEqual(session_options("311",True,reset=True),({"clean_session":True},{}))
    def test_v50_options(self):
        self.assertEqual(session_options("50",True,True),({},{"clean_start":True,"expiry":120}))
        self.assertEqual(session_options("50",True),({},{"clean_start":False,"expiry":120}))
        self.assertEqual(session_options("50",True,reset=True),({},{"clean_start":True,"expiry":0}))
        self.assertEqual(session_options("50",False),({},{"clean_start":False,"expiry":0}))
    def test_summary(self):
        rows=[{"passed":True,"probes":[{"label":"queue","passed":True,"session_present":True,"messages":[1,2,3]}]}]
        out=summarize(rows,"2.1.2")
        self.assertEqual(out["by_label"]["queue"]["messages"],3)
        self.assertEqual(out["session_present"],1)
        self.assertEqual(json.loads(json.dumps(out)),out)
