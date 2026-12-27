"""CRYP-29: prospective first-detection paper book; no order submission or import effects."""
from contextlib import closing
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import re
import sqlite3
import sys
import time

import paper_research_lab_v11_10 as lab

ID = "first_detection_momentum_v1"
FLAG = "PAPER_FIRST_DETECTION_MOMENTUM_ENABLED"
SOURCE = hashlib.sha256(Path(__file__).read_bytes().replace(b"\r\n", b"\n")).hexdigest()
SPEC = lab.ModelSpec(70, 97.0, -6, 5, 10, 10, 60, size_key="PROBE", score_kind="first_detection")
POLICY = dict(version=1, seed_usdc=15.0, size_usdc=0.75, max_positions=1,
    min_quant=70, min_liquidity=20000, min_volume_5m=5000, min_transactions_5m=15,
    min_volume_acceleration=1.5, min_buy_sell=1.1, min_price_5m=2, max_price_5m=60,
    min_price_1h=5, max_price_1h=None, max_input_age_seconds=300, future_tolerance_seconds=5,
    states=["STRONG", "SURGING"], require_positive_score_delta=False,
    first_observation_only=True, exits="existing_extended_probe_policy",
    spec=asdict(SPEC), source_clock_authenticated=False)
MINT = re.compile(r"[1-9A-HJ-NP-Za-km-z]{32,44}\Z")


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                     allow_nan=False).encode()).hexdigest()


POLICY_SHA = digest(POLICY)


def read_json(value):
    return json.loads(value)


def identity():
    return dict(strategy_id=ID, policy_sha256=POLICY_SHA, implementation_sha256=SOURCE,
                lab_sha256=lab._STRATEGY16_LAB_SOURCE_SHA256, mode="PAPER_ONLY")


def _connect(directory):
    return sqlite3.connect(directory / "study.sqlite3", timeout=0)


def enroll(directory, known_mints, *, evidence, now=None):
    """Explicit one-time enrollment. Historical mints never become prospective entries."""
    directory = Path(directory)
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("Enrollment requires an aware timestamp")
    known = sorted(set(known_mints))
    if any(not MINT.fullmatch(m) for m in known):
        raise ValueError("Invalid historical mint")
    if not isinstance(evidence, dict) or not evidence:
        raise ValueError("Historical source evidence required")
    directory.mkdir(parents=True, exist_ok=False)
    with closing(_connect(directory)) as db, db:
        db.executescript("""
            CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE seen (mint TEXT PRIMARY KEY, first_stamp TEXT NOT NULL);
            CREATE TABLE cycles (id TEXT PRIMARY KEY, stamp TEXT NOT NULL UNIQUE,
                                 source_stamp TEXT, state TEXT NOT NULL, audit TEXT NOT NULL);
            CREATE TABLE events (id INTEGER PRIMARY KEY, cycle TEXT NOT NULL,
                                 stream TEXT NOT NULL, payload TEXT NOT NULL);
        """)
        registration = dict(identity(), enrolled_at_utc=now.astimezone(timezone.utc).isoformat(),
            enrolled_at_local=now.astimezone().replace(tzinfo=None).isoformat(),
            policy=POLICY, historical_mints=len(known), historical_mints_sha256=digest(known),
            historical_sources=evidence)
        db.execute("INSERT INTO metadata VALUES ('registration',?)", (json.dumps(registration),))
        db.executemany("INSERT INTO seen VALUES (?,?)", ((m, "PRE_ENROLLMENT") for m in known))
    return registration


def _number(candidate, key):
    value = candidate.get(key)
    if isinstance(value, bool):
        raise ValueError(key)
    value = float(value)
    if not math.isfinite(value):
        raise ValueError(key)
    return value


