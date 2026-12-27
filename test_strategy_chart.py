import unittest
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from strategy_chart import recent_equity, strategy_chart, scanner_panel, confirmation_panel


class PanelTest(unittest.TestCase):
    def test_return_axis_fits_both_sides_independently(self):
        from strategy_chart import return_axis
        for sign in (1, -1):
            moves = [sign * x for x in (-9, -5.5, 0, 45.22, 67.52)]
            low, high, step = return_axis(moves)
            self.assertLess(low, min(moves))
            self.assertGreater(high, max(moves))
            self.assertLess(high - low, 100)
            self.assertGreater(step, 0)
        for moves in ([0], [0.0001], [5, 10], [-1, -2]):
            low, high, step = return_axis(moves)
            self.assertLess(low, 0)
            self.assertGreater(high, 0)
            self.assertGreaterEqual(step, .01)

    def test_daily_summary(self):
        from strategy_chart import daily_paper_summary
        today = self.now.date().isoformat()
        frame = self.frame([
            ("2026-12-21", "SELL", 10, 5), (today, "BUY", 20, None),
            (today, "PARTIAL_SELL", 2, 1), (today, "SELL", 10, 2),
            (today, "SELL", 30, -3), (today, "SELL", 10, 0),
        ], columns=["date", "action", "size_usdc", "realized_pnl_usd"])
        figures, realized, deployed = daily_paper_summary(frame, self.now)
        self.assertEqual(list(figures.values()), ["-2.00%", "$-1.0000", "3", "1 / 1"])
        self.assertEqual((realized, deployed), (-1, 50))
        self.assertEqual(daily_paper_summary(frame.iloc[:1], self.now)[1:], (0, 0))
        self.assertEqual(daily_paper_summary(self.frame(), self.now)[1:], (None, None))

    def test_recent_fills(self):
        from strategy_chart import recent_fills
        def fill(hours, action, model):
            return dict(timestamp=(self.now-timedelta(hours=hours)).isoformat(),
                        action=action, model=model, symbol="ABC", token_address="mint",
                        entry_price=1.25, exit_price=1.3, net_return_pct=3.21)
        rows = [fill(26, "SELL", "fast_exit"), fill(28, "BUY", "balanced_ev"),
                fill(26, "SELL", "balanced_ev"), fill(-1, "BUY", "test")]
        html = recent_fills(self.frame(rows), self.now)
        self.assertEqual(html.count('class="fill-row"'), 2)
        self.assertLess(html.index("SELL"), html.index("BUY"))
        self.assertIn("Dec 20", html)
        self.assertIn("$1.3<", html)
        self.assertIn("$1.25<", html)
        self.assertIn('class="pnl ">—', html)
        rows[0]["realized_pnl_usd"] = .013
        rows[2]["realized_pnl_usd"] = -.002
        html = recent_fills(self.frame(rows), self.now)
        self.assertIn('class="pnl gain">+$0.0110', html)
        self.assertIn('class="pnl "></b>', html)
        rows.extend(fill(i, "BUY", "fast_exit") for i in range(5))
        rows.append(dict(fill(0, "PARTIAL_SELL", "fast_exit"), symbol="<abc>", realized_pnl_usd=-.002632))
        html = recent_fills(self.frame(rows), self.now)
        self.assertEqual(html.count('class="fill-row"'), 5)
        self.assertIn("PARTIAL SELL", html)
        self.assertIn('class="pnl loss">-$0.0026', html)
        self.assertIn("&lt;abc&gt;", html)
        self.assertNotIn("Dec 20", html)
        self.assertIn("No recorded", recent_fills(self.frame(), self.now))

    def test_activity_watch_and_fill(self):
        from strategy_chart import coin_activity, trade_alerts
        stamp = self.now.isoformat()
        common = dict(token_address="mint", symbol="ABC", timestamp=stamp)
        logs = self.frame([dict(**common, action="SELL", exit_price=.01, model="fast_exit")])
        snaps = self.frame([dict(**common, price_usd=.01, momentum_state="FADING")])
        state = {"models": {name: {"position":dict(token_address="mint", entry_price=.02)}
                            for name in ("fast_exit", "patient_runner")}}
        watches = {}
        trade_alerts(logs, snaps, state, {}, self.now, {}, watches)
        html = coin_activity(logs, snaps, watches, self.now)
        self.assertIn("Fading", html)
        self.assertIn("$0.01", html)
        self.assertEqual(html.count("ABC"), 2)
        self.assertEqual(html.count("WATCH"), 1)
        del state["models"]["patient_runner"]
        watches = {}
        trade_alerts(logs, snaps, state, {}, self.now, {}, watches)
        self.assertFalse(watches)

    def test_fresh_chart_surge_overrides_scanner_label(self):
        from strategy_chart import coin_activity
        def scan(name, age, price, change, state):
            return dict(timestamp=(self.now-timedelta(minutes=age)).isoformat(),
                        token_address=name, symbol=name, price_usd=price,
                        price_5m=change, momentum_state=state)
        scans = self.frame([scan("ELONIUS", 50, 100, 0, "NEUTRAL"),
                            scan("ELONIUS", 1, 153.98, 8.97, "FADING"),
                            scan("ZRC", 16, 1, 124, "SURGING"),
                            scan("OLD", 7, 1, 50, "SURGING"),
                            scan("OLD", 1, 1, 0, "NEUTRAL"),
                            scan("FAST", 0, 2, 7, "BUILDING")])
        watches = {("surge","FAST"): (self.now,"FAST","Building")}
        html = coin_activity(self.frame(), scans, watches, self.now)
        self.assertIn("+53.98% 1h", html)
        self.assertIn("+7.00% 5m", html)
        self.assertLess(html.index("ELONIUS"), html.index("FAST"))
        self.assertEqual(html.count("FAST"), 1)
        self.assertNotIn("ZRC", html)
        self.assertNotIn("OLD", html)

    def test_coin_window_and_watch_transitions(self):
        from strategy_chart import coin_activity, trade_alerts
        def row(minutes, state, sym="<COIN>"):
            return dict(timestamp=(self.now-timedelta(minutes=minutes)).isoformat(), symbol=sym,
                        token_address=sym, price_usd=.123, price_5m=12 if state == "SURGING" else 2, momentum_state=state)
        snapshots = self.frame([row(0, "BUILDING"),row(361, "SURGING", "OLD")])
        ledger = self.frame()
        watches = {}
        trade_alerts(ledger, snapshots, {}, {}, self.now, {}, watches)
        html = coin_activity(ledger, snapshots, watches, self.now)
        self.assertIn("Building", html)
        self.assertIn("&lt;COIN&gt;", html)
        self.assertNotIn("OLD", html)
        snapshots = self.frame([row(1, "SURGING"),row(0, "SURGING")])
        watches = {}
        trade_alerts(ledger, snapshots, {}, {}, self.now, {}, watches)
        html = coin_activity(ledger, snapshots, watches, self.now)
        self.assertEqual(html.count("+12.00% 5m"), 1)
        self.assertIn(("buy", "<COIN>"), watches)
        self.assertNotIn("Building", html)
        ledger = self.frame([dict(row(0,"SURGING"),action="BUY",model="fast_exit",entry_price=.123)])
        watches = {}
        trade_alerts(ledger, snapshots, {}, {}, self.now, {}, watches)
        self.assertFalse(watches)
        self.assertIn("$0.123", coin_activity(ledger, snapshots, watches, self.now))

    def test_trade_alerts(self):
        from strategy_chart import trade_alerts
        history = {}
        rows = []
        def poll():
            return trade_alerts(self.frame(rows), self.frame(), {}, {}, self.now, history)
        def fill(model, action, net=None):
            rows.append(dict(model=model, timestamp=self.now.isoformat(), symbol="ABC",
                             token_address="mint", action=action, entry_price=1.25,
                             exit_price=1.30, net_return_pct=net))
        fill("prior", "BUY")
        self.assertEqual(poll(), [])
        fill("fast_exit", "BUY")
        fill("balanced_ev", "BUY")
        buy, = poll()
        self.assertEqual(buy["price"], "$1.25")
        self.assertEqual(len(buy["rows"]), 2)
        self.assertEqual(poll(), [])
        fill("fast_exit", "SELL", -1.05)
        fill("staged_runner", "PARTIAL_SELL", 3.21)
        sale, partial = poll()
        self.assertEqual(sale["price"], "$1.3")
        self.assertEqual(sale["rows"][0], ["Fast Exit", "-1.05% net", "down"])
        self.assertEqual(partial["rows"][0][1:], ["+3.21% net", "up"])
        self.assertFalse(poll())

    def test_watches_only_on_transitions(self):
        from strategy_chart import trade_alerts
        from types import SimpleNamespace
        history = {}
        state = {"models": {}}
        def poll(momentum, price):
            snap = self.frame([dict(timestamp=self.now.isoformat(), token_address="x",
                               symbol="ABC", momentum_state=momentum, price_usd=price, price_5m=11)])
            return trade_alerts(self.frame(), snap, state, {"fast_exit": SimpleNamespace(stop_pct=-4)},
                                self.now, history)
        self.assertFalse(poll("STEADY", 1))
        self.assertEqual(poll("SURGING", 1)[0]["kind"], "BUY_WATCH")
        self.assertFalse(poll("SURGING", 1.1))
        state["models"]["fast_exit"] = {"position": dict(token_address="x", entry_price=1)}
        self.assertFalse(poll("STEADY", 1))
        self.assertEqual(poll("FADING", 1)[0]["kind"], "SELL_WATCH")
        self.assertFalse(poll("FADING", 1))
        self.assertIn("Stop zone", poll("STEADY", .965)[0]["rows"][0][1])

    def test_market_tape(self):
        from strategy_chart import market_ticker
        old = self.now - timedelta(minutes=11)
        quotes = {"BTC/USD": dict(timestamp=self.now.timestamp(), last="42000", percent_change_24="1.5"),
                  "ETH/USD": dict(timestamp=old.timestamp(), last=2000)}
        scans = self.frame([dict(timestamp=t.isoformat(), token_address=s, symbol=s,
                                 price_usd=0.00123, price_24h=-5)
                            for t, s in [(self.now, "<A>"), (old, "OLD")]])
        news = self.frame([dict(logged_at=self.now.isoformat(), symbol="ABC", source="BIRDEYE", status="NO_HIT")])
        trades = self.frame([dict(timestamp=self.now.isoformat(), symbol="ABC", action="SELL",
                                  model="balanced_ev", net_return_pct=-0.57)])
        html = market_ticker(quotes, scans, news, trades, self.now)
        for expected in ("$42,000.00", "▲ 1.50%", "&lt;A&gt;", "▼ 5.00%", "No hit",
                         "PAPER SELL", "NET", "▼ 0.57%"):
            self.assertIn(expected, html)
        self.assertNotIn("OLD", html)
        self.assertNotIn("ETH", html)

    def test_market_offline(self):
        from strategy_chart import market_ticker, change_text
        empty = self.frame()
        self.assertIn("Quotes unavailable", market_ticker({}, empty, empty, empty, self.now))
        self.assertIn('class="flat"', change_text(0))
        self.assertIn("—", change_text(None))

    def test_activity_local_day(self):
        from strategy_chart import activity_column
        ai = self.frame([dict(reviewed_at=self.now.isoformat(), assessment="POSITIVE", symbol="<A>")])
        events = self.frame([
            dict(detected_at_utc=(self.now - timedelta(minutes=m)).astimezone().isoformat(),
                 estimated_spend_usd=20, token_symbol="ABC", wallet="one")
            for m in (5, 15, 45)
        ])
        html = activity_column(ai, events, {}, (self.now, [(self.now, "A"), (None, "B")]), self.now)
        self.assertIn("$40", html)
        self.assertIn("&lt;A&gt;", html)
        self.assertEqual(html.count('class="metric-pair"'), 3)
        self.assertIn('title="Published today">Today</span><b>1', html)
        self.assertIn('title="Active wallets">Wallets</span><b>1', html)

    def test_headline_deduplication(self):
        from unittest.mock import patch
        from strategy_chart import headline_scan
        with patch("requests.get") as fetch:
            response = fetch.return_value.__enter__.return_value
            response.status_code = 200
            item = b"<item><title>Example</title><guid>1</guid></item>"
            response.iter_content.return_value = [b"<rss><channel>", item, item, b"</channel></rss>"]
            self.assertEqual(len(headline_scan()[1]), 1)
            response.status_code = 429
            self.assertIsNone(headline_scan())

    def test_ticker_order_escaping_and_limit(self):
        from unittest.mock import patch
        from strategy_chart import headline_scan, news_ticker
        with patch("requests.get") as fetch:
            response = fetch.return_value.__enter__.return_value
            response.status_code = 200
            response.iter_content.return_value = [b"""<rss><channel>
            <item><title>Older</title><pubDate>Tue, 22 Dec 2026 10:00:00 GMT</pubDate></item>
            <item><title>&lt;script&gt;New</title><pubDate>Tue, 22 Dec 2026 11:00:00 GMT</pubDate></item>
            </channel></rss>"""]
            html = news_ticker(headline_scan())
            self.assertLess(html.index("&lt;script&gt;New"), html.index("Older"))
            self.assertNotIn("<script>New", html)
        self.assertIn("unavailable", news_ticker(None))
        self.assertEqual(news_ticker((self.now, [(None, "Title")]*20)).count('class="story"'), 12)

    def setUp(self):
        import pandas as pd
        self.frame = pd.DataFrame
        self.now = datetime(2026, 12, 22, 0, 30)

    def test_scans(self):
        data = self.frame([
            dict(timestamp="2026-12-21T23:59:50", symbol="A", momentum_score=15),
            dict(timestamp="2026-12-22T00:00:01", symbol="B", momentum_score=40),
            dict(timestamp="2026-12-22T00:26:00", symbol="<C>", momentum_score=3),
            dict(timestamp="2026-12-22T00:27:00", symbol="D", momentum_score=-5),
        ])
        panel = scanner_panel(data, self.now)
        self.assertEqual(panel.count("<circle"), 2)
        self.assertIn("&lt;C&gt; · 3 pts", panel)
        self.assertNotIn('stroke="#75c6ff"', panel)

    def test_confirmation_boundaries(self):
        data = self.frame([
            dict(logged_at=(self.now-timedelta(minutes=m)).isoformat(),
                 status=status, bonus=bonus, source="<feed>", symbol="A")
            for m, status, bonus in [(360,"NO_HIT",0), (359,"ERROR",0),
                                     (30,"HIT",2), (0,"NO_HIT",0), (-1,"HIT",2)]
        ])
        chart, feed = confirmation_panel(data, self.now)
        for label in ("1 positive", "1 error", "1 no bonus"):
            self.assertIn(label, chart)
        self.assertNotIn("<Feed>", feed)
        self.assertEqual(feed.count('class="event feed"'), 3)

    def test_unavailable(self):
        self.assertIn("No scanner", scanner_panel(self.frame(), self.now))
        self.assertIn("No confirmation", confirmation_panel(self.frame(), self.now)[0])


