"""Require opt-in and fresh account-specific evidence before using overnight data."""
import os

import pandas as pd
from webull.data.common.timespan import Timespan

from liquidity_engine import evaluate_liquidity, fetch_etf_quotes
from scanner_settings import ticker


def verified_session(data, now, market_session):
    bars_code = os.getenv("TRADING_ECHO_OVERNIGHT_BARS")
    quote_code = os.getenv("TRADING_ECHO_OVERNIGHT_QUOTES")
    probe = os.getenv("TRADING_ECHO_OVERNIGHT_PROBE")
    if not (bars_code and quote_code and probe) or market_session(now) != "OVERNIGHT":
        return None
    try:
        probe = ticker(probe)
        for interval, span in ((5, Timespan.M5), (15, Timespan.M15)):
            response = data.market_data.get_batch_history_bar(
                [probe], "US_STOCK", span.name, 6, trading_sessions=bars_code)
            if response.status_code != 200:
                return None
            matching = [pd.Timestamp(bar["time"]) for block in response.json()["result"]
                        if block["symbol"] == probe for bar in block["result"]
                        if bar.get("trading_session") == bars_code]
            if not any(
                market_session(stamp.to_pydatetime()) == "OVERNIGHT"
                and 0 <= (now - stamp).total_seconds() - interval * 60 < interval * 60
                for stamp in matching if stamp.tzinfo is not None
            ):
                return None
        quote = fetch_etf_quotes(data, [probe], overnight=True).get(probe)
        if evaluate_liquidity(quote, "OVERNIGHT", overnight_code=quote_code)["passed"]:
            return bars_code, quote_code
    except Exception as error:
        print(f"Overnight probe failed: {type(error).__name__}")
    return None
