const SOURCE_COLUMNS = [
  ["google_takeout", "Google Takeout"],
  ["gemx_live", "GemX Live"],
  ["gemx_harvest", "GemX Harvest"],
  ["canonical", "Merged Canonical"],
];

/** Format integer counts compactly with locale grouping. */
function fmtNum(val) {
  return Number(val || 0).toLocaleString();
}

/** Format USD amounts cleanly to 2 or 4 decimal places. */
function fmtUsd(val, decimals = 2) {
  return "$" + Number(val || 0).toFixed(decimals);
}

/** Format stopwatch and thought latency fields for a single source snapshot. */
function fmtStopwatch(snap) {
  if (!snap) return "-";
  const parts = [];
  if (snap.ttft_ms != null) parts.push("ttft " + (snap.ttft_ms / 1000).toFixed(2) + "s");
  if (snap.stream_ms != null) parts.push("stream " + (snap.stream_ms / 1000).toFixed(2) + "s");
  if (snap.turn_wall_ms != null) parts.push("wall " + (snap.turn_wall_ms / 1000).toFixed(2) + "s");
  if (snap.thought_duration_sec != null) {
    parts.push("thought " + Number(snap.thought_duration_sec).toFixed(1) + "s");
  }
  return parts.length ? parts.join(" | ") : "-";
}

/** Build a labeled horizontal percentage bar row using textContent-only DOM nodes. */
function buildCoverageBar(makeEl, label, count, total, detailText) {
  const pct = total > 0 ? Math.min(100, Math.round((1000 * count) / total) / 10) : 0;
  const row = makeEl("div", "cov-row");
  const top = makeEl("div", "row-between");
  top.appendChild(makeEl("strong", "", label));
  top.appendChild(makeEl("span", "muted", fmtNum(count) + " / " + fmtNum(total) + " (" + pct + "%)" + (detailText ? " - " + detailText : "")));
  row.appendChild(top);
  const track = makeEl("div", "cov-track");
  const fill = makeEl("div", "cov-fill");
  fill.style.width = pct + "%";
  track.appendChild(fill);
  row.appendChild(track);
  return row;
}

/** Construct the static overview and 4-way drilldown DOM containers inside #panel-chats. */
export function mountChatInspector(ctx) {
  const panel = document.getElementById("panel-chats");
  if (!panel || document.getElementById("chat-db-overview-root")) return;
  const { makeEl } = ctx;

  const root = makeEl("div", "inspector-stack");
  root.id = "chat-db-overview-root";

  const ovCard = makeEl("div", "card");
  const ovTop = makeEl("div", "toolbar");
  ovTop.appendChild(makeEl("strong", "", "Chat Database Summary"));
  const acctIn = makeEl("input");
  acctIn.id = "ov-account";
  acctIn.placeholder = "Account (optional)";
  const provSel = makeEl("select");
  provSel.id = "ov-provider";
  ["all", "gemini", "claude", "chatgpt", "grok"].forEach((p) => {
    const opt = makeEl("option", "", p === "all" ? "All Providers" : p);
    opt.value = p;
    provSel.appendChild(opt);
  });
  const btnOv = makeEl("button", "", "Refresh Summary");
  btnOv.type = "button";
  btnOv.addEventListener("click", () => loadChatOverview(ctx));
  const btnLatest = makeEl("button", "secondary", "Inspect Latest Chat");
  btnLatest.type = "button";
  btnLatest.addEventListener("click", () => inspectChatInPortal(ctx, "latest", null));
  ovTop.append(acctIn, provSel, btnOv, btnLatest);
  ovCard.appendChild(ovTop);

  const kpiWrap = makeEl("div", "kpi-row");
  kpiWrap.id = "ov-kpis";
  const covWrap = makeEl("div", "cov-grid");
  covWrap.id = "ov-coverage";
  const tablesWrap = makeEl("div", "split-grid");
  tablesWrap.id = "ov-tables";
  const recentWrap = makeEl("div");
  recentWrap.id = "ov-recent-table";
  ovCard.append(kpiWrap, covWrap, tablesWrap, recentWrap);

  const drCard = makeEl("div", "card");
  const drTop = makeEl("div", "toolbar");
  drTop.appendChild(makeEl("strong", "", "4-Way Per-Turn Provenance Drilldown"));
  const cidIn = makeEl("input");
  cidIn.id = "inspect-chat-id";
  cidIn.value = "latest";
  cidIn.placeholder = "chat_id, prefix, or latest";
  const turnIn = makeEl("input", "narrow");
  turnIn.id = "inspect-turn-num";
  turnIn.type = "number";
  turnIn.min = "1";
  turnIn.placeholder = "Turn #";
  const diffWrap = makeEl("span", "inline-check");
  const diffCb = makeEl("input");
  diffCb.id = "inspect-diff-only";
  diffCb.type = "checkbox";
  diffWrap.append(diffCb, makeEl("span", "field-caption", "Diffs Only"));
  const btnIns = makeEl("button", "", "Inspect 4-Way");
  btnIns.type = "button";
  btnIns.addEventListener("click", () => inspectChatInPortal(ctx));
  drTop.append(cidIn, turnIn, diffWrap, btnIns);
  drCard.appendChild(drTop);

  const drMeta = makeEl("div", "inspect-header");
  drMeta.id = "inspect-meta";
  const drTurns = makeEl("div", "turn-matrix-list");
  drTurns.id = "inspect-turns";
  const drAscii = makeEl("pre", "code-box");
  drAscii.id = "inspect-ascii";
  drCard.append(drMeta, drTurns, drAscii);

  root.append(ovCard, drCard, makeEl("h3", "", "Transcript Regex Search and Catalog"));
  panel.insertBefore(root, panel.firstChild);
}

