
from pathlib import Path
from alert_context import pattern_label
from discord_delivery import Signal, asset_class, dispatch
from dotenv import load_dotenv

load_dotenv(dotenv_path=Path.cwd() / ".env")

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

    stage = pattern_label(latest.get("setup", "REVERSAL"))
    context = latest.get("alert_context")
    title = f"{symbol} | {direction} | {score}/4"
    if stage:
        title = f"{stage} | {title}"

    payload = {
        "username": "Trading Echo",
        "allowed_mentions": {"parse": []},
        "embeds": [{
            "title": title,
            "description": (
                f"**{tier}**\n"
                f"5-minute {latest.get('setup', 'REVERSAL').lower()}.\n"
                "Research watch alert only."
            ),
            "color": color,
            "fields": [
                {
                    "name": "Candidate ETF",
                    "value": etf or "Unmapped",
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
                "text": "Trading Echo | Research Only"
            }
        }]
    }

    if context:
        payload["embeds"][0]["fields"].insert(0, {
            "name": "Market context", "value": context, "inline": False,
        })

    setup = tuple(part.strip().lower() for part in latest.get("setup", "REVERSAL").split("+"))
    signal = Signal("intraday", (*setup, direction.lower()), asset_class(symbol),
                    score if latest.get("score") is not None else None)
    sent = dispatch(f"intraday:{symbol}:{latest['time'].isoformat()}",
                    [(signal, payload)], lambda items: items[0])
    if sent:
        print(f"Alert sent: {symbol} | {tier}")
    return sent
