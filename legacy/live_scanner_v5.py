import os
import time
import json
import importlib
import pandas as pd

from pathlib import Path
from datetime import datetime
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
from signal_journal import initialize_journal, record_signal
from liquidity_engine import (
    fetch_etf_quotes,
    evaluate_liquidity
)

from performance_engine import (
    initialize_performance,
    update_performance
)

import watchlist

load_dotenv()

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

client = ApiClient(
    os.getenv("WEBULL_APP_KEY"),
    os.getenv("WEBULL_APP_SECRET"),
    "us"
)

client.add_endpoint("us", "api.webull.com")
data = DataClient(client)

# ==========================================
# ALERT HISTORY
# ==========================================

if STATE_FILE.exists():
    sent = json.loads(STATE_FILE.read_text())
else:
    sent = {}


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

def fetch_data(symbols, timeframe, minutes):

    response = data.market_data.get_batch_history_bar(
        symbols,
        Category.US_STOCK.name,
        timeframe,
        HISTORY_LENGTH,
        trading_sessions=TRADING_SESSIONS
    )

    if response.status_code != 200:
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

        if minutes == 5:
            update_history(symbol, candles)

        df = calculate_indicators(candles)

        if len(df) >= 30:
            output[symbol] = df

    return output


# ==========================================
# LIVE SCANNER
# ==========================================

def scan():

    importlib.reload(watchlist)

    pairs = watchlist.WATCHLIST
    symbols = list(pairs.keys())
    session = market_session()

    print("\n" + "=" * 75)
    print(datetime.now(NY))
    print(f"Session: {session}")
    print(f"Monitoring {len(symbols)} stocks")
    print("=" * 75)

    etfs = sorted({etf for pair in pairs.values() for etf in (pair["long"], pair["inverse"])})
    quotes = fetch_etf_quotes(data, etfs)

    for start in range(0, len(symbols), BATCH_SIZE):

        batch = symbols[start:start + BATCH_SIZE]

        try:

            five = fetch_data(
                batch, Timespan.M5.name, 5
            )

            time.sleep(2)

            fifteen = fetch_data(
                batch, Timespan.M15.name, 15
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
                        "AFTER-HOURS": (16, 0)
                    }

                    hour, minute = session_starts[candle_session]

                    local = latest["time"].tz_convert(NY)

                    session_start = pd.Timestamp(datetime(
                        local.year, local.month, local.day,
                        hour, minute, tzinfo=NY
                    ))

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

                    bullish = latest["trend"] == 1

                    etf = pairs[symbol][
                        "long" if bullish else "inverse"
                    ]

                    score = result["score"]

                    # ETF liquidity verification

                    candle_id = latest["time"].isoformat()
                    quote = quotes.get(etf)
                    if result["reversal"] and sent.get(symbol) != candle_id:
                        quote = fetch_etf_quotes(data, [etf]).get(etf)

                    liquidity = evaluate_liquidity(
                        quote,
                        candle_session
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

                    if result["reversal"]:

                        record_signal(symbol, latest, etf)

                        print(
                            f"       >>> REVERSAL | "
                            f"{score}/4"
                        )

                        if sent.get(symbol) != candle_id:

                            if send_alert(symbol, latest, etf):

                                sent[symbol] = candle_id
                                save_history()

                        else:
                            print("       Alert already sent")

                except Exception as error:
                    print(
                        f"{symbol}: "
                        f"{type(error).__name__}: {error}"
                    )

        except Exception as error:
            print(f"Batch error: {type(error).__name__}")

        time.sleep(2)

    print("\nScan complete.")


# ==========================================
# MAIN PROGRAM
# ==========================================

print("=" * 75)
print("TRADING ECHO | LIVE SCANNER V5")
print("=" * 75)

initialize_journal()
print("Mode: Alerts only")
print("Signal journal: Enabled")
print("Batch ETF quotes: Enabled")
print("Entry timeframe: 5 minutes")
print("Confirmation timeframe: 15 minutes")
print("Supertrend: ATR 10 / Multiplier 3")
print("RVOL: 20-day same-time baseline")
print("VWAP: Session adjusted")
print("Signal scoring: 0-4")
print("Historical database updates: Enabled")
print("Automatic watchlist reload: Enabled")
print("Extended-hours scanning: Enabled")
print("Automatic trading: Disabled")
print("Press CTRL+C to stop")

try:

    while True:

        session = market_session()

        if session == "CLOSED":
            print("Market closed. Waiting...")

        elif session == "OVERNIGHT":
            print("Overnight access not yet verified.")

        else:
            try:
                scan()
            except Exception as error:
                print(f"Scan failed: {type(error).__name__}")

        time.sleep(SCAN_INTERVAL)

except KeyboardInterrupt:
    print("\nTrading Echo scanner stopped.")
