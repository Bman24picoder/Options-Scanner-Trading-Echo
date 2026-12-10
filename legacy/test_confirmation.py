
import os
import pandas as pd

from dotenv import load_dotenv
from webull.core.client import ApiClient
from webull.data.data_client import DataClient
from webull.data.common.category import Category
from webull.data.common.timespan import Timespan

from indicators import calculate_indicators
from volume_engine import calculate_adjusted_rvol
from confirmation_engine import evaluate_setup

load_dotenv()

client = ApiClient(
    os.getenv("WEBULL_APP_KEY"),
    os.getenv("WEBULL_APP_SECRET"),
    "us"
)

client.add_endpoint("us", "api.webull.com")
data = DataClient(client)

SYMBOLS = ["NVDA", "TSLA", "AMD", "AAPL", "AMZN"]


def fetch(timeframe, minutes):

    response = data.market_data.get_batch_history_bar(
        SYMBOLS,
        Category.US_STOCK.name,
        timeframe,
        400,
        trading_sessions="PRE,RTH,ATH"
    )

    if response.status_code != 200:
        raise RuntimeError(
            f"API error: {response.status_code}"
        )

    output = {}
    now = pd.Timestamp.now(tz="UTC")

    for stock in response.json().get("result", []):

        candles = [
            c for c in stock["result"]
            if pd.to_datetime(c["time"], utc=True)
            + pd.Timedelta(minutes=minutes) <= now
        ]

        if len(candles) >= 30:
            output[stock["symbol"]] = (
                calculate_indicators(candles)
            )

    return output


print("TRADING ECHO | V3 CONFIRMATION TEST")

five = fetch(Timespan.M5.name, 5)
fifteen = fetch(Timespan.M15.name, 15)

for symbol in SYMBOLS:

    if symbol not in five or symbol not in fifteen:
        print(f"{symbol}: Missing data")
        continue

    df5 = five[symbol]
    df15 = fifteen[symbol]

    latest = df5.iloc[-1]

    rvol, samples, average = calculate_adjusted_rvol(
        symbol,
        latest["time"],
        latest["volume"]
    )

    result = evaluate_setup(df5, df15, rvol)

    if result is None:
        print(f"{symbol}: Confirmation unavailable")
        continue

    print("\n" + "=" * 55)
    print(f"{symbol} | {result['direction']}")
    print(f"5m candle: {latest['time']}")
    print(f"15m alignment: {result['trend15']}")
    print(f"Session VWAP: ${result['session_vwap']:.2f}")
    print(f"VWAP alignment: {result['vwap']}")
    print(f"EMA alignment: {result['ema']}")

    if rvol is not None:
        print(f"Adjusted RVOL: {rvol:.2f}x")
    else:
        print("Adjusted RVOL: Unavailable")

    print(f"Volume alignment: {result['volume']}")
    print(f"Fresh reversal: {result['reversal']}")
    print(f"Score: {result['score']}/4")
    print(f"Quality: {result['quality']}")

print("\nTest complete.")
