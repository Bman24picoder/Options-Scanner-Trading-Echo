
import pandas as pd
from indicators import calculate_indicators

MIN_RVOL = 1.5


def calculate_session_vwap(df):

    df = df.copy()

    local = pd.to_datetime(
        df["time"], utc=True
    ).dt.tz_convert("America/New_York")

    minutes = local.dt.hour * 60 + local.dt.minute

    df["session"] = "UNKNOWN"

    df.loc[
        (minutes >= 240) & (minutes < 570),
        "session"
    ] = "PRE"

    df.loc[
        (minutes >= 570) & (minutes < 960),
        "session"
    ] = "RTH"

    df.loc[
        (minutes >= 960) & (minutes < 1200),
        "session"
    ] = "ATH"

    overnight = (minutes >= 1200) | (minutes < 240)
    df.loc[overnight, "session"] = "OVERNIGHT"
    dates = local.dt.tz_localize(None).dt.normalize()
    dates = dates - pd.to_timedelta((minutes < 240).astype(int), unit="D")
    df["session_date"] = dates.dt.strftime("%Y-%m-%d")

    typical_price = (
        df["high"] + df["low"] + df["close"]
    ) / 3

    df["price_volume"] = typical_price * df["volume"]

    groups = df.groupby(
        ["session_date", "session"]
    )

    cumulative_pv = groups["price_volume"].cumsum()
    cumulative_volume = groups["volume"].cumsum()

    df["session_vwap"] = (
        cumulative_pv /
        cumulative_volume.replace(0, float("nan"))
    )

    return df


def evaluate_setup(df5, df15, adjusted_rvol):

    df5 = calculate_session_vwap(df5)

    latest = df5.iloc[-1]
    previous = df5.iloc[-2]

    # Prevent higher-timeframe lookahead

    cutoff = latest["time"] + pd.Timedelta(minutes=5)

    completed15 = df15[
        df15["time"] + pd.Timedelta(minutes=15)
        <= cutoff
    ]

    if len(completed15) < 30:
        return None

    higher = completed15.iloc[-1]

    higher_age = cutoff - (
        higher["time"] + pd.Timedelta(minutes=15)
    )

    if higher_age >= pd.Timedelta(minutes=15):
        return None

    if latest["trend"] not in (-1, 1):
        return None

    if higher["trend"] not in (-1, 1):
        return None

    if pd.isna(latest["session_vwap"]):
        return None

    bullish = latest["trend"] == 1

    reversal = (
        latest["trend"] != previous["trend"]
    )

    trend_confirmed = (
        latest["trend"] == higher["trend"]
    )

    vwap_confirmed = (
        latest["close"] > latest["session_vwap"]
        if bullish else
        latest["close"] < latest["session_vwap"]
    )

    ema_confirmed = (
        latest["ema9"] > latest["ema21"]
        if bullish else
        latest["ema9"] < latest["ema21"]
    )

    volume_confirmed = (
        adjusted_rvol is not None
        and adjusted_rvol >= MIN_RVOL
    )

    score = sum([
        bool(trend_confirmed),
        bool(vwap_confirmed),
        bool(ema_confirmed),
        bool(volume_confirmed)
    ])

    if score == 4:
        quality = "FULL ALIGNMENT"
    elif score == 3:
        quality = "STRONG CANDIDATE"
    elif score == 2:
        quality = "DEVELOPING"
    else:
        quality = "WEAK"

    return {
        "direction": "BULLISH" if bullish else "BEARISH",
        "reversal": bool(reversal),
        "trend15": bool(trend_confirmed),
        "vwap": bool(vwap_confirmed),
        "ema": bool(ema_confirmed),
        "volume": bool(volume_confirmed),
        "session_vwap": float(latest["session_vwap"]),
        "score": score,
        "quality": quality
    }
