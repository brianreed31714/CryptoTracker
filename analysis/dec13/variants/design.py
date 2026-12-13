"""Generate inert candidate specifications. Never imports or calls a trading engine."""
import json
from pathlib import Path

BASE = "929020a9c87476bdfa7eb076c1b6f37afed48ce4"
RF, WL, EB = "Regime Filtered", "Whale Luna", "Early Breakout"
FACTORS = {
    RF: dict(breadth_pct=[8,12,16,20], consecutive_samples=[2,3],
             strictly_rising=[True], score_floor=[55,60,65,70],
             liquidity_usd=[20000,50000,100000]),
    WL: dict(weights_pct=[[50,35,10,5],[50,15,30,5],[70,22,0,8],[60,25,15,0]],
             omit_and_renormalize=["quant","whale","ai","social"]),
    EB: dict(confirmations=[2], score_floor=[62,68,74], stop_loss_pct=[4,5,6],
             max_hold_minutes=[30,45,60], risk_on_only=[True],
             volume_ratio_floor=[1.5], pullback_reacceleration=[True])
}

def registry():
    rows = []
    for family, factors in FACTORS.items():
        for name, values in factors.items():
            for i, value in enumerate(values,1):
                rows.append(dict(id=f"dec13.{family.lower().replace(' ', '_')}.{name}.{i}",
                                 control=family, change={name:value}))
    for k, gate in [(2,False),(3,False),(2,True),(3,True)]:
        rows.append(dict(id=f"dec13.consensus.{k}.gate{int(gate)}", control="Strict Baseline",
                         votes=[RF,WL,EB], min_votes=k, require_risk_on=gate))
    return dict(version=1, source="https://github.com/brianreed31714/CryptoTracker/issues/54#issuecomment-7676991678",
                reference_commit=BASE, status="design_only", execution_enabled=False,
                paper_only=True, automatic_promotion=False,
                weight_order=["quant","whale","ai","social"],
                expected_whale_weights_pct=[60,18,14,8],
                checkpoints_closed_positions=[30,100],
                unchanged_separate_study="Strategy16", arms=rows)

if __name__ == "__main__":
    Path(__file__).with_name("registry.json").write_text(json.dumps(registry(), indent=2)+"\n")
