#!/usr/bin/env python3
"""
BTC Spot Intelligence Hub - Token-Efficient CLI for Hermes Agent
Allows Hermes (using Gemini Flash, Claude, etc.) to:
- Get ~400-token full market briefs (Multi-TF, Hashrate/Ribbons, Coinbase Premium, OI Delta, Macro, Orderbook, On-chain, Active Rules)
- Generate Intraday and Swing signals
- Manage Paper & Live Spot trades
- Evaluate live performance in real-time with Active Position Guardian
- Conduct Post-Mortem trade reviews and execute self-improving Course Corrections
- Generate Telegram-formatted reports
"""

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from typing import Any, Dict, List

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from backend.database import (
    init_db, save_snapshot, save_signal, open_trade, close_trade,
    add_postmortem, get_active_rules, get_all_rules, set_rule_status,
    get_models_leaderboard, get_db_connection, set_weight_component,
    add_custom_rule, reset_test_data
)
from backend.market_data import (
    get_btc_full_market_data, get_klines, get_binance_spot_data
)
from backend.indicators import (
    analyze_timeframe, compute_confluence_scores, get_key_structural_levels
)
from backend.evaluator import (
    evaluate_open_trades, get_trading_journal_summary
)


def cmd_brief(args):
    """Generates an ultra-compact, token-efficient BTC intelligence brief."""
    market = get_btc_full_market_data()
    spot = market["spot"]
    cb = market["coinbase"]
    perps = market["perps"]
    ob = market["orderbook"]
    onchain = market["onchain"]
    macro = market["macro"]
    news = market["news"]

    # 250 candles to ensure accurate EMA 20, 50, and 200 calculations
    tf_data = {
        "15m": analyze_timeframe(get_klines("15m", 250)),
        "1h": analyze_timeframe(get_klines("1h", 250)),
        "4h": analyze_timeframe(get_klines("4h", 250)),
        "1d": analyze_timeframe(get_klines("1d", 250)),
        "1w": analyze_timeframe(get_klines("1w", 250)),
    }
    levels = get_key_structural_levels(
        get_klines("1d", 10),
        get_klines("1w", 10),
        get_klines("1h", 120),
        spot["price"]
    )
    intra_score, swing_score, score_details = compute_confluence_scores(tf_data, market)

    snapshot_payload = {
        "timestamp": market["timestamp"],
        "price": spot["price"],
        "coinbase_premium_pct": cb["coinbase_premium_pct"],
        "funding_rate_pct": perps["funding_rate_pct"],
        "open_interest_usd": perps["open_interest_usd"],
        "taker_buy_ratio": spot["taker_buy_ratio"],
        "fear_greed_val": onchain["fear_greed_val"],
        "fear_greed_label": onchain["fear_greed_label"],
        "mempool_fastest_fee": onchain["mempool_fastest_fee"],
        "orderbook_imbalance": ob["imbalance"],
        "intraday_score": intra_score,
        "swing_score": swing_score,
        "raw_data": {
            "cb_regime": cb["regime"],
            "funding_state": perps["funding_state"],
            "leverage_state": perps["leverage_state"],
            "oi_24h_delta": perps["oi_change_24h_pct"],
            "perp_basis": perps["perp_basis_pct"],
            "hashrate_eh": onchain["hashrate_eh"],
            "hash_ribbon": onchain["hash_ribbon_state"],
            "diff_change": onchain["difficulty_change_est_pct"],
            "macro_regime": macro["macro_regime"],
            "btc_dominance": macro["btc_dominance_pct"],
            "major_bid_wall": ob.get("major_bid_wall"),
            "major_ask_wall": ob.get("major_ask_wall"),
            "key_levels": levels,
            "tf": {k: {"trend": v.get("trend"), "rsi": v.get("rsi"), "div": v.get("divergence"), "atr": v.get("atr"), "vwap": v.get("vwap")} for k, v in tf_data.items()}
        }
    }
    snapshot_id = save_snapshot(snapshot_payload)

    active_rules = get_active_rules()
    learned_rules = [r for r in active_rules if r["category"] == "LEARNED_RULE"]

    conn = get_db_connection()
    open_trades = conn.execute("SELECT id, trade_type, horizon, model_name, entry_price, current_price, pnl_pct, stop_loss, tp1 FROM trades WHERE status = 'OPEN'").fetchall()
    pending_pms = conn.execute("SELECT id, model_name, status, pnl_pct FROM trades WHERE needs_postmortem = 1").fetchall()
    conn.close()

    if args.format == "json":
        output = {
            "snapshot_id": snapshot_id,
            "btc_price": spot["price"],
            "coinbase_premium_pct": cb["coinbase_premium_pct"],
            "coinbase_regime": cb["regime"],
            "funding_rate_pct": perps["funding_rate_pct"],
            "funding_state": perps["funding_state"],
            "leverage_state": perps["leverage_state"],
            "oi_24h_delta_pct": perps["oi_change_24h_pct"],
            "perp_basis_pct": perps["perp_basis_pct"],
            "top_trader_ls": perps.get("top_trader_ls_ratio"),
            "hashrate_eh": onchain["hashrate_eh"],
            "hash_ribbon": onchain["hash_ribbon_state"],
            "diff_change_est": onchain["difficulty_change_est_pct"],
            "orderbook_imbalance": ob["imbalance"],
            "major_bid_wall": ob.get("major_bid_wall"),
            "major_ask_wall": ob.get("major_ask_wall"),
            "key_levels": levels,
            "macro": macro,
            "scores": {
                "intraday": intra_score,
                "swing": swing_score
            },
            "multi_tf": {k: {"trend": v.get("trend"), "rsi": v.get("rsi"), "div": v.get("divergence"), "atr": v.get("atr"), "vwap": v.get("vwap")} for k, v in tf_data.items()},
            "news": [f"[{n['source']}] {n['title']} ({n['sentiment_hint']})" for n in news[:4]],
            "active_learned_rules": [r["description"] for r in learned_rules],
            "open_trades_count": len(open_trades),
            "pending_postmortems_count": len(pending_pms)
        }
        print(json.dumps(output, indent=2))
        return

    print(f"=== BTC 360° INTELLIGENCE BRIEF [ID:{snapshot_id}] ===")
    print(f"• Price: ${spot['price']:,.2f} (24h: {spot['price_change_pct_24h']:+.2f}%) | 24h Taker CVD Buy: {spot['taker_buy_ratio']*100:.1f}%")
    print(f"• Coinbase Premium: {cb['coinbase_premium_pct']:+.4f}% [{cb['regime']}]")
    print(f"• Perp Derivatives: Funding {perps['funding_rate_pct']:+.4f}% | OI: ${perps['open_interest_usd']/1e9:.2f}B (4h: {perps['oi_change_4h_pct']:+.2f}%, 24h: {perps['oi_change_24h_pct']:+.2f}%)")
    print(f"  └ Basis Spread: {perps['perp_basis_pct']:+.4f}% | Top L/S: {perps.get('top_trader_ls_ratio', 1.0)} | Leverage State: [{perps['leverage_state']}]")
    print(f"• Hashrate & Mining: {onchain['hashrate_eh']} EH/s (30d MA: {onchain['hashrate_ma30_eh']} vs 60d MA: {onchain['hashrate_ma60_eh']}) -> Hash Ribbon: [{onchain['hash_ribbon_state']}]")
    print(f"  └ Difficulty Est: {onchain['difficulty_change_est_pct']:+.2f}% ({onchain['difficulty_remaining_blocks']} blocks) | Mempool: {onchain['mempool_fastest_fee']} sat/vB")
    print(f"• Macro & Cross-Asset: BTC.D {macro['btc_dominance_pct']}% | Gold ${macro['gold_price']:,.2f} ({macro['gold_change_24h_pct']:+.2f}%) | DXY Proxy {macro['dxy_proxy_change_24h_pct']:+.2f}% [{macro['macro_regime']}]")
    print(f"• Orderbook Imbalance: {ob['imbalance']:+.3f} (Bids: {ob['total_bid_btc']} BTC / Asks: {ob['total_ask_btc']} BTC)")
    if ob.get("major_bid_wall"):
        w = ob["major_bid_wall"]
        print(f"  └ Major Support Wall: ${w['price']:,.0f} ({w['size_btc']} BTC, {w['distance_pct']:+.2f}%)")
    if ob.get("major_ask_wall"):
        w = ob["major_ask_wall"]
        print(f"  └ Major Resistance Wall: ${w['price']:,.0f} ({w['size_btc']} BTC, {w['distance_pct']:+.2f}%)")
    print(f"• Session & Key Levels: [{levels['active_session']}] | CME Close: ${levels['cme_close']:,.0f} (Gap: {levels['cme_gap_pct']:+.2f}%) | PDH ${levels['pdh']:,.0f} | PDL ${levels['pdl']:,.0f}")
    print(f"• Sentiment & Liquidity: Fear&Greed: {onchain['fear_greed_val']}/100 ({onchain['fear_greed_label']}) | Stablecoin 7d Flow: {onchain['stablecoin_delta_7d_pct']:+.2f}%")

    print("\n--- MULTI-TIMEFRAME MATRIX (WITH RSI DIVERGENCE) ---")
    for tf_key in ["15m", "1h", "4h", "1d", "1w"]:
        d = tf_data.get(tf_key, {})
        div_str = f"Div: {d.get('divergence')}" if d.get('divergence') != 'NONE' else "Div: None"
        print(f"[{tf_key:>3}] Trend: {d.get('trend','N/A'):<15} | RSI: {d.get('rsi',0):<5.1f} | {div_str:<15} | VWAP: ${d.get('vwap',0):<7.0f} | ATR: ${d.get('atr',0):<6.0f}")

    print("\n--- DETERMINISTIC QUANT CONFLUENCE SCORES ---")
    print(f"• INTRADAY SCORE: {intra_score:+.1f} / 100 [{score_details['intraday']['bias']}]")
    print(f"• SWING SCORE:    {swing_score:+.1f} / 100 [{score_details['swing']['bias']}]")

    if news:
        print("\n--- BTC & MACRO CATALYSTS / NEWS ---")
        for n in news[:4]:
            print(f"- [{n['source']}] {n['title']} ({n['sentiment_hint']})")

    if learned_rules:
        print("\n--- ACTIVE LEARNED RULES & MISTAKE GUARDS (DO NOT VIOLATE) ---")
        for idx, r in enumerate(learned_rules, 1):
            print(f"{idx}. {r['description']}")

    if open_trades:
        print(f"\n--- ACTIVE TRADES ({len(open_trades)}) ---")
        for ot in open_trades:
            print(f"• #{ot['id']} [{ot['trade_type']} | {ot['horizon']}] Entry: ${ot['entry_price']:,.0f} -> Current: ${ot['current_price']:,.0f} (PnL: {ot['pnl_pct']:+.2f}%) SL: ${ot['stop_loss']:,.0f} TP1: ${ot['tp1']:,.0f}")

    if pending_pms:
        print(f"\n⚠️ ATTENTION: {len(pending_pms)} closed trades need Post-Mortem! Run 'btc_cli.py journal postmortem'")