/** Render account, provider, archetype, and daily volume tables inside #ov-tables. */
function renderOverviewTables(ctx, ov) {
  const { makeEl, buildTable } = ctx;
  const wrap = document.getElementById("ov-tables");
  wrap.replaceChildren();

  const acctRows = Object.entries(ov.by_account || {}).map(([acct, v]) => [
    acct, fmtNum(v.chat_count), fmtNum(v.turn_count), fmtNum(v.thinking_chats), fmtNum(v.provenance_chats), fmtNum(v.total_tokens),
  ]);
  const acctBox = makeEl("div");
  acctBox.append(makeEl("h4", "", "By Account"), buildTable(["Account", "Chats", "Turns", "Think", "Prov", "Tokens"], acctRows));

  const provRows = Object.entries(ov.by_provider || {}).map(([prov, v]) => [
    prov, fmtNum(v.chat_count), fmtNum(v.turn_count), fmtNum(v.thinking_turns), fmtNum(v.total_tokens),
  ]);
  const provBox = makeEl("div");
  provBox.append(makeEl("h4", "", "By Provider"), buildTable(["Provider", "Chats", "Turns", "Think Turns", "Tokens"], provRows));

  const archRows = Object.entries(ov.by_archetype || {}).map(([arch, v]) => [
    arch, fmtNum(v.chat_count), fmtNum(v.turn_count), fmtNum(v.total_tokens),
  ]);
  const archBox = makeEl("div");
  archBox.append(makeEl("h4", "", "By Archetype"), buildTable(["Archetype", "Chats", "Turns", "Tokens"], archRows));

  const dayRows = (ov.daily_volume || []).slice(-14).reverse().map((d) => [
    d.date_ymd, fmtNum(d.chat_count), fmtNum(d.turn_count), fmtNum(d.thinking_turns), fmtNum(d.total_tokens),
  ]);
  const dayBox = makeEl("div");
  dayBox.append(makeEl("h4", "", "Recent Daily Volume (14d)"), buildTable(["Date", "Chats", "Turns", "Think", "Tokens"], dayRows));

  wrap.append(acctBox, provBox, archBox, dayBox);
}

