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

def shadow_text(facts):
 from datetime import date, datetime, time, timedelta
 from zoneinfo import ZoneInfo
 import math, re
 s = facts.get("strategy16")
 if not isinstance(s, dict) or s.get("id") != "strategy16":
  raise ValueError("Invalid Strategy 16 identity")
 status = s.get("status")
 if status in ("Paper activation could not be verified", "Awaiting the first paper cycle",
               "No recorded paper cycle by cutoff", "Paper activation manifest missing",
               "Paper study data unavailable") and set(s) == {"id", "status"}:
  return status + ". Balance, returns and trade metrics N/A."
 fields = {"id", "status", "as_of_utc", "activation_file_sha256", "opening_as_of_utc",
           "opening_sample_fresh", "realized_balance_usd", "marked_equity_usd",
           "daily_marked_pct", "daily_closes", "completed", "wins", "losses"}
 if set(s) != fields or not re.fullmatch("[0-9a-f]{64}", s["activation_file_sha256"] or ""):
  raise ValueError("Incomplete Strategy 16 evidence")
 end = datetime.combine(date.fromisoformat(facts["date"]), time(16), ZoneInfo("America/Los_Angeles"))
 def fresh(stamp, cutoff):
  dt = datetime.fromisoformat(stamp)
  if dt.utcoffset() != timedelta(0) or dt > cutoff:
   raise ValueError("Invalid Strategy 16 cutoff")
  return cutoff - dt <= timedelta(minutes=10)
 recent = fresh(s["as_of_utc"], end)
 opening = s["opening_as_of_utc"]
 prior = opening is not None and fresh(opening, end - timedelta(days=1))
 suffix = "" if recent else " · last sample more than 10 minutes before cutoff"
 if status not in ("Study halted"+suffix, "Paper study collecting"+suffix) or s["opening_sample_fresh"] is not prior:
  raise ValueError("Invalid Strategy 16 freshness")
 marked, daily, closes = s["marked_equity_usd"], s["daily_marked_pct"], s["daily_closes"]
 for v in [s["realized_balance_usd"]] + [x for x in (marked, daily) if x is not None]:
  if type(v) not in (float, int) or not math.isfinite(v):
   raise ValueError("Invalid Strategy 16 metric")
 if (any(type(s[k]) is not int or s[k] < 0 for k in ("completed", "wins", "losses"))
     or s["wins"] + s["losses"] > s["completed"]
     or (closes is not None and (type(closes) is not int or not 0 <= closes <= s["completed"]))
     or (closes is not None) != (prior and recent)
     or (daily is not None and (closes is None or marked is None))):
  raise ValueError("Unsupported Strategy 16 metrics")
 text = f"{status}. Last sample {s['as_of_utc']}. Realized paper balance ${s['realized_balance_usd']:.4f}."
 if marked is not None:
  text += f" Simulated liquidation equity ${marked:.4f}."
 if daily is not None:
  text += f" Daily marked return {daily:+.3f}%."
 if closes is not None:
  text += f" Daily closes {closes}."
 return (text + f" Study closes {s['completed']}, with {s['wins']} wins and {s['losses']} losses."
         + f" Activation file SHA-256 {s['activation_file_sha256']}.")


def validate_crypto_scope(facts):
 from research_appendix import SPOT_IDS,DESIGNS,REGISTRY_COMMIT,REGISTRY_BLOB
 sections = {"evidence_gaps", "project", "asset_class", "date", "collected_at_utc",
             "models", "periods", "checks", "source_hashes", "distinct_token_entry_groups",
             "paper_only", "strategy16", "research_snapshot", "book_volume", "analysis_notes",
             "compiled_at_utc", "html_sha256", "analysis_status", "analysis_ai_models"}
 if set(facts) - sections:
  raise ValueError("Unexpected report section")
 for period in facts.get("periods", []):
  if set(period["models"]) - set(MODELS):
   raise ValueError("Unexpected comparison model")
  for values in period["models"].values():
   import math
   value = values["return_pct"]
   if value is not None and (type(value) not in (int, float) or not math.isfinite(value)):
    raise ValueError("Invalid comparison return")
   if (type(values["coverage"]) is not int or type(values["expected"]) is not int
       or not 0 <= values["coverage"] <= values["expected"] or values["expected"] < 1):
    raise ValueError("Invalid comparison coverage")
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
 shadow_text(facts)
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


