
import sqlite3

from volume_engine import (
    calculate_adjusted_rvol,
    DATABASE
)

from watchlist import WATCHLIST

print("=" * 65)
print("TRADING ECHO | ADJUSTED RVOL TEST")
print("=" * 65)

with sqlite3.connect(DATABASE) as db:

    for symbol in WATCHLIST:

        row = db.execute("""
            SELECT timestamp, volume, session
            FROM candles
            WHERE symbol = ?
            ORDER BY timestamp DESC
            LIMIT 1
        """, (symbol,)).fetchone()

        if row is None:
            print(f"{symbol}: No historical data")
            continue

        timestamp, volume, session = row

        rvol, samples, average = (
            calculate_adjusted_rvol(
                symbol,
                timestamp,
                volume
            )
        )

        if rvol is None:

            print(
                f"{symbol:6} | "
                f"Insufficient baseline | "
                f"Samples: {samples}"
            )

            continue

        print(
            f"{symbol:6} | "
            f"RVOL: {rvol:5.2f}x | "
            f"Volume: {volume:10,.0f} | "
            f"Average: {average:10,.0f} | "
            f"Samples: {samples} | "
            f"{session}"
        )

print("\nTest complete.")
