"""Read-only TV view of local-time paper equity snapshots."""
import csv
import json
import sqlite3
from pathlib import Path
from contextlib import closing
import math
from bisect import bisect_right
from html import escape
from datetime import datetime, timedelta


COLORS = ("#48e4cd", "#ffad55", "#70b5ff", "#c9a0ff", "#ff7899")
TIE_ORDER = ("whale_luna", "fast_exit", "flow_breakout", "patient_runner", "balanced_ev")
GAP = timedelta(minutes=10)


def equity_rows(path, now):
    """Read only the tail of the append-only log. Ignore unfinished writes."""
    start = now - timedelta(hours=1)
    values = {}
    try:
        with path.open("rb") as stream:
            header = next(csv.reader([stream.readline().decode("utf-8-sig")]))
            offset = max(stream.tell(), stream.seek(0, 2) - 256 * 1024)
            stream.seek(offset - 1)
            stream.readline()
            for raw in stream:
                if not raw.endswith(b"\n"):
                    continue
                try:
                    row = dict(zip(header, next(csv.reader([raw.decode()]))))
                    key = row["model"].strip()
                    if not key:
                        continue
                    stamp = datetime.fromisoformat(row["timestamp"])
                    balance = float(row["equity"])
                    if start <= stamp <= now and math.isfinite(balance):
                        values.setdefault(key, {})[stamp] = (balance, row.get("open_symbol", "").strip())
                except (KeyError, ValueError, TypeError, csv.Error):
                    continue
    except (OSError, UnicodeError, csv.Error):
        return {}

    return {k: v for k, v in values.items() if v}


def marked_hour(path, now, ledger=None, snapshots=None):
    """Match each open balance to its own paper buy and the last known mint price."""
    rows = equity_rows(path, now)
    # A buy can be written before the corresponding equity cycle completes.
    if ledger is not None and rows:
        for stamp, event in window_rows(ledger, "timestamp", now, 1):
            key = event.get("model")
            if key in rows and stamp > max(rows[key]) and event.get("action") == "BUY":
                balance = number(event.get("equity_after"))
                if balance is None:
                    balance = rows[key][max(rows[key])][0]
                rows[key][stamp] = (balance, str(event.get("symbol") or "Open"))
    trades = {}
    partials = {}
    prices = {}
    if any(symbol for readings in rows.values() for _, symbol in readings.values()):
        # Include buys from before the window. Each displayed model holds one position.
        fields = {"timestamp", "model", "action", "symbol", "token_address", "entry_price", "size_usdc"}
        if ledger is not None and fields.issubset(ledger.columns):
            for trade in ledger[ledger.model.isin(rows)].itertuples(index=False):
                try:
                    when = datetime.fromisoformat(str(trade.timestamp))
                    if when <= now:
                        if trade.action == "PARTIAL_SELL":
                            partials.setdefault(trade.model, []).append((when, trade))
                        else:
                            trades.setdefault(trade.model, {})[when] = trade
                except (TypeError, ValueError):
                    continue
        if snapshots is not None:
            for stamp, quote in window_rows(snapshots, "timestamp", now, 2):
                price = number(quote.get("price_usd"))
                token = quote.get("token_address")
                if isinstance(token, str) and token and price and price > 0:
                    prices.setdefault(token, {})[stamp] = price
    times = {token: sorted(quotes) for token, quotes in prices.items()}
    result, positions, gaps = {}, {}, {}
    for key, readings in rows.items():
        tape = trades.get(key, {})
        actions = sorted(tape)
        values = {}
        gaps[key] = set()
        cycles = sorted(readings)
        for cycle, stamp in enumerate(cycles):
            balance, symbol = readings[stamp]
            if not symbol:
                values[stamp] = balance
                positions.pop(key, None)
                continue
            positions[key] = None
            gaps[key].add(stamp)
            index = bisect_right(actions, stamp) - 1
            if index < 0:
                continue
            opened = actions[index]
            trade = tape[opened]
            if trade.action != "BUY" or trade.symbol != symbol:
                continue
            size, entry = number(trade.size_usdc), number(trade.entry_price)
            if not size or size <= 0 or not entry or entry <= 0:
                continue
            token = trade.token_address
            # Staged Runner books partial proceeds in model equity only upon final exit.
            fills = [(t, fill) for t, fill in partials.get(key, [])
                     if opened <= t <= stamp and fill.token_address == token]
            for _, fill in fills:
                sold = number(fill.size_usdc)
                gain = number(getattr(fill, "realized_pnl_usd", None))
                if sold is None or sold < 0 or gain is None:
                    size = 0
                    break
                balance += gain
                size -= sold
            if size <= 0:
                continue
            ticks = times.get(token, [])
            i = bisect_right(ticks, stamp) - 1
            # Entry is a known price. Never look ahead, use a different mint,
            # or substitute a zero gain when the scanner loses coverage.
            observed, price = opened, entry
            if i >= 0 and ticks[i] > opened:
                observed = ticks[i]
                price = prices[token][observed]
            if stamp - observed <= GAP:
                pnl = size * (price / entry - 1)
                values[stamp] = balance + pnl
                gaps[key].discard(stamp)
                positions[key] = pnl if now - observed <= GAP else None
            # Keep intermediate scanner ticks, bounded by the next balance or trade.
            for tick in ticks[i+1:]:
                if (tick - stamp > GAP or
                        (cycle+1 < len(cycles) and tick >= cycles[cycle+1]) or
                        (index+1 < len(actions) and tick >= actions[index+1])):
                    break
                pnl = size * (prices[token][tick] / entry - 1)
                values[tick] = balance + pnl
                positions[key] = pnl if now - tick <= GAP else None
            if cycle == len(cycles)-1 and index+1 < len(actions):
                close = tape[actions[index+1]]
                after = number(getattr(close, "equity_after", None))
                if close.action == "SELL" and close.token_address == token and after is not None:
                    positions.pop(key, None)
                    values[actions[index+1]] = after
                else:
                    positions[key] = None
        if values:
            base = values[min(values)]
            if base > 0:
                result[key] = [(t, (v / base - 1) * 100) for t, v in sorted(values.items())]
    return result, positions, gaps


def recent_equity(path, now, ledger=None, snapshots=None):
    return marked_hour(path, now, ledger, snapshots)[0]


def top_movers(data, positions, now, *, coin_mode=False):
    """Rank strategy returns highest first. Only the coin fallback uses price range."""
    def rank(key):
        points = data[key]
        if coin_mode:
            values = [v for _, v in points]
            return (-round(max(values) - min(values), 10), key)
        unavailable = (len(points) < 2 or now - points[-1][0] > GAP
                       or (key in positions and positions[key] is None))
        # marked_hour has already normalized each series to its first equity reading.
        net_return = round(points[-1][1], 10)
        tie = TIE_ORDER.index(key) if key in TIE_ORDER else len(TIE_ORDER)
        return (unavailable, -net_return, key not in positions, tie, key)

    eligible = data.keys()
    if coin_mode:
        eligible = [key for key, points in data.items()
                    if len(points) >= 2 and now - GAP <= points[-1][0] <= now]
    return sorted(eligible, key=rank)[:len(COLORS)]


def line_colors(selected, previous):
    """Keep a returning line's color when its rank changes."""
    colors = {k: previous[k] for k in selected if k in previous}
    available = iter(c for c in COLORS if c not in colors.values())
    for key in selected:
        if key not in colors:
            colors[key] = next(available)
    return colors


def momentum_hour(snapshots, now):
    """Group scanner readings by mint and express movements from the first price."""
    prices, labels, data = {}, {}, {}
    if snapshots is None:
        return data, labels
    for stamp, row in window_rows(snapshots, "timestamp", now, 1):
        mint = row.get("token_address")
        price = number(row.get("price_usd"))
        if not isinstance(mint, str) or not mint.strip() or not price or price <= 0:
            continue
        prices.setdefault(mint, {})[stamp] = price
        labels[mint] = str(row.get("symbol") or mint[:6]).strip()[:16]
    for mint, ticks in prices.items():
        if len(ticks) < 2:
            continue
        base = next(iter(ticks.values()))
        points = [(stamp, (price / base - 1) * 100) for stamp, price in ticks.items()]
        if all(math.isfinite(v) for _, v in points):
            data[mint] = points
    return data, labels


def all_flat(data, positions, gaps, now):
    # Do not treat an outage or an unpriced position as an idle trading hour.
    return (not positions and len(data) == len(gaps) == 15
            and all(not gaps[key] and len(points) >= 2 and now - points[-1][0] <= GAP
                    and all(abs(v) < 1e-10 for _, v in points)
                    for key, points in data.items()))


def return_axis(moves):
    """Fit the plotted returns and zero, with independent bounds and rounded ticks."""
    low, high = min(0, min(moves)), max(0, max(moves))
    if low == high:
        return -0.02, 0.02, 0.01
    span = high - low
    unit = max(0.01, 10 ** math.floor(math.log10(span / 4)) / 2)
    pad = max(0.005, span * 0.045)
    floor = math.floor((low - pad) / unit) * unit
    ceiling = math.ceil((high + pad) / unit) * unit
    step = max(1, round((ceiling - floor) / (4 * unit))) * unit
    return floor, ceiling, step


