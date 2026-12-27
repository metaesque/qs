import {
  inspectChatInPortal,
  loadChatOverview,
  mountChatInspector,
} from "./chat_inspector.js";

const STORAGE_TOKEN_KEY = "wmc_qs_portal_token";

const state = {
  token: "",
  isRoot: false,
  allowedTiers: ["public"],
  activeTab: "twin",
};

/** Read query token on load or restore saved session token from sessionStorage. */
function initSessionToken() {
  const url = new URL(window.location.href);
  const qTok = url.searchParams.get("session_token") || url.searchParams.get("preview_token");
  if (qTok) {
    sessionStorage.setItem(STORAGE_TOKEN_KEY, qTok);
    url.searchParams.delete("session_token");
    url.searchParams.delete("preview_token");
    window.history.replaceState({}, "", url.pathname + url.search);
  }
  state.token = sessionStorage.getItem(STORAGE_TOKEN_KEY) || "";
  const input = document.getElementById("token-input");
  if (input) {
    input.value = state.token;
  }
}

/** Display a transient status or error banner at the top of the portal. */
function showBanner(text, isError = false) {
  const el = document.getElementById("status-banner");
  if (!el) return;
  if (!text) {
    el.classList.add("hidden");
    el.textContent = "";
    return;
  }
  el.textContent = text;
  el.style.borderColor = isError ? "#dc2626" : "#3b82f6";
  el.classList.remove("hidden");
}

/** Perform an authenticated JSON fetch against the QS Borg Web Server. */
async function apiFetch(path, opts = {}) {
  const headers = Object.assign({ Accept: "application/json" }, opts.headers || {});
  if (state.token) {
    headers.Authorization = "Bearer " + state.token;
  }
  if (opts.bodyObj !== undefined) {
    headers["Content-Type"] = "application/json";
  }
  const resp = await fetch(path, {
    method: opts.method || "GET",
    headers,
    body: opts.bodyObj !== undefined ? JSON.stringify(opts.bodyObj) : undefined,
  });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    throw new Error(data.error || ("HTTP " + resp.status));
  }
  return data;
}

/** Create a DOM element with optional className and textContent safely. */
function makeEl(tag, className = "", text = "") {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== "") node.textContent = text;
  return node;
}

/** Build shared helper context passed to qs/web collaborator modules. */
function portalCtx() {
  return { apiFetch, makeEl, buildTable, showBanner };
}

/** Refresh /api/auth/whoami and toggle root-only UI tabs and controls. */
async function refreshIdentity() {
  try {
    const info = await apiFetch("/api/auth/whoami");
    state.isRoot = Boolean(info.is_root);
    state.allowedTiers = info.allowed_tiers || ["public"];
    const roles = (info.principal && info.principal.roles) ? info.principal.roles.join(",") : "public";
    const modeTag = info.local_root ? " [local-root]" : (state.isRoot ? " (root)" : "");
    const badge = document.getElementById("auth-badge");
    badge.textContent = "role: " + roles + modeTag;
    badge.classList.toggle("root", state.isRoot);
  } catch (err) {
    state.isRoot = false;
    state.allowedTiers = ["public"];
    showBanner("Auth check failed: " + err.message, true);
  }

  const chatTab = document.querySelector('#main-tabs .tab[data-tab="chats"]');
  if (chatTab) {
    chatTab.textContent = "Chats & 4-Way Inspector (Root)";
  }
  document.querySelectorAll(".root-only").forEach((el) => {
    el.classList.toggle("hidden", !state.isRoot);
  });

  const sel = document.getElementById("twin-tier-select");
  sel.replaceChildren();
  state.allowedTiers.forEach((tier) => {
    const opt = makeEl("option", "", tier);
    opt.value = tier;
    sel.appendChild(opt);
  });
  sel.value = state.allowedTiers[state.allowedTiers.length - 1] || "public";
}

