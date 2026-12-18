"""Regression coverage for optional scanner-side mark checks, without trader startup."""
from contextlib import ExitStack
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import sys
import tempfile
from types import ModuleType
import unittest
from unittest.mock import patch

import test_cycle_inputs as base
from analysis.cryp13 import coverage_binding


HELPER = b"""_BASE58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
def _positive_usd(value):
    return value > 0
def _solana_key(value):
    return bool(value)
def indicative_price(row, mint):
    return row["price_usd"]
def require_indicative_roster(rows):
    return None
"""

SCANNER = b"""from research.paper_mark_identity import _positive_usd, _solana_key
DEXSCREENER_BASE = "fixture"
MIN_LIQUIDITY = MIN_MARKET_CAP = MAX_MARKET_CAP = MIN_24H_VOLUME = REQUEST_DELAY = 1
MAX_TOKENS_PER_RUN = 50
def get_requested_pair(token):
    return _solana_key(token)
def safe_number(value):
    return float(value)
def passes_filters(pair, metrics):
    return True
"""


def load(name,path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(data)
    module = module_from_spec(spec_from_file_location(name,path))
    exec(compile(data,str(path),"exec",dont_inherit=True),vars(module))
    return module


class MarkBinding(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.path = root/"research"/"paper_mark_identity.py"
        self.helper = load("research.paper_mark_identity",self.path,HELPER)
        package = ModuleType("research")
        package.paper_mark_identity = self.helper
        stack.enter_context(patch.dict(sys.modules,{"research":package,
                            "research.paper_mark_identity":self.helper}))
        self.scanner = load("market_scanner_2",root/"market_scanner_2.py",SCANNER)
        sys.modules["market_scanner_2"] = self.scanner
        self.binding = load("fixture_binding",root/"analysis"/"cryp13"/"coverage_binding.py",
                            Path(coverage_binding.__file__).read_bytes())
        self.initial = self.stamp()

    def stamp(self):
        return self.binding.scanner_binding(self.scanner,{})

    def test_disk_only_change_alters_stamp(self):
        self.path.write_bytes(HELPER+b"\n# new build\n")
        self.assertNotEqual(self.stamp(),self.initial)
        self.path.write_bytes(HELPER)
        self.assertEqual(self.stamp(),self.initial)

    def test_replaced_helper_or_imported_alias_is_rejected(self):
        for obj,name in ((self.scanner,"_positive_usd"),(self.scanner,"_solana_key"),
                         (self.helper,"indicative_price"),(self.helper,"require_indicative_roster"),
                         (self.helper,"_BASE58")):
            with self.subTest(name=name), patch.object(obj,name,None):
                self.assertRaises(ValueError,self.stamp)
        self.assertEqual(self.stamp(),self.initial)

    def test_missing_or_redirected_module_is_rejected(self):
        with patch.dict(sys.modules,{"research.paper_mark_identity":None}):
            self.assertRaises(ValueError,self.stamp)
        with patch.object(self.helper,"__file__",self.scanner.__file__):
            self.assertRaises(ValueError,self.stamp)
        with patch.object(sys.modules["research"],"paper_mark_identity",None):
            self.assertRaises(ValueError,self.stamp)

    def test_current_lab_cannot_silently_mix_with_mark_scanner(self):
        with patch.object(coverage_binding,"scanner_binding",side_effect=AssertionError("mixed source")):
            self.assertRaises(ValueError,coverage_binding.coverage_manifest,"f"*64,base.lab,{})
