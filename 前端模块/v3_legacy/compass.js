/* 出海罗盘 · Global Reach Intelligence
   单文件离线前端：数据来自 window 内嵌快照，无外部依赖。 */
(function () {
  "use strict";

  const D = JSON.parse(document.getElementById("snapshot").textContent);
  const counts = D.meta.counts;
  const $ = (sel, root) => (root || document).querySelector(sel);
  const $$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));
  const esc = (v) => String(v == null ? "" : v).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const num = (v, digits) => {
    const n = Number(v);
    if (!isFinite(n)) return "—";
    return new Intl.NumberFormat("zh-CN", { maximumFractionDigits: digits == null ? 0 : digits }).format(n);
  };
  const compact = (v) => {
    const n = Number(v) || 0;
    if (n >= 10000) return (n / 10000).toFixed(1).replace(/\.0$/, "") + "万";
    if (n >= 1000) return (n / 1000).toFixed(1).replace(/\.0$/, "") + "k";
    return String(n);
  };
  const short = (s, n) => {
    s = String(s == null ? "" : s);
    return s.length > n ? s.slice(0, n - 1) + "…" : s;
  };
  const safeUrl = (u) => /^https?:\/\//i.test(String(u || "")) ? u : "";
  const debounce = (fn, ms) => {
    let t;
    return function () {
      const args = arguments, ctx = this;
      clearTimeout(t);
      t = setTimeout(() => fn.apply(ctx, args), ms);
    };
  };
  const fmtDate = (v) => v ? String(v).slice(0, 10) : "—";
  const usdM = (v) => v == null ? "—" : (Number(v) / 100).toFixed(2) + " 亿美元";
  const usdRange = (low, high) => {
    if (low == null && high == null) return "未披露";
    if (low != null && high != null) {
      if (Number(low) === Number(high)) return usdM(low);
      return (Number(low) / 100).toFixed(2) + "–" + (Number(high) / 100).toFixed(2) + " 亿美元";
    }
    return usdM(low != null ? low : high);
  };
  const bn = (v) => v == null ? "—" : "$" + num(v, 1) + "B";
  const confClass = (c) => {
    c = String(c || "");
    if (c.startsWith("高") || c.startsWith("已核验")) return "high";
    if (c.startsWith("中") || c.startsWith("部分核验")) return "mid";
    return "low";
  };
  const toInt = (v, fallback) => { const n = parseInt(v, 10); return isFinite(n) ? n : fallback; };

  const STAGE = {
    S0: { label: "规划/意向", cls: "stage-s0" },
    S1: { label: "准入/筹备", cls: "stage-s1" },
    S2: { label: "订单/签约", cls: "stage-s2" },
    S3: { label: "建设/交付", cls: "stage-s3" },
    S4: { label: "运营/投产", cls: "stage-s4" },
    S5: { label: "扩张/并购", cls: "stage-s5" }
  };
  const STAGE_ORDER = ["S0", "S1", "S2", "S3", "S4", "S5"];
  const TYPE_LABEL = { overseas_project: "海外项目", overseas_dynamic: "出海动态" };
  const TENDER_STATUS = { active: "在招", awarded: "已授标", closed: "已截标", history: "历史", other: "其他" };
  const TENDER_DUE = { open: "可投", expired: "已过截标日", unknown: "待核", closed: "已关闭" };
  const PRODUCT = {
    settlement: "跨境结算与账户", fx: "外汇避险", trade_finance: "贸易融资",
    cash_mgmt: "现金管理", ma_project: "并购和项目融资", guarantee: "保函（前置）"
  };

  const ICONS = {
    grid: '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
    radar: '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="4.5"/><path d="M12 12 19 5"/><circle cx="17" cy="7" r="1" fill="currentColor" stroke="none"/>',
    building: '<path d="M4 21h16M6 21V8l6-4 6 4v13M9 21v-5h6v5M9 10h.01M15 10h.01M9 14h.01M15 14h.01"/>',
    gavel: '<path d="m14 6 4 4M4 20l8.5-8.5M9 5l6 6M5 9l6 6M15 3l6 6M3 21h6"/>',
    globe: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c2.8 3 2.8 15 0 18M12 3c-2.8 3-2.8 15 0 18"/>',
    users: '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75"/>',
    network: '<circle cx="12" cy="5" r="2.5"/><circle cx="5" cy="19" r="2.5"/><circle cx="19" cy="19" r="2.5"/><path d="M12 7.5 5.8 16.7M12 7.5l6.2 9.2M7.5 19h9"/>',
    book: '<path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20V3H6.5A2.5 2.5 0 0 0 4 5.5z"/><path d="M4 19.5A2.5 2.5 0 0 0 6.5 22H20v-5"/>',
    wrench: '<path d="M14.7 6.3a4 4 0 0 0-5.4 5.4L3 18l3 3 6.3-6.3a4 4 0 0 0 5.4-5.4l-2.6 2.6-2-2z"/>',
    shield: '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><path d="m9 12 2 2 4-4"/>',
    search: '<circle cx="11" cy="11" r="7"/><path d="m16.5 16.5 4 4"/>',
    sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>',
    moon: '<path d="M21 13.2A9 9 0 1 1 10.8 3 7 7 0 0 0 21 13.2z"/>',
    arrow: '<path d="M5 12h14M13 6l6 6-6 6"/>',
    spark: '<path d="m12 3 1.7 5.3L19 10l-5.3 1.7L12 17l-1.7-5.3L5 10l5.3-1.7z"/>',
    database: '<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v6c0 1.7 3.6 3 8 3s8-1.3 8-3V5M4 11v6c0 1.7 3.6 3 8 3s8-1.3 8-3v-6"/>',
    mail: '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="m3 7 9 6 9-6"/>',
    check: '<path d="m4 12 5 5L20 6"/>',
    file: '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6M8 13h8M8 17h6"/>',
    link: '<path d="M10 13a5 5 0 0 0 7.5.5l2-2a5 5 0 0 0-7-7l-1.2 1.2"/><path d="M14 11a5 5 0 0 0-7.5-.5l-2 2a5 5 0 0 0 7 7l1.2-1.2"/>'
  };
  const ico = (name, cls) => `<svg class="${cls || ""}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">${ICONS[name] || ""}</svg>`;

  const entityById = new Map(D.entities.map((e) => [e.id, e]));
  const signalById = new Map((D.signals || []).map((s) => [s.id, s]));
  const tenderById = new Map(D.tenders.rows.map((t) => [t.tender_id, t]));
  const wealthById = new Map(D.wealth.people.map((w) => [w.person_id, w]));
  const channelById = new Map(D.ecosystem.channels.map((c) => [c.channel_id, c]));
  const artifactById = new Map(D.research.artifacts.map((a) => [a.artifact_id, a]));

  const state = {
    view: "overview",
    signal: { q: "", type: "all", stage: "all", country: "all" },
    target: { q: "", stage: "all" },
    tender: { q: "", country: "all", category: "all", due: "all", sort: "importance", page: 0 },
    wealth: { q: "", region: "all", page: 0 },
    contacts: { tab: "master", q: "", onlyEmail: false, page: 0 },
    ecosystem: { q: "", verification: "all", page: 0 },
    research: { tab: "artifacts", q: "", status: "all", page: 0 },
    announcement: { q: "", action: "all", country: "all", stage: "all" }
  };

  const NAV = [
    { label: "情报网络", items: [
      { id: "overview", label: "总览", en: "COMMAND CENTER", icon: "grid" },
      { id: "signals", label: "信号雷达", en: "SIGNAL RADAR", icon: "radar", count: counts.signals },
      { id: "announcements", label: "公告情报流", en: "DISCLOSURE FEED", icon: "file", count: D.announcements.total },
      { id: "opportunities", label: "机会池", en: "OPPORTUNITY POOL", icon: "spark", count: D.opportunities.accounts.length },
      { id: "targets", label: "企业雷达", en: "TARGET ACCOUNTS", icon: "building", count: counts.entities },
      { id: "tenders", label: "市场标的", en: "TENDER LANDSCAPE", icon: "gavel", count: D.overview.kpis.active_tenders }
    ] },
    { label: "研判引擎", items: [
      { id: "progress", label: "进度漏斗", en: "STAGE FUNNEL", icon: "arrow", count: D.progress.total_entities },
      { id: "demand", label: "需求地图", en: "DEMAND MAP", icon: "globe", count: D.demand.countries.length },
      { id: "risk", label: "风险合规", en: "RISK & COMPLIANCE", icon: "shield", count: D.risk.items.length }
    ] },
    { label: "关系资产", items: [
      { id: "wealth", label: "全球资本", en: "WEALTH NETWORK", icon: "globe", count: D.overview.kpis.wealth_current },
      { id: "contacts", label: "触达网络", en: "REACH NETWORK", icon: "users", count: counts.a_share_companies },
      { id: "ecosystem", label: "生态链", en: "ECOSYSTEM", icon: "network", count: counts.channels + counts.gulf_suppliers },
      { id: "overseas", label: "海外主体", en: "OVERSEAS ENTITIES", icon: "building", count: D.overseas.total }
    ] },
    { label: "数据底座", items: [
      { id: "sources", label: "信源健康", en: "SOURCE HEALTH", icon: "database", count: D.registry.total },
      { id: "research", label: "研究院", en: "RESEARCH & TOOLS", icon: "book", count: D.research.stats.datasets + D.research.stats.runs },
      { id: "tools", label: "工具中心", en: "TOOLBOX", icon: "wrench", count: D.tools.items.length },
      { id: "evidence", label: "证据审计", en: "EVIDENCE CHAIN", icon: "shield", count: counts.evidence },
      { id: "lineage", label: "血缘追溯", en: "LINEAGE", icon: "link" }
    ] }
  ];
  const VIEW_META = {
    overview: { title: "总览", en: "COMMAND CENTER" },
    signals: { title: "信号雷达", en: "SIGNAL RADAR" },
    announcements: { title: "公告情报流", en: "DISCLOSURE FEED" },
    opportunities: { title: "机会池", en: "OPPORTUNITY POOL" },
    targets: { title: "企业雷达", en: "TARGET ACCOUNTS" },
    tenders: { title: "市场标的", en: "TENDER LANDSCAPE" },
    progress: { title: "进度漏斗", en: "STAGE FUNNEL" },
    demand: { title: "需求地图", en: "DEMAND MAP" },
    risk: { title: "风险合规", en: "RISK & COMPLIANCE" },
    wealth: { title: "全球资本", en: "WEALTH NETWORK" },
    contacts: { title: "触达网络", en: "REACH NETWORK" },
    ecosystem: { title: "生态链", en: "ECOSYSTEM" },
    overseas: { title: "海外主体", en: "OVERSEAS ENTITIES" },
    sources: { title: "信源健康", en: "SOURCE HEALTH" },
    research: { title: "研究院", en: "RESEARCH & TOOLS" },
    tools: { title: "工具中心", en: "TOOLBOX" },
    evidence: { title: "证据审计", en: "EVIDENCE CHAIN" },
    lineage: { title: "血缘追溯", en: "LINEAGE" }
  };

  function badgeStage(code) {
    const s = STAGE[code] || { label: "未知", cls: "stage-s0" };
    return `<span class="pill ${s.cls}">${esc(s.label)}</span>`;
  }
  function badgeConf(c) {
    if (!c) return "";
    return `<span class="pill ${confClass(c)}">${esc(short(c, 12))}</span>`;
  }
  function topNeeds(e, n) {
    return (e.needs || []).slice(0, n || 2).map((x) => `<span class="need-chip">${esc(short(x.label || PRODUCT[x.product_line] || x.product_line, 10))}<b>${x.strength}</b></span>`).join("");
  }
  function topNeedsLabels(e, n) {
    return (e.needs || []).slice(0, n || 2).map((x) => x.label || PRODUCT[x.product_line] || x.product_line).join(" · ");
  }
  function heatRing(v) {
    return `<div class="heat-ring" style="--v:${Math.max(0, Math.min(100, Number(v) || 0))}"><span>${Math.round(Number(v) || 0)}</span></div>`;
  }
  function sourceLink(url, label) {
    const u = safeUrl(url);
    return u ? `<a href="${esc(u)}" target="_blank" rel="noopener noreferrer">${esc(label || "查看原文")} ↗</a>` : "";
  }

  function renderSidebar() {
    const html = NAV.map((group) => `
      <div class="nav-group-label">${esc(group.label)}</div>
      ${group.items.map((item) => `
        <button class="nav-item ${state.view === item.id ? "active" : ""}" data-act="nav" data-view="${item.id}">
          <span class="nav-ico">${ico(item.icon)}</span>
          <span class="nav-text"><strong>${esc(item.label)}</strong><small>${esc(item.en)}</small></span>
          ${item.count != null ? `<span class="nav-count">${compact(item.count)}</span>` : ""}
        </button>`).join("")}
    `).join("");
    $("#navScroll").innerHTML = html;
    $("#sideCaptured").textContent = "数据截至 " + D.meta.as_of;
  }

  function applyTheme(theme) {
    document.documentElement.dataset.theme = theme;
    try { localStorage.setItem("compass-theme", theme); } catch (e) {}
    const isDark = theme !== "light";
    const icon = isDark ? ico("sun") : ico("moon");
    $$("[data-theme-icon]").forEach((el) => { el.innerHTML = icon; });
  }

  function toast(msg) {
    const el = $("#toast");
    el.textContent = msg;
    el.classList.add("show");
    clearTimeout(el._t);
    el._t = setTimeout(() => el.classList.remove("show"), 1800);
  }

  function hideSearch() {
    $("#searchResults").classList.remove("open");
  }
  function openSearch() {
    if ($("#globalSearch").value.trim()) $("#searchResults").classList.add("open");
  }
  function globalSearch(q) {
    q = String(q || "").trim().toLowerCase();
    const box = $("#searchResults");
    if (!q) { box.classList.remove("open"); return; }
    const ent = D.entities.filter((e) => [e.name, e.ticker, e.industry, e.profile].some((x) => String(x || "").toLowerCase().includes(q))).slice(0, 5);
    const sig = D.signals.filter((s) => [s.entity_name, s.title, s.summary, s.country].some((x) => String(x || "").toLowerCase().includes(q))).slice(0, 5);
    const ten = D.tenders.rows.filter((t) => [t.title, t.owner, t.tender_no, t.country].some((x) => String(x || "").toLowerCase().includes(q))).slice(0, 5);
    const wea = D.wealth.people.filter((w) => [w.name_cn, w.name_en, w.company, w.country].some((x) => String(x || "").toLowerCase().includes(q))).slice(0, 4);
    const con = D.contacts.master.filter((c) => [c.abbr, c.full_name, c.code, c.email].some((x) => String(x || "").toLowerCase().includes(q))).slice(0, 4);
    let html = "";
    const group = (title, items, fn) => {
      if (!items.length) return "";
      return `<div class="sr-group">${title}</div>` + items.map(fn).join("");
    };
    html += group("目标企业", ent, (e) => `<button class="sr-item" data-act="open-entity" data-id="${e.id}"><span class="sr-type">企业</span><span class="sr-main"><strong>${esc(e.name)}</strong><small>${esc(e.ticker || "")} · ${esc(e.stage_label)} · 热度 ${e.heat}</small></span></button>`);
    html += group("出海信号", sig, (s) => `<button class="sr-item" data-act="open-signal" data-id="${s.id}"><span class="sr-type">信号</span><span class="sr-main"><strong>${esc(s.entity_name)} · ${esc(short(s.title, 26))}</strong><small>${esc(s.stage_label)} · ${esc(s.country || "—")}</small></span></button>`);
    html += group("市场标的", ten, (t) => `<button class="sr-item" data-act="open-tender" data-id="${t.tender_id}"><span class="sr-type">标的</span><span class="sr-main"><strong>${esc(short(t.title, 34))}</strong><small>${esc(t.country)} · ${esc(t.status_raw)}</small></span></button>`);
    html += group("全球资本", wea, (w) => `<button class="sr-item" data-act="search-wealth" data-q="${esc(w.name_cn || w.name_en)}"><span class="sr-type">资本</span><span class="sr-main"><strong>${esc(w.name_cn || w.name_en)}</strong><small>${esc(w.country || "")} · ${esc(w.company || "")}</small></span></button>`);
    html += group("A股主体", con, (c) => `<button class="sr-item" data-act="search-contacts" data-q="${esc(c.abbr || c.code)}"><span class="sr-type">触达</span><span class="sr-main"><strong>${esc(c.abbr)} <span class="muted">${esc(c.code)}</span></strong><small>${esc(c.email || "无公开商务邮箱")}</small></span></button>`);
    box.innerHTML = html || `<div class="search-empty">没有命中。可尝试公司简称、股票代码、国家或邮箱域名。</div>`;
    box.classList.add("open");
  }

  function go(view, patch) {
    if (!VIEW_META[view]) return;
    if (patch) Object.assign(state, patch);
    hideSearch();
    const target = "#/" + view;
    if (location.hash === target) { state.view = view; renderView(); }
    else { location.hash = target; }
  }

  function renderView() {
    const meta = VIEW_META[state.view] || VIEW_META.overview;
    $("#pageTitle").textContent = meta.title;
    $("#pageEn").textContent = meta.en;
    $("#topAsOf").textContent = "AS OF " + D.meta.as_of;
    $("#footVersion").textContent = "v" + D.meta.version;
    renderSidebar();
    const view = $("#view");
    let html = "";
    if (state.view === "overview") html = renderOverview();
    else if (state.view === "signals") html = renderSignals();
    else if (state.view === "targets") html = renderTargets();
    else if (state.view === "tenders") html = renderTenders();
    else if (state.view === "wealth") html = renderWealth();
    else if (state.view === "contacts") html = renderContacts();
    else if (state.view === "ecosystem") html = renderEcosystem();
    else if (state.view === "research") html = renderResearch();
    else if (state.view === "tools") html = renderTools();
    else if (state.view === "evidence") html = renderEvidence();
    else if (state.view === "announcements") html = renderAnnouncements();
    else if (state.view === "opportunities") html = renderOpportunities();
    else if (state.view === "progress") html = renderProgress();
    else if (state.view === "demand") html = renderDemand();
    else if (state.view === "risk") html = renderRisk();
    else if (state.view === "overseas") html = renderOverseas();
    else if (state.view === "sources") html = renderSources();
    else if (state.view === "lineage") html = renderLineage();
    view.innerHTML = html;
    bindView();
    window.scrollTo({ top: 0, behavior: "instant" });
  }

  function layerHead(title, sub, action, view) {
    return `<div class="section-head"><div><h2>${title}</h2><p>${sub}</p></div>${action ? `<button class="link-btn" data-act="nav" data-view="${view}">${action} →</button>` : ""}</div>`;
  }

  function pageIntro(title, desc, sideLabel, sideValue, sideNote) {
    return `<div class="page-intro"><div><h2>${title}</h2><p>${desc}</p></div><div class="intro-side"><b>${sideValue}</b>${sideLabel}${sideNote ? `<br>${sideNote}` : ""}</div></div>`;
  }

  function kpi(icon, label, value, sub) {
    return `<div class="kpi"><div class="kpi-k">${ico(icon)}${label}</div><div class="kpi-v">${value}</div><div class="kpi-s">${sub}</div></div>`;
  }

  function renderOverview() {
    const k = D.overview.kpis;
    const chain = D.meta.chain;
    const byDue = {};
    (D.tenders.by_due || []).forEach((x) => { byDue[x.due_state] = x.count; });
    const countryRows = D.overview.countries.slice(0, 7).map((c) => {
      const max = Math.max.apply(null, D.overview.countries.map((x) => x.active || 0).concat([1]));
      return `<div class="bar-row clickable" data-act="tenders-country" data-country="${esc(c.country)}"><span class="bar-label">${esc(c.country)}</span><span class="bar-track"><span class="bar-fill" style="width:${Math.max(2, Math.round((c.active || 0) / max * 100))}%"></span></span><span class="bar-val">${num(c.active)}</span></div>`;
    }).join("");
    const demandRows = D.overview.product_demand.map((p) => `<div class="bar-row"><span class="bar-label">${esc(short(p.label, 11))}</span><span class="bar-track"><span class="bar-fill ${p.product_line === "guarantee" ? "gold" : (p.product_line === "ma_project" || p.product_line === "trade_finance" ? "alt" : "")}" style="width:${Math.max(3, Number(p.avg_strength) || 0)}%"></span></span><span class="bar-val">${Number(p.avg_strength || 0).toFixed(0)}</span></div>`).join("");
    const targetRows = D.overview.top_targets.map((e) => `<tr class="clickable" data-act="open-entity" data-id="${e.id}"><td><strong>${esc(e.name)}</strong><span class="sub">${esc(e.ticker || e.ownership || "")}</span></td><td>${badgeStage(e.stage)}</td><td>${topNeeds(e, 2)}</td><td class="num">${e.heat}</td></tr>`).join("");
    const latest = D.overview.latest_signals.map(signalRow).join("");
    const region = D.wealth.by_region || [];
    const regionMax = Math.max.apply(null, region.map((x) => x.count || 0).concat([1]));
    const regionRows = region.slice(0, 6).map((r) => `<div class="bar-row"><span class="bar-label">${esc(r.region_group)}</span><span class="bar-track"><span class="bar-fill" style="width:${Math.max(3, Math.round((r.count || 0) / regionMax * 100))}%"></span></span><span class="bar-val">${num(r.count)}</span></div>`).join("");
    const evidencePct = chain.ok ? 100 : 0;
    return `
      <section class="hero">
        <div>
          <div class="eyebrow"><span class="line"></span> GLOBAL REACH INTELLIGENCE · 2026</div>
          <h2>把公开信号，变成<em>可执行的跨境金融机会</em>。</h2>
          <p>从全球招标、企业公告与出海动态、资本网络与触达渠道中，识别谁在出海、走到哪一步、需要哪条产品线；每条判断都留下原始来源与可复算的证据链。</p>
          <div class="hero-actions">
            <button class="btn primary" data-act="nav" data-view="signals">打开信号雷达 ${ico("arrow")}</button>
            <button class="btn" data-act="nav" data-view="targets">查看目标企业</button>
            <button class="btn ghost" data-act="nav" data-view="evidence">检查证据链 ${ico("shield")}</button>
          </div>
        </div>
        <div class="hero-side">
          <div class="hero-side-top"><span class="status-dot"></span> EVIDENCE CHAIN · VERIFIED</div>
          <div class="hero-side-label">最新链哈希 / last chain hash</div>
          <div class="hero-hash">${esc(chain.last_hash.slice(0, 28))}…</div>
          <div class="hero-mini">
            <div><b>${num(chain.events_checked)}</b><span>审计事件 · 复算通过</span></div>
            <div><b>${num(chain.datasets_checked)}</b><span>数据集摘要 · 已封存</span></div>
            <div><b>${num(k.evidence)}</b><span>证据对象 · SHA-256</span></div>
            <div><b>${num(k.countries)}</b><span>招标国别 / 地区</span></div>
          </div>
        </div>
      </section>
      <div class="kpi-grid">
        ${kpi("building", "目标企业", num(k.targets), `${k.groups} 个集团 · ${k.targets - k.groups} 个上市主体`)}
        ${kpi("radar", "出海信号", num(k.signals), "海外项目 + 企业动态")}
        ${kpi("gavel", "活跃标的", num(k.active_tenders), `26 国 · ${num(byDue.open || 0)} 条可投`)}
        ${kpi("globe", "全球资本节点", num(k.wealth_current), `中国相关 ${num(k.wealth_china)} 人`)}
        ${kpi("mail", "A股触达主体", num(k.a_share), `${num(k.a_share_email)} 家有公开邮箱`)}
        ${kpi("shield", "证据对象", num(k.evidence), `${chain.ok ? "链校验通过" : "链校验异常"} · ${num(chain.datasets_checked)} 个数据集`)}
      </div>
      <div class="grid-2 wide-left">
        <section class="panel">
          <div class="panel-title"><h3>机会热力 · 招标国别</h3><small>按在招标的数 / 点击国别下钻</small></div>
          <div class="bars">${countryRows}</div>
          <div class="legend"><span><i></i>在招标的</span><span><i class="blue"></i>全量含已截标/历史</span></div>
        </section>
        <section class="panel">
          <div class="panel-title"><h3>产品线需求图谱</h3><small>规则强度 / 5 条产品线 + 保函前置</small></div>
          <div class="bars">${demandRows}</div>
          <div class="legend"><span><i></i>平均需求强度（0–100）</span><span>每条需求都带依据文本与敞口区间</span></div>
        </section>
      </div>
      <div class="grid-2 wide-left">
        <section class="panel">
          <div class="panel-title"><h3>机会热榜</h3><small>按企业热度 · 进度 · 金额 / 需求综合</small></div>
          <div class="table-wrap"><table><thead><tr><th>企业</th><th>当前进度</th><th>高相关产品线</th><th class="num">热度</th></tr></thead><tbody>${targetRows}</tbody></table></div>
        </section>
        <section class="panel">
          <div class="panel-title"><h3>最新信号</h3><small>事件日期排序</small></div>
          <div>${latest}</div>
        </section>
      </div>
      <div class="grid-3">
        <section class="panel">
          <div class="panel-title"><h3>全球资本走廊</h3><small>研究整理 / 非银行客户名单</small></div>
          <div class="bars">${regionRows}</div>
          <div class="legend"><span>中国 + 香港 ${num(k.wealth_china)} 人 · 用于全球网络转介</span></div>
        </section>
        <section class="panel">
          <div class="panel-title"><h3>供给侧生态</h3><small>渠道 / 寻源候选池</small></div>
          <div class="bars">
            <div class="bar-row"><span class="bar-label">细分渠道</span><span class="bar-track"><span class="bar-fill" style="width:${Math.min(100, k.channels / 2)}%"></span></span><span class="bar-val">${k.channels}</span></div>
            <div class="bar-row"><span class="bar-label">Gulf 候选</span><span class="bar-track"><span class="bar-fill alt" style="width:${Math.min(100, k.suppliers / 2.5)}%"></span></span><span class="bar-val">${k.suppliers}</span></div>
            <div class="bar-row"><span class="bar-label">商会/贸促会</span><span class="bar-track"><span class="bar-fill gold" style="width:${Math.min(100, k.chambers * 1.7)}%"></span></span><span class="bar-val">${k.chambers}</span></div>
          </div>
          <div class="legend"><span><i></i>已核验 / 部分核验 / 未核验逐条标注</span></div>
        </section>
        <section class="panel">
          <div class="panel-title"><h3>数据底座</h3><small>${D.evidence.datasets.length} 个数据集 / ${num(k.evidence)} 条证据</small></div>
          <div class="kv">
            <dt>入库方式</dt><dd>批量台账 + 工具数据库 + 研究登记</dd>
            <dt>留痕</dt><dd>每条证据 SHA-256；数据集摘要封存</dd>
            <dt>可追溯</dt><dd>事件 → 证据 → 原始文件 / 页 / 行</dd>
            <dt>边界</dt><dd>不持资金、不发起支付、不替人判责</dd>
          </div>
          <div class="legend"><span>校验状态：${chain.ok ? "通过" : "异常"}（${evidencePct}% 覆盖）</span></div>
        </section>
      </div>`;
  }

  function signalRow(s) {
    return `<button class="sr-item" data-act="open-signal" data-id="${s.id}" style="border-bottom:1px solid var(--border);border-radius:0;padding:10px 0;width:100%">
      <span class="sr-type">${TYPE_LABEL[s.signal_type] || "信号"}</span>
      <span class="sr-main"><strong>${esc(s.entity_name)} · ${esc(short(s.title, 34))}</strong><small>${esc(s.stage_label)} · ${esc(s.country || "—")} · ${fmtDate(s.event_date)}</small></span>
    </button>`;
  }

  function signalCard(s) {
    return `<article class="signal-card" data-act="open-signal" data-id="${s.id}">
      <div class="signal-top"><div class="signal-entity"><span class="dot"></span>${esc(s.entity_name)}</div>${badgeStage(s.stage)}</div>
      <div class="signal-title">${esc(s.title)}</div>
      <div class="signal-summary">${esc(s.summary || "—")}</div>
      <div class="signal-meta">
        <span>${esc(TYPE_LABEL[s.signal_type] || "信号")}</span>
        <span>${esc(s.country || "—")}</span>
        <span class="val">${esc(s.amount_text || (s.amount_high != null ? usdM(s.amount_high) : "金额未披露"))}</span>
        <span>${fmtDate(s.event_date)}</span>
        ${badgeConf(s.confidence)}
      </div>
    </article>`;
  }

  function filteredSignals() {
    const f = state.signal;
    const q = f.q.trim().toLowerCase();
    return D.signals.filter((s) => {
      if (f.type !== "all" && s.signal_type !== f.type) return false;
      if (f.stage !== "all" && s.stage !== f.stage) return false;
      if (f.country !== "all" && !String(s.country || "").includes(f.country)) return false;
      if (q && ![s.entity_name, s.title, s.summary, s.country, s.sector].some((x) => String(x || "").toLowerCase().includes(q))) return false;
      return true;
    });
  }

  function renderSignals() {
    const countries = Array.from(new Set(D.signals.map((s) => s.country).filter(Boolean))).sort();
    const stageCounts = {};
    D.signals.forEach((s) => { stageCounts[s.stage] = (stageCounts[s.stage] || 0) + 1; });
    return `
      ${pageIntro("谁在出海，走到哪一步？", "把公告、邮箱台账项目与一手披露中的海外动态，归一到企业主体并推断当前进度；每条信号都带事件日期、来源与证据编号。", "条企业级信号", num(counts.signals), `${counts.entities} 个目标主体 / ${D.overview.kpis.groups} 个集团`)}
      <div class="mini-stats">
        <span class="mini-stat"><b>${num(counts.signals)}</b>总信号</span>
        ${STAGE_ORDER.map((c) => `<span class="mini-stat"><b>${stageCounts[c] || 0}</b>${STAGE[c].label}</span>`).join("")}
      </div>
      <div class="filterbar">
        <input type="search" id="sigQ" placeholder="搜索企业 / 信号 / 国家…">
        <div class="chips" id="sigTypeChips">
          <button class="chip ${state.signal.type === "all" ? "active" : ""}" data-act="signal-type" data-value="all">全部类型</button>
          <button class="chip ${state.signal.type === "overseas_dynamic" ? "active" : ""}" data-act="signal-type" data-value="overseas_dynamic">出海动态</button>
          <button class="chip ${state.signal.type === "overseas_project" ? "active" : ""}" data-act="signal-type" data-value="overseas_project">海外项目</button>
        </div>
        <select id="sigCountry">
          <option value="all">全部国家/地区</option>
          ${countries.map((c) => `<option value="${esc(c)}" ${state.signal.country === c ? "selected" : ""}>${esc(c)}</option>`).join("")}
        </select>
        <span class="spacer"></span>
        <span class="result-count" id="sigCount"></span>
      </div>
      <div class="filterbar" style="margin-top:-8px">
        <label>进度</label>
        <div class="chips">
          <button class="chip ${state.signal.stage === "all" ? "active" : ""}" data-act="signal-stage" data-value="all">全部</button>
          ${STAGE_ORDER.map((c) => `<button class="chip ${state.signal.stage === c ? "active" : ""}" data-act="signal-stage" data-value="${c}">${STAGE[c].label}</button>`).join("")}
        </div>
      </div>
      <div id="signalList" class="signal-grid"></div>`;
  }

  function renderSignalList() {
    const rows = filteredSignals();
    const el = $("#signalList");
    if (!el) return;
    el.innerHTML = rows.length ? rows.map(signalCard).join("") : `<div class="empty" style="grid-column:1/-1">没有符合筛选条件的信号。调整关键词或放宽阶段。</div>`;
    const c = $("#sigCount");
    if (c) c.textContent = `命中 ${rows.length} / ${D.signals.length} 条`;
  }

  function renderTargets() {
    const stages = Array.from(new Set(D.entities.map((e) => e.stage))).sort();
    return `
      ${pageIntro("从已落点到早期信号，锁定下一个客户。", "集团与 A 股上市主体统一入表：进度取最高阶段，需求方向来自板块与交易结构，金额敞口只对已披露金额做区间估算。", "个目标企业", num(counts.entities), `${D.overview.kpis.groups} 个集团 · ${counts.entities - D.overview.kpis.groups} 个上市主体`)}
      <div class="filterbar">
        <input type="search" id="targetQ" placeholder="搜索企业、代码、行业…">
        <select id="targetStage"><option value="all">全部进度</option>${stages.map((s) => `<option value="${s}" ${state.target.stage === s ? "selected" : ""}>${STAGE[s] ? STAGE[s].label : s}</option>`).join("")}</select>
        <span class="spacer"></span><span class="result-count" id="targetCount"></span>
      </div>
      <div id="targetGrid" class="target-grid"></div>`;
  }

  function filteredTargets() {
    const q = state.target.q.trim().toLowerCase();
    return D.entities.filter((e) => {
      if (state.target.stage !== "all" && e.stage !== state.target.stage) return false;
      if (q && ![e.name, e.ticker, e.industry, e.profile, e.ownership].some((x) => String(x || "").toLowerCase().includes(q))) return false;
      return true;
    });
  }
  function targetCard(e) {
    return `<article class="target-card" data-act="open-entity" data-id="${e.id}">
      <div class="target-head"><div><div class="target-name">${esc(e.name)}</div><div class="target-sub">${esc(e.ticker || e.ownership || "集团/主体")} · ${esc(short(e.industry || "行业待细分", 24))}</div></div>${heatRing(e.heat)}</div>
      <div class="target-needs">${topNeeds(e, 2)}</div>
      <div class="target-countries">${(e.countries || []).slice(0, 3).map((c) => `<span class="tag">${esc(c.name)}</span>`).join("") || `<span class="tag">国家待核</span>`}</div>
      <div class="target-foot"><span>${badgeStage(e.stage)} · ${e.signal_count} 条信号</span><span class="arrow">查看画像 →</span></div>
    </article>`;
  }
  function renderTargetGrid() {
    const rows = filteredTargets();
    const el = $("#targetGrid");
    if (!el) return;
    el.innerHTML = rows.length ? rows.map(targetCard).join("") : `<div class="empty" style="grid-column:1/-1">没有符合条件的企业。</div>`;
    const c = $("#targetCount");
    if (c) c.textContent = `命中 ${rows.length} / ${D.entities.length} 家`;
  }

  function renderTenders() {
    const stats = {};
    (D.tenders.by_due || []).forEach((x) => { stats[x.due_state] = x.count; });
    const totalActive = D.tenders.by_country.reduce((a, c) => a + Number(c.active || 0), 0);
    const countries = D.tenders.by_country.map((c) => c.country);
    const categories = D.tenders.by_category.map((c) => c.category_group);
    return `
      ${pageIntro("26 个中东及其他主权市场的在招雷达。", "先看时效，再看板块。标为「在招」但截标日已过基准日的记录单独标注为 expired，不混入可投清单；每条标的保留原始状态、平台、置信度与证据编号。", "条活跃标的", num(totalActive), "数据截止 2026-12-07 · snapshot / API 双模式")}
      <div class="kpi-grid" style="grid-template-columns:repeat(4,minmax(0,1fr))">
        ${kpi("gavel", "在招标的", num(totalActive), `26 个国别 / 地区`)}
        ${kpi("check", "可投 / open", num(stats.open || 0), "截标日 ≥ 基准日")}
        ${kpi("radar", "待复核 / expired", num(stats.expired || 0), "原标签在招、截标日已过")}
        ${kpi("file", "截标日缺失", num(stats.unknown || 0), "保留待核，不参与到期排序")}
      </div>
      <div class="filterbar" style="margin-top:16px">
        <input type="search" id="tenderQ" placeholder="搜索标的、业主、编号…">
        <select id="tenderCountry"><option value="all">全部国家</option>${countries.map((c) => `<option value="${esc(c)}" ${state.tender.country === c ? "selected" : ""}>${esc(c)}</option>`).join("")}</select>
        <select id="tenderCategory"><option value="all">全部板块</option>${categories.map((c) => `<option value="${esc(c)}" ${state.tender.category === c ? "selected" : ""}>${esc(c)}</option>`).join("")}</select>
        <select id="tenderDue">
          <option value="all" ${state.tender.due === "all" ? "selected" : ""}>全部时效</option>
          <option value="open" ${state.tender.due === "open" ? "selected" : ""}>可投 open</option>
          <option value="expired" ${state.tender.due === "expired" ? "selected" : ""}>已过截标日</option>
          <option value="unknown" ${state.tender.due === "unknown" ? "selected" : ""}>待核</option>
        </select>
        <select id="tenderSort">
          <option value="importance" ${state.tender.sort === "importance" ? "selected" : ""}>按重要性</option>
          <option value="due" ${state.tender.sort === "due" ? "selected" : ""}>按截标日</option>
          <option value="publish" ${state.tender.sort === "publish" ? "selected" : ""}>按发布日</option>
        </select>
        <span class="spacer"></span><span class="result-count" id="tenderCount"></span>
      </div>
      <div id="tenderContent"></div>`;
  }

  function filteredTenders() {
    const f = state.tender;
    const q = f.q.trim().toLowerCase();
    let arr = D.tenders.rows.filter((t) => {
      if (f.country !== "all" && t.country !== f.country) return false;
      if (f.category !== "all" && t.category_group !== f.category) return false;
      if (f.due !== "all" && t.due_state !== f.due) return false;
      if (q && ![t.title, t.owner, t.tender_no, t.country].some((x) => String(x || "").toLowerCase().includes(q))) return false;
      return true;
    });
    if (f.sort === "due") arr = arr.slice().sort((a, b) => String(a.due_date || "9999").localeCompare(String(b.due_date || "9999")));
    else if (f.sort === "publish") arr = arr.slice().sort((a, b) => String(b.publish_date || "").localeCompare(String(a.publish_date || "")));
    else arr = arr.slice().sort((a, b) => Number(b.importance || 0) - Number(a.importance || 0));
    return arr;
  }
  function tenderTableHtml() {
    const arr = filteredTenders();
    const size = 25;
    const pages = Math.max(1, Math.ceil(arr.length / size));
    if (state.tender.page >= pages) state.tender.page = 0;
    const rows = arr.slice(state.tender.page * size, (state.tender.page + 1) * size);
    const enough = D.tenders.total > D.tenders.shown;
    const body = rows.length ? rows.map((t) => `<tr class="clickable" data-act="open-tender" data-id="${t.tender_id}"><td><strong>${esc(t.country)}</strong><span class="sub">${esc(short(t.platform || "—", 24))}</span></td><td><strong>${esc(short(t.title, 72))}</strong><span class="sub">${esc(short(t.owner || "业主未披露", 48))}</span></td><td><span class="tag">${esc(t.category_group || "其他")}</span></td><td>${t.due_date ? `<span class="pill ${t.due_state === "expired" ? "low" : "mid"}">${esc(t.due_state === "expired" ? "已过截标日" : dueLabel(t.due_state))}</span><span class="sub">${esc(t.due_date || "")}</span>` : `<span class="pill low">待核</span>`}</td><td>${esc(short(t.status_raw || "", 22))}</td><td>${badgeConf(t.confidence)}</td><td class="num">${Number(t.importance || 0).toFixed(0)}</td></tr>`).join("") : `<tr><td colspan="7" class="empty-row">没有符合条件的标的。</td></tr>`;
    return `<div class="table-wrap rounded"><table><thead><tr><th>国别 / 平台</th><th>标的 / 业主</th><th>板块</th><th>截标</th><th>原始口径</th><th>置信度</th><th class="num">重要性</th></tr></thead><tbody>${body}</tbody></table>
      <div class="pager"><span>快照展示 <b>${D.tenders.shown}</b> / 全量在招 <b>${num(D.tenders.total)}</b>${enough ? " · 启动 API 可检索全量" : ""}</span><div class="pager-btns"><button data-act="tender-page" data-page="${state.tender.page - 1}" ${state.tender.page === 0 ? "disabled" : ""}>上一页</button><span>第 <b>${state.tender.page + 1}</b> / ${pages} 页</span><button data-act="tender-page" data-page="${state.tender.page + 1}" ${state.tender.page >= pages - 1 ? "disabled" : ""}>下一页</button></div></div></div>`;
  }
  function dueLabel(s) { return TENDER_DUE[s] || s || "—"; }
  function updateTenderContent() {
    const el = $("#tenderContent");
    if (el) el.innerHTML = tenderTableHtml();
    const c = $("#tenderCount");
    if (c) { const n = filteredTenders().length; c.textContent = `命中 ${n} / 快照 ${D.tenders.shown}`; }
  }

  function renderWealth() {
    const w = D.wealth;
    const regions = w.by_region || [];
    const max = Math.max.apply(null, regions.map((x) => x.count || 0).concat([1]));
    const regionRows = regions.slice(0, 8).map((r) => `<div class="bar-row"><span class="bar-label">${esc(r.region_group)}</span><span class="bar-track"><span class="bar-fill gold" style="width:${Math.max(3, Math.round((r.count || 0) / max * 100))}%"></span></span><span class="bar-val">${num(r.count)}</span></div>`).join("");
    const top = (w.top || []).slice(0, 5).map((p) => `<tr class="clickable" data-act="open-wealth" data-id="${p.person_id}"><td class="primary">${esc(p.name_cn || p.name_en)}</td><td>${esc(short(p.company || "—", 24))}</td><td>${esc(p.country || "—")}</td><td class="num">${bn(p.wealth_2025_bn)}</td></tr>`).join("");
    return `
      ${pageIntro("全球资本网络，不只是名单。", `2000–2025 财富 Mapping：当前榜 ${num(w.current_records)} 条记录（${num(w.current_unique_names)} 位唯一姓名），并保留 2000–2015 历史轨迹。用于全球网络联动、家族办公室与私行转介，不把它冒充银行客户名单。`, "位当前榜富豪", num(w.current_records), `中国相关 ${num(w.china_related)} 位 · 合计 $${num(w.current_total_bn_usd)}B`)}
      <div class="kpi-grid" style="grid-template-columns:repeat(4,minmax(0,1fr))">
        ${kpi("globe", "当前榜记录", num(w.current_records), `覆盖 ${w.countries} 个国家/地区`)}
        ${kpi("spark", "财富合计", "$" + num(w.current_total_bn_usd) + "B", "2025 年口径 / 十亿美元")}
        ${kpi("building", "中国相关", num(w.china_related), "中国大陆 / 香港")}
        ${kpi("database", "历史人物", num(w.legacy_people), `2000–2015 期 / 共 ${num(w.total_people)} 人`)}
      </div>
      <div class="grid-2 wide-left">
        <section class="panel">
          <div class="panel-title"><h3>资本地域分布</h3><small>当前榜 / 按研究区域</small></div>
          <div class="bars">${regionRows}</div>
          <div class="legend"><span>重复姓名 ${w.duplicate_current} 条：保留原始区域口径并标记，不静默合并</span></div>
        </section>
        <section class="panel">
          <div class="panel-title"><h3>财富榜首屏</h3><small>按 2025 财富排序</small></div>
          <div class="table-wrap"><table style="min-width:440px"><thead><tr><th>人物</th><th>公司</th><th>国家</th><th class="num">财富</th></tr></thead><tbody>${top}</tbody></table></div>
        </section>
      </div>
      <div class="filterbar" style="margin-top:16px">
        <input type="search" id="wealthQ" placeholder="搜索姓名、公司、行业…">
        <select id="wealthRegion"><option value="all">全部区域</option>${regions.map((r) => `<option value="${esc(r.region_group)}" ${state.wealth.region === r.region_group ? "selected" : ""}>${esc(r.region_group)}</option>`).join("")}</select>
        <span class="spacer"></span><span class="result-count" id="wealthCount"></span>
      </div>
      <div id="wealthContent"></div>`;
  }

  function filteredWealth() {
    const f = state.wealth;
    const q = f.q.trim().toLowerCase();
    return D.wealth.people.filter((w) => {
      if (f.region !== "all" && w.region_group !== f.region) return false;
      if (q && ![w.name_cn, w.name_en, w.company, w.industry, w.country].some((x) => String(x || "").toLowerCase().includes(q))) return false;
      return true;
    });
  }
  function wealthTableHtml() {
    const arr = filteredWealth();
    const size = 25;
    const pages = Math.max(1, Math.ceil(arr.length / size));
    if (state.wealth.page >= pages) state.wealth.page = 0;
    const rows = arr.slice(state.wealth.page * size, (state.wealth.page + 1) * size);
    const body = rows.length ? rows.map((p) => `<tr class="clickable" data-act="open-wealth" data-id="${p.person_id}"><td><strong>${esc(p.name_cn || p.name_en)}</strong><span class="sub">${esc(short(p.name_en || "", 36))}</span></td><td>${esc(short(p.company || "—", 30))}</td><td>${esc(p.country || "—")}<span class="sub">${esc(p.region_group || "")}</span></td><td>${esc(short(p.industry || "—", 20))}</td><td class="num">${bn(p.wealth_2025_bn)}</td><td class="num">${esc(p.rank_2025 || "—")}</td><td>${p.is_china_related ? `<span class="pill high">中国相关</span>` : ""}</td></tr>`).join("") : `<tr><td colspan="7" class="empty-row">没有命中人物。</td></tr>`;
    return `<div class="table-wrap rounded"><table><thead><tr><th>人物</th><th>公司</th><th>国家/区域</th><th>行业</th><th class="num">2025 财富</th><th class="num">排名</th><th>标签</th></tr></thead><tbody>${body}</tbody></table><div class="pager"><span>命中 <b>${arr.length}</b> / ${D.wealth.people.length} 条当前榜记录</span><div class="pager-btns"><button data-act="wealth-page" data-page="${state.wealth.page - 1}" ${state.wealth.page === 0 ? "disabled" : ""}>上一页</button><span>第 <b>${state.wealth.page + 1}</b> / ${pages} 页</span><button data-act="wealth-page" data-page="${state.wealth.page + 1}" ${state.wealth.page >= pages - 1 ? "disabled" : ""}>下一页</button></div></div></div>`;
  }
  function updateWealthContent() {
    const el = $("#wealthContent");
    if (el) el.innerHTML = wealthTableHtml();
    const c = $("#wealthCount");
    if (c) c.textContent = `命中 ${filteredWealth().length} / ${D.wealth.people.length} 条`;
  }

  function renderContacts() {
    const st = D.contacts.stats;
    const tabs = [
      ["master", "A股主数据", st.master_total], ["overseas", "出海企业联系人", st.overseas_contacts], ["chambers", "商会 / 贸促会", st.chambers_total]
    ];
    const only = state.contacts.tab === "master";
    return `
      ${pageIntro("触达，不是猜邮箱。", "A 股 6,193 家主体全量入表，5,939 家有公开商务邮箱；34 个已核验出海主体、57 个商会与贸促会渠道逐条附来源。邮箱只作触达字段，不据此推断出海意图。", "个 A 股主体", num(st.master_total), `${num(st.master_with_email)} 有邮箱 · ${st.master_no_email} 缺失`)}
      <div class="kpi-grid" style="grid-template-columns:repeat(4,minmax(0,1fr))">
        ${kpi("mail", "A股主体", num(st.master_total), `邮箱覆盖 ${Math.round(st.master_with_email / st.master_total * 100)}%`)}
        ${kpi("users", "出海企业联系人", num(st.overseas_contacts), `${st.overseas_companies} 家公司 / 已核验`)}
        ${kpi("network", "商会 / 贸促会", num(st.chambers_total), `国内 ${st.chambers_domestic} · 中东 ${st.chambers_middle_east}`)}
        ${kpi("shield", "缺失单列", num(st.master_no_email), "不补零、不伪造联系方式")}
      </div>
      <div class="tabbar" style="margin-top:16px">${tabs.map(([id, label, n]) => `<button class="tab ${state.contacts.tab === id ? "active" : ""}" data-act="contacts-tab" data-tab="${id}">${label} <span class="muted">${n}</span></button>`).join("")}</div>
      <div class="filterbar">
        <input type="search" id="contactsQ" placeholder="搜索公司、代码、邮箱、地区…">
        ${only ? `<button class="chip ${state.contacts.onlyEmail ? "active" : ""}" data-act="contacts-email-toggle">仅看有邮箱</button>` : ""}
        <span class="spacer"></span><span class="result-count" id="contactsCount"></span>
      </div>
      <div id="contactsContent"></div>`;
  }
  function filteredContacts() {
    const f = state.contacts;
    const q = f.q.trim().toLowerCase();
    if (f.tab === "master") {
      return D.contacts.master.filter((c) => {
        if (f.onlyEmail && !c.email) return false;
        return !q || [c.abbr, c.full_name, c.code, c.email, c.industry, c.province].some((x) => String(x || "").toLowerCase().includes(q));
      });
    }
    if (f.tab === "chambers") {
      return D.contacts.chambers.filter((c) => !q || [c.name, c.region, c.email, c.dept_function, c.source].some((x) => String(x || "").toLowerCase().includes(q)));
    }
    return D.contacts.overseas_contacts.filter((c) => !q || [c.company_name, c.email, c.email_type, c.source, c.role].some((x) => String(x || "").toLowerCase().includes(q)));
  }
  function contactsTableHtml() {
    const f = state.contacts;
    const arr = filteredContacts();
    const size = 28;
    const pages = Math.max(1, Math.ceil(arr.length / size));
    if (f.page >= pages) f.page = 0;
    const rows = arr.slice(f.page * size, (f.page + 1) * size);
    let head, body;
    if (f.tab === "master") {
      head = `<tr><th>证券代码 / 简称</th><th>行业</th><th>省份</th><th>公开商务邮箱</th><th>网址</th><th>来源 / 置信度</th></tr>`;
      body = rows.length ? rows.map((c) => `<tr><td><strong>${esc(c.abbr)}</strong><span class="sub">${esc(c.code)}</span></td><td>${esc(short(c.industry || "—", 26))}</td><td>${esc(c.province || "—")}</td><td>${c.email ? `<a href="mailto:${esc(c.email)}">${esc(c.email)}</a>` : `<span class="muted">无公开邮箱</span>`}</td><td>${c.website ? `<span class="sub">${esc(short(c.website, 28))}</span>` : "—"}</td><td>${badgeConf(c.confidence)}<span class="sub">${esc(short(c.source || "", 24))}</span></td></tr>`).join("") : `<tr><td colspan="6" class="empty-row">没有命中。</td></tr>`;
    } else if (f.tab === "chambers") {
      head = `<tr><th>区域 / 机构</th><th>类型</th><th>部门/职能</th><th>邮箱</th><th>电话/网址</th><th>来源</th></tr>`;
      body = rows.length ? rows.map((c) => `<tr><td><strong>${esc(c.name)}</strong><span class="sub">${esc(c.region)} · ${c.scope === "domestic" ? "国内" : "中东"}</span></td><td>${esc(short(c.chamber_type || "—", 20))}</td><td>${esc(short(c.dept_function || "—", 28))}</td><td>${c.email ? `<a href="mailto:${esc(c.email)}">${esc(c.email)}</a>` : `<span class="muted">未披露</span>`}</td><td>${esc(c.phone || "")}${c.website ? `<span class="sub">${esc(short(c.website, 28))}</span>` : ""}</td><td>${badgeConf(c.confidence)}<span class="sub">${esc(short(c.source || "", 24))}</span></td></tr>`).join("") : `<tr><td colspan="6" class="empty-row">没有命中。</td></tr>`;
    } else {
      head = `<tr><th>公司</th><th>邮箱类型</th><th>邮箱</th><th>来源</th><th>采集</th></tr>`;
      body = rows.length ? rows.map((c) => `<tr class="clickable" data-act="open-entity" data-id="${c.entity_id}"><td><strong>${esc(c.company_name)}</strong><span class="sub">${esc(c.role || "")}</span></td><td>${esc(c.email_type || "—")}</td><td><a href="mailto:${esc(c.email)}" onclick="event.stopPropagation()">${esc(c.email)}</a></td><td>${badgeConf(c.confidence)}<span class="sub">${esc(short(c.source || "", 36))}</span></td><td>${fmtDate(c.collected_at)}</td></tr>`).join("") : `<tr><td colspan="5" class="empty-row">没有命中。</td></tr>`;
    }
    return `<div class="table-wrap rounded"><table>${"<thead>" + head + "</thead>"}<tbody>${body}</tbody></table><div class="pager"><span>命中 <b>${arr.length}</b> 条</span><div class="pager-btns"><button data-act="contacts-page" data-page="${f.page - 1}" ${f.page === 0 ? "disabled" : ""}>上一页</button><span>第 <b>${f.page + 1}</b> / ${pages} 页</span><button data-act="contacts-page" data-page="${f.page + 1}" ${f.page >= pages - 1 ? "disabled" : ""}>下一页</button></div></div></div>`;
  }
  function updateContactsContent() {
    const el = $("#contactsContent");
    if (el) el.innerHTML = contactsTableHtml();
    const c = $("#contactsCount");
    if (c) c.textContent = `命中 ${filteredContacts().length} 条`;
  }

  function renderEcosystem() {
    const s = D.ecosystem.stats;
    const lineRows = (s.lines || []).map((l) => `<div class="bar-row"><span class="bar-label">${esc(short(l.line, 16))}</span><span class="bar-track"><span class="bar-fill" style="width:${Math.max(4, Math.round((l.count || 0) / Math.max.apply(null, s.lines.map((x) => x.count || 0).concat([1])) * 100))}%"></span></span><span class="bar-val">${l.count}</span></div>`).join("");
    const verify = s.verify_dist || {};
    return `
      ${pageIntro("需求侧、交付侧、供给侧，用同一张图对齐。", "招标业主定义需求场景；项目与上市主体是交付侧；171 条渠道、221 个 Gulf 寻源候选与 57 个商会构成供给侧。银行产品线插在资金与结算的每个交接点上。", "个生态节点", num(counts.entities + s.channels + s.suppliers + counts.chambers), `${s.channels} 条渠道 / ${s.excluded} 条排除保留`)}
      <div class="chain-visual" style="margin-bottom:16px">
        <div class="chain-node"><small>DEMAND · 需求侧</small><strong>主权业主与招标标的</strong><span class="chain-num">${num(D.overview.kpis.active_tenders)}</span><p>26 国 / 14,629 活跃标的；按国别、板块、截标时效分层。</p></div>
        <div class="chain-node"><small>DELIVERY · 交付侧</small><strong>总包 / EPC / 上市主体</strong><span class="chain-num">${num(D.overview.kpis.targets)}</span><p>15 个集团 + 29 个上市主体；44 个海外项目 + 33 条出海动态。</p></div>
        <div class="chain-node"><small>SUPPLY · 供给侧</small><strong>渠道 / 寻源 / 商会</strong><span class="chain-num">${num(s.channels + s.suppliers)}</span><p>171 条细分渠道 + 221 个 Gulf 候选 + 57 个商会/贸促会；排除项保留理由。</p></div>
        <div class="chain-node"><small>FINANCE · 金融侧</small><strong>产品线与敞口</strong><span class="chain-num">${num(counts.needs)}</span><p>5 条产品线 + 保函前置；每条需求带强度、依据与（如有）金额区间。</p></div>
      </div>
      <div class="grid-2">
        <section class="panel">
          <div class="panel-title"><h3>渠道结构 · 四条线</h3><small>${s.channels} 条有效渠道 / 171 条原始</small></div>
          <div class="bars">${lineRows}</div>
          <div class="legend"><span><i></i>已核验</span><span><i class="blue"></i>部分核验</span><span><i class="gold"></i>未核验</span></div>
        </section>
        <section class="panel">
          <div class="panel-title"><h3>核验分布</h3><small>逐条可回溯至来源 URL</small></div>
          <div class="bars">
            ${["已核验", "部分核验", "未核验"].map((k) => `<div class="bar-row"><span class="bar-label">${k}</span><span class="bar-track"><span class="bar-fill ${k === "未核验" ? "gold" : ""}" style="width:${Math.max(2, Math.round((verify[k] || 0) / Math.max(1, s.channels) * 100))}%"></span></span><span class="bar-val">${verify[k] || 0}</span></div>`).join("")}
          </div>
          <div class="legend"><span>排除记录 ${s.excluded} 条，含核验理由与来源；拒绝也留痕。</span></div>
        </section>
      </div>
      <div class="filterbar" style="margin-top:16px">
        <input type="search" id="ecoQ" placeholder="搜索渠道名称、类别、资金/资质字段…">
        <select id="ecoVerify"><option value="all">全部核验状态</option>${["已核验", "部分核验", "未核验"].map((v) => `<option value="${v}" ${state.ecosystem.verification === v ? "selected" : ""}>${v}</option>`).join("")}</select>
        <span class="spacer"></span><span class="result-count" id="ecoCount"></span>
      </div>
      <div id="ecoContent"></div>
      <div class="grid-2" style="margin-top:14px">
        <section class="panel">
          <div class="panel-title"><h3>Gulf 寻源候选池</h3><small>221 条 / 来源可核</small></div>
          <div class="table-wrap"><table style="min-width:480px"><thead><tr><th>主体</th><th>国家</th><th>品类</th><th>状态</th></tr></thead><tbody>${D.ecosystem.suppliers.slice(0, 12).map((x) => `<tr><td><strong>${esc(short(x.name, 30))}</strong><span class="sub">${esc(x.source_kind || "")}</span></td><td>${esc(x.country || "—")}</td><td>${esc(x.category || "—")}</td><td><span class="pill ${x.verification_state === "verified" ? "high" : "mid"}">${esc(x.verification_state || "pending")}</span></td></tr>`).join("")}</tbody></table></div>
        </section>
        <section class="panel">
          <div class="panel-title"><h3>经核验排除</h3><small>避免走弯路</small></div>
          <div style="display:flex;flex-direction:column;gap:8px">${D.ecosystem.channels.filter((c) => c.role === "excluded").slice(0, 8).map((c) => `<div style="padding:9px 11px;border:1px solid var(--border);border-radius:9px;background:var(--soft)"><strong style="font-size:11px;color:var(--text)">${esc(c.name)}</strong><span class="sub" style="display:block;color:var(--dim);font-size:10px;margin-top:3px;line-height:1.55">${esc(short(c.reason || "", 100))}</span></div>`).join("")}</div>
        </section>
      </div>`;
  }
  function filteredChannels() {
    const f = state.ecosystem;
    const q = f.q.trim().toLowerCase();
    return D.ecosystem.channels.filter((c) => {
      if (c.role !== "channel") return false;
      if (f.verification !== "all" && c.verification !== f.verification) return false;
      return !q || [c.name, c.line, c.category, c.detail, c.finance, c.qualification, c.region].some((x) => String(x || "").toLowerCase().includes(q));
    });
  }
  function channelTableHtml() {
    const arr = filteredChannels();
    const size = 12;
    const pages = Math.max(1, Math.ceil(arr.length / size));
    if (state.ecosystem.page >= pages) state.ecosystem.page = 0;
    const rows = arr.slice(state.ecosystem.page * size, (state.ecosystem.page + 1) * size);
    const body = rows.length ? rows.map((c) => `<tr class="clickable" data-act="open-channel" data-id="${c.channel_id}"><td><strong>${esc(short(c.name, 40))}</strong><span class="sub">${esc(c.category || "—")}</span></td><td>${esc(short(c.line, 18))}</td><td>${esc(short(c.group_name || "—", 26))}</td><td>${badgeConf(c.verification)}<span class="sub">${c.source_count || 0} 个来源</span></td><td>${esc(short(c.finance || "须询价/须尽调", 28))}</td></tr>`).join("") : `<tr><td colspan="5" class="empty-row">没有符合条件。</td></tr>`;
    return `<div class="table-wrap rounded"><table><thead><tr><th>渠道主体</th><th>业务线</th><th>分层</th><th>核验</th><th>金融能力线索</th></tr></thead><tbody>${body}</tbody></table><div class="pager"><span>命中 <b>${arr.length}</b> 条有效渠道</span><div class="pager-btns"><button data-act="eco-page" data-page="${state.ecosystem.page - 1}" ${state.ecosystem.page === 0 ? "disabled" : ""}>上一页</button><span>第 <b>${state.ecosystem.page + 1}</b> / ${pages} 页</span><button data-act="eco-page" data-page="${state.ecosystem.page + 1}" ${state.ecosystem.page >= pages - 1 ? "disabled" : ""}>下一页</button></div></div></div>`;
  }
  function updateEcoContent() {
    const el = $("#ecoContent");
    if (el) el.innerHTML = channelTableHtml();
    const c = $("#ecoCount");
    if (c) c.textContent = `命中 ${filteredChannels().length} 条`;
  }

  function renderResearch() {
    const r = D.research;
    const tabs = [["artifacts", "ValueSight 样例"], ["datasets", "量化数据目录"], ["runs", "研究轮次"], ["sources", "数据源状态"]];
    return `
      ${pageIntro("研究能力，接在数据底座上。", "ValueSight 的 23 个分析子智能体与 8 张样例结论卡、QRG 的数据治理目录与研究轮次统一登记；样例卡是演示数据，不构成投资建议。", "个已登记研究单元", num(r.stats.datasets + r.stats.runs), `${r.stats.sources} 个数据源 · ${r.stats.artifacts} 张样例卡`)}
      <div class="kpi-grid" style="grid-template-columns:repeat(4,minmax(0,1fr))">
        ${kpi("book", "ValueSight 模块", num(r.stats.artifacts), "8 张样例结论卡 / 演示")}
        ${kpi("database", "QRG 数据集", num(r.stats.datasets), `${num(r.stats.datasets_available)} 个 AVAILABLE`)}
        ${kpi("radar", "研究轮次", num(r.stats.runs), "run.json / 含结论码")}
        ${kpi("network", "数据源", num(r.stats.sources), `${num(r.stats.sources_active)} 个 ACTIVE`)}
      </div>
      <div class="tabbar" style="margin-top:16px">${tabs.map(([id, label]) => `<button class="tab ${state.research.tab === id ? "active" : ""}" data-act="research-tab" data-tab="${id}">${label}</button>`).join("")}</div>
      <div id="researchContent"></div>`;
  }
  function researchContent() {
    const f = state.research;
    const tabs = f.tab;
    if (tabs === "artifacts") {
      const q = f.q.trim().toLowerCase();
      const arr = D.research.artifacts.filter((a) => !q || [a.label, a.target, a.verdict, a.artifact_id].some((x) => String(x || "").toLowerCase().includes(q)));
      const cards = arr.map((a) => `<article class="artifact" data-act="open-artifact" data-id="${a.artifact_id}"><div class="artifact-top"><span class="pill blue">${esc(a.artifact_id)}</span><span class="pill">${esc(a.confidence || "样例")}</span></div><h4>${esc(a.label)}</h4><div class="artifact-target">${esc(a.target)}</div><p>${esc(a.verdict)}</p><small>${esc(a.period || "")} · ${a.sources_count} 个来源 · ${esc(a.path || "")}</small></article>`).join("");
      return `<div class="note accent"><b>接入边界</b>：ValueSight 索引 runnable=false；这里展示的是已落盘的样例结论卡与提示词目录，实时分析需在 DSH 中调用执行器。</div><div class="filterbar"><input type="search" id="researchQ" placeholder="搜索模块、标的、结论…"><span class="spacer"></span><span class="result-count" id="researchCount">${arr.length} / ${D.research.artifacts.length} 张</span></div><div id="researchList" class="artifact-grid">${cards || `<div class="empty" style="grid-column:1/-1">没有命中。</div>`}</div>`;
    }
    if (tabs === "datasets") {
      return `<div class="filterbar"><input type="search" id="researchQ" placeholder="搜索数据集 ID、路径、备注…"><select id="researchStatus"><option value="all">全部状态</option>${Array.from(new Set(D.research.datasets.map((d) => d.status))).map((x) => `<option value="${esc(x)}" ${f.status === x ? "selected" : ""}>${esc(x)}</option>`).join("")}</select><span class="spacer"></span><span class="result-count" id="researchCount"></span></div><div id="researchList"></div>`;
    }
    if (tabs === "runs") {
      return `<div class="filterbar"><input type="search" id="researchQ" placeholder="搜索 run、家族、结论…"><span class="spacer"></span><span class="result-count" id="researchCount"></span></div><div id="researchList"></div>`;
    }
    return `<div class="filterbar"><input type="search" id="researchQ" placeholder="搜索数据源、状态、覆盖…"><span class="spacer"></span><span class="result-count" id="researchCount"></span></div><div id="researchList" class="grid-2"></div>`;
  }
  function filteredResearch() {
    const f = state.research;
    const q = f.q.trim().toLowerCase();
    if (f.tab === "artifacts") return D.research.artifacts.filter((a) => !q || [a.label, a.target, a.verdict, a.artifact_id].some((x) => String(x || "").toLowerCase().includes(q)));
    if (f.tab === "datasets") return D.research.datasets.filter((d) => {
      if (f.status !== "all" && d.status !== f.status) return false;
      return !q || [d.dataset_id, d.path, d.note, d.source_id, d.format].some((x) => String(x || "").toLowerCase().includes(q));
    });
    if (f.tab === "runs") return D.research.runs.filter((d) => !q || [d.run_id, d.title, d.family, d.verdict_code, d.verdict_note].some((x) => String(x || "").toLowerCase().includes(q)));
    if (f.tab === "sources") return D.research.sources.filter((d) => !q || [d.name, d.source_id, d.status, d.coverage].some((x) => String(x || "").toLowerCase().includes(q)));
    return [];
  }
  function researchListHtml() {
    const f = state.research;
    const arr = filteredResearch();
    const size = 25;
    const pages = Math.max(1, Math.ceil(arr.length / size));
    if (f.page >= pages) f.page = 0;
    const rows = arr.slice(f.page * size, (f.page + 1) * size);
    if (f.tab === "artifacts") {
      return `<div id="researchList" class="artifact-grid">${arr.map((a) => `<article class="artifact" data-act="open-artifact" data-id="${a.artifact_id}"><div class="artifact-top"><span class="pill blue">${esc(a.artifact_id)}</span><span class="pill">${esc(a.confidence || "样例")}</span></div><h4>${esc(a.label)}</h4><div class="artifact-target">${esc(a.target)}</div><p>${esc(a.verdict)}</p><small>${esc(a.period || "")} · ${a.sources_count} 个来源 · ${esc(a.path || "")}</small></article>`).join("") || `<div class="empty" style="grid-column:1/-1">没有命中。</div>`}</div>`;
    }
    if (f.tab === "datasets") {
      const body = rows.length ? rows.map((d) => `<tr><td><strong>${esc(short(d.dataset_id, 28))}</strong><span class="sub">${esc(short(d.path || "", 42))}</span></td><td><span class="pill ${d.status === "AVAILABLE" ? "high" : "mid"}">${esc(d.status || "—")}</span></td><td>${esc(d.format || "—")}</td><td>${esc(short(d.coverage_start || "—", 10))} – ${esc(short(d.coverage_end || "—", 10))}</td><td class="num">${d.gaps_count || 0}</td><td class="num">${d.consumers_count || 0}</td></tr>`).join("") : `<tr><td colspan="6" class="empty-row">没有命中。</td></tr>`;
      return `<div class="table-wrap rounded"><table><thead><tr><th>数据集</th><th>状态</th><th>格式</th><th>覆盖期</th><th class="num">缺口</th><th class="num">引用方</th></tr></thead><tbody>${body}</tbody></table><div class="pager"><span>命中 <b>${arr.length}</b> / ${D.research.datasets.length} 个数据集</span><div class="pager-btns"><button data-act="research-page" data-page="${f.page - 1}" ${f.page === 0 ? "disabled" : ""}>上一页</button><span>第 <b>${f.page + 1}</b> / ${pages} 页</span><button data-act="research-page" data-page="${f.page + 1}" ${f.page >= pages - 1 ? "disabled" : ""}>下一页</button></div></div></div>`;
    }
    if (f.tab === "runs") {
      const body = rows.length ? rows.map((d) => `<tr><td><strong>${esc(short(d.run_id, 24))}</strong><span class="sub">${esc(d.family || "")}</span></td><td>${esc(short(d.title || "—", 58))}</td><td><span class="pill ${String(d.verdict_code).startsWith("CONFIRMED") ? "high" : String(d.verdict_code).startsWith("NEGATIVE") ? "low" : "mid"}">${esc(d.verdict_code || "—")}</span></td><td>${fmtDate(d.created_at)}</td><td>${esc(short(d.mode || "—", 12))}</td></tr>`).join("") : `<tr><td colspan="5" class="empty-row">没有命中。</td></tr>`;
      return `<div class="table-wrap rounded"><table><thead><tr><th>Run</th><th>研究问题 / 标题</th><th>结论码</th><th>日期</th><th>模式</th></tr></thead><tbody>${body}</tbody></table><div class="pager"><span>命中 <b>${arr.length}</b> / ${D.research.runs.length} 个 run</span><div class="pager-btns"><button data-act="research-page" data-page="${f.page - 1}" ${f.page === 0 ? "disabled" : ""}>上一页</button><span>第 <b>${f.page + 1}</b> / ${pages} 页</span><button data-act="research-page" data-page="${f.page + 1}" ${f.page >= pages - 1 ? "disabled" : ""}>下一页</button></div></div></div>`;
    }
    const cards = arr.map((s) => `<div class="panel"><div class="panel-title"><h3>${esc(s.name)}</h3><span class="pill ${s.status === "ACTIVE" ? "high" : s.status === "BLOCKED" ? "low" : "mid"}">${esc(s.status || "—")}</span></div><div class="kv"><dt>类型 / 层级</dt><dd>${esc(s.source_type || "—")} / ${esc(s.tier || "—")}</dd><dt>覆盖</dt><dd>${esc(short(s.coverage || "—", 100))}</dd><dt>状态说明</dt><dd>${esc(short(s.status_reason || "—", 100))}</dd><dt>上游</dt><dd>${esc(short(s.upstream || "—", 80))}</dd></div></div>`).join("");
    return `<div class="grid-2">${cards || `<div class="empty" style="grid-column:1/-1">没有命中。</div>`}</div>`;
  }
  function updateResearchContent() {
    const el = $("#researchList");
    if (!el) return;
    el.outerHTML = researchListHtml();
    const c = $("#researchCount");
    if (c) {
      const f = state.research;
      const n = filteredResearch().length;
      c.textContent = f.tab === "artifacts" ? `命中 ${n} / ${D.research.artifacts.length} 张`
        : f.tab === "datasets" ? `命中 ${n} / ${D.research.datasets.length} 个数据集`
        : f.tab === "runs" ? `命中 ${n} / ${D.research.runs.length} 个 run`
        : `命中 ${n} 个数据源`;
    }
  }

  function renderTools() {
    const labels = { suppliers: "候选供给", audit_events: "审计事件", systems: "系统", domains: "领域", agents: "子智能体", prompt_files: "提示词", sample_cards: "样例卡", datasets: "数据集", sources: "数据源", runs: "研究轮次", tools: "工具面", refusals: "拒绝记录" };
    const cards = D.tools.items.map((t) => {
      const stats = Object.entries(t.stats || {}).slice(0, 4).map(([k, v]) => `<div class="tool-stat"><b>${typeof v === "number" ? num(v) : esc(v)}</b><span>${labels[k] || k}</span></div>`).join("");
      return `<article class="tool-card"><div class="tool-head"><div><h3>${esc(t.name)}</h3><div class="tool-provider">${esc(t.provider)} · ${esc(t.mode || "")}</div></div><span class="tool-status">${esc(t.status)}</span></div><div class="tool-stats">${stats}</div><ul>${(t.capabilities || []).map((x) => `<li>${esc(x)}</li>`).join("")}</ul><div class="tool-note">${esc(t.notes || "")}</div></article>`;
    }).join("");
    return `
      ${pageIntro("把工具接进同一条数据动脉。", "Gulf 寻源、ValueSight、QRG 与浏览器采集通道都已登记版本、能力、数据落点与限制；这一页回答「接了什么、能做什么、还缺什么」。", "个工具 / 通道", num(D.tools.items.length), `${num(counts.evidence)} 条证据 · 只读 API`)}
      <div class="tool-grid">${cards}</div>
      <div class="section-head"><div><h2>数据动脉</h2><p>原始台账 / 工具库 → 统一对象与证据 → 面向客户经理的视图</p></div></div>
      <div class="chain-visual">
        <div class="chain-node"><small>INGEST</small><strong>原始数据与工具</strong><span class="chain-num">${D.evidence.datasets.length}</span><p>xlsx / sqlite / json / 研究登记 / 运行时浏览器通道。</p></div>
        <div class="chain-node"><small>NORMALIZE</small><strong>归一与实体解析</strong><span class="chain-num">${num(counts.entities)}</span><p>集团 ↔ 上市主体 ↔ 子公司/项目；阶段与需求规则可复算。</p></div>
        <div class="chain-node"><small>EVIDENCE</small><strong>留痕与封存</strong><span class="chain-num">${num(counts.evidence)}</span><p>原始字段 + SHA-256 + 数据集摘要 + append-only 审计链。</p></div>
        <div class="chain-node"><small>DISTRIBUTE</small><strong>产品与 API</strong><span class="chain-num">10</span><p>企业画像、市场标的、触达名单、研究目录与证据审计。</p></div>
      </div>
      <div class="section-head"><div><h2>下一步采集计划</h2><p>当前 Phase 1 已并入存量台账与工具输出；P1 增量扫描按以下四类公开信号补齐</p></div></div>
      <div class="next-grid">
        <div class="next-card"><small>P1 · 公告</small><strong>上市公司公告</strong><p>交易所/巨潮公告、ODI 备案、海外投资、重大合同；扫描「拟设立/中标/签署」等早期措辞。</p></div>
        <div class="next-card"><small>P1 · 招标</small><strong>招标 / 中标</strong><p>Etimad、Monaqasat、TenderBoard、世行 procnotices；沿用现有通道与置信度分层。</p></div>
        <div class="next-card"><small>P1 · 招聘</small><strong>海外招聘</strong><p>海外国家/地区销售、项目经理、注册认证岗位；作为产能与市场进入的先行指标。</p></div>
        <div class="next-card"><small>P1 · 专利</small><strong>国际专利</strong><p>PCT / EPO / USPTO 同族与国别布局；识别技术出海与本地化研发意图。</p></div>
      </div>
      <div class="grid-2" style="margin-top:14px">
        <section class="panel"><div class="panel-title"><h3>启动只读服务</h3><small>零第三方依赖</small></div><div class="code-block">python -m compass.cli serve --port 8787\n# API 索引: http://127.0.0.1:8787/api\n# 产品页面: http://127.0.0.1:8787/</div></section>
        <section class="panel"><div class="panel-title"><h3>接入原则</h3><small>合规先行</small></div><div class="note accent" style="margin:0"><div>只采公开可访问页面；控频、不绕验证码/风控；联系人只用公开商务邮箱；每条记录保留来源、采集时间、置信度；缺失单列不补零。</div></div></section>
      </div>`;
  }

  function renderEvidence() {
    const chain = D.meta.chain;
    const datasets = D.evidence.datasets;
    const gaps = D.evidence.gaps;
    const rows = datasets.map((d) => `<tr><td><strong>${esc(d.name)}</strong><span class="sub">${esc(d.dataset_id)} · ${esc(d.kind || "")}</span></td><td class="num">${num(d.rows)}</td><td>${esc(d.as_of || "—")}</td><td>${badgeConf(d.confidence)}</td><td><span class="hash" title="${esc(d.sha256 || "")}">${esc(short(d.sha256 || "", 10))}</span><span class="sub" title="${esc(d.path || "")}">${esc(short(d.path || "", 34))}</span></td><td><span class="hash" title="${esc(d.evidence_digest || "")}">${esc(short(d.evidence_digest || "", 10))}</span></td></tr>`).join("");
    const gapRows = gaps.map((g) => `<tr><td><strong>${esc(g.gap_type)}</strong></td><td>${esc(g.detail)}</td><td class="num">${num(g.affected_rows)}</td><td>${esc(g.action || "")}</td></tr>`).join("");
    const sampleRows = D.evidence.samples.slice(0, 25).map((s) => `<tr><td>${esc(s.dataset_id)}</td><td>${esc(s.sheet || "—")}${s.row_no ? `<span class="sub">第 ${s.row_no} 行</span>` : ""}</td><td>${esc(short(s.excerpt || "", 78))}</td><td><span class="hash">${esc(short(s.content_sha256 || "", 10))}</span></td></tr>`).join("");
    return `
      ${pageIntro("每一条判断，都能回到原件。", "平台只存证与分发。证据对象先按内容哈希寻址，再按数据集汇总摘要并写入 append-only 审计链；页面随时可复算。生产环境将接入 SD-JWT 签名与 RFC 3161 / OpenTimestamps 双锚点。", "条证据对象", num(D.evidence.evidence_count), `隔离区 ${D.evidence.quarantine_count} 条 · 缺口 ${gaps.length} 类`)}
      <div class="kpi-grid" style="grid-template-columns:repeat(4,minmax(0,1fr))">
        ${kpi("shield", "证据链", chain.ok ? "通过" : "异常", `${chain.events_checked} 个审计事件 / ${chain.datasets_checked} 个数据集`)}
        ${kpi("database", "证据对象", num(D.evidence.evidence_count), `数据集 ${datasets.length} 个`)}
        ${kpi("file", "隔离区", num(D.evidence.quarantine_count), "待核 / 缺必填字段，不进入主数据")}
        ${kpi("link", "最新链哈希", `<span style="font-size:12px;letter-spacing:0">${esc(short(chain.last_hash, 16))}</span>`, "prev_hash → payload_hash → chain_hash")}
      </div>
      <div class="grid-3">
        ${D.evidence.how.map((h, i) => `<section class="panel"><div class="panel-title"><h3>${String(i + 1).padStart(2, "0")} · ${esc(h.title)}</h3></div><p style="margin:0;color:var(--muted);font-size:11px;line-height:1.75">${esc(h.text)}</p></section>`).join("")}
      </div>
      <div class="section-head"><div><h2>数据集台账</h2><p>原始文件 SHA-256、内容摘要、置信度与接入方式</p></div></div>
      <div class="table-wrap rounded"><table><thead><tr><th>数据集</th><th class="num">行数</th><th>数据截止</th><th>置信度</th><th>文件 / 来源</th><th>证据摘要</th></tr></thead><tbody>${rows}</tbody></table></div>
      <div class="section-head"><div><h2>缺口与拒绝也留痕</h2><p>缺失单列不补零；拒绝进入 quarantine，不静默丢弃</p></div></div>
      <div class="table-wrap rounded"><table><thead><tr><th>类型</th><th>缺口</th><th class="num">影响行数</th><th>处理</th></tr></thead><tbody>${gapRows || `<tr><td colspan="4" class="empty-row">无</td></tr>`}</tbody></table></div>
      <div class="section-head"><div><h2>证据样例</h2><p>展示前 25 条；完整证据对象可按 evidence_id 回溯</p></div></div>
      <div class="table-wrap rounded"><table><thead><tr><th>数据集</th><th>定位</th><th>摘要</th><th>内容哈希</th></tr></thead><tbody>${sampleRows}</tbody></table></div>`;
  }

  function bindInput(id, eventName, fn) {
    const el = document.getElementById(id);
    if (el) el.addEventListener(eventName, fn);
  }
  function bindView() {
    if (state.view === "announcements") {
      const q = $("#annQ"); if (q) q.value = (state.announcement || {}).q || "";
      bindInput("annQ", "input", debounce((e) => {
        state.announcement.q = e.target.value;
        renderView();
        const el = $("#annQ"); if (el) { el.focus(); el.setSelectionRange(el.value.length, el.value.length); }
      }, 220));
    }
    if (state.view === "signals") {
      const q = $("#sigQ"); if (q) q.value = state.signal.q;
      bindInput("sigQ", "input", debounce((e) => { state.signal.q = e.target.value; renderSignalList(); }, 100));
      bindInput("sigCountry", "change", (e) => { state.signal.country = e.target.value; renderSignalList(); });
      renderSignalList();
    } else if (state.view === "targets") {
      const q = $("#targetQ"); if (q) q.value = state.target.q;
      bindInput("targetQ", "input", debounce((e) => { state.target.q = e.target.value; renderTargetGrid(); }, 100));
      bindInput("targetStage", "change", (e) => { state.target.stage = e.target.value; renderTargetGrid(); });
      renderTargetGrid();
    } else if (state.view === "tenders") {
      const q = $("#tenderQ"); if (q) q.value = state.tender.q;
      bindInput("tenderQ", "input", debounce((e) => { state.tender.q = e.target.value; state.tender.page = 0; updateTenderContent(); }, 130));
      bindInput("tenderCountry", "change", (e) => { state.tender.country = e.target.value; state.tender.page = 0; updateTenderContent(); });
      bindInput("tenderCategory", "change", (e) => { state.tender.category = e.target.value; state.tender.page = 0; updateTenderContent(); });
      bindInput("tenderDue", "change", (e) => { state.tender.due = e.target.value; state.tender.page = 0; updateTenderContent(); });
      bindInput("tenderSort", "change", (e) => { state.tender.sort = e.target.value; state.tender.page = 0; updateTenderContent(); });
      updateTenderContent();
    } else if (state.view === "wealth") {
      const q = $("#wealthQ"); if (q) q.value = state.wealth.q;
      bindInput("wealthQ", "input", debounce((e) => { state.wealth.q = e.target.value; state.wealth.page = 0; updateWealthContent(); }, 100));
      bindInput("wealthRegion", "change", (e) => { state.wealth.region = e.target.value; state.wealth.page = 0; updateWealthContent(); });
      updateWealthContent();
    } else if (state.view === "contacts") {
      const q = $("#contactsQ"); if (q) q.value = state.contacts.q;
      bindInput("contactsQ", "input", debounce((e) => { state.contacts.q = e.target.value; state.contacts.page = 0; updateContactsContent(); }, 120));
      updateContactsContent();
    } else if (state.view === "ecosystem") {
      const q = $("#ecoQ"); if (q) q.value = state.ecosystem.q;
      bindInput("ecoQ", "input", debounce((e) => { state.ecosystem.q = e.target.value; state.ecosystem.page = 0; updateEcoContent(); }, 120));
      bindInput("ecoVerify", "change", (e) => { state.ecosystem.verification = e.target.value; state.ecosystem.page = 0; updateEcoContent(); });
      updateEcoContent();
    } else if (state.view === "research") {
      const c = $("#researchContent");
      if (c) c.innerHTML = researchContent();
      const q = $("#researchQ"); if (q) q.value = state.research.q;
      bindInput("researchQ", "input", debounce((e) => { state.research.q = e.target.value; state.research.page = 0; updateResearchContent(); }, 120));
      bindInput("researchStatus", "change", (e) => { state.research.status = e.target.value; state.research.page = 0; updateResearchContent(); });
      if (state.research.tab !== "artifacts") updateResearchContent();
    }
  }

  function showDrawer(kicker, html) {
    $("#drawerKicker").textContent = kicker;
    $("#drawerBody").innerHTML = html;
    $("#drawer").classList.add("open");
    $("#drawer").setAttribute("aria-hidden", "false");
    $("#drawerBackdrop").classList.add("open");
    $("#drawerBody").scrollTop = 0;
    document.body.style.overflow = "hidden";
  }
  function closeDrawer() {
    $("#drawer").classList.remove("open");
    $("#drawer").setAttribute("aria-hidden", "true");
    $("#drawerBackdrop").classList.remove("open");
    document.body.style.overflow = "";
  }
  function openEntity(id) {
    const e = entityById.get(id);
    if (!e) { toast("未找到企业"); return; }
    const needs = e.needs || [];
    const timeline = STAGE_ORDER.map((c, i) => {
      const cur = STAGE_ORDER.indexOf(e.stage);
      const cls = i === cur ? "active" : (i < cur ? "done" : "");
      return `<div class="timeline-step ${cls}">${STAGE[c].label}</div>`;
    }).join("");
    const needRows = needs.map((n) => `<div class="need-row"><span class="need-name">${esc(n.label || PRODUCT[n.product_line] || n.product_line)}</span><span class="need-track"><span class="need-fill" style="width:${Math.max(2, Number(n.strength) || 0)}%"></span></span><span class="need-score">${n.strength}</span></div><div class="need-basis">${esc(n.basis || "")}${n.amount_high != null ? ` · 估算敞口 ${usdRange(n.amount_low, n.amount_high)}` : ""}</div>`).join("");
    const sigs = (e.signals || []).slice(0, 12).map((s) => `<div class="contact-card" style="align-items:flex-start"><div class="contact-main"><strong>${esc(short(s.title, 62))}</strong><small>${fmtDate(s.event_date)} · ${esc(s.country || "—")} · ${esc(s.stage_label)}${s.amount_text ? " · " + esc(s.amount_text) : ""}</small></div>${badgeStage(s.stage)}</div>`).join("");
    let contacts = "";
    if (e.contacts && e.contacts.length) contacts += e.contacts.map((c) => `<div class="contact-card"><div class="contact-main"><strong>${esc(c.email_type || c.role || "商务邮箱")}</strong><small>${esc(c.company_name || "")} · ${esc(c.confidence || "")}</small></div><a href="mailto:${esc(c.email)}">${esc(c.email)}</a></div>`).join("");
    if (e.a_share && e.a_share.email && !(e.contacts || []).some((c) => String(c.email || "").toLowerCase() === String(e.a_share.email).toLowerCase())) contacts += `<div class="contact-card"><div class="contact-main"><strong>A股主数据 · ${esc(e.a_share.abbr)}</strong><small>${esc(e.a_share.code)} · ${esc(e.a_share.source || "")}</small></div><a href="mailto:${esc(e.a_share.email)}">${esc(e.a_share.email)}</a></div>`;
    if (!contacts) contacts = `<div class="empty" style="padding:16px">暂无已核验的公开商务联系人。</div>`;
    showDrawer("TARGET ACCOUNT / 企业画像", `
      <h2 class="drawer-title">${esc(e.name)}</h2>
      <div class="drawer-sub">${esc(e.ticker || "")} ${e.ticker ? "·" : ""} ${esc(e.ownership || "")} · ${esc(e.industry || "行业待细分")}</div>
      <div class="drawer-close-row">${badgeStage(e.stage)}<span class="pill">热度 ${e.heat}</span>${e.is_group ? `<span class="pill blue">集团/主体</span>` : `<span class="pill">上市主体</span>`}<button class="btn ghost" data-act="signals-for-entity" data-name="${esc(e.name)}">查看该企业全部信号 →</button></div>
      <div class="drawer-quote" style="margin-top:16px">${esc(e.profile || "")}</div>
      <div class="drawer-section"><h4>进度 · 规则推断</h4><div class="timeline">${timeline}</div><div class="sub" style="color:var(--dim);font-size:10px;margin-top:8px">当前阶段取 ${e.signal_count} 条信号中的最高进度；每条信号可展开核验。</div></div>
      <div class="drawer-section"><h4>产品线方向与敞口</h4>${needRows || `<div class="empty">暂无映射</div>`}<div class="note"><div>强度为 0–100 的规则评分；敞口为合同额/交易额 × 行业系数区间，带 <b>is_estimate</b> 与依据。未披露金额不估算。</div></div></div>
      <div class="drawer-section"><h4>项目与动态 · ${e.signal_count} 条</h4>${sigs || `<div class="empty">暂无信号</div>`}</div>
      <div class="drawer-section"><h4>触达方式</h4>${contacts}<div class="note accent" style="margin-top:10px"><div>邮箱仅作公开商务触达字段；对外使用须遵守反垃圾邮件、PIPL/PDPL 与银行合规政策。</div></div></div>
      <div class="drawer-section"><h4>证据</h4><div class="kv"><dt>企业证据</dt><dd class="hash">${esc(e.evidence_id || "—")}</dd><dt>数据源</dt><dd>${esc(e.source_dataset || "—")}</dd><dt>国家覆盖</dt><dd>${esc((e.countries || []).map((c) => c.name).join("、") || "待核")}</dd></div></div>`);
  }
  function openSignal(id) {
    const s = signalById.get(id);
    if (!s) { toast("未找到信号"); return; }
    showDrawer("SIGNAL / 出海信号", `
      <h2 class="drawer-title">${esc(s.title)}</h2>
      <div class="drawer-sub">${esc(s.entity_name)} · ${esc(s.signal_type === "overseas_project" ? "海外项目" : "出海动态")} · ${esc(s.country || "—")}</div>
      <div class="drawer-close-row">${badgeStage(s.stage)}${badgeConf(s.confidence)}<span class="pill">${fmtDate(s.event_date)}</span>${s.amount_text ? `<span class="pill mid">${esc(s.amount_text)}</span>` : ""}</div>
      <div class="drawer-quote" style="margin-top:16px">${esc(s.summary || "")}</div>
      <div class="drawer-section"><h4>结构化字段</h4><div class="kv"><dt>当前进度</dt><dd>${esc(s.stage_label)}</dd><dt>行业/板块</dt><dd>${esc(s.sector || "—")}</dd><dt>金额</dt><dd>${esc(s.amount_text || "未披露")}${s.amount_high != null ? `（估算 ${usdRange(s.amount_low, s.amount_high)}）` : ""}</dd><dt>来源</dt><dd>${esc(s.source || "—")} ${sourceLink(s.source_url)}</dd><dt>证据编号</dt><dd class="hash">${esc(s.evidence_id || "—")}</dd></div></div>
      <div class="drawer-section"><h4>下一步</h4><div class="drawer-close-row"><button class="btn primary" data-act="open-entity" data-id="${s.entity_id}">查看企业全貌 ${ico("arrow")}</button><button class="btn" data-act="open-tenders-country" data-country="${esc((s.country || "").split("、")[0] === "多国/待核" ? "" : (s.country || "").split("、")[0])}">打开该市场标的</button></div></div>`);
  }
  function openTender(id) {
    const t = tenderById.get(id);
    if (!t) { toast("该标的未在快照中；请启动 API 检索全量"); return; }
    showDrawer("TENDER / 市场标的", `
      <h2 class="drawer-title">${esc(t.title)}</h2>
      <div class="drawer-sub">${esc(t.country)} · ${esc(t.owner || "业主未披露")} · ${esc(t.category_group || "其他")}</div>
      <div class="drawer-close-row">${badgeConf(t.confidence)}<span class="pill">${esc(t.status_raw || "")}</span>${t.due_state === "expired" ? `<span class="pill low">已过截标日</span>` : t.due_state === "open" ? `<span class="pill high">可投</span>` : `<span class="pill mid">待核</span>`}</div>
      <div class="drawer-section"><h4>标的字段</h4><div class="kv"><dt>标的编号</dt><dd>${esc(t.tender_no || "未披露")}</dd><dt>截标日</dt><dd>${esc(t.due_date || "未披露/无法解析")}（${fmtDate(D.meta.as_of)} 基准）</dd><dt>发布日</dt><dd>${fmtDate(t.publish_date)}</dd><dt>平台/通道</dt><dd>${esc(t.platform || "—")}</dd><dt>投标保函</dt><dd>${esc(t.bid_bond || "未披露")}</dd><dt>重要性</dt><dd>${Number(t.importance || 0).toFixed(1)} / 100</dd><dt>来源</dt><dd>${sourceLink(t.source_url) || esc(t.platform || "—")}</dd><dt>证据编号</dt><dd class="hash">${esc(t.evidence_id || "—")}</dd></div></div>
      <div class="note" style="margin-top:18px"><div><b>时效性提示</b>：状态为在招但截标日已早于数据基准日；可能是延期未回填、门户镜像延迟或已截标。使用前请回扫原始门户。</div></div>
      <div class="drawer-section"><h4>银行视角</h4><div class="note accent"><div>该板块与「${esc(t.category_group || "其他")}」的资金/结算/保函需求相关；若要形成客户线索，需叠加中资企业落点与业主关系，不能仅凭单条招标认定客户需求。</div></div></div>`);
  }
  function openWealth(id) {
    const w = wealthById.get(id);
    if (!w) { toast("未找到人物"); return; }
    showDrawer("WEALTH / 全球资本", `
      <h2 class="drawer-title">${esc(w.name_cn || w.name_en)}</h2>
      <div class="drawer-sub">${esc(w.name_en || "")} · ${esc(w.country || "—")} · ${esc(w.region_group || "")}</div>
      <div class="drawer-close-row"><span class="pill blue">2025 财富 ${bn(w.wealth_2025_bn)}</span><span class="pill">排名 ${esc(w.rank_2025 || "—")}</span>${w.is_china_related ? `<span class="pill high">中国相关</span>` : ""}</div>
      <div class="drawer-section"><h4>基本字段</h4><div class="kv"><dt>公司</dt><dd>${esc(w.company || "—")}</dd><dt>行业</dt><dd>${esc(w.industry || "—")}</dd><dt>代际</dt><dd>${esc(w.generation || "—")}</dd><dt>来源</dt><dd>${esc(w.source || "—")}</dd><dt>证据编号</dt><dd class="hash">${esc(w.evidence_id || "—")}</dd></div></div>
      <div class="drawer-section"><h4>2016–2025 轨迹</h4><div class="drawer-quote">${esc(w.trajectory || "暂无轨迹文本")}</div></div>
      <div class="note" style="margin-top:18px"><div><b>使用边界</b>：人物与财富来自公开榜单研究整理，不代表银行客户关系；转介与营销须经合规审批，并遵守个人信息保护要求。</div></div>`);
  }
  function openChannel(id) {
    const c = channelById.get(id);
    if (!c) return;
    showDrawer("ECOSYSTEM / 渠道主体", `
      <h2 class="drawer-title">${esc(c.name)}</h2>
      <div class="drawer-sub">${esc(c.line)} · ${esc(c.group_name || "")} · ${esc(c.category || "")}</div>
      <div class="drawer-close-row">${badgeConf(c.verification)}<span class="pill">${c.source_count || 0} 个来源</span>${c.role === "excluded" ? `<span class="pill low">已排除</span>` : ""}</div>
      <div class="drawer-quote" style="margin-top:16px">${esc(c.detail || "")}</div>
      <div class="drawer-section"><h4>能力线索</h4><div class="kv"><dt>规模/业绩</dt><dd>${esc(c.scale || "未披露")}</dd><dt>资质</dt><dd>${esc(c.qualification || "须核")}</dd><dt>海外</dt><dd>${esc(c.overseas || "未披露")}</dd><dt>金融能力</dt><dd>${esc(c.finance || "须询价/须尽调")}</dd><dt>联系</dt><dd>${esc(c.contact || "—")}</dd></div></div>
      <div class="drawer-section"><h4>来源</h4>${(c.sources || []).map((u) => `<div class="contact-card"><div class="contact-main"><small>${esc(short(u, 80))}</small></div>${sourceLink(u, "打开")}</div>`).join("") || `<div class="empty">暂无来源 URL</div>`}</div>`);
  }
  function openArtifact(id) {
    const a = artifactById.get(id);
    if (!a) return;
    showDrawer("VALUESIGHT / 样例结论卡", `
      <h2 class="drawer-title">${esc(a.label)}</h2>
      <div class="drawer-sub">${esc(a.target)} · ${esc(a.period || "")}</div>
      <div class="drawer-close-row"><span class="pill blue">${esc(a.artifact_id)}</span><span class="pill">${esc(a.confidence || "样例")}</span><span class="pill">${a.sources_count} 个来源</span></div>
      <div class="drawer-section"><h4>一句话结论</h4><div class="drawer-quote">${esc(a.verdict || "")}</div></div>
      <div class="drawer-section"><h4>文件</h4><div class="kv"><dt>卡片路径</dt><dd class="hash">${esc(a.path || "")}</dd><dt>工具</dt><dd>${esc(a.tool_id || "valuesight")}</dd></div></div>
      <div class="note" style="margin-top:18px"><div><b>演示数据</b>：这张卡来自 ValueSight 样例 fixture，不是对当前市场或公司的实时研究结论，不构成投资建议。</div></div>`);
  }

  function actionHandler(e) {
    const el = e.target.closest("[data-act]");
    if (!el) {
      if (!e.target.closest("#searchbox")) hideSearch();
      return;
    }
    const act = el.dataset.act;
    switch (act) {
      case "nav": go(el.dataset.view); break;
      case "toggle-theme": applyTheme(document.documentElement.dataset.theme === "light" ? "dark" : "light"); break;
      case "close-drawer": closeDrawer(); break;
      case "open-entity": openEntity(el.dataset.id); break;
      case "open-signal": openSignal(el.dataset.id); break;
      case "open-tender": openTender(el.dataset.id); break;
      case "open-wealth": openWealth(el.dataset.id); break;
      case "open-channel": openChannel(el.dataset.id); break;
      case "open-artifact": openArtifact(el.dataset.id); break;
      case "open-ann": openAnn(el.dataset.id); break;
      case "open-mdb": openMdb(el.dataset.id); break;
      case "ann-action": state.announcement.action = state.announcement.action === el.dataset.value ? "all" : el.dataset.value; renderView(); break;
      case "ann-country": state.announcement.country = el.dataset.value || "all"; renderView(); break;
      case "ann-stage": state.announcement.stage = el.dataset.value || "all"; renderView(); break;
      case "demand-country": state.tender.country = el.dataset.country || "all"; state.tender.page = 0; go("tenders"); break;
      case "signals-for-entity": state.signal.q = el.dataset.name; state.signal.type = "all"; state.signal.stage = "all"; state.signal.country = "all"; closeDrawer(); go("signals"); break;
      case "signal-type": state.signal.type = el.dataset.value; renderView(); break;
      case "signal-stage": state.signal.stage = el.dataset.value; renderView(); break;
      case "tenders-country": state.tender.country = el.dataset.country || "all"; state.tender.page = 0; go("tenders"); break;
      case "open-tenders-country": state.tender.country = el.dataset.country || "all"; state.tender.page = 0; closeDrawer(); go("tenders"); break;
      case "contacts-tab": state.contacts.tab = el.dataset.tab; state.contacts.page = 0; state.contacts.q = ""; renderView(); break;
      case "contacts-email-toggle": state.contacts.onlyEmail = !state.contacts.onlyEmail; state.contacts.page = 0; renderView(); break;
      case "research-tab": state.research.tab = el.dataset.tab; state.research.page = 0; state.research.q = ""; state.research.status = "all"; renderView(); break;
      case "tender-page": state.tender.page = Math.max(0, toInt(el.dataset.page, 0)); updateTenderContent(); break;
      case "wealth-page": state.wealth.page = Math.max(0, toInt(el.dataset.page, 0)); updateWealthContent(); break;
      case "contacts-page": state.contacts.page = Math.max(0, toInt(el.dataset.page, 0)); updateContactsContent(); break;
      case "eco-page": state.ecosystem.page = Math.max(0, toInt(el.dataset.page, 0)); updateEcoContent(); break;
      case "research-page": state.research.page = Math.max(0, toInt(el.dataset.page, 0)); updateResearchContent(); break;
      case "search-wealth": state.wealth.q = el.dataset.q || ""; state.wealth.region = "all"; state.wealth.page = 0; hideSearch(); go("wealth"); break;
      case "search-contacts": state.contacts.q = el.dataset.q || ""; state.contacts.tab = "master"; state.contacts.onlyEmail = false; state.contacts.page = 0; hideSearch(); go("contacts"); break;
      default: break;
    }
  }

  function bindGlobal() {
    document.addEventListener("click", actionHandler);
    const input = $("#globalSearch");
    const run = debounce(() => globalSearch(input.value), 110);
    input.addEventListener("input", run);
    input.addEventListener("focus", () => { if (input.value.trim()) openSearch(); });
    document.addEventListener("keydown", (e) => {
      if (e.key === "/" && !/INPUT|TEXTAREA|SELECT/.test((e.target.tagName || ""))) {
        e.preventDefault(); input.focus();
      }
      if (e.key === "Escape") { hideSearch(); closeDrawer(); }
    });
    window.addEventListener("hashchange", () => {
      const v = (location.hash || "").replace(/^#\//, "");
      if (VIEW_META[v]) { state.view = v; renderView(); }
    });
  }

  // ===== v3 视图：公告流 / 机会池 / 进度 / 需求 / 风险 / 海外主体 / 信源 / 血缘 =====

  const ACTION_LABEL = {
    award: "中标/授标", contract: "签约/合同", invest: "设立/投资", ma: "并购/交割",
    build: "开工/建设", operate: "投产/运营", finance: "融资/资本", patent: "知识产权", risk: "司法/合规"
  };
  const GRADE_CLS = { L1: "green", L2: "blue", L3: "gold", L4: "low" };
  const RISK_LABEL = {
    litigation: "诉讼", arbitration: "仲裁", execution: "被执行", dishonest: "失信",
    bankruptcy: "破产重整", penalty: "行政处罚", sanction: "制裁", guarantee: "担保代偿"
  };
  function gradePill(code, label) {
    if (!code) return `<span class="pill">${esc(label || "未分级")}</span>`;
    return `<span class="pill ${GRADE_CLS[code] || ""}">${esc(code)}${label ? " · " + esc(short(label, 10)) : ""}</span>`;
  }
  function pct(a, b) {
    if (!b) return "—";
    const v = Math.round((a / b) * 100);
    return v + "%";
  }
  function fmtBytes(v) {
    const n = Number(v || 0);
    if (n > 1073741824) return (n / 1073741824).toFixed(1) + " GB";
    if (n > 1048576) return (n / 1048576).toFixed(1) + " MB";
    if (n > 1024) return (n / 1024).toFixed(0) + " KB";
    return n + " B";
  }

  function filteredAnnouncements() {
    const f = state.announcement || { q: "", action: "all", country: "all", stage: "all" };
    const q = String(f.q || "").trim().toLowerCase();
    return D.announcements.items.filter((a) => {
      if (f.action !== "all" && a.action !== f.action) return false;
      if (f.stage !== "all" && a.stage !== f.stage) return false;
      if (f.country !== "all" && !String(a.countries || "").includes(f.country)) return false;
      if (q && ![a.title, a.sec_name, a.sec_code, a.countries, a.matched].some((x) => String(x || "").toLowerCase().includes(q))) return false;
      return true;
    });
  }

  function annCard(a) {
    return `<article class="signal-card" data-act="open-ann" data-id="${esc(a.ann_id)}">
      <div class="signal-top">
        <div class="signal-entity"><span class="dot"></span>${esc(a.entity_display || a.sec_name)}${a.sec_code ? `<span class="muted"> ${esc(a.sec_code)}</span>` : ""}</div>
        <div>${badgeStage(a.stage)}${gradePill("L1")}</div>
      </div>
      <div class="signal-title">${esc(a.title)}</div>
      <div class="signal-meta">
        <span class="pill blue">${esc(a.label || ACTION_LABEL[a.action] || a.action)}</span>
        <span>命中「${esc(short(a.matched || "—", 18))}」</span>
        <span>${esc(a.countries || a.region || "未点国别")}</span>
        <span>${esc(a.sector || "")}</span>
        <span class="val">${esc(a.amount_text || "金额未披露")}</span>
        <span>${fmtDate(a.published_at)}</span>
      </div>
    </article>`;
  }

  function renderAnnouncements() {
    const f = state.announcement || (state.announcement = { q: "", action: "all", country: "all", stage: "all" });
    const items = filteredAnnouncements();
    const fac = D.announcements.facets || { action: [], country: [], stage: [], via: [] };
    const acts = fac.action || [];
    const maxA = Math.max.apply(null, acts.map((x) => x.n || 0).concat([1]));
    const actBars = acts.map((x) => `<div class="bar-row clickable" data-act="ann-action" data-value="${esc(x.action)}"><span class="bar-label">${esc(ACTION_LABEL[x.action] || x.label || x.action)}</span><span class="bar-track"><span class="bar-fill ${x.action === "risk" ? "gold" : ""}" style="width:${Math.max(3, Math.round((x.n || 0) / maxA * 100))}%"></span></span><span class="bar-val">${num(x.n)}</span></div>`).join("");
    const ctry = (fac.country || []).slice(0, 12).map((x) => `<button class="chip ${f.country === x.country ? "on" : ""}" data-act="ann-country" data-value="${esc(x.country)}">${esc(x.country)} <b>${num(x.n)}</b></button>`).join("");
    const stageChips = ["all", "S1", "S2", "S3", "S4", "S5"].map((s) => `<button class="chip ${f.stage === s ? "on" : ""}" data-act="ann-stage" data-value="${s}">${s === "all" ? "全部阶段" : (STAGE[s] ? STAGE[s].label : s)}</button>`).join("");
    const hot = D.announcements.items.filter((a) => (a.published_at || "") >= "2026-12-01").length;
    return `
      ${pageIntro("公告是最早的公开脚印", "把交易所公告标题按出海动作、国别与阶段归一，标题级入库并保留详情页与 PDF 原件；公告里的\"设立境外子公司\"通常比新闻早 1–3 个月。", "条有效公告", num(D.announcements.total), `落地区 ${num(D.crawls.cache && D.crawls.cache.rows || 0)} 条标题 · ${hot} 条近半月`)}
      <div class="mini-stats">
        <span class="mini-stat"><b>${num(D.announcements.total)}</b>通过闸门</span>
        <span class="mini-stat"><b>${num((D.announcements.items || []).filter((a) => a.is_overseas).length)}</b>本页出海口径</span>
        <span class="mini-stat"><b>${(fac.action || []).length}</b>类动作</span>
        <span class="mini-stat"><b>${(fac.country || []).length}</b>个国别</span>
        <span class="mini-stat"><b>${num(D.crawls.totals && D.crawls.totals.requests || 0)}</b>次采集请求</span>
      </div>
      <div class="grid-2 wide-left">
        <section class="panel">
          <div class="panel-title"><h3>动作分布</h3><small>点击筛选</small></div>
          <div class="bars">${actBars || '<div class="empty">暂无</div>'}</div>
          <div class="legend"><span>动作优先序：中标 &gt; 并购 &gt; 设立 &gt; 签约 &gt; 建设 &gt; 运营 &gt; 融资 &gt; 专利 &gt; 司法</span></div>
        </section>
        <section class="panel">
          <div class="panel-title"><h3>筛选</h3><small>本页 ${num(items.length)} 条（最多 600 条预览，全量见 /api/announcements）</small></div>
          <div class="filter-block"><label>搜索</label><input class="input" id="annQ" value="${esc(f.q)}" placeholder="公司名 / 股票代码 / 国别 / 命中词"></div>
          <div class="filter-block"><label>国别</label><div class="chips"><button class="chip ${f.country === "all" ? "on" : ""}" data-act="ann-country" data-value="all">全部</button>${ctry}</div></div>
          <div class="filter-block"><label>阶段</label><div class="chips">${stageChips}</div></div>
          <div class="legend"><span>每张卡都能点开原件；命中词与阶段推断规则可复核。</span></div>
        </section>
      </div>
      <section class="panel">
        <div class="panel-title"><h3>公告情报流</h3><small>${esc(D.announcements.notice || "")}</small></div>
        <div class="card-grid">${items.slice(0, 60).map(annCard).join("") || '<div class="empty">当前筛选无结果</div>'}</div>
      </section>`;
  }

  function renderOpportunities() {
    const o = D.opportunities;
    const mdb = (o.mdb_projects || []).slice(0, 18).map((m) => `<tr class="clickable" data-act="open-mdb" data-id="${esc(m.id)}">
      <td><strong>${esc(short(m.title, 44))}</strong><span class="sub">${esc(m.bank || "")} · ${esc(m.sector || "")}</span></td>
      <td>${esc(m.country || "—")}</td>
      <td>${esc(m.deadline ? fmtDate(m.deadline) : "—")}</td>
      <td>${m.due_soon ? '<span class="pill gold">90 天内截标</span>' : '<span class="pill">开放</span>'}</td>
    </tr>`).join("");
    const ten = (o.sovereign_tenders || []).slice(0, 18).map((t) => `<tr class="clickable" data-act="open-tender" data-id="${esc(t.id)}">
      <td><strong>${esc(short(t.title, 44))}</strong><span class="sub">${esc(t.owner || "")} · ${esc(t.sector || "")}</span></td>
      <td>${esc(t.country || "—")}</td>
      <td>${esc(t.deadline ? fmtDate(t.deadline) : "—")}</td>
      <td class="num">${esc(t.amount_text || "—")}</td>
    </tr>`).join("");
    const acc = (o.accounts || []).slice(0, 24).map((a) => `<tr class="clickable" data-act="open-entity" data-id="${a.entity_id}">
      <td><strong>${esc(a.name)}</strong><span class="sub">${esc(a.ticker || "")} · ${num(a.signal_count)} 条信号 · ${num(a.country_count)} 国</span></td>
      <td>${badgeStage(a.stage)}</td>
      <td>${esc(a.top_line_label || "—")}<span class="sub">强度 ${a.top_strength || "—"}</span></td>
      <td class="num">${a.exposure_high ? usdM(a.exposure_high) : "—"}</td>
      <td class="num">${a.heat}</td>
    </tr>`).join("");
    return `
      ${pageIntro("先有机会，才有对话", "三类机会分开排：机构公开招标（世界银行 / EU TED / 中东主权）里还没被拿走的项目，以及已经在当地有资产的主体（S2 以上）。前端并排，不混算成一个假分数。", "个在管账户", num((o.accounts || []).length), `公开在招 ${num(o.mdb_open_total || 0)} · 主权在招 ${num(o.sovereign_open_total || 0)}`)}
      <div class="grid-3">
        ${kpi("gavel", "公开在招（多机构）", num((o.mdb_open_total || 0) + (o.sovereign_open_total || 0)), "世行 · EU TED · 中东主权；下表按机构取最近截标各 12 条预览")}
        ${kpi("building", "S2 以上账户", num((o.accounts || []).length), "有在建/在营资产")}
        ${kpi("spark", "覆盖产品线", (D.demand.lines || []).length, "结算 · 避险 · 贸融 · 现金 · 并购项目")}
      </div>
      <section class="panel">
        <div class="panel-title"><h3>项目线 · 多边开发银行在招</h3><small>世界银行 procnotices · 按截标日排序</small></div>
        <div class="table-wrap"><table><thead><tr><th>项目</th><th>国别</th><th>截标</th><th>状态</th></tr></thead><tbody>${mdb || '<tr><td colspan="4" class="empty">暂无</td></tr>'}</tbody></table></div>
      </section>
      <section class="panel">
        <div class="panel-title"><h3>项目线 · 中东主权在招</h3><small>26 国台账 · 在招标口径</small></div>
        <div class="table-wrap"><table><thead><tr><th>标的</th><th>国别</th><th>截标</th><th class="num">门槛</th></tr></thead><tbody>${ten || '<tr><td colspan="4" class="empty">暂无</td></tr>'}</tbody></table></div>
      </section>
      <section class="panel">
        <div class="panel-title"><h3>主体线 · 可谈账户</h3><small>进度 × 需求 × 热度</small></div>
        <div class="table-wrap"><table><thead><tr><th>企业</th><th>进度</th><th>最强需求</th><th class="num">敞口估算</th><th class="num">热度</th></tr></thead><tbody>${acc || '<tr><td colspan="5" class="empty">暂无</td></tr>'}</tbody></table></div>
      </section>`;
  }

  function renderProgress() {
    const p = D.progress;
    const order = ["S0", "S1", "S2", "S3", "S4", "S5"];
    const max = Math.max.apply(null, p.funnel.map((x) => x.count).concat([1]));
    const funnelRows = p.funnel.map((f, i) => {
      const w = Math.max(4, Math.round((f.count / max) * 100));
      return `<div class="bar-row"><span class="bar-label">${esc(STAGE[f.stage] ? STAGE[f.stage].label : f.stage)}</span><span class="bar-track"><span class="bar-fill ${i >= 4 ? "gold" : (i === 2 ? "alt" : "")}" style="width:${w}%"></span></span><span class="bar-val">${num(f.count)}</span></div>`;
    }).join("");
    const conv = p.conversion.map((c) => `<div class="bar-row"><span class="bar-label">${esc(c.from)} → ${esc(c.to)}</span><span class="bar-track"><span class="bar-fill alt" style="width:${Math.max(2, Math.min(100, c.rate || 0))}%"></span></span><span class="bar-val">${c.rate == null ? "—" : c.rate + "%"}</span></div>`).join("");
    const trans = (p.transitions || []).slice(0, 14).map((t) => `<div class="contact-card"><div class="contact-main"><strong>${esc(t.name || t.entity_id)}</strong><small>${esc(t.prev_stage || "—")} → ${esc(t.stage)} · ${fmtDate(t.observed_at)} · ${esc(short(t.basis_signal || "", 40))}</small></div>${t.entity_id ? `<button class="link-btn" data-act="open-entity" data-id="${esc(t.entity_id)}">看主体 →</button>` : ""}</div>`).join("");
    const movers = (p.movers || []).map((m) => `<tr class="clickable" data-act="open-entity" data-id="${m.entity_id}">
      <td><strong>${esc(m.name)}</strong><span class="sub">${esc(m.ticker || "")}</span></td>
      <td>${badgeStage(m.stage)}</td>
      <td>${esc(m.next || "—")}<span class="sub">${esc(m.watch || "")}</span></td>
      <td class="num">${num(m.signal_count)}</td>
      <td class="num">${m.heat}</td>
    </tr>`).join("");
    return `
      ${pageIntro("不是有没有出海，而是走到了哪一步", "把同一主体的全部信号按时间排序，取\"仍在有效期内\"的最高阶段：S0 意向 → S1 准入 → S2 订单 → S3 建设 → S4 运营 → S5 扩张。阶段越深，可做的产品越靠后、金额越大。", "个主体已定阶", num(p.total_entities), "阶段推断规则可在血缘页逐步展开")}
      <div class="grid-2 wide-left">
        <section class="panel">
          <div class="panel-title"><h3>阶段分布</h3><small>按主体当前阶段</small></div>
          <div class="bars">${funnelRows}</div>
          <div class="legend"><span>深色 = 早期；金色 = 运营/扩张期，通常对应存量业务与再融资</span></div>
        </section>
        <section class="panel">
          <div class="panel-title"><h3>漏斗转化率</h3><small>相邻阶段的存量比（非同期队列）</small></div>
          <div class="bars">${conv}</div>
          <div class="legend"><span>比率低说明卡在某一环，例如 S1→S2 低意味着投标多、中标少，保函与投标融资是关键抓手</span></div>
        </section>
      </div>
      <div class="grid-2">
        <section class="panel">
          <div class="panel-title"><h3>最近晋级</h3><small>阶段向上迁移的主体</small></div>
          ${trans || '<div class="empty">暂无晋级记录</div>'}
        </section>
        <section class="panel">
          <div class="panel-title"><h3>下一步该盯什么</h3><small>按热度排序 / 点击进主体</small></div>
          <div class="table-wrap"><table><thead><tr><th>企业</th><th>当前</th><th>下一阶段 · 监测点</th><th class="num">信号</th><th class="num">热度</th></tr></thead><tbody>${movers || '<tr><td colspan="5" class="empty">暂无</td></tr>'}</tbody></table></div>
        </section>
      </div>`;
  }

  function renderDemand() {
    const d = D.demand;
    const lines = (d.lines || []).map((l) => `<div class="bar-row"><span class="bar-label">${esc(l.label)}</span><span class="bar-track"><span class="bar-fill ${l.product_line === "guarantee" ? "gold" : (l.product_line === "ma_project" ? "alt" : "")}" style="width:${Math.max(3, Number(l.avg_strength) || 0)}%"></span></span><span class="bar-val">${l.avg_strength || 0}</span></div>`).join("");
    const rows = (d.countries || []).slice(0, 14).map((c) => `<tr class="clickable" data-act="demand-country" data-country="${esc(c.country)}">
      <td><strong>${esc(c.country)}</strong><span class="sub">${esc(c.top_line || "")} 最强 · ${c.top_strength || "—"}</span></td>
      <td class="num">${num(c.entities)}</td>
      <td class="num">${c.avg_strength}</td>
      <td class="num">${c.exposure_high ? usdM(c.exposure_high) : "—"}</td>
    </tr>`).join("");
    const tops = (d.top_entities || []).map((t) => `<tr class="clickable" data-act="open-entity" data-id="${t.entity_id}">
      <td><strong>${esc(t.name)}</strong><span class="sub">${esc(t.ticker || "")}</span></td>
      <td>${esc(t.label)}<span class="sub">${esc(t.country)}</span></td>
      <td><span class="pill ${t.strength >= 70 ? "green" : "blue"}">${t.strength}</span></td>
      <td class="num">${t.est_high_usd ? usdM(t.est_high_usd) : "—"}</td>
    </tr>`).join("");
    return `
      ${pageIntro("哪条产品线，在哪个国家，值多少", "需求强度 = 行业基准 × 阶段调整 × 国别乘数；敞口按该国证据份额分摊。所有数字都是区间估算并标注 is_estimate，不当作已确认额度。", "个国家有需求画像", num((d.countries || []).length), "6 条产品线 × 25 国画像")}
      <div class="grid-2 wide-left">
        <section class="panel">
          <div class="panel-title"><h3>产品线需求强度</h3><small>全库平均 / 0–100</small></div>
          <div class="bars">${lines}</div>
          <div class="legend"><span>保函（前置）强度高 = 投标阶段机会多；并购和项目融资高 = 已进入资产获取</span></div>
        </section>
        <section class="panel">
          <div class="panel-title"><h3>国别需求排位</h3><small>按敞口估算排序</small></div>
          <div class="table-wrap"><table><thead><tr><th>国别</th><th class="num">主体</th><th class="num">均强度</th><th class="num">敞口估算</th></tr></thead><tbody>${rows || '<tr><td colspan="4" class="empty">暂无</td></tr>'}</tbody></table></div>
        </section>
      </div>
      <section class="panel">
        <div class="panel-title"><h3>高相关主体 · 强需求</h3><small>band=high 的主体级需求</small></div>
        <div class="table-wrap"><table><thead><tr><th>企业</th><th>产品线 · 国别</th><th>强度</th><th class="num">敞口估算</th></tr></thead><tbody>${tops || '<tr><td colspan="4" class="empty">暂无</td></tr>'}</tbody></table></div>
      </section>`;
  }

  function renderRisk() {
    const r = D.risk;
    const maxT = Math.max.apply(null, (r.by_type || []).map((x) => x.n).concat([1]));
    const types = (r.by_type || []).map((x) => `<div class="bar-row"><span class="bar-label">${esc(x.label)}</span><span class="bar-track"><span class="bar-fill gold" style="width:${Math.max(3, Math.round(x.n / maxT * 100))}%"></span></span><span class="bar-val">${num(x.n)}</span></div>`).join("");
    const dirs = (r.by_direction || []).map((x) => `<span class="chip">${x.direction === "outbound" ? "涉外" : "境内"} ${num(x.n)}</span>`).join("");
    const flagged = (r.flagged || []).map((e) => `<tr class="clickable" data-act="open-entity" data-id="${e.entity_id}">
      <td><strong>${esc(e.name)}</strong><span class="sub">${esc(e.ticker || "")}</span></td>
      <td>${badgeStage(e.stage)}</td>
      <td><span class="pill ${e.risk_level === "high" ? "gold" : "low"}">${esc(e.risk_level || "—")}</span></td>
      <td class="num">${e.risk_score || 0}</td>
    </tr>`).join("");
    const items = (r.items || []).slice(0, 40).map((x) => `<tr>
      <td><strong>${esc(short(x.title, 46))}</strong><span class="sub">${esc(x.entity_name || "")} · ${esc(x.source_id || "")}${x.proxy ? " · 公告代理" : ""}</span></td>
      <td>${esc(x.label)}</td>
      <td>${x.direction === "outbound" ? '<span class="pill gold">涉外</span>' : '<span class="pill">境内</span>'}</td>
      <td>${esc(x.amount_text || "—")}</td>
      <td>${fmtDate(x.occurred_at)}</td>
    </tr>`).join("");
    return `
      ${pageIntro("先排雷，再谈额度", "司法库当前以公告披露为代理（proxy=1），只保留已出海主体的涉外案件；境内纯诉讼不占版面。风险分用于准入与担保定价，不替人判责。", "条风险事件入库", num((r.items || []).length), dirs || "—")}
      <div class="grid-2 wide-left">
        <section class="panel">
          <div class="panel-title"><h3>风险类型</h3><small>全库分布</small></div>
          <div class="bars">${types || '<div class="empty">暂无</div>'}</div>
          <div class="legend"><span>失信/被执行优先影响保函与账户准入；破产重整影响存量授信</span></div>
        </section>
        <section class="panel">
          <div class="panel-title"><h3>需关注主体</h3><small>按风险分排序</small></div>
          <div class="table-wrap"><table><thead><tr><th>企业</th><th>进度</th><th>级别</th><th class="num">风险分</th></tr></thead><tbody>${flagged || '<tr><td colspan="4" class="empty">暂无</td></tr>'}</tbody></table></div>
        </section>
      </div>
      <section class="panel">
        <div class="panel-title"><h3>风险事件清单</h3><small>按发生日排序 · proxy 标注为公告代理</small></div>
        <div class="table-wrap"><table><thead><tr><th>事件</th><th>类型</th><th>口径</th><th>金额</th><th>发生日</th></tr></thead><tbody>${items || '<tr><td colspan="5" class="empty">暂无</td></tr>'}</tbody></table></div>
      </section>`;
  }

  function renderOverseas() {
    const o = D.overseas;
    const byC = (o.by_country || []).slice(0, 10).map((x) => `<div class="bar-row"><span class="bar-label">${esc(x.country)}</span><span class="bar-track"><span class="bar-fill" style="width:${Math.min(100, x.n * 12)}%"></span></span><span class="bar-val">${num(x.n)}</span></div>`).join("");
    const items = (o.items || []).slice(0, 60).map((x) => `<tr class="clickable" data-act="open-entity" data-id="${esc(x.entity_id)}">
      <td><strong>${esc(x.name || "—")}</strong><span class="sub">${esc(x.parent_name || "")} · ${esc(x.basis || "")}</span></td>
      <td>${esc(x.country || "—")}</td>
      <td>${esc(x.role === "subsidiary" ? "子公司" : x.role === "target" ? "标的" : x.role || "—")}</td>
      <td>${fmtDate(x.established)}</td>
      <td>${gradePill(x.grade)}</td>
    </tr>`).join("");
    return `
      ${pageIntro("境外主体是账户的落点", "从公告标题字面抽取的境外主体（不做名称合成），每条都指向母公司主体。开立 NRA/境外账户、资本金汇出、跨境资金池，都以这些落点为抓手。", "个境外主体", num(o.total), `${(o.by_country || []).length} 个国家/地区`)}
      <div class="grid-2 wide-left">
        <section class="panel">
          <div class="panel-title"><h3>落点分布</h3><small>按国别</small></div>
          <div class="bars">${byC || '<div class="empty">暂无</div>'}</div>
        </section>
        <section class="panel">
          <div class="panel-title"><h3>口径说明</h3><small>为什么这里很保守</small></div>
          <div class="kv">
            <dt>来源</dt><dd>上市公司公告标题字面披露</dd>
            <dt>规则</dt><dd>只抽取"设立/收购 XXX 公司"结构，不做指代消解</dd>
            <dt>状态</dt><dd>已披露未核验（未接工商登记接口）</dd>
            <dt>用途</dt><dd>账户落点候选、资金路径假设，须以登记文件复核</dd>
          </div>
          <div class="legend"><span>专利 ${num(D.patents.total)} 条 · 海外布局强度的辅助口径</span></div>
        </section>
      </div>
      <section class="panel">
        <div class="panel-title"><h3>境外主体清单</h3><small>标题级抽取 · 点击看母公司</small></div>
        <div class="table-wrap"><table><thead><tr><th>境外主体</th><th>国别</th><th>角色</th><th>设立/披露日</th><th>信源等级</th></tr></thead><tbody>${items || '<tr><td colspan="5" class="empty">暂无</td></tr>'}</tbody></table></div>
      </section>`;
  }

  function renderSources() {
    const r = D.registry;
    const items = (r.items || []).map((s) => `<tr>
      <td><strong>${esc(s.name)}</strong><span class="sub">${esc(s.source_id)} · ${esc(s.cls)}${s.endpoint ? " · " + esc(short(s.endpoint, 42)) : ""}</span></td>
      <td>${gradePill(s.grade, s.grade_label)}</td>
      <td><span class="pill ${s.status === "live" ? "green" : (s.status === "blocked" ? "low" : "gold")}">${esc(s.status)}</span></td>
      <td>${esc(short(s.status_detail || s.note || "—", 40))}</td>
      <td class="num">${s.probe_http ? s.probe_http : "—"}</td>
      <td class="num">${s.rows_seen ? num(s.rows_seen) : "—"}</td>
    </tr>`).join("");
    const runs = (D.crawls.items || []).map((c) => `<tr>
      <td><strong>${esc(c.run_id)}</strong><span class="sub">${esc(c.mode)} · ${esc((c.window_start || "") + " ~ " + (c.window_end || ""))}</span></td>
      <td>${esc(c.status || "—")}</td>
      <td class="num">${num(c.requests)}</td>
      <td class="num">${fmtBytes(c.bytes)}</td>
      <td class="num">${num(c.new_rows)}</td>
      <td>${esc(JSON.stringify(c.codes || {}))}</td>
    </tr>`).join("");
    const grades = (r.grades || []).map((g) => `<div class="bar-row"><span class="bar-label">${esc(g.grade)} · ${esc(g.grade_label)}</span><span class="bar-track"><span class="bar-fill ${g.grade === "L1" ? "gold" : ""}" style="width:${Math.min(100, g.n * 5)}%"></span></span><span class="bar-val">${num(g.n)}</span></div>`).join("");
    const jobs = D.jobs || { channels: [], items: [] };
    const jobRows = (jobs.channels || []).map((c) => `<div class="contact-card"><div class="contact-main"><strong>${esc(c.name || c.channel_id)}</strong><small>${esc(c.status)} · ${esc(short(c.reason || c.note || "", 56))}</small></div><span class="pill ${c.status === "blocked" ? "low" : "gold"}">${esc(c.status)}</span></div>`).join("");
    return `
      ${pageIntro("信源健康，是产品的地基", "22 条信源按 L1–L4 分级：L1 一手官方、L2 官方聚合、L3 商业数据库、L4 线索。被 WAF 或验证码阻断的源只登记、不绕过、不伪造数据。", "条信源已登记", num(r.total), `live 占比 ${r.live_share}%`)}
      <div class="grid-3">
        ${kpi("database", "信源总数", num(r.total), `live ${r.status_summary.live || 0} · blocked ${r.status_summary.blocked || 0}`)}
        ${kpi("shield", "采集请求", num((D.crawls.totals || {}).requests || 0), `累计 ${fmtBytes((D.crawls.totals || {}).bytes || 0)}`)}
        ${kpi("file", "落地区标题", num((D.crawls.cache || {}).rows || 0), "入库前先留全量底座")}
      </div>
      <div class="grid-2 wide-left">
        <section class="panel">
          <div class="panel-title"><h3>分级结构</h3><small>L1–L4</small></div>
          <div class="bars">${grades}</div>
          <div class="legend"><span>L1 = 交易所/央行/多边官方；L4 = 招聘类线索，仅作方向不单独定论</span></div>
        </section>
        <section class="panel">
          <div class="panel-title"><h3>采集留痕</h3><small>每次运行的请求数 / 字节 / 新增 / HTTP 分布</small></div>
          <div class="table-wrap"><table><thead><tr><th>批次</th><th>状态</th><th class="num">请求</th><th class="num">字节</th><th class="num">新增</th><th>HTTP</th></tr></thead><tbody>${runs || '<tr><td colspan="6" class="empty">暂无</td></tr>'}</tbody></table></div>
        </section>
      </div>
      <section class="panel">
        <div class="panel-title"><h3>信源登记表</h3><small>状态 / 分级 / 探针结果 / 已采行数</small></div>
        <div class="table-wrap"><table><thead><tr><th>信源</th><th>等级</th><th>状态</th><th>说明</th><th class="num">探针</th><th class="num">行数</th></tr></thead><tbody>${items || '<tr><td colspan="6" class="empty">暂无</td></tr>'}</tbody></table></div>
      </section>
      <section class="panel">
        <div class="panel-title"><h3>招聘通道 · 诚实披露</h3><small>8 条通道实测全部被风控阻断，只登记不绕过</small></div>
        ${jobRows || '<div class="empty">暂无</div>'}
        <div class="legend"><span>${esc((jobs.coverage || {}).note || "")}</span></div>
      </section>`;
  }

  function renderLineage() {
    const ds = (D.lineage && D.lineage.datasets) || [];
    const rows = ds.map((d) => `<tr>
      <td><strong>${esc(d.name)}</strong><span class="sub">${esc(d.dataset_id)} · ${esc(d.kind)} · ${esc(d.integration_mode || "")}</span></td>
      <td>${gradePill(d.grade, d.grade_label)}</td>
      <td class="num">${num(d.rows)}</td>
      <td class="num">${num(d.evidence_count)}</td>
      <td class="hash">${esc(d.digest || "—")}</td>
      <td>${esc((d.crawl || {}).run_id || "—")}</td>
    </tr>`).join("");
    const steps = [
      ["① 结论", "页面上的阶段、需求、风险判断"],
      ["② 规则命中", "标题里的动作词与国别词（matched 字段）"],
      ["③ 证据对象", "evidence 行：SHA-256 + 捕获时间 + 摘录"],
      ["④ 原件", "交易所详情页 / PDF / 台账行"],
      ["⑤ 数据集", "dataset_id + rows + evidence_digest"],
      ["⑥ 采集批次", "crawl_run：请求数、HTTP 码、原始快照目录"],
      ["⑦ 信源等级", "L1–L4 + 分级理由 + 可用性状态"]
    ].map((s) => `<div class="contact-card"><div class="contact-main"><strong>${esc(s[0])}</strong><small>${esc(s[1])}</small></div><span class="pill green">可复核</span></div>`).join("");
    const chain = D.meta.chain || {};
    return `
      ${pageIntro("每一个结论，都能倒着走回原件", "七步链：结论 → 规则命中 → 证据对象 → 原件 → 数据集 → 采集批次 → 信源等级。审阅者不需要相信模型，只需要顺着链点开文件。", "条证据可回溯", num(chain.events_checked || 0), chain.ok ? "链校验通过" : "链校验异常")}
      <div class="grid-2 wide-left">
        <section class="panel">
          <div class="panel-title"><h3>七步血缘</h3><small>固定顺序，缺一环即视为不合格证据</small></div>
          ${steps}
        </section>
        <section class="panel">
          <div class="panel-title"><h3>链状态</h3><small>逐条 prev_hash → payload_hash → chain_hash</small></div>
          <div class="kv">
            <dt>审计事件</dt><dd>${num(chain.events_checked || 0)}</dd>
            <dt>数据集摘要</dt><dd>${num(chain.datasets_checked || 0)} 个已封存</dd>
            <dt>最新链哈希</dt><dd class="hash">${esc((chain.last_hash || "").slice(0, 40))}</dd>
            <dt>校验结果</dt><dd>${chain.ok ? "通过" : "异常"}</dd>
          </div>
          <div class="legend"><span>复算命令：python -m compass.cli verify</span></div>
        </section>
      </div>
      <section class="panel">
        <div class="panel-title"><h3>数据集血缘台账</h3><small>${ds.length} 个数据集 · 摘要前 16 位</small></div>
        <div class="table-wrap"><table><thead><tr><th>数据集</th><th>等级</th><th class="num">行数</th><th class="num">证据</th><th>摘要</th><th>采集批次</th></tr></thead><tbody>${rows || '<tr><td colspan="6" class="empty">暂无</td></tr>'}</tbody></table></div>
      </section>`;
  }

  function openAnn(id) {
    const a = (D.announcements.items || []).find((x) => x.ann_id === id);
    if (!a) return;
    const steps = [
      ["规则命中", `动作 ${a.matched || "—"} → ${a.label || a.action}`],
      ["国别归一", a.countries || "未点国别（仅出海词）"],
      ["阶段推断", `${a.stage} · ${(STAGE[a.stage] || {}).label || ""}`],
      ["证据对象", a.evidence_id || "—"],
      ["原件", a.pdf_url || a.url || "—"]
    ].map((s) => `<div class="kv"><dt>${esc(s[0])}</dt><dd class="hash">${esc(s[1])}</dd></div>`).join("");
    showDrawer("DISCLOSURE / 公告原件", `
      <h2 class="drawer-title">${esc(a.title)}</h2>
      <div class="drawer-sub">${esc(a.sec_name)} ${esc(a.sec_code)} · ${fmtDate(a.published_at)} · ${esc(a.via || "")}</div>
      <div class="drawer-close-row">${badgeStage(a.stage)}${gradePill("L1")}<span class="pill blue">${esc(a.label || ACTION_LABEL[a.action] || a.action)}</span>${a.is_overseas ? '<span class="pill gold">出海口径</span>' : ""}</div>
      <div class="drawer-section"><h4>抽取结果</h4><div class="kv">
        <dt>国别</dt><dd>${esc(a.countries || a.region || "—")}</dd>
        <dt>行业</dt><dd>${esc(a.sector || "—")}</dd>
        <dt>金额</dt><dd>${esc(a.amount_text || "标题未披露")}</dd>
        <dt>主体</dt><dd>${esc(a.entity_display || a.sec_name)}</dd>
      </div></div>
      <div class="drawer-section"><h4>这一条是怎么变成结论的</h4>${steps}</div>
      <div class="drawer-section"><h4>原件</h4>${sourceLink(a.url, "巨潮详情页")} ${a.pdf_url ? sourceLink(a.pdf_url, "PDF 原文") : ""}</div>
      <div class="note"><div><b>口径</b>：标题级抽取，未读正文；金额与合同细节以 PDF 为准，签约前须做正文复核。</div></div>`);
  }

  function openMdb(id) {
    const m = (D.mdb.items || []).find((x) => x.notice_id === id) ||
      (D.opportunities.mdb_projects || []).find((x) => x.id === id);
    if (!m) return;
    showDrawer("MDB / 多边招标", `
      <h2 class="drawer-title">${esc(m.project_name || m.title)}</h2>
      <div class="drawer-sub">${esc(m.bank || "")} · ${esc(m.country || "")} · ${esc(m.sector || "")}</div>
      <div class="drawer-close-row">${m.due_soon ? '<span class="pill gold">90 天内截标</span>' : '<span class="pill">开放</span>'}${gradePill("L1")}</div>
      <div class="drawer-section"><h4>关键字段</h4><div class="kv">
        <dt>项目号</dt><dd class="hash">${esc(m.project_id || "—")}</dd>
        <dt>类型</dt><dd>${esc(m.notice_type || "—")}</dd>
        <dt>截标</dt><dd>${fmtDate(m.deadline)}</dd>
        <dt>发布</dt><dd>${fmtDate(m.published_at)}</dd>
        <dt>金额</dt><dd>${esc(m.amount_text || "未披露")}</dd>
      </div></div>
      <div class="drawer-section"><h4>原件</h4>${sourceLink(m.url, "世界银行公告页") || '<div class="empty">无直链</div>'}</div>`);
  }

  function init() {
    let theme = "dark";
    try { theme = localStorage.getItem("compass-theme") || "dark"; } catch (e) {}
    if (!theme) theme = "dark";
    applyTheme(theme);
    bindGlobal();
    const initial = (location.hash || "").replace(/^#\//, "");
    state.view = VIEW_META[initial] ? initial : "overview";
    renderView();
  }

  init();
})();

