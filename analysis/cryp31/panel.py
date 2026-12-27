"""Local dashboard preview with escaped headline text and no external dependencies."""
import json
from contextlib import closing
from datetime import datetime
from html import escape
from pathlib import Path
import sqlite3

ROOT=Path(__file__).resolve().parent


def render():
    now=datetime.now()
    result=json.loads((ROOT/"headlines.json").read_text(encoding="utf8"))
    rows=result["rows"]
    today=sum(datetime.fromtimestamp(ts).date()==now.date() for ts,_,_ in rows)
    checked=datetime.fromtimestamp(result["last"]).strftime("%H:%M") if result["last"] else "Delayed"
    cards=[("Unique Â· 24h",len(rows)),("Today Â· PT",today),
           ("Active sources",f'{len(result["active"])}/{result["total_sources"]}'),("Last success Â· PT",checked)]
    template="""<!doctype html><html lang="en"><meta charset="utf-8"><meta http-equiv="refresh" content="300">
    <meta name="viewport" content="width=device-width,initial-scale=1"><title>CryptoTracker Â· News monitor</title>
    <style>body{background:#081120;color:#eaf4ff;font:16px/1.5 'Segoe UI',sans-serif;max-width:1024px;margin:3em auto;padding:0 4vw}h1{margin:.2em 0 .7em}small,h2{font-size:14px;letter-spacing:.08em;color:#56e1c5}h2{margin:2em 0 .5em}main{display:grid;grid-template-columns:repeat(4,1fr);gap:10px}section{background:#112136;border:1px solid #28435a;padding:1em;border-radius:10px;color:#bbd1e6}strong{display:block;color:white;font-size:1.8em}p,time{color:#a4bdd7}article{padding:.7em 0;border-bottom:1px solid #22374d}time{display:inline-block;min-width:12em;font-size:.88em}b{color:#5ddbcc}@media(max-width:680px){main{grid-template-columns:1fr 1fr}time{display:block}}</style>
    <small>CRYPTOTRACKER &nbsp; / &nbsp; CRYP-31</small><h1>Market intelligence</h1><main>"""
    template+="".join(f"<section>{label}<strong>{v}</strong></section>" for label,v in cards)+"</main>"
    template+=f"<p>Updated {now:%b %d, %H:%M} Pacific Â· Five-minute refresh Â· Paper only</p>"
    template+="<h2>RESPONDING FEEDS</h2>"+escape(" Â· ".join(result["active"]) or "Unavailable")
    template+="<h2>EMERGING TERMS Â· 2 HOURS</h2>"+escape(" Â· ".join(f"{k} ({n})" for k,n in list(result["trends"].items())[:10]) or "No terms above threshold")
    with closing(sqlite3.connect((ROOT/"forward.db").as_uri()+"?mode=ro",uri=True)) as db:
        pairs=[json.loads(r[0]) for r in db.execute("select evidence from pairs order by t desc limit 500")]
    template+="<h2>NEWS PROBE Â· LAST 500 SCANS</h2>"
    if pairs:
        scores=[s["news"] for p in pairs for s in p["scores"]]
        template+=f'{len(pairs)} paired scans Â· {len(scores)} observations Â· {sum(bool(s["mentions"]) for s in scores)} headline matches Â· {sum(bool(s["bonus"]) for s in scores)} boosts'
    else:
        template+="Awaiting the next paired scan"
    template+="<h2>LATEST HEADLINES</h2>"
    for stamp,title,source in rows[:40]:
        template+=f'<article><time>{datetime.fromtimestamp(stamp):%H:%M} Â· {escape(source)}</time> {escape(title)}</article>'
    tmp=ROOT/'monitor.tmp'
    tmp.write_text(template+"</html>",encoding="utf8")
    tmp.replace(ROOT/'monitor.html')


if __name__=="__main__":
    render()
