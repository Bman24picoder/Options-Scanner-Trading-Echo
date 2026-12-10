
import os
from dotenv import load_dotenv
from webull.core.client import ApiClient
from webull.data.data_client import DataClient
from webull.data.common.category import Category
from webull.data.common.timespan import Timespan

from indicators import calculate_indicators
from watchlist import WATCHLIST

load_dotenv()

client = ApiClient(
    os.getenv("WEBULL_APP_KEY"),
    os.getenv("WEBULL_APP_SECRET"),
    "us"
)

client.add_endpoint("us", "api.webull.com")
data = DataClient(client)

print("TRADING ECHO | MARKET SCANNER")
print("=" * 60)

symbols = list(WATCHLIST.keys())

# Request stocks in small batches
for start in range(0, len(symbols), 5):

    batch = symbols[start:start + 5]

    response = data.market_data.get_batch_history_bar(
        batch,
        Category.US_STOCK.name,
        Timespan.M5.name,
        100
    )

    if response.status_code != 200:
        print(f"Batch failed: HTTP {response.status_code}")
        continue

    for stock in response.json().get("result", []):

        symbol = stock["symbol"]

        try:
            candles = [
                c for c in stock["result"]
                if c.get("trading_session") == "RTH"
            ]

            df = calculate_indicators(candles)

            latest = df.iloc[-1]
            previous = df.iloc[-2]

            bullish = latest["trend"] == 1

            direction = "BULLISH" if bullish else "BEARISH"

            reversal = (
                latest["trend"] != previous["trend"]
            )

            etf = WATCHLIST[symbol][
                "long" if bullish else "inverse"
            ]

            print(f"\n{symbol} | {direction}")
            print(f"Price: ${latest['close']:.2f}")
            print(f"Supertrend: ${latest['supertrend']:.2f}")
            print(f"VWAP: ${latest['vwap']:.2f}")
            print(f"RVOL: {latest['rvol']:.2f}x")
            print(f"Candidate ETF: {etf}")
            print(f"Reversal: {reversal}")
            print(f"Candle: {latest['time']}")

        except Exception as error:
            print(f"{symbol}: {type(error).__name__}")

print("\nSCAN COMPLETE")
