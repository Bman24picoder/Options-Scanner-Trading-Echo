
import os
import json
from dotenv import load_dotenv
from webull.core.client import ApiClient
from webull.data.data_client import DataClient
from webull.data.common.category import Category
from webull.data.common.timespan import Timespan

load_dotenv()

app_key = os.getenv("WEBULL_APP_KEY")
app_secret = os.getenv("WEBULL_APP_SECRET")

if not app_key or not app_secret:
    raise SystemExit("Missing Webull credentials.")

api_client = ApiClient(app_key, app_secret, "us")
api_client.add_endpoint("us", "api.webull.com")

data_client = DataClient(api_client)

print("Connecting to Webull...")
print("Requesting NVDA historical candles...")

response = data_client.market_data.get_batch_history_bar(
    ["NVDA"],
    Category.US_STOCK.name,
    Timespan.M5.name,
    100
)

print("HTTP Status:", response.status_code)

if response.status_code == 200:
    print("SUCCESS: Webull market data received!")
    print(json.dumps(response.json(), indent=2)[:3000])
else:
    print("FAILED: Check API permissions.")
