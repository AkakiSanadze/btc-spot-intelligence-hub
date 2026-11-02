"""
BTC Spot Intelligence Hub - Real-Time Trade & Signal Evaluator
Monitors all open PAPER and LIVE_SPOT trades against live market price.
Calculates:
- Live PnL ($ and %)
- MAE (Max Adverse Excursion - maximum drawdown while active)
- MFE (Max Favorable Excursion - peak unrealized profit while active)
- Automated Take-Profit (TP1, TP2) and Stop-Loss (SL) execution for Paper Trades
- Active Position Guardian: Real-time risk alerts and partial profit taking advice for LIVE_SPOT
- Updates Model Leaderboard registry on trade closure
"""

import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Tuple
from .database import get_db_connection, _update_model_performance
from .market_data import get_binance_spot_data


def evaluate_open_trades() -> Dict[str, Any]:
    """
    Evaluates all active trades against the latest live BTC price.
    Updates PnL, MAE, MFE, executes paper stops/targets, and generates Guardian alerts.
    """
    spot = get_binance_spot_data()
    current_price = spot["price"]
    if current_price <= 0:
        return {"error": "Could not fetch current BTC price", "trades": []}

    conn = get_db_connection()
    now_iso = datetime.now(timezone.utc).isoformat()

    open_trades = conn.execute("SELECT * FROM trades WHERE status = 'OPEN'").fetchall()
    updated_trades = []
    actions_taken = []
    guardian_alerts = []
    pending_postmortems = []

    with conn:
        for t in open_trades:
            t_id = t["id"]
            entry = t["entry_price"]
            size_usd = t["size_usd"]
            sl = t["stop_loss"]
            tp1 = t["tp1"]
            tp2 = t["tp2"]
            trade_type = t["trade_type"]
            model_name = t["model_name"]
            mae = t["mae_pct"] or 0.0
            mfe = t["mfe_pct"] or 0.0

            # Current PnL
            pnl_pct = round(((current_price - entry) / entry) * 100.0, 2)
            pnl_usd = round((size_usd * (current_price - entry)) / entry, 2)

            # Update MAE (worst dip) and MFE (best peak)
            if pnl_pct < mae:
                mae = pnl_pct
            if pnl_pct > mfe:
                mfe = pnl_pct

            # ACTIVE POSITION GUARDIAN ADVISORY CHECKS
            if current_price >= tp2:
                guardian_alerts.append(
                    f"🏆 GUARDIAN: Trade #{t_id} [{trade_type}] hit Target 2 (${tp2:,.0f}, +{pnl_pct}%). Close full position and bank profit!"
                )
            elif current_price >= tp1:
                guardian_alerts.append(
                    f"🎯 GUARDIAN: Trade #{t_id} [{trade_type}] reached Target 1 (${tp1:,.0f}, +{pnl_pct}%). Recommendation: Scale out 50% and move Stop-Loss to Breakeven (${entry:,.0f})."
                )
            elif current_price <= sl:
                guardian_alerts.append(
                    f"🛑 GUARDIAN ALERT: Trade #{t_id} [{trade_type}] breached Stop-Loss (${sl:,.0f}, {pnl_pct}%). Urgent Exit Required!"
                )
            elif pnl_pct <= -1.5:
                guardian_alerts.append(
                    f"⚠️ GUARDIAN WARNING: Trade #{t_id} [{trade_type}] drawdown reached {pnl_pct}%. Approaching SL (${sl:,.0f})."
                )

            # AUTOMATIC PAPER EXECUTION
            new_status = "OPEN"
            exit_price = None

            if trade_type == "PAPER":
                if current_price <= sl:
                    new_status = "CLOSED_SL"
                    exit_price = sl
                    actions_taken.append(f"Trade #{t_id} (PAPER) Hit Stop-Loss at ${sl:,.2f} ({pnl_pct}%)")
                elif current_price >= tp2:
                    new_status = "CLOSED_TP2"
                    exit_price = tp2
                    actions_taken.append(f"Trade #{t_id} (PAPER) Hit TP2 at ${tp2:,.2f} (+{pnl_pct}%)")

            if new_status != "OPEN":
                # Close trade and update model registry stats
                conn.execute("""
                    UPDATE trades SET
                        status = ?,
                        closed_at = ?,
                        current_price = ?,
                        exit_price = ?,
                        pnl_usd = ?,
                        pnl_pct = ?,
                        mae_pct = ?,
                        mfe_pct = ?,
                        needs_postmortem = 1
                    WHERE id = ?
                """, (new_status, now_iso, exit_price, exit_price, pnl_usd, pnl_pct, mae, mfe, t_id))
                _update_model_performance(conn, model_name, pnl_usd, pnl_pct)
                pending_postmortems.append(t_id)
            else:
                # Update ongoing stats
                conn.execute("""
                    UPDATE trades SET
                        current_price = ?,
                        pnl_usd = ?,
                        pnl_pct = ?,
                        mae_pct = ?,
                        mfe_pct = ?
                    WHERE id = ?
                """, (current_price, pnl_usd, pnl_pct, mae, mfe, t_id))

            updated_trades.append({
                "id": t_id,
                "trade_type": trade_type,
                "horizon": t["horizon"],
                "model_name": model_name,
                "entry_price": entry,
                "current_price": current_price,
                "sl": sl,
                "tp1": tp1,
                "tp2": tp2,
                "pnl_usd": pnl_usd,
                "pnl_pct": pnl_pct,
                "mae_pct": mae,
                "mfe_pct": mfe,
                "status": new_status
            })

    all_pending_pm = conn.execute("SELECT id, model_name, status, pnl_pct, pnl_usd FROM trades WHERE needs_postmortem = 1").fetchall()
    conn.close()

    return {
        "timestamp": now_iso,
        "current_btc_price": current_price,
        "open_trades_count": len(updated_trades),
        "actions_taken": actions_taken,
        "guardian_alerts": guardian_alerts,
        "trades": updated_trades,
        "pending_postmortems": [dict(p) for p in all_pending_pm]
    }


