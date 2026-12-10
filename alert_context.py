"""Advisory context for intraday Discord alerts."""
from datetime import timedelta
from math import floor
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")
TECH_SYMBOLS = frozenset("AAPL AMD AMZN AVGO GOOGL GOOG META MSFT MU NVDA PLTR SNDK TSLA".split())


def close_context(now):
    local = now.astimezone(NY)
    close = local.replace(hour=16, minute=0, second=0, microsecond=0)
    minutes = floor((close - local).total_seconds() / 60)
    if minutes < 0:
        return ""
    text = f"{minutes} min to standard regular close"
    return text + (" · A 60-min hold would run past that close." if minutes < 60 else ".")


def benchmark_context(frame, candle_time, direction):
    """Compare with QQQ using only bars completed by the signal candle."""
    if frame is None or frame.empty:
        return "QQQ context unavailable."
    aligned = frame[frame.time <= candle_time]
    if aligned.empty or aligned.iloc[-1].time != candle_time:
        return "QQQ context unavailable for this candle."
    bar = aligned.iloc[-1]
    prior = aligned.iloc[-2] if len(aligned) >= 2 else bar
    recent = aligned.iloc[:-2].tail(20)
    if len(recent) == 20 and prior.time == candle_time - timedelta(minutes=5):
        support, resistance = recent.low.min(), recent.high.max()
        if direction < 0 and prior.close < support <= bar.close:
            return "QQQ reclaimed recent support · bearish caution."
        if direction > 0 and prior.close > resistance >= bar.close:
            return "QQQ fell back below recent resistance · bullish caution."
    if bar.trend == -direction:
        return "QQQ 5-min trend conflicts · broader-market caution."
    if bar.trend == direction:
        return "QQQ 5-min trend agrees."
    return "QQQ trend unavailable."


def pattern_label(setup):
    parts = setup.split(" + ")
    if "RETEST" in parts:
        return "RETEST HELD"
    if "BREAKOUT" in parts:
        return "EARLY WATCH · RETEST PENDING"
    return None
