from html import escape
from pathlib import Path

ROOT=Path(__file__).resolve().parent


def render(state):
    cards=[]
    for key,label in [("control","A · Original"),("dynamic","B · Dynamic news"),("helius","C · Helius confirmed")]:
        b=state['books'][key]
        pnl=f'{b["realized"]:+.6f}' if state["pairs"] else "—"
        cards.append(f'<article><h2>{label}</h2><strong>{pnl}</strong> USDC realized'
                     f'<p>{b["buys"]} buys · {b["sells"]} closed · {b["open"]} open</p></article>')
    checks="".join(f'<tr><td>{escape(k.replace("_"," ").capitalize())}</td><td>{v}</td></tr>'
                   for k,v in sorted(state['checks'].items()))
    samples=" · ".join(f"{v} {escape(k)}" for k,v in state["samples"].items())
    page="""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
    <meta http-equiv="refresh" content="300"><title>CryptoTracker · On-chain comparison</title>
    <style>body{background:#081120;color:#eff5ff;font:16px/1.5 'Segoe UI',sans-serif;max-width:1080px;margin:4em auto;padding:0 4vw}
    h1{margin:.2em 0}small,h2{font-size:15px;color:#56e1c5}main{display:grid;grid-template-columns:repeat(3,1fr);gap:1em;margin:2em 0}
    article{background:#122136;border:1px solid #28435a;border-radius:12px;padding:0 1.1em;color:#bfd2e6}
    strong{font-size:1.65em;display:block;color:white;font-variant-numeric:tabular-nums}table{border-collapse:collapse;width:100%}
    td{border-bottom:1px solid #23374e;padding:.45em 0}td+td{text-align:right}p{color:#b9c9dd}
    @media(max-width:750px){main{grid-template-columns:1fr}}</style>
    <small>CRYPTOTRACKER &nbsp; / &nbsp; PAPER ONLY</small><h1>On-chain confirmation</h1>"""
    page+=f'<p>Since {state["start"].replace("T"," ")} Pacific · Updated {state["checked"][:19].replace("T"," ")}</p>'
    page+=f'{state["pairs"]} matched scans · {state["candidates"]} observations · Last scan {state.get("last","Pending")[:19].replace("T"," ")}<main>'+''.join(cards)+'</main>'
    page+='<h2>Holder checks across candidates</h2>'
    page+=f'<table>{checks}</table>' if checks else '<p>Awaiting paired evidence.</p>'
    page+=f'<p>Snapshots · {samples}<br>Study credit allowance reserved or attempted in 24h · {state["attempt_credits_24h"]} / 5,760</p>'
    page+='<p>Only C requires two complete pre-decision holder snapshots. Large-owner balance increases may include transfers. Incomplete samples cannot confirm an entry. Values exclude open marks. B and C share available paper quotes and estimate exit costs.</p></html>'
    temp=ROOT/"comparison.tmp"
    temp.write_text(page,encoding="utf8")
    temp.replace(ROOT/"comparison.html")
