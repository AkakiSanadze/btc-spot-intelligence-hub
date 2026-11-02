/**
 * BTC Spot Intelligence Hub - Web Client Logic
 */

let currentSnapshot = null;

document.addEventListener("DOMContentLoaded", () => {
  setupTabs();
  setupDialogs();
  setupRefreshButtons();
  refreshAllData();

  setInterval(refreshAllData, 30000);
});

function setupTabs() {
  const tabs = document.querySelectorAll(".tab-btn");
  tabs.forEach((tab) => {
    tab.addEventListener("click", () => {
      tabs.forEach((t) => {
        t.classList.remove("active");
        t.setAttribute("aria-selected", "false");
      });
      document.querySelectorAll(".tab-pane").forEach((p) => p.classList.remove("active"));

      tab.classList.add("active");
      tab.setAttribute("aria-selected", "true");
      const targetId = tab.dataset.tab;
      const targetPane = document.getElementById(targetId);
      if (targetPane) targetPane.classList.add("active");

      if (targetId === "tab-signals") loadSignalsAndTrades();
      if (targetId === "tab-journal") loadJournal();
      if (targetId === "tab-leaderboard") loadLeaderboard();
      if (targetId === "tab-course") loadRules();
      if (targetId === "tab-telegram") loadTelegramPreview();
    });
  });
}

function setupDialogs() {
  const signalModal = document.getElementById("modal-signal");
  const tradeModal = document.getElementById("modal-trade");
  const pmModal = document.getElementById("modal-postmortem");
  const ruleModal = document.getElementById("modal-add-rule");

  document.getElementById("btn-open-signal-dialog")?.addEventListener("click", () => {
    if (currentSnapshot?.market?.spot?.price) {
      document.getElementById("sig-entry").value = currentSnapshot.market.spot.price;
      const atr15m = currentSnapshot.multi_tf?.["15m"]?.atr || 200;
      document.getElementById("sig-sl").value = (currentSnapshot.market.spot.price - atr15m * 1.5).toFixed(2);
      document.getElementById("sig-tp1").value = (currentSnapshot.market.spot.price + atr15m * 3.0).toFixed(2);
      document.getElementById("sig-tp2").value = (currentSnapshot.market.spot.price + atr15m * 5.0).toFixed(2);
    }
    signalModal.showModal();
  });

  document.getElementById("btn-open-trade-dialog")?.addEventListener("click", () => {
    if (currentSnapshot?.market?.spot?.price) {
      document.getElementById("trd-entry").value = currentSnapshot.market.spot.price;
      const atr15m = currentSnapshot.multi_tf?.["15m"]?.atr || 200;
      document.getElementById("trd-sl").value = (currentSnapshot.market.spot.price - atr15m * 1.5).toFixed(2);
      document.getElementById("trd-tp1").value = (currentSnapshot.market.spot.price + atr15m * 3.0).toFixed(2);
      document.getElementById("trd-tp2").value = (currentSnapshot.market.spot.price + atr15m * 5.0).toFixed(2);
    }
    tradeModal.showModal();
  });

  document.getElementById("btn-open-rule-dialog")?.addEventListener("click", () => {
    ruleModal.showModal();
  });

  // Modern Light-Dismiss fallback for Dialogs
  [signalModal, tradeModal, pmModal, ruleModal].forEach((dialog) => {
    if (!dialog) return;
    let pressedOutside = false;
    const isOutside = (e) => {
      const r = dialog.getBoundingClientRect();
      return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
    };
    dialog.addEventListener("pointerdown", (e) => {
      pressedOutside = isOutside(e);
    });
    dialog.addEventListener("pointerup", (e) => {
      if (pressedOutside && isOutside(e)) dialog.close();
      pressedOutside = false;
    });
  });

  // Forms
  document.getElementById("form-signal")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const payload = {
      horizon: document.getElementById("sig-horizon").value,
      action: document.getElementById("sig-action").value,
      entry_price: parseFloat(document.getElementById("sig-entry").value),
      stop_loss: parseFloat(document.getElementById("sig-sl").value),
      tp1: parseFloat(document.getElementById("sig-tp1").value),
      tp2: parseFloat(document.getElementById("sig-tp2").value),
      confidence: parseFloat(document.getElementById("sig-confidence").value),
      model_name: document.getElementById("sig-model").value,
      thesis: document.getElementById("sig-thesis").value,
      invalidation: document.getElementById("sig-invalidation").value
    };

    try {
      const res = await fetch("/api/signals", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      });
      const data = await res.json();
      if (data.success) {
        signalModal.close();
        loadSignalsAndTrades();
      }
    } catch (err) {
      alert("Failed saving signal: " + err);
    }
  });

  document.getElementById("form-trade")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const payload = {
      trade_type: document.getElementById("trd-type").value,
      horizon: document.getElementById("trd-horizon").value,
      entry_price: parseFloat(document.getElementById("trd-entry").value),
      size_usd: parseFloat(document.getElementById("trd-size").value),
      stop_loss: parseFloat(document.getElementById("trd-sl").value),
      tp1: parseFloat(document.getElementById("trd-tp1").value),
      tp2: parseFloat(document.getElementById("trd-tp2").value),
      model_name: document.getElementById("trd-model").value
    };

    try {
      const res = await fetch("/api/trades/open", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      });
      const data = await res.json();
      if (data.success) {
        tradeModal.close();
        loadSignalsAndTrades();
      }
    } catch (err) {
      alert("Failed opening trade: " + err);
    }
  });

  document.getElementById("form-postmortem")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const payload = {
      trade_id: parseInt(document.getElementById("pm-trade-id").value),
      outcome: document.getElementById("pm-outcome").value,
      root_cause_category: document.getElementById("pm-cause").value,
      what_worked: document.getElementById("pm-worked").value,
      what_failed: document.getElementById("pm-failed").value,
      lesson_learned: document.getElementById("pm-lesson").value,
      course_correction_rule: document.getElementById("pm-rule").value,
      model_name: "Hermes Agent"
    };

    try {
      const res = await fetch("/api/journal/postmortem", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      });
      const data = await res.json();
      if (data.success) {
        pmModal.close();
        loadJournal();
        loadSignalsAndTrades();
      }
    } catch (err) {
      alert("Failed logging post-mortem: " + err);
    }
  });

  document.getElementById("form-add-rule")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const payload = {
      category: document.getElementById("rule-category").value,
      rule_key: document.getElementById("rule-key").value.trim(),
      description: document.getElementById("rule-desc").value.trim(),
      value_dict: { rule: document.getElementById("rule-val").value.trim() }
    };

    try {
      const res = await fetch("/api/rules/add", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      });
      const data = await res.json();
      if (data.success) {
        ruleModal.close();
        loadRules();
      }
    } catch (err) {
      alert("Failed adding rule: " + err);
    }
  });
}

