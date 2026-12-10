from contextlib import closing

import sqlite3
import json
from datetime import datetime, timezone

DB_FILE = "signal_journal.db"


def initialize_journal():

    with closing(sqlite3.connect(DB_FILE)) as conn, conn:

        conn.execute("BEGIN IMMEDIATE")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS signals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                candle_time TEXT NOT NULL,
                detected_at TEXT NOT NULL,
                session TEXT,
                direction TEXT,
                etf TEXT,
                stock_price REAL,
                supertrend REAL,
                vwap REAL,
                rvol REAL,
                score INTEGER,
                trend15 INTEGER,
                vwap_confirmed INTEGER,
                ema_confirmed INTEGER,
                volume_confirmed INTEGER,
                bid REAL,
                ask REAL,
                spread REAL,
                bid_size REAL,
                ask_size REAL,
                quote_age REAL,
                liquidity_passed INTEGER,
                liquidity_reasons TEXT,
                tier TEXT,
                UNIQUE(symbol, candle_time)
            )
        """)

        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_signal_time
            ON signals(candle_time)
        """)

        columns = {row[1] for row in conn.execute("PRAGMA table_info(signals)")}
        if "setup" not in columns:
            conn.execute("ALTER TABLE signals ADD COLUMN setup TEXT NOT NULL DEFAULT 'REVERSAL'")

    print("Signal journal initialized.")


def record_signal(symbol, latest, etf):

    liquidity = latest.get("liquidity", {})

    direction = (
        "BULLISH"
        if latest["trend"] == 1
        else "BEARISH"
    )

    values = (
        symbol,
        latest["time"].isoformat(),
        datetime.now(timezone.utc).isoformat(),
        latest.get("session"),
        direction,
        etf,
        float(latest["close"]),
        float(latest["supertrend"]),
        float(latest["vwap"]),
        latest.get("rvol"),
        int(latest.get("score", 0)),
        int(bool(latest.get("trend15"))),
        int(bool(latest.get("vwap_confirmed"))),
        int(bool(latest.get("ema_confirmed"))),
        int(bool(latest.get("volume_confirmed"))),
        liquidity.get("bid"),
        liquidity.get("ask"),
        liquidity.get("spread"),
        liquidity.get("bid_size"),
        liquidity.get("ask_size"),
        liquidity.get("quote_age"),
        int(bool(liquidity.get("passed"))),
        json.dumps(liquidity.get("reasons", [])),
        latest.get("tier", "UNVERIFIED"),
        latest.get("setup", "REVERSAL")
    )

    with closing(sqlite3.connect(DB_FILE)) as conn, conn:

        cursor = conn.execute("""
            INSERT INTO signals (
                symbol,
                candle_time,
                detected_at,
                session,
                direction,
                etf,
                stock_price,
                supertrend,
                vwap,
                rvol,
                score,
                trend15,
                vwap_confirmed,
                ema_confirmed,
                volume_confirmed,
                bid,
                ask,
                spread,
                bid_size,
                ask_size,
                quote_age,
                liquidity_passed,
                liquidity_reasons,
                tier, setup
            )
            VALUES (
                ?, ?, ?, ?, ?, ?,
                ?, ?, ?, ?, ?, ?,
                ?, ?, ?, ?, ?, ?,
                ?, ?, ?, ?, ?, ?, ?
            )
            ON CONFLICT(symbol, candle_time)
            DO NOTHING
        """, values)

        inserted = cursor.rowcount == 1

    if inserted:
        print(f"Signal recorded: {symbol} | {direction}")

    return inserted


if __name__ == "__main__":
    initialize_journal()

