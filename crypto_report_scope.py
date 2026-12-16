"""Offline CryptoTracker paper report scope checks. No provider access."""
import html
import json
from pathlib import Path

MODELS=("anti_chase","balanced_ev","diy_whale","early_breakout","extended_probe","fast_exit","flow_breakout","low_friction","novelty_probe","patient_runner","regime_filtered","runner_hunter","staged_runner","strict_baseline","whale_luna")

def check_crypto_row(row,trade=False):
 if row.get("project","CryptoTracker")!="CryptoTracker" or row.get("asset_class","crypto")!="crypto":
  raise ValueError("Conflicting ledger provenance")
 if trade:
  alphabet="123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
  mint=row.get("token_address") or ""
  if not 32<=len(mint)<=44 or not (row.get("symbol") or "").strip():
   raise ValueError("Missing crypto instrument identity")
  n=0
  for ch in mint:n=n*58+alphabet.index(ch)
  if not n or (n.bit_length()+7)//8+len(mint)-len(mint.lstrip("1"))!=32:
   raise ValueError("Invalid mint encoding")

def crypto_ledger(source,name):
 if name not in {"paper_trades.csv","model_equity.csv","model_decisions.csv"}:
  raise ValueError("Unexpected crypto ledger")
 expected=Path(source).resolve(strict=True)/"CryptoTracker"/"data"/"paper_research"/name
 if expected.resolve(strict=True)!=expected or not expected.is_file():
  raise ValueError("Redirected crypto ledger")
 return expected

def validate_crypto_scope(facts):
 from research_appendix import SPOT_IDS,DESIGNS,REGISTRY_COMMIT,REGISTRY_BLOB
 def audit(value):
  if isinstance(value,dict):
   if any(str(k).casefold() in {"stock","stocks","stocktracker","zpta","etf","equities"} for k in value):
    raise ValueError("Unexpected non-crypto section")
   if value.get("project","CryptoTracker")!="CryptoTracker" or value.get("asset_class","crypto")!="crypto":
    raise ValueError("Unexpected asset or project")
   for item in value.values():audit(item)
  elif isinstance(value,list):
   for item in value:audit(item)
 if facts.get("project")!="CryptoTracker" or facts.get("asset_class")!="crypto" or facts.get("paper_only") is not True:
  raise ValueError("Missing crypto provenance")
 audit(facts)
 sample=facts.get("research_snapshot") or {}
 if sample.get("registry_commit")!=REGISTRY_COMMIT or sample.get("registry_blob")!=REGISTRY_BLOB:
  raise ValueError("Crypto registry identity mismatch")
 if any(row.get("enrolled") is not False or row.get("status")!="Design only"
        for row in sample.get("designs",[])):
  raise ValueError("Unexpected design lifecycle")
 if (sorted(x["model"] for x in facts["models"])!=sorted(MODELS)
     or not facts.get("strategy16")
     or sorted(x["id"] for x in sample.get("spots",[]))!=sorted(SPOT_IDS)
     or sorted((x["id"],x["control"]) for x in sample.get("designs",[]))!=sorted(map(tuple,DESIGNS))):
  raise ValueError("Crypto registry mismatch")

def check_crypto_outputs(facts,body,markdown):
 import re,unicodedata
 validate_crypto_scope(facts)
 for text in (json.dumps(facts,ensure_ascii=False),body,markdown):
  plain=unicodedata.normalize("NFKC",html.unescape(text))
  if any(re.search(r"(?i)(?<![a-z0-9])(?:stocktracker|zpta|wmt|xon|xom|etfs?)(?![a-z0-9])",candidate)
         for candidate in (plain,re.sub(r"<[^>]+>","",plain),re.sub(r"<[^>]+>"," ",plain))):
   raise ValueError("Non-crypto report content")
