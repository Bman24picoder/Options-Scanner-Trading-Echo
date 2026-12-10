"""Exercise SDK market-data calls without logging credentials or provider payloads."""
from datetime import datetime, timezone

from webull.data.common.timespan import Timespan

from live_scanner import create_data, market_session
from liquidity_engine import evaluate_liquidity, fetch_etf_quotes
from overnight import verified_session
from discovery import Discovery


def main():
    try:
        data = create_data()
    except Exception as error:
        raise SystemExit(f"Webull setup failed ({type(error).__name__}). Check local environment settings.") from None
    try:
        response = data.market_data.get_batch_history_bar(
            ["NVDA"], "US_STOCK", Timespan.M5.name, 5, trading_sessions="PRE,RTH,ATH")
        print(f"Batch history HTTP {response.status_code}")
        if response.status_code == 200:
            records = response.json().get("result", [])
            print(f"NVDA bars returned: {sum(len(row.get('result', [])) for row in records)}")
    except Exception as error:
        print(f"Batch history failed: {type(error).__name__}")
    now = datetime.now(timezone.utc)
    session = market_session(now)
    quotes = fetch_etf_quotes(data, ["NVDL"])
    print(f"Snapshots matched: {len(quotes)}")
    if quotes:
        result = evaluate_liquidity(quotes.get("NVDL"), session)
        print(f"Snapshot executable: {result['passed']}. {'; '.join(result['reasons'])}")
    ranked = Discovery()
    print(f"Ranked candidates: {len(ranked.refresh(data))}")
    print(f"Possible leveraged products by name: {len(ranked.leveraged_candidates)}")
    print(f"Overnight session verified: {verified_session(data, now, market_session) is not None}")


if __name__ == "__main__":
    main()
