"""Signer-free, closed-candle research. All fills are OHLC assumptions, never executions."""
from __future__ import annotations
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from bisect import bisect_right
from pathlib import Path
import hashlib, json, math, sqlite3
from contextlib import contextmanager
H = 21600
DAY = 86400
WEEK = 7 * DAY
ASSETS = ('BTC-USD', 'ETH-USD', 'SOL-USD')
MODELS = ('video_trend_reclaim', 'video_breakout_retest', 'video_strength_rotation')

def canonical(x):
    return json.dumps(x, sort_keys=True, separators=(',', ':'), allow_nan=False)

def digest(x):
    return hashlib.sha256(canonical(x).encode()).hexdigest()

def number(x):
    if isinstance(x, bool):
        raise ValueError('Boolean number')
    v = float(x)
    if not math.isfinite(v):
        raise ValueError('Nonfinite amount')
    return v

@dataclass(frozen=True)
class Bar:
    start: int
    open: float
    high: float
    low: float
    close: float
    volume: float

    def __post_init__(self):
        if type(self.start) is not int or self.start % H:
            raise ValueError('Misaligned UTC six-hour candle')
        for k in ('open', 'high', 'low', 'close', 'volume'):
            object.__setattr__(self, k, number(getattr(self, k)))
        if min(self.open, self.high, self.low, self.close) <= 0 or self.volume < 0 or (not self.low <= min(self.open, self.close) <= max(self.open, self.close) <= self.high):
            raise ValueError('Invalid OHLCV')

    @property
    def end(self):
        return self.start + H

@dataclass(frozen=True)
class Policy:
    seed: float = 1000.0
    notional: float = 60.0
    fee_bps: float = 60.0
    slippage_bps: float = 10.0
    max_hold_bars: int = 28
    version: str = 'video-outline-v1'

    def __post_init__(self):
        for k in ('seed', 'notional', 'fee_bps', 'slippage_bps'):
            object.__setattr__(self, k, number(getattr(self, k)))
        if not 0 < self.notional <= self.seed or not 0 <= self.fee_bps < 10000 or (not 0 <= self.slippage_bps < 10000) or (self.notional * (1 + self.fee_bps / 10000) > self.seed):
            raise ValueError('Invalid virtual capital/cost policy')
        if type(self.max_hold_bars) is not int or self.max_hold_bars <= 0 or self.version != 'video-outline-v1':
            raise ValueError('Invalid hold/policy version')

    @property
    def identity(self):
        return digest(asdict(self))

def ema(values, period):
    if len(values) < period:
        return []
    out = [sum(values[:period]) / period]
    for v in values[period:]:
        out.append(out[-1] + 2 / (period + 1) * (v - out[-1]))
    return out