/** Switch visible tab panel and trigger lazy data load for the selected view. */
function switchTab(tabId) {
  state.activeTab = tabId;
  document.querySelectorAll("#main-tabs .tab").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.tab === tabId);
  });
  ["twin", "memories", "chats", "quota", "actions"].forEach((id) => {
    const panel = document.getElementById("panel-" + id);
    if (panel) panel.classList.toggle("hidden", id !== tabId);
  });
  if (tabId === "twin") loadTwinView();
  if (tabId === "memories") loadMemories();
  if (tabId === "chats" && state.isRoot) {
    const ctx = portalCtx();
    mountChatInspector(ctx);
    loadChatOverview(ctx);
    inspectChatInPortal(ctx, "latest", null);
    loadRecentChats();
  }
  if (tabId === "quota" && state.isRoot) loadQuotaDashboard();
  if (tabId === "actions") loadArtifactsAndActions();
}

/** Load and render Story Weaver Digital Twin Markdown documents for the selected tier. */
async function loadTwinView() {
  const tier = document.getElementById("twin-tier-select").value || "public";
  const wrap = document.getElementById("twin-docs");
  const stats = document.getElementById("twin-stats");
  wrap.replaceChildren();
  try {
    const res = await apiFetch("/api/twin?tier=" + encodeURIComponent(tier));
    const mf = res.manifest || {};
    stats.textContent =
      "Tier: " + res.tier + " | MEM: " + (mf.mem_count || 0) + " | STORY: " + (mf.story_count || 0);
    (res.documents || []).forEach((doc) => {
      const card = makeEl("div", "doc-card");
      const hdr = makeEl("div", "row-between");
      hdr.appendChild(makeEl("strong", "", doc.title + " (" + doc.filename + ")"));
      const link = makeEl("a", "muted", "/artifactz/" + doc.artifact_path);
      link.href = "/artifactz/" + doc.artifact_path;
      link.target = "_blank";
      hdr.appendChild(link);
      card.appendChild(hdr);
      card.appendChild(makeEl("pre", "code-box", doc.markdown || ""));
      wrap.appendChild(card);
    });
  } catch (err) {
    showBanner("Twin load failed: " + err.message, true);
  }
}

/** Query role-filtered MEM and STORY records and render archive buttons for root. */
async function loadMemories() {
  const params = new URLSearchParams();
  const q = document.getElementById("mem-q").value.trim();
  const kind = document.getElementById("mem-kind").value;
  const cat = document.getElementById("mem-category").value;
  const tier = document.getElementById("mem-tier").value;
  const incArch = document.getElementById("mem-inc-archived").checked;
  if (q) params.set("q", q);
  if (kind) params.set("kind", kind);
  if (cat) params.set("category", cat);
  if (tier) params.set("privacy_tier", tier);
  if (incArch && state.isRoot) params.set("include_archived", "true");

  const list = document.getElementById("mem-results");
  list.replaceChildren();
  try {
    const res = await apiFetch("/api/memories?" + params.toString());
    document.getElementById("mem-count").textContent = "Matched records: " + res.count;
    (res.records || []).forEach((rec) => {
      const card = makeEl("div", "card");
      const top = makeEl("div", "row-between");
      const meta =
        "[" + rec.kind + " | " + rec.privacy_tier + " | " + rec.scope + "/" + rec.category + "] " + rec.slug;
      top.appendChild(makeEl("strong", "", meta));
      if (state.isRoot) {
        const btn = makeEl("button", "danger", rec.archived ? "Unarchive" : "Archive");
        btn.type = "button";
        btn.addEventListener("click", () => toggleArchiveMemory(rec.slug, !rec.archived));
        top.appendChild(btn);
      }
      card.appendChild(top);
      card.appendChild(makeEl("p", "", rec.summary || ""));
      if (rec.details) card.appendChild(makeEl("p", "muted", "Details: " + rec.details));
      const prov = [rec.recorded_at, rec.source_ref].filter(Boolean).join(" | ");
      if (prov) card.appendChild(makeEl("div", "muted", prov));
      list.appendChild(card);
    });
  } catch (err) {
    showBanner("Memory query failed: " + err.message, true);
  }
}

