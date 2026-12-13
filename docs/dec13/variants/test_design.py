import json
from collections import Counter
from pathlib import Path
import unittest
from design import registry, RF, WL, EB

class Design(unittest.TestCase):
    def setUp(self):
        self.r = json.loads(Path(__file__).with_name('registry.json').read_text())
        self.rows = self.r['arms']

    def test_reproducible(self):
        self.assertEqual(self.r, registry())
        self.assertEqual(len(set(a['id'] for a in self.rows)),39)
        self.assertEqual(Counter(a['control'] for a in self.rows),
                         {RF:14, WL:8, EB:13, 'Strict Baseline':4})

    def test_isolation(self):
        self.assertTrue(self.r['paper_only'])
        self.assertFalse(self.r['execution_enabled'] or self.r['automatic_promotion'])
        self.assertEqual(self.r['checkpoints_closed_positions'],[30,100])
        for a in self.rows:
            self.assertTrue(a['id'].startswith('dec13.'))
            self.assertNotIn('Strategy16',str(a))
            if 'change' in a:
                self.assertEqual(len(a['change']),1)

    def test_weights(self):
        for a in self.rows:
            w = a.get('change',{}).get('weights_pct')
            if w:
                self.assertEqual((len(w),sum(w)),(4,100))
                self.assertGreaterEqual(min(w),0)
                self.assertNotEqual(w,self.r['expected_whale_weights_pct'])

    def test_consensus(self):
        arms = [a for a in self.rows if 'votes' in a]
        self.assertEqual({(a['min_votes'],a['require_risk_on']) for a in arms},
                         {(2,False),(3,False),(2,True),(3,True)})
        for a in arms:
            self.assertEqual(a['votes'],[RF,WL,EB])
