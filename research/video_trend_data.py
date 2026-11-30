"""Public Coinbase candle collection and isolated paper/replay CLI. GET only; no credentials."""
from __future__ import annotations
from pathlib import Path
from datetime import datetime, timezone
from urllib.request import Request, urlopen
from urllib.parse import urlencode
import argparse, hashlib, json, os, time, uuid
from research.video_trend_lab import ASSETS, H, Bar, Market, Policy, PaperLab, canonical, implementation_hash
WORKSPACE = Path(__file__).resolve().parents[2]

def output_path(path):
    p = Path(path).resolve()
    allowed = (WORKSPACE / 'outputs').resolve()
    if p == allowed or allowed not in p.parents:
        raise ValueError('Output must be a dedicated workspace outputs subdirectory')
    p.mkdir(parents=True, exist_ok=True)
    return p

def save(path, value):
    temp = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    temp.write_text(json.dumps(value, indent=2, allow_nan=False), encoding='utf-8')
    os.replace(temp, path)

def parse_rows(rows, start, end, asof):
    if not isinstance(rows, list):
        raise ValueError('Candle list required')
    out = {}
    for row in rows:
        if not isinstance(row, list) or len(row) != 6 or type(row[0]) is not int:
            raise ValueError('Unexpected Coinbase candle schema')
        b = Bar(row[0], row[3], row[2], row[1], row[4], row[5])
        if not start <= b.start < end or b.end > asof - 60:
            continue
        if b.start in out and out[b.start] != b:
            raise ValueError('Conflicting duplicate candle')
        out[b.start] = b
    return out

def fetch(directory, asof, *, days=730):
    cache = directory / 'candles.json'
    data = json.loads(cache.read_text()) if cache.exists() else {a: [] for a in ASSETS}
    target = (asof - 60) // H * H
    archive = directory / 'sources'
    archive.mkdir(exist_ok=True)
    requests = 0
    for asset in ASSETS:
        existing = {r['start']: Bar(**r) for r in data[asset]}
        last = max((b.end for b in existing.values()), default=0)
        if last >= target:
            continue
        left = last - H if last else (target - days * 86400) // H * H
        while left < target:
            end = min(target, left + 275 * H)
            if requests >= 48:
                raise ValueError('Bounded public-data request budget exceeded')
            iso = lambda t: datetime.fromtimestamp(t, timezone.utc).isoformat()
            url = 'https://api.exchange.coinbase.com/products/' + asset + '/candles?' + urlencode(dict(granularity=H, start=iso(left), end=iso(end)))
            with urlopen(Request(url, headers={'User-Agent': 'TradingOps-paper-research/1.0'}), timeout=15) as response:
                raw = response.read(2000000)
            requests += 1
            payload = json.loads(raw)
            rows = parse_rows(payload, left, end, asof)
            sha = hashlib.sha256(raw).hexdigest()
            p = archive / (sha + '.json')
            if not p.exists():
                p.write_bytes(raw)
            save(archive / (sha + '-metadata.json'), dict(url=url, fetched_at=datetime.now(timezone.utc).isoformat(), sha256=sha, product=asset, source='COINBASE_EXCHANGE_PUBLIC', granularity=H))
            for stamp, b in rows.items():
                if stamp in existing and existing[stamp] != b:
                    raise ValueError('Provider revised an accepted historical candle')
                existing[stamp] = b
            left = end
            time.sleep(0.35)
        data[asset] = [__import__('dataclasses').asdict(existing[k]) for k in sorted(existing)]
    save(cache, data)
    return (Market(data, asof - 60), requests)

def timestamp(x):
    d = datetime.fromisoformat(x.replace('Z', '+00:00'))
    if d.tzinfo is None:
        raise ValueError('Timezone-aware timestamp required')
    return int(d.timestamp())

def baselines(market, start, end, policy):
    out = {}
    for a in ASSETS:
        rows = [b for b in market.data[a] if b.start >= start and b.end <= end]
        if rows:
            units = policy.notional / (rows[0].open * (1 + policy.slippage_bps / 10000))
            cash = policy.seed - policy.notional * (1 + policy.fee_bps / 10000)
            nav = cash + units * rows[-1].close * (1 - policy.slippage_bps / 10000) * (1 - policy.fee_bps / 10000)
            out[a] = dict(return_pct=100 * (nav / policy.seed - 1), basis='Same fixed notional held; remainder cash; modeled fees and liquidation', first_open=rows[0].start, last_close=rows[-1].end)
    return out

def main():
    p = argparse.ArgumentParser()
    p.add_argument('mode', choices=['collect', 'observe', 'replay'])
    p.add_argument('--directory', required=True)
    p.add_argument('--start', default='2025-11-30T00:00:00+00:00')
    p.add_argument('--fee-bps', type=float, default=60)
    a = p.parse_args()
    root = output_path(a.directory)
    now = int(datetime.now(timezone.utc).timestamp())
    policy = Policy(fee_bps=a.fee_bps)
    if a.mode in ('collect', 'observe'):
        market, count = fetch(root, now)
    else:
        market = Market(json.loads((root / 'candles.json').read_text()), now - 60)
        count = 0
    if a.mode == 'collect':
        print(json.dumps(dict(status='CLOSED_CANDLES_CAPTURED', rows={m: len(q) for m, q in market.data.items()}, requests=count)))
        return
    mode = 'PAPER' if a.mode == 'observe' else 'REPLAY'
    path = root / ('paper.sqlite3' if mode == 'PAPER' else 'replay-' + policy.identity[:12] + '-' + implementation_hash()[:12] + '.sqlite3')
    lab = PaperLab(path, policy, mode)
    start = timestamp(a.start)
    lab.advance(market, now, start=start)
    report = lab.report()
    if mode == 'REPLAY':
        report['baselines'] = baselines(market, start, report['asof_bar_end'], policy)
        report['validation_scope'] = 'Retrospective diagnostic with rules selected after observing published commentary; not out-of-sample proof'
    save(root / ('paper-latest.json' if mode == 'PAPER' else 'replay-' + policy.identity[:12] + '.json'), report)
    print(json.dumps(dict(status='PAPER_OBSERVATION_RECORDED' if mode == 'PAPER' else 'HISTORICAL_REPLAY_COMPLETE', asof_bar_end=report['asof_bar_end'], mode=mode, requests=count, books=report['books'], live_orders_possible=False)))
if __name__ == '__main__':
    main()
