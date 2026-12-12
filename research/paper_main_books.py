"""Read-only normalization for the 15 main paper models, excluding shadow studies."""
from math import isfinite

from research.paper_liquidation_mtm import finite_number, positive_raw_amount

MAIN_BOOKS = (
    "anti_chase", "balanced_ev", "diy_whale", "early_breakout", "extended_probe",
    "fast_exit", "flow_breakout", "low_friction", "novelty_probe", "patient_runner",
    "regime_filtered", "runner_hunter", "staged_runner", "strict_baseline", "whale_luna",
)


def normalize_books(models):
    """Return private quote inputs. Reject incomplete coverage before any requests."""
    if not isinstance(models, dict) or set(models) != set(MAIN_BOOKS):
        raise ValueError("BOOK_SET_MISMATCH")
    return {name: _normalize(name, models[name]) for name in MAIN_BOOKS}


def _normalize(name, model):
    if not isinstance(model, dict) or "position" not in model:
        raise ValueError("MISSING_POSITION_STATE")
    seed = finite_number(model.get("starting_equity"))
    closed = finite_number(model.get("realized_pnl"))
    if seed is None or seed <= 0 or closed is None or not isfinite(seed + closed) or seed + closed < 0:
        raise ValueError("INVALID_LEDGER")
    out = dict(starting_equity=seed, realized_pnl=closed, position=None)
    pos = model["position"]
    if pos is None:
        return out
    if not isinstance(pos, dict):
        raise ValueError("INVALID_POSITION")
    size = finite_number(pos.get("size_usdc"))
    raw = positive_raw_amount(pos.get("entry_token_raw"))
    mint = pos.get("token_address")
    if (not isinstance(mint, str) or not mint.strip() or not raw
            or size is None or not 0 < size <= seed + closed):
        raise ValueError("INVALID_PROVENANCE")
    fraction = finite_number(pos.get("remaining_fraction", 1))
    partial = finite_number(pos.get("staged_realized_pnl", 0))
    if fraction is None or not 0 < fraction <= 1 or partial is None:
        raise ValueError("INVALID_STAGE")
    if fraction < 1:
        if name != "staged_runner" or "staged_realized_pnl" not in pos or raw > 2**53:
            raise ValueError("UNVERIFIED_STAGE")
        # Mirror the producer's integer truncation. The model books partial
        # gains only at final close, so add them only while still open.
        raw = int(raw * fraction)
        size *= fraction
        closed += partial
        if not raw or size <= 0 or not isfinite(seed + closed) or seed + closed < size:
            raise ValueError("INVALID_REMAINDER")
    elif partial != 0:
        raise ValueError("INCONSISTENT_STAGE")
    out.update(realized_pnl=closed, position=dict(
        token_address=mint, entry_token_raw=raw, size_usdc=size))
    return out
