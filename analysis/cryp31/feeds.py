"""Public headline metadata only, no article fetching or credentials."""
import hashlib
import html
import re
import sqlite3
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from xml.etree import ElementTree

import requests

ROOT = Path(__file__).resolve().parent
DB = ROOT / "news.db"
SOURCES = {
    "Cointelegraph":"https://cointelegraph.com/rss",
    "CoinDesk":"https://www.coindesk.com/arc/outboundfeeds/rss/",
    "Decrypt":"https://decrypt.co/feed",
    "The Block":"https://www.theblock.co/rss.xml",
    "CryptoSlate":"https://cryptoslate.com/feed/",
    "Bitcoin Magazine":"https://bitcoinmagazine.com/feed",
    "Solana":"https://solana.com/news/rss.xml",
    "SEC":"https://www.sec.gov/news/pressreleases.rss",
    "Google News":"https://news.google.com/rss/search?q=crypto+OR+memecoin+OR+Solana+when:1d&hl=en-US&gl=US&ceid=US:en"
}
for topic in ("bitcoin","ethereum","defi"):
    SOURCES["Google News "+topic]=SOURCES["Google News"].replace("crypto+OR+memecoin+OR+Solana",topic)
STOP = set("the and are has for with what why how crypto cryptocurrency bitcoin ethereum price news from new after above more into over this that its could market markets today top usd says will can about here these amid first than btc eth solana token tokens coins coin now latest ahead over under his her their they just year million billion week day out all one may but not you your hits forecast prediction predictions best buy sell next".split())


def words(s):
    return set(re.findall(r"[a-z][a-z0-9]{2,25}",s.casefold())) - STOP


def parse(raw, source, now):
    if len(raw)>1500000 or b'<!DOCTYPE' in raw.upper() or b'<!ENTITY' in raw.upper() or b'\0' in raw:
        raise ValueError("unsafe xml")
    root=ElementTree.fromstring(raw)
    for node in root.iter():
        node.tag=node.tag.split('}')[-1]
    items=root.findall("./channel/item")+root.findall("./entry")
    if not items:
        raise ValueError("empty feed")
    result=[]
    for item in items[:250]:
        title=" ".join(html.unescape(item.findtext('title') or '').split())[:350]
        publisher=(item.findtext('source') or '').strip()
        if source.startswith("Google News") and publisher:
            title=title.removesuffix(" - "+publisher)
        if source.startswith("Google News") and not re.search(r'\b(crypto\w*|bitcoin|btc|eth|ethereum|defi|solana|memecoins?|blockchain|stablecoins?)\b',title,re.I):
            continue
        if source=="SEC" and not re.search(r'\b(crypto\w*|digital assets?|bitcoin|blockchain|stablecoins?|ether|tokens?)\b',title,re.I):
            continue
        stamp=item.findtext("pubDate") or item.findtext("published") or item.findtext("updated") or ""
        try:
            dt=datetime.fromisoformat(stamp) if stamp[:4].isdigit() else parsedate_to_datetime(stamp)
            if not dt.tzinfo:
                continue
            ts=int(dt.timestamp())
        except (ValueError,TypeError,OverflowError,OSError):
            continue
        if not now-86400 < ts <= now:
            continue
        cleaned=" ".join(re.findall(r"\w+",unicodedata.normalize("NFKC",title).casefold()))
        if len(cleaned)<6:
            continue
        key=hashlib.sha256(cleaned.encode()).hexdigest()
        result.append((key,ts,title,"Google News" if source.startswith("Google News") else source))
    return result


def fetch(pair):
    source,url=pair
    try:
        with requests.get(url,headers={"User-Agent":"CryptoTrackerPersonalRSS/1.0 (local paper research)",
                                       "Accept":"application/rss+xml, application/atom+xml, application/xml"},
                          stream=True,timeout=(4,8),allow_redirects=False) as response:
            if response.status_code!=200:
                return source,"HTTP_"+str(response.status_code),[]
            raw=bytearray()
            for part in response.iter_content(32768):
                raw.extend(part)
                if len(raw)>1500000:
                    raise ValueError("oversize")
            return source,"ok",parse(raw,source,int(time.time()))
    except Exception as exc:
        return source,type(exc).__name__,[]


def collect(db, sources=SOURCES):
    slot=int(time.time())//300
    db.executescript("""
    CREATE TABLE IF NOT EXISTS scans(slot INTEGER,source TEXT,checked INTEGER,status TEXT,items INTEGER,
        PRIMARY KEY(slot,source));
    CREATE TABLE IF NOT EXISTS news(id TEXT PRIMARY KEY,published INTEGER,title TEXT,source TEXT,seen INTEGER);
    CREATE INDEX IF NOT EXISTS news_time ON news(published);
    """)
    todo=[]
    with db:
        for name,url in sources.items():
            last=db.execute("SELECT checked,status FROM scans WHERE source=? ORDER BY slot DESC LIMIT 1",(name,)).fetchone()
            if last and time.time()-last[0]<240:
                continue
            if last and last[1] in ('HTTP_401','HTTP_403','HTTP_404','HTTP_429','HTTP_451') and time.time()-last[0]<86400:
                continue
            if db.execute("INSERT OR IGNORE INTO scans VALUES (?,?,?,'pending',0)",(slot,name,int(time.time()))).rowcount:
                todo.append((name,url))
    with ThreadPoolExecutor(max_workers=4) as pool:
        for name,status,rows in pool.map(fetch,todo):
            now=int(time.time())
            with db:
                db.executemany("INSERT OR IGNORE INTO news VALUES (?,?,?,?,?)",[(*r,now+1) for r in rows])
                db.execute("UPDATE scans SET checked=?,status=?,items=? WHERE slot=? AND source=?",
                           (now,status,len(rows),slot,name))
            print(name,status,len(rows))
    with db:
        db.execute("DELETE FROM news WHERE published<=?",(int(time.time())-86400,))
        db.execute("DELETE FROM scans WHERE checked<?",(int(time.time())-7*86400,))


if __name__=="__main__":
    with sqlite3.connect(DB) as db:
        collect(db)
        print("unique",db.execute("select count(*) from news").fetchone()[0])