def cmd_signal_add(args):
    """Adds a new model-generated trade signal."""
    entry = float(args.entry)
    sl = float(args.sl)
    tp1 = float(args.tp1)
    tp2 = float(args.tp2)

    risk = abs(entry - sl)
    reward = abs(tp1 - entry)
    rr = round(reward / risk, 2) if risk > 0 else 0.0

    sig_id = save_signal({
        "horizon": args.horizon,
        "action": args.action,
        "entry_price": entry,
        "stop_loss": sl,
        "tp1": tp1,
        "tp2": tp2,
        "confidence": float(args.confidence),
        "model_name": args.model,
        "thesis": args.thesis,
        "invalidation": args.invalidation,
        "snapshot_id": args.snapshot_id
    })

    print(f"✅ Signal #{sig_id} Created Successfully!")
    print(f"Horizon: {args.horizon} | Action: {args.action} | Model: {args.model}")
    print(f"Entry: ${entry:,.2f} | SL: ${sl:,.2f} | TP1: ${tp1:,.2f} | TP2: ${tp2:,.2f} (R:R {rr}:1)")
    print(f"Confidence: {float(args.confidence)*100:.0f}%")
    print(f"Thesis: {args.thesis}")
    print(f"Invalidation: {args.invalidation}")


def cmd_trade_open(args):
    """Opens a PAPER or LIVE_SPOT trade."""
    trade_id = open_trade({
        "signal_id": args.signal_id,
        "trade_type": args.type,
        "horizon": args.horizon,
        "model_name": args.model,
        "entry_price": float(args.entry),
        "size_usd": float(args.size),
        "stop_loss": float(args.sl),
        "tp1": float(args.tp1),
        "tp2": float(args.tp2)
    })
    print(f"🚀 Trade #{trade_id} [{args.type} - {args.horizon}] Opened at ${float(args.entry):,.2f}")
    print(f"Size: ${float(args.size):,.2f} | SL: ${float(args.sl):,.2f} | TP1: ${float(args.tp1):,.2f} | TP2: ${float(args.tp2):,.2f}")


