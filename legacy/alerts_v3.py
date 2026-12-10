
import os
import requests
from dotenv import load_dotenv

load_dotenv()

WEBHOOK = os.getenv("DISCORD_WEBHOOK_URL")


def send_alert(symbol, latest, etf):

    bullish = latest["trend"] == 1
    direction = "BULLISH" if bullish else "BEARISH"

    score = int(latest.get("score", 0))
    quality = latest.get("quality", "UNCONFIRMED")
    session = latest.get("session", "UNKNOWN")

    if score == 4:
        color = 5763719 if bullish else 15548997
        tier = "FULL ALIGNMENT"
    elif score == 3:
        color = 16753920
        tier = "STRONG WATCH"
    elif score == 2:
        color = 3447003
        tier = "DEVELOPING WATCH"
    else:
        color = 9807270
        tier = "WEAK REVERSAL"

    def check(value):
        return "YES" if value else "NO"

    rvol = latest.get("rvol")

    rvol_text = (
        f"{rvol:.2f}x"
        if rvol is not None
        else "Unavailable"
    )

    payload = {
        "username": "Trading Echo",
        "embeds": [{
            "title": (
                f"{symbol} | {direction} | "
                f"{score}/4"
            ),
            "description": (
                f"**{tier}**\n"
                "Fresh 5-minute Supertrend reversal.\n"
                "Unconfirmed watch alert."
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
                    "value": rvol_text,
                    "inline": True
                },
                {
                    "name": "Confirmation Checklist",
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
                    "value": "Not yet verified",
                    "inline": False
                }
            ],
            "timestamp": latest["time"].isoformat(),
            "footer": {
                "text": "Trading Echo V3 | Watch Alert"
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
            print(f"Alert sent: {symbol} | {score}/4")
            return True

        print(f"Discord error: {response.status_code}")

    except requests.RequestException:
        print("Discord connection failed.")

    return False