def week_start(t):
    d = datetime.fromtimestamp(t, timezone.utc)
    return (t // DAY - d.weekday()) * DAY

class Market:

    def __init__(self, data, asof):
        if set(data) != set(ASSETS):
            raise ValueError('Fixed same-venue universe required')
        if type(asof) is not int:
            raise ValueError('UTC epoch required')
        self.data = {}
        self.ends = {}
        self.by_start = {}
        for asset, rows in data.items():
            bars = [b if isinstance(b, Bar) else Bar(**b) for b in rows]
            if any((b.end > asof for b in bars)):
                raise ValueError('Unclosed/future candle supplied')
            if any((a.start >= b.start for a, b in zip(bars, bars[1:]))):
                raise ValueError('Unsorted/duplicate candles')
            self.data[asset] = bars
            self.ends[asset] = [b.end for b in bars]
            self.by_start[asset] = {b.start: b for b in bars}

    def window(self, asset, t, n):
        i = bisect_right(self.ends[asset], t)
        q = self.data[asset][max(0, i - n):i]
        return q if len(q) == n and q[-1].end == t and all((b.start - a.start == H for a, b in zip(q, q[1:]))) else []

    def daily(self, asset, t, n=35):
        end = t // DAY * DAY
        out = []
        for day in range(end - n * DAY, end, DAY):
            q = [self.by_start[asset].get(day + i * H) for i in range(4)]
            if any((b is None or b.end > t for b in q)):
                return []
            out.append(q[-1].close)
        return out

    def trend(self, asset, t):
        q = self.daily(asset, t)
        v = ema(q, 21)
        return bool(len(v) >= 2 and q[-1] > v[-1] > v[-2])

    def atr(self, asset, t):
        q = self.window(asset, t, 15)
        return sum((max(b.high - b.low, abs(b.high - a.close), abs(b.low - a.close)) for a, b in zip(q, q[1:]))) / 14 if q else None

    def monday_high(self, asset, t):
        start = week_start(t)
        if t < start + DAY:
            return None
        q = [self.by_start[asset].get(start + i * H) for i in range(4)]
        return max((b.high for b in q)) if all(q) else None

    def strength(self, asset, t):
        end = week_start(t)
        ratios = []
        for finish in range(end - 8 * WEEK, end + 1, WEEK):
            for symbol in (asset, 'BTC-USD'):
                if any((self.by_start[symbol].get(s) is None for s in range(finish - WEEK, finish, H))):
                    return None
            a = self.by_start[asset][finish - H]
            b = self.by_start['BTC-USD'][finish - H]
            if a.end > t or b.end > t:
                return None
            ratios.append(a.close / b.close)
        v = ema(ratios, 8)
        if len(v) < 2:
            return None
        return dict(week=end, qualified=ratios[-1] > v[-1] > v[-2] and ratios[-1] > max(ratios[-5:-1]), score=ratios[-1] / ratios[-5] - 1)

    def prefix(self, t):
        return digest({a: [asdict(b) for b in self.data[a] if b.end <= t] for a in ASSETS})

def retest(armed, bar, prior_high, atr, trend):
    """A breakout and retest must occur on different completed candles."""
    if not trend:
        return (None, None)
    if armed:
        age = (bar.end - armed['end']) // H
        level = armed['level']
        if 1 <= age <= 3 and level - 0.5 * atr <= bar.low <= level + 0.25 * atr and (bar.close > level) and (bar.close > bar.open):
            return (None, dict(stop=level - atr, level=level))
        if age > 3 or bar.close < level - 0.5 * atr:
            armed = None
    if armed is None and bar.close > prior_high + 0.1 * atr:
        armed = dict(level=prior_high, end=bar.end)
    return (armed, None)

def candidates(model, market, t, book):
    if not market.trend('BTC-USD', t):
        book['armed'] = {}
        return ([], 'BTC_TREND_NOT_CONFIRMED')
    found = []
    for asset in ASSETS:
        q = market.window(asset, t, 21)
        atr = market.atr(asset, t)
        if not q or not atr or (not market.trend(asset, t)):
            book['armed'].pop(asset, None)
            continue
        b = q[-1]
        score = b.close / q[0].close - 1
        stop = b.close - 1.5 * atr
        why = None
        if model == 'video_trend_reclaim':
            level = market.monday_high(asset, t)
            if level and q[-2].close <= level < b.close and (b.close - level <= atr):
                why = 'COMPLETED_MONDAY_HIGH_RECLAIM'
        elif model == 'video_breakout_retest':
            armed, hit = retest(book['armed'].get(asset), b, max((x.high for x in q[:-1])), atr, True)
            if armed:
                book['armed'][asset] = armed
            else:
                book['armed'].pop(asset, None)
            if hit:
                stop = hit['stop']
                why = 'PRIOR_BREAKOUT_RETEST_HELD'
        elif model == 'video_strength_rotation' and asset != 'BTC-USD':
            strength = market.strength(asset, t)
            if strength and strength['qualified'] and (strength['week'] != book.get('rotation_week')):
                why = 'COMPLETED_WEEK_RELATIVE_STRENGTH'
                score = strength['score']
        if why and 0 < stop < b.close:
            found.append(dict(asset=asset, close=b.close, stop=stop, atr=atr, score=score, reason=why, signal_end=t))
    return (sorted(found, key=lambda x: (-x['score'], x['asset'])), 'NO_CONFIRMED_SETUP')

def empty_book(policy, t):
    return dict(cash=policy.seed, position=None, pending=None, armed={}, rotation_week=week_start(t), peak=policy.seed, max_drawdown_pct=0.0, closes=0, wins=0, losses=0, realized_pnl=0.0, nav=policy.seed, last_exit=None)

def sell(book, bar, raw, reason, policy, t, emit):
    pos = book['position']
    price = raw * (1 - policy.slippage_bps / 10000)
    gross = pos['quantity'] * price
    fee = gross * policy.fee_bps / 10000
    proceeds = gross - fee
    pnl = proceeds - pos['cost']
    book['cash'] += proceeds
    book['realized_pnl'] += pnl
    book['closes'] += 1
    book['wins'] += int(pnl > 0)
    book['losses'] += int(pnl < 0)
    book['position'] = None
    book['pending'] = None
    book['last_exit'] = t
    emit('SELL', dict(asset=pos['asset'], model_price=raw, adjusted_price=price, fee=fee, pnl=pnl, reason=reason, effective_bar=bar.start))

def step(model, book, market, t, policy, observed_at, allow_new=True):
    events = []

    def emit(kind, value):
        events.append(dict(kind=kind, model=model, bar_end=t, observed_at=observed_at, basis='OHLC_MODELED_NOT_EXECUTED', **value))
    pending = book['pending']
    pos = book['position']
    if pending and pending['target_start'] < t - H:
        book['pending'] = None
        emit('CANCEL', dict(reason='MISSING_TARGET_BAR'))
    pending = book['pending']
    if pending and pending['target_start'] == t - H:
        bar = market.by_start[pending['asset']].get(t - H)
        if bar is None:
            book['pending'] = None
            emit('CANCEL', dict(reason='MISSING_TARGET_BAR'))
        elif pending['side'] == 'SELL':
            if pos:
                sell(book, bar, bar.open, 'DELAYED_TREND_EXIT', policy, t, emit)
        else:
            price = bar.open * (1 + policy.slippage_bps / 10000)
            fee = policy.notional * policy.fee_bps / 10000
            cost = policy.notional + fee
            if price <= pending['stop'] or abs(bar.open - pending['close']) > pending['atr'] or cost > book['cash']:
                emit('CANCEL', dict(reason='GAP_INVALIDATION_OR_CAPITAL'))
            else:
                risk = price - pending['stop']
                book['cash'] -= cost
                book['position'] = dict(asset=pending['asset'], quantity=policy.notional / price, cost=cost, entry=price, stop=pending['stop'], target=price + 2 * risk, risk=risk, entry_start=bar.start)
                if model == 'video_strength_rotation':
                    book['rotation_week'] = week_start(t)
                emit('BUY', dict(asset=pending['asset'], adjusted_price=price, quantity=policy.notional / price, fee=fee, effective_bar=bar.start, signal_end=pending['signal_end']))
            book['pending'] = None
    pos = book['position']
    if pos:
        bar = market.by_start[pos['asset']].get(t - H)
        if bar:
            if bar.open <= pos['stop']:
                sell(book, bar, bar.open, 'STOP_GAP', policy, t, emit)
            elif bar.low <= pos['stop']:
                sell(book, bar, pos['stop'], 'STOP_FIRST_IF_AMBIGUOUS', policy, t, emit)
            elif bar.high >= pos['target']:
                sell(book, bar, pos['target'], 'TARGET', policy, t, emit)
            elif (bar.end - pos['entry_start']) // H >= policy.max_hold_bars:
                sell(book, bar, bar.close, 'TIME_EXIT', policy, t, emit)
            elif bar.high >= pos['entry'] + pos['risk']:
                pos['stop'] = max(pos['stop'], pos['entry'])
        else:
            raise ValueError('Missing held-asset candle; valuation not established')
    pos = book['position']
    if allow_new and pos and (not book['pending']):
        qualified = market.trend('BTC-USD', t) and market.trend(pos['asset'], t)
        if model == 'video_strength_rotation':
            strength = market.strength(pos['asset'], t)
            qualified = qualified and bool(strength and strength['qualified'])
        if not qualified:
            book['pending'] = dict(side='SELL', asset=pos['asset'], target_start=t + H)
            emit('EXIT_INTENT', dict(asset=pos['asset'], target_start=t + H))
    if allow_new and (not pos) and (not book['pending']) and (book['last_exit'] != t):
        choices, reason = candidates(model, market, t, book)
        if choices:
            signal = choices[0]
            book['pending'] = dict(**signal, side='BUY', target_start=t + H)
            emit('ENTRY_INTENT', book['pending'])
        else:
            emit('DECISION', dict(reason=reason))
    pos = book['position']
    mark = 0.0
    if pos:
        bar = market.by_start[pos['asset']].get(t - H)
        if not bar:
            raise ValueError('Missing mark')
        mark = pos['quantity'] * bar.close * (1 - policy.slippage_bps / 10000) * (1 - policy.fee_bps / 10000)
    book['nav'] = book['cash'] + mark
    book['peak'] = max(book['peak'], book['nav'])
    book['max_drawdown_pct'] = max(book['max_drawdown_pct'], 100 * (1 - book['nav'] / book['peak']))
    if book['cash'] < -1e-08:
        raise AssertionError('Negative cash')
    return events

def implementation_hash():
    paths = (Path(__file__), Path(__file__).with_name('video_trend_data.py'))
    return digest({p.name: p.read_text(encoding='utf-8') for p in paths})

class PaperLab:

    def __init__(self, path, policy=Policy(), mode='PAPER'):
        if mode not in ('PAPER', 'REPLAY'):
            raise ValueError('No live mode exists')
        self.path = Path(path)
        self.policy = policy
        self.mode = mode
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as c:
            c.executescript('CREATE TABLE IF NOT EXISTS state(id INTEGER PRIMARY KEY CHECK(id=1),body TEXT NOT NULL);CREATE TABLE IF NOT EXISTS events(id TEXT PRIMARY KEY,model TEXT,bar_end INTEGER,kind TEXT,body TEXT);CREATE TABLE IF NOT EXISTS snapshots(model TEXT,bar_end INTEGER,nav REAL,PRIMARY KEY(model,bar_end));')

    @contextmanager
    def connect(self):
        connection = sqlite3.connect(self.path, timeout=5)
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def advance(self, market, observed_at, *, start=None, inject_failure=False):
        if type(observed_at) is not int:
            raise ValueError('UTC epoch required')
        if any((not market.ends[a] for a in ASSETS)):
            raise ValueError('Empty product history')
        latest = min((market.ends[a][-1] for a in ASSETS))
        if latest + 60 > observed_at:
            raise ValueError('Observation predates closed market input')
        if self.mode == 'PAPER' and latest < (observed_at - 60) // H * H:
            raise ValueError('Stale market data')
        with self.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            old = c.execute('SELECT body FROM state WHERE id=1').fetchone()
            policy = self.policy
            if old:
                s = json.loads(old[0])
                if self.mode == 'REPLAY' and start != s['study_start']:
                    raise ValueError('Replay start changed')
                if s['policy_hash'] != policy.identity or s['implementation_hash'] != implementation_hash() or s['mode'] != self.mode:
                    raise ValueError('Study identity changed; separate reviewed study required')
                if s['input_prefix'] != market.prefix(s['watermark']):
                    raise ValueError('Historical input revised; no silent replay')
            else:
                point = latest if self.mode == 'PAPER' else start
                if type(point) is not int or point % H:
                    raise ValueError('Aligned study start required')
                s = dict(mode=self.mode, policy_hash=policy.identity, implementation_hash=implementation_hash(), registered_at=observed_at, study_start=point, watermark=point, books={m: empty_book(policy, point) for m in MODELS})
            ticks = sorted({b.end for rows in market.data.values() for b in rows if s['watermark'] < b.end <= latest})
            for t in ticks:
                allow = self.mode == 'REPLAY' or t == latest
                for model, book in s['books'].items():
                    events = step(model, book, market, t, policy, observed_at, allow)
                    for e in events:
                        key = digest([policy.identity, model, t, e['kind']])
                        c.execute('INSERT INTO events VALUES(?,?,?,?,?)', (key, model, t, e['kind'], canonical(e)))
                    c.execute('INSERT INTO snapshots VALUES(?,?,?)', (model, t, book['nav']))
                s['watermark'] = t
            s['input_prefix'] = market.prefix(s['watermark'])
            s['observed_at'] = observed_at
            if inject_failure:
                raise RuntimeError('Injected crash before atomic commit')
            c.execute('INSERT OR REPLACE INTO state VALUES(1,?)', (canonical(s),))
            return s

    def report(self):
        with self.connect() as c:
            row = c.execute('SELECT body FROM state WHERE id=1').fetchone()
            if not row:
                raise ValueError('Uninitialized study')
            s = json.loads(row[0])
            if s['policy_hash'] != self.policy.identity or s['implementation_hash'] != implementation_hash() or s['mode'] != self.mode:
                raise ValueError('Report identity differs from registered study')
            trades = {}
            for m in MODELS:
                pnl = [json.loads(x[0])['pnl'] for x in c.execute("SELECT body FROM events WHERE model=? AND kind='SELL' ORDER BY bar_end", (m,))]
                gains = sum((p for p in pnl if p > 0))
                losses = -sum((p for p in pnl if p < 0))
                b = s['books'][m]
                trades[m] = dict(equity=b['nav'], cash=b['cash'], realized_pnl=b['realized_pnl'], return_pct=100 * (b['nav'] / self.policy.seed - 1), closes=len(pnl), wins=b['wins'], losses=b['losses'], profit_factor=gains / losses if losses else None, max_drawdown_pct=b['max_drawdown_pct'], open_asset=b['position']['asset'] if b['position'] else None, pending_intent=b['pending']['side'] if b['pending'] else None)
            return dict(mode=self.mode, asof_bar_end=s['watermark'], observed_at=s['observed_at'], registered_at=s['registered_at'], policy=asdict(self.policy), policy_hash=s['policy_hash'], implementation_hash=s['implementation_hash'], basis='CLOSED_6H_OHLC_MODELED_LIQUIDATION_NOT_EXECUTABLE', source_content='USER_AUTHORIZED_PUBLISHED_OUTLINE_NOT_VERIFIED_TRANSCRIPT', paper_only=True, live_orders_possible=False, books=trades, cash_control=self.policy.seed)
