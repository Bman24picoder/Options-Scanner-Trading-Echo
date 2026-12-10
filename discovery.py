"""Market-wide ranked candidates and an explicitly sourced leveraged ETF catalog."""
import csv
import math
import re
import time
from pathlib import Path

import requests

from scanner_settings import ticker

DIRECTORY_URL = "https://www.nasdaqtrader.com/dynamic/SymDir/"
DIRECTORY_FILES = {"nasdaqlisted.txt": "Symbol", "otherlisted.txt": "ACT Symbol"}
LEVERAGED_NAME = re.compile(r"\b(?:[1-5](?:\.\d+)?x|ultrapro|ultrashort|leveraged|inverse)\b", re.I)


def load_catalog(path):
    pairs = {}
    if not path:
        return pairs
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            symbol, fund = ticker(row["underlying"]), ticker(row["etf"])
            leverage = float(row["leverage"])
            if (not math.isfinite(leverage) or (leverage <= 1 and leverage > -1)
                    or not row["source"].startswith("https://") or symbol == fund):
                raise ValueError("ETF catalog contains invalid exposure or source")
            pair = pairs.setdefault(symbol, {})
            key = "long" if leverage > 1 else "inverse"
            if key in pair:
                raise ValueError("ETF catalog has multiple funds for an underlying and direction")
            pair[key] = fund
    return pairs


def parse_directory(content, symbol_column):
    reader = csv.DictReader(content.splitlines(), delimiter="|")
    required = {symbol_column, "Security Name", "ETF", "Test Issue"}
    if not required.issubset(reader.fieldnames or ()):
        raise ValueError("Unexpected exchange symbol directory format")
    symbols = set()
    for row in reader:
        if (row["ETF"] == "Y" and row["Test Issue"] == "N"
                and LEVERAGED_NAME.search(row["Security Name"] or "")):
            try:
                symbols.add(ticker(row[symbol_column]))
            except ValueError:
                continue
    return symbols


class Discovery:
    def __init__(self):
        self.next_refresh = 0
        self.next_directory_refresh = 0
        self.rank = ()
        self.directory = ()
        self.directory_cursor = 0
        self.leveraged_candidates = ()

    def _refresh_directory(self, now):
        if now < self.next_directory_refresh:
            return
        candidates = set()
        self.next_directory_refresh = now + 300
        try:
            for file, column in DIRECTORY_FILES.items():
                response = requests.get(DIRECTORY_URL + file, timeout=8)
                response.raise_for_status()
                candidates.update(parse_directory(response.text, column))
            if candidates:
                self.directory = tuple(sorted(candidates))
                self.next_directory_refresh = now + 86400
        except (requests.RequestException, ValueError) as error:
            print(f"ETF directory refresh failed: {type(error).__name__}")

    def refresh(self, data):
        now = time.monotonic()
        if now < self.next_refresh:
            return tuple(dict.fromkeys(self.rank + self.leveraged_candidates))
        self.next_refresh = now + 300
        self._refresh_directory(now)
        self._refresh_rank(data)
        if self.directory:
            end = self.directory_cursor + min(10, len(self.directory))
            rotated = self.directory * 2
            self.leveraged_candidates = rotated[self.directory_cursor:end]
            self.directory_cursor = end % len(self.directory)
        return tuple(dict.fromkeys(self.rank + self.leveraged_candidates))

    def _refresh_rank(self, data):
        try:
            response = data.screener.list_most_active(
                "US_STOCK", rank_type="TURNOVER", sort_by="TURNOVER")
            if response.status_code != 200:
                raise RuntimeError(f"HTTP {response.status_code}")
            rows = response.json()
            if isinstance(rows, dict):
                rows = rows.get("result")
            if not isinstance(rows, list):
                raise ValueError("Unexpected screener shape")
            ranked = []
            leveraged = []
            for row in rows:
                try:
                    symbol = ticker(row["symbol"])
                except (TypeError, KeyError, ValueError, AttributeError):
                    continue
                if LEVERAGED_NAME.search(str(row.get("name", ""))) and symbol not in leveraged:
                    leveraged.append(symbol)
                if symbol not in ranked:
                    ranked.append(symbol)
            self.rank = tuple(ranked[:25])
            self.leveraged_candidates = tuple(leveraged[:10])
        except Exception as error:
            print(f"Discovery refresh failed: {type(error).__name__}")
