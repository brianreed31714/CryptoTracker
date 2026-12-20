"""Read-only Pacific 16:00 appendix for the isolated CRYP-22 paper ledgers.

The caller supplies the CryptoTracker directory and a naive Pacific snapshot
time to match the lab's local timestamps. Never roll arms into portfolio P&L.
"""

import csv
import hashlib
import json
import math
import re
from datetime import datetime, timedelta
from html import escape
from pathlib import Path

# Pin the installed Windows bytes and the stable state fields for all 39 arms.
HELPER = "bb4aaea9d01edb0c2c69e16c62b2dbe654a60ffa029801142ae2054b6e535b58"
LAB = "2d946b64a8e407ca17fc6e4daffca515ba3e1af53755ed5c2bdc34bf697259f1"
FRESH = timedelta(minutes=10)
# Registry order at 67b2f9b. None means no verified activation.
BOOKS = {
    "dec13.regime_filtered.breadth_pct.1": (
        "PAPER_REGIME_BREADTH8_ENABLED",
        "9f125c1f9f4063233d2b983811f296c9f4077ae93413c250a7cfd912234d1aa8",
    ),
    "dec13.regime_filtered.breadth_pct.2": (
        "PAPER_REGIME_BREADTH12_ENABLED",
        "0b6aed63d77e7036f785dc2415aca7e236206c40f7a4f626d361bd2d25639f2a",
    ),
    "dec13.regime_filtered.breadth_pct.3": (
        "PAPER_REGIME_BREADTH16_ENABLED",
        "ab5fe9fd475306c8a4dc248a1b9c84dc5d6d70d008c46c09e210389b0fa4e7a4",
    ),
    "dec13.regime_filtered.breadth_pct.4": (
        "PAPER_REGIME_BREADTH20_ENABLED",
        "4e3276d1565bb3d750eb24ef677e951fa8c36e2777ccb9faadbf5ed270a07a0a",
    ),
    "dec13.regime_filtered.consecutive_samples.1": (
        "PAPER_REGIME_SAMPLES2_ENABLED",
        "47f441052b3418834855671faa47c4f58bbb9438eff0f9e59c26f69b95b29976",
    ),
    "dec13.regime_filtered.consecutive_samples.2": (
        "PAPER_REGIME_SAMPLES3_ENABLED",
        "0201b85fdc95e9e77688cb86c8ef77c65ee709ffe7af04d5ff436c2d558a2636",
    ),
    "dec13.regime_filtered.strictly_rising.1": (
        "PAPER_REGIME_RISING_ENABLED",
        "38e33073e2f3352fc2b8aa2eb1a8bb3dd5cb3c0630ebc2bb66fb3dd859256262",
    ),
    "dec13.regime_filtered.score_floor.1": (
        "PAPER_REGIME_FLOOR55_ENABLED",
        "42369c6cc5efab4307fd9bee1117fb7bfe9dbce906b7f99cda328ac54089ff88",
    ),
    "dec13.regime_filtered.score_floor.2": (
        "PAPER_REGIME_FLOOR60_ENABLED",
        "77f9a71c6651299862594482e9844d71585087f7ac1b3589adfcc3e0eca4e55a",
    ),
    "dec13.regime_filtered.score_floor.3": (
        "PAPER_REGIME_FLOOR65_ENABLED",
        "ec7e0824f6491a94cfdaebddfa76105305fd086db6d78d8f25f25a1c9abb0048",
    ),
    "dec13.regime_filtered.score_floor.4": (
        "PAPER_REGIME_FLOOR70_ENABLED",
        "f2e10abf2e356f1ed515c0280f29ce901a4d9729e86ff34b4dd5966fedcc4d9a",
    ),
    "dec13.regime_filtered.liquidity_usd.1": (
        "PAPER_REGIME_LIQUIDITY20000_ENABLED",
        "af375cea5249bc097680b6ffd7fff5f288bef65b3486c2dfbe242ac911da42a3",
    ),
    "dec13.regime_filtered.liquidity_usd.2": (
        "PAPER_REGIME_LIQUIDITY50000_ENABLED",
        "0b7a039419c4a07ecb3520c369dc8e19a13a32a0b3db589eb31003d59f2949af",
    ),
    "dec13.regime_filtered.liquidity_usd.3": (
        "PAPER_REGIME_LIQUIDITY100000_ENABLED",
        "88867dcd4c463bbd3ef6cb7aa05ca36dd09d047e12a932435a4313f0631ae92a",
    ),
    "dec13.whale_luna.weights_pct.1": (
        "PAPER_WHALE_WEIGHTS1_ENABLED",
        "a9588c5a50d9fb8689b90ef58f381f98afb5a50814b54a620300248c63445225",
    ),
    "dec13.whale_luna.weights_pct.2": (
        "PAPER_WHALE_WEIGHTS2_ENABLED",
        "5f94829e6b12b3b586c057b47d71953fc07f1785d9fd99b591868cd8aac26ca4",
    ),
    "dec13.whale_luna.weights_pct.3": (
        "PAPER_WHALE_WEIGHTS3_ENABLED",
        "e6c0a57e0ad69af6ce5771ca1a06d9a1aad175e4fababe185aa53f5cdb33d475",
    ),
    "dec13.whale_luna.weights_pct.4": (
        "PAPER_WHALE_WEIGHTS4_ENABLED",
        "034bae1715e59e08b51a5acf887cf5a0745a06daae241bccb3ad1908b4d4fdb6",
    ),
    "dec13.whale_luna.omit_and_renormalize.1": (
        "PAPER_WHALE_OMIT_QUANT_ENABLED",
        "8628b93542748971c477b34980bfb99c7017f644f1c4839cff108d6b06850fd9",
    ),
    "dec13.whale_luna.omit_and_renormalize.2": (
        "PAPER_WHALE_OMIT_WHALE_ENABLED",
        "ed1d60f4042e8da0d89e05c68169482ed9348ebd083a8b6ae7a9f18a1f203d9d",
    ),
    "dec13.whale_luna.omit_and_renormalize.3": (
        "PAPER_WHALE_OMIT_AI_ENABLED",
        "f0cffc1d0238dcf2a0c952b493568dbaa50e846e2a1de8b2ce57915217f8f421",
    ),
    "dec13.whale_luna.omit_and_renormalize.4": (
        "PAPER_WHALE_OMIT_SOCIAL_ENABLED",
        "3b989a39811cebd4249e597a10a6236e3623e93705934f949828fc96bac1857e",
    ),
    "dec13.early_breakout.confirmations.1": (
        "PAPER_EARLY_CONFIRM2_ENABLED",
        "11dd31d36ef4c00d8a7b5d139fbe6dc614d48053fa710985503397ad40514b7e",
    ),
    "dec13.early_breakout.score_floor.1": (
        "PAPER_EARLY_FLOOR62_ENABLED",
        "7ef659c09834f6642e53b8d0115cf05fa6124feff6717e95822375fe72520771",
    ),
    "dec13.early_breakout.score_floor.2": (
        "PAPER_EARLY_FLOOR68_ENABLED",
        "e762bf6e4f54496fbaa334f77d631ac54568dde5324f84cc278339927aa96d4f",
    ),
    "dec13.early_breakout.score_floor.3": (
        "PAPER_EARLY_FLOOR74_ENABLED",
        "34198659a440ecc1f6d92b44103b0d8937d92d8621487296e476dc76fefc1156",
    ),
    "dec13.early_breakout.stop_loss_pct.1": (
        "PAPER_EARLY_STOP4_ENABLED",
        "7ef659c09834f6642e53b8d0115cf05fa6124feff6717e95822375fe72520771",
    ),
    "dec13.early_breakout.stop_loss_pct.2": (
        "PAPER_EARLY_STOP5_ENABLED",
        "c6fc9c605f4ab6b72031a0b14647465560eb0c6465474a4427106636345465f0",
    ),
    "dec13.early_breakout.stop_loss_pct.3": (
        "PAPER_EARLY_STOP6_ENABLED",
        "44bf6e317954df4c6b0c3c41b2e1047a7e65fd73526f22906d4cf41584701867",
    ),
    "dec13.early_breakout.max_hold_minutes.1": (
        "PAPER_EARLY_HOLD30_ENABLED",
        "7ef659c09834f6642e53b8d0115cf05fa6124feff6717e95822375fe72520771",
    ),
    "dec13.early_breakout.max_hold_minutes.2": (
        "PAPER_EARLY_HOLD45_ENABLED",
        "8f11a0d0293f73e7ae411ac3b87c37e10281a2c58a5db601c852f76bb8be9cd8",
    ),
    "dec13.early_breakout.max_hold_minutes.3": (
        "PAPER_EARLY_HOLD60_ENABLED",
        "83706c3d15f7ff661097500c3f1c91e8e0a71a8243dc8104707d26e5a912583d",
    ),
    "dec13.early_breakout.risk_on_only.1": (
        "PAPER_EARLY_RISK_ON_ENABLED",
        "50da59ac0a9562d62a6b0ecc55bde51f14f63e446a7d7252e0c2930190848aac",
    ),
    "dec13.early_breakout.volume_ratio_floor.1": (
        "PAPER_EARLY_VOLUME15_ENABLED",
        "924ad6974ede9c24f248f1fe38f80c9262764b9762a207964203e6ecdeac8353",
    ),
    "dec13.early_breakout.pullback_reacceleration.1": (
        "PAPER_EARLY_REACCEL_ENABLED",
        "2dfc06631c322df3d3f90969078f61e3504da29ca9247367dbc63f7469c0911e",
    ),
    "dec13.consensus.2.gate0": (
        "PAPER_CONSENSUS_2_GATE0_ENABLED",
        "e5d98ff4dd40e3f924aa6258bc98f62bfb1c57b023f489f9321f6ac6bf51b453",
    ),
    "dec13.consensus.3.gate0": (
        "PAPER_CONSENSUS_3_GATE0_ENABLED",
        "94a64c4dc12710b94e17610118cc0a7c01d2070cf0b1af6cf4f5f5519a5ee062",
    ),
    "dec13.consensus.2.gate1": (
        "PAPER_CONSENSUS_2_GATE1_ENABLED",
        "ee580f144acf1b0ff4215db351a5e03a0f5d86bdf97ea67d559366a5a636c170",
    ),
    "dec13.consensus.3.gate1": (
        "PAPER_CONSENSUS_3_GATE1_ENABLED",
        "443c286e615e0792d247c86007eb72b9522570d67be647b85db633583a4ce416",
    ),
}


