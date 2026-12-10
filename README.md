# Trading Echo

Python 3.13 research scanner for Webull market data, Discord alerts, forward performance, replay and simulated execution. Automatic real-money trading is disabled. The scanner uses Webull's data client and has no order-routing code.

## Windows desktop app

See [DESKTOP.md](DESKTOP.md) for the double-click launcher, Discord scan commands and standalone executable build.

## Setup

From this directory on Windows, create an environment and install the dependencies.

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

On Linux use `python3.13 -m venv .venv`, `.venv/bin/python` and `cp .env.example .env`. The commands below use `python` for the activated environment. Run them from the project directory so processes can share their SQLite state. If upgrading, copy the existing `signal_journal.db`, `market_history.db` and `alert_history.json` into the project directory while the old scanner is stopped. Startup adds the new database columns in place.

Set Webull and optional Discord credentials locally in `.env`. Use `python api_probe.py` during market hours for read-only checks against your account. The probe reports response status, counts and liquidity failures. Use `python build_history.py` when you want to seed the same-slot RVOL database, or let the scanner populate it. Start with `python live_scanner.py`. Original exploratory scripts are under `legacy/`; if needed, invoke them with the project root on `PYTHONPATH`. Some original smoke scripts send actual Discord notifications.

## Scanner behavior

- The scanner keeps the existing 5-minute Supertrend reversal and 15-minute confirmation, session VWAP, EMA and RVOL score. Breakouts use the preceding 20 completed candles in the same session. An optional retest must touch within 0.1% of the original level and close back beyond it within six bars. Patterns must agree with the current Supertrend direction to alert. A coincident reversal and pattern share one journal record.
- Forward returns sample 5, 15, 30 and 60 minutes after detection within a 90-second window. A sample needs a matching session, a quote timestamp at or after the target, both displayed sides and prices, and an acceptable spread. Legacy gross returns are retained. New samples record ask-to-bid gross and net returns, using 2 bps of slippage and 1 bp of fees per side by default. Results for blocked, missed and changed sessions are visible separately.
- Set `TRADING_ECHO_DISCOVERY=1` to refresh the U.S. turnover ranking every five minutes and scan up to 25 ranked names plus a rotating batch of up to 10 potential leveraged ETFs. The ETF universe refreshes daily from the Nasdaq Trader directories for Nasdaq and other U.S. exchanges, using the ETF flag and keywords in fund names. Market ranking depends on Webull screener entitlement. Product names identify research candidates only. To pair newly discovered stocks with leveraged ETFs, set `TRADING_ECHO_ETF_CATALOG` to a CSV with columns `underlying,etf,leverage,source`. Use issuer documentation for the dated exposure and its direction. Each stock can have one positive multiple above 1 and one inverse multiple of −1 or lower. Unmapped setups are research alerts and have no simulated ETF fill. Your original watchlist and Discord overrides take priority.
- For the optional Discord management bot, invite your own application with the `bot` and `applications.commands` scopes. Set `DISCORD_BOT_TOKEN`, `DISCORD_GUILD_ID` and optionally `DISCORD_ADMIN_ROLE_ID`, then run `python discord_bot.py`. Users with Manage Server or the configured role can use `/watchlist` and `/scanner`. Pausing stops new scans and leaves forward sampling and management of simulated positions active. The existing webhook is configured independently.
- Set `TRADING_ECHO_PAPER=1` to enable the local cash ledger. It starts with $10,000 and opens up to 10 whole shares per signal with a new, qualifying quote within 90 seconds. The simulator caps size by available cash and displayed ask size, then seeks a qualifying bid with enough size 15 minutes later. An open position can carry until an executable quote arrives. The simulator assumes displayed size is executable and uses fixed costs. It does not model queue priority, market impact, settlement, corporate actions, or quote-by-quote liquidity beyond snapshots.
- Overnight is opt-in. Configure `TRADING_ECHO_OVERNIGHT_BARS`, `TRADING_ECHO_OVERNIGHT_QUOTES` and `TRADING_ECHO_OVERNIGHT_PROBE` only when you have provider-confirmed session values and a known eligible symbol. During an overnight window, the scanner requires current, tagged 5- and 15-minute bars and a fresh matching quote before using the session. The session clock is a New York weekday schedule. The scanner also checks fresh provider timestamps and status. It does not include a broker-specific holiday or early-close calendar.

## Dashboard and replay

Run `python dashboard.py` and visit `http://127.0.0.1:3000/`. The dashboard reads the signal journal and, if present, `backtest.json`. Use `--journal`, `--backtest` and `--port` to select other files or ports.