function setupRefreshButtons() {
  document.getElementById("btn-refresh-all")?.addEventListener("click", () => {
    refreshAllData();
  });

  document.getElementById("btn-eval-trades")?.addEventListener("click", async () => {
    try {
      const btn = document.getElementById("btn-eval-trades");
      btn.innerText = "Evaluating...";
      const res = await fetch("/api/trades/evaluate", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
      const data = await res.json();
      btn.innerText = "⚡ Evaluate Active Positions";
      loadSignalsAndTrades();

      // Show Guardian Alerts if any
      const banner = document.getElementById("guardian-alerts-banner");
      const text = document.getElementById("guardian-alerts-text");
      if (data.evaluation?.guardian_alerts?.length > 0) {
        banner.style.display = "block";
        text.innerHTML = data.evaluation.guardian_alerts.map((a) => `<div>${a}</div>`).join("");
      } else {
        banner.style.display = "none";
      }

      if (data.evaluation?.actions_taken?.length > 0) {
        alert("Actions Taken:\n" + data.evaluation.actions_taken.join("\n"));
      }
    } catch (err) {
      alert("Evaluation failed: " + err);
    }
  });

  document.getElementById("btn-reset-journal")?.addEventListener("click", async () => {
    if (confirm("Are you sure you want to reset all test trades and signals? This will clear the journal to a fresh 0 state.")) {
      try {
        const res = await fetch("/api/reset-test-data", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
        const data = await res.json();
        if (data.success) {
          alert("Journal and test records successfully reset!");
          loadJournal();
          loadSignalsAndTrades();
        }
      } catch (err) {
        alert("Reset failed: " + err);
      }
    }
  });

  document.getElementById("btn-copy-telegram")?.addEventListener("click", () => {
    const text = document.getElementById("telegram-preview-text")?.innerText;
    if (text) {
      navigator.clipboard.writeText(text);
      alert("Telegram report copied to clipboard!");
    }
  });
}

async function refreshAllData() {
  await loadMarketSnapshot();
  await loadSignalsAndTrades();
}

async function loadMarketSnapshot() {
  try {
    const res = await fetch("/api/snapshot");
    const data = await res.json();
    currentSnapshot = data;

    const spot = data.market.spot;
    const cb = data.market.coinbase;
    const perps = data.market.perps;
    const ob = data.market.orderbook;
    const onchain = data.market.onchain;
    const levels = data.key_levels;

    // Header stats
    const priceFormatted = `$${spot.price.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
    document.getElementById("hdr-price").innerText = priceFormatted;
    const changeElem = document.getElementById("hdr-change");
    changeElem.innerText = `${spot.price_change_pct_24h >= 0 ? "+" : ""}${spot.price_change_pct_24h.toFixed(2)}%`;
    changeElem.className = `badge ${spot.price_change_pct_24h >= 0 ? "badge-bullish" : "badge-bearish"}`;

    document.getElementById("hdr-cb-prem").innerText = `${cb.coinbase_premium_pct >= 0 ? "+" : ""}${cb.coinbase_premium_pct.toFixed(4)}%`;
    const cbRegimeBadge = document.getElementById("hdr-cb-regime");
    cbRegimeBadge.innerText = cb.regime.replace(/_/g, " ");
    cbRegimeBadge.className = `badge ${cb.coinbase_premium_pct > 0.01 ? "badge-bullish" : (cb.coinbase_premium_pct < -0.01 ? "badge-bearish" : "")}`;

    document.getElementById("hdr-funding").innerText = `${perps.funding_rate_pct >= 0 ? "+" : ""}${perps.funding_rate_pct.toFixed(4)}%`;
    document.getElementById("hdr-ls-ratio").innerText = perps.top_trader_ls_ratio || "1.00";

    if (levels) {
      document.getElementById("hdr-session").innerText = levels.active_session?.replace(/_/g, " ") || "--";
      document.getElementById("hdr-cme-gap").innerText = `${levels.cme_gap_pct >= 0 ? "+" : ""}${levels.cme_gap_pct?.toFixed(2) || "0.00"}%`;
    }

    // Confluence Score Cards
    renderScores(data.intraday_score, data.swing_score, data.score_details);

    // Institutional & On-Chain
    document.getElementById("radar-cb-prem").innerText = `${cb.coinbase_premium_pct >= 0 ? "+" : ""}${cb.coinbase_premium_pct.toFixed(4)}%`;
    document.getElementById("radar-cb-regime").innerText = cb.regime.replace(/_/g, " ");
    document.getElementById("radar-taker-ratio").innerText = `${(spot.taker_buy_ratio * 100).toFixed(1)}%`;
    document.getElementById("radar-mempool").innerText = `${onchain.mempool_fastest_fee} sat/vB`;
    document.getElementById("radar-stable-flow").innerText = `${onchain.stablecoin_delta_7d_pct >= 0 ? "+" : ""}${onchain.stablecoin_delta_7d_pct.toFixed(2)}%`;
    document.getElementById("radar-stable-mcap").innerText = `$${(onchain.stablecoin_mcap_usd / 1e9).toFixed(1)}B Total`;

    // Hashrate & Miner Ribbons
    document.getElementById("radar-hashrate").innerText = `${onchain.hashrate_eh?.toFixed(1) || "0.0"} EH/s`;
    const ribbonState = onchain.hash_ribbon_state || "UNKNOWN";
    const ribbonBadgeClass = ribbonState === "BULLISH_EXPANSION" ? "badge-bullish" : (ribbonState === "MINER_CAPITULATION" ? "badge-bearish" : "badge-neutral");
    document.getElementById("radar-hash-ribbon").innerHTML = `<span class="badge ${ribbonBadgeClass}">${ribbonState.replace(/_/g, " ")}</span>`;
    document.getElementById("radar-diff-est").innerText = `${onchain.diff_change_est_pct >= 0 ? "+" : ""}${onchain.diff_change_est_pct?.toFixed(2) || "0.00"}%`;
    document.getElementById("radar-miner-guard").innerText = ribbonState === "MINER_CAPITULATION" ? "⚠️ High Miner Sell Pressure" : (ribbonState === "RECOVERY" ? "🔄 Miner Capitulation Recovery" : "✅ Miners Healthy / Expanding");

    // Derivatives & Open Interest Delta
    document.getElementById("radar-oi-usd").innerText = `$${((perps.open_interest_usd || 0) / 1e9).toFixed(2)}B`;
    const oi24h = perps.open_interest_delta_24h_pct || 0;
    const oi4h = perps.open_interest_delta_4h_pct || 0;
    document.getElementById("radar-oi-24h").innerText = `${oi24h >= 0 ? "+" : ""}${oi24h.toFixed(2)}%`;
    document.getElementById("radar-oi-24h").style.color = oi24h >= 0 ? "var(--color-bullish)" : "var(--color-bearish)";
    document.getElementById("radar-oi-4h").innerText = `4h: ${oi4h >= 0 ? "+" : ""}${oi4h.toFixed(2)}%`;
    const perpBasis = perps.perp_basis_pct || 0;
    document.getElementById("radar-perp-basis").innerText = `${perpBasis >= 0 ? "+" : ""}${perpBasis.toFixed(3)}%`;
    const levRegime = perps.leverage_regime || "NORMAL_POSITIONING";
    const levBadgeClass = levRegime === "LEVERAGE_FLUSH_COMPLETED" ? "badge-bullish" : (levRegime === "OVERLEVERAGED_LONG_RISK" ? "badge-bearish" : "badge-neutral");
    document.getElementById("radar-leverage-regime").innerHTML = `<span class="badge ${levBadgeClass}">${levRegime.replace(/_/g, " ")}</span>`;

    // Macro & Cross-Asset
    const macro = data.market.macro || {};
    document.getElementById("radar-btc-dom").innerText = `${macro.btc_dominance_pct?.toFixed(2) || "0.00"}%`;
    document.getElementById("radar-gold-paxg").innerText = `$${macro.gold_paxg_usd?.toLocaleString(undefined, { minimumFractionDigits: 1, maximumFractionDigits: 1 }) || "0"}`;
    document.getElementById("radar-gold-change").innerText = `24h: ${macro.gold_change_24h_pct >= 0 ? "+" : ""}${macro.gold_change_24h_pct?.toFixed(2) || "0.00"}%`;
    document.getElementById("radar-dxy-proxy").innerText = `${macro.dxy_proxy_pct >= 0 ? "+" : ""}${macro.dxy_proxy_pct?.toFixed(2) || "0.00"}%`;
    const macroRegime = macro.macro_regime || "NEUTRAL_MACRO";
    const macroBadgeClass = macroRegime === "BULLISH_MACRO" ? "badge-bullish" : (macroRegime === "BEARISH_MACRO" ? "badge-bearish" : "badge-neutral");
    document.getElementById("radar-macro-regime").innerHTML = `<span class="badge ${macroBadgeClass}">${macroRegime.replace(/_/g, " ")}</span>`;
    document.getElementById("radar-eth-btc").innerText = `ETH/BTC: ${macro.eth_btc_ratio?.toFixed(5) || "0.00000"}`;

    // Global Session & CME Gap
    if (levels) {
      document.getElementById("radar-active-session").innerHTML = `<span class="badge badge-accent">${levels.active_session?.replace(/_/g, " ") || "--"}</span>`;
      document.getElementById("radar-session-desc").innerText = levels.session_description || "Session Hours & Dynamics";
      document.getElementById("radar-cme-close").innerText = `$${levels.cme_close?.toLocaleString() || "0"}`;
      document.getElementById("radar-cme-gap-val").innerText = `${levels.cme_gap_pct >= 0 ? "+" : ""}${levels.cme_gap_pct?.toFixed(2) || "0.00"}%`;
      document.getElementById("radar-cme-gap-usd").innerText = `${levels.cme_gap_usd >= 0 ? "+$" : "-$"}${Math.abs(levels.cme_gap_usd || 0).toLocaleString()} Gap`;
      const isGapOpen = Math.abs(levels.cme_gap_pct || 0) >= 0.3;
      document.getElementById("radar-cme-magnet").innerHTML = isGapOpen 
        ? `<span class="badge badge-neutral">OPEN GAP (${levels.cme_gap_pct >= 0 ? 'ABOVE' : 'BELOW'})</span>` 
        : `<span class="badge">CLOSED</span>`;
    }

    // Multi-Timeframe Table
    renderTimeframeTable(data.multi_tf);

    // Key Structural Levels
    if (levels) {
      document.getElementById("lvl-pdh").innerText = `$${levels.pdh.toLocaleString()}`;
      document.getElementById("lvl-pdl").innerText = `$${levels.pdl.toLocaleString()}`;
      document.getElementById("lvl-pwh").innerText = `$${levels.pwh.toLocaleString()}`;
      document.getElementById("lvl-pwl").innerText = `$${levels.pwl.toLocaleString()}`;
      document.getElementById("lvl-cme").innerText = levels.cme_close ? `$${levels.cme_close.toLocaleString()}` : "N/A";
    }

    // Orderbook Walls
    renderOrderbook(ob);

    // News
    renderNews(data.market.news);

  } catch (err) {
    console.error("Failed to load snapshot:", err);
  }
}

function renderScores(intra, swing, details) {
  const intraNum = document.getElementById("intraday-score-val");
  intraNum.innerText = `${intra >= 0 ? "+" : ""}${intra.toFixed(1)}`;
  const intraBias = document.getElementById("intraday-bias-val");
  intraBias.innerText = details.intraday.bias;
  intraBias.className = `score-bias ${details.intraday.bias === "BULLISH" ? "badge-bullish" : (details.intraday.bias === "BEARISH" ? "badge-bearish" : "")}`;
  const intraPct = Math.max(0, Math.min(100, (intra + 100) / 2));
  const intraBar = document.getElementById("intraday-bar");
  intraBar.style.width = `${intraPct}%`;
  intraBar.style.background = details.intraday.bias === "BULLISH" ? "var(--color-bullish)" : (details.intraday.bias === "BEARISH" ? "var(--color-bearish)" : "var(--color-neutral)");

  const swingNum = document.getElementById("swing-score-val");
  swingNum.innerText = `${swing >= 0 ? "+" : ""}${swing.toFixed(1)}`;
  const swingBias = document.getElementById("swing-bias-val");
  swingBias.innerText = details.swing.bias;
  swingBias.className = `score-bias ${details.swing.bias === "BULLISH" ? "badge-bullish" : (details.swing.bias === "BEARISH" ? "badge-bearish" : "")}`;
  const swingPct = Math.max(0, Math.min(100, (swing + 100) / 2));
  const swingBar = document.getElementById("swing-bar");
  swingBar.style.width = `${swingPct}%`;
  swingBar.style.background = details.swing.bias === "BULLISH" ? "var(--color-bullish)" : (details.swing.bias === "BEARISH" ? "var(--color-bearish)" : "var(--color-neutral)");
}

function renderTimeframeTable(tfData) {
  const tbody = document.getElementById("tf-table-body");
  if (!tbody || !tfData) return;

  const order = ["15m", "1h", "4h", "1d", "1w"];
  let html = "";

  order.forEach((tf) => {
    const d = tfData[tf];
    if (!d) return;

    const trendClass = d.trend?.includes("BULLISH") ? "color: var(--color-bullish);" : (d.trend?.includes("BEARISH") ? "color: var(--color-bearish);" : "color: var(--text-muted);");
    const rsiClass = d.rsi > 70 ? "color: var(--color-bearish);" : (d.rsi < 30 ? "color: var(--color-bullish);" : "");
    const squeezePill = d.bollinger?.squeeze ? `<span style="color:var(--color-neutral); font-weight:700;">SQUEEZE</span>` : `<span style="color:var(--text-sub);">Normal</span>`;

    const div = d.rsi_divergence || "NONE";
    let divPill = '<span style="color:var(--text-sub); font-size:0.75rem;">None</span>';
    if (div === "BULLISH_DIV") {
      divPill = '<span class="badge badge-bullish" style="font-size:0.7rem;">BULL DIV</span>';
    } else if (div === "BEARISH_DIV") {
      divPill = '<span class="badge badge-bearish" style="font-size:0.7rem;">BEAR DIV</span>';
    }

    html += `
      <tr>
        <td><strong>${tf.toUpperCase()}</strong></td>
        <td style="${trendClass}; font-weight: 600;">${d.trend?.replace(/_/g, " ") || "N/A"}</td>
        <td style="${rsiClass}">${d.rsi?.toFixed(1) || "-"}</td>
        <td>${divPill}</td>
        <td>$${d.vwap?.toLocaleString() || "-"}</td>
        <td>$${d.atr?.toLocaleString() || "0"}</td>
        <td>${squeezePill}</td>
      </tr>
    `;
  });

  tbody.innerHTML = html;
}

function renderOrderbook(ob) {
  if (!ob) return;
  document.getElementById("ob-imbalance-tag").innerText = `Imbalance: ${ob.imbalance >= 0 ? "+" : ""}${ob.imbalance.toFixed(3)}`;

  if (ob.major_bid_wall) {
    document.getElementById("ob-bid-price").innerText = `$${ob.major_bid_wall.price.toLocaleString()}`;
    document.getElementById("ob-bid-meta").innerText = `${ob.major_bid_wall.size_btc} BTC (${ob.major_bid_wall.distance_pct >= 0 ? "+" : ""}${ob.major_bid_wall.distance_pct}%)`;
  }
  if (ob.major_ask_wall) {
    document.getElementById("ob-ask-price").innerText = `$${ob.major_ask_wall.price.toLocaleString()}`;
    document.getElementById("ob-ask-meta").innerText = `${ob.major_ask_wall.size_btc} BTC (${ob.major_ask_wall.distance_pct >= 0 ? "+" : ""}${ob.major_ask_wall.distance_pct}%)`;
  }

  const container = document.getElementById("top-walls-container");
  if (container && ob.walls) {
    container.innerHTML = ob.walls.map((w) => `
      <div class="wall-row-pill">
        <span style="color: ${w.side.includes('BID') ? 'var(--color-bullish)' : 'var(--color-bearish)'}">
          ${w.side.includes('BID') ? '🟢 BID' : '🔴 ASK'} $${w.price.toLocaleString()}
        </span>
        <span style="color: var(--text-muted);">${w.size_btc} BTC (${w.dist_pct >= 0 ? '+' : ''}${w.dist_pct}%)</span>
      </div>
    `).join("");
  }
}

function renderNews(news) {
  const container = document.getElementById("radar-news-list");
  if (!container || !news || news.length === 0) return;

  container.innerHTML = news.map((n) => `
    <div class="news-item">
      <a href="${n.link}" target="_blank" rel="noopener" class="news-title">${n.title}</a>
      <div class="news-meta">
        <span class="badge ${n.sentiment_hint === 'BULLISH' ? 'badge-bullish' : (n.sentiment_hint === 'BEARISH' ? 'badge-bearish' : '')}">
          ${n.sentiment_hint}
        </span>
        <span style="margin-left: 0.5rem;">${n.published}</span>
      </div>
    </div>
  `).join("");
}

async function loadSignalsAndTrades() {
  try {
    const resTrades = await fetch("/api/trades");
    const tradesData = await resTrades.json();
    renderActiveTrades(tradesData.open);
    renderClosedTrades(tradesData.closed);

    const badge = document.getElementById("active-trades-badge");
    if (badge) badge.innerText = tradesData.open.length;

    const resSignals = await fetch("/api/signals");
    const signals = await resSignals.json();
    renderSignalsGrid(signals);

  } catch (err) {
    console.error("Failed loading signals/trades:", err);
  }
}

function renderActiveTrades(trades) {
  const tbody = document.getElementById("active-trades-body");
  if (!tbody) return;

  if (!trades || trades.length === 0) {
    tbody.innerHTML = `<tr><td colspan="12" class="empty-td">No open positions. Ready to test new signals.</td></tr>`;
    return;
  }

  tbody.innerHTML = trades.map((t) => {
    const pnlClass = t.pnl_pct >= 0 ? "color: var(--color-bullish);" : "color: var(--color-bearish);";
    return `
      <tr>
        <td>#${t.id}</td>
        <td><span class="badge ${t.trade_type === 'LIVE_SPOT' ? 'badge-bullish' : ''}">${t.trade_type}</span></td>
        <td><strong>${t.horizon}</strong></td>
        <td>${t.model_name}</td>
        <td>$${t.entry_price.toLocaleString()}</td>
        <td><strong>$${(t.current_price || t.entry_price).toLocaleString()}</strong></td>
        <td style="color: var(--color-bearish);">$${t.stop_loss.toLocaleString()}</td>
        <td style="color: var(--color-bullish);">$${t.tp1.toLocaleString()}</td>
        <td style="${pnlClass} font-weight: 700;">
          ${t.pnl_pct >= 0 ? "+" : ""}${t.pnl_pct?.toFixed(2) || "0.00"}% ($${t.pnl_usd >= 0 ? "+" : ""}${t.pnl_usd?.toFixed(2) || "0.00"})
        </td>
        <td style="color: var(--color-bullish);">+${t.mfe_pct?.toFixed(2) || "0.00"}%</td>
        <td style="color: var(--color-bearish);">${t.mae_pct?.toFixed(2) || "0.00"}%</td>
        <td>
          <button class="btn btn-outline btn-sm" onclick="promptCloseTrade(${t.id}, ${t.current_price || t.entry_price}, '${t.model_name}')">
            Close
          </button>
        </td>
      </tr>
    `;
  }).join("");
}

function renderClosedTrades(trades) {
  const tbody = document.getElementById("closed-trades-body");
  if (!tbody) return;

  if (!trades || trades.length === 0) {
    tbody.innerHTML = `<tr><td colspan="11" class="empty-td">No closed trades yet.</td></tr>`;
    return;
  }

  tbody.innerHTML = trades.map((t) => {
    const pnlClass = t.pnl_pct >= 0 ? "color: var(--color-bullish);" : "color: var(--color-bearish);";
    const pmButton = t.needs_postmortem
      ? `<button class="btn btn-accent btn-sm" onclick="openPostmortemModal(${t.id}, '${t.pnl_pct >= 0 ? 'WIN' : 'LOSS'}', '${t.model_name}')">Review</button>`
      : `<span style="color: var(--text-sub); font-size: 0.75rem;">Done</span>`;

    return `
      <tr>
        <td>#${t.id}</td>
        <td><span class="badge">${t.trade_type}</span></td>
        <td>${t.model_name}</td>
        <td>$${t.entry_price.toLocaleString()}</td>
        <td>$${t.exit_price?.toLocaleString() || "-"}</td>
        <td style="${pnlClass}">${t.pnl_usd >= 0 ? "+" : ""}$${t.pnl_usd?.toFixed(2) || "0.00"}</td>
        <td style="${pnlClass} font-weight:700;">${t.pnl_pct >= 0 ? "+" : ""}${t.pnl_pct?.toFixed(2) || "0.00"}%</td>
        <td>+${t.mfe_pct?.toFixed(2) || "0.00"}%</td>
        <td>${t.mae_pct?.toFixed(2) || "0.00"}%</td>
        <td><span class="badge">${t.status}</span></td>
        <td>${pmButton}</td>
      </tr>
    `;
  }).join("");
}

function renderSignalsGrid(signals) {
  const container = document.getElementById("signals-grid-container");
  if (!container) return;

  if (!signals || signals.length === 0) {
    container.innerHTML = `<p class="empty-state">No signals generated yet. Click '+ New Signal' or ask Hermes Agent via CLI.</p>`;
    return;
  }

  container.innerHTML = signals.map((s) => `
    <div class="signal-card">
      <div class="signal-header">
        <span class="signal-badge ${s.action === 'BUY' ? 'badge-bullish' : (s.action === 'SELL' ? 'badge-bearish' : '')}">
          ${s.action} ${s.horizon}
        </span>
        <span style="font-size: 0.75rem; color: var(--text-sub); font-family: var(--font-mono);">${s.model_name} (${(s.confidence * 100).toFixed(0)}%)</span>
      </div>

      <div class="signal-levels">
        <div><span class="level-label">Entry</span>$${s.entry_price.toLocaleString()}</div>
        <div style="color: var(--color-bearish);"><span class="level-label">Stop</span>$${s.stop_loss.toLocaleString()}</div>
        <div style="color: var(--color-bullish);"><span class="level-label">TP 1</span>$${s.tp1.toLocaleString()}</div>
        <div style="color: var(--color-bullish);"><span class="level-label">TP 2</span>$${s.tp2.toLocaleString()}</div>
      </div>

      <p class="signal-thesis"><strong>Thesis:</strong> ${s.thesis}</p>
      <p class="signal-thesis" style="color: var(--text-sub);"><strong>Invalidation:</strong> ${s.invalidation}</p>

      <div class="signal-actions">
        <button class="btn btn-outline btn-sm" onclick="quickOpenTrade(${s.id}, 'PAPER', '${s.horizon}', ${s.entry_price}, ${s.stop_loss}, ${s.tp1}, ${s.tp2}, '${s.model_name}')">
          🧪 Test as Paper Trade
        </button>
        <button class="btn btn-accent btn-sm" onclick="quickOpenTrade(${s.id}, 'LIVE_SPOT', '${s.horizon}', ${s.entry_price}, ${s.stop_loss}, ${s.tp1}, ${s.tp2}, '${s.model_name}')">
          🚀 Live Spot Trade
        </button>
      </div>
    </div>
  `).join("");
}

async function quickOpenTrade(signalId, tradeType, horizon, entry, sl, tp1, tp2, model) {
  try {
    const res = await fetch("/api/trades/open", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        signal_id: signalId,
        trade_type: tradeType,
        horizon: horizon,
        entry_price: entry,
        size_usd: 1000.0,
        stop_loss: sl,
        tp1: tp1,
        tp2: tp2,
        model_name: model
      })
    });
    const data = await res.json();
    if (data.success) {
      alert(`Trade #${data.trade_id} [${tradeType}] Opened Successfully!`);
      loadSignalsAndTrades();
    }
  } catch (err) {
    alert("Error opening trade: " + err);
  }
}

async function promptCloseTrade(tradeId, currentPrice, modelName) {
  const exitPrice = prompt(`Enter exit price for Trade #${tradeId}:`, currentPrice.toFixed(2));
  if (!exitPrice) return;

  try {
    const res = await fetch("/api/trades/close", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        trade_id: tradeId,
        exit_price: parseFloat(exitPrice),
        status: "CLOSED_MANUAL"
      })
    });
    const data = await res.json();
    if (data.success) {
      openPostmortemModal(tradeId, data.result.pnl_pct >= 0 ? "WIN" : "LOSS", modelName);
      loadSignalsAndTrades();
    }
  } catch (err) {
    alert("Failed closing trade: " + err);
  }
}

