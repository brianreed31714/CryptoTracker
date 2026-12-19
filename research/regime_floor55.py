"""One optional paper book. The original lab and Strategy16 own their own cycle."""
from dataclasses import asdict, replace
from functools import lru_cache
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import json
import math
import os
from pathlib import Path
import sys
from time import monotonic

import paper_research_lab_v11_10 as main

ID = "dec13.regime_filtered.score_floor.1"
SOURCE = sha256(Path(__file__).read_bytes()).hexdigest()


@lru_cache(maxsize=1)
def _book(directory):
    # The lab uses module-level paths and models. Give the same source a private
    # namespace so the original globals, study observer and alert stream never change.
    spec = spec_from_file_location(__name__ + "._book", main.__file__)
    book = module_from_spec(spec)
    sys.modules[spec.name] = book
    spec.loader.exec_module(book)
    if book._STRATEGY16_LAB_SOURCE_SHA256 != main._STRATEGY16_LAB_SOURCE_SHA256:
        raise ValueError("Loaded lab changed")
    book.MODEL_SPECS = {ID: replace(main.MODEL_SPECS["regime_filtered"], threshold=55)}
    book.DATA_DIR = directory
    for name in ("STATE_FILE", "OBS_FILE", "DECISION_FILE", "TRADE_FILE",
                 "SHADOW_TRADE_FILE", "EQUITY_FILE"):
        setattr(book, name, directory / getattr(book, name).name)

    # No experimental arms or extra raw-mark shadow positions in this book.
    book._bool_env = lambda key, default=True: (
        key != "PAPER_SHADOW_EXPERIMENTS_ENABLED" and main._bool_env(key, default))
    book._add_shadow_positions = lambda *args, **kwargs: None
    load, save, close = book._load_state, book._save_state, book._close_position
    identity = dict(spec=asdict(book.MODEL_SPECS[ID]), lab_sha256=book._STRATEGY16_LAB_SOURCE_SHA256,
                    helper_sha256=SOURCE)

    def load_book(seed):
        if not book.STATE_FILE.exists():
            if any(directory.glob("*.csv")):
                raise ValueError("Missing state for existing floor55 ledger")
            return load(seed)
        state = json.loads(book.STATE_FILE.read_text(encoding="utf-8"))
        if set(state["models"]) != {ID} or any(state.get(k) != v for k, v in identity.items()):
            raise ValueError("Floor55 book or configuration mismatch")
        return state

    def settle(name, model, position, price, reason, now, *, exit_value_usdc, exit_quote_status):
        # The parent applies its estimated round-trip cost when proceeds are absent.
        # Keep the mark explicitly labeled and leave executable proceeds blank.
        if exit_value_usdc is None or not math.isfinite(float(exit_value_usdc)):
            if not math.isfinite(price) or price <= 0:
                raise ValueError("No valid exit mark")
            return close(name, model, position, price, reason, now, None, "MARK_FALLBACK")
        return close(name, model, position, price, reason, now, exit_value_usdc, exit_quote_status)

    book._load_state = load_book
    book._save_state = lambda state: save({**state, **identity})
    book._close_position = settle
    return book


def run_with_floor55(candidates, settings, **kwargs):
    """Run controls once. Only the controls can invoke the supplied providers."""
    if settings.get("LIVE_TRADING") is not False or os.getenv("PAPER_REGIME_FLOOR55_ENABLED") != "1":
        return main.run_paper_research(candidates, settings, **kwargs)
    cache = {}
    missing = set()
    staged = None
    failure = None

    def record(lookup, key):
        def observed(*args):
            nonlocal failure
            value = lookup(*args)
            # Decide while the actual shared quote is current. An unrelated
            # first quote can precede the exact token/size needed by this book.
            try:
                requested = key(*args)
                cache[requested] = monotonic(), value
                if failure is None and (staged is None or requested in missing):
                    evaluate()
            except Exception as exc:
                # A private book error must never invalidate a control quote.
                failure = exc
            return value
        return observed

    keys = {
        "price_lookup": lambda token: ("price", token),
        "integrity_lookup": lambda c, size: ("entry", c.get("token_address"), size),
        "exit_value_lookup": lambda p: ("exit", p.get("token_address"), p.get("entry_token_raw")),
    }
    for name, key in keys.items():
        if kwargs.get(name) is not None:
            kwargs[name] = record(kwargs[name], key)

    def fresh(key):
        item = cache.get(key)
        if item and monotonic() - item[0] <= 30:
            return item[1]
        missing.add(key)
        return None

    def entry(c, size):
        quote = fresh(keys["integrity_lookup"](c, size))
        if (not quote or quote.get("passed") is not True
                or not math.isfinite(main._num(quote.get("worst_roundtrip_pct")))
                or not quote.get("samples")
                or not all(main._num(s.get("token_raw")) > 0 for s in quote["samples"])):
            return {"error": "no_current_passing_quote"}
        return quote

    def evaluate():
        nonlocal staged
        missing.clear()
        book = _book(main.DATA_DIR / ID)
        # Only the private module buffers writes. Each retry starts from
        # committed state, replacing the entire provisional decision.
        rows, states = [], []
        append, save = book._append_csv, book._save_state
        try:
            book._append_csv = lambda path, row: rows.append((path, row))
            book._save_state = states.append
            book._run_paper_research(
                [dict(c) for c in candidates], settings,
                price_lookup=lambda token: fresh(("price", token)),
                integrity_lookup=entry,
                exit_value_lookup=lambda pos: fresh(keys["exit_value_lookup"](pos)),
                data_quality=kwargs.get("data_quality"),
            )
        finally:
            book._append_csv, book._save_state = append, save
        state, = states
        if set(state["models"]) != {ID}:
            raise ValueError("Expected one isolated floor55 model")
        staged = book, rows, state

    result = main.run_paper_research(candidates, settings, **kwargs)
    if not result.get("models"):
        return result
    try:
        if failure is not None:
            raise failure
        if staged is None:
            evaluate()
        book, rows, state = staged
        for path, row in rows:
            book._append_csv(path, row)
        book._save_state(state)
        result[ID] = {"status": "EVALUATED"}
    except Exception as exc:
        result[ID] = {"status": "FAILED", "error": type(exc).__name__}
        print(f"  PAPER {ID} FAILED: {type(exc).__name__}")
    return result
