import json
import unittest
from packet import packet, HERE


class PacketTests(unittest.TestCase):
    def test_exact_inventory(self):
        data = packet()
        self.assertEqual(data, (HERE/"eligibility.json").read_bytes())
        rows = json.loads(data)["arms"]
        arms = json.loads((HERE/"registry.json").read_bytes())["arms"]
        self.assertEqual({a["id"]:a for a in arms}, {k:v["definition"] for k,v in rows.items()})
        self.assertEqual(len({v["definition_sha256"] for v in rows.values()}),39)
        paths = [p for v in rows.values() for p in v["proposed_names_only"]]
        self.assertEqual(len(set(paths)),117)

    def test_no_execution(self):
        data = json.loads(packet())
        self.assertIsNone(data["order_route"])
        self.assertFalse(data["runtime_observed"])
        self.assertEqual(data["release"],"HOLD")
        for row in data["arms"].values():
            self.assertIs(row["enabled"],False)
            self.assertTrue(row["required_evidence"])
