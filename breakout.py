"""Breakouts use the preceding range and retests keep the original level."""
import math
import pandas as pd


def breakout_event(bars, lookback=20, retest_bars=6, tolerance=0.001):
    if len(bars) < lookback + 1:
        return None
    recent = bars.iloc[-(lookback + retest_bars + 1):]
    ceiling = recent.high.shift().rolling(lookback).max()
    floor = recent.low.shift().rolling(lookback).min()
    pending = None
    event = None
    for index in range(lookback, len(recent)):
        event = None
        bar = recent.iloc[index]
        previous = recent.iloc[index - 1]
        if (bar.time - previous.time != pd.Timedelta(minutes=5)
                or not math.isfinite(bar.close)):
            pending = None
            continue
        if pending:
            origin, side, level = pending
            if index - origin > retest_bars or side * (bar.close - level) <= 0:
                pending = None
            elif (bar.low <= level * (1 + tolerance) if side == 1
                  else bar.high >= level * (1 - tolerance)):
                event = ("RETEST", side, float(level))
                pending = None
                continue

        upper, lower = ceiling.iloc[index], floor.iloc[index]
        if previous.close <= upper < bar.close:
            pending = (index, 1, upper)
        elif previous.close >= lower > bar.close:
            pending = (index, -1, lower)
        else:
            continue
        event = ("BREAKOUT", pending[1], float(pending[2]))
    return event
