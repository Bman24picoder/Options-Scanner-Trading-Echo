
import pandas as pd
import numpy as np


def calculate_indicators(candles, atr_length=10, multiplier=3):

    df = pd.DataFrame(candles)

    # Convert Webull data into numeric values
    for col in ["open", "high", "low", "close", "volume"]:
        df[col] = pd.to_numeric(df[col])

    df["time"] = pd.to_datetime(df["time"], utc=True)

    # Webull returns newest candles first
    df = df.sort_values("time")
    df = df.drop_duplicates("time")
    df = df.reset_index(drop=True)

    # True Range
    previous_close = df["close"].shift(1)

    tr = pd.concat([
        df["high"] - df["low"],
        (df["high"] - previous_close).abs(),
        (df["low"] - previous_close).abs()
    ], axis=1).max(axis=1)

    # Wilder ATR
    atr = pd.Series(np.nan, index=df.index)

    if len(df) < atr_length + 1:
        raise ValueError("Not enough historical candles")

    atr.iloc[atr_length - 1] = tr.iloc[:atr_length].mean()

    for i in range(atr_length, len(df)):
        atr.iloc[i] = (
            atr.iloc[i - 1] * (atr_length - 1)
            + tr.iloc[i]
        ) / atr_length

    df["atr"] = atr

    # Supertrend bands
    midpoint = (df["high"] + df["low"]) / 2

    upper = (midpoint + multiplier * atr).to_numpy().copy()
    lower = (midpoint - multiplier * atr).to_numpy().copy()

    close = df["close"].to_numpy()

    trend = np.zeros(len(df), dtype=int)
    supertrend = np.full(len(df), np.nan)

    start = atr_length - 1
    trend[start] = -1
    supertrend[start] = upper[start]

    for i in range(start + 1, len(df)):

        if not (
            upper[i] < upper[i - 1]
            or close[i - 1] > upper[i - 1]
        ):
            upper[i] = upper[i - 1]

        if not (
            lower[i] > lower[i - 1]
            or close[i - 1] < lower[i - 1]
        ):
            lower[i] = lower[i - 1]

        if trend[i - 1] == -1:
            trend[i] = 1 if close[i] > upper[i] else -1
        else:
            trend[i] = -1 if close[i] < lower[i] else 1

        supertrend[i] = (
            lower[i] if trend[i] == 1 else upper[i]
        )

    df["supertrend"] = supertrend
    df["trend"] = trend

    # Moving averages
    df["ema9"] = df["close"].ewm(
        span=9, adjust=False
    ).mean()

    df["ema21"] = df["close"].ewm(
        span=21, adjust=False
    ).mean()

    # Session VWAP approximation
    session = df["time"].dt.tz_convert(
        "America/New_York"
    ).dt.date

    typical_price = (
        df["high"] + df["low"] + df["close"]
    ) / 3

    cumulative_pv = (
        typical_price * df["volume"]
    ).groupby(session).cumsum()

    cumulative_volume = (
        df["volume"].groupby(session).cumsum()
    )

    df["vwap"] = cumulative_pv / cumulative_volume

    # Relative volume against previous 20 candles
    df["rvol"] = df["volume"] / (
        df["volume"].shift(1).rolling(20).mean()
    )

    return df
