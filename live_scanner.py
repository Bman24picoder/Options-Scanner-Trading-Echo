import os
import time
import json
import importlib
import pandas as pd

from pathlib import Path
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from dotenv import load_dotenv

from webull.core.client import ApiClient
from webull.data.data_client import DataClient
from webull.data.common.category import Category
from webull.data.common.timespan import Timespan

from indicators import calculate_indicators
from volume_engine import (
    calculate_adjusted_rvol,
    update_history
)
from confirmation_engine import evaluate_setup
from alerts import send_alert
from alert_context import TECH_SYMBOLS, benchmark_context, close_context
from discord_delivery import routed
from signal_journal import initialize_journal, record_signal
from liquidity_engine import (
    fetch_etf_quotes,
    evaluate_liquidity
)

from performance_engine import (
    initialize_performance, due_symbols,
    update_performance
)

import watchlist
import paper
import scanner_settings
from breakout import breakout_event
from discovery import Discovery, load_catalog
from overnight import verified_session
from health import heartbeat

load_dotenv(dotenv_path=Path.cwd() / ".env")

# ==========================================
# SETTINGS
# ==========================================

SCAN_INTERVAL = 60
BATCH_SIZE = 5
HISTORY_LENGTH = 400
MAX_CANDLE_AGE = 10
TRADING_SESSIONS = "PRE,RTH,ATH"

STATE_FILE = Path("alert_history.json")
NY = ZoneInfo("America/New_York")

# ==========================================
# WEBULL CONNECTION
# ==========================================

def webull_error_hint(error):
    """Explain common startup failures without printing SDK request details."""
    detail = str(error).lower()
    if "certificate_verify_failed" in detail or "certificate verify failed" in detail:
        return "TLS certificate verification failed. Check Windows date/time, trusted certificates, and any VPN or proxy."
    if "timeout" in detail or "timed out" in detail:
        return "The connection timed out. Check your network and retry."
    if any(marker in detail for marker in ("connectionerror", "failed to resolve", "name resolution", "proxyerror", "connection refused")):
        return "Could not reach Webull. Check your internet connection, VPN, or proxy."
    if any(marker in detail for marker in ("unauthorized", "forbidden", "invalid signature", "invalid app key")):
        return "Webull rejected the request. Check your app credentials and API permissions."
    return f"{type(error).__name__} while connecting to api.webull.com. Check connectivity and API access."


def create_data():
    key, secret = os.getenv("WEBULL_APP_KEY"), os.getenv("WEBULL_APP_SECRET")
    if not key or not secret:
        raise ValueError("Set WEBULL_APP_KEY and WEBULL_APP_SECRET locally.")
    # Suppress SDK logging of request internals.
    import logging
    logging.getLogger("webull").setLevel(logging.CRITICAL + 1)
    client = ApiClient(key, secret, "us", timeout=10, connect_timeout=5)
    client.set_stream_logger(log_level=logging.CRITICAL + 1)
    client.add_endpoint("us", "api.webull.com")
    return DataClient(client)


discovery = Discovery()
sent = {}


def load_history():
    if not STATE_FILE.exists():
        return {}
    try:
        value = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        if isinstance(value, dict):
            return value
    except (ValueError, OSError):
        pass
    print("Alert history is unreadable. Continuing with journal deduplication.")
    return {}


def save_history():

    temporary = STATE_FILE.with_suffix(".tmp")
    temporary.write_text(json.dumps(sent, indent=2))
    temporary.replace(STATE_FILE)


# ==========================================
# MARKET SESSION
# ==========================================

def market_session(timestamp=None):

    now = timestamp or datetime.now(NY)
    now = now.astimezone(NY)

    day = now.weekday()
    minutes = now.hour * 60 + now.minute

    if day == 5:
        return "CLOSED"

    if day == 6 and minutes < 1200:
        return "CLOSED"

    if day == 4 and minutes >= 1200:
        return "CLOSED"

    if 240 <= minutes < 570:
        return "PRE-MARKET"

    if 570 <= minutes < 960:
        return "REGULAR"

    if 960 <= minutes < 1200:
        return "AFTER-HOURS"

    return "OVERNIGHT"


