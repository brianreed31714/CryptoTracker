"""CRYP-32. Read-only native holder data with a durable, shared reserve before every request."""
import hashlib
import json
import re
import secrets
import sqlite3
import sys
import time
from collections import Counter
from contextlib import closing
from datetime import datetime,timedelta
from pathlib import Path

import requests
from dotenv import dotenv_values

ROOT=Path(__file__).resolve().parent
HOST=Path.home()/"OneDrive/Documents/GitHub/CryptoTracker"
DATA=HOST/"data/paper_research"
STUDY=ROOT.parent/"cryp31"
LAB=ROOT.parent/"cryp30-src"
BASE58=re.compile("[1-9A-HJ-NP-Za-km-z]{32,44}")
PROVIDER="https://mainnet.helius-rpc.com/"
DB=ROOT/"chain.db"
LIMITS=((3600,240),(86400,5760),(31*86400,178560))


def setup(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS samples(slot INTEGER PRIMARY KEY,mint TEXT,at REAL,status TEXT,balances TEXT);
    CREATE TABLE IF NOT EXISTS attempts(slot INTEGER,page INTEGER,at REAL,PRIMARY KEY(slot,page));
    CREATE TABLE IF NOT EXISTS pauses(until REAL);
    CREATE TABLE IF NOT EXISTS private(salt BLOB);
    """)
    with db:
        db.execute("INSERT INTO private SELECT ? WHERE NOT EXISTS(SELECT 1 FROM private)",(secrets.token_bytes(32),))


def reserve(db,usage,slot,page):
    now=time.time()
    policy=usage.policy()
    if (policy["HELIUS_MODE"]!="holders_only" or page>min(2,policy["HOLDER_METRICS_MAX_PAGES"])
        or any(policy[key]>cap for key,cap in zip(
            ["HELIUS_CREDITS_PER_HOUR","HELIUS_CREDITS_PER_DAY","HELIUS_CREDITS_PER_31_DAYS"],
            [1000,20000,600000]))):
        raise ValueError("unexpected policy")
    with db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("select 1 from pauses where until>?",(now,)).fetchone():
            raise ValueError("cooldown")
        for window,limit in LIMITS:
            if db.execute("select count(*)*10 from attempts where at>?",(now-window,)).fetchone()[0]+10>limit:
                raise ValueError("study budget")
        db.execute("insert into attempts values(?,?,?)",(slot,page,now))
    usage.reserve("getTokenAccounts")


def request_page(mint,page,key):
    payload=dict(jsonrpc="2.0",id="holders",method="getTokenAccounts",
                 params=dict(mint=mint,page=page,limit=1000,displayOptions=dict(showZeroBalance=False)))
    with requests.Session() as session:
        session.trust_env=False
        with session.post(PROVIDER,params={"api-key":key},json=payload,timeout=(5,15),
                          allow_redirects=False,stream=True) as response:
            if response.status_code!=200:
                return "HTTP_"+str(response.status_code),[]
            raw=bytearray()
            for data in response.iter_content(65536):
                raw.extend(data)
                if len(raw)>3000000:
                    return "oversize",[]
            body=json.loads(raw)
            if body.get("error") or body.get("id")!="holders":
                return "rpc_error",[]
            return "ok",body["result"]["token_accounts"]


def sample(db,usage,slot,mint,key,fetch=request_page):
    if not key or not BASE58.fullmatch(mint):
        return "invalid_input",{}
    accounts=set()
    totals=Counter()
    salt=db.execute("select salt from private").fetchone()[0]
    for page in (1,2):
        reserve(db,usage,slot,page)
        status,rows=fetch(mint,page,key)
        if status!="ok":
            return status,{}
        if type(rows)!=list or len(rows)>1000:
            return "invalid_page",{}
        for r in rows:
            if (r["mint"]!=mint or not BASE58.fullmatch(r["owner"]) or
                not BASE58.fullmatch(r["address"]) or r["address"] in accounts or
                not re.fullmatch(r"[0-9]{1,20}",str(r["amount"]))):
                return "invalid_account",{}
            accounts.add(r["address"])
            if int(r["amount"])>0:
                alias=hashlib.blake2b((mint+r["owner"]).encode(),key=salt,digest_size=16).hexdigest()
                totals[alias]+=int(r["amount"])
        if len(rows)<1000:
            return ("complete",dict(totals)) if totals else ("empty",{})
    return "capped",{}


def acquire(db,probe,usage):
    now=time.time()
    slot=int(now//300)
    rows=probe.tail(DATA/"candidate_observations.csv",datetime.fromtimestamp(now-1200).isoformat())
    current={r["token_address"]:r for r in rows if BASE58.fullmatch(r["token_address"])
             and datetime.fromisoformat(r["timestamp"]).timestamp()<=now}
    with db:
        db.execute("BEGIN IMMEDIATE")
        if (db.execute("select 1 from samples where slot=?",(slot,)).fetchone()
            or db.execute("select 1 from pauses where until>?",(now,)).fetchone()):
            return "already_checked_or_paused"
        priority=[]
        for mint,r in current.items():
            last=db.execute("select at,status from samples where mint=? order by slot desc limit 1",(mint,)).fetchone()
            if last and now-last[0] < (3600 if last[1]=="capped" else 540):
                continue
            priority.append((r["state"]=="SURGING",not last, float(r["score_novelty_probe"]),mint))
        if not priority:
            return "no_fresh_candidate_due"
        mint=max(priority)[-1]
        db.execute("insert into samples values(?,?,?,'pending',NULL)",(slot,mint,now))
    try:
        key=dotenv_values(HOST/".env",interpolate=False).get("HELIUS_API_KEY")
        status,result=sample(db,usage,slot,mint,key)
    except Exception as exc:
        status,result=type(exc).__name__,{}
    with db:
        db.execute("update samples set at=?,status=?,balances=? where slot=?",
                   (time.time(),status,json.dumps(result) if result else None,slot))
        if status not in ("complete","capped","empty"):
            pause=86400 if status in ("HTTP_401","HTTP_402","HTTP_403","rpc_error") else 900
            db.execute("insert into pauses values(?)",(time.time()+pause,))
        db.execute("update samples set balances=NULL where at<?",(now-3*86400,))
    return status


def confirm(db,mint,at):
    rows=db.execute("select at,status,balances from samples where mint=? and at<? and at>=? order by at desc",
                    (mint,at,at-5400)).fetchall()
    if not rows or rows[0][0]<at-1800:
        return {"status":"missing_or_stale"}
    latest=rows[0]
    if latest[1]!="complete" or not latest[2]:
        return {"status":"incomplete_"+latest[1]}
    old=next((r for r in rows[1:] if r[1]=="complete" and r[2] and 540<=latest[0]-r[0]<=3600),None)
    if not old:
        return {"status":"baseline_pending"}
    before,after=json.loads(old[2]),json.loads(latest[2])
    total=sum(after.values())
    prior=sum(before.values())
    leaders=sorted(before,key=lambda k:(-before[k],k))[:10]
    changes=[after.get(k,0)-before[k] for k in leaders]
    balances=sorted(after.values(),reverse=True)
    reasons=[]
    if min(len(before),len(after))<100:
        reasons.append("thin")
    if abs(total/prior-1)>.01:
        reasons.append("supply_shift")
    if len(after)-len(before)<max(3,len(before)*.01):
        reasons.append("holder_growth")
    if sum(x>0 for x in changes)<2 or sum(changes)<prior*.001:
        reasons.append("large_owner_change")
    if balances[0]/total>.25 or sum(balances[:10])/total>.60:
        reasons.append("concentration")
    return dict(status="reject" if reasons else "confirmed",reasons=reasons,
                observed=latest[0],baseline=old[0],holders=len(after),growth=len(after)-len(before),
                entrants=len(after.keys()-before.keys()),leader_change=sum(changes)/prior,
                top_one=balances[0]/total,top_ten=sum(balances[:10])/total)


def dependencies():
    pins=json.loads((ROOT/"pins.json").read_text())
    for file,digest in pins.items():
        if hashlib.sha256((ROOT/file).read_bytes()).hexdigest()!=digest:
            raise ValueError("study dependency changed")
    if not (HOST/"data/helius_usage.sqlite3").is_file():
        raise ValueError("missing shared budget")
    sys.path[:0]=[str(STUDY),str(LAB)]
    import probe, helius_usage
    if helius_usage.COSTS["getTokenAccounts"]!=10:
        raise ValueError("credit policy changed")
    return probe,helius_usage.HeliusUsage(HOST)


if __name__=="__main__":
    probe,usage=dependencies()
    with closing(sqlite3.connect(DB)) as db:
        setup(db)
        print(acquire(db,probe,usage))
