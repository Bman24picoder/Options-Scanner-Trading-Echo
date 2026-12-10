"""Route Discord payloads without retaining or logging webhook secrets."""
import hashlib
import json
import math
import os
import re
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from threading import Lock

import requests
from dotenv import load_dotenv

DB = "discord_delivery.db"
ATTEMPTS = 3
rate_limits = {}
rate_lock = Lock()


@dataclass(frozen=True)
class Signal:
    strategy: str
    types: tuple[str, ...]
    asset_class: str
    score: int | None = None


def setting(name, expected):
    try:
        value = json.loads(os.getenv(name) or ("[]" if expected is list else "{}"))
        if isinstance(value, expected):
            return value
    except ValueError:
        pass
    raise ValueError(f"Invalid JSON configuration in {name}.")


def destinations():
    entries = setting("DISCORD_WEBHOOKS", dict)
    if os.getenv("DISCORD_WEBHOOK_URL"):
        entries.setdefault("default", os.environ["DISCORD_WEBHOOK_URL"])
    return entries


def routed():
    return bool(os.getenv("DISCORD_WEBHOOKS") or os.getenv("DISCORD_ALERT_ROUTES"))


def asset_class(symbol):
    overrides = setting("DISCORD_ASSET_CLASSES", dict)
    value = overrides.get(symbol, "etf" if symbol in {"SPY", "QQQ", "DIA", "IWM"} else "stock")
    return value if value in {"stock", "etf", "unknown"} else "unknown"


def matches(rule, signal):
    return (
        (not rule.get("strategy") or rule["strategy"] == signal.strategy)
        and (not rule.get("signal_type") or rule["signal_type"] in signal.types)
        and (not rule.get("asset_class") or rule["asset_class"] == signal.asset_class)
        and ("min_score" not in rule or signal.score is not None and signal.score >= rule["min_score"])
    )


def validate_rules(rules):
    for rule in rules:
        if (not isinstance(rule, dict)
                or not set(rule) <= {"channels", "strategy", "signal_type", "asset_class", "min_score"}
                or not isinstance(rule.get("channels"), list)
                or not all(isinstance(name, str) for name in rule["channels"])
                or any(key in rule and not isinstance(rule[key], str)
                       for key in ("strategy", "signal_type", "asset_class"))
                or ("min_score" in rule and (type(rule["min_score"]) is not int
                                             or not 0 <= rule["min_score"] <= 4))):
            raise ValueError("Invalid rule in DISCORD_ALERT_ROUTES.")


def endpoint(url):
    if isinstance(url, str):
        parsed = urlsplit(url)
        match = re.fullmatch(r"/api/(?:v\d+/)?webhooks/(\d+)/[\w-]+/?", parsed.path, re.ASCII)
        if parsed.scheme == "https" and parsed.netloc in {"discord.com", "discordapp.com"} and match:
            thread = parse_qs(parsed.query).get("thread_id", [""])[0]
            return hashlib.sha256(f"{match[1]}:{thread}".encode()).hexdigest()


def retry_after(response):
    try:
        delay = float(response.headers.get("Retry-After") or response.json()["retry_after"])
        if math.isfinite(delay):
            return max(0, delay)
    except (KeyError, TypeError, ValueError):
        pass
    return 1


def transmit(url, payload, name):
    identity = endpoint(url)
    for attempt in range(1, ATTEMPTS + 1):
        with rate_lock:
            remaining = max(rate_limits.get(identity, 0), rate_limits.get("global", 0)) - time.monotonic()
        if remaining > 30:
            print(f"Discord delivery [{name}]: deferred by rate limit")
            return False
        if remaining > 0:
            time.sleep(remaining)
        delay = 2 ** (attempt - 1)
        try:
            response = requests.post(url, json=payload, timeout=(3, 8), allow_redirects=False)
            status = response.status_code
        except requests.RequestException:
            status = "network_error"
        print(f"Discord delivery [{name}] attempt {attempt}: {status}")
        if status in (200, 204):
            return True
        if isinstance(status, int):
            if status == 429:
                delay = retry_after(response)
                with rate_lock:
                    scope = "global" if response.headers.get("X-RateLimit-Global") == "true" else identity
                    rate_limits[scope] = time.monotonic() + delay
            elif status != 408 and status < 500:
                return False
        if attempt < ATTEMPTS and delay <= 30:
            if status != 429:
                time.sleep(delay)
        else:
            break
    return False


