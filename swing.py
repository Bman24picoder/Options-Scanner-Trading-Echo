"""Completed daily breakout alerts and underlying-stock research outcomes."""
import math
import sqlite3
import time
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from alert_context import close_context
from discord_delivery import Signal, asset_class, dispatch, routed
from webull.data.common.timespan import Timespan

from execution import Costs

DB = Path("swing.db")
NY = ZoneInfo("America/New_York")
next_check = 0


def daily_rows(records, cutoff):
    result = {}
    for raw in records:
        try:
            day = str(raw["time"])[:10]
            datetime.strptime(day, "%Y-%m-%d")
            bar = {k: float(raw[k]) for k in ("open", "high", "low", "close", "volume")}
            if day <= cutoff and all(math.isfinite(v) for v in bar.values()) and (
                0 < bar["low"] <= min(bar["open"], bar["close"])
                <= max(bar["open"], bar["close"]) <= bar["high"] and bar["volume"] >= 0
            ):
                result[day] = bar
        except (KeyError, TypeError, ValueError):
            continue
    return dict(sorted(result.items()))


def evaluate(stock, spy):
    days = list(spy)[-21:]
    if len(days) < 21 or not all(day in stock for day in days):
        return None
    prior = [stock[day] for day in days[:-1]]
    last = stock[days[-1]]
    close = last["close"]
    upper = max(bar["high"] for bar in prior)
    lower = min(bar["low"] for bar in prior)
    avg_vol = sum(bar["volume"] for bar in prior) / 20
    relative = close / prior[0]["close"] - spy[days[-1]]["close"] / spy[days[0]]["close"]
    if avg_vol <= 0 or last["volume"] <= avg_vol:
        return None
    if close > upper and relative > 0:
        return "BULLISH", upper, abs(relative)
    if close < lower and relative < 0:
        return "BEARISH", lower, abs(relative)
    return None