/** Submit root memory upsert form and refresh Memory and Story Weaver state. */
async function saveMemoryRecord() {
  const payload = {
    kind: document.getElementById("add-kind").value,
    scope: document.getElementById("add-scope").value,
    category: document.getElementById("add-category").value,
    privacy_tier: document.getElementById("add-tier").value,
    slug: document.getElementById("add-slug").value.trim(),
    source_ref: document.getElementById("add-source").value.trim() || "web_portal",
    fact: document.getElementById("add-text").value.trim(),
    details: document.getElementById("add-details").value.trim(),
  };
  try {
    await apiFetch("/api/memories", { method: "POST", bodyObj: payload });
    showBanner("Saved memory record '" + payload.slug + "' and recompiled Story Weaver packs.");
    document.getElementById("add-slug").value = "";
    document.getElementById("add-text").value = "";
    document.getElementById("add-details").value = "";
    await loadMemories();
  } catch (err) {
    showBanner("Save failed: " + err.message, true);
  }
}

/** Toggle archived flag on a memory slug via root-only /api/memories/archive. */
async function toggleArchiveMemory(slug, archived) {
  try {
    await apiFetch("/api/memories/archive", {
      method: "POST",
      bodyObj: { slug, archived },
    });
    showBanner((archived ? "Archived " : "Restored ") + slug + ".");
    await loadMemories();
  } catch (err) {
    showBanner("Archive update failed: " + err.message, true);
  }
}

/** Load recent archived chat headers with one-click 4-way drilldown triggers. */
async function loadRecentChats() {
  const wrap = document.getElementById("chat-results");
  wrap.replaceChildren();
  try {
    const res = await apiFetch("/api/chats/list?limit=30");
    document.getElementById("chat-meta").textContent =
      "Showing " + res.count + " of " + res.total_matched + " archived chats";
    const ctx = portalCtx();
    (res.chats || []).forEach((c) => {
      const card = makeEl("div", "card");
      const top = makeEl("div", "row-between");
      const title = "[" + (c.date_ymd || "undated") + " | " + c.chat_id.slice(0, 8) + "] " + (c.title || "");
      top.appendChild(makeEl("strong", "", title));
      const btn = makeEl("button", "secondary compact-btn", "Inspect 4-Way");
      btn.type = "button";
      btn.addEventListener("click", () => inspectChatInPortal(ctx, c.chat_id, null, c.account));
      top.appendChild(btn);
      card.appendChild(top);
      card.appendChild(
        makeEl(
          "div",
          "muted",
          "Account: " + c.account + " | Provider: " + (c.provider || "gemini") + " | Turns: " + c.turn_count + " | Source: " + c.capture_source
        )
      );
      wrap.appendChild(card);
    });
  } catch (err) {
    showBanner("Chat listing failed: " + err.message, true);
  }
}

