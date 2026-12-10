"""Shared scanner configuration for the scanner and Discord processes."""
import re
import sqlite3
from contextlib import closing, contextmanager

DB_FILE = "scanner_settings.db"
PATTERN = re.compile(r"[A-Z][A-Z0-9.\-]{0,11}")


def ticker(value):
    symbol = value.strip().upper()
    if not PATTERN.fullmatch(symbol):
        raise ValueError("Enter a valid ticker symbol.")
    return symbol


@contextmanager
def database():
    with closing(sqlite3.connect(DB_FILE)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS watchlist (symbol TEXT PRIMARY KEY, long TEXT, inverse TEXT)")
        db.execute("CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY, value INTEGER NOT NULL)")
        yield db


def set_pair(symbol, long=None, inverse=None):
    if (long is None) != (inverse is None):
        raise ValueError("Provide both ETF tickers.")
    values = (ticker(symbol), ticker(long) if long else None, ticker(inverse) if inverse else None)
    if long is not None and (None in values or len(set(values)) != 3):
        raise ValueError("Provide three distinct ticker symbols.")
    with database() as db:
        db.execute("INSERT OR REPLACE INTO watchlist VALUES (?, ?, ?)", values)


def add_stock(symbol):
    with database() as db:
        db.execute("INSERT OR REPLACE INTO watchlist VALUES (?, '', NULL)", (ticker(symbol),))


def effective_watchlist(defaults):
    with database() as db:
        rows = db.execute("SELECT symbol, long, inverse FROM watchlist").fetchall()
    pairs = defaults.copy()
    for symbol, long, inverse in rows:
        if long is None:
            pairs.pop(symbol, None)
        elif long == "":
            pairs[symbol] = {}
        else:
            pairs[symbol] = {"long": long, "inverse": inverse}
    return pairs, {symbol for symbol, long, _ in rows if long is None}


def set_paused(paused):
    with database() as db:
        db.execute("INSERT OR REPLACE INTO settings VALUES ('paused', ?)", (int(paused),))


def is_paused():
    with database() as db:
        row = db.execute("SELECT value FROM settings WHERE name = 'paused'").fetchone()
    return bool(row and row[0])
