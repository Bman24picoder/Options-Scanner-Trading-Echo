
import os
import json
import time

from datetime import datetime, timezone
from dotenv import load_dotenv

from webull.core.client import ApiClient
from webull.data.data_client import DataClient
from webull.data.common.category import Category

load_dotenv()

client = ApiClient(
    os.getenv("WEBULL_APP_KEY"),
    os.getenv("WEBULL_APP_SECRET"),
    "us"
)

client.add_endpoint("us", "api.webull.com")
data = DataClient(client)

SYMBOLS = ["TSLL", "NVDL", "NVD", "AMDL", "DAMD"]

print("=" * 65)
print("TRADING ECHO | ETF LIQUIDITY TEST")
print("=" * 65)

print("Request time:", datetime.now(timezone.utc))

for symbol in SYMBOLS:

    print("\n" + "=" * 65)
    print(f"ETF: {symbol}")
    print("=" * 65)

    try:

        response = data.market_data.get_quotes(
            symbol,
            Category.US_STOCK.name,
            depth=1
        )

        print("HTTP Status:", response.status_code)

        print(json.dumps(
            response.json(),
            indent=2
        ))

    except Exception as error:

        print("Request failed:", type(error).__name__)

    time.sleep(2)

print("\n" + "=" * 65)
print("EXTENDED HOURS SNAPSHOT TEST")
print("=" * 65)

try:

    response = data.market_data.get_snapshot(
        SYMBOLS,
        Category.US_STOCK.name,
        extend_hour_required=True
    )

    print("HTTP Status:", response.status_code)

    print(json.dumps(
        response.json(),
        indent=2
    ))

except Exception as error:

    print("Request failed:", type(error).__name__)

print("\nTest complete.")
