"""Run from root of a clean research checkout with Python 3.10+."""
import csv
import json
import math
import statistics
import random
import subprocess
from collections import defaultdict
from pathlib import Path

root = Path('published/daily')
tree = '36ab6f0269224af977a9a6ac0faa30828aec2605'
if subprocess.check_output(['git','rev-parse','HEAD:published/daily'],text=True).strip()!=tree or subprocess.check_output(['git','status','--porcelain','--',str(root)]):
    raise ValueError('Use the original clean evidence tree')
samples = defaultdict(list)
snapshots = {}
seen = set()
for day in sorted(root.glob('2026-*')):
    manifest = json.loads((day/'manifest.json').read_text())
    if manifest['report_date']!=day.name:
        raise ValueError(day)
    for cohort in ('paper','shadow','equity'):
        name = 'model_equity.csv' if cohort=='equity' else cohort+'_trades.csv'
        if cohort=='equity' and day.name not in ('2026-12-05','2026-12-09'):
            continue
        with (day/'raw'/name).open(encoding='utf-8-sig',newline='') as source:
            rows = list(csv.DictReader(source))
        if len(rows)!=manifest['files'][name]:
            raise ValueError((day,name))
        for row in rows:
            if day.name!=row['date'] or day.name!=row['timestamp'][:10]:
                raise ValueError(day)
            model = row['model']
            if cohort=='equity':
                snapshots.setdefault(day.name,{})[model]=row
            elif row['action']=='SELL':
                key=(cohort,model,row['timestamp'],row['token_address'],row['entry_time'])
                if key in seen or not row['token_address']:
                    raise ValueError((day,model))
                seen.add(key)
                value=float(row['net_return_pct'])
                if not math.isfinite(value):
                    raise ValueError(day)
                samples[cohort,model].append((row['token_address'],value))
start,end=snapshots.values()
if set(start)!=set(end) or len(end)!=15:
    raise ValueError('book coverage')
for data in (start,end):
    if len({r['timestamp'] for r in data.values()})!=1:
        raise ValueError('asynchronous snapshot')
def balance(r):
    return 15+float(r['realized_pnl'])
a,b=[sum(map(balance,data.values())) for data in (start,end)]
print(f"""# Paper evidence through December 9

Run `python3 analysis/dec13/reconcile.py` from this research commit. Input [daily tree](https://github.com/brianreed31714/CryptoTracker/tree/929020a9c87476bdfa7eb076c1b6f37afed48ce4/published/daily) `{tree}`.

## Realized balances

Last shared samples {next(iter(start.values()))['timestamp']} and {next(iter(end.values()))['timestamp']} Pacific. USD 15 seed per book plus cumulative realized P&L. Across 15 books USD {a:.4f} to {b:.4f}, {(b/a-1)*100:+.4f}%, four-calendar-day geometric proxy {((b/a)**0.25-1)*100:+.4f}% per day, {((b/a)**0.25-1)*100-1:+.4f} pp versus +1%. Since seed {(b/225-1)*100:+.4f}%. Missing boundary quotes prevent a portfolio ROI or target verdict.

Book | Closed cumulative | Recovered SELL rows | Inception % | Dec 5–9 %
---|---:|---:|---:|---:""".rstrip())
for m,r in sorted(end.items()):
    print(f"{m} | {r['completed']} | {len(samples['paper',m])} | {(balance(r)/15-1)*100:+.3f} | {(balance(r)/balance(start[m])-1)*100:+.3f}")
print("""
Strategy16 remains separate. No dedicated ledger here. Novelty Probe has no completed sample. [All new arms](variants/registry.json) have unavailable outcomes pending enrollment.

## Exit diagnostics

62 published dates Oct 1–Dec 9. Missing dates include Dec 8. Checked manifest counts, row dates, unique close keys and finite returns. Counts alone cannot prove source completeness. Terminal SELL only, including staged totals once. Paper uses logged simulated net percent. Shadow uses unpriced marks even though stored in net_return_pct. No pooling across rows of this table. Drop the mint with largest sum of sampled returns for sensitivity. Intervals are descriptive 2.5th and 97.5th percentiles of 2,000 whole-mint bootstrap means, conditional on observed dates. They omit day dependence and selection effects. Equal exit weights, mixed historical versions, incomplete coverage and dependent observations preclude inference or promotion.

Cohort | Model | Exits | Mints | Win % | Mean % | Median % | Mean ex best mint % | Mint interval %
---|---|---:|---:|---:|---:|---:|---:|---:""")
for (kind,m),rows in sorted(samples.items()):
    if not rows:
        continue
    totals=defaultdict(float)
    for mint,v in rows:
        totals[mint]+=v
    counts=defaultdict(int)
    for mint,_ in rows:
        counts[mint]+=1
    rng=random.Random(kind+'/'+m)
    mints=sorted(totals)
    draws=[]
    for _ in range(2000):
        batch=rng.choices(mints,k=len(mints))
        draws.append(sum(totals[k] for k in batch)/sum(counts[k] for k in batch))
    draws.sort()
    interval=f'{draws[49]:+.3f} to {draws[1949]:+.3f}' if len(mints)>1 else 'NA'
    best=max(totals,key=totals.get)
    rest=[v for mint,v in rows if mint!=best]
    sensitivity=f'{statistics.mean(rest):+.3f}' if rest else 'NA'
    values=[v for _,v in rows]
    print(f'{kind} | {m} | {len(rows)} | {len(totals)} | {100*sum(v>0 for v in values)/len(rows):.1f} | {statistics.mean(values):+.3f} | {statistics.median(values):+.3f} | {sensitivity} | {interval}')

print("""
## Stop arithmetic replay

Run `python -B analysis/dec13/replay_stops.py /path/to/clean/combined/checkout` against [the combined candidate](https://github.com/brianreed31714/CryptoTracker/commit/91c169381bbf24b44c76d79822aacfe5d9340757) and compare stdout to [stops.csv](stops.csv). Receipts cover replayed public-format extracts only. Original host watermarks cannot be recovered from these files. Historical rows use the candidate's configured thresholds for comparison. The published sample contains 201 STOP exits, 200 arithmetic matches and one without a positive quote label. Net losses exceeded those thresholds on 28/55 Balanced EV, 28/39 Runner Hunter and 90/107 DIY Whale exits. Missing timestamps prevent quote-age or execution attribution. Blank cells reflect unavailable coverage.""")
