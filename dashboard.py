"""Local research dashboard served with the Python standard library."""
import argparse
import html
import json
import sqlite3
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


def report(db_path, backtest_path):
    result = {"forward": [], "signals": [], "paper": [], "account": [], "backtest": None}
    path = Path(db_path).resolve()
    if path.is_file():
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "signals" in tables:
                result["signals"] = [dict(row) for row in db.execute("SELECT * FROM signals ORDER BY id DESC LIMIT 50")]
            if "performance" in tables:
                cols = {row[1] for row in db.execute("PRAGMA table_info(performance)")}
                net = "AVG(net_return_pct)" if "net_return_pct" in cols else "NULL"
                result["forward"] = [dict(row) for row in db.execute(f"""
                    SELECT horizon_minutes, status, COUNT(*) AS samples,
                           ROUND(AVG(return_pct), 3) AS gross_pct,
                           ROUND({net}, 3) AS net_pct
                    FROM performance GROUP BY horizon_minutes, status ORDER BY horizon_minutes, status
                """)]
            if "paper_trades" in tables:
                result["paper"] = [dict(row) for row in db.execute("SELECT * FROM paper_trades ORDER BY signal_id DESC LIMIT 50")]
                result["account"] = [dict(row) for row in db.execute("""
                    SELECT ROUND(cash, 2) AS cash,
                           (SELECT COUNT(*) FROM paper_trades WHERE status='OPEN') AS open_positions,
                           (SELECT ROUND(SUM(exit_proceeds-entry_cost), 2) FROM paper_trades
                            WHERE status='CLOSED') AS realized_pnl FROM paper_account
                """)]
    file = Path(backtest_path)
    if file.is_file():
        result["backtest"] = json.loads(file.read_text(encoding="utf-8"))
    return result


def table(title, rows, columns):
    result = f"<section><h2>{html.escape(title)}</h2>"
    if not rows:
        return result + "<p>No records yet.</p></section>"
    header = "".join(f"<th scope='col'>{html.escape(label)}</th>" for _, label in columns)
    cells = [[row.get(key) for key, _ in columns] for row in rows]
    body = "".join("<tr>" + "".join(
        f"<td>{html.escape(str(value if value is not None else '—'))}</td>" for value in row
    ) + "</tr>" for row in cells)
    return result + f"<div class='scroll'><table><thead><tr>{header}</tr></thead><tbody>{body}</tbody></table></div></section>"


def render(data):
    return """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Trading Echo Research</title>
<style>
body{font:16px system-ui;margin:0;background:#f2f5f8;color:#162438}
main{max-width:1100px;margin:auto;padding:32px 18px}
h1{font-size:clamp(2rem,5vw,3rem);margin:0}
section{background:white;border:1px solid #dbe4ed;border-radius:10px;margin:22px 0;padding:18px}
h2{font-size:1.2rem;margin:0 0 12px}.scroll{overflow:auto}
table{width:100%;border-collapse:collapse;text-align:left;font-variant-numeric:tabular-nums}
th,td{padding:10px;border-bottom:1px solid #e4ebf2;white-space:nowrap}
th{color:#304a65;background:#ecf3f8}p{color:#40566d}
</style><main><h1>Trading Echo</h1><p>Research performance and paper trading</p>
""" + table("Forward performance", data["forward"],
            [("horizon_minutes", "Horizon (min)"), ("status", "Status"), ("samples", "Samples"),
             ("gross_pct", "Mean gross %"), ("net_pct", "Mean net %")]) + table(
        "Recent signals", data["signals"],
        [("detected_at", "Detected"), ("symbol", "Stock"), ("etf", "ETF"), ("setup", "Setup"),
         ("direction", "Direction"), ("score", "Score"), ("tier", "Tier")]) + table(
        "Paper account", data["account"],
        [("cash", "Cash"), ("open_positions", "Open positions"), ("realized_pnl", "Realized P&L")]) + table(
        "Paper ledger", data["paper"],
        [("symbol", "ETF"), ("status", "Status"), ("quantity", "Shares"),
         ("entry_cost", "Entry cost"), ("exit_proceeds", "Exit proceeds")]) + table(
        "Historical replay", [data["backtest"]] if data["backtest"] else [],
        [("signals", "Signals"), ("closed", "Closed"), ("mean_net_return_pct", "Mean net %")]) + table(
        "Replay events", (data["backtest"] or {}).get("events", [])[-50:],
        [("signal_time", "Detected"), ("symbol", "ETF"), ("setup", "Setup"),
         ("status", "Status"), ("net_return_pct", "Net %")]) + "</main></html>"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=3000)
    parser.add_argument("--journal", default="signal_journal.db")
    parser.add_argument("--backtest", default="backtest.json")
    args = parser.parse_args()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path not in {"/", "/api/report"}:
                self.send_error(404)
                return
            try:
                data = report(args.journal, args.backtest)
                body = json.dumps(data, allow_nan=False) if self.path == "/api/report" else render(data)
            except (OSError, ValueError, sqlite3.Error):
                self.send_error(503, "Research data is temporarily unavailable")
                return
            payload = body.encode("utf-8")
            self.send_response(200)
            content_type = "application/json" if self.path == "/api/report" else "text/html"
            self.send_header("Content-Type", content_type + "; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(payload)

    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
        print(f"Dashboard listening on http://127.0.0.1:{args.port}", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
