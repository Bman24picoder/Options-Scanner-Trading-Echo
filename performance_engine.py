"""Persist one outcome per signal and wall-clock horizon."""
import sqlite3
import math
from contextlib import closing
from datetime import datetime, timezone, timedelta

from execution import Costs
from liquidity_engine import evaluate_liquidity

DB_FILE = "signal_journal.db"
HORIZONS = (5, 15, 30, 60)
MAX_SAMPLE_DELAY = 90


def initialize_performance():
    with closing(sqlite3.connect(DB_FILE)) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS performance (
                signal_id INTEGER NOT NULL,
                horizon_minutes INTEGER NOT NULL,
                target_time TEXT NOT NULL,
                observed_at TEXT,
                quote_time TEXT,
                entry_ask REAL,
                exit_bid REAL,
                return_pct REAL,
                status TEXT NOT NULL,
                PRIMARY KEY (signal_id, horizon_minutes),
                FOREIGN KEY (signal_id) REFERENCES signals(id)
            )
        """)
        columns = {row[1] for row in conn.execute("PRAGMA table_info(performance)")}
        for name in ("net_return_pct", "slippage_bps", "fee_bps"):
            if name not in columns:
                conn.execute(f"ALTER TABLE performance ADD COLUMN {name} REAL")


def pending(conn, now):
    conn.row_factory = sqlite3.Row
    return conn.execute("""
        WITH horizons(horizon) AS (VALUES (5), (15), (30), (60))
        SELECT s.*, h.horizon FROM signals s CROSS JOIN horizons h
        LEFT JOIN performance p ON p.signal_id = s.id AND p.horizon_minutes = h.horizon
        WHERE p.signal_id IS NULL
          AND julianday(s.detected_at) + h.horizon / 1440.0 <= julianday(?)
    """, (now.isoformat(),)).fetchall()


def target_time(signal):
    return datetime.fromisoformat(signal["detected_at"]) + timedelta(minutes=signal["horizon"])


def due_symbols(now, session):
    with closing(sqlite3.connect(DB_FILE)) as conn:
        return {row["etf"] for row in pending(conn, now)
                if row["etf"] and row["liquidity_passed"] and row["session"] == session
                and 0 <= (now - target_time(row)).total_seconds() <= MAX_SAMPLE_DELAY}


def update_performance(quotes, session, *, now=None, overnight_code=None, costs=Costs()):
    now = now or datetime.now(timezone.utc)
    inserted = 0
    with closing(sqlite3.connect(DB_FILE)) as conn, conn:
        for signal in pending(conn, now):
            target = target_time(signal)
            delay = (now - target).total_seconds()
            if delay < 0:
                continue
            ask = signal["ask"]
            bid = gross = net = quote_time = observed = None
            if not signal["liquidity_passed"]:
                status = "ENTRY_BLOCKED"
            elif ask is None or not math.isfinite(ask) or ask <= 0:
                status = "INVALID_ENTRY"
            elif delay > MAX_SAMPLE_DELAY:
                status = "MISSED_WINDOW"
            elif signal["session"] != session:
                status = "SESSION_CHANGED"
            else:
                quote = quotes.get(signal["etf"])
                liquidity = evaluate_liquidity(quote, session, now=now,
                                               overnight_code=overnight_code)
                if not liquidity["passed"]:
                    continue
                stamp = datetime.fromtimestamp(float(quote["quote_time"]) / 1000, timezone.utc)
                if stamp < target:
                    continue
                quote_time = stamp.isoformat()
                observed = now.isoformat()
                bid = liquidity["bid"]
                gross = (bid / ask - 1) * 100
                net = costs.return_pct(ask, bid)
                status = "RECORDED"
            cursor = conn.execute("""
                INSERT INTO performance (
                    signal_id, horizon_minutes, target_time, observed_at, quote_time,
                    entry_ask, exit_bid, return_pct, status, net_return_pct, slippage_bps, fee_bps
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(signal_id, horizon_minutes) DO NOTHING
            """, (signal["id"], signal["horizon"], target.isoformat(), observed,
                  quote_time, ask, bid, gross, status, net, costs.slippage_bps, costs.fee_bps))
            inserted += cursor.rowcount
    return inserted


if __name__ == "__main__":
    initialize_performance()