# ==========================================
# MARKET DATA
# ==========================================

def fetch_data(data, symbols, timeframe, minutes, overnight=None, *, store_history=True, strict=False):

    response = data.market_data.get_batch_history_bar(
        symbols,
        Category.US_STOCK.name,
        timeframe,
        HISTORY_LENGTH,
        trading_sessions=f"{TRADING_SESSIONS},{overnight[0]}" if overnight else TRADING_SESSIONS
    )

    if response.status_code != 200:
        if strict:
            raise RuntimeError(f"Webull returned HTTP {response.status_code}")
        print(f"API error: {response.status_code}")
        return {}

    output = {}
    now = pd.Timestamp.now(tz="UTC")

    for stock in response.json().get("result", []):

        symbol = stock["symbol"]

        candles = [
            c for c in stock.get("result", [])
            if pd.to_datetime(c["time"], utc=True)
            + pd.Timedelta(minutes=minutes) <= now
        ]

        if len(candles) < 30:
            continue

        if minutes == 5 and store_history:
            update_history(symbol, candles)

        df = calculate_indicators(candles)

        if len(df) >= 30:
            output[symbol] = df

    return output


# ==========================================
# LIVE SCANNER
# ==========================================

def scan(data, session, overnight=None, monitor=None):

    importlib.reload(watchlist)

    pairs, removed = scanner_settings.effective_watchlist(watchlist.WATCHLIST)
    symbols = list(pairs)
    if os.getenv("TRADING_ECHO_DISCOVERY") == "1":
        try:
            catalog = load_catalog(os.getenv("TRADING_ECHO_ETF_CATALOG"))
        except (OSError, ValueError, KeyError) as error:
            print(f"ETF catalog unavailable: {type(error).__name__}")
            catalog = {}
        for symbol in discovery.refresh(data):
            if symbol not in pairs and symbol not in removed:
                pairs[symbol] = catalog.get(symbol, {})
                symbols.append(symbol)

    print("\n" + "=" * 75)
    print(datetime.now(NY))
    print(f"Session: {session}")
    print(f"Monitoring {len(symbols)} stocks")
    print("=" * 75)

    quotes = fetch_etf_quotes(
        data, {fund for pair in pairs.values() for fund in pair.values() if fund},
        overnight=bool(overnight))
    quote_code = overnight[1] if overnight else None

    qqq = None
    benchmark_requested = False
    for start in range(0, len(symbols), BATCH_SIZE):
        if monitor:
            monitor()
        if market_session() != session or scanner_settings.is_paused():
            break

        batch = symbols[start:start + BATCH_SIZE]

        try:

            five = fetch_data(
                data, batch, Timespan.M5.name, 5, overnight
            )

            time.sleep(2)

            if session == "REGULAR" and market_session() == session:
                try:
                    import swing
                    swing.early_batch(data, five, datetime.now(timezone.utc))
                except Exception as error:
                    print(f"Early watch unavailable ({type(error).__name__}).")

            fifteen = fetch_data(
                data, batch, Timespan.M15.name, 15, overnight
            )

            for symbol in batch:

                try:

                    if symbol not in five or symbol not in fifteen:
                        print(f"{symbol}: Missing data")
                        continue

                    df5 = five[symbol]
                    df15 = fifteen[symbol]

                    latest = df5.iloc[-1].copy()
                    previous = df5.iloc[-2]

                    now = pd.Timestamp.now(tz="UTC")
                    age = now - latest["time"]

                    if age > pd.Timedelta(
                        minutes=MAX_CANDLE_AGE
                    ):
                        print(f"{symbol}: Stale data")
                        continue

                    candle_session = market_session(
                        latest["time"].to_pydatetime()
                    )

                    if candle_session != session or market_session() != session:
                        print(f"{symbol}: Session mismatch")
                        continue

                    gap = latest["time"] - previous["time"]

                    if gap != pd.Timedelta(minutes=5):
                        print(f"{symbol}: Candle gap")
                        continue

                    if previous["trend"] not in (-1, 1):
                        continue

                    required = [
                        "close", "volume", "supertrend",
                        "trend", "ema9", "ema21"
                    ]

                    if latest[required].isna().any():
                        print(f"{symbol}: Invalid indicators")
                        continue

                    # Verify complete session VWAP coverage

                    session_starts = {
                        "PRE-MARKET": (4, 0),
                        "REGULAR": (9, 30),
                        "AFTER-HOURS": (16, 0),
                        "OVERNIGHT": (20, 0)
                    }

                    hour, minute = session_starts[candle_session]

                    local = latest["time"].tz_convert(NY)

                    session_start = pd.Timestamp(datetime(
                        local.year, local.month, local.day,
                        hour, minute, tzinfo=NY
                    ))

                    if candle_session == "OVERNIGHT" and local.hour < 4:
                        session_start -= pd.DateOffset(days=1)
                    session_start = session_start.tz_convert("UTC")

                    session_bars = df5[
                        df5["time"] >= session_start
                    ]

                    expected = pd.date_range(
                        session_start,
                        latest["time"],
                        freq="5min"
                    )

                    actual = pd.DatetimeIndex(
                        session_bars["time"]
                    )

                    if not expected.isin(actual).all():
                        print(f"{symbol}: Incomplete session history")
                        continue

                    # Adjusted relative volume

                    rvol, samples, average = (
                        calculate_adjusted_rvol(
                            symbol,
                            latest["time"],
                            latest["volume"]
                        )
                    )

                    # Multi-timeframe confirmation

                    result = evaluate_setup(
                        df5, df15, rvol
                    )

                    if result is None:
                        print(f"{symbol}: Confirmation unavailable")
                        continue

                    pattern = breakout_event(session_bars)
                    setup = "REVERSAL" if result["reversal"] else None
                    if pattern and pattern[1] == latest["trend"]:
                        setup = f"{setup} + {pattern[0]}" if setup else pattern[0]
                    latest["setup"] = setup
                    bullish = latest["trend"] == 1
                    etf = pairs[symbol].get("long" if bullish else "inverse")

                    score = result["score"]

                    # ETF liquidity verification

                    candle_id = latest["time"].isoformat()
                    quote = quotes.get(etf)
                    if setup and etf and sent.get(symbol) != candle_id:
                        quote = fetch_etf_quotes(data, [etf], overnight=bool(overnight)).get(etf)

                    liquidity = evaluate_liquidity(
                        quote,
                        candle_session, overnight_code=quote_code
                    )

                    latest["liquidity"] = liquidity

                    if not liquidity["passed"]:
                        tier = "LIQUIDITY BLOCKED"
                    elif score == 4:
                        tier = "FULL ALIGNMENT"
                    elif score >= 2:
                        tier = "DEVELOPING WATCH"
                    else:
                        tier = "WEAK REVERSAL"

                    latest["tier"] = tier

                    spread = liquidity["spread"]

                    spread_text = (
                        f"{spread:.3f}%"
                        if spread is not None
                        else "N/A"
                    )

                    rvol_text = (
                        f"{rvol:.2f}x"
                        if rvol is not None
                        else "N/A"
                    )

                    print(
                        f"{symbol:6} | "
                        f"{result['direction']:7} | "
                        f"${latest['close']:.2f} | "
                        f"RVOL {rvol_text} | "
                        f"15m {'YES' if result['trend15'] else 'NO'} | "
                        f"SCORE {score}/4"
                    )

                    print(
                        f"       ETF {etf} | "
                        f"VWAP {'YES' if result['vwap'] else 'NO'} | "
                        f"EMA {'YES' if result['ema'] else 'NO'} | "
                        f"{result['quality']}"
                    )

                    print(
                        f"       LIQUIDITY: {tier} | "
                        f"Spread: {spread_text}"
                    )

                    if liquidity["reasons"]:
                        print(
                            "       Reasons: " +
                            ", ".join(liquidity["reasons"])
                        )

                    # Prepare alert information

                    latest["rvol"] = rvol
                    latest["session"] = candle_session
                    latest["vwap"] = result["session_vwap"]
                    latest["score"] = score
                    latest["quality"] = result["quality"]
                    latest["trend15"] = result["trend15"]
                    latest["vwap_confirmed"] = result["vwap"]
                    latest["ema_confirmed"] = result["ema"]
                    latest["volume_confirmed"] = result["volume"]

                    # Fresh reversal alerts only

                    candle_id = latest["time"].isoformat()

                    if setup and market_session() == session:

                        if session == "REGULAR":
                            context = [close_context(now.to_pydatetime())]
                            if symbol in TECH_SYMBOLS:
                                if not benchmark_requested:
                                    benchmark_requested = True
                                    try:
                                        qqq = fetch_data(data, ["QQQ"], Timespan.M5.name, 5,
                                                         store_history=False).get("QQQ")
                                    except Exception as error:
                                        print(f"QQQ context unavailable ({type(error).__name__}).")
                                context.append(benchmark_context(qqq, latest["time"], latest["trend"]))
                            latest["alert_context"] = "\n".join(filter(None, context))

                        record_signal(symbol, latest, etf)

                        print(
                            f"       >>> {setup} | "
                            f"{score}/4"
                        )

                        if routed() or sent.get(symbol) != candle_id:

                            if send_alert(symbol, latest, etf):

                                sent[symbol] = candle_id
                                save_history()

                        else:
                            print("       Alert already sent")

                except Exception as error:
                    print(
                        f"{symbol}: "
                        f"{type(error).__name__}"
                    )

        except Exception as error:
            print(f"Batch error: {type(error).__name__}")

        time.sleep(2)

    print("\nScan complete.")