/** Render clickable recent and top-cost chat tables wiring 4-way inspection. */
function renderOverviewRecentChats(ctx, recentChats, topCostChats = []) {
  const { makeEl } = ctx;
  const wrap = document.getElementById("ov-recent-table");
  wrap.replaceChildren();

  const buildChatCostTable = (headingText, rows) => {
    wrap.appendChild(makeEl("h4", "", headingText));
    const tbl = makeEl("table", "data-table");
    const thead = makeEl("thead");
    const trH = makeEl("tr");
    ["Date", "Chat ID", "Prov", "Turns", "Peak Ctx", "KV USD", "Stateless USD", "Title", "Inspect"].forEach((h) => {
      trH.appendChild(makeEl("th", "", h));
    });
    thead.appendChild(trH);
    tbl.appendChild(thead);

    const tbody = makeEl("tbody");
    (rows || []).slice(0, 12).forEach((c) => {
      const tr = makeEl("tr");
      [
        c.date_ymd || c.last_date_ymd || c.first_date_ymd || "-",
        String(c.chat_id || "").slice(0, 12),
        c.provider || "gemini",
        String(c.turn_count || 0),
        fmtNum(c.peak_input_tokens || 0),
        fmtUsd(c.kv_cached_calibrated_usd, 2),
        fmtUsd(c.uncached_calibrated_usd, 2),
        c.title || "",
      ].forEach((val) => tr.appendChild(makeEl("td", "", val)));
      const tdBtn = makeEl("td");
      const btn = makeEl("button", "secondary compact-btn", "4-Way");
      btn.type = "button";
      btn.addEventListener("click", () => inspectChatInPortal(ctx, c.chat_id, null, c.account));
      tdBtn.appendChild(btn);
      tr.appendChild(tdBtn);
      tbody.appendChild(tr);
    });
    tbl.appendChild(tbody);
    wrap.appendChild(tbl);
  };

  if ((topCostChats || []).length) {
    buildChatCostTable("Ranked Per-Chat AI Studio Costs (30d Window)", topCostChats);
  }
  buildChatCostTable("Recent Archived Chats (Click to Drill Down)", recentChats);
}

/** Fetch GET /api/chats/overview and /api/quota/chats to populate KPIs and cost tables. */
export async function loadChatOverview(ctx) {
  mountChatInspector(ctx);
  const { apiFetch, makeEl, showBanner } = ctx;
  const params = new URLSearchParams();
  const acct = (document.getElementById("ov-account")?.value || "").trim();
  const prov = document.getElementById("ov-provider")?.value || "all";
  if (acct) params.set("account", acct);
  if (prov && prov !== "all") params.set("provider", prov);

  try {
    const qParams = new URLSearchParams(params.toString());
    qParams.set("days", "30");
    qParams.set("top_chats", "12");
    const [ov, qChats] = await Promise.all([
      apiFetch("/api/chats/overview?" + params.toString()),
      apiFetch("/api/quota/chats?" + qParams.toString()),
    ]);
    const tot = ov.totals || {};
    const sc = ov.source_coverage || {};
    const tc = ov.thinking_coverage || {};
    const cm = qChats.cost_models || ov.cost_summary || {};
    const cbs = sc.chats_by_source || {};
    const ptbs = sc.provenance_turns_by_source || {};

    const kpiWrap = document.getElementById("ov-kpis");
    kpiWrap.replaceChildren();
    [
      ["Chats / Turns", fmtNum(tot.chat_count) + " / " + fmtNum(tot.turn_count)],
      ["30d AI Studio Cost", "KV " + fmtUsd(cm.kv_cached_calibrated_usd, 2) + " / Unc " + fmtUsd(cm.uncached_calibrated_usd, 2)],
      ["Total Tokens (P/T/R)", fmtNum(tot.total_tokens) + " (" + fmtNum(tot.thinking_tokens) + " th)"],
      ["Multi-Source / Ledger", fmtNum(sc.multi_source_chats) + " multi / " + fmtNum(sc.provenance_tracked_chats) + " ledger"],
      ["Thinking Coverage", (tc.chat_coverage_pct || 0) + "% chats / " + (tc.turn_coverage_pct || 0) + "% turns"],
      ["Date Span", (tot.first_date_ymd || "-") + " .. " + (tot.last_date_ymd || "-")],
    ].forEach(([title, val]) => {
      const box = makeEl("div", "kpi-box");
      box.append(makeEl("div", "kpi-title", title), makeEl("div", "kpi-val", val));
      kpiWrap.appendChild(box);
    });

    const covWrap = document.getElementById("ov-coverage");
    covWrap.replaceChildren();
    const cTot = tot.chat_count || 0;
    covWrap.append(
      buildCoverageBar(makeEl, "Google Takeout Chats", cbs.google_takeout || 0, cTot, fmtNum(ptbs.google_takeout || 0) + " ledger turns"),
      buildCoverageBar(makeEl, "GemX Live Serializer Chats", cbs.gemx_live || 0, cTot, fmtNum(ptbs.gemx_live || 0) + " ledger turns"),
      buildCoverageBar(makeEl, "GemX Actions Harvest Chats", cbs.gemx_harvest || 0, cTot, fmtNum(ptbs.gemx_harvest || 0) + " ledger turns"),
      buildCoverageBar(makeEl, "Thinking Trace Chats", tc.chats_with_thinking || 0, cTot, fmtNum(tc.turns_with_thinking || 0) + " turns"),
    );

    renderOverviewTables(ctx, ov);
    renderOverviewRecentChats(ctx, ov.recent_chats || [], qChats.chat_rollups || ov.top_cost_chats || []);
  } catch (err) {
    showBanner("Chat overview failed: " + err.message, true);
  }
}