def strategy_chart(path, now, tv_mode=False, ledger=None, snapshots=None, palette=None,
                   *, interactive=False):
    data, positions, gaps = marked_hour(path, now, ledger, snapshots)
    flat = all_flat(data, positions, gaps, now)
    coins, labels = momentum_hour(snapshots, now) if interactive or flat else ({}, {})
    movers = top_movers(coins, {}, now, coin_mode=True)
    auto_coins = flat and bool(movers)
    if interactive or auto_coins:
        coin_chart = (_plot(coins, {}, {k: set() for k in movers}, now, tv_mode,
                            palette if auto_coins else None, movers, labels, flat)
                      if movers else '<h2>Momentum coins</h2><p>Waiting for two prices in the past hour '
                                     'with a scan in the last 10 minutes.</p>')
        if not interactive:
            return coin_chart
    chart = _strategy_plot(data, positions, gaps, now, tv_mode, None if auto_coins else palette)
    if not interactive:
        return chart
    chart = chart or '<h2>Top strategies</h2><p>No paper balances recorded in the past hour.</p>'
    automatic = "coins" if auto_coins else "strategies"
    return f"""<div class="chart-switch" role="group" aria-label="Chart view" data-auto="{automatic}">
      <button type="button" data-mode="auto" aria-pressed="true">Auto</button>
      <button type="button" data-mode="coins" aria-pressed="false">Momentum Coins</button>
      <button type="button" data-mode="strategies" aria-pressed="false">Top Strategies</button>
    </div>
    <div data-view="strategies"{' hidden' if auto_coins else ''}>{chart}</div>
    <div data-view="coins"{'' if auto_coins else ' hidden'}>{coin_chart}</div>"""


def _strategy_plot(data, positions, gaps, now, tv_mode, palette):
    if not data and positions:
        return "<h2>Strategy movement</h2><p>Waiting for fresh prices for open positions.</p>"
    if not data:
        return None
    return _plot(data, positions, gaps, now, tv_mode, palette, top_movers(data, positions, now))


def _plot(data, positions, gaps, now, tv_mode, palette, selected, labels=None, flat=False):
    coins = labels is not None
    colors = line_colors(selected, palette or {})
    if palette is not None:
        palette.clear()
        palette.update(colors)
    data = {key: data[key] for key in selected}
    latest = max(points[-1][0] for points in data.values())
    delayed = now - latest > GAP
    status = "Delayed" if delayed else "Last reading"
    accent = "#ffad55" if delayed else "#48e4cd"
    moves = [v for points in data.values() for _, v in points]
    floor, ceiling, step = return_axis(moves)
    start = now - timedelta(hours=1)

    def x(t):
        return 110 + (t - start).total_seconds() / 4

    height = 240
    bottom = 89 + height

    def y(v):
        return 89 + height * (ceiling - v) / (ceiling - floor)

    legend = []
    open_count = sum(key in positions for key in selected)
    exposure = f"{open_count} open" if open_count else "No open positions"
    if len(positions) > open_count:
        exposure = f"{open_count} of {len(positions)} open shown"
    title = "Top strategies"
    subtitle = f"Top {len(selected)} of {len(gaps)} by 60 min return · Includes estimated open P&amp;L · {exposure}"
    description = "Paper equity change including estimated open gains and losses over the last hour"
    note = "Paper equity includes estimated open P&amp;L."
    if coins:
        title = "Momentum coins"
        subtitle = f"Top {len(selected)} by 60 min price range · Scanned within 10 min"
        if flat:
            subtitle += " · All 15 strategies flat"
        description = "Scanner price changes since each coin’s first reading in the past hour"
        note = "Prices from the momentum scanner."
    parts = [f"""
    <div class="line"><h2>{title}</h2>
      <span class="stamp" style="color:{accent}">{status} {latest:%H:%M:%S}</span></div>
    <p>{subtitle}</p>
    <svg class="plot" viewBox="0 50 1048 {height+100}" role="img"
         aria-label="{description}">
    <g fill="#afc3dc" font-size="{23 if tv_mode else 20}">
    """]
    for i in range(math.ceil(floor / step - 1e-9), math.floor(ceiling / step + 1e-9) + 1):
        pos = y(step * i)
        label = f"{step*i:+.2f}%" if i else "0%"
        stroke = "#61768f" if i == 0 else "#283951"
        parts.append(f'<path d="M110 {pos}h900" stroke="{stroke}"/>'
                     f'<text x="98" y="{pos+6}" text-anchor="end">{label}</text>')
    for minute in range(0, 61, 10):
        t = start + timedelta(minutes=minute)
        parts.append(f'<path d="M{x(t)} 89v{height}" stroke="#283951"/>'
                     f'<text x="{x(t)}" y="{bottom+34}" text-anchor="middle">{t:%H:%M}</text>')
    for key in selected:
        color = colors[key]
        label = escape(key.replace("_", " ").title().replace("Diy ", "DIY ").replace(" Ev", " EV"))
        if coins:
            label = escape(labels[key])
            if sum(labels[k] == labels[key] for k in selected) > 1:
                label += " · " + escape(key[:4])
        points = data.get(key, [])
        unpriced = key in positions and positions[key] is None
        change = "No price" if unpriced else "—"
        if points:
            stamp, value = points[-1]
            stale = now - stamp > GAP or unpriced
            if now - stamp > GAP and not unpriced:
                change = "Delayed"
            elif not stale and len(points) > 1:
                change = f"{value:+.2f}%"
            commands = []
            previous = None
            for t, v in points:
                move = "M" if (previous is None or t - previous > GAP or
                               any(previous < gap < t for gap in gaps[key])) else "L"
                commands.append(f"{move}{x(t):.2f} {y(v):.2f}")
                previous = t
                parts.append(f'<circle cx="{x(t)}" cy="{y(v)}" r="3.5" fill="{color}"/>')
            parts.append(f'<path d="{" ".join(commands)}" fill="none" stroke="{color}" '
                         'stroke-linejoin="round" stroke-width="3.5"/>')
            if not stale:
                parts.append(f'<circle class="beacon" opacity=".22" cx="{x(stamp)}" '
                             f'cy="{y(value)}" r="14" fill="{color}"/>')
            parts.append(f'<circle cx="{x(stamp)}" cy="{y(value)}" r="6" fill="{color}"/>')
        detail = ""
        if coins:
            detail = f'<span class="open-pnl">Scan {points[-1][0]:%H:%M}</span>'
        if key in positions and not unpriced:
            detail = f'<span class="open-pnl">Open {positions[key]:+.4f} USD</span>'
        legend.append(f'<div style="--series:{color}"><span>{label}</span>'
                      f'<strong>{change}</strong>{detail}</div>')
    parts.append('</g></svg><div class="legend">' + "".join(legend) + '</div>')
    parts.append(f'<p class="note">{note} Percentages show change since the first reading. Gaps over 10 minutes break the line.</p>')
    return "".join(parts)




def window_rows(frame, field, now, hours):
    if field not in frame:
        return []
    start = now - timedelta(hours=hours)
    rows = []
    for row in frame[frame[field].astype(str) >= start.date().isoformat()].to_dict("records"):
        try:
            stamp = datetime.fromisoformat(str(row[field]))
            if start < stamp <= now:
                rows.append((stamp, row))
        except (TypeError, ValueError):
            continue
    return sorted(rows, key=lambda pair: pair[0])


def axes(now, hours, ceiling, label, floor=0):
    svg = [f'<svg class="mini" viewBox="0 0 462 162" role="img" aria-label="{label}">'
           '<g fill="#aec0d7" font-size="16">']
    for i in range(3):
        y = 127 - 56*i
        svg.append(f'<path d="M42 {y}h392" stroke="#31425a"/>'
                   f'<text x="35" y="{y+5}" text-anchor="end">{floor + ceiling*i//2}</text>')
    for i in range(4):
        time = now - timedelta(hours=hours*(3-i)/3)
        svg.append(f'<text x="{42+i*392/3}" y="153" text-anchor="middle">{time:%H:%M}</text>')
    return svg


def scanner_panel(frame, now):
    title = '<h2>Scanner momentum</h2>'
    scans = []
    for stamp, row in window_rows(frame, "timestamp", now, 1):
        try:
            score = float(row["momentum_score"])
        except (KeyError, TypeError, ValueError):
            continue
        if not math.isfinite(score):
            continue
        # Token timestamps within a scan can differ by several seconds.
        if not scans or stamp - scans[-1][0] > timedelta(seconds=90):
            scans.append([stamp, score, row.get("symbol", "—")])
        elif score > scans[-1][1]:
            scans[-1][1:] = score, row.get("symbol", "—")
        scans[-1][0] = stamp
    if not scans:
        return title + "<p>No scanner scores in the past hour</p>"
    ceiling = max(20, math.ceil(max(s[1] for s in scans)/20)*20)
    floor = min(0, math.floor(min(s[1] for s in scans)/20)*20)
    svg = axes(now, 1, ceiling-floor, "Highest momentum score per scan", floor)
    previous = None
    for stamp, score, symbol in scans:
        x = 434 - (now-stamp).total_seconds()*392/3600
        y = 127 - 112*(score-floor)/(ceiling-floor)
        if previous and stamp - previous[0] <= GAP:
            svg.append(f'<path d="M{previous[1]} {previous[2]}L{x} {y}V127H{previous[1]}Z" fill="#60baff" opacity=".13"/>'
                       f'<path d="M{previous[1]} {previous[2]}L{x} {y}" stroke="#75c6ff" stroke-width="3"/>')
        svg.append(f'<circle cx="{x}" cy="{y}" r="4" fill="#75c6ff"/>')
        previous = stamp, x, y
    svg.append("</g></svg>")
    status = "Delayed · " if now-stamp > GAP else ""
    return (title + f'<p>Top score per scan · 1 hour</p>' + "".join(svg)
            + f'<footer><b>{escape(str(symbol))} · {score:g} pts</b><time>{status}{stamp:%H:%M:%S}</time></footer>')


