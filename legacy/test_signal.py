
import os
import requests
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
    raise SystemExit("Webull data request failed.")

candles = response.json()["result"][0]["result"]

candles = [
    c for c in candles
    if c.get("trading_session") == "RTH"
]

df = calculate_indicators(candles)
latest = df.iloc[-1]

bullish = latest["trend"] == 1

direction = "BULLISH" if bullish else "BEARISH"
etf = "NVDL" if bullish else "NVD"
color = 5763719 if bullish else 15548997

payload = {
    "username": "Trading Echo",
    "embeds": [{
        "title": f"NVDA | {direction} Trend",
        "description": "Historical diagnostic - not an entry signal.",
        "color": color,
        "fields": [
            {
                "name": "Stock Price",
                "value": f"${latest['close']:.2f}",
                "inline": True
            },
            {
                "name": "Supertrend",
                "value": f"${latest['supertrend']:.2f}",
                "inline": True
            },
            {
                "name": "VWAP",
                "value": f"${latest['vwap']:.2f}",
                "inline": True
            },
            {
                "name": "Relative Volume",
                "value": f"{latest['rvol']:.2f}x",
                "inline": True
            },
            {
                "name": "Candidate ETF",
                "value": etf,
                "inline": True
            },
            {
                "name": "Timeframe",
                "value": "5 Minutes",
                "inline": True
            }
        ],
        "timestamp": latest["time"].isoformat(),
        "footer": {
            "text": "Trading Echo | Diagnostic Mode"
        }
    }]
}

try:
    result = requests.post(
        os.getenv("DISCORD_WEBHOOK_URL"),
        json=payload,
        timeout=15
    )

    if result.status_code in (200, 204):
        print("SUCCESS: Market analysis sent to Discord!")
    else:
        print(f"Discord error: {result.status_code}")

except requests.RequestException:
    print("Discord connection failed.")
