
import sqlite3
import sys
import os
from contextlib import closing
import pandas as pd

from pathlib import Path

DATABASE = Path(sys.executable if getattr(sys, "frozen", False) else __file__).with_name("market_history.db")

if os.environ.get("TRADING_ECHO_DATA_DIR"):
    DATABASE = Path(os.environ["TRADING_ECHO_DATA_DIR"]) / "market_history.db"

BASELINE_DAYS = 20
MIN_SAMPLES = 10


def get_session(timestamp):

    local = pd.to_datetime(
        timestamp, utc=True
    ).tz_convert("America/New_York")

    minutes = local.hour * 60 + local.minute

    if 240 <= minutes < 570:
        return "PRE"

    if 570 <= minutes < 960:
        return "RTH"

    if 960 <= minutes < 1200:
        return "ATH"

    return "OVERNIGHT"


def session_date(local):
    if local.hour < 4:
        return (local - pd.DateOffset(days=1)).strftime("%Y-%m-%d")
    return local.strftime("%Y-%m-%d")


def calculate_adjusted_rvol(symbol, timestamp, volume):

    local = pd.to_datetime(
        timestamp, utc=True
    ).tz_convert("America/New_York")

    trading_date = session_date(local)
    time_slot = local.strftime("%H:%M")
    session = get_session(timestamp)

    if not DATABASE.exists():
        return None, 0, None

    with closing(sqlite3.connect(DATABASE)) as db:

        rows = db.execute("""
            SELECT volume
            FROM candles
            WHERE symbol = ?
              AND session = ?
              AND time_slot = ?
              AND trading_date < ?
              AND volume >= 0
            ORDER BY trading_date DESC
            LIMIT ?
        """, (
            symbol,
            session,
            time_slot,
            trading_date,
            BASELINE_DAYS
        )).fetchall()

    samples = len(rows)

    if samples < MIN_SAMPLES:
        return None, samples, None

    average_volume = sum(
        row[0] for row in rows
    ) / samples

    if average_volume <= 0:
        return None, samples, average_volume

    rvol = float(volume) / average_volume

    return rvol, samples, average_volume


def update_history(symbol, candles):

    rows = []

    for candle in candles:

        ts = pd.to_datetime(
            candle["time"], utc=True
        )

        if ts + pd.Timedelta(minutes=5) > pd.Timestamp.now(tz="UTC"):
            continue

        local = ts.tz_convert(
            "America/New_York"
        )

        rows.append((
            symbol,
            ts.isoformat(),
            session_date(local),
            local.strftime("%H:%M"),
            get_session(ts),
            float(candle["open"]),
            float(candle["high"]),
            float(candle["low"]),
            float(candle["close"]),
            float(candle["volume"])
        ))

    with closing(sqlite3.connect(DATABASE)) as db, db:
        initialize_history(db)

        db.executemany("""
            INSERT OR REPLACE INTO candles
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, rows)

        db.commit()


def initialize_history(db):
    db.execute("""
CREATE TABLE IF NOT EXISTS candles (
    symbol TEXT NOT NULL,
    timestamp TEXT NOT NULL,
    trading_date TEXT NOT NULL,
    time_slot TEXT NOT NULL,
    session TEXT NOT NULL,
    open REAL,
    high REAL,
    low REAL,
    close REAL,
    volume REAL,
    PRIMARY KEY (symbol, timestamp)
)
""")

    db.execute("""
CREATE INDEX IF NOT EXISTS idx_volume_baseline
ON candles (
    symbol,
    session,
    time_slot,
    trading_date
)
""")