def _baseline(models, is_html):
 import math
 def fmt(value, spec):
  if value is None:
   return "—"
  if type(value) not in (float, int) or not math.isfinite(value):
   raise ValueError("Invalid baseline metric")
  return format(value, spec)
 def pct(value):
  return fmt(value, "+.3f") + ("%" if value is not None else "")
 if any(not {"daily_pct", "balance", "pnl", "seed_pct"} <= row.keys() for row in models):
  raise ValueError("Incomplete baseline facts")
 daily = any(row["daily_pct"] is not None for row in models)
 headers = ["Strategy"]
 if daily:
  headers += ["Daily realized%", "Daily$"] if is_html else ["Daily %", "Daily USD"]
 headers += ["Balance$", "From recorded seed"] if is_html else ["Balance USD", "From seed"]
 rows = []
 for row in models:
  cells = [row["model"]]
  if daily:
   cells += [pct(row["daily_pct"]), fmt(row["pnl"], "+.4f")]
  rows.append(cells + [fmt(row["balance"], ".4f"), pct(row["seed_pct"])])
 returns = {m["model"]: m["daily_pct"] if m["daily_pct"] is not None else -math.inf for m in models}
 rows.sort(key=lambda cells: returns[cells[0]], reverse=True)
 if is_html:
  return ("<table><tr><th>" + "</th><th>".join(headers) + "</th></tr>"
          + "".join("<tr><td>" + "</td><td>".join(row) + "</td></tr>" for row in rows)
          + "</table>")
 return ("| " + " | ".join(headers) + " |\n|---|" + "---:|" * (len(headers)-1) + "\n"
         + "".join("| " + " | ".join(row) + " |\n" for row in rows))


def _check_other_tables(facts, rendered, is_html, appendix):
 """Remove each evidenced table once, then reject stray cells and rows."""
 import re
 remaining = rendered.replace(appendix, "", 1).replace(_baseline(facts["models"], is_html), "", 1)
 periods = facts.get("periods", [])
 for period in periods:
  rows = [(name, f"{v['return_pct']:+.3f}%", f"{v['coverage']}/{v['expected']}")
          for name, v in period["models"].items() if v["return_pct"] is not None]
  if not rows:
   continue
  if is_html:
   table = ("<table><tr><th>Strategy</th><th>Realized change</th><th>Dated observations</th></tr>"
            + "".join("<tr><td>" + "</td><td>".join(row) + "</td></tr>" for row in rows)
            + "</table>")
  else:
   table = ("| Strategy | Realized change | Coverage |\n|---|---:|---:|\n"
            + "".join("| " + " | ".join(row) + " |\n" for row in rows))
  if table not in remaining:
   raise ValueError("Unexpected comparison rows")
  remaining = remaining.replace(table, "", 1)
 weeks = [p for p in periods if p["period"] in ("latest_week", "prior_week", "week_3", "week_4")]
 if is_html and len(weeks) == 4 and any(v["return_pct"] is not None for v in weeks[0]["models"].values()):
  header = ("<table><tr><th>Strategy</th><th>Latest week</th><th>Prior week</th>"
            "<th>Change pp</th><th>Four-week endpoint</th><th>Positive/available weeks</th></tr>")
  before, sep, tail = remaining.partition(header)
  weekly, end, after = tail.partition("</table>")
  import math
  def metric(value, suffix="%"):
   if value is None:
    return "—"
   if not math.isfinite(value):
    raise ValueError("Nonfinite weekly metric")
   return f"{value:+.3f}" + suffix
  if ([p["period"] for p in weeks] != ["latest_week", "prior_week", "week_3", "week_4"]
      or any(set(p["models"]) != set(MODELS) for p in weeks)):
   raise ValueError("Invalid weekly periods")
  expected = []
  for model in sorted(facts["models"], key=lambda m: m["daily_pct"] if m["daily_pct"] is not None else -math.inf, reverse=True):
   name = model["model"]
   values = [p["models"][name]["return_pct"] for p in weeks]
   available = [v for v in values if v is not None]
   delta = None if None in values[:2] else values[0] - values[1]
   endpoint = 100 * (math.prod(1 + v / 100 for v in available) - 1) if len(available) == 4 else None
   cells = [name, metric(values[0]), metric(values[1]), metric(delta, ""), metric(endpoint),
            f"{sum(v > 0 for v in available)}/{len(available)}"]
   expected.append("<tr><td>" + "</td><td>".join(cells) + "</td></tr>")
  if not sep or not end or weekly != "".join(expected):
   raise ValueError("Unexpected weekly rows")
  remaining = before + after
 if re.search(r"(?i)</?(?:table|tr|td|th)\b", remaining) or (not is_html and "|" in remaining):
  raise ValueError("Unexpected report table or row")


def check_rendered_roster(facts, body, markdown):
 """Check canonical report sections separately from comparative table references."""
 import re
 from collections import Counter
 from research_appendix import study_table
 shadow = "Strategy 16 — Fixed Consensus Shadow"
 summary = shadow_text(facts)
 if (body.count(f"<h2>{shadow}</h2><p>{html.escape(summary)}</p>") != 1
     or markdown.count(f"### {shadow}\n\n{summary}\n") != 1):
  raise ValueError("Strategy 16 metrics differ from facts")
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
  if (len(balances) != 1 or Counter(rows) != Counter(MODELS)
      or rendered.count(_baseline(facts["models"], is_html)) != 1):
   raise ValueError("Missing, duplicate or inconsistent baseline balance row")
  if Counter(h for h in headings if h in expected) != expected:
   raise ValueError("Missing or duplicate strategy section")
  if any(first_cells.count(name) != 1 for name in studies):
   raise ValueError("Missing or duplicate research row")
  if rendered.count(study_table(facts, is_html)) != 1:
   raise ValueError("Research appendix differs from report facts")
  _check_other_tables(facts, rendered, is_html, study_table(facts, is_html))