/** Build one source cell card inside a 4-way turn comparison row. */
function buildSourceColumnCard(makeEl, colKey, colTitle, snap) {
  const box = makeEl("div", "source-col" + (snap ? " present" : " absent"));
  const hdr = makeEl("div", "row-between");
  hdr.appendChild(makeEl("strong", "", colTitle));
  hdr.appendChild(makeEl("span", "pill " + (snap ? "pill-ok" : "pill-muted"), snap ? "PRESENT" : "ABSENT"));
  box.appendChild(hdr);
  if (!snap) {
    box.appendChild(makeEl("div", "muted", "No snapshot recorded for this source."));
    return box;
  }

  const ts = snap.timestamp_utc || snap.timestamp_iso || (snap.timestamp_epoch > 0 ? snap.date_ymd : "(no-epoch)");
  const sub = snap.has_subsecond ? " [ms]" : "";
  box.appendChild(makeEl("div", "mono-line", "TS: " + ts + sub));
  box.appendChild(
    makeEl(
      "div",
      "mono-line",
      "Tokens P/T/R: " + fmtNum(snap.prompt_tokens) + " / " + fmtNum(snap.thinking_tokens) + " / " + fmtNum(snap.response_tokens) + " (tot " + fmtNum(snap.total_tokens) + ")"
    )
  );
  box.appendChild(
    makeEl(
      "div",
      "mono-line muted",
      "Bytes P/T/R: " + fmtNum(snap.prompt_bytes) + " / " + fmtNum(snap.thinking_bytes) + " / " + fmtNum(snap.response_bytes)
    )
  );
  box.appendChild(makeEl("div", "mono-line", "Stopwatch: " + fmtStopwatch(snap)));
  const attNames = (snap.attachments || []).map((a) => a.name).filter(Boolean).join(", ");
  box.appendChild(
    makeEl("div", "mono-line muted", "Attachments: " + (snap.attachment_count || 0) + (attNames ? " (" + attNames + ")" : ""))
  );
  const digests = [
    "P:" + String(snap.prompt_sha256 || "-").slice(0, 10),
    "T:" + (snap.thinking_sha256 ? String(snap.thinking_sha256).slice(0, 10) : "-"),
    "R:" + String(snap.response_sha256 || "-").slice(0, 10),
  ];
  if (snap.cell_sha256) digests.push("cell:" + String(snap.cell_sha256).slice(0, 10));
  box.appendChild(makeEl("div", "mono-line muted", digests.join(" ")));

  const flagWrap = makeEl("div", "flag-row");
  if (colKey === "canonical") {
    const contrib = (snap.contributing_sources || []).join(" + ") || snap.capture_source || "merged";
    flagWrap.appendChild(makeEl("span", "pill pill-ok", "union: " + contrib));
  } else {
    const flags = snap.anomaly_flags || [];
    if (!flags.length) {
      flagWrap.appendChild(makeEl("span", "pill pill-ok", "clean"));
    } else {
      flags.forEach((fl) => flagWrap.appendChild(makeEl("span", "pill pill-warn", fl)));
    }
    if (snap.legacy_fallback) flagWrap.appendChild(makeEl("span", "pill pill-muted", "legacy_fallback"));
  }
  box.appendChild(flagWrap);
  return box;
}