def cmd_trade_close(args):
    """Manually closes a trade."""
    res = close_trade(int(args.id), float(args.exit_price), status="CLOSED_MANUAL")
    print(f"🛑 Trade #{res['trade_id']} Closed at ${res['exit_price']:,.2f}")
    print(f"PnL: ${res['pnl_usd']:+,.2f} ({res['pnl_pct']:+.2f}%)")
    print("Action Required: Conduct post-mortem review via 'btc_cli.py journal postmortem'")


def cmd_evaluate(args):
    """Evaluates all open trades and checks triggers."""
    res = evaluate_open_trades()
    print(f"=== REAL-TIME TRADE EVALUATION [{res['timestamp'][:19]}] ===")
    print(f"Current BTC Spot Price: ${res['current_btc_price']:,.2f}")
    print(f"Active Trades: {res['open_trades_count']}")

    if res.get("guardian_alerts"):
        print("\n--- 🛡 ACTIVE POSITION GUARDIAN ALERTS ---")
        for g in res["guardian_alerts"]:
            print(g)

    if res.get("actions_taken"):
        print("\n--- TRIGGER EVENTS ---")
        for a in res["actions_taken"]:
            print(f"⚡ {a}")

    if res.get("trades"):
        print("\n--- TRADE STATUSES ---")
        for t in res["trades"]:
            print(f"#{t['id']} [{t['trade_type']}|{t['horizon']}] PnL: ${t['pnl_usd']:+,.2f} ({t['pnl_pct']:+.2f}%) | Peak (MFE): +{t['mfe_pct']:.2f}% | Max Dip (MAE): {t['mae_pct']:.2f}% | Status: {t['status']}")

    if res.get("pending_postmortems"):
        print("\n--- PENDING POST-MORTEMS ---")
        for p in res["pending_postmortems"]:
            print(f"Trade #{p['id']} [{p['model_name']}] ended with {p['status']} ({p['pnl_pct']:+.2f}%) -> Needs Post-Mortem")