def deliver(event, name, url, payload, *, test=False):
    label = name if re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,31}", name) else "(invalid channel name)"
    try:
        identity = endpoint(url)
        if not identity:
            print(f"Discord delivery [{label}]: invalid webhook URL")
            return False
        if test:
            return transmit(url, payload, label)
        with closing(sqlite3.connect(DB, timeout=5)) as conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS deliveries(
                event TEXT, destination TEXT, status TEXT, updated REAL,
                PRIMARY KEY(event,destination))""")
            with conn:
                claimed = conn.execute("""INSERT INTO deliveries VALUES (?,?,'sending',?)
                    ON CONFLICT(event,destination) DO UPDATE SET status='sending', updated=excluded.updated
                    WHERE deliveries.status='failed' OR
                          (deliveries.status='sending' AND deliveries.updated < excluded.updated - 300)""",
                    (event, identity, time.time())).rowcount
            if not claimed:
                return conn.execute("SELECT status FROM deliveries WHERE event=? AND destination=?",
                                    (event, identity)).fetchone()[0] == "sent"
            sent = transmit(url, payload, label)
            with conn:
                conn.execute("UPDATE deliveries SET status=?,updated=? WHERE event=? AND destination=?",
                             ("sent" if sent else "failed", time.time(), event, identity))
            return sent
    except (ValueError, sqlite3.Error):
        print(f"Discord delivery [{label}]: invalid destination or delivery database error")
        return False


def dispatch(event, items, render):
    """Filter rows per destination and build a payload in its original format."""
    try:
        urls = destinations()
        rules = setting("DISCORD_ALERT_ROUTES", list)
        validate_rules(rules)
    except ValueError as error:
        print(error)
        return False
    channel_items = {}
    warned_missing = False
    for signal, item in items:
        names = ({name for rule in rules if matches(rule, signal) for name in rule["channels"]}
                 if rules else urls.keys())
        for name in sorted(names):
            if name not in urls:
                if not warned_missing:
                    print("Discord routing references an unconfigured channel.")
                    warned_missing = True
                continue
            try:
                identity = endpoint(urls[name]) or name
            except ValueError:
                identity = name
            if identity not in channel_items:
                channel_items[identity] = (name, [])
            selected = channel_items[identity][1]
            if item not in selected:
                selected.append(item)
    if not channel_items:
        return False
    with ThreadPoolExecutor(max_workers=min(8, len(channel_items))) as pool:
        jobs = [pool.submit(deliver, event, name, urls[name], render(selected))
                for name, selected in channel_items.values()]
        return all([job.result() for job in jobs])


def main():
    import argparse
    parser = argparse.ArgumentParser(description="Send one test message per configured Discord webhook.")
    parser.add_argument("command", choices=["test"])
    args = parser.parse_args()
    load_dotenv(Path.cwd() / ".env")
    try:
        urls = destinations()
    except ValueError as error:
        parser.exit(1, f"{error}\n")
    if not urls:
        parser.exit(1, "No Discord webhooks configured.\n")
    payload = {"content": "Trading Echo webhook test", "allowed_mentions": {"parse": []}}
    with ThreadPoolExecutor(max_workers=min(8, len(urls))) as pool:
        jobs = [pool.submit(deliver, None, name, url, payload, test=True) for name, url in urls.items()]
        passed = sum(job.result() for job in jobs)
    print(f"Webhook tests passed: {passed}/{len(urls)}")
    return int(passed != len(urls))


if __name__ == "__main__":
    raise SystemExit(main())
