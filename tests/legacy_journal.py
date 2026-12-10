from contextlib import closing

import sqlite3
import pandas as pd
import tempfile
from pathlib import Path

import signal_journal as journal

with tempfile.TemporaryDirectory() as folder:

    journal.DB_FILE = str(
        Path(folder) / "test_journal.db"
    )

    journal.initialize_journal()

    latest = {
        "time": pd.Timestamp.now(tz="UTC"),
        "trend": 1,
        "close": 130.00,
        "supertrend": 129.00,
        "vwap": 129.50,
        "rvol": 2.1,
        "session": "REGULAR",
        "score": 4,
        "trend15": True,
        "vwap_confirmed": True,
        "ema_confirmed": True,
        "volume_confirmed": True,
        "tier": "FULL ALIGNMENT",
        "liquidity": {
            "passed": True,
            "bid": 10.20,
            "ask": 10.21,
            "spread": 0.098,
            "bid_size": 100,
            "ask_size": 100,
            "quote_age": 2,
            "reasons": []
        }
    }

    first = journal.record_signal(
        "NVDA", latest, "NVDL"
    )

    duplicate = journal.record_signal(
        "NVDA", latest, "NVDL"
    )

    with closing(sqlite3.connect(journal.DB_FILE)) as conn:

        count = conn.execute(
            "SELECT COUNT(*) FROM signals"
        ).fetchone()[0]

    conn.close()

    print("\nJOURNAL TEST RESULTS")
    print("=" * 50)

    print("Signal recording:", "PASS" if first else "FAIL")

    print(
        "Duplicate protection:",
        "PASS" if not duplicate else "FAIL"
    )

    print("Recorded signals:", count)

    assert first
    assert not duplicate
    assert count == 1

    print("\nALL TESTS PASSED")

print("Temporary test database removed.")
print("Live signal journal untouched.")

