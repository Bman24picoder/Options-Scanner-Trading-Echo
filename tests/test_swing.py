import unittest
from swing import evaluate, daily_rows

class SwingTest(unittest.TestCase):
    def test_directions_and_volume_filter(self):
        spy = {str(i):dict(close=100,high=101,low=99,volume=100) for i in range(21)}
        for close, direction in [(105,"BULLISH"),(95,"BEARISH")]:
            stock = {**spy,"20":dict(close=close,high=close+1,low=close-1,volume=200)}
            self.assertEqual(evaluate(stock,spy)[0],direction)
            stock["20"]["volume"]=50
            self.assertIsNone(evaluate(stock,spy))

    def test_future_bar_excluded(self):
        self.assertFalse(daily_rows([dict(time="2026-12-10",open=5,high=6,low=4,close=5,volume=4)],"2026-12-09"))

    def test_early_watch_first_cross_and_restart_deduplication(self):
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from pathlib import Path
        import pandas as pd
        import swing
        start = pd.Timestamp("2025-06-04 09:30", tz=swing.NY)
        frame = pd.DataFrame({"time":[start,start+pd.Timedelta(minutes=5)], "close":[100,102]})
        with TemporaryDirectory() as folder, patch.object(swing,"DB",Path(folder)/"test.db"), patch.object(
            swing,"_level_day",start.date()), patch.object(swing,"_levels",{"ABC":(101,99)}), patch.dict(
            "os.environ",{"DISCORD_WEBHOOK_URL":"test"}), patch.object(swing.requests,"post") as post:
            for _ in range(2):
                swing.early_batch(None, {"ABC":frame},start+pd.Timedelta(minutes=10))
            self.assertEqual(post.call_count,1)
            self.assertIn("+0.99%",post.call_args.kwargs["json"]["content"])
            frame.loc[1,"close"] = 98
            swing.early_batch(None, {"ABC":frame},start+pd.Timedelta(minutes=10))
            self.assertIn("BEARISH",post.call_args.kwargs["json"]["content"])
