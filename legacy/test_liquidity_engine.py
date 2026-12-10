
import os

from datetime import datetime
from zoneinfo import ZoneInfo
from dotenv import load_dotenv

from webull.core.client import ApiClient
from webull.data.data_client import DataClient

from liquidity_engine import (
    fetch_etf_quotes,
    evaluate_liquidity
)

from watchlist import WATCHLIST

load_dotenv()

client = ApiClient(
    os.getenv("WEBULL_APP_KEY"),
    os.getenv("WEBULL_APP_SECRET"),
    "us"
)

client.add_endpoint("us", "api.webull.com")
data = DataClient(client)

now = datetime.now(ZoneInfo("America/New_York"))
minutes = now.hour * 60 + now.minute

if now.weekday() >= 5:
    session = "CLOSED"
elif 240 <= minutes < 570:
    session = "PRE-MARKET"
elif 570 <= minutes < 960:
    session = "REGULAR"
elif 960 <= minutes < 1200:
    session = "AFTER-HOURS"
else:
    session = "CLOSED"

etfs = sorted(set(
    etf
    for pair in WATCHLIST.values()
    for etf in [pair["long"], pair["inverse"]]
))

print("=" * 75)
print("TRADING ECHO | V4 LIQUIDITY TEST")
print("=" * 75)

print("Session:", session)
print("ETFs requested:", len(etfs))

quotes = fetch_etf_quotes(data, etfs)

print("Quotes received:", len(quotes))

passed = 0
failed = 0

for etf in etfs:

    result = evaluate_liquidity(
        quotes.get(etf),
        session
    )

    status = "PASS" if result["passed"] else "FAIL"

    if result["passed"]:
        passed += 1
    else:
        failed += 1

    print("\n" + "-" * 65)
    print(f"{etf} | {status}")

    if result["spread"] is not None:

        print(f"Bid: ${result['bid']:.2f}")
        print(f"Ask: ${result['ask']:.2f}")
        print(f"Spread: {result['spread']:.3f}%")
        print(f"Quote age: {result['quote_age']:.1f}s")
        print(f"Bid size: {result['bid_size']:g}")
        print(f"Ask size: {result['ask_size']:g}")

    if result["reasons"]:
        print("Reasons:", ", ".join(result["reasons"]))

print("\n" + "=" * 75)
print("LIQUIDITY SUMMARY")
print("=" * 75)
print("Total ETFs:", len(etfs))
print("Passed:", passed)
print("Failed:", failed)
print("Test complete.")