def cmd_postmortem(args):
    """Records a detailed post-mortem and executes a course-correction rule."""
    pm_id = add_postmortem({
        "trade_id": int(args.trade_id),
        "model_name": args.model,
        "outcome": args.outcome,
        "what_worked": args.worked,
        "what_failed": args.failed,
        "root_cause_category": args.cause,
        "lesson_learned": args.lesson,
        "course_correction_rule": args.rule
    })
    print(f"📝 Post-Mortem #{pm_id} Logged for Trade #{args.trade_id} [{args.outcome}]")
    print(f"Root Cause: {args.cause}")
    print(f"Lesson Learned: {args.lesson}")
    if args.rule:
        print(f"🎯 Course Correction Rule Added to Active Strategy: \"{args.rule}\"")


def cmd_journal_summary(args):
    """Displays overall trading statistics and model leaderboard."""
    summary = get_trading_journal_summary()
    leaderboard = get_models_leaderboard()

    print("=== BTC TRADING JOURNAL & LEADERBOARD SUMMARY ===")
    print(f"Total Completed Trades: {summary['total_trades']}")
    print(f"Win Rate: {summary['win_rate_pct']}% ({summary.get('win_count',0)} W / {summary.get('loss_count',0)} L)")
    print(f"Total Realized PnL: ${summary['total_pnl_usd']:+,.2f}")
    print(f"Profit Factor: {summary['profit_factor']}")
    print(f"Mathematical Expectancy: {summary['expectancy_pct']:+.2f}% per trade")

    if leaderboard:
        print("\n--- MODEL LEADERBOARD (WHO TRADES BEST?) ---")
        for m in leaderboard:
            print(f"• {m['model_name']:<22} | WinRate: {m['win_rate_pct']:<5.1f}% | PnL: ${m['total_pnl_usd']:+>9,.2f} | Trades: {m['total_trades']}")

    if summary["postmortems"]:
        print("\n--- RECENT POST-MORTEMS (LAST 5) ---")
        for pm in summary["postmortems"][:5]:
            print(f"Trade #{pm['trade_id']} [{pm['outcome']} | {pm['pnl_pct']:+.2f}%]: {pm['lesson_learned']} (Rule: {pm.get('course_correction_rule','None')})")


