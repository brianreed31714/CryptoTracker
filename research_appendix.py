import json,sqlite3,contextlib,math,re
from pathlib import Path
from datetime import datetime,timezone,timedelta
from zoneinfo import ZoneInfo
SPOT_IDS=('video_trend_reclaim','video_breakout_retest','video_strength_rotation')

def spot_rows(root,day,asof):
    missing=[dict(id=k,status='Blocked',coverage='No verified cutoff snapshot') for k in SPOT_IDS]
    if asof.utcoffset() is None:return missing
    folder=Path(root)/'video_strategy_Ehi_nc7BNd8'/'paper-lab'
    cut=datetime.fromisoformat(day+'T16:00:00').replace(tzinfo=ZoneInfo('America/Los_Angeles'))
    prior=(cut-timedelta(days=1)).timestamp()
    limit=min(cut.timestamp(),asof.timestamp())
    try:
        meta=json.loads((folder/'paper-latest.json').read_text(encoding='utf-8'))
        if meta['paper_only'] is not True or meta['live_orders_possible'] is not False:return missing
        seed=float(meta['policy']['seed'])
        if not math.isfinite(seed) or seed<=0:return missing
        with contextlib.closing(sqlite3.connect((folder/'paper.sqlite3').resolve().as_uri()+'?mode=ro',uri=True,timeout=1)) as db:
            db.execute('pragma query_only=1')
            db.execute('begin')
            s=json.loads(db.execute('select body from state').fetchone()[0])
            if s['mode']!='PAPER' or any(s[k]!=meta[k] for k in ('registered_at','observed_at','policy_hash','implementation_hash')):return missing
            end=s['watermark']
            identity={key:s[key] for key in ('policy_hash','implementation_hash')}
            if not all(re.fullmatch('[0-9a-fA-F]{64}',v) for v in identity.values()):return missing
            if not s['registered_at']<end<=s['observed_at']<=limit or end!=meta['asof_bar_end']:return missing
            if limit-end>=21600:return missing
            out=[]
            for k in SPOT_IDS:
                b=s['books'][k]
                series=db.execute('select bar_end,nav from snapshots where model=? order by bar_end',(k,)).fetchall()
                if not series or series[-1]!=(end,b['nav']) or any(not math.isfinite(n) or n<0 for t,n in series):return missing
                if any(v[0]-u[0]!=21600 for u,v in zip(series,series[1:])):return missing
                sales=[json.loads(x[0]) for x in db.execute("select body from events where kind='SELL' and model=?",(k,))]
                if len(sales)!=b['closes'] or any(x['observed_at']>limit for x in sales):return missing
                nav=b['nav']
                days=(end-s['registered_at'])/86400
                growth=100*math.expm1(math.log(nav/seed)/days) if days>=1 and nav>0 else None
                opening=next((n for t,n in series if t==prior),None)
                daily=100*(nav/opening-1) if opening and end==cut.timestamp() else None
                wins=sum(max(0,x['pnl']) for x in sales)
                loss=sum(max(0,-x['pnl']) for x in sales)
                if not math.isclose(wins-loss,b['realized_pnl'],abs_tol=1e-7):return missing
                out.append(dict(id=k,status='Collecting' if limit-end<21600 else 'Blocked',coverage=datetime.fromtimestamp(end,timezone.utc).isoformat(),bars=len(series),daily=daily,inception=100*(nav/seed-1),geometric=growth,gap=None if growth is None else 1-growth,closes=len(sales),realized=b['realized_pnl'],drawdown=b['max_drawdown_pct'],expectancy=(wins-loss)/len(sales) if sales else None,pf=wins/loss if loss else None))
            for row in out:row.update(identity)
            return out
    except (ValueError,TypeError,KeyError,IndexError,OSError,sqlite3.Error,ArithmeticError):
        return missing

