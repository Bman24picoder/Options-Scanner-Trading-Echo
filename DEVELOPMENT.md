# Audit and development plan

The archive contains 25 Python files, with no database, environment file, dependency manifest, automated test configuration, deployment configuration, or API response fixtures. Its active pipeline requests Webull 5- and 15-minute bars, calculates Supertrend, EMA, session VWAP and historical same-slot relative volume, checks leveraged ETF quotes, sends a Discord webhook and journals the signal. The V3–V5 scripts are historical entry points. The original journal assertions passed on Python 3.13. The other original test scripts are credentialed smoke checks or local database reports.

- V6. Preserve the journal schema and legacy rows. Track quotes for outstanding signals independently of watchlist membership and close out missed windows. Store net and gross bid-to-ask returns.
- V7. Add symmetric completed-bar breakouts and retests and feed them through the existing scoring, journal and webhook.
- V8. Add opt-in ranked U.S. market discovery, and require explicit source-backed underlying/direction metadata for leveraged ETF pairing.
- V9. Add guild-scoped Discord slash commands backed by shared SQLite scanner settings and watchlist overrides.
- V10. Serve a local read-only dashboard and replay completed bars against timestamped executable-side quote history.
- V11. Use the same execution costs and quote checks for the simulator, with cash, displayed size, and restart persistence.
- V12. Verify the installed Webull SDK contract, then enable overnight only when observed bars and quotes verify the configured overnight codes during a real overnight window.
- V13. Provide restart policies and a heartbeat watchdog, with automated Linux and Windows Python 3.13 test jobs.

The installed Webull SDK 3.1.2 exposes batch history with a trading-sessions parameter, snapshots with overnight_required, a market-wide activity screener, instrument listing and fund briefs. Those method signatures alone do not establish field mappings, supported session values, account permissions or rate limits. There are no Cloud secrets configured.

## Verification and operations

- Python 3.13.5 on Linux passed 19 automated tests covering journal migration and deduplication, an end-to-end mocked scanner cycle, executable forward samples, both breakout directions, ranked and ETF discovery inputs, Discord command registration and persistent controls, historical replay, paper cash and displayed-size accounting, overnight evidence checks and watchdog recovery.
- The dashboard HTML and JSON endpoints returned HTTP 200 in a local smoke check. Both live Nasdaq Trader symbol directories downloaded and parsed successfully. Installed dependency metadata is compatible with the Python 3.13 test environment.
- The Cloud environment had no Webull or Discord credentials. Account acceptance of the quote schema, rate limits, market ranking, extended and overnight data, and Discord guild authorization therefore still require a live check. Historical replay and paper fills were tested on synthetic inputs. No long-lived host was specified or provisioned. The Windows Task Scheduler registration and GitHub Actions matrix are included for deployment and verification on those platforms.
- Journal inserts and simulated fills are idempotent. Webhook delivery is best effort: a process crash after Discord accepts the request and before the local deduplication file is replaced can cause a duplicate notification.