def database():
    conn = sqlite3.connect(DB)
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS confirmed_prices(day TEXT,symbol TEXT,price REAL,PRIMARY KEY(day,symbol));
        CREATE TABLE IF NOT EXISTS early_sent(day TEXT,symbol TEXT,direction TEXT,PRIMARY KEY(day,symbol,direction));
        CREATE TABLE IF NOT EXISTS signals(day TEXT, symbol TEXT, direction TEXT,
          level REAL, strength REAL, PRIMARY KEY(day,symbol));
        CREATE TABLE IF NOT EXISTS scans(day TEXT PRIMARY KEY, checked TEXT, notified INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS outcomes(day TEXT, symbol TEXT, horizon INTEGER, net REAL,
          spy_return REAL, adverse REAL, PRIMARY KEY(day,symbol,horizon));
    """)
    return conn


def record_outcomes(conn, symbol, stock, spy):
    days = list(spy)
    costs = Costs()
    for day, direction in conn.execute("SELECT day,direction FROM signals WHERE symbol=?", (symbol,)):
        if day not in days:
            continue
        start = days.index(day) + 1
        side = 1 if direction == "BULLISH" else -1
        for horizon in (1, 3, 5, 10):
            period = days[start:start+horizon]
            if len(period) != horizon or not all(d in stock for d in period):
                continue
            entry = stock[period[0]]["open"]
            exit_price = stock[period[-1]]["close"]
            if side == 1:
                net = costs.return_pct(entry, exit_price)
                adverse = min(stock[d]["low"] for d in period) / entry - 1
            else:
                net = 100 * (costs.sell(entry) - costs.buy(exit_price)) / entry
                adverse = 1 - max(stock[d]["high"] for d in period) / entry
            benchmark = spy[period[-1]]["close"] / spy[period[0]]["open"] - 1
            conn.execute("INSERT OR IGNORE INTO outcomes VALUES(?,?,?,?,?,?)",
                         (day, symbol, horizon, net, benchmark * 100, min(0, adverse) * 100))


def summary(conn, day, rows=None):
    if rows is None:
        rows = confirmed_rows(conn, day)[:5]
    return format_summary(day, rows)


def confirmed_rows(conn, day):
    return conn.execute("""SELECT symbol,direction,level,price FROM signals LEFT JOIN confirmed_prices USING(day,symbol) WHERE day=?
        ORDER BY strength DESC,symbol""", (day,)).fetchall()


def format_summary(day, rows):
    lines = [f"Swing confirmed · daily close {day}"]
    for symbol, direction, level, price in rows:
        rule = "below" if direction == "BULLISH" else "above"
        distance = f"{price_text(price, level)} | " if price is not None else ""
        lines.append(f"**{symbol} · {direction}** | {distance}Rough hold: 3–5 sessions | Reassess on a daily close {rule} ${level:.2f}")
    if not rows:
        lines.append("No qualifying bullish or bearish setups.")
    return "\n".join(lines)


def latest():
    with closing(database()) as conn:
        row = conn.execute("SELECT MAX(day) FROM scans").fetchone()
        return summary(conn, row[0]) if row[0] else "Waiting for the scanner’s first completed daily scan."


def fetch(data, symbols, cutoff):
    response = data.market_data.get_batch_history_bar(symbols, "US_STOCK", Timespan.D.name,
                                                      65, trading_sessions="RTH")
    response.raise_for_status()
    return {block["symbol"]: daily_rows(block["result"], cutoff) for block in response.json()["result"]}


def refresh(data, symbols):
    global next_check
    if time.monotonic() < next_check:
        return
    next_check = time.monotonic() + 1800
    now = datetime.now(NY)
    cutoff = (now.date() if now.hour >= 16 else now.date() - timedelta(days=1)).isoformat()
    spy = fetch(data, ["SPY"], cutoff).get("SPY", {})
    if len(spy) < 21:
        return
    day = max(spy)
    if (now.date() - datetime.fromisoformat(day).date()).days > 4:
        return
    with closing(database()) as conn, conn:
        prior = conn.execute("SELECT notified FROM scans WHERE day=?", (day,)).fetchone()
        if prior is None:
            tracking = {r[0] for r in conn.execute("SELECT DISTINCT symbol FROM signals WHERE day>=?", (min(spy),))}
            universe = sorted(set(symbols) | tracking)
            for i in range(0, len(universe), 5):
                batch = universe[i:i+5]
                stocks = fetch(data, batch, cutoff)
                for symbol in batch:
                    stock = stocks.get(symbol, {})
                    record_outcomes(conn, symbol, stock, spy)
                    signal = evaluate(stock, spy) if symbol in symbols else None
                    if signal:
                        conn.execute("INSERT OR REPLACE INTO confirmed_prices VALUES(?,?,?)", (day, symbol, stock[day]["close"]))
                        conn.execute("INSERT OR IGNORE INTO signals VALUES(?,?,?,?,?)", (day, symbol, *signal))
            conn.execute("INSERT INTO scans(day,checked) VALUES(?,?)", (day, now.isoformat()))
            conn.commit()
        if prior and prior[0] and not routed():
            return
        items = [(Signal("swing", ("confirmed", row[1].lower()), asset_class(row[0])), row)
                 for row in confirmed_rows(conn, day)]
        if items and dispatch(f"swing:confirmed:{day}", items, lambda rows: {
            "content": format_summary(day, rows[:5]), "allowed_mentions": {"parse": []},
        }):
            conn.execute("UPDATE scans SET notified=1 WHERE day=?", (day,))


def price_text(price, level):
    distance = (price / level - 1) * 100
    return f"Close ${price:.2f} ({distance:+.2f}% from ${level:.2f})"


_level_day = None
_levels = {}


def early_batch(data, frames, now):
    """Check the first regular-session close beyond each prior 20-session boundary."""
    global _level_day
    local = now.astimezone(NY)
    day = local.date()
    if day != _level_day:
        _levels.clear()
        _level_day = day
    missing = [symbol for symbol in frames if symbol not in _levels]
    cutoff = (day - timedelta(days=1)).isoformat()
    if missing:
        daily = fetch(data, missing, cutoff)
        for symbol, bars in daily.items():
            prior = list(bars.values())[-20:]
            if len(prior) == 20 and (day - datetime.fromisoformat(max(bars)).date()).days <= 4:
                _levels[symbol] = max(b["high"] for b in prior), min(b["low"] for b in prior)
    start = local.replace(hour=9, minute=30, second=0, microsecond=0)
    with closing(database()) as conn, conn:
        for symbol, frame in frames.items():
            if symbol not in _levels:
                continue
            bars = frame[(frame.time >= start) & (frame.time + timedelta(minutes=5) <= now)]
            if bars.empty or bars.iloc[0].time != start:
                continue
            stamp = bars.iloc[-1].time + timedelta(minutes=5)
            if now - stamp >= timedelta(minutes=5) or stamp > start + timedelta(hours=6, minutes=30):
                continue
            if len(bars) != (stamp - start) // timedelta(minutes=5):
                continue
            upper, lower = _levels[symbol]
            price = float(bars.iloc[-1].close)
            previous = bars.close.iloc[:-1]
            if price > upper and not (previous > upper).any():
                direction, level = "BULLISH", upper
            elif price < lower and not (previous < lower).any():
                direction, level = "BEARISH", lower
            else:
                continue
            key = (day.isoformat(), symbol, direction)
            if not routed() and conn.execute(
                "SELECT 1 FROM early_sent WHERE day=? AND symbol=? AND direction=?", key
            ).fetchone():
                continue
            message = (f"Early watch · **{symbol} · {direction}** | {price_text(price, level)}"
                       f" | {stamp.astimezone(NY):%H:%M} ET · Daily confirmation pending")
            timing = close_context(now)
            if timing:
                message += f" | {timing}"
            signal = Signal("swing", ("early", direction.lower()), asset_class(symbol))
            if dispatch("swing:early:" + ":".join(key), [(signal, message)], lambda rows: {
                "content": rows[0], "allowed_mentions": {"parse": []},
            }):
                conn.execute("INSERT OR IGNORE INTO early_sent VALUES(?,?,?)", key)
