from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, mock
import sqlite3

import discord
import pandas as pd

import backtest
import discovery
import live_scanner
import overnight
import paper
import performance_engine as performance
import scanner_settings
import signal_journal as journal
import volume_engine
from breakout import breakout_event
from dashboard import report, render
from discord_bot import build_bot, can_manage_scanner
from execution import Costs
from liquidity_engine import evaluate_liquidity, fetch_etf_quotes

NOW = datetime(2025, 6, 4, 15, tzinfo=timezone.utc)


def quote(stamp, **overrides):
    return {"bid": 100, "ask": 100.1, "bid_size": 100, "ask_size": 100,
            "quote_time": int(stamp.timestamp() * 1000), "list_status": "LISTED",
            "trade_status": "RTH", **overrides}


class JournalTest(TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.path = Path(directory) / "test.db"
        self.enterContext(mock.patch.object(journal, "DB_FILE", self.path))
        self.enterContext(mock.patch.object(performance, "DB_FILE", self.path))
        journal.initialize_journal()
        performance.initialize_performance()

    def signal(self, *, age=5, passed=True):
        entry = NOW - timedelta(minutes=age)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("""
                INSERT INTO signals(symbol, candle_time, detected_at, session, etf,
                                    ask, liquidity_passed, setup)
                VALUES ('ABC', ?, ?, 'REGULAR', 'ABCL', 100.1, ?, 'BREAKOUT')
            """, (entry.isoformat(), entry.isoformat(), int(passed)))

    def test_original_journal_contract(self):
        latest = {"trend": 1, "time": NOW, "close": 100, "supertrend": 99, "vwap": 99}
        self.assertTrue(journal.record_signal("ABC", latest, "ABCL"))
        self.assertFalse(journal.record_signal("ABC", latest, "ABCL"))

    def test_forward_retries_until_executable_target_then_records_once(self):
        self.signal()
        self.assertEqual(performance.due_symbols(NOW, "REGULAR"), {"ABCL"})
        for stamp in (NOW - timedelta(seconds=1), NOW + timedelta(seconds=1)):
            self.assertEqual(performance.update_performance({"ABCL": quote(stamp)}, "REGULAR", now=NOW), 0)
        self.assertEqual(performance.update_performance({"ABCL": quote(NOW)}, "REGULAR", now=NOW), 1)
        self.assertEqual(performance.update_performance({"ABCL": quote(NOW)}, "REGULAR", now=NOW), 0)
        row = report(self.path, self.path.with_suffix(".json"))["forward"][0]
        self.assertEqual(row["status"], "RECORDED")
        self.assertLess(row["net_pct"], row["gross_pct"])

    def test_closed_session_finalizes_remaining_horizons(self):
        self.signal(age=61)
        self.assertEqual(performance.update_performance({}, "CLOSED", now=NOW), 4)
        rows = report(self.path, self.path.with_suffix(".json"))["forward"]
        self.assertEqual([row["status"] for row in rows],
                         ["MISSED_WINDOW"] * 3 + ["SESSION_CHANGED"])

    def test_failed_liquidity_terminal_status(self):
        self.signal(passed=False)
        self.assertFalse(performance.due_symbols(NOW, "REGULAR"))
        self.assertEqual(performance.update_performance({}, "REGULAR", now=NOW), 1)
        self.assertIn("ENTRY_BLOCKED", render(report(self.path, self.path.with_suffix(".json"))))

    def test_migrates_existing_tables_without_losing_legacy_returns(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("ALTER TABLE signals DROP COLUMN setup")
            for name in ("net_return_pct", "slippage_bps", "fee_bps"):
                db.execute(f"ALTER TABLE performance DROP COLUMN {name}")
            db.execute("INSERT INTO performance(signal_id,horizon_minutes,target_time,return_pct,status) "
                       "VALUES(1,5,'2025-01-01',2.0,'RECORDED')")
        journal.initialize_journal()
        performance.initialize_performance()
        data = report(self.path, self.path.with_suffix(".json"))
        self.assertEqual(data["forward"][0]["gross_pct"], 2)
        self.assertIsNone(data["forward"][0]["net_pct"])

    def test_paper_does_not_reuse_displayed_size_after_restart(self):
        self.signal(age=0)
        self.signal(age=0.05)
        entry = NOW + timedelta(seconds=5)
        snapshots = {"ABCL": quote(entry, ask_size=3)}
        paper.step(self.path, snapshots, "REGULAR", now=entry)
        paper.step(self.path, snapshots, "REGULAR", now=entry + timedelta(seconds=5))
        results = report(self.path, self.path.with_suffix(".json"))
        self.assertEqual(sum(row["quantity"] for row in results["paper"]), 3)

    def test_paper_requires_fresh_post_signal_quote_and_persists_fills(self):
        self.signal(age=0)
        paper.step(self.path, {"ABCL": quote(NOW)}, "REGULAR", now=NOW)
        self.assertEqual(report(self.path, self.path.with_suffix(".json"))["paper"], [])
        entry = NOW + timedelta(seconds=5)
        paper.step(self.path, {"ABCL": quote(entry, ask_size=3)}, "REGULAR", now=entry)
        exit_at = entry + timedelta(minutes=15)
        paper.step(self.path, {"ABCL": quote(exit_at, bid_size=2)}, "REGULAR", now=exit_at)
        self.assertEqual(report(self.path, self.path.with_suffix(".json"))["paper"][0]["status"], "OPEN")
        paper.step(self.path, {"ABCL": quote(exit_at)}, "REGULAR", now=exit_at)
        paper.step(self.path, {"ABCL": quote(exit_at)}, "REGULAR", now=exit_at)
        data = report(self.path, self.path.with_suffix(".json"))
        trade = data["paper"][0]
        self.assertEqual((trade["quantity"], trade["status"]), (3, "CLOSED"))
        self.assertAlmostEqual(trade["entry_cost"], 3 * Costs().buy(100.1))
        self.assertAlmostEqual(trade["exit_proceeds"], 3 * Costs().sell(100))
        self.assertLess(data["account"][0]["cash"], 10000)


class MarketTest(TestCase):
    def test_patterns_are_causal_and_symmetric(self):
        bars = pd.DataFrame(
            {"time": pd.date_range(NOW, periods=22, freq="5min"),
             "high": [101] * 20 + [103, 103], "low": [99] * 20 + [101, 100.99],
             "close": [100] * 20 + [102, 102]})
        self.assertEqual(breakout_event(bars.iloc[:-1]), ("BREAKOUT", 1, 101.0))
        self.assertEqual(breakout_event(bars), ("RETEST", 1, 101.0))
        mirrored = bars.assign(high=200-bars.low, low=200-bars.high, close=200-bars.close)
        self.assertEqual(breakout_event(mirrored), ("RETEST", -1, 99.0))
        bars.loc[21, "time"] += timedelta(minutes=5)
        self.assertIsNone(breakout_event(bars))

    def test_quotes_reject_stale_locked_and_mismatched_session(self):
        for row in (quote(NOW - timedelta(seconds=31)), quote(NOW, ask=100),
                    quote(NOW, trade_status="ATH"), quote(NOW, bid=float("nan"))):
            self.assertFalse(evaluate_liquidity(row, "REGULAR", now=NOW)["passed"])
        self.assertTrue(evaluate_liquidity(quote(NOW), "REGULAR", now=NOW)["passed"])

    def test_quote_requests_are_bounded_and_include_overnight_flag_only_when_requested(self):
        snapshots = mock.Mock(side_effect=lambda symbols, *_args, **_kwargs:
                              SimpleNamespace(status_code=200, json=lambda: [{"symbol": s} for s in symbols]))
        data = SimpleNamespace(market_data=SimpleNamespace(get_snapshot=snapshots))
        self.assertEqual(len(fetch_etf_quotes(data, "ABCDEFG", overnight=True)), 7)
        self.assertEqual([len(call.args[0]) for call in snapshots.call_args_list], [5, 2])
        self.assertTrue(snapshots.call_args.kwargs["overnight_required"])
        fetch_etf_quotes(data, ["A"])
        self.assertNotIn("overnight_required", snapshots.call_args.kwargs)

    def test_ranked_discovery_retains_old_results_on_error(self):
        response = SimpleNamespace(status_code=200, json=lambda: {"result": [
            {"symbol": "ABC", "name": "ABC"},
            {"symbol": "ABCL", "name": "ABC 2X Long ETF"},
            {"symbol": "ABC"}, {"symbol": "?"}]})
        endpoint = mock.Mock(side_effect=[response, ConnectionError()])
        data = SimpleNamespace(screener=SimpleNamespace(list_most_active=endpoint))
        ranked = discovery.Discovery()
        ranked.next_directory_refresh = float("inf")
        self.assertEqual(ranked.refresh(data), ("ABC", "ABCL"))
        self.assertEqual(ranked.leveraged_candidates, ("ABCL",))
        ranked.next_refresh = 0
        self.assertEqual(ranked.refresh(data), ("ABC", "ABCL"))

    def test_overnight_requires_matching_bars_and_quote(self):
        now = datetime(2025, 6, 4, 2, 5, tzinfo=timezone.utc)
        data = mock.Mock()
        def bars(_symbols, _category, span, *_args, **_kwargs):
            delta = 20 if span == "M15" else 5
            return SimpleNamespace(status_code=200, json=lambda: {"result": [
                {"symbol": "ABCL", "result": [{"time": (now-timedelta(minutes=delta)).isoformat(),
                                               "trading_session": "NIGHT"}]}]})
        data.market_data.get_batch_history_bar.side_effect = bars
        options = {"TRADING_ECHO_OVERNIGHT_BARS": "NIGHT", "TRADING_ECHO_OVERNIGHT_QUOTES": "N",
                   "TRADING_ECHO_OVERNIGHT_PROBE": "ABCL"}
        with mock.patch.dict("os.environ", options), mock.patch.object(
            overnight, "fetch_etf_quotes", return_value={"ABCL": quote(now, trade_status="N")}
        ), mock.patch("liquidity_engine.time.time", return_value=now.timestamp()):
            self.assertEqual(overnight.verified_session(data, now, live_scanner.market_session), ("NIGHT", "N"))
            self.assertIsNone(overnight.verified_session(data, NOW, live_scanner.market_session))

    def test_history_bootstraps_new_database(self):
        with TemporaryDirectory() as directory, mock.patch.object(
            volume_engine, "DATABASE", Path(directory) / "history.db"
        ):
            bar = {"time": NOW.isoformat(), "open": 100, "high": 101,
                   "low": 99, "close": 100, "volume": 300}
            volume_engine.update_history("ABC", [bar])
            self.assertEqual(volume_engine.calculate_adjusted_rvol("ABC", NOW + timedelta(days=1), 600),
                             (None, 1, None))

    def test_replay_uses_later_fresh_quote_and_never_crosses_session(self):
        history = backtest.QuoteHistory([
            {"time": NOW.isoformat(), "symbol": "ABCL", **quote(NOW)},
            {"time": (NOW + timedelta(seconds=1)).isoformat(), "symbol": "ABCL", **quote(NOW, ask_size=0)},
            {"time": (NOW + timedelta(seconds=2)).isoformat(), "symbol": "ABCL", **quote(NOW),
             "observed_at": (NOW + timedelta(seconds=40)).isoformat()},
            {"time": (NOW + timedelta(seconds=3)).isoformat(), "symbol": "ABCL", **quote(NOW)},
        ])
        self.assertEqual(history.fill("ABCL", NOW, "REGULAR", "ask"), (NOW + timedelta(seconds=3), 100.1))
        self.assertIsNone(history.fill("ABCL", NOW, "AFTER-HOURS", "ask"))


class ControlTest(TestCase):
    def test_persistent_overrides_and_bot_registration(self):
        with TemporaryDirectory() as directory, mock.patch.object(
            scanner_settings, "DB_FILE", Path(directory) / "settings.db"
        ):
            scanner_settings.set_pair("abc", "abcl", "abcs")
            scanner_settings.set_pair("XYZ")
            scanner_settings.set_paused(True)
            pairs, removed = scanner_settings.effective_watchlist({"XYZ": {"long": "XYZL"}})
            self.assertEqual(pairs, {"ABC": {"long": "ABCL", "inverse": "ABCS"}})
            self.assertEqual(removed, {"XYZ"})
            self.assertTrue(scanner_settings.is_paused())
            self.assertTrue(build_bot(123).intents.guilds)

    def test_discord_permissions_use_interaction_and_configured_role(self):
        member = mock.Mock(spec=discord.Member)
        member.roles = [SimpleNamespace(id=45)]
        interaction = SimpleNamespace(guild_id=123, user=member,
                                      permissions=discord.Permissions(manage_guild=True))
        self.assertTrue(can_manage_scanner(interaction, 123, None))
        self.assertFalse(can_manage_scanner(interaction, 124, 45))
        interaction.permissions = discord.Permissions.none()
        self.assertFalse(can_manage_scanner(interaction, 123, None))
        self.assertFalse(can_manage_scanner(interaction, 123, 99))
        self.assertTrue(can_manage_scanner(interaction, 123, 45))

    def test_replay_pipeline_closes_a_completed_bar_signal(self):
        records = []
        for offset in range(3):
            first = datetime(2025, 6, 2 + offset, 13, 30, tzinfo=timezone.utc)
            for index in range(40):
                stamp = first + timedelta(minutes=5 * index)
                price = 110 if offset == 2 and index >= 21 else 100
                records.append({"symbol": "ABC", "time": stamp.isoformat(), "session": "RTH",
                                "open": price, "high": price + 1, "low": price - 1,
                                "close": price, "volume": 100})
        signal_time = datetime(2025, 6, 4, 15, 20, tzinfo=timezone.utc)
        entry = signal_time + timedelta(seconds=1)
        exit_at = entry + timedelta(minutes=15, seconds=1)
        quotes = [{"symbol": "ABCL", "time": stamp.isoformat(), **quote(stamp)}
                  for stamp in (signal_time, entry, exit_at)]
        events = backtest.replay(records, quotes, {"ABC": {"long": "ABCL", "inverse": "ABCS"}})
        closed = [event for event in events if event["status"] == "CLOSED"]
        self.assertEqual(len(closed), 1)
        self.assertEqual(closed[0]["entry_time"], entry.isoformat())
        self.assertAlmostEqual(closed[0]["net_return_pct"], Costs().return_pct(100.1, 100))


    def test_exchange_directory_only_keeps_non_test_flagged_etfs(self):
        listing = ("Symbol|Security Name|ETF|Test Issue\n"
                   "ABC|ABC 2X Long ETF|Y|N\n"
                   "ZZZ|ZZZ 2X Long ETF|Y|Y\n"
                   "FOO|Foo Leveraged Corp.|N|N\n"
                   "BAR|Bar Single Stock ETF|Y|N\n")
        self.assertEqual(discovery.parse_directory(listing, "Symbol"), {"ABC"})


class RuntimeTest(TestCase):
    def test_live_cycle_records_signal_alert_and_forward_outcome(self):
        from datetime import date
        current = pd.Timestamp("2025-06-04T15:20:01Z")
        today = date(2025, 6, 4)
        bars5 = []
        for day in range(2, 5):
            for index in range(70):
                stamp = pd.Timestamp(f"2025-06-0{day}T13:30Z") + pd.Timedelta(minutes=index * 5)
                close = 110 if stamp.date() == today and stamp.hour == 15 and stamp.minute == 15 else 100
                bars5.append({"time": stamp.isoformat(), "open": close, "high": close + 1,
                              "low": close - 1, "close": close, "volume": 100})
        bars15 = backtest.aggregate(pd.DataFrame(bars5).assign(
            time=lambda frame: pd.to_datetime(frame.time, utc=True), session="RTH")).to_dict("records")
        def historical(symbols, _category, timeframe, *_args, **_kwargs):
            rows = bars5 if timeframe == "M5" else bars15
            return SimpleNamespace(status_code=200,
                                   json=lambda: {"result": [{"symbol": symbols[0], "result": rows}]})
        def snapshots(symbols, *_args, **_kwargs):
            return SimpleNamespace(status_code=200,
                                   json=lambda: [{"symbol": s, **quote(current)} for s in symbols])
        data = SimpleNamespace(market_data=SimpleNamespace(
            get_batch_history_bar=historical, get_snapshot=snapshots))
        with TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "journal.db"
            with (
                mock.patch.object(journal, "DB_FILE", path),
                mock.patch.object(performance, "DB_FILE", path),
                mock.patch.object(volume_engine, "DATABASE", root / "history.db"),
                mock.patch.object(scanner_settings, "DB_FILE", root / "settings.db"),
                mock.patch.object(live_scanner, "STATE_FILE", root / "alert_history.json"),
                mock.patch.object(live_scanner, "sent", {}),
                mock.patch.object(live_scanner, "market_session", return_value="REGULAR"),
                mock.patch.object(live_scanner.importlib, "reload"),
                mock.patch.object(live_scanner.watchlist, "WATCHLIST",
                                  {"ABC": {"long": "ABCL", "inverse": "ABCS"}}),
                mock.patch.object(live_scanner, "send_alert", return_value=True) as alert,
                mock.patch.object(live_scanner.time, "sleep"),
                mock.patch.object(live_scanner.time, "time", side_effect=lambda: current.timestamp()),
                mock.patch.object(live_scanner.pd.Timestamp, "now", side_effect=lambda **_: current),
                mock.patch.object(journal, "datetime", wraps=datetime) as journal_clock,
                mock.patch.object(live_scanner, "datetime", wraps=datetime) as clock,
                mock.patch.object(performance, "datetime", wraps=datetime) as perf_clock,
                mock.patch.object(live_scanner, "heartbeat") as beat,
                mock.patch.dict("os.environ", {"TRADING_ECHO_PAPER": "0", "TRADING_ECHO_DISCOVERY": "0"}),
            ):
                for wrapped in (journal_clock, clock, perf_clock):
                    wrapped.now.side_effect = lambda *_: current.to_pydatetime()
                journal.initialize_journal()
                performance.initialize_performance()
                live_scanner.run_cycle(data)
                current += pd.Timedelta(minutes=5)
                scanner_settings.set_paused(True)
                live_scanner.run_cycle(data)
                self.assertEqual(alert.call_count, 1)
                self.assertEqual(beat.call_count, 2)
                summary = report(path, root / "backtest.json")
                self.assertEqual(summary["signals"][0]["etf"], "ABCL")
                self.assertEqual(summary["forward"][0]["status"], "RECORDED")

    def test_watchdog_terminates_stalled_scanner_and_restarts(self):
        import health

        stalled = mock.Mock()
        stalled.poll.return_value = None
        restarted = mock.Mock()
        restarted.poll.return_value = 1
        with (
            TemporaryDirectory() as directory,
            mock.patch.object(health, "FILE", Path(directory) / "absent.json"),
            mock.patch.object(health.subprocess, "Popen", side_effect=[stalled, restarted]) as launch,
            mock.patch.object(health.time, "time", side_effect=[0, 301, 301, 310, 311]),
            mock.patch.object(health.time, "sleep", side_effect=[None, None, KeyboardInterrupt]),
        ):
            with self.assertRaises(KeyboardInterrupt):
                health.supervise()
        stalled.terminate.assert_called_once()
        stalled.wait.assert_called_once_with(timeout=10)
        self.assertEqual(launch.call_count, 2)