function openPostmortemModal(tradeId, defaultOutcome, modelName) {
  document.getElementById("pm-trade-id").value = tradeId;
  document.getElementById("pm-outcome").value = defaultOutcome;
  const pmModal = document.getElementById("modal-postmortem");
  if (pmModal) pmModal.showModal();
}

async function loadJournal() {
  try {
    const res = await fetch("/api/journal");
    const data = await res.json();
    const summary = data.summary;

    document.getElementById("jnl-total-trades").innerText = summary.total_trades;
    document.getElementById("jnl-win-rate").innerText = `${summary.win_rate_pct}%`;
    document.getElementById("jnl-pnl").innerText = `$${summary.total_pnl_usd.toLocaleString(undefined, { minimumFractionDigits: 2 })}`;
    document.getElementById("jnl-pnl").style.color = summary.total_pnl_usd >= 0 ? "var(--color-bullish)" : "var(--color-bearish)";
    document.getElementById("jnl-profit-factor").innerText = summary.profit_factor;
    document.getElementById("jnl-expectancy").innerText = `${summary.expectancy_pct >= 0 ? "+" : ""}${summary.expectancy_pct}%`;

    const pmContainer = document.getElementById("postmortems-container");
    if (!pmContainer) return;

    if (!summary.postmortems || summary.postmortems.length === 0) {
      pmContainer.innerHTML = `<p class="empty-state">No post-mortems logged yet. Close a trade to record its review.</p>`;
      return;
    }

    pmContainer.innerHTML = summary.postmortems.map((pm) => `
      <div class="postmortem-card ${pm.outcome.toLowerCase()}">
        <div class="pm-header">
          <strong>Trade #${pm.trade_id} [${pm.outcome}] | Model: ${pm.model_name}</strong>
          <span style="font-family: var(--font-mono); color: ${pm.pnl_pct >= 0 ? 'var(--color-bullish)' : 'var(--color-bearish)'}">
            ${pm.pnl_pct >= 0 ? '+' : ''}${pm.pnl_pct?.toFixed(2)}% ($${pm.pnl_usd >= 0 ? '+' : ''}${pm.pnl_usd?.toFixed(2)})
          </span>
        </div>
        <div class="pm-body">
          <p><strong>Root Cause:</strong> <span class="badge">${pm.root_cause_category}</span></p>
          <p><strong>What Worked:</strong> ${pm.what_worked}</p>
          <p><strong>What Failed:</strong> ${pm.what_failed}</p>
          <p><strong>Lesson Learned:</strong> ${pm.lesson_learned}</p>
          ${pm.course_correction_rule ? `<div class="pm-rule-pill">🎯 <strong>New Learned Rule:</strong> ${pm.course_correction_rule}</div>` : ''}
        </div>
      </div>
    `).join("");

  } catch (err) {
    console.error("Failed loading journal:", err);
  }
}