from html import escape
DESIGNS = [["dec13.regime_filtered.breadth_pct.1","Regime Filtered"],["dec13.regime_filtered.breadth_pct.2","Regime Filtered"],["dec13.regime_filtered.breadth_pct.3","Regime Filtered"],["dec13.regime_filtered.breadth_pct.4","Regime Filtered"],["dec13.regime_filtered.consecutive_samples.1","Regime Filtered"],["dec13.regime_filtered.consecutive_samples.2","Regime Filtered"],["dec13.regime_filtered.strictly_rising.1","Regime Filtered"],["dec13.regime_filtered.score_floor.1","Regime Filtered"],["dec13.regime_filtered.score_floor.2","Regime Filtered"],["dec13.regime_filtered.score_floor.3","Regime Filtered"],["dec13.regime_filtered.score_floor.4","Regime Filtered"],["dec13.regime_filtered.liquidity_usd.1","Regime Filtered"],["dec13.regime_filtered.liquidity_usd.2","Regime Filtered"],["dec13.regime_filtered.liquidity_usd.3","Regime Filtered"],["dec13.whale_luna.weights_pct.1","Whale Luna"],["dec13.whale_luna.weights_pct.2","Whale Luna"],["dec13.whale_luna.weights_pct.3","Whale Luna"],["dec13.whale_luna.weights_pct.4","Whale Luna"],["dec13.whale_luna.omit_and_renormalize.1","Whale Luna"],["dec13.whale_luna.omit_and_renormalize.2","Whale Luna"],["dec13.whale_luna.omit_and_renormalize.3","Whale Luna"],["dec13.whale_luna.omit_and_renormalize.4","Whale Luna"],["dec13.early_breakout.confirmations.1","Early Breakout"],["dec13.early_breakout.score_floor.1","Early Breakout"],["dec13.early_breakout.score_floor.2","Early Breakout"],["dec13.early_breakout.score_floor.3","Early Breakout"],["dec13.early_breakout.stop_loss_pct.1","Early Breakout"],["dec13.early_breakout.stop_loss_pct.2","Early Breakout"],["dec13.early_breakout.stop_loss_pct.3","Early Breakout"],["dec13.early_breakout.max_hold_minutes.1","Early Breakout"],["dec13.early_breakout.max_hold_minutes.2","Early Breakout"],["dec13.early_breakout.max_hold_minutes.3","Early Breakout"],["dec13.early_breakout.risk_on_only.1","Early Breakout"],["dec13.early_breakout.volume_ratio_floor.1","Early Breakout"],["dec13.early_breakout.pullback_reacceleration.1","Early Breakout"],["dec13.consensus.2.gate0","Strict Baseline"],["dec13.consensus.3.gate0","Strict Baseline"],["dec13.consensus.2.gate1","Strict Baseline"],["dec13.consensus.3.gate1","Strict Baseline"]]
REGISTRY_COMMIT = '67b2f9b1fea9ff6345df586832fcd83a56a8445a'
REGISTRY_BLOB = '6d1f451fcf6da6e6017c3149914b8f7fd337458f'

def research_snapshot(root,day,asof):
    if day < '2026-12-13':
        return None
    return dict(registry_commit=REGISTRY_COMMIT,registry_blob=REGISTRY_BLOB,
                main_book_loaded_config_sha256=None,spots=spot_rows(root,day,asof),
                designs=[dict(id=k,control=c,status='Design only',enrolled=False) for k,c in DESIGNS])

def study_table(facts,as_html):
    sample=facts.get('research_snapshot')
    if not sample:
        return ''
    def fmt(x):
        return 'N/A' if x is None else f'{x:.4f}'
    def table(rows):
        if as_html:
            return '<table>'+''.join('<tr>'+''.join('<td>'+escape(v)+'</td>' for v in row)+'</tr>' for row in rows)+'</table>'
        return '\n'.join('| '+' | '.join(row)+' |' for row in [rows[0],['---']*len(rows[0]),*rows[1:]])
    def title(s):
        return '<h2>'+escape(s)+'</h2>' if as_html else '## '+s
    def note(s):
        return '<p>'+escape(s)+'</p>' if as_html else s
    spots=[['Spot ID','Status','UTC through','Bars','Day %','Since start %','Geo %/day','Gap pp','Closes','Realized P&L','Max DD %','Expectancy','PF']]
    for r in sample['spots']:
        spots.append([r['id'],r['status'],r['coverage'],str(r.get('bars','N/A'))]+
                     [fmt(r.get(k)) for k in ('daily','inception','geometric','gap')]+
                     [str(r.get('closes','N/A'))]+[fmt(r.get(k)) for k in ('realized','drawdown','expectancy','pf')])
    designs=[['Design ID','Parent or benchmark','Lifecycle','Evidence','Returns and trade metrics']]
    for r in sample['designs']:
        designs.append([r['id'],r['control'],r['status'],'No enrollment','N/A'])
    identity=[]
    if 'main_book_loaded_config_sha256' in sample and sample['main_book_loaded_config_sha256'] is None:
        identity.append(note('Loaded configuration for the 15 main paper models — N/A. Ledger hashes identify the data only.'))
    return '\n\n'.join([*identity,title('Three separate spot studies'),
        note('Cash benchmark. Modeled six-hour candle liquidation estimates. Daily ROI requires matching cutoff bars. Other metrics cover the study through the indicated bar. Gap is 1% minus geometric daily return, in percentage points.'),
        table(spots),
        note('Spot policy and implementation hashes — '+', '.join(
            sorted({r.get('policy_hash','N/A')+' / '+r.get('implementation_hash','N/A') for r in sample['spots']}))),
        title('39 research designs'),
        note('Registry #64 at '+sample['registry_commit'][:12]+' dated Dec 13, 2026. No prospective samples. N/A covers daily and inception ROI, geometric daily return, target gap, closes, P&L, drawdown, expectancy and profit factor. Missing counts do not mean zero trades.'),
        note('Configuration source: analysis/dec13/variants/registry.json (Git blob '+sample.get('registry_blob','N/A')+').'),
        table(designs)])
