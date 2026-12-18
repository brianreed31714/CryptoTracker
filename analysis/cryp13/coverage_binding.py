"""Consistency checks for diagnostic coverage. No authority or execution grant."""
from dataclasses import asdict
from hashlib import sha256
import os
from pathlib import Path
import re
from types import CodeType

from analysis.cryp13.fixture_evidence import digest, require
from analysis.cryp13.pilot import identity
from analysis.cryp13.regime_inputs import ARMS
from analysis.cryp13.screen import pilot_rows


def coverage_manifest(producer,lab,settings):
    """Compare the scoring functions actually used with the supplied lab bytes."""
    require(type(producer) is str and re.fullmatch("[0-9a-f]{64}",producer))
    path = Path(lab.__file__)
    raw = path.read_bytes()
    source = sha256(raw).hexdigest()
    require(source == lab._STRATEGY16_LAB_SOURCE_SHA256)
    code = compile(raw,str(path),"exec",dont_inherit=True)
    functions = {c.co_name:c for c in code.co_consts if isinstance(c,CodeType)}
    for name in ("_num","_features","_regime","_model_score","_model_safety_pass",
                 "_run_paper_research","run_paper_research"):
        fn = getattr(lab,name)
        require(fn.__globals__ is vars(lab) and fn.__code__ == functions[name])
    frozen = {key:row for key,row in pilot_rows().items() if key.startswith(
        ("dec13.regime_filtered.score_floor.","dec13.regime_filtered.liquidity_usd."))}
    require(len(frozen) == 7 and digest(frozen) == digest(ARMS))
    terms = {key:identity(row) for key,row in frozen.items()}
    # Keep unrelated process settings and credentials out of the evidence.
    names = set(re.findall(r'["\'](PAPER_[A-Z0-9_]+)["\']',raw.decode("utf-8-sig")))
    inputs = dict(environment={k:os.getenv(k) for k in names},
                  models={k:asdict(v) for k,v in lab.MODEL_SPECS.items()},
                  integrity={k:settings.get(k) for k in (
                      "EXECUTION_INTEGRITY_ENABLED","GECKOTERMINAL_ENABLED",
                      "EARLY_MIN_ROUNDTRIP_RETURN_PCT","NORMAL_MIN_ROUNDTRIP_RETURN_PCT",
                      "MIN_ROUNDTRIP_RETURN_PCT","EXEC_MAX_DEX_GECKO_DIVERGENCE_PCT",
                      "EXEC_REQUIRE_GECKO_PRICE","EXEC_ROUNDTRIP_SAMPLES",
                      "EXEC_ROUNDTRIP_SAMPLE_DELAY_SECONDS","EXEC_MAX_ROUNDTRIP_RETURN_PCT",
                      "EXEC_MAX_ROUNDTRIP_SAMPLE_SPREAD_PCT","EXEC_MAX_JUPITER_CONSENSUS_DIVERGENCE_PCT",
                      "EXEC_REQUIRE_JUPITER_PRICE_CONSENSUS")},
                  sizes={k:settings.get(k) for k in ("NORMAL_TRADE_SIZE_USDC","EARLY_ACCEL_TRADE_SIZE_USDC")})
    modules = ("coverage_binding","cycle_guard","paper_hook","producer_capture","quote_coverage",
               "regime_inputs","cycle_inputs","snapshot_join","fixture_evidence","pilot","screen")
    files = {k:sha256(Path(__file__).with_name(k+".py").read_bytes()).hexdigest() for k in modules}
    return dict(mode="PAPER_ONLY",batch="regime-seven-coverage-v2",producer_sha256=producer,
                lab_sha256=source,config_sha256=digest(inputs),modules_sha256=digest(files),
                terms_sha256=digest(terms))