def confirmation_panel(frame, now):
    title = '<h2>Confirmation activity</h2>'
    rows = window_rows(frame, "logged_at", now, 6)
    if not rows or not {"source", "status", "bonus"}.issubset(frame.columns):
        return title + "<p>No confirmation data in the past 6 hours</p>", "<p>No recent checks</p>"
    bins = [[0, 0, 0] for _ in range(12)]
    for stamp, row in rows:
        index = 11 - int((now-stamp).total_seconds() // 1800)
        try:
            positive = float(row["bonus"]) > 0
        except (ValueError, TypeError):
            positive = False
        group = 2 if row["status"] == "ERROR" else 1 if positive else 0
        bins[index][group] += 1
    ceiling = math.ceil(max(map(sum, bins))/2)*2
    svg = axes(now, 6, ceiling, "Confirmation log entries per half hour")
    for index, counts in enumerate(bins):
        y = 127
        for count, color in zip(counts, ("#9388ef", "#56e1c5", "#ffac64")):
            height = count*112/ceiling
            y -= height
            svg.append(f'<rect x="{47+index*392/12}" y="{y}" width="23" height="{height}" fill="{color}" rx="2"/>')
    svg.append("</g></svg>")
    other, hits, errors = map(sum, zip(*bins))
    error_label = "error" if errors == 1 else "errors"
    panel = (title + '<p>Entries per 30 minutes · 6 hours</p>' + "".join(svg)
             + f'<footer><b style="color:#b6aaff">{other} no bonus</b><b style="color:#56e1c5">{hits} positive</b>'
               f'<b style="color:#ffac64">{errors} {error_label}</b></footer>')
    feed = []
    for stamp, row in reversed(rows[-3:]):
        name = escape(str(row["symbol"] if "symbol" in row else "—"))
        source = escape(str(row["source"]).replace("_", " ").title())
        status = escape(str(row["status"]).replace("_", " ").capitalize())
        feed.append(f'<div class="event feed"><time>{stamp:%H:%M}</time><b>{name}</b>'
                    f'<span>{source}</span><span>{status}</span></div>')
    return panel, "".join(feed)


def coin_activity(ledger, snapshots, watches, now):
    """Latest activity per mint. A watch never becomes a fill without a ledger row."""
    sections = {"surge": {}, "buy": {}, "sell": {}}
    # Price-based highlights are display-only. Keep scanner decisions independent.
    curves, _ = momentum_hour(snapshots, now)
    latest = {}
    for stamp, row in window_rows(snapshots, "timestamp", now, 1):
        mint = row.get("token_address")
        if isinstance(mint, str) and mint and now - stamp <= GAP and (number(row.get("price_usd")) or 0) > 0:
            latest[mint] = (stamp, row)
    priority = {}
    for mint, (stamp, row) in latest.items():
        change = number(row.get("price_5m"))
        hour = curves[mint][-1][1] if mint in curves else 0
        if hour >= 10:
            value = f"{hour:+.2f}% 1h"
            priority[mint] = (2, hour)
        elif (change or 0) >= 5 or row.get("momentum_state") == "SURGING":
            value = f"{change:+.2f}% 5m" if change is not None else "—"
            priority[mint] = (1, change or 0)
        else:
            continue
        sections["surge"][mint] = (stamp, row.get("symbol"), value, "")

    for stamp, row in window_rows(ledger, "timestamp", now, 6):
        mint, action = row.get("token_address"), row.get("action")
        if not isinstance(mint, str) or not mint or action not in ("BUY", "SELL", "PARTIAL_SELL"):
            continue
        side = "buy" if action == "BUY" else "sell"
        price = number(row.get("entry_price" if side == "buy" else "exit_price"))
        value = price_text(price) if price and price > 0 else "—"
        if action == "PARTIAL_SELL":
            value = "Partial " + value
        sections[side][mint] = (stamp, row.get("symbol"), value, "")

    for (side, mint), (stamp, symbol, reason) in watches.items():
        if side == "surge":
            if mint in latest and mint not in sections[side] and stamp == latest[mint][0]:
                sections[side][mint] = (stamp, symbol, reason, "watch")
                priority[mint] = (0, 0)
            continue
        fill = sections[side].get(mint)
        if side != "sell" and fill and fill[0] >= stamp:
            continue
        sections[side][("watch", mint)] = (stamp, symbol, reason, "watch")

    html = ['<div class="coin-list">']
    for side, title in [("surge", "Surging"), ("buy", "Buy"), ("sell", "Sell")]:
        if side == "surge":
            rows = [sections[side][k] for k in sorted(priority, key=lambda k: (priority[k], latest[k][0]), reverse=True)]
        else:
            rows = sorted(sections[side].values(), key=lambda r: (bool(r[3]), r[0]), reverse=True)
        html.append(f'<div class="coin-group {side}"><h3>{title}</h3>')
        for stamp, symbol, value, watch in rows[:2]:
            name = escape(str(symbol or "—")[:24])
            badge = "WATCH" if watch else stamp.strftime("%H:%M")
            html.append(f'<div class="coin-row {watch}"><b>{name}</b>'
                        f'<span>{escape(value)}</span><time>{badge}</time></div>')
        if not rows:
            html.append('<p>No active surges</p>' if side == "surge" else '<p>No activity in 6 hours</p>')
        html.append("</div>")
    return "".join(html) + "</div>"


def daily_paper_summary(ledger, now):
    """One completed trade per strategy exit. Final SELL includes staged proceeds."""
    import pandas as pd
    labels = ("Today's Trade Return", "Today's Realized P&L", "Completed Trades", "Win / Loss")
    unavailable = (dict.fromkeys(labels, "—"), None, None)
    if not {"date", "action", "size_usdc", "realized_pnl_usd"}.issubset(ledger.columns):
        return unavailable
    closed = ledger[(ledger.date == now.date().isoformat()) & (ledger.action == "SELL")]
    pnl = pd.to_numeric(closed.realized_pnl_usd, errors="coerce")
    size = pd.to_numeric(closed.size_usdc, errors="coerce")
    if pnl.isna().any() or size.isna().any() or (size <= 0).any():
        return unavailable
    realized, capital = float(pnl.sum()), float(size.sum())
    rate = realized / capital * 100 if capital else 0
    values = (f"{rate:+.2f}%", f"${realized:+.4f}", f"{len(closed):,}",
              f"{(pnl > 0).sum():,} / {(pnl < 0).sum():,}")
    return dict(zip(labels, values)), realized, capital


def tv_overview(chart, coins, log, refresh, tv_mode, snapshots, confirmations, now, activity, news, market, summary, ledger):
    """Return the next display state as escaped dashboard markup."""
    scanner = scanner_panel(snapshots, now)
    _, feed = confirmation_panel(confirmations, now)
    events = []
    for row in log.tail(3).iloc[::-1].to_dict("records"):
        try:
            stamp = datetime.fromisoformat(str(row.get("logged_at"))).strftime("%b %d · %H:%M")
        except ValueError:
            stamp = "—"
        symbol = escape(str(row.get("symbol", "—")))
        event = escape(str(row.get("event", "—")).replace("_", " ").capitalize())
        events.append(f'<div class="event"><b>{symbol}</b><span>{event}</span>'
                      f'<time>{stamp}</time></div>')
    history = "".join(events) or "<p>No watch events yet</p>"
    tone = "up" if (summary[1] or 0) > 0 else "down" if (summary[1] or 0) < 0 else ""
    figures = "".join(f"<div><span>{escape(k)}</span><b>{escape(v)}</b></div>"
                      for k, v in summary[0].items())
    if not chart:
        chart = "<h2>Strategy movement</h2><p>No paper balances recorded in the past hour.</p>"
    return f"""<div class="board {'tv' if tv_mode else 'standard'}">
    <header class="line"><div class="brand">
      <svg width="36" height="36" viewBox="0 0 36 36" aria-hidden="true">
      <rect width="36" height="36" rx="10" fill="#56e1c5"/>
      <path d="M6 23L13 15L19 21L29 10M22 10H29V17" stroke="#092435"
        stroke-width="3" fill="none" stroke-linecap="round" stroke-linejoin="round"/></svg>
      <span><span class="brand-labs">reedLabs</span> CryptoTracker</span> <small>Paper trading</small></div>
      <div class="daily {tone}" aria-label="Today's completed paper trades">{figures}</div>
      <div class="meta">{now:%b %d · %H:%M:%S}<br>Read only · Refresh {refresh}s</div>
    </header>
    {market}
    <main>
      <div class="charts">
        <section>{chart}</section>
        <section class="small">{scanner}</section>
        <section class="small confirmation"><div class="alert-slot"></div>{recent_fills(ledger, now)}</section>
      </div>
      <aside>
        <h2>Coin activity</h2>
        <p>Live surges &amp; watches · Paper trades · 6h</p>
        {coins}
        <h3>Latest watch events</h3>{history}
        <h3>Latest confirmations</h3>{feed}
      </aside>
      {activity}
    </main>{news_ticker(news)}</div>"""


TV_STYLE = """
#display{position:relative}
[data-view]:not([hidden]){display:contents}
[data-view][hidden]{display:none}
.chart-switch{display:flex;align-self:flex-start;flex-wrap:wrap;gap:3px;padding:3px;
 background:#081525;border:1px solid #344963;border-radius:10px;margin-bottom:.45em}
.chart-switch button{font:inherit;font-size:.85em;font-weight:600;cursor:pointer;
 border:0;border-radius:7px;background:transparent;color:#c0d0e4;padding:.42em .75em}
.chart-switch button:hover{background:#243952}
.chart-switch button[aria-pressed=true]{background:#56e1c5;color:#092435}
.chart-switch button:focus-visible{outline:2px solid white;outline-offset:1px}
.charts{container:charts / inline-size}
@container charts (min-width:40em){
 .charts section:has(> .chart-switch){
   display:grid;grid-template-columns:auto 1fr auto;column-gap:.6em;
   grid-template-rows:auto auto 1fr auto auto}
 [data-view]>.line{display:contents}
 [data-view] h2{grid-area:1/1;align-self:center}
 .chart-switch{grid-area:1/3;place-self:center end;margin:0}
 [data-view] .stamp{grid-area:1/2;place-self:center start;white-space:nowrap}
 [data-view]>:is(p,svg,.legend){grid-column:1/-1}
 @media(min-width:1121px){
   .tv .charts section:has(> .chart-switch){grid-template-rows:auto auto minmax(0,1fr) auto auto}
   .tv [data-view]>.plot{height:100%}
 }
}
@container charts (40em <= width < 45em){
 .chart-switch button{font-size:.78em;padding:.4em .55em}
}
.confirmation{position:relative;min-height:11em;display:flex;flex-direction:column}
.fill-head,.fill-row{display:flex;align-items:center;justify-content:space-between;gap:.52em}
.fill-head{margin-bottom:.32em}
.fill-head span,.fill-row time{color:#a6b9d0;font-size:.84em}
.fill-row{flex:1;min-height:0;white-space:nowrap;font-size:.93em;gap:.38em}
.fill-row+.fill-row{border-top:1px solid #26364a}
.fill-row strong{flex:1;min-width:0;text-overflow:ellipsis;overflow:hidden;font-weight:600;font-size:1em}
.fill-row span{font-size:.8em;font-weight:650;color:#ff8396}
.fill-row .buy{color:#57ebba}
.fill-row b{min-width:5.15em;text-align:right;font-weight:600;font-variant-numeric:tabular-nums}
.fill-row .pnl{min-width:4.7em;color:#a6b9d0}
.fill-row .sell{max-width:4em;white-space:normal;line-height:1.05;text-align:center}
.fill-row .gain{color:#57ebba}.fill-row .loss{color:#ff8396}
.alert-slot{position:absolute;inset:-1px;container-type:size;z-index:1;pointer-events:none}
.confirmation:has(.trade-alert)>:not(.alert-slot){visibility:hidden}
.trade-alert{--tone:#57ebba;position:absolute;inset:0;overflow:hidden;
 display:flex;flex-direction:column;
 background:linear-gradient(120deg,#192e45,#0b1729 75%);color:#f4f8ff;
 border:1px solid var(--tone);border-radius:13px;
 padding:1em 1.13em .8em;font:inherit;font-variant-numeric:tabular-nums}
.trade-alert.sell,.trade-alert.partial_sell{--tone:#ff8396}
.trade-alert.watch{--tone:#ffcd76}
.trade-alert .tag span{color:var(--tone)}
.trade-alert .tag b{color:#a6b9d0;font-size:.86em;font-weight:400;white-space:nowrap}
.trade-alert .instrument{font-weight:600;flex:1;max-height:3em;min-height:1.85em}
.trade-alert .instrument b{color:white;font-size:1.21em;font-weight:600}
.trade-alert .result{flex:1;border-top:1px solid #26364a;color:#cfdbec;min-height:1.3em}
.trade-alert .result b{font-weight:600;white-space:nowrap}
.trade-alert.watch .result{font-size:.91em}
.trade-alert:has(.result:nth-child(7)){padding-block:.55em;font-size:min(1em,8.8cqh)}
.trade-alert span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.trade-alert .up{color:#5be7a8}.trade-alert .down{color:#ff8396}
.trade-alert .timer{position:absolute;bottom:0;left:0;width:100%;height:4px;
 background:var(--tone);transform-origin:left}
*{box-sizing:border-box}
.board{margin:0;font:clamp(14px,1.08vw,26px)/1.3 'Segoe UI',sans-serif;
 font-variant-numeric:tabular-nums;color:#eff5ff;background:#080f1c;
 border:1px solid #263449;border-radius:18px;padding:0 1.2em 1.2em}
.line,.brand{display:flex;align-items:center;justify-content:space-between;gap:.5em}
header{padding:.55em .3em}
.board header{gap:1.1em}
.brand,.meta{white-space:nowrap}
.meta{text-align:right;line-height:1.55}
.daily{display:grid;flex:1;grid-template-columns:1.22fr 1.24fr 1.14fr .9fr;gap:.6em}
.daily>div{background:#101c2d;border:1px solid #29394f;border-radius:9px;padding:.36em .8em}
.daily span{display:block;font-size:.82em;color:#b7c9de;white-space:nowrap}
.daily b{display:block;font-size:1.16em;font-weight:600}
.daily.up div:nth-child(-n+2) b{color:#50e998}
.daily.down div:nth-child(-n+2) b{color:#ff8396}
@media(max-width:1120px){
 .board header{flex-wrap:wrap;gap:.6em}
 .daily{order:3;flex-basis:100%}
}
@media(max-width:680px){.daily{grid-template-columns:1fr 1fr}}
.brand{font-weight:700;font-size:1.55em;letter-spacing:-.04em}
.brand-labs{color:#56e1c5}
small,h3{text-transform:uppercase;letter-spacing:.11em;font-weight:600;color:#66e5cc}
small{font-size:.48em;border:1px solid #275153;padding:.38em .7em;border-radius:6px;background:#0c282d}
.meta,p,time,.event span{color:#a6b9d0;font-size:.86em}
main{display:grid;grid-template-columns:minmax(0,2.25fr) repeat(2,minmax(0,1fr));gap:.85em}
section,aside{padding:1.25em;background:#101c2d;border:1px solid #29394f;border-radius:13px;
 display:flex;flex-direction:column}
section{background:linear-gradient(155deg,#122237,#0c1626 75%)}
h2,h3,p{margin:0}
h2{font-size:1.34em;letter-spacing:-.025em;font-weight:650}
section h2{font-size:1.54em}
p{margin-top:.38em}
.stamp{font-size:.88em;font-weight:600}
.plot{width:100%;display:block;flex:1;min-height:0}
.legend{display:grid;grid-template-columns:repeat(5,1fr);border-top:1px solid #2a3a50;padding-top:1em}
.legend div{border-left:3px solid var(--series);padding-left:.65em}
.legend span{font-size:.95em;color:#d7e2f1}
strong{font-size:1.48em;display:block;color:var(--series);font-weight:600}
.note{margin-top:1.2em}
.coin-list{flex:1;display:grid;grid-template-columns:minmax(0,1fr);grid-template-rows:repeat(3,1fr);gap:.45em;margin:.7em 0 .1em}
.coin-group{min-width:0;border-left:3px solid var(--ink);border-radius:5px;
 background:color-mix(in srgb,var(--ink) 6%,#101c2d);padding:.33em .55em;
 display:flex;flex-direction:column;justify-content:space-evenly}
.coin-group.surge{--ink:#ffda52}
.coin-group.buy{--ink:#50e998}
.coin-group.sell{--ink:#ff7281}
.board .coin-group h3{margin:0 0 .12em;color:var(--ink);font-size:.76em}
.coin-row{display:grid;grid-template-columns:minmax(0,1fr) auto 3.18em;gap:.38em;
 align-items:center;min-height:1.7em;border-radius:4px}
.coin-row b{color:var(--ink);overflow:hidden;white-space:nowrap;text-overflow:ellipsis}
.coin-row span{font-size:.88em;font-weight:600}
.coin-row time{text-align:right;font-size:.81em}
.coin-row.watch time{font-size:.7em;color:var(--ink);font-weight:800;letter-spacing:.04em}
.metric{padding:.29em 0;border-bottom:1px solid #26364a;color:#cfdbec}
.metric b{font-size:1.21em;font-weight:600;color:white}
.metric:nth-child(2) b{color:#56e1c5}
h3{font-size:.8em;margin:1.35em 0 .48em}
.event{display:grid;grid-template-columns:.87fr 1.1fr auto;gap:.38em;align-items:center;padding:.25em 0}
.event>*{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.event b{font-size:.92em}
.charts{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:1em}
.charts section:first-child{grid-column:1/-1}
section,aside{padding:1em 1.13em;min-width:0}
.small h2,.trade-alert .tag span{font-size:1.19em;font-weight:650;letter-spacing:-.025em}
.small p{margin-top:.15em}
.mini{width:100%;display:block;min-height:0;margin:.4em 0}
footer{display:flex;align-items:center;justify-content:space-between;gap:.45em;font-size:.94em}
footer b{color:#88ceff;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;font-weight:600}
footer time{white-space:nowrap;font-size:.94em}
.feed{grid-template-columns:auto .86fr 1.43fr .74fr}
.trade{grid-template-columns:auto 1fr auto;gap:.7em;padding:.45em 0}
.trade span{font-size:.95em}
.activity h3{margin-top:1.2em}
.activity>.metric,.metric-pair{flex:1;max-height:3em}
.metric-pair{display:grid;grid-template-columns:1fr 1fr;align-items:center;
 border-bottom:1px solid #26364a;min-height:2.1em}
.metric-pair .metric{border:none;font-size:.94em;gap:.25em;white-space:nowrap}
.metric-pair .metric:first-child{padding-right:.68em;border-right:1px solid #344963}
.metric-pair .metric:last-child{padding-left:.68em}
.activity .metric b{color:#fff}
.activity .metric-pair .metric:first-child b{color:#66e5cc}
aside h2{font-size:1.25em}
aside{padding:1em}
footer,.legend span{font-size:.89em}
.event{font-size:.94em}
.feed span:last-child{text-align:right}
.legend{padding-top:.55em}
.legend strong{font-size:1.35em}
.legend .open-pnl{font-size:.77em;color:#bdd1e6}
.ticker{display:flex;align-items:stretch;flex:none;margin-top:.82em;background:#112337;
 border:1px solid #294457;border-radius:9px;overflow:hidden}
.ticker-label{display:flex;align-items:center;gap:.55em;background:#56e1c5;color:#061d26;
 font-weight:800;font-size:.9em;letter-spacing:.07em;padding:0 1.12em;white-space:nowrap}
.ticker-label svg{width:1.35em}
.market{margin:0 0 .75em;background:#0f2032}
.market .ticker-label{background:#9ed1ff}
.quote{display:flex;align-items:center;gap:.6em;padding:.57em 1.18em;font-weight:600;
 white-space:nowrap;font-size:1.13em;border-right:1px solid #2c455f}
.quote em{font-size:.77em;color:#a5bfdb;font-style:normal;letter-spacing:.04em}
.quote b{font-weight:700;color:#a2d3ff}
.quote .gain{color:#53ed9b}.quote .loss{color:#ff7483}.quote .flat{color:#b8c9dd}
.ribbon{overflow:hidden;flex:1;min-width:0;display:flex;align-items:center;
 mask-image:linear-gradient(90deg,transparent,#000 1.6em,#000 calc(100% - 1.6em),transparent)}
.crawl,.stories,.story{display:flex;align-items:center;flex:none;width:max-content}
.crawl{will-change:transform}
.story,.offline{padding:.64em 1.25em;font-size:1.14em;font-weight:600;white-space:nowrap}
.story time{color:#64e4d1;font-size:.82em;margin-right:.88em}
.source{display:flex;align-items:center;padding:0 1em;color:#bbcedf;background:#0b192b;font-weight:600}
@media(prefers-reduced-motion:reduce){
 .ribbon{overflow-x:auto;scrollbar-width:thin}
}
@media(max-width:680px){.source,.ticker-label svg{display:none}.ticker-label{padding:0 .6em}}
@media(prefers-reduced-motion:no-preference){
 .beacon{animation:pulse 2.4s ease-in-out infinite}
 @keyframes pulse{0%,100%{opacity:.1}50%{opacity:.48}}
}
@media(min-width:1121px){
 .tv{height:100dvh;display:flex;flex-direction:column;font-size:clamp(13px,1.14vw,42px);
     border:none;border-radius:0;padding-bottom:.84em}
 .tv header{padding:.62em .3em}
 .tv h3{margin-top:.75em}
 .tv .trade{padding:.25em 0}
 .tv .metric{padding:.2em 0}
 .tv .event{padding:.2em 0}
 .tv main{flex:1 1 0;min-height:0;grid-template-rows:minmax(0,1fr)}
 .tv .charts{min-height:0;grid-template-rows:minmax(0,1.53fr) minmax(0,1fr)}
 .tv section,.tv aside{min-height:0;overflow:auto;scrollbar-width:thin}
 .tv .alert-slot{inset:0}
 .tv .mini{flex:1 1 0;height:0}
 .tv .note{display:none}
 .tv .plot{width:100%;flex:1 1 0;height:0}
}
@media(min-width:1121px) and (min-aspect-ratio:19/10){
 .tv{font-size:clamp(11px,1.94vh,42px)}
 .tv header{padding:.5em .3em}
 .tv section,.tv aside{padding:.8em 1em}
}
@media(max-width:1120px){
 main{grid-template-columns:1fr} .plot{flex:auto}
}
@media(max-width:680px){
 .charts{grid-template-columns:1fr}
 .board{padding:0 .5em .5em}section,aside{padding:.8em}
 .meta,small{display:none}.legend{grid-template-columns:repeat(2,1fr);gap:.8em}
 section .line{align-items:start;flex-direction:column}
}
"""


def headline_scan():
    """Scan unique public RSS headlines. No portfolio or wallet data is sent."""
    import requests
    from xml.etree import ElementTree
    from email.utils import parsedate_to_datetime

    try:
        with requests.get("https://cointelegraph.com/rss",
                          timeout=(3, 4), stream=True, allow_redirects=False) as response:
            if response.status_code != 200:
                return None
            raw = bytearray()
            for chunk in response.iter_content(32768):
                raw.extend(chunk)
                if len(raw) > 1_000_000:
                    return None
        if len(raw) > 1_000_000 or b"<!DOCTYPE" in raw.upper():
            return None
        articles = {}
        for item in ElementTree.fromstring(raw).findall("./channel/item"):
            title = (item.findtext("title") or "").strip()
            if not title:
                continue
            key = item.findtext("guid") or item.findtext("link") or title
            try:
                published = parsedate_to_datetime(item.findtext("pubDate") or "").astimezone()
            except (ValueError, TypeError, OverflowError):
                published = None
            articles[key] = (published, " ".join(title.split()))
        ordered = sorted(articles.values(), key=lambda a: a[0].timestamp() if a[0] else 0,
                         reverse=True)
        return (datetime.now(), ordered) if ordered else None
    except (requests.RequestException, OSError, ElementTree.ParseError, ValueError):
        return None


def spot_quotes():
    """Fetch public spot data without sending any local symbols or holdings."""
    import requests
    try:
        response = requests.get("https://www.bitstamp.net/api/v2/ticker/", timeout=(2, 3))
        response.raise_for_status()
        rows = response.json()
        if isinstance(rows, list):
            return {r["pair"]: r for r in rows if isinstance(r, dict)
                    and r.get("market_type") == "SPOT" and isinstance(r.get("pair"), str)}
    except (requests.RequestException, ValueError):
        pass
    return {}


def number(value):
    try:
        n = float(value)
        return n if math.isfinite(n) else None
    except (ValueError, TypeError):
        return None


def price_text(price):
    if price >= 100:
        return f"${price:,.2f}"
    return f"${price:.5g}"


def change_text(value):
    if value is None:
        return '<span class="flat">—</span>'
    color, arrow = ("gain", "▲") if value > 0 else ("loss", "▼") if value < 0 else ("flat", "")
    return f'<span class="{color}">{arrow} {abs(value):.2f}%</span>'


def strategy(key):
    return str(key).replace("_", " ").title().replace("Diy ", "DIY ").replace(" Ev", " EV")


def fill_detail(row):
    net = number(row.get("net_return_pct"))
    result, tone = "", ""
    if row["action"] != "BUY":
        result = f"{net:+.2f}% net" if net is not None else "Net unavailable"
        if net:
            tone = "up" if net > 0 else "down"
    return [strategy(row["model"]), result, tone]


def recent_fills(ledger, now):
    """Group matching strategy executions and show the last five local-time fills."""
    import pandas as pd
    header = '<div class="fill-head"><h2>Recent fills</h2><span>Paper · Local</span><span>Realized P&amp;L</span></div>'
    empty = header + "<p>No recorded paper fills</p>"
    required = ["timestamp", "model", "action", "symbol", "token_address"]
    if ledger.empty or not set(required).issubset(ledger.columns):
        return empty
    stamps = pd.to_datetime(ledger.timestamp, errors="coerce", format="mixed")
    valid = ledger.action.isin(["BUY", "SELL", "PARTIAL_SELL"]) & (stamps <= now)
    valid &= ledger[required].notna().all(axis=1)
    ordered = ledger.loc[valid].assign(stamp=stamps[valid]).sort_values("stamp", kind="stable")
    groups, rows = {}, []
    for row in ordered.iloc[::-1].itertuples(index=False):
        if len(groups) == 5 and row.stamp != last_stamp:
            break
        buy = row.action == "BUY"
        price = number(getattr(row, "entry_price" if buy else "exit_price", None))
        key = (row.stamp, row.token_address, row.action, price)
        if key not in groups and len(groups) == 5:
            continue
        last_stamp = row.stamp
        groups.setdefault(key, []).append(row)
    for (_, _, action, price), fills in groups.items():
        row = fills[0]
        buy = action == "BUY"
        pnl, color = "", ""
        if not buy:
            values = [number(getattr(fill, "realized_pnl_usd", None)) for fill in fills]
            pnl = "—"
            if None not in values:
                total = math.fsum(values)
                color = "gain" if total > 0 else "loss" if total < 0 else ""
                sign = "+" if total > 0 else "-" if total < 0 else ""
                pnl = f"{sign}${abs(total):.4f}"
        side = "PARTIAL SELL" if row.action == "PARTIAL_SELL" else row.action
        when = row.stamp.strftime("%H:%M" if row.stamp.date() == now.date() else "%b %d")
        amount = price_text(price) if price and price > 0 else "—"
        tone = "buy" if buy else "sell"
        rows.append(f'<div class="fill-row"><time>{when}</time><strong>{escape(str(row.symbol))}</strong>'
                    f'<span class="{tone}">{side}</span><b>{amount}</b>'
                    f'<b class="pnl {color}">{pnl}</b></div>')
    return header + "".join(rows) if rows else empty


def trade_alerts(ledger, snapshots, state, specs, now, history, watches=None):
    """Return new ledger fills and watch transitions, once per dashboard session."""
    groups = {}
    if watches is None:
        watches = {}
    filled = set()
    latest_action = {}
    seen = history.setdefault("fills", {})
    cutoff = now - GAP
    for event in list(seen):
        if seen[event] < cutoff:
            del seen[event]

    def add(kind, mint, stamp, symbol, price, label, result="", tone=""):
        key = (kind, mint, stamp, price)
        card = groups.setdefault(key, {
            "kind": kind, "symbol": str(symbol)[:30], "time": stamp.strftime("%H:%M:%S"),
            "price": price_text(price) if price and price > 0 else "Price unavailable",
            "rows": [],
        })
        card["rows"].append([label, result, tone])

    for stamp, row in window_rows(ledger, "timestamp", now, 1):
        action = row.get("action")
        if action not in ("BUY", "SELL", "PARTIAL_SELL"):
            continue
        model, mint = row.get("model"), row.get("token_address")
        if not isinstance(model, str) or not isinstance(mint, str):
            continue
        latest_action[model] = (stamp, action, mint)
        event = (stamp, model, mint, action, str(row.get("reason", "")))
        if stamp < cutoff or event in seen:
            continue
        price = number(row.get("entry_price" if action == "BUY" else "exit_price"))
        seen[event] = stamp
        filled.add(mint)
        add(action, mint, stamp, row.get("symbol"), price, *fill_detail(row))

    quotes = {}
    for stamp, row in window_rows(snapshots, "timestamp", now, 1):
        mint = row.get("token_address")
        if stamp >= cutoff and isinstance(mint, str):
            quotes[mint] = (stamp, row)
    models = state.get("models", {}) if isinstance(state, dict) else {}
    holds = {}
    for model, book in models.items():
        pos = book.get("position") if isinstance(book, dict) else None
        if not isinstance(pos, dict):
            continue
        mint = pos.get("token_address")
        last = latest_action.get(model)
        if last and (last[1] == "SELL" or last[2] != mint):
            continue
        holds.setdefault(mint, []).append((model, pos))

    active = set()
    previous = history.get("watches", set())
    for mint, (stamp, row) in quotes.items():
        price = number(row.get("price_usd"))
        if not price or price <= 0:
            continue
        momentum = row.get("momentum_state")
        symbol = row.get("symbol", "—")
        if momentum == "BUILDING":
            watches["surge", mint] = (stamp, symbol, "Building")
        if momentum == "SURGING":
            key = ("SURGE", mint)
            active.add(key)
            bought = any(t >= stamp and action == "BUY" and token == mint
                         for t, action, token in latest_action.values())
            if not bought and mint not in holds and mint not in filled:
                watches["buy", mint] = (stamp, symbol, "Surging")
            if key not in previous and ("buy", mint) in watches:
                change = number(row.get("price_5m"))
                add("BUY_WATCH", mint, stamp, symbol, price, "Surging · scanner",
                    f"{change:+.2f}% in 5m" if change is not None else "")
        for model, pos in holds.get(mint, []):
            entry = number(pos.get("entry_price"))
            if not entry or entry <= 0 or str(pos.get("entry_time", "")) > stamp.isoformat():
                continue
            move = (price / entry - 1) * 100
            reason = ""
            if model in specs and move <= specs[model].stop_pct + 1:
                reason = "Stop zone"
            elif momentum == "FADING":
                reason = "Fading"
            elif (number(pos.get("decay_confirmations")) or 0) > 0:
                reason = "Momentum decay"
            if reason:
                if ("sell", mint) not in watches or reason == "Stop zone":
                    watches["sell", mint] = (stamp, symbol, reason)
                key = (model, mint, pos.get("entry_time"), reason)
                active.add(key)
                if key not in previous and mint not in filled:
                    add("SELL_WATCH", mint, stamp, symbol, price, strategy(model),
                        f"{reason} · {move:+.2f}%")

    # Establish the baseline on connection, so opening a TV never replays old fills.
    if not snapshots.empty:
        history["watches"] = active
    if not history.get("started"):
        history["started"] = True
        return []
    cards = []
    for card in groups.values():
        for i in range(0, len(card["rows"]), 5):
            cards.append({**card, "rows": card["rows"][i:i+5]})
    return cards


def market_ticker(quotes, snapshots, confirmations, trades, now):
    items = []

    def add(label, symbol, body):
        items.append(f'<span class="quote"><em>{escape(label)}</em>'
                     f'<b>{escape(str(symbol)[:18])}</b>{body}</span>')

    for asset in ("BTC", "ETH", "SOL", "XRP", "DOGE"):
        row = quotes.get(asset + "/USD", {})
        stamp = number(row.get("timestamp"))
        price = number(row.get("last"))
        if stamp and -10 <= now.timestamp() - stamp <= 120 and price and price > 0:
            add("BITSTAMP", asset, price_text(price) + change_text(number(row.get("percent_change_24"))))
    if not items:
        add("BITSTAMP", "Quotes unavailable", "")

    # Use the latest scan per mint, ranked by momentum. Exclude old quotes.
    tokens = {}
    for stamp, row in window_rows(snapshots, "timestamp", now, 1):
        if now - stamp <= GAP and row.get("token_address"):
            tokens[row["token_address"]] = (stamp, row)
    for stamp, row in sorted(tokens.values(), key=lambda pair: number(pair[1].get("momentum_score")) or 0,
                             reverse=True)[:7]:
        price = number(row.get("price_usd"))
        if price and price > 0:
            add(f"SCAN {stamp:%H:%M}", row.get("symbol", "—"),
                price_text(price) + change_text(number(row.get("price_24h"))))

    for stamp, row in reversed(window_rows(confirmations, "logged_at", now, 1)[-3:]):
        source = str(row.get("source", "")).replace("_", " ").title()
        status = str(row.get("status", "")).replace("_", " ").capitalize()
        add(f"FEED {stamp:%H:%M}", row.get("symbol", "—"), escape(f"{source} · {status}"))

    for stamp, row in reversed(window_rows(trades, "timestamp", now, 6)[-3:]):
        action = str(row.get("action", "")).upper()
        model = str(row.get("model", "")).replace("_", " ").title()
        net = number(row.get("net_return_pct"))
        body = escape(model)
        if action == "SELL" and net is not None:
            body += " NET " + change_text(net)
        add(f"PAPER {action} {stamp:%H:%M}", row.get("symbol", "—"), body)

    return f"""<div class="ticker market"><div class="ticker-label">USD · 24H</div>
      <div class="ribbon" tabindex="0" role="region" aria-label="Crypto prices, confirmations and paper trades">
      <div class="crawl" data-scan="0"><div class="stories">{"".join(items)}</div></div>
      </div></div>"""


def news_ticker(news):
    label = """<div class="ticker-label"><svg viewBox="0 0 24 24" aria-hidden="true"
      fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round">
      <path d="M3 5h18v14H3zM7 9h4v6H7zM15 9h2M15 12h2M15 15h2"/></svg>CRYPTO NEWS</div>"""
    if not news:
        return f'<div class="ticker">{label}<div class="offline">News unavailable</div></div>'
    checked, articles = news[:2]
    source_label = "RSS" if len(news)>2 else "Cointelegraph"
    stories = []
    for published, title in articles[:12]:
        when = ""
        if published:
            fmt = "%H:%M" if published.date() == checked.date() else "%b %d · %H:%M"
            when = f"<time>{published.strftime(fmt)}</time>"
        stories.append(f'<span class="story">{when}{escape(title)}</span>')
    return f"""<div class="ticker">{label}
      <div class="ribbon" tabindex="0" role="region" aria-label="Latest cryptocurrency headlines">
        <div class="crawl" data-scan="{int(checked.timestamp())}">
          <div class="stories">{"".join(stories)}</div>
        </div>
      </div><div class="source">{source_label}</div></div>"""


BOARD_JS = r"""
function patch(current, next) {
  if (current.isEqualNode(next)) return;
  if (current.nodeName !== next.nodeName) {
    current.replaceWith(next.cloneNode(true));
    return;
  }
  if (current.nodeType === Node.TEXT_NODE) {
    current.nodeValue = next.nodeValue;
    return;
  }
  // The alert timer owns this slot across chart refreshes.
  if (current.classList.contains("alert-slot")) return;
  if (current.classList.contains("crawl")) {
    current.tape.update(next);
    return;
  }
  for (const attr of Array.from(current.attributes)) {
    if (!next.hasAttribute(attr.name)) current.removeAttribute(attr.name);
  }
  for (const attr of next.attributes) {
    if (current.getAttribute(attr.name) !== attr.value) current.setAttribute(attr.name, attr.value);
  }
  const children = Array.from(next.childNodes);
  children.forEach((child, index) => {
    if (index < current.childNodes.length) patch(current.childNodes[index], child);
    else current.append(child.cloneNode(true));
  });
  while (current.childNodes.length > children.length) current.lastChild.remove();
}

// Only add items beyond the right edge. Never change widths in the visible strip.
function startTape(track) {
  const belt = track.firstElementChild;
  const viewport = track.parentElement;
  const market = !!track.closest(".market");
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  let items = [], cursor = 0, offset = 0, width = 0, speed = 0, last = 0;
  let revision;
  function fill() {
    const target = viewport.clientWidth;
    if (!target || !items.length) return;
    while (!belt.firstElementChild ||
           belt.getBoundingClientRect().width - belt.firstElementChild.getBoundingClientRect().width < target + 1) {
      const item = items[cursor].cloneNode(true);
      belt.append(item);
      cursor = (cursor + 1) % items.length;
      if (!item.getBoundingClientRect().width) break;
    }
    width = belt.firstElementChild?.getBoundingClientRect().width || 0;
    speed = parseFloat(getComputedStyle(track).fontSize) * (market ? 5.3 : 4.4);
  }
  function update(next) {
    items = Array.from(next.firstElementChild.children);
    if (!market && revision !== next.dataset.scan) cursor = 0;
    revision = next.dataset.scan;
    cursor %= Math.max(1, items.length);
    if (reduced.matches) {
      belt.replaceChildren(...items.map(item => item.cloneNode(true)));
      return;
    }
    fill();
  }
  function move(now) {
    if (!track.isConnected) {
      observer.disconnect();
      return;
    }
    if (!reduced.matches && width) {
      offset += Math.min(now - (last || now), 75) * speed / 1000;
      if (offset >= width) {
        offset -= width;
        belt.firstElementChild.remove();
        fill();
      }
      track.style.transform = "translate3d(" + (-offset) + "px,0,0)";
    }
    last = now;
    requestAnimationFrame(move);
  }
  const initial = track.cloneNode(true);
  belt.replaceChildren();
  track.tape = {update};
  update(initial);
  const observer = new ResizeObserver(() => { if (!reduced.matches) fill(); });
  observer.observe(viewport);
  requestAnimationFrame(move);
}

function enqueueAlerts(display, cards) {
  const slot = display.querySelector(".alert-slot");
  const queue = display.pendingAlerts ||= [];
  const labels = {BUY:"Paper buy", SELL:"Paper sell", PARTIAL_SELL:"Partial paper sale",
                  BUY_WATCH:"Buy watch", SELL_WATCH:"Sell watch"};
  const watch = card => card.kind.endsWith("_WATCH");
  for (const card of cards) {
    if (!watch(card)) {
      for (let i = queue.length-1; i >= 0; i--) {
        if (watch(queue[i]) && queue[i].symbol === card.symbol) queue.splice(i,1);
      }
    }
    queue.push(card);
  }
  queue.sort((a,b) => Number(watch(a))-Number(watch(b)));
  function showNext() {
    if (!display.isConnected || slot.firstElementChild || !queue.length) return;
    const card = queue.shift();
    const box = document.createElement("div");
    box.className = "trade-alert " + (watch(card) ? "watch" : card.kind.toLowerCase());
    box.setAttribute("role","status");
    function line(cls, left, right, tone="") {
      const row = document.createElement("div");
      row.className = "line " + cls;
      const text = document.createElement("span");
      text.textContent = left;
      const value = document.createElement("b");
      value.textContent = right;
      value.className = tone;
      row.append(text, value);
      box.append(row);
    }
    const pages = Math.ceil(card.rows.length / 5);
    const count = pages > 1 ? " · 1/" + pages : "";
    line("tag", labels[card.kind] + count, card.time);
    line("instrument", card.symbol, card.price);
    for (const [name, result, tone] of card.rows.slice(0,5)) line("result", name, result, tone);
    slot.replaceChildren(box);
    const timer = document.createElement("div");
    timer.className = "timer";
    box.append(timer);
    const duration = 10000;
    if (!matchMedia("(prefers-reduced-motion: reduce)").matches) {
      timer.animate([{transform:"scaleX(1)"},{transform:"scaleX(0)"}],{duration,fill:"forwards"});
    }
    setTimeout(() => {box.remove(); showNext();}, duration);
  }
  showNext();
}

function pulseWatches(display) {
  const active = new Set();
  const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
  display.querySelectorAll(".coin-row.watch").forEach(row => {
    const key = row.parentElement.className + ":" + row.textContent;
    active.add(key);
    if (reduced || display.activeWatches?.has(key)) return;
    const color = getComputedStyle(row).getPropertyValue("--ink").trim();
    row.animate([
      {backgroundColor:"transparent", boxShadow:"none"},
      {backgroundColor:color+"35", boxShadow:"0 0 12px "+color+"40"},
      {backgroundColor:"transparent", boxShadow:"none"}
    ], {duration:1250, iterations:4, easing:"ease-in-out"});
  });
  display.activeWatches = active;
}

function showChart(root, mode) {
  const group = root.querySelector(".chart-switch");
  if (!group) return;
  const view = mode === "auto" ? group.dataset.auto : mode;
  group.querySelectorAll("button").forEach(button =>
    button.setAttribute("aria-pressed", String(button.dataset.mode === mode)));
  root.querySelectorAll("[data-view]").forEach(panel => {
    panel.hidden = panel.dataset.view !== view;
  });
}

export default function({parentElement, data}) {
  const display = parentElement.querySelector("#display");
  const template = document.createElement("template");
  template.innerHTML = data.markup;
  const next = template.content.firstElementChild;
  // The board survives Streamlit refreshes. A new page starts in Auto.
  if (!display.chartMode) {
    display.chartMode = "auto";
    display.addEventListener("click", event => {
      const button = event.target.closest(".chart-switch button[data-mode]");
      if (!button) return;
      display.chartMode = button.dataset.mode;
      showChart(display, display.chartMode);
    });
  }
  showChart(next, display.chartMode);
  if (!display.firstElementChild) display.append(next);
  else patch(display.firstElementChild, next);
  pulseWatches(display);
  display.querySelectorAll(".crawl").forEach(track => {
    if (!track.tape) startTape(track);
  });
  if (display.lastAlertBatch !== data.markup) {
    display.lastAlertBatch = data.markup;
    enqueueAlerts(display, data.alerts);
  }
}
"""


def activity_column(ai, events, health, news, now):
    import pandas as pd

    def metric(label, value, full=None):
        return (f'<div class="line metric"><span title="{full or label}">{label}</span>'
                f'<b>{escape(str(value))}</b></div>')

    def pair(left, right):
        return f'<div class="metric-pair">{metric(*left)}{metric(*right)}</div>'

    def latest(stamp, token, result):
        return (f'<div class="event trade"><time>{stamp:%H:%M}</time>'
                f'<b>{escape(str(token))}</b><span>{escape(result)}</span></div>')

    today = now.date()
    luna = "<p>Review log unavailable</p>"
    if {"reviewed_at", "assessment", "symbol"}.issubset(ai.columns):
        reviews = ai[ai.reviewed_at.astype(str).str.startswith(today.isoformat())]
        positive = int((reviews.assessment.astype(str).str.upper() == "POSITIVE").sum())
        luna = pair(("Calls", len(reviews), "Luna calls"), ("Positive", positive, "Positive reviews"))
        for row in reviews.tail(2).iloc[::-1].itertuples():
            try:
                stamp = datetime.fromisoformat(str(row.reviewed_at))
            except ValueError:
                continue
            luna += latest(stamp, row.symbol, str(row.assessment).capitalize())

    headlines = "<p>News unavailable</p>"
    if news and len(news)>2:
        checked,articles,info=news
        count=sum(pub.date()==today for pub,_ in articles)
        headlines=(pair(("Scanned",len(articles),"Unique headlines published in the last 24 hours"),
                        ("Useful",info.get("useful","—"),"Unique token matches with a catalyst or directional sentiment")) +
                   pair(("Sources",info["sources"],"Responded in the last 15 minutes"),
                        ("Last OK",checked.strftime("%H:%M"),"Last successful refresh")) +
                   f"<p>Today · {count} &nbsp; Trending · "+escape(info["trends"])+"</p>")
    elif news:
        checked, articles = news
        dates = [stamp.date() if stamp else None for stamp, _ in articles]
        headlines = (pair(("Scanned", len(dates), "Headlines scanned"),
                          ("Today", dates.count(today), "Published today"))
                     + f"<p>Cointelegraph RSS · Scan {checked:%H:%M}</p>")

    whale = "<p>Wallet events unavailable</p>"
    if {"detected_at_utc", "estimated_spend_usd", "token_symbol", "wallet"}.issubset(events.columns):
        stamps = pd.to_datetime(events.detected_at_utc, utc=True, errors="coerce", format="mixed")
        midnight = datetime.combine(today, datetime.min.time()).astimezone()
        buys = events.loc[(stamps >= midnight) & (stamps <= now.astimezone())].copy()
        buys["stamp"] = stamps.loc[buys.index]
        buys = buys.sort_values("stamp")
        amounts = pd.to_numeric(buys.estimated_spend_usd, errors="coerce")
        total = f"${amounts.sum():,.0f}" if amounts.notna().all() else "—"
        whale = (pair(("Buys", len(buys), "Buys detected"),
                      ("Wallets", buys.wallet.nunique(), "Active wallets"))
                 + metric("Est. buy volume", total))
        for idx, row in buys.tail(3).iloc[::-1].iterrows():
            amount = amounts.loc[idx]
            whale += latest(row.stamp.to_pydatetime().astimezone(), row.token_symbol,
                            f"${amount:,.2f}" if pd.notna(amount) else "—")
    try:
        updated = datetime.fromisoformat(health["observed_at_utc"]).astimezone().replace(tzinfo=None)
        state = "Delayed" if now - updated > GAP else escape(str(health["status"]))
        whale += f"<p>Wallet monitor · {state} · {updated:%H:%M}</p>"
    except (ValueError, TypeError, KeyError):
        whale += "<p>Monitor status unavailable</p>"
    return f"""<aside class="activity">
      <h2>Market intelligence</h2>
      <h3>Luna · Today</h3>{luna}
      <h3>News · Rolling 24h</h3>{headlines}
      <h3>Whale buys · Today</h3>{whale}
    </aside>"""


# CRYP-30 read-only paper comparison
LEDGER = (Path.home() / "Documents/Codex/2026-12-15" /
          "codex-stocktracker-execution-needs-to-accelerate/cryp30/forward.db")
VERSION = "ecde808b57bb690d04cb757c6132dfcc81a1fe9002b77ae43de3a7266a3f0f75"


NEWS_DIR = LEDGER.parent.parent / "cryp31"
NEWS_VERSION = "7ab2d66cd31d8ade07b68d6429431ae4f60e5c7647de8d597b2e536db267701a"


def news_cache(path=NEWS_DIR/"dashboard.json", now=None):
    """Read the shared collector snapshot. Never trigger provider calls on refresh."""
    now = now or datetime.now()
    try:
        data = json.loads(path.read_text(encoding="utf8"))
        checked = datetime.fromtimestamp(data["last"])
        if not 0 <= (now-checked).total_seconds() < 900:
            return None
        visible = {i for i,r in enumerate(data["rows"]) if 0 <= now.timestamp()-r[0] < 86400}
        articles = [(datetime.fromtimestamp(ts), f"{source} · {title}")
                    for i,(ts,title,source) in enumerate(data["rows"]) if i in visible]
        useful = "—" if data.get("useful") is None else len(visible.intersection(data["useful"]))
        info = dict(useful=useful,sources=f'{len(set(data["active"]))}/{data["total_sources"]}',
                    trends=" · ".join(list(data["trends"])[:3]) or "None yet")
        return checked,articles,info
    except (OSError, ValueError, TypeError, KeyError, OverflowError):
        return None


def news_probe(end, daily=False):
    return snapshot(end,daily,NEWS_DIR/"forward.db",NEWS_VERSION)


def snapshot(end, daily=False, ledger=LEDGER, version_pin=VERSION):
    start = end - timedelta(days=1) if daily else end.replace(hour=0, minute=0, second=0, microsecond=0)
    try:
        with closing(sqlite3.connect(ledger.resolve().as_uri()+"?mode=ro", uri=True, timeout=.25)) as db:
            initial, version = db.execute("SELECT start,version FROM config").fetchone()
            if version != version_pin:
                return {"status":"Study version changed"}
            records = db.execute("SELECT t,evidence FROM pairs WHERE t>=? AND t<? ORDER BY t",
                                 (start.isoformat(),end.isoformat())).fetchall()
        pairs = []
        for t, raw in records:
            p = json.loads(raw)
            stamp = datetime.fromisoformat(t)
            seen = datetime.fromisoformat(p["observed"])
            if seen < stamp or p["control"]["timestamp"] != t:
                raise ValueError("Invalid pair")
            if seen <= end:
                pairs.append((stamp,p))
        if not pairs:
            return {"status":"Awaiting paired scans"}
        stamp, last = pairs[-1]
        flags = []
        if end - stamp > timedelta(minutes=30):
            flags.append("Delayed")
        if datetime.fromisoformat(initial) > start:
            flags.append("Partial day")
        if any(not p["scores"] or p["capped"] or p["interval_seconds"] > 1800 for _,p in pairs):
            flags.append("Limited coverage")
        rows = []
        for label,key in [("Control","control"),("Dynamic","dynamic"),("Matched static","matched")]:
            if key == "control":
                events = [e for _,p in pairs for e in p["control_trades"]]
                held = bool(last["control"]["open_symbol"])
            else:
                views = [p if key == "dynamic" else p["matched"] for _,p in pairs]
                events = [e for v in views for e in v["events"]]
                held = bool(views[-1]["book"].get("position"))
            closes = [e for e in events if e["action"] == "SELL"]
            pnl = sum(float(e["realized_pnl_usd"]) for e in closes)
            if not math.isfinite(pnl):
                raise ValueError("Invalid P&L")
            rows.append(dict(name=label, buys=sum(e["action"]=="BUY" for e in events),
                             closes=len(closes), held=int(held), pnl=pnl,
                             gaps=sum(e.get("reason")=="no_matching_quote" for e in events)))
        return dict(status=" · ".join(flags), time=stamp.strftime("%H:%M"), cycles=len(pairs),
                    rows=rows, hits=sum(bool(s.get("news",{}).get("bonus")) if version_pin==NEWS_VERSION
                                        else bool(s["hits"]) for _,p in pairs for s in p["scores"]))
    except Exception:
        return {"status":"Comparison unavailable"}


def strip(data):
    if "rows" not in data:
        return '<div style="color:#ffcd76">Novelty · '+escape(data["status"])+'</div>'
    cells = []
    for r in data["rows"][:2]:
        color = "#56e1c5" if r["name"]=="Dynamic" else "#9ed1ff"
        cells.append(f'<span><b style="color:{color}">{r["name"]}</b> &nbsp;'
                     f'{r["buys"]} buys · {r["closes"]} closed · {r["held"]} open · '
                     f'<b>{r["pnl"]:+.4f}</b></span>')
    return ('<div style="display:flex;align-items:center;flex-wrap:wrap;justify-content:space-between;'
            'gap:.3em 1em;font-size:.85em;padding:.32em .5em;background:#112337;flex:none">'
            '<b>Novelty · Today · Realized USDC</b>'+''.join(cells)+
            f'<span style="color:#ffcd76">{escape(data["status"])}</span>'
            f'<span>{data["cycles"]} scans · {data["hits"]} news boosts · {data["time"]} PT</span></div>')


def eod(day):
    return news_probe(datetime.fromisoformat(day+"T16:00:00"), daily=True)


def appendix(data, html=False):
    title = "Novelty probes · Paper only"
    if "rows" not in data:
        return f'<p>{title} · {escape(data["status"])}</p>' if html else title+" · "+data["status"]
    rows = [["Measure"]+[r["name"] for r in data["rows"]]]
    for label,key in [("Buys","buys"),("Closed","closes"),("Open","held"),
                      ("Realized USDC","pnl"),("Missing entry quotes","gaps")]:
        rows.append([label]+["—" if key=="gaps" and r["name"]=="Control" else
                             f'{r[key]:+.6f}' if key=="pnl" else str(r[key]) for r in data["rows"]])
    text = (f'{data["cycles"]} paired scans through {data["time"]} PT · {data["hits"]} news boosts. '
            'Prior 4 PM to 4 PM Pacific, one scan behind. Dynamic and matched static use shared '
            'paper quotes and estimated exit costs. Both are excluded from totals. '+data["status"])
    if html:
        parts = []
        for i,row in enumerate(rows):
            tag = "th" if i==0 else "td"
            parts.append("<tr>"+"".join(f"<{tag}>{escape(v)}</{tag}>" for v in row)+"</tr>")
        return f"<h2>{title}</h2><p>{escape(text)}</p><table>"+''.join(parts)+"</table>"
    rows.insert(1,["---"]*4)
    return "## "+title+"\n\n"+text+"\n\n"+"\n".join("| "+" | ".join(row)+" |" for row in rows)


def brief(data):
    if "rows" not in data:
        return "Novelty · "+data["status"]
    return "Novelty realized USDC · "+" / ".join(
        f'{r["name"]} {r["pnl"]:+.4f}' for r in data["rows"][:2])+f' · {data["time"]} PT '+data["status"]