/** Run root ChatRegexSearcher query and wire per-hit 4-way turn drilldown buttons. */
async function runChatSearch() {
  const q = document.getElementById("chat-q").value.trim();
  if (!q) {
    showBanner("Enter a regex pattern before searching chats.", true);
    return;
  }
  const params = new URLSearchParams({ q });
  const role = document.getElementById("chat-role").value;
  const arch = document.getElementById("chat-arch").value;
  const since = document.getElementById("chat-since").value.trim();
  if (role) params.set("role", role);
  if (arch) params.set("archetype", arch);
  if (since) params.set("since", since);

  const wrap = document.getElementById("chat-results");
  wrap.replaceChildren();
  try {
    const res = await apiFetch("/api/chats/search?" + params.toString());
    document.getElementById("chat-meta").textContent =
      "Matches: " + res.match_count + " across " + res.scanned_chats + " scanned chats";
    const ctx = portalCtx();
    (res.matches || []).forEach((m) => {
      const card = makeEl("div", "card");
      const top = makeEl("div", "row-between");
      const loc = m.path + ":" + m.line + " [" + m.date_ymd + " " + m.id8 + "#T" + m.turn_index + " " + m.role + "]";
      top.appendChild(makeEl("strong", "", loc));
      const targetId = m.chat_id || m.id8;
      if (targetId) {
        const btn = makeEl("button", "secondary compact-btn", "Inspect Turn " + (m.turn_index || ""));
        btn.type = "button";
        btn.addEventListener("click", () => inspectChatInPortal(ctx, targetId, m.turn_index || null, m.account || null));
        top.appendChild(btn);
      }
      card.appendChild(top);
      card.appendChild(makeEl("pre", "code-box", m.raw_line || m.snippet || ""));
      wrap.appendChild(card);
    });
  } catch (err) {
    showBanner("Chat search failed: " + err.message, true);
  }
}

/** Build a clean HTML table element from column headers and row value arrays. */
function buildTable(headers, rows) {
  const tbl = makeEl("table", "data-table");
  const thead = makeEl("thead");
  const trH = makeEl("tr");
  headers.forEach((h) => trH.appendChild(makeEl("th", "", h)));
  thead.appendChild(trH);
  tbl.appendChild(thead);
  const tbody = makeEl("tbody");
  rows.forEach((r) => {
    const tr = makeEl("tr");
    r.forEach((cell) => tr.appendChild(makeEl("td", "", String(cell))));
    tbody.appendChild(tr);
  });
  tbl.appendChild(tbody);
  return tbl;
}

/** Load root-only 5-hour rolling QuotaWindowReporter and 20/100/200 USD ROI dashboard. */
async function loadQuotaDashboard() {
  const days = document.getElementById("quota-days").value || "14";
  const winH = document.getElementById("quota-win").value || "5";
  try {
    const res = await apiFetch(
      "/api/quota?days=" + encodeURIComponent(days) + "&window_hours=" + encodeURIComponent(winH)
    );
    const kpiWrap = document.getElementById("quota-kpis");
    kpiWrap.replaceChildren();
    const tot = res.totals || {};
    const kpis = [
      ["Matched Chats / Turns", res.matched_chat_count + " / " + (tot.turn_count || 0)],
      ["Total Verified Tokens", Number(tot.total_tokens || 0).toLocaleString()],
      ["API Equivalent USD", "$" + Number(tot.total_api_usd || 0).toFixed(2)],
      ["Window Span (Days)", String((res.bounds && res.bounds.span_days) || days)],
    ];
    kpis.forEach(([title, val]) => {
      const box = makeEl("div", "kpi-box");
      box.appendChild(makeEl("div", "kpi-title", title));
      box.appendChild(makeEl("div", "kpi-val", val));
      kpiWrap.appendChild(box);
    });

    const roiWrap = document.getElementById("quota-roi-wrap");
    roiWrap.replaceChildren();
    const roiRows = (res.subscription_roi || []).map((t) => [
      "$" + Number(t.tier_monthly_usd).toFixed(0) + "/mo",
      "$" + Number(t.prorated_sub_usd).toFixed(2),
      "$" + Number(t.window_api_usd).toFixed(2),
      "$" + Number(t.monthly_api_pace_usd).toFixed(2),
      Number(t.roi_multiplier).toFixed(2) + "x",
      "$" + Number(t.window_net_savings_usd).toFixed(2),
    ]);
    roiWrap.appendChild(
      buildTable(["Tier", "Prorated Sub", "API Equiv", "30d Pace", "ROI Mult", "Net Savings"], roiRows)
    );

    const peakWrap = document.getElementById("quota-peaks-wrap");
    peakWrap.replaceChildren();
    const peakRows = (res.peak_windows || []).map((w) => [
      w.rank,
      w.window_start_utc,
      w.turn_count,
      Number(w.input_tokens).toLocaleString(),
      Number(w.output_tokens).toLocaleString(),
      Number(w.total_tokens).toLocaleString(),
      "$" + Number(w.total_api_usd).toFixed(2),
    ]);
    peakWrap.appendChild(
      buildTable(["Rank", "Start UTC", "Turns", "Input Tok", "Output Tok", "Total Tok", "API USD"], peakRows)
    );
    document.getElementById("quota-ascii").textContent = res.formatted_report || "";
  } catch (err) {
    showBanner("Quota ROI load failed: " + err.message, true);
  }
}