/** Fetch GET /api/chats/{selector}/inspect and render 4-way provenance + per-turn costs. */
export async function inspectChatInPortal(ctx, explicitSelector = null, explicitTurn = undefined, explicitAccount = null) {
  mountChatInspector(ctx);
  const { apiFetch, makeEl, showBanner } = ctx;
  const cidInput = document.getElementById("inspect-chat-id");
  const turnInput = document.getElementById("inspect-turn-num");
  if (explicitSelector !== null && cidInput) cidInput.value = explicitSelector;
  if (explicitTurn !== undefined && turnInput) {
    turnInput.value = explicitTurn === null ? "" : String(explicitTurn);
  }

  const sel = (cidInput?.value || "latest").trim() || "latest";
  const params = new URLSearchParams();
  const acct = explicitAccount || (document.getElementById("ov-account")?.value || "").trim();
  const turnVal = (turnInput?.value || "").trim();
  const diffOnly = Boolean(document.getElementById("inspect-diff-only")?.checked);
  if (acct) params.set("account", acct);
  if (turnVal) params.set("turn", turnVal);
  if (diffOnly) params.set("diff_only", "true");

  const metaEl = document.getElementById("inspect-meta");
  const turnsEl = document.getElementById("inspect-turns");
  const asciiEl = document.getElementById("inspect-ascii");
  metaEl.replaceChildren();
  turnsEl.replaceChildren();

  try {
    const qStr = params.toString();
    const url = "/api/chats/" + encodeURIComponent(sel) + "/inspect" + (qStr ? "?" + qStr : "");
    const rep = await apiFetch(url);
    const sc = rep.source_turn_counts || {};
    const cm = rep.cost_summary || {};
    const shares = (rep.subscription_shares || [])
      .map((s) => s.plan_label + " " + Number(s.kv_pct_of_monthly || 0).toFixed(1) + "% KV / " + Number(s.uncached_pct_of_monthly || 0).toFixed(1) + "% Unc")
      .join(" | ");
    const pMode = (rep.provenance && rep.provenance.has_provenance_file) ? "3-source provenance ledger" : "legacy store fallback";

    metaEl.appendChild(makeEl("strong", "", "[" + (rep.provider_short || "GEM") + " | " + rep.archetype + "] " + rep.title));
    metaEl.appendChild(
      makeEl(
        "div",
        "muted",
        "Chat ID: " + rep.chat_id + " | Account: " + rep.account + " | Span: " + (rep.first_date_ymd || "-") + " .. " + (rep.last_date_ymd || "-") + " | Mode: " + pMode
      )
    );
    metaEl.appendChild(
      makeEl(
        "div",
        "mono-line",
        "Turns: " + rep.shown_turns + " shown / " + rep.total_turns + " total | Divergent: " + rep.divergent_turns + " | Coverage T=" + (sc.google_takeout || 0) + " L=" + (sc.gemx_live || 0) + " H=" + (sc.gemx_harvest || 0) + " Merged=" + (sc.canonical || 0)
      )
    );
    metaEl.appendChild(
      makeEl(
        "div",
        "mono-line",
        "AI Studio Cost: KV-Cached " + fmtUsd(cm.kv_cached_calibrated_usd, 2) + " | Stateless " + fmtUsd(cm.uncached_calibrated_usd, 2) + " | Peak Context " + fmtNum(cm.peak_input_tokens || 0) + " tok" + (shares ? " (" + shares + ")" : "")
      )
    );

    (rep.turns || []).forEach((row) => {
      const tCard = makeEl("div", "turn-card" + (row.has_divergence ? " divergent" : ""));
      const tHdr = makeEl("div", "row-between turn-hdr");
      const tc = row.cost || null;
      const costSuffix = tc
        ? " | Gear " + tc.gear + " | CumIn " + fmtNum(tc.cumulative_input_tokens) + " (" + tc.tier_slug + ") | KV " + fmtUsd(tc.kv_cached_calibrated_usd, 4) + " / Stateless " + fmtUsd(tc.uncached_calibrated_usd, 4)
        : "";
      tHdr.appendChild(
        makeEl("strong", "", "Turn " + row.turn_index + " [" + (row.date_ymd || "undated") + "] id=" + String(row.turn_id || "").slice(0, 12) + costSuffix)
      );
      const badgeWrap = makeEl("div", "flag-row");
      if (tc && tc.tier_slug === ">200k") {
        badgeWrap.appendChild(makeEl("span", "pill pill-warn", "2x >200k"));
      }
      const rFlags = row.anomaly_flags || [];
      if (!rFlags.length) {
        badgeWrap.appendChild(makeEl("span", "pill pill-ok", "CLEAN"));
      } else {
        rFlags.forEach((f) => badgeWrap.appendChild(makeEl("span", "pill pill-warn", f)));
      }
      tHdr.appendChild(badgeWrap);
      tCard.appendChild(tHdr);

      const grid = makeEl("div", "four-way-grid");
      const cols = row.columns || {};
      SOURCE_COLUMNS.forEach(([cKey, cTitle]) => {
        grid.appendChild(buildSourceColumnCard(makeEl, cKey, cTitle, cols[cKey] || null));
      });
      tCard.appendChild(grid);
      turnsEl.appendChild(tCard);
    });
    asciiEl.textContent = rep.formatted_report || "";
  } catch (err) {
    showBanner("4-Way chat inspect failed: " + err.message, true);
  }
}