def cmd_course(args):
    """Course correction and rules management."""
    if args.subcommand == "list":
        rules = get_all_rules()
        print("=== STRATEGY RULES & COURSE CORRECTIONS ===")
        for r in rules:
            status = "🟢 ACTIVE" if r["is_active"] else "⚪ INACTIVE"
            print(f"[{r['category']:<12}] {r['rule_key']:<30} {status}")
            print(f"  └ {r['description']}")
            print(f"  └ Values: {r['value_json']}")
    elif args.subcommand == "toggle":
        set_rule_status(args.key, args.state == "on")
        print(f"Rule '{args.key}' set to: {args.state.upper()}")
    elif args.subcommand == "set-weight":
        set_weight_component(args.horizon, args.component, int(args.weight))
        print(f"Updated {args.horizon} weight: {args.component} = {args.weight}")
    elif args.subcommand == "add-rule":
        val_dict = json.loads(args.value) if args.value.startswith("{") else {"rule": args.value}
        add_custom_rule(args.category, args.key, args.description, val_dict)
        print(f"Custom Rule '{args.key}' added successfully.")


def cmd_reset_test_data(args):
    """Resets all test trades, signals, and leaderboard metrics."""
    reset_test_data()
    print("🧹 All test trades, signals, and leaderboard stats have been reset to a clean state.")


def format_telegram_report() -> str:
    """Constructs a comprehensive, institutional-grade Telegram Markdown report."""
    spot = get_binance_spot_data()
    market = get_btc_full_market_data()
    tf_data = {
        "15m": analyze_timeframe(get_klines("15m", 250)),
        "1h": analyze_timeframe(get_klines("1h", 250)),
        "4h": analyze_timeframe(get_klines("4h", 250)),
        "1d": analyze_timeframe(get_klines("1d", 250)),
        "1w": analyze_timeframe(get_klines("1w", 250)),
    }
    levels = get_key_structural_levels(
        get_klines("1d", 10),
        get_klines("1w", 10),
        get_klines("1h", 120),
        spot["price"]
    )
    intra, swing, details = compute_confluence_scores(tf_data, market)
    journal = get_trading_journal_summary()
    eval_res = evaluate_open_trades()

    tg_msg = f"""
🟠 *BTC 360° SPOT INTELLIGENCE REPORT*
📅 {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')} | Session: `{levels['active_session']}`

💰 *Spot Price:* `${spot['price']:,.2f}` (24h: `{spot['price_change_pct_24h']:+.2f}%`)
🎯 *24h Taker CVD Buy:* `{spot['taker_buy_ratio']*100:.1f}%`
🏛 *Coinbase Premium:* `{market['coinbase']['coinbase_premium_pct']:+.4f}%` ({market['coinbase']['regime']})
⚡ *Perp Funding:* `{market['perps']['funding_rate_pct']:+.4f}%` ({market['perps']['funding_state']})
📊 *OI 24h Delta:* `{market['perps']['oi_change_24h_pct']:+.2f}%` | Basis: `{market['perps']['perp_basis_pct']:+.4f}%` [{market['perps']['leverage_state']}]
⛏ *Hashrate:* `{market['onchain']['hashrate_eh']} EH/s` | Hash Ribbon: *[{market['onchain']['hash_ribbon_state']}]*
📐 *Diff Adj:* `{market['onchain']['difficulty_change_est_pct']:+.2f}%` | Mempool: `{market['onchain']['mempool_fastest_fee']} sat/vB`
🌍 *Macro:* BTC.D `{market['macro']['btc_dominance_pct']}%` | Gold `${market['macro']['gold_price']:,.2f}` | DXY Proxy `{market['macro']['dxy_proxy_change_24h_pct']:+.2f}%`
🧱 *Orderbook Imbalance:* `{market['orderbook']['imbalance']:+.3f}` | Fear & Greed: `{market['onchain']['fear_greed_val']}/100`

🎯 *Confluence Scores:*
• *Intraday (15m/1h):* `{intra:+.1f}` [{details['intraday']['bias']}]
• *Swing (4h/1D):* `{swing:+.1f}` [{details['swing']['bias']}]

📈 *Multi-TF Trends & Divergences:*
• 15m: `{tf_data['15m'].get('trend')}` (RSI: `{tf_data['15m'].get('rsi')}`, Div: `{tf_data['15m'].get('divergence')}`)
• 1h:  `{tf_data['1h'].get('trend')}` (RSI: `{tf_data['1h'].get('rsi')}`, Div: `{tf_data['1h'].get('divergence')}`)
• 4h:  `{tf_data['4h'].get('trend')}` (RSI: `{tf_data['4h'].get('rsi')}`, Div: `{tf_data['4h'].get('divergence')}`)
• 1D:  `{tf_data['1d'].get('trend')}` (RSI: `{tf_data['1d'].get('rsi')}`, Div: `{tf_data['1d'].get('divergence')}`)
• 1W:  `{tf_data['1w'].get('trend')}` (RSI: `{tf_data['1w'].get('rsi')}`)

🧱 *Key Structural Levels & CME Gap:*
• CME Friday Close: `${levels['cme_close']:,.0f}` (Gap: `{levels['cme_gap_pct']:+.2f}%`)
• PDH: `${levels['pdh']:,.0f}` | PDL: `${levels['pdl']:,.0f}`
• PWH: `${levels['pwh']:,.0f}` | PWL: `${levels['pwl']:,.0f}`
"""

    if eval_res.get("guardian_alerts"):
        tg_msg += "\n🛡 *Active Guardian Alerts:*\n"
        for alert in eval_res["guardian_alerts"][:3]:
            tg_msg += f"• {alert}\n"

    tg_msg += f"""
📓 *Journal Stats:*
• Win Rate: `{journal['win_rate_pct']}%` | PnL: `${journal['total_pnl_usd']:+,.2f}` | Closed: `{journal['total_trades']}`
"""
    return tg_msg.strip()


