
import os
import time
import sqlite3
import pandas as pd

from datetime import datetime, timedelta, timezone
from dotenv import load_dotenv

from webull.core.client import ApiClient
from webull.data.data_client import DataClient
from webull.data.common.category import Category
from webull.data.common.timespan import Timespan

from watchlist import WATCHLIST

load_dotenv()

from volume_engine import DATABASE, initialize_history
LOOKBACK_DAYS = 35
WINDOW_DAYS = 5
BATCH_SIZE = 5
SESSIONS = "PRE,RTH,ATH"

# Webull connection

client = ApiClient(
    os.getenv("WEBULL_APP_KEY"),
    os.getenv("WEBULL_APP_SECRET"),
    "us"
)

client.add_endpoint("us", "api.webull.com")
data = DataClient(client)

# Create local database

db = sqlite3.connect(DATABASE)

initialize_history(db)

db.commit()

symbols = list(WATCHLIST.keys())

end = datetime.now(timezone.utc)
start = end - timedelta(days=LOOKBACK_DAYS)

print("=" * 60)
print("TRADING ECHO | HISTORICAL DATA BUILDER")
print("=" * 60)
print(f"Stocks: {len(symbols)}")
print(f"Lookback: {LOOKBACK_DAYS} calendar days")
print(f"Database: {DATABASE}")

window_start = start

while window_start < end:

    window_end = min(
        window_start + timedelta(days=WINDOW_DAYS),
        end
    )

    print(
        f"\nDownloading "
        f"{window_start.date()} to "
        f"{window_end.date()}"
    )

    for i in range(0, len(symbols), BATCH_SIZE):

        batch = symbols[i:i + BATCH_SIZE]

        try:

            response = data.market_data.get_batch_history_bar(
                batch,
                Category.US_STOCK.name,
                Timespan.M5.name,
                1200,
                trading_sessions=SESSIONS,
                start_time=int(
                    window_start.timestamp() * 1000
                ),
                end_time=int(
                    window_end.timestamp() * 1000
                )
            )

            if response.status_code != 200:

                print(
                    f"API error: "
                    f"{response.status_code}"
                )

                time.sleep(5)
                continue

            for stock in response.json().get("result", []):

                symbol = stock["symbol"]
                rows = []

                for candle in stock.get("result", []):

                    try:

                        ts = pd.to_datetime(
                            candle["time"],
                            utc=True
                        )

                        # Exclude unfinished candles

                        if ts + pd.Timedelta(minutes=5) > pd.Timestamp.now(tz="UTC"):
                            continue

                        if not (
                            pd.Timestamp(window_start)
                            <= ts
                            < pd.Timestamp(window_end)
                        ):
                            continue

                        local = ts.tz_convert(
                            "America/New_York"
                        )

                        session = candle.get(
                            "trading_session",
                            "UNKNOWN"
                        )

                        rows.append((
                            symbol,
                            ts.isoformat(),
                            local.strftime("%Y-%m-%d"),
                            local.strftime("%H:%M"),
                            session,
                            float(candle["open"]),
                            float(candle["high"]),
                            float(candle["low"]),
                            float(candle["close"]),
                            float(candle["volume"])
                        ))

                    except (KeyError, ValueError, TypeError):
                        continue

                db.executemany("""
                    INSERT OR REPLACE INTO candles
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, rows)

                db.commit()

                print(
                    f"{symbol}: "
                    f"{len(rows)} candles saved"
                )

        except Exception as error:

            print(
                f"Request failed: "
                f"{type(error).__name__}"
            )

        time.sleep(3)

    window_start = window_end

# Database summary

print("\n" + "=" * 60)
print("DATABASE SUMMARY")
print("=" * 60)

results = db.execute("""
    SELECT
        symbol,
        COUNT(*),
        COUNT(DISTINCT trading_date),
        MIN(trading_date),
        MAX(trading_date)
    FROM candles
    GROUP BY symbol
    ORDER BY symbol
""").fetchall()

for symbol, count, days, first, last in results:

    print(
        f"{symbol:6} | "
        f"{count:5} candles | "
        f"{days:2} days | "
        f"{first} to {last}"
    )

total = db.execute(
    "SELECT COUNT(*) FROM candles"
).fetchone()[0]

print("\nTotal candles:", total)

db.close()

print("Historical database build complete.")
