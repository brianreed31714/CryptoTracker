"""Transactional replay of synthetic fixtures only. No host or trading bindings."""
import json
import sqlite3
from decimal import Decimal
from hashlib import sha256
from fixture_books import FixtureBooks
from pilot import VERSION

FIELDS = ("bid", "ask", "fee")


def encode(obj):
    return json.dumps(obj, sort_keys=True, allow_nan=False, separators=(",",":"))


def replay(conn, seed, source, config, request=None):
    """Rebuild from committed events. Return only after commit succeeds."""
    for value in (source, config):
        if len(value) != 64 or any(c not in "0123456789abcdef" for c in value):
            raise ValueError("Expected digest")
    books = FixtureBooks(seed)
    root = sha256(encode([VERSION,str(seed),source,config,books.rows]).encode()).hexdigest()
    if conn.in_transaction:
        raise ValueError("Unexpected outer transaction")
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("""CREATE TABLE IF NOT EXISTS fixture_log(
            seq INTEGER PRIMARY KEY, arm TEXT, cycle TEXT, payload TEXT, digest TEXT,
            UNIQUE(arm,cycle))""")
        prev = root

        def apply(body, previous):
            data = json.loads(body)
            quote = data["quote"]
            for name in FIELDS:
                quote[name] = Decimal(quote[name])
            event = books.mark(data["arm"], data["decision"], quote,
                               size=Decimal(data["size"]), cap=Decimal(data["cap"]),
                               second=data["second"])
            result = [event, str(books.cash[data["arm"]])]
            return sha256(encode([previous,body,result]).encode()).hexdigest()

        count = 0
        for seq, arm, cycle, payload, digest in conn.execute(
                "SELECT seq,arm,cycle,payload,digest FROM fixture_log ORDER BY seq"):
            count += 1
            data = json.loads(payload)
            if (seq != count or arm != data["arm"] or cycle != data["quote"]["cycle"]
                    or apply(payload,prev) != digest):
                raise ValueError("Invalid journal or identity drift")
            prev = digest
        if request is not None:
            body = encode(request)
            digest = apply(body,prev)
            conn.execute("INSERT INTO fixture_log VALUES(?,?,?,?,?)",
                         (count+1,request["arm"],request["quote"]["cycle"],body,digest))
    return books