def cmd_report(args):
    """Generates a Telegram-ready report and prints it."""
    msg = format_telegram_report()
    print(msg)


def main():
    init_db()
    parser = argparse.ArgumentParser(description="BTC Spot Intelligence CLI for Hermes Agent")
    subparsers = parser.add_subparsers(dest="command", required=True)

    # brief
    p_brief = subparsers.add_parser("brief", help="Get token-efficient BTC market analysis brief")
    p_brief.add_argument("--format", choices=["text", "json"], default="text", help="Output format")
    p_brief.add_argument("--mode", choices=["all", "intraday", "swing"], default="all", help="Analysis mode")
    p_brief.set_defaults(func=cmd_brief)

    # signal
    p_sig = subparsers.add_parser("signal", help="Signal management")
    sig_subs = p_sig.add_subparsers(dest="subcommand", required=True)
    p_sig_add = sig_subs.add_parser("add", help="Add new signal")
    p_sig_add.add_argument("--horizon", required=True, choices=["INTRADAY", "SWING"])
    p_sig_add.add_argument("--action", required=True, choices=["BUY", "SELL", "WAIT"])
    p_sig_add.add_argument("--entry", required=True, type=float)
    p_sig_add.add_argument("--sl", required=True, type=float)
    p_sig_add.add_argument("--tp1", required=True, type=float)
    p_sig_add.add_argument("--tp2", required=True, type=float)
    p_sig_add.add_argument("--confidence", required=True, type=float)
    p_sig_add.add_argument("--model", default="Gemini 3.8 Flash")
    p_sig_add.add_argument("--thesis", required=True)
    p_sig_add.add_argument("--invalidation", required=True)
    p_sig_add.add_argument("--snapshot-id", type=int)
    p_sig_add.set_defaults(func=cmd_signal_add)

    # trade
    p_trade = subparsers.add_parser("trade", help="Trade execution and management")
    t_subs = p_trade.add_subparsers(dest="subcommand", required=True)
    p_t_open = t_subs.add_parser("open", help="Open a trade")
    p_t_open.add_argument("--type", choices=["PAPER", "LIVE_SPOT"], default="PAPER")
    p_t_open.add_argument("--horizon", choices=["INTRADAY", "SWING"], default="SWING")
    p_t_open.add_argument("--entry", required=True, type=float)
    p_t_open.add_argument("--size", type=float, default=1000.0)
    p_t_open.add_argument("--sl", required=True, type=float)
    p_t_open.add_argument("--tp1", required=True, type=float)
    p_t_open.add_argument("--tp2", required=True, type=float)
    p_t_open.add_argument("--model", default="Manual")
    p_t_open.add_argument("--signal-id", type=int)
    p_t_open.set_defaults(func=cmd_trade_open)

    p_t_close = t_subs.add_parser("close", help="Close a trade")
    p_t_close.add_argument("--id", required=True, type=int)
    p_t_close.add_argument("--exit-price", required=True, type=float)
    p_t_close.add_argument("--reason", default="Manual close")
    p_t_close.set_defaults(func=cmd_trade_close)

    # evaluate
    p_eval = subparsers.add_parser("evaluate", help="Real-time evaluation of all trades")
    p_eval.set_defaults(func=cmd_evaluate)

    # journal
    p_jour = subparsers.add_parser("journal", help="Trading journal and post-mortem reviews")
    j_subs = p_jour.add_subparsers(dest="subcommand", required=True)
    p_pm = j_subs.add_parser("postmortem", help="Record post-mortem for closed trade")
    p_pm.add_argument("--trade-id", required=True, type=int)
    p_pm.add_argument("--outcome", required=True, choices=["WIN", "LOSS", "BREAKEVEN"])
    p_pm.add_argument("--model", default="Gemini 3.8 Flash")
    p_pm.add_argument("--worked", required=True)
    p_pm.add_argument("--failed", required=True)
    p_pm.add_argument("--cause", required=True, choices=[
        "PERFECT_CONFLUENCE", "PREMATURE_ENTRY", "BAD_SL",
        "MISSED_FUNDING_SPIKE", "IGNORED_ORDERBOOK_WALL", "FOMO_NEWS",
        "CHOPPY_REGIME", "EXECUTION_SLIPPAGE", "OTHER"
    ])
    p_pm.add_argument("--lesson", required=True)
    p_pm.add_argument("--rule", default="")
    p_pm.set_defaults(func=cmd_postmortem)

    p_summary = j_subs.add_parser("summary", help="Show trading journal and leaderboard")
    p_summary.set_defaults(func=cmd_journal_summary)

    # course
    p_course = subparsers.add_parser("course", help="Course correction and strategy rules")
    c_subs = p_course.add_subparsers(dest="subcommand", required=True)
    p_c_list = c_subs.add_parser("list", help="List strategy rules")
    p_c_list.set_defaults(func=cmd_course)

    p_c_tog = c_subs.add_parser("toggle", help="Toggle rule state")
    p_c_tog.add_argument("--key", required=True)
    p_c_tog.add_argument("--state", required=True, choices=["on", "off"])
    p_c_tog.set_defaults(func=cmd_course)

    p_c_weight = c_subs.add_parser("set-weight", help="Set weight for component")
    p_c_weight.add_argument("--horizon", required=True, choices=["intraday", "swing"])
    p_c_weight.add_argument("--component", required=True)
    p_c_weight.add_argument("--weight", required=True, type=int)
    p_c_weight.set_defaults(func=cmd_course)

    p_c_add = c_subs.add_parser("add-rule", help="Add custom rule")
    p_c_add.add_argument("--category", required=True, choices=["WEIGHT", "FILTER", "GUARDRAIL", "LEARNED_RULE"])
    p_c_add.add_argument("--key", required=True)
    p_c_add.add_argument("--description", required=True)
    p_c_add.add_argument("--value", required=True)
    p_c_add.set_defaults(func=cmd_course)

    # reset-test-data
    p_reset = subparsers.add_parser("reset-test-data", help="Reset all test trades & signals")
    p_reset.set_defaults(func=cmd_reset_test_data)

    # report
    p_rep = subparsers.add_parser("report", help="Generate Telegram-ready report")
    p_rep.add_argument("--format", choices=["telegram", "json"], default="telegram")
    p_rep.set_defaults(func=cmd_report)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
