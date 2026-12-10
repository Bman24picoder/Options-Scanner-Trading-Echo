"""Scanner heartbeat and cross-platform subprocess watchdog."""
import json
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

FILE = Path("heartbeat.json")


def heartbeat(session):
    temporary = FILE.with_suffix(".tmp")
    temporary.write_text(json.dumps({
        "session": session,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }), encoding="utf-8")
    temporary.replace(FILE)


def supervise():
    delay = 5
    while True:
        started = time.time()
        process = subprocess.Popen([sys.executable, "-u", "live_scanner.py"])
        try:
            while process.poll() is None:
                time.sleep(5)
                try:
                    updated = max(started, FILE.stat().st_mtime)
                except FileNotFoundError:
                    updated = started
                if time.time() - updated > 300:
                    print("Scanner heartbeat expired.", flush=True)
                    break
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
        delay = 5 if time.time() - started > 600 else min(delay * 2, 120)
        print(f"Restarting scanner in {delay}s.", flush=True)
        time.sleep(delay)


if __name__ == "__main__":
    try:
        supervise()
    except KeyboardInterrupt:
        pass