def fingerprint(state):
    dynamic = {"created_at", "last_cycle_at", "last_regime", "models", "sample",
               "confirmation_scan", "helper_sha256", "lab_sha256"}
    stable = {k: v for k, v in state.items() if k not in dynamic}
    return hashlib.sha256(json.dumps(stable, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _flags(path, allowed):
    selected = {}
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        match = re.match(r"^\s*(?:export\s+)?(\w+)\s*=(.*)$", line)
        if match and match[1] in allowed:
            name = match[1]
            selected[name] = None if name in selected else match[2].strip()
    return selected


def _require(ok):
    if not ok:
        raise ValueError("inconsistent paper evidence")


def _rows(path, name, end):
    previous = datetime.min
    with path.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream, strict=True):
            stamp = datetime.fromisoformat(row["timestamp"])
            _require(stamp >= previous and row["model"] == name)
            previous = stamp
            if stamp <= end:
                yield stamp, row


def _balance(row):
    balance = float(row["equity"])
    _require(not row["data_quality_flags"] and math.isfinite(balance) and
             abs(balance - 15 - float(row["realized_pnl"])) <= 0.000002)
    return balance


def _book(folder, name, signature, end):
    state = json.loads((folder / "state.json").read_bytes())
    _require(state["helper_sha256"] == HELPER and state["lab_sha256"] == LAB and
             fingerprint(state) == signature and set(state["models"]) == {name})
    model = state["models"][name]
    _require(model["starting_equity"] == 15)
    start = end.replace(hour=16, minute=0, second=0, microsecond=0) - timedelta(days=1)
    opening = last = None
    for stamp, row in _rows(folder / "model_equity.csv", name, end):
        if start - FRESH <= stamp <= start:
            opening = row
        last = stamp, row
    _require(last and end - last[0] <= FRESH)
    stamp, row = last
    current = datetime.fromisoformat(state["last_cycle_at"])
    _require(current == stamp or current > end)
    decisions = [r for t, r in _rows(folder / "model_decisions.csv", name, end) if t == stamp]
    _require(decisions and all(r["action"] and not r["data_quality_flags"] for r in decisions))
    balance = _balance(row)
    closed = fallback = 0
    pnl = 0.0
    holding = False
    trades = folder / "paper_trades.csv"
    if trades.exists():
        for t, trade in _rows(trades, name, end):
            _require(t <= stamp and trade["action"] == ("SELL" if holding else "BUY"))
            if holding:
                closed += 1
                pnl += float(trade["realized_pnl_usd"])
                fallback += trade["exit_quote_status"] != "EXECUTABLE_JUPITER"
            holding = not holding
    _require(closed == int(row["completed"]) and holding == bool(row["open_symbol"])
             and abs(pnl - float(row["realized_pnl"])) <= 0.000001 * (closed + 1))
    if current == stamp:
        _require(model["completed"] == closed and bool(model["position"]) == holding
                 and abs(model["realized_pnl"] - float(row["realized_pnl"])) <= 0.000002)
    base = _balance(opening) if opening and not opening["data_quality_flags"] else None
    return dict(status="active", observed=stamp.isoformat(), equity=balance,
                realized=float(row["realized_pnl"]), closed=closed, open=holding,
                non_executable_exits=fallback,
                change_pct=100 * (balance / base - 1) if base and base > 0 else None)


def snapshot(host, day, local_time):
    host = Path(host)
    cutoff = datetime.fromisoformat(day + "T16:00:00")
    end = min(cutoff, local_time)
    _require(end.date() == cutoff.date())
    config = _flags(host / ".env.config", {"LIVE_TRADING", "PAPER_RESEARCH_ENABLED"})
    local = _flags(host / ".env", set(config) | {v[0] for v in BOOKS.values() if v})
    _require(config == {"LIVE_TRADING": "false", "PAPER_RESEARCH_ENABLED": "1"}
             and not set(local).intersection(config))
    for path, expected in (("research/regime_floor55.py", HELPER),
                           ("paper_research_lab_v11_10.py", LAB)):
        _require(hashlib.sha256((host / path).read_bytes()).hexdigest() == expected)
    rows = {}
    for name, spec in BOOKS.items():
        if spec is None:
            rows[name] = dict(status="awaiting completed bars")
        elif local.get(spec[0]) != "1":
            rows[name] = dict(status="enablement unverified")
        else:
            try:
                rows[name] = _book(host / "data/paper_research" / name, name, spec[1], end)
            except (OSError, ValueError, KeyError, TypeError, csv.Error, OverflowError, AttributeError):
                rows[name] = dict(status="evidence pending")
    return dict(as_of=end.isoformat(), books=rows, helper_sha256=HELPER, lab_sha256=LAB,
                active=sum(x["status"] == "active" for x in rows.values()))


def appendix(data, html=False):
    title = "CRYP-22 isolated paper variants"
    if not data or "books" not in data:
        text = title + " - evidence pending."
        return "<p>" + text + "</p>" if html else text
    books = data["books"]
    intro = (f"{data['active']}/{len(books)} verified active through {data['as_of']} PT "
             "(local lab clock, decision and equity within 10 minutes). "
             "Each book starts with $15. Realized USD and close counts since enrollment. "
             "Open P&L excluded. Shared signals overlap. Do not sum across books. "
             "Change uses the previous 16:00 PT balance. A dash means no fresh baseline. "
             "Other exits lack confirmed executable quotes.")
    header = "Frozen ID|Status|PT scan|Equity|Realized|Closed|Other exits|Open|Change"
    lines = [header]
    for name, row in books.items():
        fields = [name, row["status"]]
        if row["status"] == "active":
            change = row["change_pct"]
            fields += [row["observed"][11:19], f"{row['equity']:.6f}", f"{row['realized']:+.6f}",
                       str(row["closed"]), str(row["non_executable_exits"]),
                       "yes" if row["open"] else "no", "-" if change is None else f"{change:+.4f}%"]
        else:
            fields += [""] * 7
        lines.append("|".join(fields))
    if html:
        result = [f"<h2>{title}</h2><p>{escape(intro)}</p><table>"]
        for i, line in enumerate(lines):
            tag = "td" if i else "th"
            cells = "".join(f"<{tag}>{escape(v)}</{tag}>" for v in line.split("|"))
            result.append("<tr>" + cells + "</tr>")
        return "".join(result) + "</table>"
    lines.insert(1, "|".join(["---"] * 9))
    return "\n\n".join(["### " + title, intro, "\n".join(lines)])