async function loadLeaderboard() {
  try {
    const res = await fetch("/api/journal");
    const data = await res.json();
    const leaderboard = data.leaderboard;
    const tbody = document.getElementById("leaderboard-body");
    if (!tbody) return;

    if (!leaderboard || leaderboard.length === 0) {
      tbody.innerHTML = `<tr><td colspan="8" class="empty-td">No model trades recorded yet.</td></tr>`;
      return;
    }

    tbody.innerHTML = leaderboard.map((m, idx) => `
      <tr>
        <td>#${idx + 1}</td>
        <td><strong>${m.model_name}</strong></td>
        <td>${m.total_signals}</td>
        <td>${m.total_trades}</td>
        <td style="color: var(--color-bullish);">${m.wins}</td>
        <td style="color: var(--color-bearish);">${m.losses}</td>
        <td style="font-weight: 700;">${m.win_rate_pct}%</td>
        <td style="color: ${m.total_pnl_usd >= 0 ? 'var(--color-bullish)' : 'var(--color-bearish)'}; font-weight: 700;">
          ${m.total_pnl_usd >= 0 ? '+' : ''}$${m.total_pnl_usd.toLocaleString(undefined, { minimumFractionDigits: 2 })}
        </td>
      </tr>
    `).join("");

  } catch (err) {
    console.error("Failed loading leaderboard:", err);
  }
}