class HourChartTest(unittest.TestCase):
    def test_automatic_coin_chart_and_immediate_buy(self):
        import pandas as pd
        from strategy_chart import strategy_chart
        flat = "".join(f"2026-12-22T00:{minute},model{i},100\n"
                       for minute in (20, 28) for i in range(15))
        self.write(flat)
        scans = pd.DataFrame([
            dict(timestamp=f"2026-12-22T00:{minute}", token_address=str(i),
                 symbol=f"Coin{i}", price_usd=price)
            for i in range(7)
            for minute, price in [(20,100),(25,100+i),(29,100 if i == 6 else 100-i)]
        ])
        chart = strategy_chart(self.path, self.now, snapshots=scans)
        self.assertIn("Momentum coins", chart)
        self.assertIn("Coin6", chart)
        self.assertNotIn("Coin1", chart)
        self.assertNotIn("Coin0", chart)
        self.assertEqual(chart.count("--series:"), 5)
        board = strategy_chart(self.path, self.now, snapshots=scans, interactive=True)
        self.assertIn('data-mode="auto" aria-pressed="true"', board)
        self.assertIn('data-auto="coins"', board)
        self.assertIn('data-view="strategies" hidden', board)
        self.assertIn('data-view="coins">', board)
        self.assertIn("Top strategies", board)
        stale = scans.copy()
        stale["timestamp"] = (pd.to_datetime(stale.timestamp) - timedelta(minutes=11)).astype(str)
        self.assertIn("Top strategies", strategy_chart(self.path, self.now, snapshots=stale))
        board = strategy_chart(self.path, self.now, snapshots=stale, interactive=True)
        self.assertIn('data-auto="strategies"', board)
        self.assertIn("Waiting for two prices", board)
        buy = pd.DataFrame([dict(timestamp="2026-12-22T00:30", model="model14",
                                 action="BUY", symbol="Coin0", token_address="0",
                                 entry_price=100, size_usdc=1)])
        chart = strategy_chart(self.path, self.now, ledger=buy, snapshots=scans)
        self.assertIn("Top strategies", chart)
        self.assertIn("Model14", chart)
        self.assertIn("1 open", chart)
        board = strategy_chart(self.path, self.now, tv_mode=True, ledger=buy,
                               snapshots=scans, interactive=True)
        self.assertIn('data-auto="strategies"', board)
        self.assertIn('data-view="coins" hidden', board)
        self.assertIn("Coin6", board)
        self.assertNotIn("All 15 strategies flat", board)
        self.write(flat + "2026-12-22T00:25,model14,105\n")
        self.assertIn("Top strategies", strategy_chart(self.path, self.now, snapshots=scans))
        self.write(flat.replace("model14", "model13"))
        self.assertIn("Top strategies", strategy_chart(self.path, self.now, snapshots=scans))

    def test_mint_separation_and_window(self):
        import pandas as pd
        from strategy_chart import momentum_hour
        scans = pd.DataFrame([dict(timestamp=t, token_address=k, symbol="A", price_usd=p)
                              for t,k,p in [("2026-12-21T23:29","a",1),
                                            ("2026-12-21T23:59","a",10),
                                            ("2026-12-22T00:10","b",90),
                                            ("2026-12-22T00:15","a",0),
                                            ("2026-12-22T00:29","a",11),
                                            ("2026-12-22T00:31","a",90)]])
        data, _ = momentum_hour(scans, self.now)
        self.assertEqual(list(data), ["a"])
        self.assertEqual(len(data["a"]), 2)
        self.assertAlmostEqual(data["a"][-1][1], 10)

    def test_net_return_beats_open_priority_and_reversals(self):
        from strategy_chart import top_movers, line_colors
        def points(*values):
            return [(self.now - timedelta(minutes=i), v)
                    for i, v in enumerate(reversed(values))][::-1]
        data = {str(i): points(0, i) for i in range(7)}
        data["reversal"] = points(0, 4, -4, 0)
        data["delayed"] = [(self.now - timedelta(minutes=20), 0),
                           (self.now - timedelta(minutes=15), 50)]
        selected = top_movers(data, {"0": 0, "1": -1}, self.now)
        self.assertEqual(selected, ["6", "5", "4", "3", "2"])
        self.assertEqual(top_movers(data, {}, self.now, coin_mode=True), ["reversal", "6", "5", "4", "3"])
        boundary = self.now - timedelta(minutes=10)
        pair = [(boundary - timedelta(minutes=1), 0), (boundary, 5)]
        pool = {"fresh": pair, "old": data["delayed"], "single": pair[-1:]}
        self.assertEqual(top_movers(pool, {}, self.now, coin_mode=True), ["fresh"])
        self.assertEqual(top_movers(pool, {}, self.now + timedelta(seconds=1), coin_mode=True), [])
        data["open_tie"] = points(0, 12, 5)
        data["unpriced"] = points(0, 20)
        data["loss"] = points(0, -30)
        self.assertEqual(top_movers(data, {"open_tie": 0, "unpriced": None, "loss": -1}, self.now),
                         ["6", "open_tie", "5", "4", "3"])
        del data["open_tie"], data["unpriced"]
        next_five = top_movers(data, {str(i): 0 for i in range(7)}, self.now)
        self.assertEqual(next_five, ["6", "5", "4", "3", "2"])
        colors = line_colors(selected, {})
        updated = line_colors(next_five, colors)
        self.assertEqual(len(set(updated.values())), 5)
        self.assertEqual(colors["6"], updated["6"])

    def test_staged_partial(self):
        import pandas as pd
        from strategy_chart import marked_hour
        self.path.write_text("timestamp,model,equity,open_symbol\n"
                             "2026-12-22T00:20,staged_runner,100,A\n"
                             "2026-12-22T00:30,staged_runner,100,A\n")
        trades = pd.DataFrame([dict(timestamp=t, model="staged_runner", symbol="A",
                                    token_address="mint", action=a, entry_price=10,
                                    size_usdc=s, realized_pnl_usd=p)
                               for t,a,s,p in [("2026-12-22T00:20","BUY",20,0),
                                               ("2026-12-22T00:30","PARTIAL_SELL",10,1)]])
        snaps = pd.DataFrame([dict(timestamp="2026-12-22T00:30", token_address="mint", price_usd=12)])
        data, positions, _ = marked_hour(self.path, self.now, trades, snaps)
        self.assertAlmostEqual(data["staged_runner"][-1][1], 3)
        self.assertAlmostEqual(positions["staged_runner"], 2)

    def test_position_marks_and_close(self):
        import pandas as pd
        from strategy_chart import marked_hour
        def at(minutes):
            return (self.now - timedelta(minutes=minutes)).isoformat()
        self.path.write_text("timestamp,model,equity,open_symbol\n"
                             f"{at(24)},fast_exit,100,ABC\n"
                             f"{at(20)},fast_exit,100,ABC\n"
                             f"{at(10)},fast_exit,100,ABC\n"
                             f"{at(5)},fast_exit,101,\n")
        trades = pd.DataFrame([dict(timestamp=at(m), model="fast_exit", symbol="ABC",
                                    token_address="a", action=a, entry_price=10, size_usdc=20)
                               for m, a in [(90,"BUY"), (5,"SELL")]])
        snaps = pd.DataFrame([dict(timestamp=at(m), token_address=k, price_usd=p)
                              for m,k,p in [(25,"a",10),(21,"a",11),(20,"b",99),
                                            (13,"a",9),(4,"a",18)]])
        data, positions, gaps = marked_hour(self.path, self.now, trades, snaps)
        self.assertEqual([round(v, 5) for _, v in data["fast_exit"]], [0,2,2,-2,-2,1])
        self.assertFalse(positions)
        self.assertFalse(gaps["fast_exit"])
        earlier = self.now - timedelta(minutes=9)
        self.assertAlmostEqual(marked_hour(self.path, earlier, trades, snaps)[1]["fast_exit"], -2)
        self.assertIn("Open -2.0000 USD", strategy_chart(self.path, earlier, True, trades, snaps))

    def test_no_fabricated_price(self):
        import pandas as pd
        from strategy_chart import marked_hour
        self.path.write_text("timestamp,model,equity,open_symbol\n"
                             "2026-12-22T00:29,fast_exit,100,ABC\n")
        trades = pd.DataFrame([dict(timestamp="2026-12-21T23:00", model="fast_exit", symbol="ABC",
                                    token_address="a", action="BUY", entry_price=10, size_usdc=20)])
        snaps = pd.DataFrame([dict(timestamp=t, token_address="a", price_usd=12)
                              for t in ("2026-12-22T00:10", "2026-12-22T00:31")])
        data, positions, gaps = marked_hour(self.path, self.now, trades, snaps)
        self.assertFalse(data)
        self.assertIsNone(positions["fast_exit"])
        self.assertTrue(gaps["fast_exit"])

    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "model_equity.csv"
        self.now = datetime(2026, 12, 22, 0, 30)

    def write(self, rows):
        self.path.write_text("timestamp,model,equity\n" + rows)

    def test_hour_across_midnight_and_partial_write(self):
        self.write("2026-12-21T23:29,fast_exit,25\n"
                   "2026-12-21T23:30,fast_exit,10\n"
                   "2026-12-22T00:25,fast_exit,nan\n"
                   "2026-12-22T00:30,fast_exit,11\n"
                   "2026-12-22T00:31,fast_exit,15\n"
                   "2026-12-22T00:30,fast_exit,1")
        points = recent_equity(self.path, self.now)["fast_exit"]
        self.assertEqual(len(points), 2)
        self.assertAlmostEqual(points[-1][1], 10)
        self.assertRegex(strategy_chart(self.path, self.now), r"M110\.00 \d+\.\d{2} M1010\.00 ")
        later = self.now + timedelta(minutes=1)
        self.assertEqual(len(recent_equity(self.path, later)["fast_exit"]), 2)
        self.assertEqual(recent_equity(self.path, later)["fast_exit"][0][0], self.now)

    def test_empty_and_stale(self):
        self.assertIsNone(strategy_chart(self.path, self.now))
        self.write("bad,line\n2026-12-22T00:00,fast_exit,10\n")
        chart = strategy_chart(self.path, self.now)
        self.assertIn("Delayed", chart)
        self.assertNotIn('class="beacon"', chart)
        self.assertIsNone(strategy_chart(self.path, self.now + timedelta(hours=1)))

    def test_long_history_and_flat_series(self):
        self.write("2026-12-20T00:00,fast_exit,1\n" * 12000 +
                   "2026-12-22T00:25,fast_exit,12\n"
                   "2026-12-22T00:30,fast_exit,12\n")
        self.assertIn("+0.00%", strategy_chart(self.path, self.now))
