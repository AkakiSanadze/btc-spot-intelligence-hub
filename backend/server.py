"""
BTC Spot Intelligence Hub - Lightweight Local Web & API Server
Runs on http://127.0.0.1:8765
Zero external dependencies required (uses Python standard library).
Provides REST API endpoints and serves the private local web terminal.
"""

import json
import logging
import mimetypes
import os
import sys
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

# Ensure base directory is in sys.path
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from backend.database import (
    init_db, get_db_connection, save_signal, open_trade, close_trade,
    add_postmortem, get_all_rules, set_rule_status, get_models_leaderboard
)
from backend.market_data import (
    get_btc_full_market_data, get_klines, get_binance_spot_data
)
from backend.indicators import (
    analyze_timeframe, compute_confluence_scores
)
from backend.evaluator import (
    evaluate_open_trades, get_trading_journal_summary
)

logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

WEB_DIR = os.path.join(BASE_DIR, "web")
PORT = 8765


class BTCHubRequestHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        # Concise logging
        logger.info("%s - - [%s] %s" % (self.client_address[0], self.log_date_time_string(), format % args))

    def _send_json(self, data, status=HTTPStatus.OK):
        body = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self):
        content_len = int(self.headers.get("Content-Length", 0))
        if content_len == 0:
            return {}
        body = self.rfile.read(content_len).decode("utf-8")
        return json.loads(body)

    def do_OPTIONS(self):
        self.send_response(HTTPStatus.NO_CONTENT)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.end_headers()

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path

        # Static assets
        if path == "/" or path == "/index.html":
            return self._serve_file(os.path.join(WEB_DIR, "index.html"), "text/html")
        elif path == "/styles.css":
            return self._serve_file(os.path.join(WEB_DIR, "styles.css"), "text/css")
        elif path == "/app.js":
            return self._serve_file(os.path.join(WEB_DIR, "app.js"), "application/javascript")

        # API Endpoints
        elif path == "/api/snapshot":
            try:
                market = get_btc_full_market_data()
                tf_data = {
                    "15m": analyze_timeframe(get_klines("15m", 40)),
                    "1h": analyze_timeframe(get_klines("1h", 40)),
                    "4h": analyze_timeframe(get_klines("4h", 40)),
                    "1d": analyze_timeframe(get_klines("1d", 40)),
                    "1w": analyze_timeframe(get_klines("1w", 40)),
                }
                intra_score, swing_score, details = compute_confluence_scores(tf_data, market)
                return self._send_json({
                    "market": market,
                    "multi_tf": tf_data,
                    "intraday_score": intra_score,
                    "swing_score": swing_score,
                    "score_details": details
                })
            except Exception as e:
                logger.error(f"Error generating snapshot: {e}")
                return self._send_json({"error": str(e)}, status=HTTPStatus.INTERNAL_SERVER_ERROR)

        elif path == "/api/signals":
            conn = get_db_connection()
            rows = conn.execute("SELECT * FROM signals ORDER BY id DESC LIMIT 50").fetchall()
            conn.close()
            return self._send_json([dict(r) for r in rows])

        elif path == "/api/trades":
            conn = get_db_connection()
            open_rows = conn.execute("SELECT * FROM trades WHERE status = 'OPEN' ORDER BY id DESC").fetchall()
            closed_rows = conn.execute("SELECT * FROM trades WHERE status LIKE 'CLOSED%' ORDER BY id DESC LIMIT 50").fetchall()
            conn.close()
            return self._send_json({
                "open": [dict(r) for r in open_rows],
                "closed": [dict(r) for r in closed_rows]
            })

        elif path == "/api/journal":
            summary = get_trading_journal_summary()
            leaderboard = get_models_leaderboard()
            return self._send_json({
                "summary": summary,
                "leaderboard": leaderboard
            })

        elif path == "/api/rules":
            rules = get_all_rules()
            return self._send_json(rules)

        elif path == "/api/telegram-preview":
            from btc_cli import cmd_report
            # Return current markdown text
            spot = get_binance_spot_data()
            market = get_btc_full_market_data()
            tf_data = {
                "15m": analyze_timeframe(get_klines("15m", 30)),
                "1h": analyze_timeframe(get_klines("1h", 30)),
                "4h": analyze_timeframe(get_klines("4h", 30)),
                "1d": analyze_timeframe(get_klines("1d", 30)),
            }
            intra, swing, details = compute_confluence_scores(tf_data, market)
            journal = get_trading_journal_summary()
            msg = f"""🟠 *BTC SPOT INTELLIGENCE REPORT*\n💰 *Price:* ${spot['price']:,.2f}\n🏛 *Coinbase Premium:* {market['coinbase']['coinbase_premium_pct']:+.4f}%\n⚡ *Perp Funding:* {market['perps']['funding_rate_pct']:+.4f}%\n🎯 *Scores:* Intraday {intra:+.1f} | Swing {swing:+.1f}\n📈 *Trends:* 15m {tf_data['15m'].get('trend')}, 1h {tf_data['1h'].get('trend')}, 1D {tf_data['1d'].get('trend')}\n📓 *Win Rate:* {journal['win_rate_pct']}%"""
            return self._send_json({"telegram_text": msg.strip()})

        else:
            self.send_error(HTTPStatus.NOT_FOUND, "File or endpoint not found")

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path

        try:
            body = self._read_json_body()

            if path == "/api/signals":
                sig_id = save_signal(body)
                return self._send_json({"success": True, "signal_id": sig_id})

            elif path == "/api/trades/open":
                trade_id = open_trade(body)
                return self._send_json({"success": True, "trade_id": trade_id})

            elif path == "/api/trades/close":
                res = close_trade(int(body["trade_id"]), float(body["exit_price"]), body.get("status", "CLOSED_MANUAL"))
                return self._send_json({"success": True, "result": res})

            elif path == "/api/trades/evaluate":
                res = evaluate_open_trades()
                return self._send_json({"success": True, "evaluation": res})

            elif path == "/api/journal/postmortem":
                pm_id = add_postmortem(body)
                return self._send_json({"success": True, "postmortem_id": pm_id})

            elif path == "/api/rules/toggle":
                set_rule_status(body["rule_key"], bool(body["is_active"]))
                return self._send_json({"success": True})

            else:
                self.send_error(HTTPStatus.NOT_FOUND, "API endpoint not found")

        except Exception as e:
            logger.error(f"Error handling POST {path}: {e}")
            return self._send_json({"error": str(e)}, status=HTTPStatus.BAD_REQUEST)

    def _serve_file(self, filepath: str, content_type: str):
        if not os.path.exists(filepath):
            self.send_error(HTTPStatus.NOT_FOUND, "File not found")
            return
        with open(filepath, "rb") as f:
            content = f.read()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", f"{content_type}; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)


def run_server(port=PORT):
    init_db()
    server_address = ("127.0.0.1", port)
    httpd = HTTPServer(server_address, BTCHubRequestHandler)
    print(f"\n=======================================================")
    print(f"🚀 BTC Spot Intelligence Hub Server running at:")
    print(f"   http://127.0.0.1:{port}")
    print(f"   Private Local Terminal - No external cloud exposure")
    print(f"=======================================================\n")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down server...")
        httpd.server_close()


if __name__ == "__main__":
    run_server()