async function loadRules() {
  try {
    const res = await fetch("/api/rules");
    const rules = await res.json();
    const container = document.getElementById("rules-container");
    if (!container) return;

    container.innerHTML = rules.map((r) => `
      <div class="rule-item">
        <div class="rule-info">
          <h4>[${r.category}] ${r.description}</h4>
          <p>Key: <code>${r.rule_key}</code> | Config: <code>${r.value_json}</code></p>
        </div>
        <div>
          <button class="btn ${r.is_active ? 'btn-primary' : 'btn-outline'} btn-sm" onclick="toggleRule('${r.rule_key}', ${r.is_active ? 0 : 1})">
            ${r.is_active ? 'Active' : 'Disabled'}
          </button>
        </div>
      </div>
    `).join("");

  } catch (err) {
    console.error("Failed loading rules:", err);
  }
}

async function toggleRule(ruleKey, newState) {
  try {
    await fetch("/api/rules/toggle", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ rule_key: ruleKey, is_active: newState })
    });
    loadRules();
  } catch (err) {
    alert("Failed toggling rule: " + err);
  }
}

async function loadTelegramPreview() {
  try {
    const res = await fetch("/api/telegram-preview");
    const data = await res.json();
    const box = document.getElementById("telegram-preview-text");
    if (box) box.innerText = data.telegram_text;
  } catch (err) {
    console.error("Failed loading telegram preview:", err);
  }
}