def gate(candidate, fresh_mints, enrolled_local, now_local, quality_flags=""):
    mint = candidate.get("token_address")
    reasons = []
    if not isinstance(mint, str) or not MINT.fullmatch(mint):
        return False, ["invalid_mint"]
    if mint not in fresh_mints:
        reasons.append("not_first_detection")
    if quality_flags:
        reasons.append("data_quality")
    try:
        stamp = datetime.fromisoformat(candidate["timestamp"])
        if stamp.tzinfo is not None:
            raise ValueError("Local scanner timestamp expected")
        age = (now_local - stamp).total_seconds()
        if stamp < enrolled_local:
            reasons.append("pre_enrollment")
        if not -POLICY["future_tolerance_seconds"] <= age <= POLICY["max_input_age_seconds"]:
            reasons.append("stale_or_future_input")
        values = {key: _number(candidate, key) for key in (
            "price_usd", "liquidity", "volume_5m", "volume_acceleration",
            "buy_sell_ratio_5m", "buys_5m", "sells_5m", "price_5m", "price_1h")}
        quant = _number(candidate, "quant_score_raw" if "quant_score_raw" in candidate else "momentum_score")
    except (KeyError, TypeError, ValueError, OverflowError):
        return False, reasons + ["invalid_or_missing_features"]
    if candidate.get("momentum_state") not in POLICY["states"]:
        reasons.append("not_strong_momentum")
    checks = (
        (quant >= POLICY["min_quant"], "quant"),
        (values["price_usd"] > 0, "price"),
        (values["liquidity"] >= POLICY["min_liquidity"], "liquidity"),
        (values["volume_5m"] >= POLICY["min_volume_5m"], "volume"),
        (min(values["buys_5m"], values["sells_5m"]) >= 0
         and values["buys_5m"] + values["sells_5m"] >= POLICY["min_transactions_5m"], "transactions"),
        (values["volume_acceleration"] >= POLICY["min_volume_acceleration"], "volume_acceleration"),
        (values["buy_sell_ratio_5m"] >= POLICY["min_buy_sell"], "buy_sell"),
        (POLICY["min_price_5m"] <= values["price_5m"] <= POLICY["max_price_5m"], "price_5m"),
        (values["price_1h"] >= POLICY["min_price_1h"], "price_1h"),
    )
    reasons += [reason for passed, reason in checks if not passed]
    return not reasons, reasons


def _private_book(directory, state, fresh_mints, enrolled_local, now_local, flags):
    name = __name__ + "._private_lab"
    spec = importlib.util.spec_from_file_location(name, lab.__file__)
    book = importlib.util.module_from_spec(spec)
    sys.modules[name] = book
    spec.loader.exec_module(book)
    if book._STRATEGY16_LAB_SOURCE_SHA256 != lab._STRATEGY16_LAB_SOURCE_SHA256:
        raise ValueError("Lab source changed")
    book.MODEL_SPECS = {ID: SPEC}
    book.DATA_DIR = directory
    for key in ("STATE_FILE", "OBS_FILE", "DECISION_FILE", "TRADE_FILE", "SHADOW_TRADE_FILE", "EQUITY_FILE"):
        setattr(book, key, directory / getattr(book, key).name)
    original_load = book._load_state
    book._load_state = lambda seed: state if state is not None else original_load(POLICY["seed_usdc"])
    rows, states = [], []
    book._append_csv = lambda path, row: rows.append((path.name, dict(row)))
    book._save_state = states.append
    book._bool_env = lambda key, default=True: key == "PAPER_RESEARCH_ENABLED"
    book._add_shadow_positions = lambda *args, **kwargs: None
    book._model_safety_pass = lambda name, c, spec, regime, score: gate(
        c, fresh_mints, enrolled_local, now_local, flags)
    book._model_score = lambda c, spec, regime: min(1000, max(0, lab._num(
        c.get("quant_score_raw", c.get("momentum_score")), 0)))
    # Freeze this book's probe size without mutating os.environ or other modules.
    class Environment:
        @staticmethod
        def getenv(key, default=None):
            return {"PAPER_PROBE_TRADE_SIZE_USDC": str(POLICY["size_usdc"]),
                    "PAPER_STARTING_EQUITY_USDC": str(POLICY["seed_usdc"]),
                    "PAPER_RESEARCH_MAX_QUOTES_PER_CYCLE": "1",
                    "PAPER_EXIT_CONFIRMATIONS": "2"}.get(key, default)
    book.os = Environment
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now_local if tz is None else now_local.astimezone(tz)
    book.datetime = Clock
    # Match existing isolated books: fallback marks remain explicitly non-executable.
    close = book._close_position
    def settle(name, model, position, price, reason, now, *, exit_value_usdc, exit_quote_status):
        if exit_value_usdc is None or not math.isfinite(float(exit_value_usdc)):
            return close(name, model, position, price, reason, now, None, "MARK_FALLBACK")
        return close(name, model, position, price, reason, now, exit_value_usdc, exit_quote_status)
    book._close_position = settle
    return book, rows, states


