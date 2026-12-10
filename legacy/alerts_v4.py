
import os
import requests
from dotenv import load_dotenv

load_dotenv()

WEBHOOK = os.getenv("DISCORD_WEBHOOK_URL")


def send_alert(symbol, latest, etf):

    bullish = latest["trend"] == 1
    direction = "BULLISH" if bullish else "BEARISH"

    score = int(latest.get("score", 0))
    session = latest.get("session", "UNKNOWN")

    liquidity = latest.get("liquidity", {})
    passed = liquidity.get("passed", False)

    tier = latest.get("tier", "UNVERIFIED")

    if not passed:
        color = 9807270
    elif score == 4:
        color = 5763719 if bullish else 15548997
    else:
        color = 16753920

    def check(value):
        return "YES" if value else "NO"

    def number(value, decimals=2):
        if value is None:
            return "N/A"
        return f"{value:.{decimals}f}"

    reasons = ", ".join(
        liquidity.get("reasons", [])
    ) or "None"

    payload = {
        "username": "Trading Echo",
        "allowed_mentions": {"parse": []},
        "embeds": [{
            "title": f"{symbol} | {direction} | {score}/4",
            "description": (
                f"**{tier}**\n"
                "Fresh 5-minute Supertrend reversal.\n"
                "Research watch alert only."
            ),
            "color": color,
            "fields": [
                {
                    "name": "Candidate ETF",
                    "value": etf,
                    "inline": True
                },
                {
                    "name": "Stock Price",
                    "value": f"${latest['close']:.2f}",
                    "inline": True
                },
                {
                    "name": "Session",
                    "value": session,
                    "inline": True
                },
                {
                    "name": "Supertrend",
                    "value": f"${latest['supertrend']:.2f}",
                    "inline": True
                },
                {
                    "name": "Session VWAP",
                    "value": f"${latest['vwap']:.2f}",
                    "inline": True
                },
                {
                    "name": "Adjusted RVOL",
                    "value": number(latest.get("rvol")) + "x",
                    "inline": True
                },
                {
                    "name": "Technical Confirmation",
                    "value": (
                        f"15m Trend: {check(latest.get('trend15'))}\n"
                        f"VWAP: {check(latest.get('vwap_confirmed'))}\n"
                        f"EMA: {check(latest.get('ema_confirmed'))}\n"
                        f"Volume: {check(latest.get('volume_confirmed'))}"
                    ),
                    "inline": False
                },
                {
                    "name": "ETF Liquidity",
                    "value": "PASS" if passed else "BLOCKED",
                    "inline": False
                },
                {
                    "name": "Bid",
                    "value": number(liquidity.get("bid")),
                    "inline": True
                },
                {
                    "name": "Ask",
                    "value": number(liquidity.get("ask")),
                    "inline": True
                },
                {
                    "name": "Spread",
                    "value": number(
                        liquidity.get("spread"), 3
                    ) + "%",
                    "inline": True
                },
                {
                    "name": "Quote Age",
                    "value": number(
                        liquidity.get("quote_age"), 1
                    ) + " seconds",
                    "inline": True
                },
                {
                    "name": "Liquidity Issues",
                    "value": reasons,
                    "inline": False
                }
            ],
            "timestamp": latest["time"].isoformat(),
            "footer": {
                "text": "Trading Echo V4 | Research Only"
            }
        }]
    }

    try:
        response = requests.post(
            WEBHOOK,
            json=payload,
            timeout=15
        )

        if response.status_code in (200, 204):
            print(f"Alert sent: {symbol} | {tier}")
            return True

        print(f"Discord error: {response.status_code}")

    except requests.RequestException:
        print("Discord connection failed.")

    return False
