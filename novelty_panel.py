"""Read-only CRYP-30 views. Never import or wake the trader or simulation."""
from contextlib import closing
from datetime import datetime, timedelta
from html import escape
import json
import math
from pathlib import Path
import sqlite3

LEDGER = (Path.home() / "Documents/Codex/2026-12-15" /
          "codex-stocktracker-execution-needs-to-accelerate/cryp30/forward.db")
VERSION = "ecde808b57bb690d04cb757c6132dfcc81a1fe9002b77ae43de3a7266a3f0f75"


def snapshot(end, daily=False, ledger=LEDGER):
    start = end - timedelta(days=1) if daily else end.replace(hour=0, minute=0, second=0, microsecond=0)
    try:
        with closing(sqlite3.connect(ledger.resolve().as_uri()+"?mode=ro", uri=True, timeout=.25)) as db:
            initial, version = db.execute("SELECT start,version FROM config").fetchone()
            if version != VERSION:
                return {"status":"Study version changed"}
            records = db.execute("SELECT t,evidence FROM pairs WHERE t>=? AND t<? ORDER BY t",
                                 (start.isoformat(),end.isoformat())).fetchall()
        pairs = []
        for t, raw in records:
            p = json.loads(raw)
            stamp = datetime.fromisoformat(t)
            seen = datetime.fromisoformat(p["observed"])
            if seen < stamp or p["control"]["timestamp"] != t:
                raise ValueError("Invalid pair")
            if seen <= end:
                pairs.append((stamp,p))
        if not pairs:
            return {"status":"Awaiting paired scans"}
        stamp, last = pairs[-1]
        flags = []
        if end - stamp > timedelta(minutes=30):
            flags.append("Delayed")
        if datetime.fromisoformat(initial) > start:
            flags.append("Partial day")
        if any(not p["scores"] or p["capped"] or p["interval_seconds"] > 1800 for _,p in pairs):
            flags.append("Limited coverage")
        rows = []
        for label,key in [("Control","control"),("Dynamic","dynamic"),("Matched static","matched")]:
            if key == "control":
                events = [e for _,p in pairs for e in p["control_trades"]]
                held = bool(last["control"]["open_symbol"])
            else:
                views = [p if key == "dynamic" else p["matched"] for _,p in pairs]
                events = [e for v in views for e in v["events"]]
                held = bool(views[-1]["book"].get("position"))
            closes = [e for e in events if e["action"] == "SELL"]
            pnl = sum(float(e["realized_pnl_usd"]) for e in closes)
            if not math.isfinite(pnl):
                raise ValueError("Invalid P&L")
            rows.append(dict(name=label, buys=sum(e["action"]=="BUY" for e in events),
                             closes=len(closes), held=int(held), pnl=pnl,
                             gaps=sum(e.get("reason")=="no_matching_quote" for e in events)))
        return dict(status=" · ".join(flags), time=stamp.strftime("%H:%M"), cycles=len(pairs),
                    rows=rows, hits=sum(bool(s["hits"]) for _,p in pairs for s in p["scores"]))
    except Exception:
        return {"status":"Comparison unavailable"}


def strip(data):
    if "rows" not in data:
        return '<div style="color:#ffcd76">Novelty · '+escape(data["status"])+'</div>'
    cells = []
    for r in data["rows"][:2]:
        color = "#56e1c5" if r["name"]=="Dynamic" else "#9ed1ff"
        cells.append(f'<span><b style="color:{color}">{r["name"]}</b> &nbsp;'
                     f'{r["buys"]} buys · {r["closes"]} closed · {r["held"]} open · '
                     f'<b>{r["pnl"]:+.4f}</b></span>')
    return ('<div style="display:flex;align-items:center;flex-wrap:wrap;justify-content:space-between;'
            'gap:.3em 1em;font-size:.85em;padding:.32em .5em;background:#112337;flex:none">'
            '<b>Novelty · Today · Realized USDC</b>'+''.join(cells)+
            f'<span style="color:#ffcd76">{escape(data["status"])}</span>'
            f'<span>{data["cycles"]} scans · {data["hits"]} hits · {data["time"]} PT</span></div>')


def eod(day):
    return snapshot(datetime.fromisoformat(day+"T16:00:00"), daily=True)


def appendix(data, html=False):
    title = "Novelty probes · Paper only"
    if "rows" not in data:
        return f'<p>{title} · {escape(data["status"])}</p>' if html else title+" · "+data["status"]
    rows = [["Measure"]+[r["name"] for r in data["rows"]]]
    for label,key in [("Buys","buys"),("Closed","closes"),("Open","held"),
                      ("Realized USDC","pnl"),("Missing entry quotes","gaps")]:
        rows.append([label]+["—" if key=="gaps" and r["name"]=="Control" else
                             f'{r[key]:+.6f}' if key=="pnl" else str(r[key]) for r in data["rows"]])
    text = (f'{data["cycles"]} paired scans through {data["time"]} PT · {data["hits"]} trend matches. '
            'Prior 4 PM to 4 PM Pacific, one scan behind. Dynamic and matched static use shared '
            'paper quotes and estimated exit costs. Both are excluded from totals. '+data["status"])
    if html:
        parts = []
        for i,row in enumerate(rows):
            tag = "th" if i==0 else "td"
            parts.append("<tr>"+"".join(f"<{tag}>{escape(v)}</{tag}>" for v in row)+"</tr>")
        return f"<h2>{title}</h2><p>{escape(text)}</p><table>"+''.join(parts)+"</table>"
    rows.insert(1,["---"]*4)
    return "## "+title+"\n\n"+text+"\n\n"+"\n".join("| "+" | ".join(row)+" |" for row in rows)


def brief(data):
    if "rows" not in data:
        return "Novelty · "+data["status"]
    return "Novelty realized USDC · "+" / ".join(
        f'{r["name"]} {r["pnl"]:+.4f}' for r in data["rows"][:2])+f' · {data["time"]} PT '+data["status"]
