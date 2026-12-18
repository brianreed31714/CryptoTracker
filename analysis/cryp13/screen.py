"""Offline eligibility screen only. Never imports the trading engine."""
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def pinned(data, oid):
    if hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest() != oid:
        raise ValueError("Frozen source mismatch")


def screen(registry, engine, book):
    pinned(registry, "6d1f451fcf6da6e6017c3149914b8f7fd337458f")
    pinned(engine, "48b5d8ae7b7eb01fc108193424959a3e43b48cd8")
    spec = json.loads(registry)
    coverage = book["coverage"]["paired_days_by_tolerance_seconds"]
    if any(coverage[k]["paired_days"] != 0 for k in ("60","120","300")):
        raise ValueError("Coverage changed. Reassess independently")
    return dict(paper_only=True, execution_enabled=False, paired_days=0,
                report_date=book["coverage"]["last"], arms=pilot_rows())


def pilot_rows():
    """Frozen definitions only. Comparative coverage stays in the historical screen."""
    registry = (HERE/"registry.json").read_bytes()
    pinned(registry, "6d1f451fcf6da6e6017c3149914b8f7fd337458f")
    spec = json.loads(registry)
    result = {}
    for arm in spec["arms"]:
        key = arm["id"]
        change = arm.get("change", {})
        parent = key.split(".")[1]
        if parent == "whale_luna":
            reason = "balanced_not_quant"
        elif parent == "consensus":
            reason = "same_mint_cycle_votes_unverified"
        elif change.get("score_floor") == {"regime_filtered":55,"early_breakout":62}[parent]:
            reason = "control_equivalent"
        elif change.get("stop_loss_pct") == 4 or change.get("max_hold_minutes") == 30:
            reason = "control_equivalent"
        elif "stop_loss_pct" in change or "max_hold_minutes" in change:
            reason = "widens_control_exit"
        else:
            reason = "requires_input_and_policy_validation"
        result[key] = dict(enabled=False, reason=reason, definition=arm)
    if len(result) != 39:
        raise ValueError("Roster mismatch")
    for row in result.values():
        row["definition_sha256"] = hashlib.sha256(json.dumps(
            row["definition"],sort_keys=True,separators=(",", ":")).encode()).hexdigest()
    return result


def inputs():
    return ((HERE/"registry.json").read_bytes(),
            (ROOT/"paper_research_lab_v11_10.py").read_bytes().replace(b"\r\n",b"\n"),
            json.loads((ROOT/"published/daily/2026-12-16/main_book_equity.json").read_bytes()))


if __name__ == "__main__":
    print(json.dumps(screen(*inputs()), sort_keys=True, indent=2))
