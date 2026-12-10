# Trading Echo for Windows

Extract the ZIP into a writable folder. If you already run Trading Echo, stop
the scanner and Discord bot in PowerShell before starting the desktop app.
Keep your existing .env and SQLite files together in the application folder.

## Open the app

If Python 3.13 and the project requirements are already installed in the
project's .venv, double-click **Open Trading Echo.cmd**. Otherwise run these
commands once from PowerShell in the extracted folder.

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

The app can open .env in Notepad with **Edit settings**. Select **Start**
beside **Market scanner** and **Discord bot**, then check each log tab.
Minimize the window to leave the workers running. Closing the app stops
the workers. Windows must stay awake and online for alerts and commands.

## Discord commands

- `/watchlist action:list` shows the saved stock and ETF entries.
- `/watchlist action:add symbol:AAPL` saves a stock-only entry. Use
  `action:set` with both ETF tickers to set a pair. Adding a stock that is already on the list preserves its entry.
- `/watchlist action:set symbol:NVDA long:NVDL inverse:NVD` adds or updates a pair.
- `/watchlist action:remove symbol:AAPL` removes the entry.
- `/scan symbol:NVDA` checks any one valid ticker immediately.
- `/scan` checks up to 30 entries in the configured watchlist. Several
  Webull batch requests may take a little time.
- `/scanner action:status`, `pause`, or `resume` controls scheduled scanning.

The bot registers commands when it starts. It requires the **Manage Server**
permission or the role configured in `DISCORD_ADMIN_ROLE_ID`. On-demand
scans require Webull keys on the same computer as the bot. Responses show the
5-minute direction, whether the 15-minute trend aligns, the score when
available and the completed candle's UTC timestamp. The reply labels stale
or outside-session results. It is private and does not send a webhook alert,
write signals to the journal or create simulated trades.

## Build the standalone Windows executable

From PowerShell on Windows, run:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\deploy\build-windows.ps1
```

The build runs the tests and produces **dist\TradingEcho.exe**. Move the
executable into your existing TradingEcho folder before opening it so it
loads the same .env and databases. The executable bundles Python so a fresh
PC running the finished app does not need Python installed. The same build
can run through the **Windows desktop app** workflow in GitHub Actions.