def run(candidates, settings, *, directory=None, price_lookup=None, integrity_lookup=None,
        exit_value_lookup=None, data_quality=None, now=None, scan_sequence=None):
    """One transaction per genuine scanner input, using only existing paper callbacks."""
    if settings.get("LIVE_TRADING") is not False:
        return {"status": "DISABLED_LIVE_MODE"}
    directory = Path(directory or lab.DATA_DIR / ID)
    if not (directory / "study.sqlite3").is_file():
        return {"status": "NOT_ENROLLED"}
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("Aware observation time required")
    utc = now.astimezone(timezone.utc)
    cycle_started = time.perf_counter()
    local = now.astimezone().replace(tzinfo=None)
    candidates = [dict(c) for c in candidates]
    # Same exact scanner input can never acquire a second cycle, even after restart.
    if scan_sequence is not None and (type(scan_sequence) is not int or scan_sequence < 1):
        raise ValueError("Invalid producer scan sequence")
    key = digest([scan_sequence, sorted((str(c.get("token_address")), str(c.get("timestamp"))) for c in candidates)])
    db = None
    try:
        db = _connect(directory)
        db.execute("BEGIN IMMEDIATE")
    except sqlite3.OperationalError as exc:
        if db is not None:
            db.close()
        if getattr(exc, "sqlite_errorcode", None) in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            return {"status": "OWNED_BY_OTHER_CYCLE"}
        raise
    try:
        registration = read_json(db.execute("SELECT value FROM metadata WHERE key='registration'").fetchone()[0])
        if (registration.get("policy") != POLICY
                or any(registration.get(k) != v for k, v in identity().items())):
            raise ValueError("Enrollment/source/policy identity changed")
        if db.execute("SELECT 1 FROM cycles WHERE id=?", (key,)).fetchone():
            return {"status": "DUPLICATE_INPUT"}
        state_row = db.execute("SELECT value FROM metadata WHERE key='state'").fetchone()
        state = read_json(state_row[0]) if state_row else None
        if state is not None:
            if set(state["models"]) != {ID}:
                raise ValueError("Independent state roster changed")
            model = state["models"][ID]
            if (model["starting_equity"] != POLICY["seed_usdc"]
                    or not math.isfinite(float(model["realized_pnl"]))
                    or type(model["completed"]) is not int or model["completed"] < 0):
                raise ValueError("Independent accounting identity changed")
            position = model.get("position")
            if position and (not MINT.fullmatch(str(position["token_address"]))
                    or position["size_usdc"] != POLICY["size_usdc"]
                    or type(position["entry_token_raw"]) is not int or position["entry_token_raw"] <= 0):
                raise ValueError("Independent position identity changed")
        seen = {r[0] for r in db.execute("SELECT mint FROM seen")}
        mints = [c.get("token_address") for c in candidates]
        counts = {m: mints.count(m) for m in mints if isinstance(m, str)}
        fresh = {m for m in counts if counts[m] == 1 and MINT.fullmatch(m) and m not in seen}
        flags = str((data_quality or {}).get("flags") or "")
        enrolled_local = datetime.fromisoformat(registration["enrolled_at_local"])
        audits = []
        for c in candidates:
            safe, reasons = gate(c, fresh, enrolled_local, local, flags)
            audits.append(dict(mint=c.get("token_address"), source_stamp=c.get("timestamp"),
                               eligible=safe, reasons=reasons, first_detection=c.get("token_address") in fresh))
        # An occupied book consumes new observations too; no delayed re-entry into an old mint.
        book, rows, states = _private_book(directory, state, fresh, enrolled_local, local, flags)
        quotes = []
        def quote(c, size):
            started = time.monotonic()
            if not integrity_lookup or size != POLICY["size_usdc"]:
                return {"passed": False, "worst_roundtrip_pct": 0, "reasons": ["quote_unavailable"]}
            value = integrity_lookup(dict(c), size) or {}
            valid = value.get("passed") is True and bool(value.get("samples"))
            try:
                valid = valid and math.isfinite(float(value["worst_roundtrip_pct"]))
                valid = valid and all(int(s["token_raw"]) > 0 and math.isfinite(float(s["return_pct"]))
                                      for s in value["samples"])
            except (KeyError, TypeError, ValueError, OverflowError):
                valid = False
            elapsed = time.monotonic() - started
            still_fresh = gate(c, fresh, enrolled_local, local + timedelta(seconds=elapsed), flags)[0]
            valid = valid and still_fresh
            quotes.append(dict(mint=c["token_address"], size_usdc=size,
                               elapsed_seconds=elapsed, passed=bool(valid and elapsed <= 30),
                               observed_at_utc=(utc + timedelta(seconds=time.perf_counter()-cycle_started)).isoformat()))
            if not valid or elapsed > 30:
                return {"passed": False, "worst_roundtrip_pct": 0, "reasons": ["invalid_or_stale_quote"]}
            return value
        def fresh_price(token):
            return price_lookup(token) if price_lookup else {}
        # Stale candidate marks must not override a fresh exit price callback.
        current = []
        for c in candidates:
            try:
                age = (local - datetime.fromisoformat(c["timestamp"])).total_seconds()
                if not -5 <= age <= POLICY["max_input_age_seconds"]:
                    continue
                for field in ("price_usd", "liquidity", "price_5m", "price_1h",
                              "momentum_score" if "quant_score_raw" not in c else "quant_score_raw"):
                    _number(c, field)
            except (KeyError, TypeError, ValueError):
                continue
            current.append(c)
        balance = POLICY["seed_usdc"] + (float(state["models"][ID]["realized_pnl"]) if state else 0)
        if balance < POLICY["size_usdc"]:
            fresh.clear()
        liquidation_quotes = []
        def liquidation(position):
            started = time.monotonic()
            error = None
            try:
                value = exit_value_lookup(dict(position)) if exit_value_lookup else None
                valid = (not isinstance(value, bool) and value is not None
                         and math.isfinite(float(value)) and float(value) > 0)
            except Exception as exc:
                value, valid, error = None, False, type(exc).__name__
            elapsed = time.monotonic() - started
            valid = valid and elapsed <= 30
            liquidation_quotes.append(dict(mint=position["token_address"],
                token_raw=position["entry_token_raw"], value_usdc=float(value) if valid else None,
                elapsed_seconds=elapsed, status="PAPER_QUOTE" if valid else "UNAVAILABLE",
                error_type=error,
                observed_at_utc=(utc + timedelta(seconds=time.perf_counter()-cycle_started)).isoformat()))
            return float(value) if valid else None
        result = book._run_paper_research(current, settings, price_lookup=fresh_price,
            integrity_lookup=quote, exit_value_lookup=liquidation, data_quality=data_quality)
        next_state, = states
        model = next_state["models"][ID]
        realized_balance = POLICY["seed_usdc"] + float(model["realized_pnl"])
        marked = realized_balance
        if model["position"]:
            try:
                value = liquidation(model["position"])
            except Exception:
                value = None
            marked = (realized_balance - model["position"]["size_usdc"] + value
                      if value is not None else None)
        if marked is not None:
            peak = max(float(next_state.get("marked_peak_usdc", POLICY["seed_usdc"])), marked)
            next_state["marked_peak_usdc"] = peak
            next_state["marked_drawdown_pct"] = max(float(next_state.get("marked_drawdown_pct", 0)),
                100 * (1 - marked / peak) if peak > 0 else 0)
        if set(next_state["models"]) != {ID}:
            raise ValueError("Independent book identity changed")
        # A pre-cutoff start cannot pull post-cutoff quotes into an earlier report.
        completed_at = utc + timedelta(seconds=time.perf_counter() - cycle_started)
        snapshot = dict(identity(), scan_sequence=scan_sequence, observed_at_utc=completed_at.isoformat(), enrolled_at_utc=registration["enrolled_at_utc"],
                        state=next_state, input_id=key, eligibility=audits, entry_quotes=quotes,
                        marked_equity=marked, liquidation_quotes=liquidation_quotes,
                        mark_basis=("UNAVAILABLE" if marked is None else "PAPER_LIQUIDATION_QUOTE") if model["position"] else "REALIZED_FLAT")
        for stream, row in rows:
            db.execute("INSERT INTO events(cycle,stream,payload) VALUES (?,?,?)",
                       (key, stream, json.dumps(row, allow_nan=False)))
        db.executemany("INSERT OR IGNORE INTO seen VALUES (?,?)",
            ((m, str(next(c.get("timestamp") for c in candidates if c.get("token_address") == m)))
             for m in counts if MINT.fullmatch(m)))
        db.execute("INSERT INTO cycles VALUES (?,?,?,?,?)", (key, completed_at.isoformat(),
            max((str(c.get("timestamp") or "") for c in candidates), default=""),
            json.dumps(next_state, allow_nan=False), json.dumps(snapshot, allow_nan=False)))
        db.execute("INSERT OR REPLACE INTO metadata VALUES ('state',?)",
                   (json.dumps(next_state, allow_nan=False),))
        db.commit()
        return {"status": "EVALUATED", "strategy_id": ID, "observed_at_utc": completed_at.isoformat(),
                "input_id": key, "eligible_candidates": sum(a["eligible"] for a in audits),
                "completed": next_state["models"][ID]["completed"]}
    finally:
        db.rollback()
        db.close()