```text
python backtest.py --bars bars.csv --quotes quotes.csv --pair NVDA NVDL NVD
```

The bars CSV needs `symbol,time,open,high,low,close,volume,session`. Use 5-minute opening timestamps with a UTC offset and Webull session labels `PRE`, `RTH`, or `ATH`. The quotes CSV needs `symbol,time,bid,ask,bid_size,ask_size,list_status,trade_status`. Include `observed_at` when capture time is available so replay can reject stale observations. Use the appropriate historical pairing for the test period. The replay never substitutes OHLC prices for bid or ask. It uses completed bars and the first eligible post-signal quote, with a configurable hold and cost assumptions. Keep delisted assets and historical universe membership in the input when evaluating broader strategy performance. Replay reports one-share per-trade returns and unavailable fills.

## Continuous operation

Run `python health.py` to supervise the scanner. It restarts crashed or stalled workers and persists data in the project directory.

- On Windows, `deploy/install-windows.ps1` registers the scanner watchdog at sign-in under the current account. Start the task once from Task Scheduler or wait for the next sign-in. Keep the machine powered and awake. Run the bot separately if you need management commands.
- On a Linux host, place the project under `~/TradingEcho` and put the service files from `deploy/` in `~/.config/systemd/user/`. Run `systemctl --user daemon-reload` and `systemctl --user enable --now trading-echo.service`. Enable the optional `trading-echo-discord.service` for the bot. A host that permits lingering can keep user services running after logout. Existing hardware can host this stack without a paid service.

The CI workflow checks Linux and Windows with Python 3.13 when installed in GitHub. The included tests use synthetic data and mocks. The archive contains no historical quote data or live entitlement fixtures. See [DEVELOPMENT.md](DEVELOPMENT.md) for audit findings and milestone verification.

## Discord alert routing

Put webhook URLs in your local `.env` and restart the scanner. Keep that file private.
`DISCORD_WEBHOOK_URL` continues to supply the `default` destination.
`DISCORD_WEBHOOKS` adds named destinations using a JSON object. Set
`DISCORD_ALERT_ROUTES` to a JSON array of rules. Each rule requires a
`channels` array. The optional filters in a rule must all match. The scanner
combines destinations from every matching rule. With an empty rule list, all
alerts go to every configured destination. With rules configured, unmatched
alerts are skipped. A rule containing only `channels` matches all alerts.

| Filter | Values |
|---|---|
| `strategy` | `intraday`, `swing` |
| `signal_type` | `bullish`, `bearish`, `reversal`, `breakout`, `retest`, `early`, `confirmed` |
| `asset_class` | `stock`, `etf`, `unknown` for the signal ticker |
| `min_score` | Intraday confirmation score from 0 to 4. Alerts without a score skip this rule. |

SPY, QQQ, DIA and IWM are classified as ETFs. Other symbols default to stocks.
Use `DISCORD_ASSET_CLASSES` to specify classifications for other symbols.
Confirmed swing digests keep their existing format and show up to five setups
that match the destination's rules. See the sample configuration in `.env.example`.

Run `python discord_delivery.py test` from the Trading Echo folder to send
one test message to each configured webhook and see a pass count. This bypasses
routing rules and returns a nonzero exit code if any destination fails.

The scanner logs each attempt by destination name and status. It stores successful
deliveries in `discord_delivery.db` so reprocessing an alert skips webhooks
that already accepted it. It retries transient network and server errors up to
three attempts per dispatch and observes Discord's retry delay for HTTP 429.
Delays above 30 seconds defer delivery until the alert is evaluated again.
Alerts which age out before reevaluation may require a new signal. A timeout
after Discord accepted a request can result in a duplicate because the server's
acceptance is ambiguous.

### Intraday breakout context

Discord labels an initial intraday breakout **EARLY WATCH · RETEST PENDING**.
A later qualifying retest carries **RETEST HELD**. These labels describe the
intraday setup. The separate swing early watch refers to the prior 20 daily
sessions. During regular hours, the alert shows minutes remaining to a standard
4 p.m. Eastern close and flags when a 60-minute window extends beyond it.
The time display uses the standard session and does not account for early closes.

For the built-in tech ticker list, alerts also show whether QQQ's completed
five-minute trend agrees or conflicts. A QQQ reclaim of support or failure
at resistance gets an explicit caution. These fields are informational and
do not suppress alerts or change execution behavior.