def get_trading_journal_summary() -> Dict[str, Any]:
    """Computes overall statistics: Win Rate, Profit Factor, Expectancy, and Recent Reviews."""
    conn = get_db_connection()
    closed_trades = conn.execute("SELECT * FROM trades WHERE status LIKE 'CLOSED%' ORDER BY id DESC").fetchall()
    postmortems = conn.execute("SELECT p.*, t.entry_price, t.exit_price, t.pnl_pct, t.pnl_usd, t.trade_type "
                               "FROM postmortems p JOIN trades t ON p.trade_id = t.id ORDER BY p.id DESC").fetchall()
    conn.close()

    total_closed = len(closed_trades)
    if total_closed == 0:
        return {
            "total_trades": 0,
            "win_rate_pct": 0.0,
            "total_pnl_usd": 0.0,
            "profit_factor": 0.0,
            "expectancy_pct": 0.0,
            "trades": [],
            "postmortems": []
        }

    wins = [t for t in closed_trades if (t["pnl_usd"] or 0) > 0]
    losses = [t for t in closed_trades if (t["pnl_usd"] or 0) <= 0]

    win_count = len(wins)
    loss_count = len(losses)
    win_rate = round((win_count / total_closed) * 100.0, 1)

    total_win_usd = sum(t["pnl_usd"] for t in wins)
    total_loss_usd = abs(sum(t["pnl_usd"] for t in losses))
    total_pnl_usd = round(sum(t["pnl_usd"] for t in closed_trades), 2)

    profit_factor = round(total_win_usd / total_loss_usd, 2) if total_loss_usd > 0 else (99.0 if total_win_usd > 0 else 0.0)

    avg_win_pct = (sum(t["pnl_pct"] for t in wins) / win_count) if win_count > 0 else 0.0
    avg_loss_pct = (abs(sum(t["pnl_pct"] for t in losses)) / loss_count) if loss_count > 0 else 0.0

    win_rate_dec = win_count / total_closed
    loss_rate_dec = loss_count / total_closed
    expectancy_pct = round((win_rate_dec * avg_win_pct) - (loss_rate_dec * avg_loss_pct), 2)

    return {
        "total_trades": total_closed,
        "win_count": win_count,
        "loss_count": loss_count,
        "win_rate_pct": win_rate,
        "total_pnl_usd": total_pnl_usd,
        "profit_factor": profit_factor,
        "expectancy_pct": expectancy_pct,
        "avg_win_pct": round(avg_win_pct, 2),
        "avg_loss_pct": round(avg_loss_pct, 2),
        "trades": [dict(t) for t in closed_trades[:20]],
        "postmortems": [dict(pm) for pm in postmortems[:20]]
    }


if __name__ == "__main__":
    print("Testing Updated Evaluator...")
    res = evaluate_open_trades()
    print("Evaluator output:", res)
