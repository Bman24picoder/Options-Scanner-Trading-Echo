
import os
from dotenv import load_dotenv
from webull.core.client import ApiClient
from webull.data.data_client import DataClient
from webull.data.common.category import Category
from webull.data.common.timespan import Timespan

from indicators import calculate_indicators

load_dotenv()

client = ApiClient(
    os.getenv("WEBULL_APP_KEY"),
    os.getenv("WEBULL_APP_SECRET"),
    "us"
)

client.add_endpoint("us", "api.webull.com")

data = DataClient(client)

response = data.market_data.get_batch_history_bar(
    ["NVDA"],
    Category.US_STOCK.name,
    Timespan.M5.name,
    100
)

if response.status_code != 200:
    raise SystemExit(f"API error: {response.status_code}")

candles = response.json()["result"][0]["result"]

candles = [
    c for c in candles
    if c.get("trading_session") == "RTH"
]

df = calculate_indicators(candles)

print("\nTRADING ECHO - INDICATOR TEST")
print("=" * 40)

print(df[[
    "time",
    "close",
    "supertrend",
    "trend",
    "ema9",
    "ema21",
    "vwap",
    "rvol"
]].tail(10).to_string(index=False))

latest = df.iloc[-1]

print("\nLATEST CANDLE")
print("Ticker: NVDA")
print(f"Price: ${latest['close']:.2f}")
print(f"Supertrend: ${latest['supertrend']:.2f}")
print("Trend:", "BULLISH" if latest["trend"] == 1 else "BEARISH")
print(f"VWAP: ${latest['vwap']:.2f}")
print(f"Relative Volume: {latest['rvol']:.2f}x")