# ==========================================
# MAIN PROGRAM
# ==========================================

def run_cycle(data):
    now = datetime.now(timezone.utc)
    session = market_session(now)
    overnight = verified_session(data, now, market_session) if session == "OVERNIGHT" else None
    enabled = session not in {"CLOSED", "OVERNIGHT"} or overnight is not None
    def monitor():
        current = datetime.now(timezone.utc)
        current_session = market_session(current)
        if current_session == "OVERNIGHT" and not overnight:
            current_session = "UNVERIFIED_OVERNIGHT"
        quote_code = overnight[1] if current_session == "OVERNIGHT" else None
        market_open = current_session not in {"CLOSED", "UNVERIFIED_OVERNIGHT"}
        symbols = due_symbols(current, current_session)
        paper_enabled = os.getenv("TRADING_ECHO_PAPER") == "1"
        if paper_enabled and market_open:
            symbols.update(paper.symbols("signal_journal.db"))
        quotes = fetch_etf_quotes(data, symbols, overnight=bool(quote_code)) if market_open else {}
        update_performance(quotes, current_session, overnight_code=quote_code)
        if paper_enabled and market_open:
            paper.step("signal_journal.db", quotes, current_session, overnight_code=quote_code)

    monitor()
    if enabled and not scanner_settings.is_paused():
        scan(data, session, overnight, monitor)
    heartbeat(session)


