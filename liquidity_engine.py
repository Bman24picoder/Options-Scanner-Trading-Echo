
import math
import time

from webull.data.common.category import Category

# ==========================================
# LIQUIDITY SETTINGS
# ==========================================

MAX_REGULAR_SPREAD = 0.15
MAX_EXTENDED_SPREAD = 0.25
MAX_QUOTE_AGE = 30


# ==========================================
# FETCH ETF SNAPSHOTS
# ==========================================

def fetch_etf_quotes(data, symbols, *, overnight=False):
    # Bound snapshot batches independently of the active watchlist size.
    symbols = sorted(set(symbols))
    quotes = {}
    for start in range(0, len(symbols), 5):
        quotes.update(_fetch_quotes(data, symbols[start:start + 5], overnight))
    return quotes


def _fetch_quotes(data, symbols, overnight):

    symbols = sorted(set(symbols))

    if not symbols:
        return {}

    try:

        response = data.market_data.get_snapshot(
            symbols,
            Category.US_STOCK.name,
            extend_hour_required=True,
            **({"overnight_required": True} if overnight else {})
        )

        if response.status_code != 200:
            print(f"Quote API error: {response.status_code}")
            return {}

        payload = response.json()

        if isinstance(payload, list):
            records = payload

        elif isinstance(payload, dict):
            records = payload.get("result", [])

        else:
            return {}

        if not isinstance(records, list):
            return {}

        return {
            item["symbol"]: item
            for item in records
            if isinstance(item, dict)
            and "symbol" in item
        }

    except Exception as error:

        print(f"Quote request failed: {type(error).__name__}")
        return {}


# ==========================================
# EVALUATE ETF LIQUIDITY
# ==========================================

def evaluate_liquidity(quote, session, *, now=None, overnight_code=None):

    result = {
        "passed": False,
        "bid": None,
        "ask": None,
        "spread": None,
        "bid_size": None,
        "ask_size": None,
        "quote_age": None,
        "reasons": []
    }

    if not quote:
        result["reasons"].append("No quote available")
        return result

    try:

        bid = float(quote["bid"])
        ask = float(quote["ask"])

        bid_size = float(quote["bid_size"])
        ask_size = float(quote["ask_size"])

        quote_time = float(quote["quote_time"]) / 1000

        values = [
            bid, ask, bid_size,
            ask_size, quote_time
        ]

        if not all(math.isfinite(v) for v in values):
            raise ValueError("Invalid numeric data")

    except (KeyError, ValueError, TypeError):

        result["reasons"].append("Invalid quote fields")
        return result

    result["bid"] = bid
    result["ask"] = ask
    result["bid_size"] = bid_size
    result["ask_size"] = ask_size

    if bid <= 0 or ask <= bid:

        result["reasons"].append("Invalid or locked market")
        return result

    midpoint = (bid + ask) / 2

    spread = ((ask - bid) / midpoint) * 100

    quote_age = (time.time() if now is None else now.timestamp()) - quote_time

    result["spread"] = spread
    result["quote_age"] = quote_age

    session_map = {
        "REGULAR": "RTH",
        "PRE-MARKET": "PRE",
        "AFTER-HOURS": "ATH",
        "OVERNIGHT": overnight_code
    }

    expected_session = session_map.get(session)

    max_spread = (
        MAX_REGULAR_SPREAD
        if session == "REGULAR"
        else MAX_EXTENDED_SPREAD
    )

    if spread > max_spread:
        result["reasons"].append("Spread too wide")

    if quote_age > MAX_QUOTE_AGE:
        result["reasons"].append("Stale quote")

    if quote_age < 0:
        result["reasons"].append("Future quote timestamp")

    if bid_size <= 0 or ask_size <= 0:
        result["reasons"].append("Missing displayed liquidity")

    if quote.get("list_status") != "LISTED":
        result["reasons"].append("Security not listed")

    if expected_session is None:
        result["reasons"].append("Unsupported session")

    elif quote.get("trade_status") != expected_session:
        result["reasons"].append("Trading session mismatch")

    result["passed"] = len(result["reasons"]) == 0

    return result
