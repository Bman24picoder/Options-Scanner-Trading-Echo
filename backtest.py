"""Replay historical 5-minute OHLCV bars against recorded ETF top-of-book quotes."""
import argparse
import csv
import json
from bisect import bisect_right
from collections import defaultdict, deque
from datetime import timedelta
from pathlib import Path

import pandas as pd

from breakout import breakout_event
from confirmation_engine import evaluate_setup
from execution import Costs
from indicators import calculate_indicators
from liquidity_engine import evaluate_liquidity
from live_scanner import market_session
from scanner_settings import ticker

SESSIONS = {"PRE": "PRE-MARKET", "RTH": "REGULAR", "ATH": "AFTER-HOURS"}


def read_csv(path):
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def timestamp(value):
    stamp = pd.Timestamp(value)
    if pd.isna(stamp) or stamp.tzinfo is None:
        raise ValueError("Replay timestamps must include a UTC offset.")
    return stamp.tz_convert("UTC")


def aggregate(bars):
    grouped = bars.set_index("time").resample("15min")
    result = grouped.agg({"open": "first", "high": "max", "low": "min",
                          "close": "last", "volume": "sum", "session": "first"})
    complete = grouped.size().eq(3) & grouped["session"].nunique().eq(1)
    return result.loc[complete].reset_index()


class QuoteHistory:
    def __init__(self, rows):
        self.rows = defaultdict(list)
        for row in rows:
            stamp = timestamp(row["time"])
            observed = timestamp(row["observed_at"]) if row.get("observed_at") else stamp
            if observed >= stamp:
                self.rows[ticker(row["symbol"])].append(
                    (observed, stamp, {**row, "quote_time": stamp.timestamp() * 1000}))
        self.times = {}
        for symbol, records in self.rows.items():
            records.sort(key=lambda record: record[0])
            self.times[symbol] = [record[0] for record in records]

    def fill(self, symbol, after, session, side):
        limit = after + timedelta(seconds=90)
        records = self.rows.get(symbol, ())
        start = bisect_right(self.times.get(symbol, ()), after)
        for index in range(start, len(records)):
            observed, stamp, raw = records[index]
            if observed > limit:
                break
            if stamp <= after or any(
                market_session(moment.to_pydatetime()) != session for moment in (stamp, observed)
            ):
                continue
            quote = evaluate_liquidity(raw, session, now=observed)
            if quote["passed"] and quote[f"{side}_size"] >= 1:
                return observed, quote[side]
        return None


def replay(bars, quotes, pairs, costs=Costs(), hold_minutes=15):
    if hold_minutes <= 0:
        raise ValueError("Holding time must be positive.")
    history = QuoteHistory(quotes)
    events = []
    for stock, pair in sorted(pairs.items()):
        raw = [{**bar, "time": timestamp(bar["time"])} for bar in bars
               if bar["symbol"] == stock and bar["session"] in SESSIONS]
        if len(raw) < 90:
            continue
        five = calculate_indicators(raw)
        if not five.time.eq(five.time.dt.floor("5min")).all():
            raise ValueError("Bars must be aligned to 5-minute opening times.")
        higher = aggregate(five)
        if len(higher) < 30:
            continue
        fifteen = calculate_indicators(higher.to_dict("records"))
        baseline = defaultdict(lambda: deque(maxlen=20))
        session_start = 0
        available_at = {}
        for index, bar in five.iterrows():
            local = bar.time.tz_convert("America/New_York")
            key = (bar.session, local.time())
            previous = [volume for date, volume in baseline[key] if date < local.date()]
            baseline[key].append((local.date(), bar.volume))
            rvol = bar.volume / (sum(previous) / len(previous)) if len(previous) >= 10 and sum(previous) > 0 else None
            if index == 0 or bar.session != five.iloc[index - 1].session or (
                bar.time - five.iloc[index - 1].time != timedelta(minutes=5)
            ):
                session_start = index
                continue
            window = five.iloc[session_start:index + 1]
            if window.iloc[0].time.tz_convert("America/New_York").strftime("%H:%M") != {
                "PRE": "04:00", "RTH": "09:30", "ATH": "16:00"
            }[bar.session]:
                continue
            result = evaluate_setup(window, fifteen, rvol)
            if result is None:
                continue
            pattern = breakout_event(window)
            matching = pattern and pattern[1] == bar.trend
            setup = "REVERSAL" if result["reversal"] else None
            if matching:
                setup = f"{setup} + {pattern[0]}" if setup else pattern[0]
            if not setup:
                continue
            signal_time = bar.time + timedelta(minutes=5)
            fund = pair.get("long" if bar.trend == 1 else "inverse")
            session = SESSIONS[bar.session]
            event = {"stock": stock, "symbol": fund, "setup": setup, "score": result["score"],
                     "signal_time": signal_time.isoformat(), "status": "NO_ENTRY"}
            events.append(event)
            if not fund or (fund in available_at and signal_time < available_at[fund]):
                event["status"] = "UNMAPPED" if not fund else "POSITION_OPEN"
                continue
            entry = history.fill(fund, signal_time, session, "ask")
            if entry is None:
                continue
            entry_time, ask = entry
            event.update(entry_time=entry_time.isoformat(), entry_ask=ask)
            exit_fill = history.fill(fund, entry_time + timedelta(minutes=hold_minutes), session, "bid")
            if exit_fill is None:
                event["status"] = "NO_EXIT"
                available_at[fund] = pd.Timestamp.max.tz_localize("UTC")
                continue
            exit_time, bid = exit_fill
            available_at[fund] = exit_time
            event.update(status="CLOSED", exit_time=exit_time.isoformat(), exit_bid=bid,
                         net_return_pct=costs.return_pct(ask, bid))
    return sorted(events, key=lambda event: event["signal_time"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bars", required=True)
    parser.add_argument("--quotes", required=True)
    parser.add_argument("--pair", nargs=3, action="append", required=True,
                        metavar=("STOCK", "LONG_ETF", "INVERSE_ETF"))
    parser.add_argument("--output", default="backtest.json")
    parser.add_argument("--hold-minutes", type=int, default=15)
    parser.add_argument("--fee-bps", type=float, default=1)
    parser.add_argument("--slippage-bps", type=float, default=2)
    args = parser.parse_args()
    pairs = {ticker(stock): {"long": ticker(long), "inverse": ticker(inverse)}
             for stock, long, inverse in args.pair}
    funds = [fund for pair in pairs.values() for fund in pair.values()]
    if len(funds) != len(set(funds)):
        parser.error("Use each ETF in only one replay direction and stock.")
    costs = Costs(args.slippage_bps, args.fee_bps)
    events = replay(read_csv(args.bars), read_csv(args.quotes), pairs, costs, args.hold_minutes)
    closed = [event["net_return_pct"] for event in events if event["status"] == "CLOSED"]
    report = {"settings": {"fee_bps": costs.fee_bps, "slippage_bps": costs.slippage_bps,
                           "hold_minutes": args.hold_minutes, "pairs": pairs},
              "signals": len(events), "closed": len(closed),
              "mean_net_return_pct": sum(closed) / len(closed) if closed else None,
              "events": events}
    output = Path(args.output)
    temporary = output.with_name(output.name + ".tmp")
    temporary.write_text(json.dumps(report, indent=2, allow_nan=False), encoding="utf-8")
    temporary.replace(output)
    print(f"Replay complete: {len(events)} signals, {len(closed)} closed")


if __name__ == "__main__":
    main()
