"""Read-only market snapshots for Discord's on-demand scan."""
from datetime import datetime, timezone
import time

import pandas as pd
from webull.data.common.timespan import Timespan

import live_scanner as scanner
from confirmation_engine import evaluate_setup
from overnight import verified_session
from volume_engine import calculate_adjusted_rvol


def format_result(symbol, five, fifteen, now, session):
    if five is None:
        return f"{symbol} | No completed 5m data."
    bar = five.iloc[-1]
    stamp = bar.time + pd.Timedelta(minutes=5)
    age = now - stamp
    fresh = (
        session not in {"CLOSED", "UNVERIFIED_OVERNIGHT"}
        and scanner.market_session(bar.time.to_pydatetime()) == session
        and pd.Timedelta(0) <= age <= pd.Timedelta(minutes=5)
    )
    label = "Current" if fresh else "Last available · stale or outside session"
    trend = {1: "BULLISH", -1: "BEARISH"}.get(bar.trend, "UNAVAILABLE")
    result = None
    if fifteen is not None:
        rvol, _, _ = calculate_adjusted_rvol(symbol, bar.time, bar.volume)
        result = evaluate_setup(five, fifteen, rvol)
    confirmation = ("15m aligned" if result["trend15"] else "15m differs") if result else "15m unconfirmed"
    score = f" · {result['score']}/4" if result else ""
    return f"{symbol} | {trend} | {confirmation}{score} | {stamp:%H:%M %Y-%m-%d} UTC | {label}"


def scan_now(symbols):
    data = scanner.create_data()
    now = datetime.now(timezone.utc)
    session = scanner.market_session(now)
    overnight = verified_session(data, now, scanner.market_session) if session == "OVERNIGHT" else None
    if session == "OVERNIGHT" and overnight is None:
        session = "UNVERIFIED_OVERNIGHT"
    rows = [f"**Trading Echo · {session.replace('_', ' ')}**"]
    for start in range(0, len(symbols), scanner.BATCH_SIZE):
        batch = symbols[start:start + scanner.BATCH_SIZE]
        try:
            five = scanner.fetch_data(data, batch, Timespan.M5.name, 5, overnight,
                                      store_history=False, strict=True)
            time.sleep(2)
            fifteen = scanner.fetch_data(data, batch, Timespan.M15.name, 15, overnight,
                                         store_history=False, strict=True)
        except Exception as error:
            rows.append(f"{', '.join(batch)} | Webull request failed ({type(error).__name__}).")
            continue
        observed = datetime.now(timezone.utc)
        observed_session = scanner.market_session(observed)
        if observed_session == "OVERNIGHT" and not overnight:
            observed_session = "UNVERIFIED_OVERNIGHT"
        for symbol in batch:
            rows.append(format_result(symbol, five.get(symbol), fifteen.get(symbol), observed, observed_session))
        if start + scanner.BATCH_SIZE < len(symbols):
            time.sleep(2)
    return rows
