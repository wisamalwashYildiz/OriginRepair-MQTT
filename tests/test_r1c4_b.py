import unittest
from originrepair.qos_lifecycle import lifecycle, expected_packet_events, validate_trace
from experiments.run_r1c4_b import varint, connect_packet, publish_packet, packet

class LifecycleTests(unittest.TestCase):
    def test_q1_allowed(self):
        x = lifecycle("q1_ack_loss", True)
        self.assertEqual((x.delivery_min,x.delivery_max,x.reconnects), (1,2,1))
    def test_q1_denied(self):
        x = lifecycle("q1_ack_loss", False)
        self.assertEqual((x.delivery_min,x.delivery_max), (0,0))
    def test_q2_modes(self):
        for mode in ("q2_rec_loss","q2_comp_loss"):
            for allowed in (False,True):
                x = lifecycle(mode,allowed)
                self.assertEqual((x.delivery_min,x.delivery_max,x.reconnects), (int(allowed),int(allowed),1))
    def test_negative_rec(self):
        self.assertEqual(lifecycle("q2_rec_loss",False,True).reconnects,1)
        self.assertEqual(lifecycle("q2_comp_loss",False,True).reconnects,0)
    def test_invalid(self):
        with self.assertRaises(ValueError):
            lifecycle("q2_rec_loss",True,True)
    def test_varint(self):
        self.assertEqual(varint(127),b"\x7f")
        self.assertEqual(varint(128),b"\x80\x01")
        self.assertEqual(varint(16384),b"\x80\x80\x01")
    def test_connect(self):
        self.assertEqual(connect_packet("311","c","u","p",True).hex(),"101300044d51545404c00014000163000175000170")
        self.assertEqual(connect_packet("50","c","u","p",True).hex(),"101900044d51545405c20014051100000078000163000175000170")
    def test_publish(self):
        self.assertEqual(publish_packet("311","a",b"x",1,37,True).hex(),"3a06000161002578")
        self.assertEqual(publish_packet("50","a",b"x",2,37,True).hex(),"3c0700016100250078")
        self.assertEqual(packet(0x62,b"\x00\x25").hex(),"62020025")
    def test_trace(self):
        for mode in ("q1_ack_loss","q2_rec_loss","q2_comp_loss"):
            events = [{"event": e} for e in expected_packet_events(mode)]
            self.assertTrue(validate_trace(mode,events))
            self.assertFalse(validate_trace(mode,events[:-1]))