/** Load /artifactz catalog items and root-only /actionz trigger buttons. */
async function loadArtifactsAndActions() {
  const artList = document.getElementById("artifact-list");
  artList.replaceChildren();
  try {
    const arts = await apiFetch("/artifactz");
    (arts.artifacts || []).forEach((it) => {
      const card = makeEl("div", "card row-between");
      card.appendChild(makeEl("span", "", (it.title || it.path) + " (" + (it.size_bytes || 0) + " B)"));
      const btn = makeEl("button", "secondary", "Preview");
      btn.type = "button";
      btn.addEventListener("click", async () => {
        const hdrs = state.token ? { Authorization: "Bearer " + state.token } : {};
        const r = await fetch("/artifactz/" + it.path, { headers: hdrs });
        const txt = await r.text();
        document.getElementById("action-output").textContent = txt;
        document.getElementById("actions-wrap").classList.remove("hidden");
      });
      card.appendChild(btn);
      artList.appendChild(card);
    });

    if (state.isRoot) {
      const actBtns = document.getElementById("action-buttons");
      actBtns.replaceChildren();
      const acts = await apiFetch("/actionz");
      (acts.actions || []).forEach((act) => {
        const b = makeEl("button", "", act.title);
        b.type = "button";
        b.addEventListener("click", async () => {
          document.getElementById("action-output").textContent = "Running " + act.id + "...";
          try {
            const out = await apiFetch("/actionz/" + act.id, { method: "POST", bodyObj: { params: {} } });
            document.getElementById("action-output").textContent = JSON.stringify(out, null, 2);
            showBanner("Completed action: " + act.id);
          } catch (err) {
            showBanner("Action failed: " + err.message, true);
          }
        });
        actBtns.appendChild(b);
      });
    }
  } catch (err) {
    showBanner("Failed loading artifacts/actions: " + err.message, true);
  }
}

/** Wire DOM event listeners and initialize the QS portal session. */
async function bootPortal() {
  initSessionToken();
  document.querySelectorAll("#main-tabs .tab").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });
  document.getElementById("btn-apply-token").addEventListener("click", async () => {
    state.token = document.getElementById("token-input").value.trim();
    sessionStorage.setItem(STORAGE_TOKEN_KEY, state.token);
    showBanner("Updated session token.");
    await refreshIdentity();
    switchTab(state.activeTab);
  });
  document.getElementById("btn-clear-token").addEventListener("click", async () => {
    state.token = "";
    document.getElementById("token-input").value = "";
    sessionStorage.removeItem(STORAGE_TOKEN_KEY);
    showBanner("Cleared session token; reverted to public role.");
    await refreshIdentity();
    switchTab("twin");
  });
  document.getElementById("btn-load-twin").addEventListener("click", loadTwinView);
  document.getElementById("btn-search-mem").addEventListener("click", loadMemories);
  document.getElementById("btn-save-mem").addEventListener("click", saveMemoryRecord);
  document.getElementById("btn-search-chats").addEventListener("click", runChatSearch);
  document.getElementById("btn-list-chats").addEventListener("click", loadRecentChats);
  document.getElementById("btn-load-quota").addEventListener("click", loadQuotaDashboard);

  await refreshIdentity();
  switchTab("twin");
}

bootPortal();
