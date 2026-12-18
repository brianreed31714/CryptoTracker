"""Generate a non-executable, immutable review inventory for the frozen study."""
from hashlib import sha256
import json
from screen import HERE, ROOT, inputs, pinned, screen

REQUIREMENTS = {
    "breadth_pct": "complete universe, numerator, denominator and missing count",
    "consecutive_samples": "unbroken scheduled breadth samples, reset on gaps",
    "strictly_rising": "complete current and immediately preceding breadth samples",
    "score_floor": "frozen pre-allocation score and independent safety checks",
    "liquidity_usd": "as-of liquidity in USD with source timestamp",
    "weights_pct": "resolve quant versus composite balanced feature before scoring",
    "omit_and_renormalize": "resolve base feature identity before weight normalization",
    "confirmations": "consecutive eligible scheduled observations of identical mint",
    "stop_loss_pct": "preserve existing four percent stop and all independent limits",
    "max_hold_minutes": "preserve existing thirty minute maximum",
    "risk_on_only": "observed market flag from the same cycle",
    "volume_ratio_floor": "completed five-minute volume and twelve prior complete windows",
    "pullback_reacceleration": "three consecutive completed closes A>B and C>A",
    "votes": "all three same-cycle mint votes, quorum, gate and Strict Baseline exits",
}


def packet():
    source = ROOT / "published/daily/2026-12-16/main_book_equity.json"
    pinned(source.read_bytes().replace(b"\r\n", b"\n"), "1f3074c7c0a0f424cbc2833909d65e99ce31cd90")
    result = screen(*inputs())
    paths = set()
    for key, row in result["arms"].items():
        definition = row["definition"]
        field = next(iter(definition.get("change", {"votes": None})))
        row["required_evidence"] = REQUIREMENTS[field]
        row["definition_sha256"] = sha256(json.dumps(
            definition, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        row["proposed_names_only"] = [f"{key}/{leaf}" for leaf in
                                      ("state.json", "decisions.jsonl", "paper_ledger.jsonl")]
        paths.update(row["proposed_names_only"])
    if len(paths) != 117:
        raise ValueError("Namespace collision")
    result.update(runtime_observed=False, release="HOLD", order_route=None,
                  required_before_enrollment=["seven verified consecutive paired days",
                  "resolve exclusions and feature definitions", "frozen runtime and configuration",
                  "shared executable quotes, costs and risk constraints", "review and hosted CI",
                  "release authorization and rollback readiness"])
    return (json.dumps(result, indent=2, sort_keys=True) + "\n").encode()


if __name__ == "__main__":
    import sys
    sys.stdout.buffer.write(packet())
