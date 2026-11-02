"""
BTC Spot Intelligence Hub - SQLite Database & Persistence Layer
Handles market snapshots, AI signals, paper/live trades, post-mortem reviews,
and the dynamic self-improving strategy rules/course corrections.
"""

import json
import os
import sqlite3
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

DB_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
DB_PATH = os.path.join(DB_DIR, "btc_hub.db")


def get_db_connection() -> sqlite3.Connection:
    os.makedirs(DB_DIR, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db():
    conn = get_db_connection()
    with conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS market_snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT NOT NULL,
            price REAL NOT NULL,
            coinbase_premium_pct REAL DEFAULT 0.0,
            funding_rate_pct REAL DEFAULT 0.0,
            open_interest_usd REAL DEFAULT 0.0,
            taker_buy_ratio REAL DEFAULT 0.5,
            fear_greed_val INTEGER DEFAULT 50,
            fear_greed_label TEXT DEFAULT 'Neutral',
            mempool_fastest_fee REAL DEFAULT 0.0,
            orderbook_imbalance REAL DEFAULT 0.0,
            intraday_score REAL DEFAULT 0.0,
            swing_score REAL DEFAULT 0.0,
            raw_data_json TEXT
        );

        CREATE TABLE IF NOT EXISTS signals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at TEXT NOT NULL,
            horizon TEXT NOT NULL CHECK(horizon IN ('INTRADAY', 'SWING')),
            action TEXT NOT NULL CHECK(action IN ('BUY', 'SELL', 'WAIT')),
            entry_price REAL NOT NULL,
            stop_loss REAL NOT NULL,
            tp1 REAL NOT NULL,
            tp2 REAL NOT NULL,
            confidence REAL NOT NULL,
            model_name TEXT NOT NULL,
            thesis TEXT NOT NULL,
            invalidation TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'ACTIVE' CHECK(status IN ('ACTIVE', 'TRIGGERED', 'INVALIDATED', 'EXPIRED')),
            snapshot_id INTEGER,
            FOREIGN KEY (snapshot_id) REFERENCES market_snapshots(id)
        );

        CREATE TABLE IF NOT EXISTS trades (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            signal_id INTEGER,
            trade_type TEXT NOT NULL CHECK(trade_type IN ('PAPER', 'LIVE_SPOT')),
            horizon TEXT NOT NULL CHECK(horizon IN ('INTRADAY', 'SWING')),
            model_name TEXT NOT NULL,
            created_at TEXT NOT NULL,
            closed_at TEXT,
            status TEXT NOT NULL DEFAULT 'OPEN' CHECK(status IN ('OPEN', 'CLOSED_TP1', 'CLOSED_TP2', 'CLOSED_SL', 'CLOSED_MANUAL')),
            entry_price REAL NOT NULL,
            size_usd REAL NOT NULL,
            current_price REAL NOT NULL,
            stop_loss REAL NOT NULL,
            tp1 REAL NOT NULL,
            tp2 REAL NOT NULL,
            exit_price REAL,
            pnl_usd REAL DEFAULT 0.0,
            pnl_pct REAL DEFAULT 0.0,
            mae_pct REAL DEFAULT 0.0,
            mfe_pct REAL DEFAULT 0.0,
            needs_postmortem INTEGER DEFAULT 0,
            FOREIGN KEY (signal_id) REFERENCES signals(id)
        );

        CREATE TABLE IF NOT EXISTS postmortems (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            trade_id INTEGER UNIQUE NOT NULL,
            created_at TEXT NOT NULL,
            model_name TEXT NOT NULL,
            outcome TEXT NOT NULL CHECK(outcome IN ('WIN', 'LOSS', 'BREAKEVEN')),
            what_worked TEXT NOT NULL,
            what_failed TEXT NOT NULL,
            root_cause_category TEXT NOT NULL,
            lesson_learned TEXT NOT NULL,
            course_correction_rule TEXT,
            FOREIGN KEY (trade_id) REFERENCES trades(id)
        );

        CREATE TABLE IF NOT EXISTS strategy_rules (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            category TEXT NOT NULL CHECK(category IN ('WEIGHT', 'FILTER', 'GUARDRAIL', 'LEARNED_RULE')),
            rule_key TEXT UNIQUE NOT NULL,
            description TEXT NOT NULL,
            value_json TEXT NOT NULL,
            is_active INTEGER DEFAULT 1,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS models_registry (
            model_name TEXT PRIMARY KEY,
            total_signals INTEGER DEFAULT 0,
            total_trades INTEGER DEFAULT 0,
            wins INTEGER DEFAULT 0,
            losses INTEGER DEFAULT 0,
            total_pnl_usd REAL DEFAULT 0.0,
            win_rate_pct REAL DEFAULT 0.0,
            avg_r_multiple REAL DEFAULT 0.0
        );

        CREATE INDEX IF NOT EXISTS idx_snapshots_time ON market_snapshots(timestamp);
        CREATE INDEX IF NOT EXISTS idx_signals_horizon ON signals(horizon, status);
        CREATE INDEX IF NOT EXISTS idx_trades_status ON trades(status);
        """)

        _seed_default_rules(conn)
    conn.close()


def _seed_default_rules(conn: sqlite3.Connection):
    now = datetime.now(timezone.utc).isoformat()
    default_rules = [
        ("WEIGHT", "intraday_weights", "Component weights for Intraday Score",
         json.dumps({
             "ema_trend": 20,
             "rsi_momentum": 15,
             "macd_divergence": 15,
             "orderbook_imbalance": 20,
             "coinbase_premium": 15,
             "taker_cvd": 15
         })),
        ("WEIGHT", "swing_weights", "Component weights for Swing Score",
         json.dumps({
             "daily_weekly_trend": 25,
             "coinbase_premium_regime": 20,
             "funding_oi_divergence": 20,
             "onchain_mempool_activity": 15,
             "stablecoin_liquidity": 10,
             "fear_greed_contrarian": 10
         })),
        ("GUARDRAIL", "min_risk_reward", "Strict minimum Risk-to-Reward ratio for signals",
         json.dumps({"min_rr": 2.0})),
        ("GUARDRAIL", "max_daily_risk_pct", "Maximum capital risk allowed per day",
         json.dumps({"max_daily_drawdown_pct": 3.0})),
        ("FILTER", "min_confidence", "Minimum model confidence score to generate actionable signal",
         json.dumps({"intraday_min": 0.70, "swing_min": 0.75})),
        ("LEARNED_RULE", "rule_funding_guard", "Do not open long when Perp Funding Rate is > 0.04% (overleveraged longs trap)",
         json.dumps({"condition": "funding_rate_pct > 0.04", "action": "BLOCK_LONG", "reason": "High probability of long flush"}),
         1),
        ("LEARNED_RULE", "rule_coinbase_premium_confirmation", "Require Coinbase Premium > 0% for high-confidence Swing entries",
         json.dumps({"condition": "coinbase_premium_pct > 0.0", "action": "SWING_CONFIRMATION", "reason": "Institutional US spot accumulation required"}),
         1)
    ]

    for item in default_rules:
        cat, key, desc, val = item[0], item[1], item[2], item[3]
        active = item[4] if len(item) > 4 else 1
        conn.execute("""
            INSERT OR IGNORE INTO strategy_rules (category, rule_key, description, value_json, is_active, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (cat, key, desc, val, active, now, now))


def save_snapshot(snapshot: Dict[str, Any]) -> int:
    conn = get_db_connection()
    with conn:
        cursor = conn.execute("""
            INSERT INTO market_snapshots (
                timestamp, price, coinbase_premium_pct, funding_rate_pct, open_interest_usd,
                taker_buy_ratio, fear_greed_val, fear_greed_label, mempool_fastest_fee,
                orderbook_imbalance, intraday_score, swing_score, raw_data_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            snapshot.get("timestamp", datetime.now(timezone.utc).isoformat()),
            snapshot.get("price", 0.0),
            snapshot.get("coinbase_premium_pct", 0.0),
            snapshot.get("funding_rate_pct", 0.0),
            snapshot.get("open_interest_usd", 0.0),
            snapshot.get("taker_buy_ratio", 0.5),
            snapshot.get("fear_greed_val", 50),
            snapshot.get("fear_greed_label", "Neutral"),
            snapshot.get("mempool_fastest_fee", 0.0),
            snapshot.get("orderbook_imbalance", 0.0),
            snapshot.get("intraday_score", 0.0),
            snapshot.get("swing_score", 0.0),
            json.dumps(snapshot.get("raw_data", {}))
        ))
        snapshot_id = cursor.lastrowid
    conn.close()
    return snapshot_id


def save_signal(signal_data: Dict[str, Any]) -> int:
    conn = get_db_connection()
    now = datetime.now(timezone.utc).isoformat()
    with conn:
        cursor = conn.execute("""
            INSERT INTO signals (
                created_at, horizon, action, entry_price, stop_loss, tp1, tp2,
                confidence, model_name, thesis, invalidation, status, snapshot_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            now,
            signal_data["horizon"].upper(),
            signal_data["action"].upper(),
            float(signal_data["entry_price"]),
            float(signal_data["stop_loss"]),
            float(signal_data["tp1"]),
            float(signal_data["tp2"]),
            float(signal_data["confidence"]),
            signal_data.get("model_name", "Gemini 3.8 Flash"),
            signal_data["thesis"],
            signal_data["invalidation"],
            signal_data.get("status", "ACTIVE"),
            signal_data.get("snapshot_id")
        ))
        sig_id = cursor.lastrowid
        _increment_model_metric(conn, signal_data.get("model_name", "Gemini 3.8 Flash"), signal=True)
    conn.close()
    return sig_id


def open_trade(trade_data: Dict[str, Any]) -> int:
    conn = get_db_connection()
    now = datetime.now(timezone.utc).isoformat()
    with conn:
        cursor = conn.execute("""
            INSERT INTO trades (
                signal_id, trade_type, horizon, model_name, created_at, status,
                entry_price, size_usd, current_price, stop_loss, tp1, tp2
            ) VALUES (?, ?, ?, ?, ?, 'OPEN', ?, ?, ?, ?, ?, ?)
        """, (
            trade_data.get("signal_id"),
            trade_data.get("trade_type", "PAPER").upper(),
            trade_data.get("horizon", "SWING").upper(),
            trade_data.get("model_name", "Manual"),
            now,
            float(trade_data["entry_price"]),
            float(trade_data.get("size_usd", 1000.0)),
            float(trade_data["entry_price"]),
            float(trade_data["stop_loss"]),
            float(trade_data["tp1"]),
            float(trade_data["tp2"])
        ))
        trade_id = cursor.lastrowid
        _increment_model_metric(conn, trade_data.get("model_name", "Manual"), trade=True)
    conn.close()
    return trade_id


def close_trade(trade_id: int, exit_price: float, status: str = "CLOSED_MANUAL") -> Dict[str, Any]:
    conn = get_db_connection()
    now = datetime.now(timezone.utc).isoformat()
    with conn:
        row = conn.execute("SELECT * FROM trades WHERE id = ?", (trade_id,)).fetchone()
        if not row:
            conn.close()
            raise ValueError(f"Trade {trade_id} not found.")

        entry_price = row["entry_price"]
        size_usd = row["size_usd"]
        pnl_pct = ((exit_price - entry_price) / entry_price) * 100.0
        pnl_usd = (size_usd * (exit_price - entry_price)) / entry_price

        conn.execute("""
            UPDATE trades SET
                closed_at = ?,
                status = ?,
                exit_price = ?,
                current_price = ?,
                pnl_usd = ?,
                pnl_pct = ?,
                needs_postmortem = 1
            WHERE id = ?
        """, (now, status, exit_price, exit_price, pnl_usd, pnl_pct, trade_id))

        _update_model_performance(conn, row["model_name"], pnl_usd, pnl_pct)

    conn.close()
    return {
        "trade_id": trade_id,
        "entry_price": entry_price,
        "exit_price": exit_price,
        "pnl_usd": round(pnl_usd, 2),
        "pnl_pct": round(pnl_pct, 2),
        "status": status,
        "needs_postmortem": True
    }


def add_postmortem(data: Dict[str, Any]) -> int:
    conn = get_db_connection()
    now = datetime.now(timezone.utc).isoformat()
    with conn:
        cursor = conn.execute("""
            INSERT INTO postmortems (
                trade_id, created_at, model_name, outcome, what_worked,
                what_failed, root_cause_category, lesson_learned, course_correction_rule
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            data["trade_id"],
            now,
            data.get("model_name", "Unknown"),
            data["outcome"].upper(),
            data["what_worked"],
            data["what_failed"],
            data["root_cause_category"],
            data["lesson_learned"],
            data.get("course_correction_rule")
        ))
        pm_id = cursor.lastrowid

        conn.execute("UPDATE trades SET needs_postmortem = 0 WHERE id = ?", (data["trade_id"],))

        if data.get("course_correction_rule"):
            rule_key = f"pm_rule_trade_{data['trade_id']}"
            conn.execute("""
                INSERT OR REPLACE INTO strategy_rules (
                    category, rule_key, description, value_json, is_active, created_at, updated_at
                ) VALUES ('LEARNED_RULE', ?, ?, ?, 1, ?, ?)
            """, (
                rule_key,
                f"Course correction from Trade #{data['trade_id']} ({data['root_cause_category']})",
                json.dumps({"rule": data["course_correction_rule"], "lesson": data["lesson_learned"]}),
                now, now
            ))

    conn.close()
    return pm_id


def get_active_rules() -> List[Dict[str, Any]]:
    conn = get_db_connection()
    rows = conn.execute("SELECT * FROM strategy_rules WHERE is_active = 1 ORDER BY category, id").fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_all_rules() -> List[Dict[str, Any]]:
    conn = get_db_connection()
    rows = conn.execute("SELECT * FROM strategy_rules ORDER BY category, id").fetchall()
    conn.close()
    return [dict(r) for r in rows]


def set_rule_status(rule_key: str, is_active: bool):
    conn = get_db_connection()
    now = datetime.now(timezone.utc).isoformat()
    with conn:
        conn.execute("UPDATE strategy_rules SET is_active = ?, updated_at = ? WHERE rule_key = ?",
                     (1 if is_active else 0, now, rule_key))
    conn.close()


def set_weight_component(horizon: str, component: str, weight: int):
    """Updates a component weight in intraday_weights or swing_weights."""
    rule_key = "intraday_weights" if horizon.lower() == "intraday" else "swing_weights"
    conn = get_db_connection()
    now = datetime.now(timezone.utc).isoformat()
    with conn:
        row = conn.execute("SELECT value_json FROM strategy_rules WHERE rule_key = ?", (rule_key,)).fetchone()
        weights = json.loads(row["value_json"]) if row else {}
        weights[component] = weight
        conn.execute("UPDATE strategy_rules SET value_json = ?, updated_at = ? WHERE rule_key = ?",
                     (json.dumps(weights), now, rule_key))
    conn.close()


def add_custom_rule(category: str, rule_key: str, description: str, value_dict: Dict[str, Any]):
    """Adds or updates a custom strategy rule."""
    conn = get_db_connection()
    now = datetime.now(timezone.utc).isoformat()
    with conn:
        conn.execute("""
            INSERT OR REPLACE INTO strategy_rules (category, rule_key, description, value_json, is_active, created_at, updated_at)
            VALUES (?, ?, ?, ?, 1, ?, ?)
        """, (category.upper(), rule_key, description, json.dumps(value_dict), now, now))
    conn.close()


def get_models_leaderboard() -> List[Dict[str, Any]]:
    conn = get_db_connection()
    rows = conn.execute("SELECT * FROM models_registry ORDER BY total_pnl_usd DESC, win_rate_pct DESC").fetchall()
    conn.close()
    return [dict(r) for r in rows]


def reset_test_data():
    """Wipes test trades and resets models registry to a clean 0 state."""
    conn = get_db_connection()
    with conn:
        conn.execute("DELETE FROM postmortems;")
        conn.execute("DELETE FROM trades;")
        conn.execute("DELETE FROM signals;")
        conn.execute("DELETE FROM models_registry;")
        conn.execute("DELETE FROM strategy_rules WHERE rule_key LIKE 'pm_rule_trade_%';")
    conn.close()


def _increment_model_metric(conn: sqlite3.Connection, model_name: str, signal: bool = False, trade: bool = False):
    conn.execute("INSERT OR IGNORE INTO models_registry (model_name) VALUES (?)", (model_name,))
    if signal:
        conn.execute("UPDATE models_registry SET total_signals = total_signals + 1 WHERE model_name = ?", (model_name,))
    if trade:
        conn.execute("UPDATE models_registry SET total_trades = total_trades + 1 WHERE model_name = ?", (model_name,))


def _update_model_performance(conn: sqlite3.Connection, model_name: str, pnl_usd: float, pnl_pct: float):
    conn.execute("INSERT OR IGNORE INTO models_registry (model_name) VALUES (?)", (model_name,))
    is_win = 1 if pnl_usd > 0 else 0
    is_loss = 1 if pnl_usd < 0 else 0
    conn.execute(f"""
        UPDATE models_registry SET
            wins = wins + {is_win},
            losses = losses + {is_loss},
            total_pnl_usd = total_pnl_usd + ?,
            win_rate_pct = CASE WHEN (wins + losses + {is_win + is_loss}) > 0
                THEN ROUND(CAST(wins + {is_win} AS REAL) / (wins + losses + {is_win + is_loss}) * 100.0, 1)
                ELSE 0.0 END
        WHERE model_name = ?
    """, (pnl_usd, model_name))


if __name__ == "__main__":
    init_db()
    print("Database ready at:", DB_PATH)
