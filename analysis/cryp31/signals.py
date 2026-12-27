"""Read only first-visible headlines before a paper decision. Scores are lexical proxies."""
import json
import re
import sqlite3
import time
from collections import Counter
from contextlib import closing
from datetime import datetime
from feeds import ROOT, DB, SOURCES, words, STOP

EVENTS = {
    "listing": "lists listing listed listings",
    "launch": "launch launches launched debut release releases mainnet",
    "adoption": "partner partnership integrates integration adopts adoption",
    "policy": "approval approved approves regulator regulation sec ban bans lawsuit",
    "security": "exploit exploited hacked hack breach scam theft drained rug",
    "delisting": "delist delists delisted delisting suspended",
    "supply": "unlock unlocks burn burns airdrop",
}
GOOD=set("rally rallies gain gains rises rise surge surges bullish approval approves approved listing listed launches partnership integrates adoption".split())
BAD=set("falls falling decline losses drop drops plunge crash bearish rejects denial".split()+EVENTS["security"].split()+EVENTS["delisting"].split())
GENERIC=STOP|set("official dog cat meme project world three real just digital network usd moon pump chain protocol money exchange finance internet capital global american stock fund king gold asset trade trading".split())


def analyze(title):
    tokens=set(re.findall(r"[a-z0-9]+",title.lower()))
    events=sorted(k for k,v in EVENTS.items() if tokens.intersection(v.split()))
    tone="negative" if tokens & BAD else "positive" if tokens & GOOD and not tokens & {"no","not","denies","fake"} else "neutral"
    return tone,events


def window(db, at):
    # Omit any source success that occurred later than the decision.
    scans=db.execute("select source,max(checked) from scans where checked<? and status='ok' and checked>=? group by source",
                     (at,at-900)).fetchall()
    active={"Google News" if k.startswith("Google News") else k for k,_ in scans}
    rows=db.execute("select id,published,title,source from news where published>? and published<? and seen<? order by published desc,id",
                    (at-86400,at,at)).fetchall()
    recent,prior=Counter(),Counter()
    for _,ts,title,_ in rows:
        (recent if ts>=at-7200 else prior).update(words(title))
    trends={k:n for k,n in recent.most_common() if n>=3 and n*11>=prior[k]*3}
    return dict(active=sorted(active),last=max((t for _,t in scans),default=None),rows=rows,trends=trends,at=at)


def read(at,path=DB):
    try:
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True,timeout=1)) as db:
            return window(db,at)
    except (sqlite3.Error,OSError,ValueError):
        return dict(rows=[],active=[],last=None,trends={},at=at)


def score(row, data):
    symbol=row["symbol"].strip().lstrip("$").upper()
    name=" ".join(re.findall(r"[a-z0-9]+",row["name"].lower()))
    distinctive=4<=len(name)<=70 and any(len(w)>=4 and w not in GENERIC for w in name.split())
    mentions=[]
    for key,ts,title,source in data["rows"]:
        if ts<data["at"]-7200 or source not in data["active"]:
            continue
        text=" ".join(re.findall(r"[a-z0-9]+",title.lower()))
        exact=distinctive and (" "+name+" ") in (" "+text+" ")
        ticker=bool(re.fullmatch("[A-Z0-9]{2,15}",symbol) and
                    re.search(r"(?<!\w)\$"+re.escape(symbol)+r"\b",title,re.I))
        if not (ticker or exact):
            continue
        tone,events=analyze(title)
        mentions.append(dict(id=key,source=source,tone=tone,events=events))
    catalysts=sorted({c for m in mentions for c in m["events"]})
    trends=sorted(((words(name)|{symbol.lower()}) & data["trends"].keys()) - GENERIC)
    tone="negative" if any(m["tone"]=="negative" for m in mentions) else (
        "positive" if any(m["tone"]=="positive" for m in mentions) else "neutral")
    # Never amplify a negative headline or count syndicated posts as independent votes.
    bonus=0
    if mentions and tone!="negative" and catalysts and (tone=="positive" or trends):
        bonus=18 if trends and len({m["source"] for m in mentions})>=2 else 9
    return dict(bonus=bonus,tone=tone if mentions else "unavailable",catalysts=catalysts,
                trends=trends,mentions=mentions)


def publish():
    data=read(time.time())
    data["total_sources"]=len({"Google News" if s.startswith("Google News") else s for s in SOURCES})
    data["rows"]=[[ts,title,source] for _,ts,title,source in data["rows"]]
    temp=ROOT/"headlines.tmp"
    temp.write_text(json.dumps(data),encoding="utf8")
    temp.replace(ROOT/"headlines.json")
