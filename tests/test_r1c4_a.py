import unittest
from experiments.run_r1c4_a import adapt_config

class ConfigTests(unittest.TestCase):
    def test_bridge_matrix(self):
        raw = 'bridge_protocol_version mqttv311\ntopic plant/# out 0 "" ""\n'
        for version in ("311", "50"):
            for qos in (0, 1, 2):
                with self.subTest(version=version, qos=qos):
                    self.assertEqual(adapt_config(raw, version, qos, 1),
                        f'bridge_protocol_version mqttv{version}\ntopic plant/# out {qos} "" ""\n')

    def test_no_bridge(self):
        self.assertEqual(adapt_config("persistence false\n", "50", 2, 0), "persistence false\n")

    def test_reject_drift(self):
        with self.assertRaises(RuntimeError):
            adapt_config("bridge_protocol_version mqttv311\n", "50", 1, 1)

    def test_reject_bad_qos(self):
        with self.assertRaises(RuntimeError):
            adapt_config("", "50", 3, 0)
