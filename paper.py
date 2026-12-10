"""A SQLite paper ledger. Orders never leave this process."""
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone

from execution import Costs
from liquidity_engine import evaluate_liquidity


def initialize(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS paper_account (
            id INTEGER PRIMARY KEY CHECK(id = 1), cash REAL NOT NULL
        );
        INSERT OR IGNORE INTO paper_account VALUES (1, 10000);
        CREATE TABLE IF NOT EXISTS paper_trades (
            signal_id INTEGER PRIMARY KEY, symbol TEXT NOT NULL, quantity INTEGER,
            entry_time TEXT, entry_ask REAL, entry_cost REAL,
            exit_time TEXT, exit_bid REAL, exit_proceeds REAL, status TEXT NOT NULL,
            fee_bps REAL, slippage_bps REAL
        );
        CREATE INDEX IF NOT EXISTS paper_entry_book ON paper_trades(symbol, entry_time);
        CREATE INDEX IF NOT EXISTS paper_exit_book ON paper_trades(symbol, exit_time);
    """)


def symbols(path):
    with closing(sqlite3.connect(path)) as db:
        initialize(db)
        return {row[0] for row in db.execute("""
            SELECT symbol FROM paper_trades WHERE status = 'OPEN'
            UNION
            SELECT etf FROM signals WHERE liquidity_passed = 1 AND etf IS NOT NULL
            AND id NOT IN (SELECT signal_id FROM paper_trades)
            AND julianday(detected_at) >= julianday('now', '-90 seconds')
        """)}


def step(path, quotes, session, *, now=None, overnight_code=None, costs=Costs()):
    now = now or datetime.now(timezone.utc)
    with closing(sqlite3.connect(path)) as db, db:
        initialize(db)
        db.row_factory = sqlite3.Row
        db.execute("BEGIN IMMEDIATE")
        cash = db.execute("SELECT cash FROM paper_account").fetchone()[0]
        executable = {}
        for symbol, quote in quotes.items():
            result = evaluate_liquidity(quote, session, now=now, overnight_code=overnight_code)
            if result["passed"]:
                stamp = datetime.fromtimestamp(float(quote["quote_time"]) / 1000, timezone.utc)
                for side, column in (("ask", "entry_time"), ("bid", "exit_time")):
                    used = db.execute(
                        f"SELECT COALESCE(SUM(quantity), 0) FROM paper_trades WHERE symbol=? AND {column}=?",
                        (symbol, stamp.isoformat()),
                    ).fetchone()[0]
                    result[f"{side}_size"] = max(0, result[f"{side}_size"] - used)
                executable[symbol] = (result, stamp)

        for order in db.execute("SELECT * FROM paper_trades WHERE status = 'OPEN' ORDER BY signal_id").fetchall():
            symbol = order["symbol"]
            if symbol not in executable:
                continue
            quote, stamp = executable[symbol]
            target = datetime.fromisoformat(order["entry_time"]) + timedelta(minutes=15)
            size = order["quantity"]
            if stamp < target or quote["bid_size"] < size:
                continue
            order_costs = Costs(order["slippage_bps"], order["fee_bps"])
            proceeds = size * order_costs.sell(quote["bid"])
            cash += proceeds
            quote["bid_size"] -= size
            db.execute("""
                UPDATE paper_trades SET exit_time=?, exit_bid=?, exit_proceeds=?, status='CLOSED'
                WHERE signal_id=?
            """, (stamp.isoformat(), quote["bid"], proceeds, order["signal_id"]))

        orders = db.execute("""
            SELECT * FROM signals WHERE liquidity_passed = 1 AND etf IS NOT NULL
            AND id NOT IN (SELECT signal_id FROM paper_trades)
            ORDER BY id
        """).fetchall()
        for order in orders:
            detected = datetime.fromisoformat(order["detected_at"])
            symbol = order["etf"]
            if (now - detected).total_seconds() > 90 or session != order["session"]:
                db.execute("INSERT INTO paper_trades(signal_id,symbol,status) VALUES (?,?,'EXPIRED')",
                           (order["id"], symbol))
                continue
            if symbol not in executable:
                continue
            quote, stamp = executable[symbol]
            if stamp <= detected:
                continue
            price = costs.buy(quote["ask"])
            size = min(10, int(quote["ask_size"]), int(cash // price))
            if size < 1:
                continue
            entry_cost = size * price
            cash -= entry_cost
            quote["ask_size"] -= size
            db.execute("""
                INSERT INTO paper_trades (signal_id,symbol,quantity,entry_time,entry_ask,entry_cost,
                                          status,fee_bps,slippage_bps)
                VALUES (?,?,?,?,?,?,'OPEN',?,?)
            """, (order["id"], symbol, size, stamp.isoformat(), quote["ask"], entry_cost,
                  costs.fee_bps, costs.slippage_bps))
        db.execute("UPDATE paper_account SET cash=?", (cash,))
