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
 if any(set(row)!={"id","control","status","enrolled"}
        or row.get("enrolled") is not False or row.get("status")!="Design only"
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
 # Collection and analysis use two empty strings before rendering.
 if body or markdown:
  check_rendered_roster(facts,body,markdown)


def check_rendered_roster(facts, body, markdown):
 """Check canonical report sections separately from comparative table references."""
 import re
 from collections import Counter
 from research_appendix import study_table
 shadow = "Strategy 16 — Fixed Consensus Shadow"
 expected = Counter((*MODELS, shadow))
 sample = facts["research_snapshot"]
 studies = [row["id"] for row in sample["spots"] + sample["designs"]]
 for rendered, is_html in ((body, True), (markdown, False)):
  if is_html:
   balances = re.findall(
    r"<table><tr><th>Strategy</th>(?:<th>Daily realized%</th><th>Daily\$</th>)?"
    r"<th>Balance\$</th><th>From recorded seed</th></tr>(.*?)</table>", rendered, re.S)
   rows = re.findall(r"<tr><td>([^<]*)</td>", balances[0]) if balances else []
   headings = re.findall(r"<h[23]>([^<]*)</h[23]>", rendered)
   first_cells = re.findall(r"<tr><td>([^<]*)</td>", rendered)
  else:
   balances = re.findall(
    r"^\| Strategy \| (?:Daily % \| Daily USD \| )?Balance USD \| From seed \|\n"
    r"\|[-:|]+\n((?:\|[^\n]*(?:\n|$))+)", rendered, re.M)
   rows = [line.split("|")[1].strip() for line in balances[0].splitlines()] if balances else []
   headings = re.findall(r"^### (.+)$", rendered, re.M)
   first_cells = re.findall(r"^\| ([^|\n]+) \|", rendered, re.M)
  if len(balances) != 1 or Counter(rows) != Counter(MODELS):
   raise ValueError("Missing or duplicate baseline balance row")
  if Counter(h for h in headings if h in expected) != expected:
   raise ValueError("Missing or duplicate strategy section")
  if any(first_cells.count(name) != 1 for name in studies):
   raise ValueError("Missing or duplicate research row")
  if rendered.count(study_table(facts, is_html)) != 1:
   raise ValueError("Research appendix differs from report facts")
