"""Consume the recorded CRYP-31 decision stream, never recalculate historical news."""
import json
import sqlite3
import time
import types
from contextlib import closing
from datetime import datetime
import chain

START="2026-12-26T23:57:00"
V2="7ab2d66cd31d8ade07b68d6429431ae4f60e5c7647de8d597b2e536db267701a"


def compare(probe,db,book,now,rows,pair,fills):
    saved={s["token"]:s for s in pair["scores"]}
    if (len(saved)!=len(rows) or set(saved)!={r["token_address"] for r in rows}
            or pair["control"]["timestamp"]!=now.isoformat()
            or pair["news_window"]["at"]!=now.timestamp()):
        raise ValueError("unmatched control interval")

    def gated(r,trends,news):
        c,base=probe.candidate(r,{})
        score=saved[r["token_address"]]
        if abs(base["static"]-score["static"])>1e-6:
            raise ValueError("control score mismatch")
        evidence=chain.confirm(db,r["token_address"],now.timestamp())
        passes=score["eligible"] and evidence["status"]=="confirmed"
        detail=dict(score,chain=evidence,dynamic_eligible=score["eligible"],eligible=passes)
        return c,detail

    # Give this isolated copy its own candidate function. No mutable control hooks.
    fn=probe.step
    step=types.FunctionType(fn.__code__,dict(fn.__globals__,candidate=gated))
    result=step(book,now,rows,{},fills,"helius_confirmed_novelty")
    result.update(control=pair["control"],control_trades=pair["control_trades"],
                  dynamic_events=pair["events"],dynamic_open=bool(pair["book"].get("position")),
                  news_window=pair["news_window"],observed=datetime.now().isoformat())
    return result


def advance(db,probe,source):
    if source.execute("select version from config").fetchone()!=(V2,):
        raise ValueError("dynamic comparison changed")
    db.execute("create table if not exists comparison(t text primary key, evidence text not null)")
    last=db.execute("select t,evidence from comparison order by t desc limit 1").fetchone()
    after=last[0] if last else START
    pending=source.execute("select t,evidence from pairs where t>? order by t",(after,)).fetchall()
    if not pending:
        return
    book=json.loads(last[1])["book"] if last else dict(starting_equity=15,peak_equity=15,realized_pnl=0)
    obs=list(probe.tail(chain.DATA/"candidate_observations.csv",after))
    trades=list(probe.tail(chain.DATA/"paper_trades.csv",after))
    for t,raw in pending:
        now=datetime.fromisoformat(t)
        pair=json.loads(raw)
        if datetime.fromisoformat(pair["observed"])>datetime.now() or pair["interval_seconds"]<=0:
            raise ValueError("invalid source time")
        rows=[r for r in obs if 0<=(datetime.fromisoformat(r["timestamp"])-now).total_seconds()<pair["interval_seconds"]]
        result=compare(probe,db,book,now,rows,pair,[f for f in trades if f["timestamp"]==t])
        db.execute("insert into comparison values(?,?)",(t,json.dumps(result,allow_nan=False)))


def summary(db):
    books={k:dict(buys=0,sells=0,open=0,realized=0.) for k in ("control","dynamic","helius")}
    stats=dict(start=START,pairs=0,candidates=0,checks={},books=books)
    for t,raw in db.execute("select t,evidence from comparison order by t"):
        p=json.loads(raw)
        stats["pairs"]+=1
        stats["last"]=t
        for s in p["scores"]:
            stats["candidates"]+=1
            status=s["chain"]["status"]
            stats["checks"][status]=stats["checks"].get(status,0)+1
        for key,events,held in [("control",p["control_trades"],p["control"]["open_symbol"]),
                               ("dynamic",p["dynamic_events"],p["dynamic_open"]),
                               ("helius",p["events"],p["book"].get("position"))]:
            b=books[key]
            b["open"]=int(bool(held))
            for e in events:
                if e["action"]=="BUY":
                    b["buys"]+=1
                elif e["action"]=="SELL":
                    b["sells"]+=1
                    b["realized"]+=float(e["realized_pnl_usd"])
    stats["samples"]=dict(db.execute("select status,count(*) from samples group by status"))
    stats["attempt_credits_24h"]=db.execute("select count(*)*10 from attempts where at>?",(time.time()-86400,)).fetchone()[0]
    return stats


def main():
    probe,usage=chain.dependencies()
    with closing(sqlite3.connect(chain.DB,timeout=5)) as db:
        chain.setup(db)
        status=chain.acquire(db,probe,usage)
        with closing(sqlite3.connect((chain.STUDY/"forward.db").as_uri()+"?mode=ro",uri=True)) as source,db:
            db.execute("BEGIN IMMEDIATE")
            advance(db,probe,source)
        data=dict(summary(db),checked=datetime.now().isoformat(),provider=status)
        import report
        report.render(data)
        tmp=chain.ROOT/"status.tmp"
        tmp.write_text(json.dumps(data,indent=2))
        tmp.replace(chain.ROOT/"status.json")


if __name__=="__main__":
    main()
