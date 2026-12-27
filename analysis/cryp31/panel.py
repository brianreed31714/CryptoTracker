"""Local dashboard preview with escaped headline text and no external dependencies."""
import json
import hashlib
import re
import unicodedata
from contextlib import closing
from datetime import datetime
from html import escape
from pathlib import Path
import sqlite3

ROOT=Path(__file__).resolve().parent


def article_id(title):
    normalized=" ".join(re.findall(r"\w+",unicodedata.normalize("NFKC",title).casefold()))
    return hashlib.sha256(normalized.encode()).hexdigest()


def useful_indices(rows,pairs):
    # Join by the collector's normalized headline ID. Multiple mentions count once.
    evidence=[p for p in pairs if p["news_window"]["active"] and p["scores"]]
    if not evidence:
        return None
    ids={m["id"] for p in evidence for s in p["scores"] for m in s["news"]["mentions"]
         if m["events"] or m["tone"] in ("positive","negative")}
    return [i for i,(_,title,_) in enumerate(rows) if article_id(title) in ids]


def render():
    now=datetime.now()
    result=json.loads((ROOT/"headlines.json").read_text(encoding="utf8"))
    rows=result["rows"]=[r for r in result["rows"] if 0<=now.timestamp()-r[0]<86400]
    start=datetime.fromtimestamp(now.timestamp()-86400).isoformat()
    with closing(sqlite3.connect((ROOT/"forward.db").as_uri()+"?mode=ro",uri=True)) as db:
        pairs=[json.loads(r[0]) for r in db.execute(
            "select evidence from pairs where t>? and t<=? order by t desc",(start,now.isoformat()))]
    indices=result["useful"]=useful_indices(rows,pairs)
    useful="—" if indices is None else len(indices)
    cache=ROOT/"dashboard.tmp"
    cache.write_text(json.dumps(result),encoding="utf8")
    cache.replace(ROOT/"dashboard.json")
    today=sum(datetime.fromtimestamp(ts).date()==now.date() for ts,_,_ in rows)
    checked=datetime.fromtimestamp(result["last"]).strftime("%H:%M") if result["last"] else "Delayed"
    cards=[("Scanned · 24h",len(rows)),("Useful · 24h",useful),
           ("Active sources",f'{len(result["active"])}/{result["total_sources"]}'),("Last success · PT",checked)]
    template="""<!doctype html><html lang="en"><meta charset="utf-8"><meta http-equiv="refresh" content="300">
    <meta name="viewport" content="width=device-width,initial-scale=1"><title>CryptoTracker · News monitor</title>
    <style>body{background:#081120;color:#eaf4ff;font:16px/1.5 'Segoe UI',sans-serif;max-width:1024px;margin:3em auto;padding:0 4vw}h1{margin:.2em 0 .7em}small,h2{font-size:14px;letter-spacing:.08em;color:#56e1c5}h2{margin:2em 0 .5em}main{display:grid;grid-template-columns:repeat(4,1fr);gap:10px}section{background:#112136;border:1px solid #28435a;padding:1em;border-radius:10px;color:#bbd1e6}strong{display:block;color:white;font-size:1.8em}p,time{color:#a4bdd7}article{padding:.7em 0;border-bottom:1px solid #22374d}time{display:inline-block;min-width:12em;font-size:.88em}b{color:#5ddbcc}@media(max-width:680px){main{grid-template-columns:1fr 1fr}time{display:block}}</style>
    <small>CRYPTOTRACKER &nbsp; / &nbsp; CRYP-31</small><h1>Market intelligence</h1><main>"""
    template+="".join(f"<section>{label}<strong>{v}</strong></section>" for label,v in cards)+"</main>"
    template+="<p>Useful headlines matched a tracked token and identified a catalyst or positive or negative sentiment. Each article counts once. A dash means no paired evidence.</p>"
    template+=f"<p>Published today · {today} &nbsp; | &nbsp; Updated {now:%b %d, %H:%M} Pacific · Five-minute refresh · Paper only</p>"
    template+="<h2>RESPONDING FEEDS</h2>"+escape(" · ".join(result["active"]) or "Unavailable")
    template+="<h2>EMERGING TERMS · 2 HOURS</h2>"+escape(" · ".join(f"{k} ({n})" for k,n in list(result["trends"].items())[:10]) or "No terms above threshold")
    template+="<h2>NEWS PROBE · ROLLING 24 HOURS</h2>"
    if pairs:
        scores=[s["news"] for p in pairs for s in p["scores"]]
        template+=f'{len(pairs)} paired scans · {len(scores)} observations · {sum(bool(s["mentions"]) for s in scores)} matched observations · {sum(bool(s["bonus"]) for s in scores)} boosts'
    else:
        template+="Awaiting the next paired scan"
    template+="<h2>LATEST HEADLINES</h2>"
    for stamp,title,source in rows[:40]:
        template+=f'<article><time>{datetime.fromtimestamp(stamp):%H:%M} · {escape(source)}</time> {escape(title)}</article>'
    tmp=ROOT/'monitor.tmp'
    tmp.write_text(template+"</html>",encoding="utf8")
    tmp.replace(ROOT/'monitor.html')


if __name__=="__main__":
    render()