def main():
    global sent
    try:
        data = create_data()
    except Exception as error:
        if isinstance(error, ValueError) and not (
            os.getenv("WEBULL_APP_KEY") and os.getenv("WEBULL_APP_SECRET")
        ):
            raise SystemExit("Set WEBULL_APP_KEY and WEBULL_APP_SECRET locally.") from None
        raise SystemExit(f"Webull initialization failed: {webull_error_hint(error)}") from None
    initialize_journal()
    initialize_performance()
    sent = load_history()
    print("Trading Echo | Research alerts | Automatic real-money trading disabled")
    failures = 0
    while True:
        started = time.monotonic()
        try:
            run_cycle(data)
            if not scanner_settings.is_paused():
                try:
                    import swing
                    swing.refresh(data, scanner_settings.effective_watchlist(watchlist.WATCHLIST)[0])
                except Exception as error:
                    print(f"Daily swing scan unavailable ({type(error).__name__}).")
            failures = 0
        except KeyboardInterrupt:
            return
        except Exception as error:
            print(f"Scan failed: {type(error).__name__}")
            failures += 1
            if failures >= 3:
                raise SystemExit("Scanner failed three consecutive cycles.") from None
        time.sleep(max(1, SCAN_INTERVAL - (time.monotonic() - started)))


if __name__ == "__main__":
    main()
