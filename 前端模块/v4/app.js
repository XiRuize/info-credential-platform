/* 出海罗盘 v4 · 产品与分析层（只读消费 v4 快照 / API；所有数字均来自数据，不在页面写死） */
(function () {
  'use strict';

  var V4 = { snap: null, api: false };
  var PORTS = { map: null, state: null };

  // ------------------------------------------------------------ utilities
  function $(sel, root) { return (root || document).querySelector(sel); }
  function $$(sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); }
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  var NF = new Intl.NumberFormat('en-US');
  function num(n) { return (n == null || isNaN(n)) ? '—' : NF.format(Math.round(Number(n))); }
  function dec(n, d) { return (n == null || isNaN(n)) ? '—' : Number(n).toFixed(d == null ? 1 : d); }
  function pct(x, d) { return (x == null || isNaN(x)) ? '—' : (Number(x) * 100).toFixed(d == null ? 1 : d) + '%'; }
  function signedPct(x, d) { return (x == null || isNaN(x)) ? '—' : (Number(x) > 0 ? '+' : '') + Number(x).toFixed(d == null ? 1 : d) + '%'; }
  function fmtUsd(x) {
    if (x == null || isNaN(x)) return '—';
    x = Number(x);
    var a = Math.abs(x);
    if (a >= 1e9) return '$' + (x / 1e9).toFixed(2) + 'B';
    if (a >= 1e6) return '$' + (x / 1e6).toFixed(2) + 'M';
    if (a >= 1e3) return '$' + (x / 1e3).toFixed(1) + 'K';
    return '$' + x.toFixed(0);
  }
  function safeHref(u) { return /^https?:\/\//i.test(String(u || '')) ? String(u) : ''; }
  function debounce(fn, ms) {
    var t; return function () { var a = arguments, self = this; clearTimeout(t); t = setTimeout(function () { fn.apply(self, a); }, ms || 160); };
  }
  function stageBadge(stage, label) {
    if (!stage) return '';
    return '<span class="tag stage">' + esc(stage) + (label ? ' · ' + esc(label) : '') + '</span>';
  }
  function bandBadge(band) {
    if (!band) return '<span class="tag band none">未披露主营构成</span>';
    var cls = band === '无' ? 'band none' : 'band';
    return '<span class="tag ' + cls + '">' + esc(band) + '</span>';
  }
  function estimateTag(isEst) {
    return Number(isEst) === 1 ? '<span class="tag est" title="规则估算：is_estimate=1，不是报价、授信或收入预测依据">估算 · is_estimate=1</span>' : '';
  }
  function evidenceLink(eid, label) {
    if (!eid) return '';
    return '<button type="button" class="ev-link" data-evidence="' + esc(eid) + '" title="点击查看证据行与血缘：' + esc(eid) + '">' + esc(label || eid) + '</button>';
  }
  function companyLink(id, name) {
    return '<a href="#/company/' + encodeURIComponent(id) + '">' + esc(name || id) + '</a>';
  }
  function emptyText(t) { return '<span class="muted">' + esc(t || '无数据 / 未披露') + '</span>'; }

  // ------------------------------------------------------------ data loading
  function loadScript(src, globalName) {
    return new Promise(function (resolve, reject) {
      var s = document.createElement('script');
      s.src = src; s.async = true;
      s.onload = function () { var v = window[globalName]; v ? resolve(v) : reject(new Error('快照脚本缺少数据')); };
      s.onerror = function () { reject(new Error('无法加载 ' + src)); };
      document.head.appendChild(s);
    });
  }
  async function loadSnapshot() {
    if (location.protocol === 'file:') {
      return { snap: await loadScript('../../数据分析模块/data/v4/snapshot.js', '__COMPASS_V4_SNAPSHOT__'), api: false };
    }
    var urls = ['/data/v4/snapshot.json', '../../数据分析模块/data/v4/snapshot.json'];
    for (var i = 0; i < urls.length; i++) {
      try {
        var r = await fetch(urls[i], { cache: 'no-store' });
        if (r.ok) return { snap: await r.json(), api: urls[i] === '/data/v4/snapshot.json' };
      } catch (e) { /* try next */ }
    }
    return { snap: await loadScript('../../数据分析模块/data/v4/snapshot.js', '__COMPASS_V4_SNAPSHOT__'), api: false };
  }

  // ------------------------------------------------------------ chrome / router
  var NAV = [
    ['overview', '01', '总览'],
    ['companies', '02', '企业 360'],
    ['needs', '03', '需求与机会池'],
    ['distribution', '04', '阶段与分布'],
    ['ports', '05', '港航地图'],
    ['audit', '06', '证据审计'],
    ['boundary', '07', '口径与边界'],
    ['enterprise', '08', '出海意愿'],
    ['flows', '09', '物流 · 资金流 · 信息流'],
    ['chain', '10', '供应链链条'],
    ['graph', '11', '企业关联图谱']
  ];
  var ROUTES = {
    overview: ['总览', 'OVERVIEW'],
    companies: ['企业 360', 'COMPANY 360'],
    company: ['企业 360 · 详情', 'COMPANY 360 / DETAIL'],
    needs: ['需求矩阵与机会池', 'NEED MATRIX & OPPORTUNITY POOL'],
    distribution: ['阶段漏斗与分布', 'STAGE FUNNEL & DISTRIBUTION'],
    ports: ['全球港口与航运地图', 'PORT & SHIPPING MAP'],
    audit: ['证据审计与血缘', 'EVIDENCE AUDIT & LINEAGE'],
    boundary: ['口径与边界', 'SCOPE & BOUNDARY'],
    enterprise: ['出海意愿与战略', 'OEI / ODR / OCC OUTBOUND INTENT'],
    flows: ['物流 · 资金流 · 信息流', 'LOGISTICS · CAPITAL · INFORMATION'],
    chain: ['全球供应链链条', 'GLOBAL SUPPLY CHAIN'],
    graph: ['企业关联图谱', 'COMPANY RELATIONSHIP GRAPH'],
    evidence: ['证据下钻', 'EVIDENCE DRILL-DOWN']
  };

  function initChrome() {
    $('#nav').innerHTML = NAV.map(function (n) {
      return '<a href="#/' + n[0] + '" data-route="' + n[0] + '"><span class="idx">' + n[1] + '</span><span>' + n[2] + '</span></a>';
    }).join('');
    var m = V4.snap.meta || {};
    var vs = m.verify_summary || {};
    var gen = (m.generated_at || '—').replace('T', ' ').slice(0, 19);
    $('#topSource').textContent = '数据源 数据存储模块/database v4 · run ' + (m.source_run_id || '—');
    $('#topGenerated').textContent = '生成 ' + gen;
    var tc = $('#topChain');
    tc.textContent = vs.chain_ok ? '证据链校验通过' : '证据链校验异常';
    tc.classList.toggle('ok', !!vs.chain_ok);
    tc.classList.toggle('bad', !vs.chain_ok);
    $('#sideChain').innerHTML = '<span class="dot ' + (vs.chain_ok ? '' : 'bad') + '"></span><span>' + (vs.chain_ok ? '证据链校验通过' : '证据链校验异常') + '</span>';
    $('#sideMeta').innerHTML = '证据 ' + num(vs.evidence_checked) + ' 条 · 数据集 ' + num(vs.datasets_checked) + ' 个 · 审计事件 ' + num(vs.events_checked) + ' 个<br>生成于 ' + esc(gen) + ' · 只读';
    $('#footMeta').textContent = 'v4.1 · 数据运行号 ' + (m.source_run_id || '—') + ' · 快照生成 ' + gen;
  }

  function parseRoute() {
    var raw = (location.hash || '#/overview').replace(/^#\/?/, '') || 'overview';
    var query = {};
    var qi = raw.indexOf('?');
    if (qi >= 0) {
      raw.slice(qi + 1).split('&').forEach(function (p) {
        if (!p) return;
        var kv = p.split('=');
        query[decodeURIComponent(kv[0])] = decodeURIComponent(kv[1] || '');
      });
      raw = raw.slice(0, qi);
    }
    var parts = raw.split('/');
    return { name: parts[0] || 'overview', path: decodeURIComponent(parts.slice(1).join('/')), query: query };
  }

  function render() {
    var r = parseRoute();
    var meta = ROUTES[r.name] || ROUTES.overview;
    $('#pageTitle').textContent = meta[0];
    $('#pageKicker').textContent = meta[1];
    var navKey = r.name === 'company' ? 'companies' : r.name;
    $$('#nav a').forEach(function (a) { a.classList.toggle('active', a.dataset.route === navKey); });
    var view = $('#view');
    if (PORTS.map) { try { PORTS.map.remove(); } catch (e) { /* noop */ } PORTS.map = null; PORTS.state = null; }
    view.classList.remove('map-view');
    window.scrollTo(0, 0);
    if (r.name === 'evidence') {
      renderOverview(view, r);
      if (r.path) openEvidence(r.path);
      return;
    }
    var fn = { overview: renderOverview, companies: renderCompanies, company: renderCompany, needs: renderNeeds, distribution: renderDistribution, ports: renderPorts, audit: renderAudit, boundary: renderBoundary, enterprise: renderEnterprise, flows: renderFlows, chain: renderChain, graph: renderGraph }[r.name] || renderOverview;
    try { fn(view, r); }
    catch (e) { console.error(e); view.innerHTML = '<div class="panel error">渲染失败：' + esc(e.message) + '</div>'; }
  }

  // ------------------------------------------------------------ evidence drawer
  function openDrawer() {
    $('#drawer').classList.add('open');
    $('#drawerBackdrop').classList.add('open');
    $('#drawer').setAttribute('aria-hidden', 'false');
  }
  function closeDrawer() {
    $('#drawer').classList.remove('open');
    $('#drawerBackdrop').classList.remove('open');
    $('#drawer').setAttribute('aria-hidden', 'true');
  }
  function field(k, v) {
    return '<div class="field"><span class="k">' + esc(k) + '</span><div class="v">' + v + '</div></div>';
  }
  function renderEvidenceDetail(data, eid) {
    var ev = data.evidence || {};
    var ds = data.dataset || null;
    var ae = data.audit_event || null;
    var refs = data.references || {};
    var url = safeHref(ev.url || (ev.source_url));
    var html = '<h3 style="margin-top:0">证据行</h3>';
    html += field('evidence_id', '<span class="num">' + esc(ev.evidence_id || eid) + '</span>');
    html += field('dataset_id', '<span class="num">' + esc(ev.dataset_id || '—') + '</span>');
    html += field('source_url', url ? '<a href="' + esc(url) + '" target="_blank" rel="noopener">' + esc(ev.url || ev.source_url) + '</a>' : emptyText('无来源 URL'));
    if (ev.captured_at) html += field('captured_at', esc(ev.captured_at));
    if (ev.reliability) html += field('reliability', esc(ev.reliability));
    if (ev.source_file) html += field('source_file', esc(ev.source_file));
    html += field('content_sha256', '<span class="num break">' + esc(ev.content_sha256 || '—') + '</span>');
    html += '<h3>原文摘录（excerpt）</h3>' + (ev.excerpt ? '<blockquote>' + esc(ev.excerpt) + (ev.excerpt_truncated ? '…（快照片段已截断，完整摘录请通过 serve API 查看）' : '') + '</blockquote>' : emptyText('无摘录'));
    if (ev.raw_json) {
      html += '<h3>原始载体（raw_json）</h3><details><summary>展开原始 JSON' + (ev.raw_json_truncated ? '（已截断）' : '') + '</summary><pre>' + esc(ev.raw_json) + '</pre></details>';
    }
    html += '<h3>所属数据集</h3>';
    if (ds) {
      html += field('dataset_id / name', '<span class="num">' + esc(ds.dataset_id) + '</span> · ' + esc(ds.name));
      html += field('rows（证据行数）', esc(ds.rows) + ' 行 · 置信度 ' + esc(ds.confidence || '—') + ' · 接入方式 ' + esc(ds.integration_mode || '—'));
      html += field('sha256（原始文件摘要）', '<span class="num break">' + esc(ds.sha256 || '（旧承接数据集无源文件摘要，notes 已标注）') + '</span>');
      html += field('evidence_digest', '<span class="num break">' + esc(ds.evidence_digest || '—') + '</span>');
      if (ds.notes) html += field('notes', esc(ds.notes));
    } else html += emptyText('未找到数据集登记');
    html += '<h3>审计事件（哈希链）</h3>';
    if (ae) {
      html += field('event_id / action', '<span class="num">' + esc(ae.event_id) + '</span> · ' + esc(ae.action) + ' · ' + esc(ae.occurred_at || ''));
      html += field('chain_hash', '<span class="num break">' + esc(ae.chain_hash) + '</span>');
    } else html += emptyText('未找到审计事件');
    html += '<h3>被引用（evidence → 结论 / 事件）</h3>';
    var needs = refs.needs || [];
    if (needs.length) {
      html += '<div class="small muted">需求评分（' + (refs.needs_total != null ? num(refs.needs_total) : needs.length) + ' 条引用，展示前 ' + needs.length + ' 条）</div><ul class="small" style="padding-left:18px;margin:4px 0 8px">';
      needs.forEach(function (n) {
        html += '<li>' + companyLink(n.company_id, n.name || n.company_id) + ' · ' + esc(n.label || n.product_line) + ' · 强度 <b class="num">' + dec(n.strength, 0) + '</b> ' + estimateTag(n.is_estimate) + '</li>';
      });
      html += '</ul>';
    }
    var tl = refs.timeline || [];
    if (tl.length) {
      html += '<div class="small muted">统一事件（' + (refs.timeline_total != null ? num(refs.timeline_total) : tl.length) + ' 条引用）</div><ul class="small" style="padding-left:18px;margin:4px 0 8px">';
      tl.forEach(function (t) {
        html += '<li>' + esc(t.event_date || '—') + ' · ' + esc(t.event_subtype || t.event_type) + ' · ' + esc(t.title || '') + (t.company_name ? '（' + companyLink(t.company_id, t.company_name) + '）' : '') + '</li>';
      });
      html += '</ul>';
    }
    if (!needs.length && !tl.length) html += '<div class="muted small">快照切片中没有找到直接引用的需求/事件；可通过 API /api/v4/evidence/' + esc(eid) + ' 查看完整引用。</div>';
    return html;
  }
  async function openEvidence(eid) {
    var body = $('#drawerBody');
    openDrawer();
    body.innerHTML = '<div class="loading">加载证据 ' + esc(eid) + ' …</div>';
    var data = null;
    if (V4.api) {
      try {
        var r = await fetch('/api/v4/evidence/' + encodeURIComponent(eid), { cache: 'no-store' });
        if (r.ok) data = await r.json();
      } catch (e) { /* fallback snapshot */ }
    }
    if (!data) {
      var ev = V4.snap.evidence[eid];
      if (!ev) {
        body.innerHTML = '<div class="panel error">快照证据切片中未找到 <span class="num">' + esc(eid) + '</span>。<br>快照覆盖全部结论/事件引用的证据；任意外部 evidence_id 请通过 <code>python -m 数据分析模块.app serve</code> 的 /api/v4/evidence/&lt;id&gt; 查询。</div>';
        return;
      }
      var ds = (V4.snap.datasets.items || []).filter(function (d) { return d.dataset_id === ev.dataset_id; })[0] || null;
      var ae = ds ? (V4.snap.audit.events || []).filter(function (e) { return e.event_id === ds.audit_event_id; })[0] || null : null;
      data = {
        evidence: ev, dataset: ds, audit_event: ae,
        references: {
          needs: V4.snap.needs.filter(function (n) { return n.evidence_id === eid; }).slice(0, 12),
          timeline: V4.snap.timeline.filter(function (t) { return t.evidence_id === eid; }).slice(0, 12)
        }
      };
    }
    body.innerHTML = renderEvidenceDetail(data, eid);
  }

  // ------------------------------------------------------------ OVERVIEW
  function stageBarsHtml(funnel) {
    var items = funnel.items || [];
    var max = Math.max.apply(null, items.map(function (x) { return x.n; }).concat([1]));
    return '<div class="bars">' + items.map(function (x) {
      return '<div class="bar-row"><div class="bar-label"><b>' + esc(x.stage) + '</b> ' + esc(x.label) + '</div>' +
        '<div class="bar-track"><div class="bar-fill s-' + esc(x.stage) + '" style="width:' + Math.max(2, x.n / max * 100).toFixed(1) + '%"></div></div>' +
        '<div class="bar-val num">' + num(x.n) + '<span>' + pct(x.share, 1) + '</span></div></div>';
    }).join('') + '</div>';
  }
  function bandBarsHtml(band) {
    var items = band.items || [];
    var max = Math.max.apply(null, items.map(function (x) { return x.n; }).concat([1]));
    return '<div class="bars">' + items.map(function (x) {
      return '<div class="bar-row"><div class="bar-label" title="' + esc(x.label) + '">' + esc(x.label.length > 10 ? x.label.slice(0, 10) + '…' : x.label) + '</div>' +
        '<div class="bar-track"><div class="bar-fill ' + esc(x.key) + '" style="width:' + Math.max(2, x.n / max * 100).toFixed(1) + '%"></div></div>' +
        '<div class="bar-val num">' + num(x.n) + '<span>' + pct(x.share, 1) + '</span></div></div>';
    }).join('') + '</div>';
  }
  function kpiCard(k) {
    return '<div class="kpi ' + esc(k.group || '') + '">' +
      '<div class="kpi-label">' + esc(k.label) + '</div>' +
      '<div class="kpi-value num">' + num(k.value) + '<span class="kpi-unit">' + esc(k.unit || '') + '</span></div>' +
      '<div class="kpi-note">' + esc(k.note || '') + '</div>' +
      '<div class="kpi-src">' + esc(k.table || '') + '</div></div>';
  }
  function sortNeedsStrength(a, b) {
    return (b.strength - a.strength) || ((b.est_high_usd || 0) - (a.est_high_usd || 0)) || String(a.company_id).localeCompare(String(b.company_id));
  }
  function needCard(it, rank) {
    var hasEst = it.est_low_usd != null || it.est_high_usd != null;
    return '<div class="opp-card">' +
      '<div class="opp-head"><span class="rank">#' + rank + '</span>' + companyLink(it.company_id, it.name || it.company_id) +
      (it.is_shadow ? ' <span class="tag shadow">影子主体 · 未并入 A 股</span>' : '') +
      (it.evidence_id ? evidenceLink(it.evidence_id, '证据 ' + it.evidence_id.slice(0, 14) + '…') : '') + '</div>' +
      '<div class="opp-body"><div class="strength"><span class="num big">' + dec(it.strength, 0) + '</span><small>/100 需求强度</small>' +
      '<div class="meter"><i style="width:' + Math.max(0, Math.min(100, Number(it.strength) || 0)) + '%"></i></div></div>' +
      '<div>' + (hasEst ? '<span class="est-val num">' + fmtUsd(it.est_low_usd) + ' – ' + fmtUsd(it.est_high_usd) + '</span> ' + estimateTag(it.is_estimate) : '<span class="muted">规模：无估算</span>') + '</div></div>' +
      '<div class="opp-basis"><span class="tag plain">依据</span> ' + esc(it.basis || '—') + '</div>' +
      '<div class="opp-foot"><span class="muted">置信度 ' + esc(it.confidence || '—') + ' · 行业 ' + esc(it.industry_l1 || '—') + ' · 阶段 ' + esc(it.stage || '—') + ' · 境外 ' + esc(it.overseas_band || '未披露') + '</span></div></div>';
  }
  function renderOverview(view) {
    var s = V4.snap, ov = s.overview, m = s.meta || {}, vs = m.verify_summary || {};
    var primary = ov.kpis.filter(function (k) { return k.group === 'primary'; });
    var secondary = ov.kpis.filter(function (k) { return k.group !== 'primary'; });
    var settleCode = (ov.product_lines[0] && ov.product_lines[0].code) || 'settlement';
    var lineMeta = ov.product_lines.filter(function (l) { return l.code === settleCode; })[0] || {};
    var top = s.needs.filter(function (n) { return !n.is_shadow && n.product_line === settleCode; }).sort(sortNeedsStrength).slice(0, 8);
    var html = '';
    html += '<div class="hero"><div><h2>v4 分域多库 · 产品与分析层</h2>' +
      '<p>A 股出海阶段、境外收入刻度、六条产品线需求与证据链，全部实时读取 <code>数据存储模块/database</code> 的 v4 分域多库（事实 / 推断 / 证据分库）。本页所有数字来自快照导出，无手写常量。</p></div>' +
      '<div class="hero-chips">' +
      '<span class="hero-chip">数据运行号 <b>' + esc(m.source_run_id || '—') + '</b></span>' +
      '<span class="hero-chip">快照生成 <b>' + esc((m.generated_at || '—').replace('T', ' ').slice(0, 19)) + '</b></span>' +
      '<span class="hero-chip">verify <b>' + (vs.ok ? num(vs.checks_total) + ' 项全过' : '异常') + '</b></span>' +
      '<span class="hero-chip">chain_ok <b>' + (vs.chain_ok ? 'true' : 'false') + '</b></span>' +
      '</div></div>';
    html += '<div class="section-title">核心 KPI · 与 v4 库 COUNT(*) 一致</div>';
    html += '<div class="kpi-grid">' + primary.map(kpiCard).join('') + '</div>';
    html += '<div style="height:14px"></div><div class="kpi-grid small">' + secondary.map(kpiCard).join('') + '</div>';

    html += '<div class="grid grid-2" style="margin-top:18px">' +
      '<div class="panel"><div class="panel-head"><h3 class="panel-title">阶段漏斗（A 股口径）</h3><span class="panel-sub">' + esc(ov.stage_funnel.scope) + ' · 共 ' + num(ov.stage_funnel.total) + ' 家</span></div>' + stageBarsHtml(ov.stage_funnel) +
      '<div class="small muted" style="margin-top:10px">含影子主体口径（company_stage ' + num(ov.stage_funnel_all.total) + ' 行）：' + ov.stage_funnel_all.items.map(function (x) { return esc(x.stage) + ' ' + num(x.n); }).join(' / ') + '。 <a href="#/distribution">查看大图 →</a></div></div>' +
      '<div class="panel"><div class="panel-head"><h3 class="panel-title">境外收入刻度（分档）</h3><span class="panel-sub">' + esc(ov.band_distribution.scope) + '</span></div>' + bandBarsHtml(ov.band_distribution) +
      '<div class="small muted" style="margin-top:10px">境外收入占比来自定期报告「分地区收入」；占比 ≥20% 直接 +30 分进 S2 及以上。无数据不补零，单列为“未披露主营构成”。</div></div></div>';

    html += '<div class="panel"><div class="panel-head"><h3 class="panel-title">Top 机会预览 · ' + esc(lineMeta.name || '') + '</h3>' +
      '<span class="panel-sub">按需求强度排序 · Top ' + top.length + ' · ' + esc(lineMeta.description || '') + ' <a href="#/needs?line=' + encodeURIComponent(settleCode) + '">进入机会池 →</a></span></div>' +
      '<div class="opp-grid">' + top.map(function (it, i) { return needCard(it, i + 1); }).join('') + '</div>' +
      '<div class="small muted" style="margin-top:10px">需求强度为 0–100 启发式规则分，不是违约概率；规模区间为规则估算，均标 <span class="tag est">估算 · is_estimate=1</span>。</div></div>';

    html += '<div class="view-links">' +
      '<a class="view-link-card" href="#/companies"><b>02 企业 360 →</b><span>按名称/代码/行业/阶段检索，查看画像、需求矩阵、出海时间线与证据下钻</span></a>' +
      '<a class="view-link-card" href="#/needs"><b>03 需求与机会池 →</b><span>六条产品线筛选、强度排序、行业 × 产品线热力与估算标注</span></a>' +
      '<a class="view-link-card" href="#/audit"><b>05 证据审计 →</b><span>数据集封存摘要、哈希链、清单勾稽与一条结论的完整血缘</span></a>' +
      '<a class="view-link-card" href="#/boundary"><b>06 口径与边界 →</b><span>主体范围、缺失项、估算规则与已知缺口（G1–G5）</span></a></div>';
    view.innerHTML = html;
  }

  // ------------------------------------------------------------ COMPANIES
  var compState = { q: '', stage: '', industry: '', band: '', province: '', include_shadow: false, sort: 'stage_score', page: 1, pageSize: 30 };
  var _compOpts = { industries: [], provinces: [] };
  function buildCompanyOptions() {
    if (_compOpts.industries.length) return;
    var m1 = new Map(), m2 = new Map();
    V4.snap.companies.forEach(function (c) {
      if (c.industry_l1) m1.set(c.industry_l1, (m1.get(c.industry_l1) || 0) + 1);
      if (c.province) m2.set(c.province, (m2.get(c.province) || 0) + 1);
    });
    _compOpts.industries = Array.from(m1.entries()).sort(function (a, b) { return b[1] - a[1]; });
    _compOpts.provinces = Array.from(m2.entries()).sort(function (a, b) { return b[1] - a[1]; });
  }
  function selOpts(list, selected) {
    return list.map(function (x) {
      var v = Array.isArray(x) ? x[0] : x, l = Array.isArray(x) ? x[1] : x;
      return '<option value="' + esc(v) + '"' + (String(v) === String(selected) ? ' selected' : '') + '>' + esc(l) + '</option>';
    }).join('');
  }
  function filterCompanyList() {
    var st = compState;
    var pool = st.include_shadow ? V4.snap.companies.concat(V4.snap.shadows || []) : V4.snap.companies;
    var q = st.q.toLowerCase();
    var rows = pool.filter(function (c) {
      if (q) {
        var hay = ((c.name || '') + ' ' + c.company_id + ' ' + (c.secucode || '') + ' ' + (c.name_en || '')).toLowerCase();
        if (hay.indexOf(q) < 0) return false;
      }
      if (st.stage && c.stage !== st.stage) return false;
      if (st.industry && c.industry_l1 !== st.industry && c.industry_l2 !== st.industry) return false;
      if (st.band && (c.overseas_band || '') !== st.band) return false;
      if (st.province && c.province !== st.province) return false;
      return true;
    });
    var sf = st.sort;
    rows.sort(function (a, b) {
      if (sf === 'name') return String(a.name || '').localeCompare(String(b.name || ''), 'zh');
      var va = a[sf], vb = b[sf];
      if (va == null && vb == null) return String(a.company_id).localeCompare(String(b.company_id));
      if (va == null) return 1;
      if (vb == null) return -1;
      return (vb - va) || String(a.company_id).localeCompare(String(b.company_id));
    });
    return rows;
  }
  function updateCompanyTable() {
    var rows = filterCompanyList();
    var st = compState;
    var pages = Math.max(1, Math.ceil(rows.length / st.pageSize));
    if (st.page > pages) st.page = pages;
    if (st.page < 1) st.page = 1;
    var slice = rows.slice((st.page - 1) * st.pageSize, st.page * st.pageSize);
    $('#cCount').innerHTML = '共 <b class="num">' + num(rows.length) + '</b> 家主体（' + (st.include_shadow ? 'A 股 + 影子主体' : 'A 股口径 company_360') + '）· 第 ' + st.page + ' / ' + pages + ' 页';
    var html = '<table class="data"><thead><tr>' +
      '<th>企业</th><th>代码</th><th>行业</th><th>地区</th><th>阶段</th><th class="num">阶段分</th><th class="num">信号</th><th class="num">ODI</th><th class="num">专利</th><th>覆盖国家/地区</th><th class="num">境外占比</th><th>境外分档</th><th class="num">需求峰值</th></tr></thead><tbody>';
    if (!slice.length) html += '<tr><td colspan="13" class="muted">无匹配主体，请调整筛选条件。</td></tr>';
    slice.forEach(function (c) {
      var isShadow = !!c.is_shadow || String(c.company_id).indexOf('CN:NAME') === 0;
      var nameHtml = companyLink(c.company_id, c.name || c.company_id) + (isShadow ? ' <span class="tag shadow">影子</span>' : '');
      html += '<tr>' +
        '<td>' + nameHtml + '</td>' +
        '<td class="num">' + esc(c.secucode || (isShadow ? '—' : c.company_id.replace(/^CN:/, ''))) + '</td>' +
        '<td>' + esc(c.industry_l1 || '—') + (c.industry_l2 ? '<div class="small muted">' + esc(c.industry_l2) + '</div>' : '') + '</td>' +
        '<td>' + esc(c.province || '—') + '</td>' +
        '<td>' + stageBadge(c.stage, c.stage_label) + '</td>' +
        '<td class="num">' + dec(c.stage_score, 0) + '</td>' +
        '<td class="num">' + num(c.signal_count) + '</td>' +
        '<td class="num">' + num(c.odi_count) + '</td>' +
        '<td class="num">' + num(c.patent_count) + '</td>' +
        '<td>' + esc(c.countries || '—') + '</td>' +
        '<td class="num">' + (c.overseas_ratio == null ? '—' : pct(c.overseas_ratio, 1)) + '</td>' +
        '<td>' + (isShadow ? '—' : bandBadge(c.overseas_band)) + '</td>' +
        '<td class="num">' + dec(c.need_strength, 0) + '</td></tr>';
    });
    html += '</tbody></table>';
    $('#cTableWrap').innerHTML = html;
    $('#cPager').innerHTML = '<button class="btn" data-page="' + (st.page - 1) + '" ' + (st.page <= 1 ? 'disabled' : '') + '>← 上一页</button>' +
      '<span class="num">' + st.page + ' / ' + pages + '</span>' +
      '<button class="btn" data-page="' + (st.page + 1) + '" ' + (st.page >= pages ? 'disabled' : '') + '>下一页 →</button>';
  }
  function renderCompanies(view, r) {
    buildCompanyOptions();
    if (r.query.q != null && r.query.q !== '') { compState.q = r.query.q; compState.page = 1; }
    if (r.query.stage != null && r.query.stage !== '') { compState.stage = r.query.stage; compState.page = 1; }
    var ov = V4.snap.overview;
    var stageOpts = [['', '全部阶段']].concat(ov.stage_funnel.items.map(function (x) { return [x.stage, x.stage + ' · ' + x.label + '（' + num(x.n) + '）']; }));
    var indOpts = [['', '全部行业']].concat(_compOpts.industries.map(function (x) { return [x[0], x[0] + '（' + num(x[1]) + '）']; }));
    var provOpts = [['', '全部地区']].concat(_compOpts.provinces.map(function (x) { return [x[0], x[0] + '（' + num(x[1]) + '）']; }));
    var bandOpts = [['', '全部分档']].concat(ov.band_distribution.items.filter(function (b) { return b.key !== 'undisclosed'; }).map(function (b) { return [b.band, b.label + '（' + num(b.n) + '）']; }));
    var sortOpts = [['stage_score', '按阶段分'], ['need_strength', '按需求峰值'], ['signal_count', '按信号数'], ['overseas_ratio', '按境外占比'], ['name', '按名称']];
    var html = '<div class="panel"><div class="filterbar">' +
      '<input type="search" id="cQ" placeholder="搜索企业名称 / 代码 / 英文名…" value="' + esc(compState.q) + '">' +
      '<select id="cStage">' + selOpts(stageOpts, compState.stage) + '</select>' +
      '<select id="cIndustry">' + selOpts(indOpts, compState.industry) + '</select>' +
      '<select id="cBand">' + selOpts(bandOpts, compState.band) + '</select>' +
      '<select id="cProvince">' + selOpts(provOpts, compState.province) + '</select>' +
      '<select id="cSort">' + selOpts(sortOpts, compState.sort) + '</select>' +
      '<label class="check"><input type="checkbox" id="cShadow"' + (compState.include_shadow ? ' checked' : '') + '> 含影子主体</label>' +
      '</div><div class="result-line"><span id="cCount"></span><span class="muted">点击企业名称进入 360 详情 · 影子主体为 CN:NAME 港股/其他披露主体，已单独标识</span></div>' +
      '<div class="table-wrap" id="cTableWrap"></div><div class="pager" id="cPager"></div></div>';
    view.innerHTML = html;
    updateCompanyTable();
    $('#cQ').addEventListener('input', debounce(function (e) { compState.q = e.target.value.trim(); compState.page = 1; updateCompanyTable(); }, 120));
    [['cStage', 'stage'], ['cIndustry', 'industry'], ['cBand', 'band'], ['cProvince', 'province'], ['cSort', 'sort']].forEach(function (pair) {
      $('#' + pair[0]).addEventListener('change', function (e) { compState[pair[1]] = e.target.value; compState.page = 1; updateCompanyTable(); });
    });
    $('#cShadow').addEventListener('change', function (e) { compState.include_shadow = e.target.checked; compState.page = 1; updateCompanyTable(); });
    $('#cPager').addEventListener('click', function (e) {
      var b = e.target.closest('[data-page]');
      if (b && !b.disabled) { compState.page = Number(b.dataset.page); updateCompanyTable(); window.scrollTo(0, 0); }
    });
  }

  // ------------------------------------------------------------ COMPANY DETAIL
  function kvRow(k, vHtml) { return '<tr><td class="k">' + esc(k) + '</td><td>' + (vHtml == null || vHtml === '' ? '<span class="muted">未披露</span>' : vHtml) + '</td></tr>'; }
  function enterpriseCardHtml(id) {
    var ent = V4.snap && V4.snap.enterprise;
    if (!ent) return '';
    var row = (ent.rows || {})[id];
    if (!row) return '';
    var parts = (ent.method && ent.method.oei_parts) || [];
    var bars = parts.map(function (p) {
      var v = row[p.key] == null ? 0 : Number(row[p.key]);
      var mx = p.max || 1;
      return '<div class="bar-row x-part-row"><div class="bar-label" title="' + esc(p.desc || '') + '"><b>' + esc(p.label) + '</b></div>' +
        '<div class="bar-track"><div class="bar-fill" style="width:' + Math.max(1.5, v / mx * 100).toFixed(1) + '%"></div></div>' +
        '<div class="bar-val num">' + dec(v, 1) + '<span>/' + num(mx) + '</span></div></div>';
    }).join('');
    var strat = row.strategy ? '<span class="tag stage">' + esc(row.strategy) + '</span>' : '<span class="muted">—</span>';
    var html = '<div class="panel"><div class="panel-head"><h3 class="panel-title">出海意愿评分（OEI / ODR / OCC）</h3>' +
      '<span class="panel-sub">规则启发式评分 · 非违约概率 · <a href="#/graph?id=' + encodeURIComponent(id) + '">查看关联图谱 →</a></span></div>' +
      '<div class="metric-row">' +
      '<div class="metric"><div class="l">OEI 出海意愿</div><div class="v">' + dec(row.oei, 1) + '</div></div>' +
      '<div class="metric"><div class="l">ODR 需求档</div><div class="v">' + dec(row.odr, 1) + '<small>' + esc(row.odr_level || '') + '</small></div></div>' +
      '<div class="metric"><div class="l">OCC 合规档</div><div class="v">' + dec(row.occ, 1) + '<small>' + esc(row.occ_tier || '') + '</small></div></div>' +
      '<div class="metric"><div class="l">战略分类</div><div class="v" style="font-size:13px">' + strat + '</div></div>' +
      '<div class="metric"><div class="l">境外收入占比</div><div class="v">' + (row.overseas_ratio == null ? '—' : pct(row.overseas_ratio, 1)) + '</div></div>' +
      '</div>';
    if (parts.length) html += '<div class="bars" style="margin-top:12px">' + bars + '</div>';
    html += '<div class="small muted" style="margin-top:8px">分项口径：行为信号 / 收入暴露 / 落地金额与国别 / 境外主体识别 / 知识产权国际化 / 规模与能力；评分规则见 <a href="#/enterprise">出海意愿视图</a> 与方法文档。</div></div>';
    return html;
  }
  function renderCompany(view, r) {
    var id = r.path;
    var comp = V4.snap.companies.filter(function (c) { return c.company_id === id; })[0] ||
      (V4.snap.shadows || []).filter(function (c) { return c.company_id === id; })[0];
    if (!comp) {
      view.innerHTML = '<div class="panel"><h2 style="margin-top:0">未找到主体</h2><p class="muted"><span class="num">' + esc(id) + '</span> 不在 v4 快照主体池中。</p><p><a href="#/companies">← 返回企业 360</a></p></div>';
      return;
    }
    var isShadow = !!comp.is_shadow || String(comp.company_id).indexOf('CN:NAME') === 0;
    var needs = V4.snap.needs.filter(function (n) { return n.company_id === id; }).sort(function (a, b) { return b.strength - a.strength; });
    var timeline = V4.snap.timeline.filter(function (t) { return t.company_id === id; }).sort(function (a, b) { return String(b.event_date || '').localeCompare(String(a.event_date || '')); });
    var maxStrength = comp.need_strength;
    if (maxStrength == null && needs.length) maxStrength = Math.max.apply(null, needs.map(function (n) { return n.strength || 0; }));

    var html = '<a class="back-link" href="#/companies">← 返回企业 360</a>';
    html += '<div class="panel"><div class="panel-head" style="margin-bottom:8px"><div><h2 style="margin:0 0 4px;font-size:20px">' + esc(comp.name || id) + '</h2>' +
      '<div class="chips">' + stageBadge(comp.stage, comp.stage_label) +
      (isShadow ? '<span class="tag shadow">影子主体 · 未并入 A 股主表</span>' : '') +
      (isShadow ? '' : bandBadge(comp.overseas_band)) +
      (comp.industry_l1 ? '<span class="chip">' + esc(comp.industry_l1) + (comp.industry_l2 && comp.industry_l2 !== comp.industry_l1 ? ' / ' + esc(comp.industry_l2) : '') + '</span>' : '') +
      (comp.province ? '<span class="chip">' + esc(comp.province) + '</span>' : '') +
      '</div><div class="mono-id" style="margin-top:6px">' + esc(comp.company_id) + (comp.secucode ? ' · ' + esc(comp.secucode) : '') + (comp.credit_code ? ' · 统一社会信用代码 ' + esc(comp.credit_code) : '') + '</div></div>' +
      '<div class="panel-sub">证据可点回：任意需求/事件后的 <span class="ev-link" style="cursor:default">evidence_id</span> 可打开证据行与血缘</div></div>';
    html += '<div class="metric-row">' +
      '<div class="metric"><div class="l">阶段分（规则引擎）</div><div class="v">' + dec(comp.stage_score, 0) + '<small>/ 分</small></div></div>' +
      '<div class="metric"><div class="l">信号数</div><div class="v">' + num(comp.signal_count) + '</div></div>' +
      '<div class="metric"><div class="l">境外投资事件</div><div class="v">' + num(comp.odi_count) + '</div></div>' +
      '<div class="metric"><div class="l">知识产权信号</div><div class="v">' + num(comp.patent_count) + '</div></div>' +
      '<div class="metric"><div class="l">覆盖国家 / 地区</div><div class="v" style="font-size:13px;font-family:var(--sans);word-break:break-all">' + esc(comp.countries || '—') + '</div></div>' +
      '<div class="metric"><div class="l">境外收入占比</div><div class="v">' + (comp.overseas_ratio == null ? '—' : pct(comp.overseas_ratio, 1)) + '</div></div>' +
      '<div class="metric"><div class="l">境外收入分档</div><div class="v" style="font-size:13px;font-family:var(--sans)">' + (isShadow ? '—' : esc(comp.overseas_band || '未披露')) + '</div></div>' +
      '<div class="metric"><div class="l">需求峰值</div><div class="v">' + dec(maxStrength, 0) + '<small>/ 100</small></div></div>' +
      '<div class="metric"><div class="l">公告 / ODI / IP</div><div class="v" style="font-size:13px">' + num(comp.announcements) + ' / ' + num(comp.odi_events) + ' / ' + num(comp.ip_signals) + '</div></div>' +
      '<div class="metric"><div class="l">十大股东记录</div><div class="v">' + num(comp.shareholders) + '</div></div>' +
      '</div></div>';

    var entCard = enterpriseCardHtml(id);
    if (entCard) html += entCard;

    html += '<div class="grid grid-2">';
    html += '<div class="panel"><div class="panel-head"><h3 class="panel-title">企业画像（company_360）</h3><span class="panel-sub">A 股口径 · 东财 F10 转引年报</span></div><table class="kv">' +
      kvRow('上市板块', esc([comp.board, comp.market].filter(Boolean).join(' · '))) +
      kvRow('行业', esc([comp.industry_l1, comp.industry_l2, comp.industry_l3].filter(Boolean).join(' / '))) +
      kvRow('省份 / 城市', esc([comp.province, comp.city].filter(Boolean).join(' · '))) +
      kvRow('注册资本（万元）', comp.reg_capital_wan == null ? '' : '<span class="num">' + num(comp.reg_capital_wan) + '</span>') +
      kvRow('成立日期', esc(comp.found_date || '')) +
      kvRow('上市日期', esc(comp.listing_date || '')) +
      kvRow('公司状态', esc(comp.company_status || '')) +
      kvRow('员工人数', comp.employees == null ? '' : '<span class="num">' + num(comp.employees) + '</span>') +
      kvRow('英文名称', esc(comp.name_en || '')) +
      kvRow('邮箱', comp.email ? '<a href="mailto:' + esc(comp.email) + '">' + esc(comp.email) + '</a>' : '') +
      kvRow('官网', comp.website ? '<span class="mono-id">' + esc(comp.website) + '</span>' : '') +
      kvRow('法人 / 董事长', esc([comp.legal_person, comp.chairman].filter(Boolean).join(' / '))) +
      kvRow('境外收入主要地区', esc(comp.overseas_regions || '')) +
      kvRow('统一事件 / 公告 / ODI / IP', '<span class="num">' + num(comp.signal_count) + ' / ' + num(comp.announcements) + ' / ' + num(comp.odi_events) + ' / ' + num(comp.ip_signals) + '</span>') +
      '</table><div id="extrasMaster"></div></div>';

    html += '<div class="panel"><div class="panel-head"><h3 class="panel-title">境外收入刻度与阶段驱动</h3><span class="panel-sub">钱从哪里挣：定期报告「分地区收入」</span></div>';
    if (isShadow) {
      html += '<p class="muted small">影子主体不在 A 股主表，无工商/分地区收入字段；需求评分与事件仍可追溯。</p>';
    } else {
      html += '<table class="kv">' +
        kvRow('境外收入占比', comp.overseas_ratio == null ? '' : '<b class="num">' + pct(comp.overseas_ratio, 2) + '</b> <span class="tag band">' + esc(comp.overseas_band || '—') + '</span>') +
        kvRow('境外主要地区', esc(comp.overseas_regions || '')) +
        kvRow('覆盖国家/地区', esc(comp.countries || '')) +
        '</table><div class="meter" style="margin:8px 0 4px"><i style="width:' + Math.max(0, Math.min(100, (Number(comp.overseas_ratio) || 0) * 100)) + '%"></i></div>';
      html += '<div id="overseasDetail"></div>';
    }
    html += '<div id="stageDrivers" style="margin-top:10px"></div>';
    html += '<div class="callout" style="margin-top:12px">阶段规则：境外收入占比（R0）+ 境外投资/融资公告（R1/R2）+ 中标合同（R3）+ 覆盖 ≥2 国（R4）+ 知识产权（R5）+ 信号密度 ≥5（R6）；≥60 S4 · ≥45 S3 · ≥20 S2 · &gt;0 S1 · 0 S0。规则见 <a href="#/boundary">口径与边界</a>。</div>';
    html += '</div></div>';

    html += '<div class="panel"><div class="panel-head"><h3 class="panel-title">需求矩阵（六条产品线）</h3><span class="panel-sub">共 ' + needs.length + ' 条 · 强度 0–100 启发式分 · 金额为规则估算</span></div>';
    if (!needs.length) html += '<p class="muted">该主体无需求评分（无公告/ODI 且境外收入占比为 0，不生成需求行）。</p>';
    else {
      html += '<div class="table-wrap"><table class="data"><thead><tr><th>产品线</th><th>需求强度</th><th>估算规模（USD）</th><th>依据（basis）</th><th>置信度</th><th>证据</th></tr></thead><tbody>';
      needs.forEach(function (n) {
        html += '<tr><td><b>' + esc(n.label || n.product_line) + '</b><div class="mono-id">' + esc(n.product_line) + '</div></td>' +
          '<td class="nowrap"><b class="num">' + dec(n.strength, 0) + '</b><div class="meter" style="width:96px"><i style="width:' + Math.max(0, Math.min(100, n.strength || 0)) + '%"></i></div></td>' +
          '<td class="nowrap"><span class="num">' + fmtUsd(n.est_low_usd) + ' – ' + fmtUsd(n.est_high_usd) + '</span><br>' + estimateTag(n.is_estimate) + '</td>' +
          '<td class="wrap">' + esc(n.basis || '—') + '</td><td>' + esc(n.confidence || '—') + '</td><td>' + evidenceLink(n.evidence_id) + '</td></tr>';
      });
      html += '</tbody></table></div>';
    }
    html += '</div>';

    html += '<div class="panel"><div class="panel-head"><h3 class="panel-title">出海事件时间线（outbound_timeline）</h3><span class="panel-sub">共 ' + timeline.length + ' 条统一事件 · 公告 / 境外投资 / 知识产权</span></div>';
    if (!timeline.length) html += '<p class="muted">暂无统一出海事件。</p>';
    else {
      html += '<div class="table-wrap"><table class="data"><thead><tr><th>日期</th><th>类型</th><th>事件标题</th><th>国别</th><th>阶段</th><th>金额（估算 USD）</th><th>证据 / 原文</th></tr></thead><tbody>';
      timeline.slice(0, 60).forEach(function (t) {
        var url = safeHref(t.source_url);
        html += '<tr><td class="num nowrap">' + esc(t.event_date || '—') + '</td>' +
          '<td><span class="tag plain">' + esc(t.event_type) + '</span> ' + esc(t.event_subtype || '') + '</td>' +
          '<td class="wrap">' + esc(t.title || '') + '</td>' +
          '<td>' + esc(t.host_country || '—') + '</td><td>' + esc(t.stage || '—') + '</td>' +
          '<td class="nowrap">' + (t.amount_usd_low != null || t.amount_usd_high != null ? '<span class="num">' + fmtUsd(t.amount_usd_low) + ' – ' + fmtUsd(t.amount_usd_high) + '</span> <span class="flag">估算</span>' : '—') + '</td>' +
          '<td>' + evidenceLink(t.evidence_id) + (url ? ' <a class="small" href="' + esc(url) + '" target="_blank" rel="noopener">原文 ↗</a>' : '') + '</td></tr>';
      });
      html += '</tbody></table></div>';
      if (timeline.length > 60) html += '<div class="small muted" style="margin-top:6px">仅展示最近 60 条，共 ' + num(timeline.length) + ' 条。</div>';
    }
    html += '</div>';
    html += '<div id="companyExtras"></div>';
    view.innerHTML = html;

    if (V4.api) loadCompanyExtras(id);
  }

  function loadCompanyExtras(id) {
    fetch('/api/v4/company/' + encodeURIComponent(id), { cache: 'no-store' }).then(function (r) { return r.ok ? r.json() : null; }).then(function (d) {
      if (!d) return;
      var m = d.master;
      if (m) {
        var rows = '';
        if (m.former_names) rows += kvRow('曾用名', esc(m.former_names));
        if (m.actual_controller) rows += kvRow('实际控制人', esc(m.actual_controller));
        if (m.president) rows += kvRow('总经理 / 总裁', esc(m.president));
        if (m.secretary) rows += kvRow('董事会秘书', esc(m.secretary));
        if (m.business_scope) rows += kvRow('经营范围', esc(m.business_scope));
        if (m.main_business) rows += kvRow('主营业务', esc(m.main_business));
        if (m.field_coverage != null) rows += kvRow('字段完备度', '<span class="num">' + dec(Number(m.field_coverage) * 100, 1) + '%</span>');
        if (m.evidence_id) rows += kvRow('工商证据', evidenceLink(m.evidence_id));
        if (rows) $('#extrasMaster').innerHTML = '<table class="kv" style="margin-top:10px">' + rows + '</table>';
      }
      if (d.overseas) {
        var o = d.overseas;
        $('#overseasDetail').innerHTML = '<table class="kv">' +
          kvRow('报告期', esc(o.period || '—')) +
          kvRow('境外收入（元）', o.overseas_income == null ? '' : '<span class="num">' + num(o.overseas_income) + '</span>') +
          kvRow('总收入（元）', o.total_income == null ? '' : '<span class="num">' + num(o.total_income) + '</span>') +
          kvRow('主要地区 / 地区数', esc((o.top_regions || '—') + ' · ' + (o.region_count == null ? '—' : o.region_count))) +
          kvRow('披露质量 (quality)', esc(o.quality || '—') + (o.quality === '仅单行披露' ? ' <span class="flag">整期仅一行地区披露，占比仅供参考</span>' : '')) +
          kvRow('证据', evidenceLink(o.evidence_id)) + '</table>';
      }
      if (d.stage_detail && d.stage_detail.drivers && d.stage_detail.drivers.length) {
        $('#stageDrivers').innerHTML = '<div class="small muted">阶段驱动因子（drivers）</div><div class="chips" style="margin-top:4px">' + d.stage_detail.drivers.map(function (x) { return '<span class="chip">' + esc(x) + '</span>'; }).join('') + '</div>' + (d.stage_detail.latest_event ? '<div class="small muted" style="margin-top:4px">最近事件日期：' + esc(d.stage_detail.latest_event) + '</div>' : '');
      }
      var extra = '';
      if (d.tags && d.tags.length) {
        extra += '<div class="panel"><div class="panel-head"><h3 class="panel-title">企业标签（company_tag）</h3><span class="panel-sub">只打有依据的标签</span></div><div class="chips">' +
          d.tags.map(function (t) { return '<span class="chip" title="' + esc(t.basis || '') + '">' + esc(t.tag) + (t.score != null ? ' · ' + dec(t.score, 0) : '') + ' ' + (t.evidence_id ? evidenceLink(t.evidence_id) : '') + '</span>'; }).join('') + '</div></div>';
      }
      if (d.shareholders && d.shareholders.length) {
        extra += '<div class="panel"><div class="panel-head"><h3 class="panel-title">前十大股东（master.company_shareholder）</h3><span class="panel-sub">最新报告期 ' + esc(d.shareholders[0].end_date || '') + '</span></div><div class="table-wrap"><table class="data compact"><thead><tr><th>#</th><th>股东名称</th><th>类型</th><th class="num">持股比例 %</th><th class="num">持股数</th><th>证据</th></tr></thead><tbody>' +
          d.shareholders.map(function (h) { return '<tr><td class="num">' + esc(h.rank) + '</td><td>' + esc(h.holder_name) + '</td><td>' + esc(h.holder_type || '—') + '</td><td class="num">' + dec(h.ratio, 2) + '</td><td class="num">' + num(h.hold_num) + '</td><td>' + evidenceLink(h.evidence_id) + '</td></tr>'; }).join('') + '</tbody></table></div></div>';
      }
      if (d.executives && d.executives.length) {
        extra += '<div class="panel"><div class="panel-head"><h3 class="panel-title">主要人员（company_executive）</h3><span class="panel-sub">用于触达与授信尽调</span></div><div class="chips">' +
          d.executives.map(function (x) { return '<span class="chip">' + esc(x.role) + ' · ' + esc(x.name) + '</span>'; }).join('') + '</div></div>';
      }
      if (d.region_revenue && d.region_revenue.length) {
        extra += '<div class="panel"><div class="panel-head"><h3 class="panel-title">分地区收入明细（master.company_region_revenue）</h3><span class="panel-sub">报告期 ' + esc(d.region_revenue[0].period || '') + ' · 展示收入最高的前 ' + d.region_revenue.length + ' 行</span></div><div class="table-wrap"><table class="data compact"><thead><tr><th>披露地区（原文）</th><th>归一代码</th><th>境内外</th><th class="num">收入（元）</th><th class="num">占比</th><th>证据</th></tr></thead><tbody>' +
          d.region_revenue.map(function (x) { return '<tr><td>' + esc(x.item_name) + '</td><td class="num">' + esc(x.region_code || '—') + '</td><td>' + (x.is_foreign === 1 ? '境外' : x.is_foreign === 0 ? '境内' : '无法判定') + '</td><td class="num">' + num(x.income) + '</td><td class="num">' + (x.ratio == null ? '—' : pct(x.ratio, 2)) + (x.ratio != null && x.ratio > 1 ? ' <span class="flag">占比&gt;1 仅提示</span>' : '') + '</td><td>' + evidenceLink(x.evidence_id) + '</td></tr>'; }).join('') + '</tbody></table></div></div>';
      }
      if (d.aliases && d.aliases.length) {
        extra += '<div class="panel"><div class="panel-head"><h3 class="panel-title">别名与曾用名</h3></div><div class="chips">' + d.aliases.map(function (a) { return '<span class="chip">' + esc(a.alias) + (a.alias_type ? ' · ' + esc(a.alias_type) : '') + '</span>'; }).join('') + '</div></div>';
      }
      $('#companyExtras').innerHTML = extra;
    }).catch(function () { /* offline: snapshot already rendered core sections */ });
  }

  // ------------------------------------------------------------ NEEDS / OPPORTUNITIES
  var needState = { line: 'settlement', min_strength: 0, industry: '', stage: '', band: '', q: '', include_shadow: false, sort: 'strength', page: 1, pageSize: 25 };
  function filterNeeds() {
    var st = needState, q = st.q.toLowerCase();
    return V4.snap.needs.filter(function (n) {
      if (!st.include_shadow && n.is_shadow) return false;
      if (st.line && n.product_line !== st.line) return false;
      if (Number(st.min_strength) > 0 && (n.strength || 0) < Number(st.min_strength)) return false;
      if (st.industry && n.industry_l1 !== st.industry && n.industry_l2 !== st.industry) return false;
      if (st.stage && n.stage !== st.stage) return false;
      if (st.band && (n.overseas_band || '') !== st.band) return false;
      if (q && ((n.name || '') + ' ' + n.company_id).toLowerCase().indexOf(q) < 0) return false;
      return true;
    });
  }
  function sortedNeeds(rows) {
    var s = needState.sort;
    if (s === 'est_high') return rows.slice().sort(function (a, b) { return ((b.est_high_usd || 0) - (a.est_high_usd || 0)) || (b.strength - a.strength); });
    return rows.slice().sort(sortNeedsStrength);
  }
  function heatmapHtml(hm) {
    if (!hm || !hm.industries || !hm.industries.length) return '';
    var lineNames = {};
    V4.snap.overview.product_lines.forEach(function (l) { lineNames[l.code] = l.name; });
    var cellMap = {};
    hm.cells.forEach(function (c) { cellMap[c.industry + '|' + c.line] = c; });
    var html = '<div class="table-wrap"><table class="heatmap"><thead><tr><th>行业（Top ' + hm.industries.length + '）</th>' + hm.lines.map(function (l) { return '<th>' + esc(lineNames[l] || l) + '</th>'; }).join('') + '</tr></thead><tbody>';
    hm.industries.forEach(function (ind) {
      html += '<tr><td class="ind">' + esc(ind) + '</td>';
      hm.lines.forEach(function (l) {
        var c = cellMap[ind + '|' + l] || { n: 0, avg_strength: null, ge60: 0 };
        var avg = c.avg_strength == null ? 0 : Number(c.avg_strength);
        var alpha = Math.max(0.04, Math.min(0.88, avg / 45));
        var color = alpha > 0.5 ? '#fff' : '#171a1f';
        html += '<td class="cell" style="background:rgba(29,78,137,' + alpha.toFixed(2) + ');color:' + color + '" title="' + esc(ind + ' · ' + (lineNames[l] || l)) + '：平均强度 ' + dec(avg, 1) + '，≥60 分 ' + c.ge60 + ' 家，样本 ' + c.n + '">' +
          '<b class="num">' + dec(c.avg_strength, 1) + '</b><small>≥60 分 ' + num(c.ge60) + ' 家 · n=' + num(c.n) + '</small></td>';
      });
      html += '</tr>';
    });
    html += '</tbody></table></div><div class="small muted" style="margin-top:6px">单元格为行业 × 产品线的平均需求强度（0–100 启发式分），底色越深强度越高；样本为有需求评分的主体。</div>';
    return html;
  }
  function updateNeedsSections() {
    var st = needState;
    var rows = sortedNeeds(filterNeeds());
    var ov = V4.snap.overview;

    // --- opportunity pool
    var opp = '';
    if (st.line) {
      var lm = ov.product_lines.filter(function (l) { return l.code === st.line; })[0] || {};
      var top = rows.slice(0, 12);
      opp = '<div class="panel-head" style="margin-bottom:4px"><h3 class="panel-title">机会池 · ' + esc(lm.name || st.line) + ' · Top ' + top.length + '</h3>' +
        '<span class="panel-sub">' + esc(lm.description || '') + '</span></div>' +
        '<div class="line-summary"><span>匹配 <b>' + num(rows.length) + '</b> 条</span><span>全量平均强度 <b>' + dec(lm.avg_strength, 1) + '</b></span><span>强度≥60 <b>' + num(lm.ge60) + '</b> 家</span><span>强度≥80 <b>' + num(lm.ge80) + '</b> 家</span><span>评分主体 <b>' + num(lm.n) + '</b></span></div>' +
        (top.length ? '<div class="opp-grid">' + top.map(function (it, i) { return needCard(it, i + 1); }).join('') + '</div>' : '<p class="muted">当前筛选条件下无匹配需求。</p>');
    } else {
      opp = '<div class="panel-head" style="margin-bottom:10px"><h3 class="panel-title">机会池 · 六条产品线概览</h3><span class="panel-sub">按产品线查看 Top 机会</span></div><div class="opp-grid">';
      ov.product_lines.forEach(function (l) {
        var items = rows.filter(function (n) { return n.product_line === l.code; }).slice(0, 3);
        opp += '<div class="opp-card"><div class="opp-head"><a class="link strong" href="#/needs?line=' + encodeURIComponent(l.code) + '">' + esc(l.name) + '</a>' +
          '<span class="tag plain">平均 ' + dec(l.avg_strength, 1) + ' · ≥60 分 ' + num(l.ge60) + ' 家</span></div>' +
          '<div class="small muted">' + esc(l.description || '') + '</div><div style="margin-top:8px">' +
          (items.length ? items.map(function (it, i) {
            return '<div class="small" style="display:flex;gap:6px;align-items:center;padding:3px 0;border-top:1px dashed var(--line)"><span class="num">#' + (i + 1) + '</span><b class="num">' + dec(it.strength, 0) + '</b>' +
              companyLink(it.company_id, it.name || it.company_id) + ' <span class="muted">' + fmtUsd(it.est_high_usd) + '</span> ' + (it.evidence_id ? evidenceLink(it.evidence_id, '证据') : '') + '</div>';
          }).join('') : '<span class="muted small">无匹配</span>') + '</div></div>';
      });
      opp += '</div>';
    }
    $('#oppSection').innerHTML = opp;

    // --- table
    var pages = Math.max(1, Math.ceil(rows.length / st.pageSize));
    if (st.page > pages) st.page = pages;
    if (st.page < 1) st.page = 1;
    var slice = rows.slice((st.page - 1) * st.pageSize, st.page * st.pageSize);
    $('#needCount').innerHTML = '需求评分 <b class="num">' + num(rows.length) + '</b> 条匹配（全库 ' + num(V4.snap.needs.length) + ' 条）· ' + (st.include_shadow ? '含影子主体（已标注）' : 'A 股口径（已排除影子主体）') + ' · 第 ' + st.page + ' / ' + pages + ' 页';
    var th = '<table class="data"><thead><tr><th>#</th><th>企业</th><th>产品线</th><th>需求强度</th><th>估算规模（USD）</th><th>依据（basis）</th><th>置信度</th><th>证据</th></tr></thead><tbody>';
    var lineLabel = {};
    ov.product_lines.forEach(function (l) { lineLabel[l.code] = l.name; });
    if (!slice.length) th += '<tr><td colspan="8" class="muted">无匹配需求评分，请调整筛选条件。</td></tr>';
    slice.forEach(function (n, i) {
      th += '<tr><td class="num">' + ((st.page - 1) * st.pageSize + i + 1) + '</td>' +
        '<td>' + companyLink(n.company_id, n.name || n.company_id) + (n.is_shadow ? ' <span class="tag shadow">影子</span>' : '') +
        '<div class="small muted">' + esc(n.industry_l1 || '—') + ' · ' + esc(n.stage || '—') + ' · 境外 ' + esc(n.overseas_band || '未披露') + '</div></td>' +
        '<td>' + esc(n.label || lineLabel[n.product_line] || n.product_line) + '</td>' +
        '<td class="nowrap"><b class="num">' + dec(n.strength, 0) + '</b><div class="meter" style="width:84px"><i style="width:' + Math.max(0, Math.min(100, n.strength || 0)) + '%"></i></div></td>' +
        '<td class="nowrap"><span class="num">' + fmtUsd(n.est_low_usd) + ' – ' + fmtUsd(n.est_high_usd) + '</span><br>' + estimateTag(n.is_estimate) + '</td>' +
        '<td class="wrap">' + esc(n.basis || '—') + '</td><td>' + esc(n.confidence || '—') + '</td><td>' + evidenceLink(n.evidence_id) + '</td></tr>';
    });
    th += '</tbody></table>';
    $('#needTableWrap').innerHTML = th;
    $('#needPager').innerHTML = '<button class="btn" data-page="' + (st.page - 1) + '" ' + (st.page <= 1 ? 'disabled' : '') + '>← 上一页</button><span class="num">' + st.page + ' / ' + pages + '</span><button class="btn" data-page="' + (st.page + 1) + '" ' + (st.page >= pages ? 'disabled' : '') + '>下一页 →</button>';
  }
  function renderNeeds(view, r) {
    if (r.query.line != null) { needState.line = r.query.line; needState.page = 1; }
    var ov = V4.snap.overview;
    buildCompanyOptions();
    var lineTabs = '<button type="button" class="tab' + (needState.line === '' ? ' active' : '') + '" data-line="">全部产品线</button>' +
      ov.product_lines.map(function (l) {
        return '<button type="button" class="tab' + (needState.line === l.code ? ' active' : '') + '" data-line="' + esc(l.code) + '">' + esc(l.name) + '<small>' + num(l.ge60) + '</small></button>';
      }).join('');
    var minOpts = [[0, '全部强度'], [30, '强度 ≥ 30'], [50, '强度 ≥ 50'], [60, '强度 ≥ 60'], [80, '强度 ≥ 80'], [90, '强度 ≥ 90']];
    var stageOpts = [['', '全部阶段']].concat(ov.stage_funnel.items.map(function (x) { return [x.stage, x.stage + ' · ' + x.label]; }));
    var indOpts = [['', '全部行业']].concat(_compOpts.industries.map(function (x) { return [x[0], x[0]]; }));
    var bandOpts = [['', '全部分档']].concat(ov.band_distribution.items.filter(function (b) { return b.key !== 'undisclosed'; }).map(function (b) { return [b.band, b.label]; }));
    var sortOpts = [['strength', '按需求强度排序'], ['est_high', '按估算上限排序']];
    var html = '<div class="panel"><div class="panel-head"><h3 class="panel-title">需求矩阵 / 机会池</h3><span class="panel-sub">六条产品线 × 行业 / 阶段 / 地区过滤 · 估算金额一律标注 is_estimate=1</span></div>' +
      '<div class="tabs" id="needTabs">' + lineTabs + '</div>' +
      '<div class="filterbar">' +
      '<select id="nMin">' + selOpts(minOpts, needState.min_strength) + '</select>' +
      '<select id="nIndustry">' + selOpts(indOpts, needState.industry) + '</select>' +
      '<select id="nStage">' + selOpts(stageOpts, needState.stage) + '</select>' +
      '<select id="nBand">' + selOpts(bandOpts, needState.band) + '</select>' +
      '<select id="nSort">' + selOpts(sortOpts, needState.sort) + '</select>' +
      '<input type="search" id="nQ" placeholder="搜索企业名称 / company_id…" value="' + esc(needState.q) + '">' +
      '<label class="check"><input type="checkbox" id="nShadow"' + (needState.include_shadow ? ' checked' : '') + '> 含影子主体</label>' +
      '</div>' +
      '<div id="oppSection"></div></div>' +
      '<div class="panel"><div class="panel-head"><h3 class="panel-title">需求评分明细</h3><span class="panel-sub">strength 为 0–100 启发式分，不是违约概率；est_low_usd / est_high_usd 为规则估算</span></div>' +
      '<div class="result-line"><span id="needCount"></span></div><div class="table-wrap" id="needTableWrap"></div><div class="pager" id="needPager"></div></div>' +
      '<div class="panel"><div class="panel-head"><h3 class="panel-title">行业 × 产品线 平均需求强度热力</h3><span class="panel-sub">Top ' + (ov.need_heatmap.industries || []).length + ' 行业 · 六条产品线</span></div>' + heatmapHtml(ov.need_heatmap) + '</div>';
    view.innerHTML = html;
    updateNeedsSections();

    $('#needTabs').addEventListener('click', function (e) {
      var b = e.target.closest('[data-line]');
      if (!b) return;
      needState.line = b.dataset.line; needState.page = 1;
      $$('#needTabs .tab').forEach(function (t) { t.classList.toggle('active', t.dataset.line === needState.line); });
      updateNeedsSections();
    });
    $('#nMin').addEventListener('change', function (e) { needState.min_strength = Number(e.target.value) || 0; needState.page = 1; updateNeedsSections(); });
    $('#nIndustry').addEventListener('change', function (e) { needState.industry = e.target.value; needState.page = 1; updateNeedsSections(); });
    $('#nStage').addEventListener('change', function (e) { needState.stage = e.target.value; needState.page = 1; updateNeedsSections(); });
    $('#nBand').addEventListener('change', function (e) { needState.band = e.target.value; needState.page = 1; updateNeedsSections(); });
    $('#nSort').addEventListener('change', function (e) { needState.sort = e.target.value; needState.page = 1; updateNeedsSections(); });
    $('#nQ').addEventListener('input', debounce(function (e) { needState.q = e.target.value.trim(); needState.page = 1; updateNeedsSections(); }, 140));
    $('#nShadow').addEventListener('change', function (e) { needState.include_shadow = e.target.checked; needState.page = 1; updateNeedsSections(); });
    $('#needPager').addEventListener('click', function (e) {
      var b = e.target.closest('[data-page]');
      if (b && !b.disabled) { needState.page = Number(b.dataset.page); updateNeedsSections(); }
    });
  }

  // ------------------------------------------------------------ DISTRIBUTION
  function hbarList(items, labelKey, valueKey, subFn) {
    var max = Math.max.apply(null, items.map(function (x) { return x[valueKey] || 0; }).concat([1]));
    return '<div class="hbar-list">' + items.map(function (x) {
      var v = x[valueKey] || 0;
      return '<div class="hbar"><span class="name" title="' + esc(x[labelKey] || '') + '">' + esc(x[labelKey] || '未披露') + '</span>' +
        '<div class="track"><div class="fill" style="width:' + Math.max(1.5, v / max * 100).toFixed(1) + '%"></div></div>' +
        '<span class="val" title="' + esc(subFn ? subFn(x) : '') + '">' + num(v) + '</span></div>';
    }).join('') + '</div>';
  }
  function donutSvg(items, colors) {
    var total = items.reduce(function (s, x) { return s + x.n; }, 0) || 1;
    var R = 52, C = 2 * Math.PI * R, acc = 0;
    var segs = items.map(function (x, i) {
      var frac = x.n / total;
      if (frac <= 0) return '';
      var dash = (frac * C).toFixed(2) + ' ' + (C - frac * C).toFixed(2);
      var off = (-acc * C).toFixed(2);
      acc += frac;
      return '<circle cx="70" cy="70" r="' + R + '" fill="none" stroke="' + colors[i % colors.length] + '" stroke-width="20" stroke-dasharray="' + dash + '" stroke-dashoffset="' + off + '" transform="rotate(-90 70 70)"/>';
    }).join('');
    return '<svg class="donut" viewBox="0 0 140 140" role="img" aria-label="境外收入分档占比">' + segs +
      '<circle cx="70" cy="70" r="36" fill="#fff"/><text x="70" y="66" text-anchor="middle" class="donut-total">' + num(total) + '</text><text x="70" y="82" text-anchor="middle" class="donut-sub">A 股主体</text></svg>';
  }
  function monthlyChartHtml(items) {
    if (!items || !items.length) return emptyText('无时间分布数据');
    var W = 720, H = 190, padL = 36, padR = 12, padT = 14, padB = 26;
    var max = Math.max.apply(null, items.map(function (x) { return x.n; }).concat([1]));
    var n = items.length;
    function X(i) { return padL + (n <= 1 ? 0 : i * (W - padL - padR) / (n - 1)); }
    function Y(v) { return padT + (H - padT - padB) * (1 - v / max); }
    var pts = items.map(function (it, i) { return X(i).toFixed(1) + ',' + Y(it.n).toFixed(1); });
    var area = 'M' + padL + ',' + (H - padB) + ' L' + pts.join(' L') + ' L' + X(n - 1).toFixed(1) + ',' + (H - padB) + ' Z';
    var line = 'M' + pts.join(' L');
    var grid = '';
    for (var g = 0; g <= 2; g++) {
      var val = Math.round(max * g / 2), y = Y(val).toFixed(1);
      grid += '<line class="gl" x1="' + padL + '" y1="' + y + '" x2="' + (W - padR) + '" y2="' + y + '"/><text class="axis" x="' + (padL - 6) + '" y="' + (Number(y) + 3) + '" text-anchor="end">' + num(val) + '</text>';
    }
    var step = Math.max(1, Math.ceil(n / 7));
    var xl = '';
    items.forEach(function (it, i) {
      if (i % step === 0 || i === n - 1) xl += '<text class="axis" x="' + X(i).toFixed(1) + '" y="' + (H - 8) + '" text-anchor="middle">' + esc(it.ym) + '</text>';
    });
    var dots = items.map(function (it, i) { return '<circle class="pt" cx="' + X(i).toFixed(1) + '" cy="' + Y(it.n).toFixed(1) + '" r="2.4"><title>' + esc(it.ym + '：' + it.n + ' 条') + '</title></circle>'; }).join('');
    return '<svg class="chart" viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="统一事件月度分布">' + grid +
      '<path class="area" d="' + area + '"/><path class="poly" d="' + line + '"/>' + dots + xl + '</svg>';
  }
  function renderDistribution(view) {
    var ov = V4.snap.overview;
    var colors = ['#0e7c66', '#3d8f9e', '#86a4c4', '#c9c6bb', '#e6e3da'];
    var band = ov.band_distribution;
    var bandLegend = '<div class="legend">' + band.items.map(function (x, i) {
      return '<div class="legend-item"><span class="legend-swatch" style="background:' + colors[i % colors.length] + '"></span><span>' + esc(x.label) + '</span><span class="v">' + num(x.n) + '<span>' + pct(x.share, 1) + '</span></span></div>';
    }).join('') + '</div>';
    var html = '<div class="grid grid-2">';
    html += '<div class="panel"><div class="panel-head"><h3 class="panel-title">阶段漏斗（A 股口径 company_360）</h3><span class="panel-sub">共 ' + num(ov.stage_funnel.total) + ' 家 · S0 未观测 → S4 深耕</span></div>' + stageBarsHtml(ov.stage_funnel) +
      '<div class="table-wrap" style="margin-top:12px"><table class="data compact"><thead><tr><th>口径</th><th>总行数</th>' + ov.stage_funnel_all.items.map(function (x) { return '<th class="num">' + esc(x.stage) + ' ' + esc(x.label) + '</th>'; }).join('') + '</tr></thead><tbody>' +
      '<tr><td>' + esc(ov.stage_funnel.scope) + '</td><td class="num">' + num(ov.stage_funnel.total) + '</td>' + ov.stage_funnel.items.map(function (x) { return '<td class="num">' + num(x.n) + '</td>'; }).join('') + '</tr>' +
      '<tr><td>' + esc(ov.stage_funnel_all.scope) + '</td><td class="num">' + num(ov.stage_funnel_all.total) + '</td>' + ov.stage_funnel_all.items.map(function (x) { return '<td class="num">' + num(x.n) + (x.shadow ? '<div class="small muted">含影子 ' + num(x.shadow) + '</div>' : '') + '</td>'; }).join('') + '</tr>' +
      '</tbody></table></div></div>';
    html += '<div class="panel"><div class="panel-head"><h3 class="panel-title">境外收入分档（境外收入刻度）</h3><span class="panel-sub">' + esc(band.scope) + '</span></div>' +
      '<div class="donut-wrap">' + donutSvg(band.items, colors) + bandLegend + '</div>' +
      '<div class="small muted" style="margin-top:10px">收入质量：' + (ov.overseas_quality || []).map(function (q) { return esc(q.quality) + ' ' + num(q.n) + ' 家'; }).join(' · ') + '。“仅单行披露”占比仅供参考，不进深度榜单。</div></div>';
    html += '</div>';

    html += '<div class="grid grid-2">';
    html += '<div class="panel"><div class="panel-head"><h3 class="panel-title">行业分布 Top ' + ov.industry_top.length + '（A 股主体数）</h3><span class="panel-sub">hover 查看 S3–S4 与深度出海家数</span></div>' +
      hbarList(ov.industry_top, 'industry_l1', 'n', function (x) { return 'S3–S4 ' + x.advanced + ' 家 · 深度>20% ' + x.deep + ' 家 · 有境外收入 ' + x.overseas + ' 家'; }) + '</div>';
    html += '<div class="panel"><div class="panel-head"><h3 class="panel-title">省级地区分布 Top ' + ov.province_top.length + '</h3><span class="panel-sub">company_360.province</span></div>' +
      hbarList(ov.province_top, 'province', 'n', function (x) { return 'S3–S4 ' + x.advanced + ' 家'; }) + '</div>';
    html += '</div>';

    html += '<div class="grid grid-2">';
    html += '<div class="panel"><div class="panel-head"><h3 class="panel-title">国别敞口 Top ' + ov.country_pivot_top.length + '（境外投资事件）</h3><span class="panel-sub">country_pivot · 仅公告标题可落国别的部分，作“下限”用</span></div>' +
      hbarList(ov.country_pivot_top, 'host_country', 'events', function (x) { return '涉及 ' + x.companies + ' 家主体'; }) + '</div>';
    html += '<div class="panel"><div class="panel-head"><h3 class="panel-title">事件类型构成</h3><span class="panel-sub">outbound_timeline · ' + num(V4.snap.overview.kpis.filter(function (k) { return k.key === 'signal_events'; })[0].value) + ' 条统一事件</span></div>' +
      '<div class="table-wrap"><table class="data compact"><thead><tr><th>event_type</th><th>event_subtype</th><th class="num">事件数</th></tr></thead><tbody>' +
      ov.signal_mix.map(function (x) { return '<tr><td>' + esc(x.event_type) + '</td><td>' + esc(x.event_subtype || '—') + '</td><td class="num">' + num(x.n) + '</td></tr>'; }).join('') + '</tbody></table></div></div>';
    html += '</div>';

    html += '<div class="panel"><div class="panel-head"><h3 class="panel-title">统一出海事件月度分布</h3><span class="panel-sub">outbound_timeline.event_date · 按年月</span></div>' + monthlyChartHtml(ov.timeline_monthly) + '</div>';
    view.innerHTML = html;
  }

  // ------------------------------------------------------------ AUDIT
  var auditState = { evidence: '' };
  function renderAudit(view) {
    var s = V4.snap, au = s.audit, m = s.meta || {};
    var vs = m.verify_summary || {}, chain = au.chain || {};
    var html = '<div class="panel"><div class="panel-head"><h3 class="panel-title">证据链与一致性校验</h3><span class="panel-sub">来源：数据存储模块/database/verify.json · build_manifest.json</span></div>' +
      '<div class="chips" style="margin-bottom:10px">' +
      '<span class="tag ' + (vs.ok ? 'ok' : 'bad') + '">verify.ok = ' + (vs.ok ? 'true' : 'false') + '</span>' +
      '<span class="tag ' + (vs.chain_ok ? 'ok' : 'bad') + '">chain_ok = ' + (vs.chain_ok ? 'true' : 'false') + '</span>' +
      '<span class="tag plain">检查项 ' + num(vs.checks_total) + ' 项 · 失败 ' + num(vs.checks_failed) + ' 项</span>' +
      '<span class="tag plain">逐条哈希证据 ' + num(vs.evidence_checked) + ' 条</span>' +
      '<span class="tag plain">数据集 ' + num(vs.datasets_checked) + ' 个</span>' +
      '<span class="tag plain">审计事件 ' + num(vs.events_checked) + ' 个</span></div>' +
      field('chain.last_hash', '<span class="num break">' + esc(chain.last_hash || '—') + '</span>') +
      field('build_manifest.run_id', '<span class="num">' + esc((au.manifest || {}).run_id || '—') + '</span>') +
      field('warehouse 文件摘要', '<span class="num break">' + esc(((au.manifest || {}).digests || {}).warehouse || '—') + '</span>') +
      '</div>';

    html += '<div class="panel"><div class="panel-head"><h3 class="panel-title">血缘追溯：一条结论如何回到原文</h3><span class="panel-sub">need_matrix → evidence → dataset → audit_events → chain_hash</span></div>' +
      '<div class="filterbar"><select id="lineageSelect" style="max-width:520px"></select><input type="text" id="lineageInput" placeholder="或输入 evidence_id（EV_…）" style="min-width:240px"><button type="button" class="btn primary" id="lineageGo">追溯</button></div>' +
      '<div id="lineageResult"></div></div>';

    html += '<div class="panel"><div class="panel-head"><h3 class="panel-title">数据集登记（' + num(au.events ? s.datasets.total : s.datasets.total) + ' 个）</h3><span class="panel-sub">evidence.dataset · rows / sha256 / evidence_digest / audit_event_id</span></div>' +
      '<div class="table-wrap"><table class="data"><thead><tr><th>dataset_id</th><th>名称</th><th>kind</th><th class="num">rows</th><th class="num">证据行</th><th>一致</th><th>confidence</th><th>接入方式</th><th>sha256（原始摘要）</th><th>evidence_digest</th><th>audit_event_id</th><th>notes</th></tr></thead><tbody>' +
      s.datasets.items.map(function (d) {
        return '<tr><td class="num">' + esc(d.dataset_id) + '</td><td class="wrap">' + esc(d.name) + '</td><td>' + esc(d.kind || '') + '</td>' +
          '<td class="num">' + num(d.rows) + '</td><td class="num">' + num(d.evidence_rows) + '</td>' +
          '<td>' + (d.rows_match ? '<span class="tag ok">✓</span>' : '<span class="tag bad">✗</span>') + '</td>' +
          '<td class="small">' + esc(d.confidence || '—') + '</td><td>' + esc(d.integration_mode || '—') + '</td>' +
          '<td class="num" title="' + esc(d.sha256 || '') + '">' + esc(d.sha256 ? d.sha256.slice(0, 12) + '…' : '—') + '</td>' +
          '<td class="num" title="' + esc(d.evidence_digest || '') + '">' + esc(d.evidence_digest ? d.evidence_digest.slice(0, 12) + '…' : '—') + '</td>' +
          '<td>' + evidenceLink(d.audit_event_id, '查看事件') + '</td>' +
          '<td class="wrap small">' + esc(d.notes || '') + '</td></tr>';
      }).join('') + '</tbody></table></div>' +
      '<div class="small muted" style="margin-top:6px">数据集 rows 合计 ' + num(s.datasets.total_rows) + ' 行，证据行合计 ' + num(s.datasets.total_evidence_rows) + ' 行；所有数据集 rows 与证据行数一致（ds_legacy_chain 为旧审计链留档，rows=0）。点击 audit_event_id 可查看哈希链事件。</div></div>';

    html += '<div class="grid grid-2">';
    html += '<div class="panel"><div class="panel-head"><h3 class="panel-title">build_manifest ↔ 实时 COUNT(*) 勾稽</h3><span class="panel-sub">' + num(au.reconciliation.filter(function (r) { return r.match; }).length) + ' / ' + num(au.reconciliation.length) + ' 项一致</span></div>' +
      '<div class="table-wrap"><table class="data compact"><thead><tr><th>指标</th><th class="num">manifest / verify</th><th class="num">实时 COUNT(*)</th><th>一致</th></tr></thead><tbody>' +
      au.reconciliation.map(function (r) {
        return '<tr><td title="' + esc(r.sql) + '">' + esc(r.label) + '</td><td class="num">' + (r.manifest == null ? '—' : num(r.manifest)) + '</td><td class="num">' + num(r.live) + '</td><td>' + (r.match ? '<span class="tag ok">✓</span>' : '<span class="tag bad">✗</span>') + '</td></tr>';
      }).join('') + '</tbody></table></div></div>';
    html += '<div class="panel"><div class="panel-head"><h3 class="panel-title">verify.json 一致性检查（' + num(au.checks_total) + ' 项）</h3><span class="panel-sub">违规数全 0 为通过</span></div>' +
      '<div class="scroll-y"><table class="data compact"><thead><tr><th>库</th><th>检查项</th><th class="num">违规</th><th>结果</th></tr></thead><tbody>' +
      (au.checks || []).map(function (c) {
        return '<tr><td>' + esc(c.db) + '</td><td>' + esc(c.check) + '</td><td class="num">' + num(c.violations) + '</td><td>' + (c.ok ? '<span class="tag ok">通过</span>' : '<span class="tag bad">失败</span>') + '</td></tr>';
      }).join('') + '</tbody></table></div></div></div>';

    html += '<div class="grid grid-2">';
    html += '<div class="panel"><div class="panel-head"><h3 class="panel-title">审计链事件（' + num(au.events_total) + ' 个）</h3><span class="panel-sub">evidence.audit_events · 按 seq 倒序</span></div>' +
      '<div class="scroll-y"><table class="data compact"><thead><tr><th class="num">seq</th><th>event_id</th><th>action</th><th>object_id</th><th>occurred_at</th><th>chain_hash</th></tr></thead><tbody>' +
      au.events.map(function (e) {
        return '<tr><td class="num">' + esc(e.seq) + '</td><td class="num">' + esc(e.event_id) + '</td><td>' + esc(e.action) + '</td><td>' + esc(e.object_id || '') + '</td><td class="num small">' + esc(e.occurred_at || '') + '</td><td class="num" title="' + esc(e.chain_hash || '') + '">' + esc((e.chain_hash || '').slice(0, 12)) + '…</td></tr>';
      }).join('') + '</tbody></table></div></div>';
    html += '<div class="panel"><div class="panel-head"><h3 class="panel-title">最近统一事件（outbound_timeline）</h3><span class="panel-sub">最新 15 条 · 每条带 evidence_id</span></div>' +
      '<div class="table-wrap"><table class="data compact"><thead><tr><th>日期</th><th>主体</th><th>类型</th><th>事件</th><th>证据</th></tr></thead><tbody>' +
      (s.timeline || []).slice(0, 15).map(function (t) {
        return '<tr><td class="num nowrap">' + esc(t.event_date || '') + '</td><td>' + companyLink(t.company_id, t.company_name || t.company_id) + '</td><td>' + esc(t.event_type) + '/' + esc(t.event_subtype || '') + '</td><td class="wrap">' + esc(t.title || '') + '</td><td>' + evidenceLink(t.evidence_id) + '</td></tr>';
      }).join('') + '</tbody></table></div></div></div>';

    view.innerHTML = html;

    // lineage explorer
    var seen = {}, opts = [];
    V4.snap.needs.slice().sort(sortNeedsStrength).forEach(function (n) {
      if (n.evidence_id && !seen[n.evidence_id] && opts.length < 80) {
        seen[n.evidence_id] = 1;
        opts.push({ eid: n.evidence_id, label: (n.name || n.company_id) + ' · ' + (n.label || n.product_line) + ' · ' + dec(n.strength, 0) + ' 分 → ' + n.evidence_id });
      }
    });
    var sel = $('#lineageSelect');
    sel.innerHTML = opts.map(function (o) { return '<option value="' + esc(o.eid) + '">' + esc(o.label) + '</option>'; }).join('');
    auditState.evidence = opts.length ? opts[0].eid : '';
    if (auditState.evidence) sel.value = auditState.evidence;
    renderLineage(auditState.evidence);
    sel.addEventListener('change', function (e) { auditState.evidence = e.target.value; renderLineage(auditState.evidence); });
    $('#lineageGo').addEventListener('click', function () {
      var v = $('#lineageInput').value.trim();
      if (v) { auditState.evidence = v; renderLineage(v); }
    });
  }
  function renderLineage(eid) {
    var box = $('#lineageResult');
    if (!box) return;
    if (!eid) { box.innerHTML = emptyText('暂无可用证据'); return; }
    var ev = V4.snap.evidence[eid];
    if (!ev && V4.api) {
      fetch('/api/v4/evidence/' + encodeURIComponent(eid), { cache: 'no-store' }).then(function (r) { return r.ok ? r.json() : null; }).then(function (d) {
        if (d) renderLineageFromApi(d); else box.innerHTML = '<div class="callout warn">未找到 evidence_id：' + esc(eid) + '</div>';
      }).catch(function () { box.innerHTML = '<div class="callout warn">查询失败：' + esc(eid) + '</div>'; });
      return;
    }
    if (!ev) {
      box.innerHTML = '<div class="callout warn">快照证据切片中未找到 <span class="num">' + esc(eid) + '</span>。快照覆盖全部结论/事件引用的证据；任意外部 evidence_id 请通过 serve 的 /api/v4/evidence/&lt;id&gt; 查询。</div>';
      return;
    }
    var ds = (V4.snap.datasets.items || []).filter(function (d) { return d.dataset_id === ev.dataset_id; })[0] || null;
    var ae = ds ? (V4.snap.audit.events || []).filter(function (e) { return e.event_id === ds.audit_event_id; })[0] || null : null;
    var needs = V4.snap.needs.filter(function (n) { return n.evidence_id === eid; }).sort(sortNeedsStrength).slice(0, 4);
    var chain = (V4.snap.audit && V4.snap.audit.chain) || {};
    var html = '<div class="lineage">';
    html += '<div class="lineage-step"><div class="step-k">STEP 1<b>结论 / 推断</b></div><div>' +
      (needs.length ? needs.map(function (n) {
        return '<div class="small">' + companyLink(n.company_id, n.name || n.company_id) + ' · <b>' + esc(n.label || n.product_line) + '</b> · 强度 <b class="num">' + dec(n.strength, 0) + '</b> ' + estimateTag(n.is_estimate) + '<br><span class="muted">依据：' + esc(n.basis || '—') + '</span> <span class="mono-id">' + esc(n.company_id) + ' / need_matrix.' + esc(n.product_line) + ' / need_score</span></div>';
      }).join('') : '<span class="muted">该证据未被需求评分直接引用（可能为工商/股东/标签或事件证据）。</span>') + '</div></div>';
    html += '<div class="lineage-arrow">↓ 证据编号 evidence_id</div>';
    html += '<div class="lineage-step"><div class="step-k">STEP 2<b>证据行 evidence</b></div><div>' +
      '<div class="small"><span class="num">' + esc(ev.evidence_id) + '</span> · dataset <span class="num">' + esc(ev.dataset_id || '—') + '</span> · 抓取 ' + esc(ev.captured_at || '—') + '</div>' +
      '<div class="small" style="margin-top:4px">' + (safeHref(ev.url) ? '<a href="' + esc(ev.url) + '" target="_blank" rel="noopener">' + esc(ev.url) + '</a>' : esc(ev.url || '无 URL')) + '</div>' +
      '<blockquote>' + esc(ev.excerpt || '无摘录') + (ev.excerpt_truncated ? '…（快照片段截断）' : '') + '</blockquote>' +
      '<div class="mono-id">content_sha256: ' + esc(ev.content_sha256 || '—') + '</div>' +
      '<div style="margin-top:6px">' + evidenceLink(eid, '在证据面板中打开完整证据 →') + '</div></div></div>';
    html += '<div class="lineage-arrow">↓ dataset_id</div>';
    html += '<div class="lineage-step"><div class="step-k">STEP 3<b>数据集 dataset</b></div><div>' +
      (ds ? '<div class="small"><b>' + esc(ds.name) + '</b> · ' + esc(ds.dataset_id) + ' · ' + num(ds.rows) + ' 行 · 置信度 ' + esc(ds.confidence || '—') + '</div>' +
        '<div class="mono-id">sha256: ' + esc(ds.sha256 || '—') + '</div><div class="mono-id">evidence_digest: ' + esc(ds.evidence_digest || '—') + '</div>' +
        '<div class="small" style="margin-top:4px">audit_event_id: <span class="num">' + esc(ds.audit_event_id || '—') + '</span></div>' : emptyText('未找到数据集登记')) + '</div></div>';
    html += '<div class="lineage-arrow">↓ audit_event_id</div>';
    html += '<div class="lineage-step"><div class="step-k">STEP 4<b>审计事件 audit_events</b></div><div>' +
      (ae ? '<div class="small">seq ' + esc(ae.seq) + ' · ' + esc(ae.action) + ' · ' + esc(ae.object_type || '') + ':' + esc(ae.object_id || '') + ' · ' + esc(ae.occurred_at || '') + '</div>' +
        '<div class="mono-id">prev_hash: ' + esc(ae.prev_hash || '—') + '</div><div class="mono-id">payload_hash: ' + esc(ae.payload_hash || '—') + '</div><div class="mono-id">chain_hash: ' + esc(ae.chain_hash || '—') + '</div>' : emptyText('未找到审计事件')) + '</div></div>';
    html += '<div class="lineage-arrow">↓ 逐条哈希复算</div>';
    html += '<div class="lineage-step"><div class="step-k">STEP 5<b>verify 链校验</b></div><div><span class="tag ' + (chain.ok ? 'ok' : 'bad') + '">chain_ok = ' + (chain.ok ? 'true' : 'false') + '</span> ' +
      '<span class="small muted">逐条哈希证据 ' + num(chain.evidence_checked) + ' 条 · 数据集 ' + num(chain.datasets_checked) + ' 个 · 事件 ' + num(chain.events_checked) + ' 个</span>' +
      '<div class="mono-id">last_hash: ' + esc(chain.last_hash || '—') + '</div></div></div>';
    html += '</div>';
    box.innerHTML = html;
  }
  function renderLineageFromApi(d) {
    var box = $('#lineageResult');
    var ev = d.evidence, ds = d.dataset, ae = d.audit_event, refs = d.references || {};
    var html = '<div class="lineage">' +
      '<div class="lineage-step"><div class="step-k">STEP 1<b>结论 / 推断</b></div><div>' +
      ((refs.needs || []).length ? refs.needs.slice(0, 4).map(function (n) {
        return '<div class="small">' + companyLink(n.company_id, n.name || n.company_id) + ' · <b>' + esc(n.label || n.product_line) + '</b> · 强度 <b class="num">' + dec(n.strength, 0) + '</b> ' + estimateTag(n.is_estimate) + '<br><span class="muted">依据：' + esc(n.basis || '—') + '</span></div>';
      }).join('') : '<span class="muted">无直接引用该证据的需求评分。</span>') + '</div></div>' +
      '<div class="lineage-arrow">↓ evidence_id</div>' +
      '<div class="lineage-step"><div class="step-k">STEP 2<b>证据行 evidence</b></div><div><div class="small"><span class="num">' + esc(ev.evidence_id) + '</span> · ' + esc(ev.dataset_id) + ' · ' + esc(ev.captured_at || '') + '</div>' +
      '<blockquote>' + esc(ev.excerpt || '') + '</blockquote><div class="mono-id">content_sha256: ' + esc(ev.content_sha256 || '') + '</div></div></div>' +
      '<div class="lineage-arrow">↓ dataset_id</div>' +
      '<div class="lineage-step"><div class="step-k">STEP 3<b>数据集 dataset</b></div><div>' + (ds ? '<div class="small">' + esc(ds.name) + ' · ' + num(ds.rows) + ' 行 · ' + esc(ds.confidence || '') + '</div><div class="mono-id">sha256: ' + esc(ds.sha256 || '') + '</div>' : '—') + '</div></div>' +
      '<div class="lineage-arrow">↓ audit_event_id</div>' +
      '<div class="lineage-step"><div class="step-k">STEP 4<b>审计事件 audit_events</b></div><div>' + (ae ? '<div class="small">' + esc(ae.event_id) + ' · ' + esc(ae.action) + ' · ' + esc(ae.occurred_at || '') + '</div><div class="mono-id">chain_hash: ' + esc(ae.chain_hash || '') + '</div>' : '—') + '</div></div>' +
      '</div>';
    box.innerHTML = html;
  }

  // ------------------------------------------------------------ BOUNDARY
  function renderBoundary(view) {
    var b = V4.snap.boundary || {};
    var html = '<div class="callout warn"><b>口径纪律：</b>v4 页面的所有 KPI、榜单、金额与占比均实时来自 <code>数据存储模块/database</code> 的 v4 分域多库；缺失不补零、不编造，估算一律标 <span class="tag est">is_estimate=1</span>，每条结论可回放到 <code>evidence_id</code>。</div>';
    html += '<div class="section-title" style="margin-top:16px">主体范围与质量边界</div><div class="kpi-grid">' + (b.scope || []).map(function (x) {
      return '<div class="kpi primary"><div class="kpi-label">' + esc(x.label) + '</div><div class="kpi-value num">' + num(x.value) + '<span class="kpi-unit">' + esc(x.unit || '') + '</span></div>' +
        '<div class="kpi-note">' + esc(x.statement || '') + '</div><div class="kpi-src">' + esc(x.source || '') + '</div>' +
        (x.extra && x.extra.length ? '<div class="small muted" style="margin-top:4px">影子阶段分布：' + x.extra.map(function (e) { return esc(e.stage) + ' ' + num(e.n); }).join(' / ') + '</div>' : '') + '</div>';
    }).join('') + '</div>';

    html += '<div class="grid grid-2" style="margin-top:18px">';
    html += '<div class="panel"><div class="panel-head"><h3 class="panel-title">估算与推断口径</h3><span class="panel-sub">事实与估算分离</span></div><ol class="steps-list">' +
      (b.estimates || []).map(function (e, i) { return '<li><span class="n">' + (i + 1) + '</span><div><b>' + esc(e.title) + '</b><div class="muted small">' + esc(e.text) + '</div></div></li>'; }).join('') + '</ol></div>';
    html += '<div class="panel"><div class="panel-head"><h3 class="panel-title">工程纪律</h3><span class="panel-sub">答辩可守</span></div><ol class="steps-list">' +
      (b.discipline || []).map(function (t, i) { return '<li><span class="n">' + (i + 1) + '</span><div>' + esc(t) + '</div></li>'; }).join('') + '</ol></div></div>';

    html += '<div class="panel"><div class="panel-head"><h3 class="panel-title">已知缺口登记（data_gap，不绕过、不含糊）</h3><span class="panel-sub">' + num((b.gaps || []).length) + ' 项 · evidence.data_gap</span></div>' +
      '<div class="table-wrap"><table class="data"><thead><tr><th>ID</th><th>数据集</th><th>缺口</th><th>影响</th><th>替代口径</th></tr></thead><tbody>' +
      (b.gaps || []).map(function (g) {
        return '<tr><td class="num">' + esc(g.gap_id) + '</td><td class="num">' + esc(g.dataset_id || '') + '</td><td><b>' + esc(g.gap_type || '') + '</b></td><td class="wrap">' + esc(g.detail || '') + '</td><td class="wrap">' + esc(g.action || '') + '</td></tr>';
      }).join('') + '</tbody></table></div></div>';

    var vs = b.verify_summary || {};
    html += '<div class="panel"><div class="panel-head"><h3 class="panel-title">版本说明</h3><span class="panel-sub">v4 现行 · v3 冻结</span></div>' +
      '<div class="chips" style="margin-bottom:10px"><span class="tag ' + (vs.ok ? 'ok' : 'bad') + '">verify.ok = ' + (vs.ok ? 'true' : 'false') + '</span>' +
      '<span class="tag ' + (vs.chain_ok ? 'ok' : 'bad') + '">chain_ok = ' + (vs.chain_ok ? 'true' : 'false') + '</span>' +
      '<span class="tag plain">检查项 ' + num(vs.checks_total) + ' 项 · 失败 ' + num(vs.checks_failed) + ' 项</span>' +
      '<span class="tag plain">证据 ' + num(vs.evidence_checked) + ' 条 · 数据集 ' + num(vs.datasets_checked) + ' 个 · 事件 ' + num(vs.events_checked) + ' 个</span></div>' +
      '<div class="callout">' + esc(b.v3_note || '') + '</div></div>';
    view.innerHTML = html;
  }

// ------------------------------------------------------------ PORTS MAP
  // 港航地图：真实地图（Leaflet）+ 左右可收起面板 + 运输流类型明暗对比 + 节点点击放大与简示框。
  // 数据全部读自 V4.snap.shipping（由 数据分析模块/analysis/shipping.py 从 08_chain.sqlite3 实时计算）。
  var MAP_SVG = {
    total: '<circle cx="6" cy="6" r="2.4"/><circle cx="14" cy="6" r="2.4"/><circle cx="6" cy="14" r="2.4"/><circle cx="14" cy="14" r="2.4"/>',
    container: '<rect x="3" y="4" width="14" height="12" rx="1"/><path d="M8 4v12M12 4v12M3 9h14M3 11h14"/>',
    dry_bulk: '<path d="M3 16h14L12 6h-5L3 16z"/><path d="M9 10h4"/>',
    general_cargo: '<path d="M4 8l6-4 6 4v8l-6 4-6-4V8z"/><path d="M4 8l6 4 6-4M10 12v8"/>',
    roro: '<path d="M3 14h14l2-4H3l-2 3 2 1z"/><circle cx="6" cy="16" r="1.4"/><circle cx="13" cy="16" r="1.4"/><path d="M7 10V6h5v4"/>',
    tanker: '<path d="M10 3c3 4 5 6.5 5 9a5 5 0 01-10 0c0-2.5 2-5 5-9z"/>',
    anchor: '<circle cx="10" cy="4" r="1.6"/><path d="M10 6v11M4 10H3a7 7 0 0014 0h-1M6 8l4 2 4-2"/>',
    chokepoint: '<path d="M3 5l5 2-5 2M17 5l-5 2 5 2"/><path d="M10 3v14"/>',
    flow: '<path d="M3 15c4-1 5-8 9-9 2-.5 3.5 0 5 1"/><path d="M14 4l3 3-3 2"/>',
    layers: '<path d="M10 3l7 4-7 4-7-4 7-4z"/><path d="M3 10l7 4 7-4M3 14l7 4 7-4"/>'
  };
  function mapIcon(key) {
    return '<svg class="mp-ico" viewBox="0 0 20 20" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">' + (MAP_SVG[key] || MAP_SVG.total) + '</svg>';
  }
  function mapTypeMeta(data) {
    var out = {};
    (data.type_meta || []).forEach(function (t) { out[t.key] = t; });
    return out;
  }
  function mapTypeLabel(data, key) {
    var m = mapTypeMeta(data)[key];
    return m ? m.label : key;
  }
  function mapTypeColor(data, key) {
    var m = mapTypeMeta(data)[key];
    return m ? m.color : '#1d4e89';
  }
  function portValue(p, type) {
    return type === 'total' ? (p.total || 0) : ((p.types && p.types[type]) || 0);
  }
  function chkValue(c, type) {
    return type === 'total' ? (c.total || 0) : ((c.types && c.types[type]) || 0);
  }
  function pctRaw(v) {
    return (v == null || isNaN(v)) ? '—' : Number(v).toFixed(2) + '%';
  }
  function flowColor(flow) { return flow === '出口' ? '#b0432f' : '#0e7c66'; }
  function flowPct(v) { return (v == null || isNaN(v)) ? '—' : (Number(v) > 0 ? '+' : '') + Number(v).toFixed(1) + '%'; }

  function renderPorts(view) {
    var data = V4.snap && V4.snap.shipping;
    if (!data || !data.ports || !data.ports.length) {
      view.innerHTML = '<div class="panel error"><b>快照中缺少港航地图数据（shipping）</b><p>请先运行 <code>python -m 数据分析模块.app export</code> 重新生成 v4 快照。</p></div>';
      return;
    }
    if (!window.L) {
      view.innerHTML = '<div class="panel error"><b>地图引擎未加载</b><p>缺少 <code>vendor/leaflet/leaflet.js</code>，请确认前端模块/v4/vendor 完整。</p></div>';
      return;
    }
    view.classList.add('map-view');
    var meta = data.meta || {};
    var sum = data.summary || {};
    var typeButtons = (data.type_meta || []).map(function (t) {
      var cnt = (sum.type_totals && sum.type_totals[t.key]) || 0;
      return '<button type="button" class="mp-type' + (t.key === 'total' ? ' active' : '') + '" data-type="' + esc(t.key) + '" style="--tc:' + esc(t.color) + '" title="按' + esc(t.label) + '对比明暗与大小">' +
        mapIcon(t.key) + '<span class="mp-type-name">' + esc(t.label) + '</span><span class="mp-type-num">' + num(cnt) + '</span></button>';
    }).join('');
    var yearOpts = (meta.flow_years || []).slice().reverse().map(function (y) {
      return '<option value="' + esc(y) + '">' + esc(y) + ' 年</option>';
    }).join('');
    var dirOpts = (meta.flow_directions || ['进口', '出口']).map(function (d) {
      return '<option value="' + esc(d) + '">' + esc(d) + '</option>';
    }).join('');
    var commOpts = (meta.flow_commodities || []).map(function (c) {
      return '<option value="' + esc(c) + '">' + esc(c) + '</option>';
    }).join('');

    view.innerHTML =
      '<div class="map-shell">' +
        '<div id="portMap" class="map-canvas" role="application" aria-label="全球港口与航运交互地图"></div>' +
        '<div class="map-stats" id="mapStats">' +
          '<span><b>' + num(sum.ports_total) + '</b> 港口</span><span><b>' + num(sum.countries_total) + '</b> 国别</span>' +
          '<span><b>' + num(sum.port_calls_total) + '</b> 到港艘次快照</span><span><b>' + num(sum.chokepoints_total) + '</b> 咽喉</span>' +
          '<span><b>' + num(sum.chokepoint_latest_total) + '</b> 咽喉当日通行</span>' +
        '</div>' +

        '<aside class="map-side map-side-left" id="mapLeft">' +
          '<button type="button" class="ms-toggle ms-toggle-left" data-side="left" title="收起/展开左侧控制面板" aria-label="收起或展开左侧控制面板"><span class="ms-chev">‹</span></button>' +
          '<div class="ms-inner">' +
            '<div class="ms-brand"><span class="ms-mark">PORTWATCH · COMTRADE</span><b>全球港航地图</b><div class="small muted">港口 · 咽喉要道 · 贸易流 · 运价</div></div>' +
            '<div class="ms-group"><div class="ms-label">运输流类型 <small>明暗 / 大小对比</small></div><div class="mp-type-grid">' + typeButtons + '</div></div>' +
            '<div class="ms-group"><div class="ms-label">图层开关</div>' +
              '<label class="mp-check"><input type="checkbox" id="plPorts" checked><span>港口节点（' + num(data.ports.length) + '）</span></label>' +
              '<label class="mp-check"><input type="checkbox" id="plChk" checked><span>海上咽喉（' + num((data.chokepoints || []).length) + '）</span></label>' +
              '<label class="mp-check"><input type="checkbox" id="plFlow" checked><span>贸易流向线（中国伙伴国）</span></label>' +
            '</div>' +
            '<div class="ms-group"><div class="ms-label">贸易流筛选 <small>UN Comtrade 年度</small></div>' +
              '<div class="mp-field"><span>年份</span><select id="pfYear">' + yearOpts + '</select></div>' +
              '<div class="mp-field"><span>流向</span><select id="pfDir"><option value="">全部流向</option>' + dirOpts + '</select></div>' +
              '<div class="mp-field"><span>商品</span><select id="pfCommodity"><option value="">全部商品（聚合）</option>' + commOpts + '</select></div>' +
              '<div class="mp-flow-legend"><span><i style="background:#0e7c66"></i>进口</span><span><i style="background:#b0432f"></i>出口</span><small>选商品后其余商品淡化为背景</small></div>' +
            '</div>' +
            '<div class="ms-group"><div class="ms-label">底图</div><div class="mp-base-row">' +
              '<button type="button" class="mp-base active" data-base="light">浅色</button>' +
              '<button type="button" class="mp-base" data-base="osm">标准</button>' +
              '<button type="button" class="mp-base" data-base="vector">离线轮廓</button>' +
            '</div></div>' +
            '<button type="button" class="mp-reset" id="mapReset">重置视角 / 关闭弹窗</button>' +
            '<p class="mp-hint">点击港口或咽喉节点会放大并弹出简示框；当前运输类型越亮、圆圈越大代表该类型到港艘次越多。</p>' +
          '</div>' +
        '</aside>' +

        '<aside class="map-side map-side-right" id="mapRight">' +
          '<button type="button" class="ms-toggle ms-toggle-right" data-side="right" title="收起/展开右侧信息面板" aria-label="收起或展开右侧信息面板"><span class="ms-chev">›</span></button>' +
          '<div class="ms-inner">' +
            '<div id="portDetail" class="mp-detail"></div>' +
            '<div class="mp-block"><div class="mp-sec-head"><span>港口吞吐榜 TOP 10</span><small id="topMetricLabel"></small></div><div id="portTopList" class="mp-top-list"></div></div>' +
            '<div class="mp-block"><div class="mp-sec-head"><span>咽喉要道异动</span><small>较 30 日均值</small></div><div id="chkWatch" class="mp-chk-watch"></div></div>' +
            '<div class="mp-block"><div class="mp-sec-head"><span>运价与物流绩效</span><small>最新</small></div><div id="freightBox"></div></div>' +
            '<div class="mp-note" id="mapNotes"></div>' +
          '</div>' +
        '</aside>' +
      '</div>';

    initPortsMap(data, view);
  }

  function initPortsMap(data, view) {
    var sum = data.summary || {};
    var meta = data.meta || {};
    var typeMeta = mapTypeMeta(data);
    var initYear = (meta.flow_years || []).indexOf('2024') >= 0 ? '2024' : ((meta.flow_years || []).slice(-1)[0] || '');
    var maxByType = {};
    (data.type_meta || []).forEach(function (t) {
      var mx = 0;
      data.ports.forEach(function (p) { var v = portValue(p, t.key); if (v > mx) mx = v; });
      maxByType[t.key] = mx || 1;
    });
    var portById = {};
    data.ports.forEach(function (p) { portById[p.id] = p; });
    var chkById = {};
    (data.chokepoints || []).forEach(function (c) { chkById[c.id] = c; });

    var map = L.map('portMap', {
      center: [20, 95], zoom: 2, minZoom: 2, maxZoom: 14,
      zoomControl: false, worldCopyJump: true, preferCanvas: false,
      attributionControl: true
    });
    L.control.zoom({ position: 'bottomright' }).addTo(map);
    L.control.scale({ position: 'bottomleft', imperial: false, maxWidth: 140 }).addTo(map);
    map.createPane('baseVectorPane');
    map.getPane('baseVectorPane').style.zIndex = 250;
    map.getPane('baseVectorPane').style.pointerEvents = 'none';

    var st = {
      data: data, map: map, type: 'total',
      showPorts: true, showChk: true, showFlow: true,
      year: initYear, direction: '', commodity: '',
      base: 'light', tileErrors: 0, tileLayer: null, tileRef: null, vectorLayer: null,
      portLayer: null, chkLayer: null, flowLayer: null,
      portMarkers: [], portMarkerById: {}, chkMarkers: [], chkMarkerById: {},
      selectedPort: null, selectedChk: null, portById: portById, chkById: chkById
    };
    PORTS.map = map; PORTS.state = st;

    // ---- layers (draw order: flows first -> ports -> chokepoints) ----
    var flowLayer = L.layerGroup().addTo(map);
    var portLayer = L.layerGroup().addTo(map);
    var chkLayer = L.layerGroup().addTo(map);
    st.flowLayer = flowLayer; st.portLayer = portLayer; st.chkLayer = chkLayer;

    // ports: canvas renderer for 2000+ circle markers
    var portRenderer = L.canvas({ padding: 0.6 });
    data.ports.forEach(function (p) {
      var mk = L.circleMarker([p.lat, p.lon], {
        renderer: portRenderer, radius: 3.5, color: '#ffffff', weight: 0.6,
        fillColor: typeMeta.total ? typeMeta.total.color : '#1d4e89', fillOpacity: 0.65,
        bubblingMouseEvents: false
      });
      mk.port = p;
      mk.bindPopup(function () { return portPopupHtml(p); }, { className: 'ship-popup', maxWidth: 340, minWidth: 250, autoPanPadding: [70, 80] });
      mk.on('click', function () { selectPort(p, true); });
      st.portMarkers.push(mk); st.portMarkerById[p.id] = mk;
      portLayer.addLayer(mk);
    });

    // chokepoints: DOM divIcon diamonds on marker pane (above canvas ports)
    (data.chokepoints || []).forEach(function (c) {
      if (c.lat == null || c.lon == null) return;
      var mk = L.marker([c.lat, c.lon], { icon: chkIcon(c, 12, false, 'total'), zIndexOffset: 500, riseOnHover: true });
      mk.chk = c;
      mk.bindPopup(function () { return chkPopupHtml(c); }, { className: 'ship-popup', maxWidth: 340, minWidth: 250, autoPanPadding: [70, 80] });
      mk.on('click', function () { selectChk(c, true); });
      st.chkMarkers.push(mk); st.chkMarkerById[c.id] = mk;
      chkLayer.addLayer(mk);
    });

    // ---- base map ----
    function attachTile(kind) {
      var baseUrl, refUrl;
      if (kind === 'osm') {
        baseUrl = 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}';
        refUrl = null;
      } else {
        baseUrl = 'https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}';
        refUrl = 'https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Reference/MapServer/tile/{z}/{y}/{x}';
      }
      var opts = { maxZoom: 16, attribution: 'Tiles &copy; Esri' };
      var tl = L.tileLayer(baseUrl, opts);
      tl.on('tileerror', function () {
        st.tileErrors += 1;
        if (st.tileErrors === 8 && st.base !== 'vector') {
          setBase('vector', true);
          var n = $('#mapNotes');
          if (n) n.insertAdjacentHTML('afterbegin', '<div class="mp-warn">在线瓦片加载失败，已自动切换为离线轮廓底图（可切换浅色/标准底图重试）。</div>');
        }
      });
      st.tileLayer = tl;
      tl.addTo(map);
      if (refUrl) {
        st.tileRef = L.tileLayer(refUrl, { maxZoom: 16, attribution: '' });
        st.tileRef.addTo(map);
      }
    }
    function ensureVectorLayer() {
      if (st.vectorLayer) return Promise.resolve(st.vectorLayer);
      var load = (window.__WORLD_TOPO__ && window.topojson)
        ? Promise.resolve(window.__WORLD_TOPO__)
        : loadScript('vendor/countries-110m.js', '__WORLD_TOPO__');
      return load.then(function (topo) {
        if (!st.vectorLayer && window.topojson && topo && topo.objects && topo.objects.countries) {
          var geo = window.topojson.feature(topo, topo.objects.countries);
          st.vectorLayer = L.geoJSON(geo, {
            pane: 'baseVectorPane', interactive: false,
            style: function () { return { color: '#b9b3a2', weight: 0.65, fillColor: '#efece2', fillOpacity: 1 }; }
          });
        }
        return st.vectorLayer;
      }).catch(function () { return null; });
    }
    function setBase(kind, silent) {
      st.base = kind; st.tileErrors = 0;
      if (st.tileLayer) { map.removeLayer(st.tileLayer); st.tileLayer = null; }
      if (st.tileRef) { map.removeLayer(st.tileRef); st.tileRef = null; }
      if (st.vectorLayer) { map.removeLayer(st.vectorLayer); }
      $$('.mp-base').forEach(function (b) { b.classList.toggle('active', b.dataset.base === kind); });
      if (kind === 'vector') {
        ensureVectorLayer().then(function (vl) {
          if (vl && st.base === 'vector') vl.addTo(map);
          else if (st.base === 'vector' && !vl && !silent) {
            var n = $('#mapNotes');
            if (n) n.insertAdjacentHTML('afterbegin', '<div class="mp-warn">离线轮廓资产加载失败，请检查 vendor/countries-110m.js。</div>');
          }
        });
      } else {
        attachTile(kind);
      }
    }
    setBase('light');

    // ---- popup / detail html ----
    function portPopupHtml(p) {
      var t = st.type;
      var v = portValue(p, t);
      var share = t === 'total' ? '' :
        '<div class="sp-row"><span>' + esc(mapTypeLabel(data, t)) + '占本港到港船舶</span><b>' + (p.total ? (v / p.total * 100).toFixed(1) : '—') + '%</b></div>';
      return '<div class="sp-head"><span class="sp-kicker">港口 PORT · 到港船舶艘次快照</span><b>' + esc(p.name) + '</b>' +
        '<div class="sp-sub">' + esc(p.fullname || '') + '</div></div>' +
        '<div class="sp-grid"><div><span>所属国别</span><b>' + esc(p.country || '—') + (p.iso3 ? ' · ' + esc(p.iso3) : '') + '</b></div>' +
        '<div><span>大洲 / 地区</span><b>' + esc(p.continent_zh || p.continent || '—') + '</b></div>' +
        '<div><span>' + esc(mapTypeLabel(data, t)) + '（当前口径）</span><b class="num">' + num(v) + ' <small>艘次</small></b></div>' +
        '<div><span>全部船型合计</span><b class="num">' + num(p.total) + ' <small>艘次</small></b></div></div>' +
        share +
        '<div class="sp-foot">主要货类：' + ((p.industries || []).length ? esc(p.industries.slice(0, 3).join(' / ')) : '—') + '</div>' +
        '<button type="button" class="sp-link" data-open-port="' + esc(p.id) + '">在右侧展开完整信息 →</button>';
    }
    function chkPopupHtml(c) {
      var t = st.type;
      var v = chkValue(c, t);
      var ch = c.change_pct;
      return '<div class="sp-head"><span class="sp-kicker">咽喉 CHOKEPOINT · 当日通行</span><b>' + esc(c.name) + '</b>' +
        '<div class="sp-sub">' + esc(c.country || '') + (c.route ? ' · ' + esc(c.route) : '') + '</div></div>' +
        '<div class="sp-grid"><div><span>' + esc(mapTypeLabel(data, t)) + '（当前口径）</span><b class="num">' + num(v) + ' <small>艘次</small></b></div>' +
        '<div><span>当日全部通行</span><b class="num">' + num(c.total) + ' <small>艘次</small></b></div>' +
        '<div><span>较 30 日均值</span><b class="num ' + (ch > 0 ? 'up' : ch < 0 ? 'down' : '') + '">' + flowPct(ch) + '</b></div>' +
        '<div><span>载重吨容量</span><b class="num">' + num(c.capacity) + ' <small>DWT</small></b></div></div>' +
        '<div class="sp-foot">数据日期 ' + esc(c.date || '') + ' · 30 日均值 ' + num(c.avg30) + ' 艘 · 60 日区间 ' + num(c.min60) + '–' + num(c.max60) + '</div>' +
        '<button type="button" class="sp-link" data-open-chk="' + esc(c.id) + '">在右侧展开完整信息 →</button>';
    }
    function typeBars(obj, total) {
      return ['container', 'dry_bulk', 'general_cargo', 'roro', 'tanker'].map(function (k) {
        var v = (obj && obj[k]) || 0;
        var w = total > 0 ? Math.max(0, Math.min(100, v / total * 100)) : 0;
        return '<div class="mp-bar"><span class="mp-bar-k">' + esc(mapTypeLabel(data, k)) + '</span>' +
          '<span class="mp-bar-track"><i style="width:' + w.toFixed(1) + '%;background:' + esc(mapTypeColor(data, k)) + '"></i></span>' +
          '<b class="num">' + num(v) + '</b></div>';
      }).join('');
    }
    function sparkSvg(c) {
      var t = st.type;
      var series = c.series || [];
      var vals = series.map(function (s) { return t === 'total' ? s.total : (s[t] || 0); });
      if (vals.length < 2) return '';
      var max = Math.max.apply(null, vals), min = Math.min.apply(null, vals);
      if (max === min) { max += 1; min -= 1; }
      var w = 252, h = 58, pad = 5;
      var pts = vals.map(function (v, i) {
        var x = pad + (w - pad * 2) * i / (vals.length - 1);
        var y = h - pad - (h - pad * 2) * (v - min) / (max - min);
        return x.toFixed(1) + ',' + y.toFixed(1);
      }).join(' ');
      var color = esc(mapTypeColor(data, t));
      var first = series[0].d || '', last = series[series.length - 1].d || '';
      return '<div class="mp-spark-wrap"><svg class="mp-spark" viewBox="0 0 ' + w + ' ' + h + '" preserveAspectRatio="none" aria-hidden="true">' +
        '<polyline points="' + pts + '" fill="none" stroke="' + color + '" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>' +
        '</svg><div class="mp-spark-dates"><span>' + esc(first) + '</span><span>' + esc(last) + '</span></div></div>';
    }
    function renderDetail(kind, item) {
      var box = $('#portDetail');
      if (!box) return;
      if (!item) {
        box.innerHTML = '<div class="mp-detail-empty"><span class="mp-empty-ico">' + mapIcon('anchor') + '</span><b>点击地图节点查看信息</b>' +
          '<p>海湾与海峡上的菱形为咽喉要道；圆点为港口，颜色越亮、圆圈越大表示当前所选运输流类型的到港艘次越多。点击节点会放大地图并弹出简示框。</p>' +
          '<div class="mp-quick"><button type="button" class="mp-quick-btn" data-quick-china>聚焦中国沿海</button><button type="button" class="mp-quick-btn" data-quick-world>全球视角</button></div></div>';
        return;
      }
      if (kind === 'port') {
        var p = item;
        box.innerHTML =
          '<div class="mp-detail-head"><span class="mp-kicker">港口节点 · PORT</span><button type="button" class="mp-detail-close" data-close-detail title="关闭详情">×</button>' +
            '<b class="mp-detail-name">' + esc(p.name) + '</b><div class="mp-detail-sub">' + esc(p.fullname || '') + '</div></div>' +
          '<div class="mp-detail-grid">' +
            '<div><span>所属国别</span><b>' + esc(p.country || '—') + (p.iso3 ? ' · ' + esc(p.iso3) : '') + '</b></div>' +
            '<div><span>大洲 / 地区</span><b>' + esc(p.continent_zh || p.continent || '—') + '</b></div>' +
            '<div><span>到港船舶（全部船型）</span><b class="num">' + num(p.total) + ' <small>艘次</small></b></div>' +
            '<div><span>全球吞吐榜</span><b class="num">' + (p.rank ? '#' + p.rank : '—') + '</b></div>' +
            '<div><span>占本国海运进口</span><b class="num">' + pctRaw(p.import_share) + '</b></div>' +
            '<div><span>占本国海运出口</span><b class="num">' + pctRaw(p.export_share) + '</b></div>' +
          '</div>' +
          '<div class="mp-subhead">按船型拆解 <small>' + esc(mapTypeLabel(data, st.type)) + '高亮</small></div>' +
          '<div class="mp-bars' + (st.type === 'total' ? '' : ' has-focus') + '">' + typeBars(p.types, p.total) + '</div>' +
          '<div class="mp-meta-line"><span>LOCODE</span><b>' + esc(p.locode || '—') + '</b><span>坐标</span><b>' + dec(p.lat, 2) + ', ' + dec(p.lon, 2) + '</b></div>' +
          '<div class="mp-meta-line"><span>主要货类</span><b>' + ((p.industries || []).length ? esc(p.industries.join(' / ')) : '—') + '</b></div>' +
          (p.evidence ? '<div class="mp-meta-line"><span>证据</span>' + evidenceLink(p.evidence, p.evidence) + '</div>' : '');
      } else {
        var c = item;
        var ch = c.change_pct;
        box.innerHTML =
          '<div class="mp-detail-head"><span class="mp-kicker">海上咽喉 · CHOKEPOINT</span><button type="button" class="mp-detail-close" data-close-detail title="关闭详情">×</button>' +
            '<b class="mp-detail-name">' + esc(c.name) + '</b><div class="mp-detail-sub">' + esc(c.country || '') + (c.route ? ' · ' + esc(c.route) : '') + '</div></div>' +
          '<div class="mp-detail-grid">' +
            '<div><span>当日通行（全部）</span><b class="num">' + num(c.total) + ' <small>艘次</small></b></div>' +
            '<div><span>' + esc(mapTypeLabel(data, st.type)) + '通行</span><b class="num">' + num(chkValue(c, st.type)) + ' <small>艘次</small></b></div>' +
            '<div><span>较 30 日均值</span><b class="num ' + (ch > 0 ? 'up' : ch < 0 ? 'down' : '') + '">' + flowPct(ch) + '</b></div>' +
            '<div><span>载重吨容量</span><b class="num">' + num(c.capacity) + ' <small>DWT</small></b></div>' +
            '<div><span>Z-score（60 日）</span><b class="num">' + (c.zscore == null ? '—' : Number(c.zscore).toFixed(2)) + '</b></div>' +
            '<div><span>数据日期</span><b>' + esc(c.date || '—') + '</b></div>' +
          '</div>' +
          '<div class="mp-subhead">近 60 日通行趋势 <small>' + esc(mapTypeLabel(data, st.type)) + ' · ' + num(c.avg30) + ' 艘 30 日均值</small></div>' +
          sparkSvg(c) +
          '<div class="mp-bars' + (st.type === 'total' ? '' : ' has-focus') + '">' + typeBars(c.types, c.total) + '</div>' +
          '<div class="mp-meta-line"><span>60 日区间</span><b>' + num(c.min60) + ' – ' + num(c.max60) + ' 艘</b></div>' +
          (c.evidence ? '<div class="mp-meta-line"><span>证据</span>' + evidenceLink(c.evidence, c.evidence) + '</div>' : '');
      }
    }
    function updateTopList() {
      var host = $('#portTopList');
      if (!host) return;
      var label = $('#topMetricLabel');
      if (label) label.textContent = mapTypeLabel(data, st.type) + ' · 艘次快照';
      var rows = (data.top_ports && data.top_ports[st.type]) || [];
      host.innerHTML = rows.map(function (it, i) {
        var p = portById[it.id];
        return '<button type="button" class="mp-top-item" data-port-id="' + esc(it.id) + '">' +
          '<span class="mp-rank' + (i < 3 ? ' top' : '') + '">' + (i + 1) + '</span>' +
          '<span class="mp-top-main"><b>' + esc(it.name) + '</b><small>' + esc(it.country || '') + ' · ' + esc(it.iso3 || '') + '</small></span>' +
          '<span class="mp-top-val num">' + num(it.value) + '</span></button>';
      }).join('') || '<div class="muted small">暂无数据</div>';
    }
    function renderWatchAndMisc() {
      var watchHost = $('#chkWatch');
      if (watchHost) {
        watchHost.innerHTML = (data.chokepoint_watch || []).map(function (c) {
          var ch = c.change_pct;
          return '<button type="button" class="mp-chk-item" data-chk-id="' + esc(c.id) + '">' +
            '<span class="mp-chk-main"><b>' + esc(c.name) + '</b><small>' + esc(c.country || '') + ' · 当日 ' + num(c.total) + ' 艘</small></span>' +
            '<span class="mp-chk-chg ' + (ch > 0 ? 'up' : ch < 0 ? 'down' : '') + '">' + flowPct(ch) + '</span></button>';
        }).join('') || '<div class="muted small">暂无数据</div>';
      }
      var frHost = $('#freightBox');
      if (frHost) {
        var by = (data.freight && data.freight.by_type) || {};
        var html = '';
        Object.keys(by).forEach(function (k) {
          var r = by[k];
          html += '<div class="mp-fr-row"><span><b>' + esc(k) + '</b><small>' + esc(r.route || '') + ' · ' + esc(r.period || '') + '</small></span>' +
            '<span class="num">' + dec(r.value, 2) + ' <em class="' + (r.change > 0 ? 'up' : r.change < 0 ? 'down' : '') + '">' + (r.change == null ? '' : (r.change > 0 ? '+' : '') + dec(r.change, 2)) + '</em></span></div>';
        });
        var routes = (data.freight && data.freight.routes) || [];
        if (routes.length) {
          var topRoutes = routes.slice().sort(function (a, b) { return (b.value || 0) - (a.value || 0); }).slice(0, 4);
          html += '<div class="mp-fr-sub">CCFI 最新分航线（高位）</div>' + topRoutes.map(function (r) {
            return '<div class="mp-fr-route"><span>' + esc(r.route) + '</span><b class="num">' + dec(r.value, 1) + '</b></div>';
          }).join('');
        }
        var lpi = (data.lpi || []).slice(0, 4);
        if (lpi.length) {
          html += '<div class="mp-fr-sub">LPI 总体得分 TOP 4</div>' + lpi.map(function (r) {
            return '<div class="mp-fr-route"><span>' + esc(r.country) + '</span><b class="num">' + dec(r.score, 1) + '</b></div>';
          }).join('');
        }
        frHost.innerHTML = html || '<div class="muted small">暂无数据</div>';
      }
      var notes = $('#mapNotes');
      if (notes) {
        notes.innerHTML = '<div class="mp-note-title">口径注记</div><ul>' +
          (meta.notes || []).map(function (n) { return '<li>' + esc(n) + '</li>'; }).join('') +
          '</ul><div class="mp-note-src">来源：' + esc((meta.sources || []).join(' · ')) + ' · as_of ' + esc(meta.as_of || '') + '</div>';
      }
    }

    function updateStats() {
      var el = $('#mapStats');
      if (!el) return;
      el.innerHTML = '<span><b>' + num(sum.ports_total) + '</b> 港口</span><span><b>' + num(sum.countries_total) + '</b> 国别</span>' +
        '<span><b>' + num(sum.port_calls_total) + '</b> 到港艘次快照</span><span><b>' + num(sum.chokepoints_total) + '</b> 咽喉</span>' +
        '<span><b>' + num(sum.chokepoint_latest_total) + '</b> 咽喉当日通行</span>';
    }

    // ---- style / filters ----
    function applyTypeFilter() {
      var t = st.type;
      var color = mapTypeColor(data, t);
      var maxv = maxByType[t] || 1;
      st.portMarkers.forEach(function (mk) {
        var p = mk.port;
        var v = portValue(p, t);
        var active = t === 'total' || v > 0;
        var radius = active ? Math.max(2.6, 2.2 + 15.5 * Math.sqrt(v / maxv)) : 1.6;
        mk.setRadius(radius);
        mk.setStyle({
          fillColor: color,
          fillOpacity: active ? (t === 'total' ? 0.55 + 0.3 * Math.sqrt(v / maxv) : 0.82) : 0.07,
          opacity: active ? 0.65 : 0.08,
          weight: active ? 0.65 : 0.2,
          color: active ? '#ffffff' : color
        });
      });
      var cmax = 1;
      (data.chokepoints || []).forEach(function (c) { var v = chkValue(c, t); if (v > cmax) cmax = v; });
      st.chkMarkers.forEach(function (mk) {
        var c = mk.chk;
        var v = chkValue(c, t);
        var active = t === 'total' || v > 0;
        mk.setIcon(chkIcon(c, active ? 9 + 9 * Math.sqrt(v / cmax) : 8, !active, t));
        mk.setZIndexOffset(active ? 500 : 100);
      });
      // keep open popups fresh
      if (st.selectedPort && map._popup && map._popup.isOpen() && map._popup._source === st.portMarkerById[st.selectedPort.id]) {
        st.portMarkerById[st.selectedPort.id].setPopupContent(portPopupHtml(st.selectedPort));
      }
      if (st.selectedChk && map._popup && map._popup.isOpen() && map._popup._source === st.chkMarkerById[st.selectedChk.id]) {
        st.chkMarkerById[st.selectedChk.id].setPopupContent(chkPopupHtml(st.selectedChk));
      }
      statsRefreshFlows();
      updateTopList();
      // refresh open detail panel for current selection
      if (st.selectedPort) renderDetail('port', st.selectedPort);
      else if (st.selectedChk) renderDetail('chk', st.selectedChk);
    }

    function chkIcon(c, size, dim, type) {
      var color = dim ? '#9aa0a6' : mapTypeColor(data, type);
      var s = Math.max(9, Math.min(19, Math.round(size)));
      return L.divIcon({
        className: 'chk-icon-wrap',
        html: '<div class="chk-pin' + (dim ? ' dim' : '') + '" style="width:' + s + 'px;height:' + s + 'px;border-color:' + esc(color) + ';background:' + (dim ? 'rgba(240,238,230,.75)' : '#fffdf8') + '"></div>',
        iconSize: [s, s], iconAnchor: [s / 2, s / 2], popupAnchor: [0, -s / 2]
      });
    }

    function selectPort(p, fly, fromList) {
      if (!p) return;
      st.selectedPort = p; st.selectedChk = null;
      renderDetail('port', p);
      var mk = st.portMarkerById[p.id];
      if (fly) {
        var z = Math.min(9, Math.max(map.getZoom() + 2, 5));
        map.flyTo([p.lat, p.lon], z, { duration: 0.8, easeLinearity: 0.25 });
      }
      if (mk) {
        if (fromList) mk.openPopup();
        else if (!mk.isPopupOpen()) mk.openPopup();
      }
    }
    function selectChk(c, fly) {
      if (!c) return;
      st.selectedChk = c; st.selectedPort = null;
      renderDetail('chk', c);
      if (fly) {
        var z = Math.min(8, Math.max(map.getZoom() + 2, 4));
        map.flyTo([c.lat, c.lon], z, { duration: 0.8, easeLinearity: 0.25 });
      }
    }

    // ---- trade flows ----
    function curvePoints(a, b) {
      var lat1 = a[0], lon1 = a[1], lat2 = b[0], lon2 = b[1];
      while (lon2 - lon1 > 180) lon2 -= 360;
      while (lon2 - lon1 < -180) lon2 += 360;
      var dx = lon2 - lon1, dy = lat2 - lat1;
      var len = Math.sqrt(dx * dx + dy * dy) || 1;
      var off = Math.min(14, len * 0.13);
      var cLat = (lat1 + lat2) / 2 + (dx / len) * off;
      var cLon = (lon1 + lon2) / 2 - (dy / len) * off;
      var pts = [];
      for (var i = 0; i <= 24; i++) {
        var t = i / 24, u = 1 - t;
        var la = u * u * lat1 + 2 * u * t * cLat + t * t * lat2;
        var lo = u * u * lon1 + 2 * u * t * cLon + t * t * lon2;
        pts.push([la, lo]);
      }
      return pts;
    }
    function aggregateFlows(rows) {
      var acc = {};
      rows.forEach(function (f) {
        var key = f.reporter + '|' + f.partner + '|' + f.flow;
        var o = acc[key] || (acc[key] = {
          key: key, flow: f.flow, reporter_zh: f.reporter_zh, partner_zh: f.partner_zh,
          from: f.from, to: f.to, value_usd: 0, commodities: {}
        });
        o.value_usd += f.value_usd;
        o.commodities[f.commodity] = (o.commodities[f.commodity] || 0) + f.value_usd;
      });
      return Object.keys(acc).map(function (k) {
        var o = acc[k];
        o.top = Object.keys(o.commodities).sort(function (a, b) { return o.commodities[b] - o.commodities[a]; }).slice(0, 3);
        return o;
      });
    }
    function flowPopup(o) {
      return '<div class="sp-head"><span class="sp-kicker">贸易流 TRADE FLOW · UN Comtrade</span><b>' +
        esc(o.reporter_zh) + ' → ' + esc(o.partner_zh) + '</b><div class="sp-sub">' + esc(st.year) + ' 年 · ' + esc(o.flow) + ' · 国家间贸易额</div></div>' +
        '<div class="sp-grid"><div><span>年度贸易额</span><b class="num">' + fmtUsd(o.value_usd) + '</b></div>' +
        '<div><span>流向</span><b>' + esc(o.flow) + '</b></div></div>' +
        '<div class="sp-foot">主要商品：' + esc(o.top.join(' / ')) + '</div>' +
        '<div class="sp-foot">口径：国家间年度贸易额，非港口 OD；坐标为国家中心点近似。</div>';
    }
    function drawFlowLines(items, opts) {
      items.forEach(function (o) {
        var weight = opts.faint ? 1.1 : Math.max(1.5, Math.min(7, 1.2 + 5.8 * Math.sqrt(o.value_usd / opts.max)));
        var color = opts.color || flowColor(o.flow);
        var line = L.polyline(curvePoints(o.from, o.to), {
          color: color, weight: weight, opacity: opts.opacity == null ? 0.68 : opts.opacity,
          lineJoin: 'round', lineCap: 'round',
          dashArray: opts.dash !== undefined ? opts.dash : (o.flow === '出口' ? '7 5' : null),
          className: 'flow-line' + (opts.faint ? ' faint' : '')
        });
        if (!opts.faint) {
          line.bindPopup(flowPopup(o), { className: 'ship-popup', maxWidth: 320, minWidth: 240 });
          line.on('mouseover', function () { line.setStyle({ opacity: Math.min(0.95, (opts.opacity || 0.68) + 0.22), weight: weight + 1.2 }); });
          line.on('mouseout', function () { line.setStyle({ opacity: opts.opacity == null ? 0.68 : opts.opacity, weight: weight }); });
        }
        st.flowLayer.addLayer(line);
      });
    }
    function rebuildFlows() {
      st.flowLayer.clearLayers();
      if (!st.showFlow) return;
      var rows = (data.flows || []).filter(function (f) {
        return f.period === st.year && (!st.direction || f.flow === st.direction);
      });
      if (!rows.length) return;
      if (st.commodity) {
        var other = rows.filter(function (f) { return f.commodity !== st.commodity; });
        drawFlowLines(aggregateFlows(other), { faint: true, opacity: 0.14, color: '#8b93a1' });
        var sel = rows.filter(function (f) { return f.commodity === st.commodity; });
        var agg = aggregateFlows(sel);
        var mx = Math.max.apply(null, agg.map(function (o) { return o.value_usd; })) || 1;
        drawFlowLines(agg, { max: mx, opacity: 0.82 });
      } else {
        var all = aggregateFlows(rows);
        var mxa = Math.max.apply(null, all.map(function (o) { return o.value_usd; })) || 1;
        drawFlowLines(all, { max: mxa, opacity: 0.64 });
      }
    }
    function statsRefreshFlows() {
      // 运输类型变化时贸易流保持可见，仅重绘端点/线宽（不依赖类型，但保持显式刷新以便后续扩展）
      if (PORTS.state) rebuildFlows();
    }

    // ---- UI bindings ----
    $$('.ms-toggle').forEach(function (b) {
      b.addEventListener('click', function () {
        var side = b.dataset.side === 'left' ? '#mapLeft' : '#mapRight';
        var el = $(side);
        if (!el) return;
        el.classList.toggle('collapsed');
        var chev = b.querySelector('.ms-chev');
        if (chev) {
          if (b.dataset.side === 'left') chev.textContent = el.classList.contains('collapsed') ? '›' : '‹';
          else chev.textContent = el.classList.contains('collapsed') ? '‹' : '›';
        }
        setTimeout(function () { map.invalidateSize(); }, 240);
      });
    });
    $$('.mp-type').forEach(function (btn) {
      btn.addEventListener('click', function () {
        $$('.mp-type').forEach(function (x) { x.classList.remove('active'); });
        btn.classList.add('active');
        st.type = btn.dataset.type;
        applyTypeFilter();
      });
    });
    var elPorts = $('#plPorts'), elChk = $('#plChk'), elFlow = $('#plFlow');
    if (elPorts) elPorts.addEventListener('change', function () {
      st.showPorts = elPorts.checked;
      if (elPorts.checked) map.addLayer(portLayer); else map.removeLayer(portLayer);
    });
    if (elChk) elChk.addEventListener('change', function () {
      st.showChk = elChk.checked;
      if (elChk.checked) map.addLayer(chkLayer); else map.removeLayer(chkLayer);
    });
    if (elFlow) elFlow.addEventListener('change', function () {
      st.showFlow = elFlow.checked;
      if (elFlow.checked) map.addLayer(flowLayer); else map.removeLayer(flowLayer);
      rebuildFlows();
    });
    var elYear = $('#pfYear'), elDir = $('#pfDir'), elCom = $('#pfCommodity');
    if (elYear) { elYear.value = st.year; elYear.addEventListener('change', function () { st.year = elYear.value; rebuildFlows(); }); }
    if (elDir) elDir.addEventListener('change', function () { st.direction = elDir.value; rebuildFlows(); });
    if (elCom) elCom.addEventListener('change', function () { st.commodity = elCom.value; rebuildFlows(); });
    $$('.mp-base').forEach(function (b) {
      b.addEventListener('click', function () { setBase(b.dataset.base); });
    });
    var resetBtn = $('#mapReset');
    if (resetBtn) resetBtn.addEventListener('click', function () {
      map.closePopup(); map.setView([20, 95], 2);
      st.selectedPort = null; st.selectedChk = null; renderDetail(null, null);
    });
    // delegated clicks inside panels & popups
    view.addEventListener('click', function (ev) {
      var t = ev.target;
      var top = t.closest ? t.closest('[data-port-id]') : null;
      if (top) { selectPort(st.portById[top.dataset.portId], true, true); return; }
      var ck = t.closest ? t.closest('[data-chk-id]') : null;
      if (ck) { var c = st.chkById[ck.dataset.chkId]; if (c) { selectChk(c, true); var mk = st.chkMarkerById[c.id]; if (mk) mk.openPopup(); } return; }
      var qc = t.closest ? t.closest('[data-quick-china]') : null;
      if (qc) { map.flyTo([30, 121], 5, { duration: 0.8 }); return; }
      var qw = t.closest ? t.closest('[data-quick-world]') : null;
      if (qw) { map.flyTo([20, 95], 2, { duration: 0.8 }); return; }
      var cl = t.closest ? t.closest('[data-close-detail]') : null;
      if (cl) { map.closePopup(); st.selectedPort = null; st.selectedChk = null; renderDetail(null, null); return; }
      var op = t.closest ? t.closest('[data-open-port]') : null;
      if (op) { var p = st.portById[op.dataset.openPort]; if (p) { selectPort(p, true, true); map.closePopup(); } return; }
      var oc = t.closest ? t.closest('[data-open-chk]') : null;
      if (oc) { var cc = st.chkById[oc.dataset.openChk]; if (cc) { selectChk(cc, true); map.closePopup(); } return; }
    });

    // initial render
    renderDetail(null, null);
    updateTopList();
    renderWatchAndMisc();
    applyTypeFilter();
    rebuildFlows();
    setTimeout(function () { map.invalidateSize(); }, 30);
  }

  // ------------------------------------------------------------ 08 ENTERPRISE
  var entState = { q: '', strategy: '', industry: '', province: '', sort: 'oei', viewClick: null };
  function entPayload() { return (V4.snap && V4.snap.enterprise) || null; }
  function entRows() { var e = entPayload(); return (e && e.rows) || {}; }
  function entList() {
    var rows = entRows();
    return Object.keys(rows).map(function (id) { var r = rows[id] || {}; r.__id = id; return r; });
  }
  function entFiltered() {
    var q = entState.q.toLowerCase();
    var list = entList().filter(function (r) {
      if (entState.strategy && r.strategy !== entState.strategy) return false;
      if (entState.industry && r.industry_l1 !== entState.industry) return false;
      if (entState.province && r.province !== entState.province) return false;
      if (q) {
        var hay = ((r.name || '') + ' ' + r.__id + ' ' + (r.industry_l1 || '') + ' ' + (r.province || '')).toLowerCase();
        if (hay.indexOf(q) < 0) return false;
      }
      return true;
    });
    var sf = entState.sort;
    list.sort(function (a, b) {
      var va = a[sf], vb = b[sf];
      if (va == null && vb == null) return String(a.__id).localeCompare(String(b.__id));
      if (va == null) return 1;
      if (vb == null) return -1;
      return (vb - va) || String(a.__id).localeCompare(String(b.__id));
    });
    return list;
  }
  function entOptions(rows, key) {
    var m = {};
    rows.forEach(function (r) { var v = r[key]; if (v) m[v] = (m[v] || 0) + 1; });
    return Object.keys(m).map(function (k) { return [k, k + '（' + num(m[k]) + '）']; }).sort(function (a, b) { return String(a[0]).localeCompare(String(b[0]), 'zh'); });
  }
  function quantileBar(label, qq) {
    if (!qq) return '<div class="x-quantile"><div class="x-q-label">' + esc(label) + '</div><div class="x-q-track">' + emptyText('无分位数据') + '</div></div>';
    var max = qq.max != null && !isNaN(qq.max) ? Number(qq.max) : 100;
    function x(v) { return max > 0 ? Math.max(0, Math.min(100, Number(v) / max * 100)) : 0; }
    var marks = ['p10', 'p25', 'p50', 'p75', 'p90'].map(function (k) {
      if (qq[k] == null) return '';
      return '<div class="x-q-mark" style="left:' + x(qq[k]).toFixed(1) + '%"><i></i><span>' + dec(qq[k], 1) + '</span></div>';
    }).join('');
    return '<div class="x-quantile"><div class="x-q-label">' + esc(label) + '</div><div class="x-q-track">' + marks + '</div></div>';
  }
  function entScatterHtml(list) {
    var W = 720, H = 440, padL = 44, padR = 16, padT = 16, padB = 34;
    var sample = list.slice(0, 300);
    if (!sample.length) return emptyText('当前筛选无主体');
    function X(v) { return padL + (Math.max(0, Math.min(100, Number(v) || 0))) / 100 * (W - padL - padR); }
    function Y(v) { return padT + (1 - Math.max(0, Math.min(100, Number(v) || 0))) / 100 * (H - padT - padB); }
    var pts = sample.map(function (r) {
      if (r.oei == null || r.occ == null) return '';
      var name = r.name || r.__id;
      return '<circle class="x-dot" data-cid="' + esc(r.__id) + '" cx="' + X(r.oei).toFixed(1) + '" cy="' + Y(r.occ).toFixed(1) + '" r="5">' +
        '<title>' + esc(name + ' · OEI ' + dec(r.oei, 1) + ' · OCC ' + dec(r.occ, 1)) + '</title></circle>';
    }).join('');
    var grid = '';
    for (var g = 0; g <= 4; g++) {
      var val = g * 25, y = Y(val), x = X(val);
      grid += '<line class="gl" x1="' + padL + '" y1="' + y.toFixed(1) + '" x2="' + (W - padR) + '" y2="' + y.toFixed(1) + '"/>' +
        '<line class="gl" x1="' + x.toFixed(1) + '" y1="' + padT + '" x2="' + x.toFixed(1) + '" y2="' + (H - padB) + '"/>' +
        '<text class="axis" x="' + (padL - 6) + '" y="' + (y + 3).toFixed(1) + '" text-anchor="end">' + val + '</text>' +
        '<text class="axis" x="' + x.toFixed(1) + '" y="' + (H - 10) + '" text-anchor="middle">' + val + '</text>';
    }
    return '<svg class="chart" viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="OEI × OCC 四象限散点">' + grid + pts + '</svg>';
  }
  function renderEnterprise(view) {
    var ent = entPayload();
    if (!ent) {
      view.innerHTML = '<div class="panel error"><b>快照中缺少出海意愿数据（enterprise）</b><p>请先运行 <code>python -m 数据分析模块.app export</code> 重新生成 v4 快照。</p></div>';
      return;
    }
    var sum = ent.summary || {}, method = ent.method || {}, qq = sum.quantiles || {};
    var counts = sum.counts || {};
    var list = entFiltered();
    var stratOpts = [['', '全部战略分类']].concat(entOptions(entList(), 'strategy'));
    var indOpts = [['', '全部行业']].concat(entOptions(entList(), 'industry_l1'));
    var provOpts = [['', '全部地区']].concat(entOptions(entList(), 'province'));
    var sortOpts = [['oei', '按 OEI 意愿'], ['odr', '按 ODR 需求'], ['occ', '按 OCC 合规']];

    var kpis = [
      { label: '评分主体数', value: sum.n, note: '可 join 到 company_360 的 A 股主体', src: 'enterprise.rows' },
      { label: '战略分类数', value: (sum.strategy || []).length, note: '规则可解释的六档分类', src: 'summary.strategy' },
      { label: '有境外收入主体', value: counts.with_overseas_revenue, note: '定期报告分地区收入披露', src: 'summary.counts' },
      { label: 'OEI 中位数', value: (qq.oei || {}).p50, unit: '分', note: '全体评分主体 50 分位', src: 'summary.quantiles.oei' },
      { label: 'OEI P90', value: (qq.oei || {}).p90, unit: '分', note: '高意愿主体刻度', src: 'summary.quantiles.oei' }
    ].map(kpiCard).join('');

    var stratMax = Math.max.apply(null, (sum.strategy || []).map(function (s) { return s.n || 0; }).concat([1]));
    var stratBars = (sum.strategy || []).map(function (s) {
      return '<div class="bar-row"><div class="bar-label" title="' + esc(s.name) + '"><b>' + esc(s.name) + '</b></div>' +
        '<div class="bar-track"><div class="bar-fill" style="width:' + Math.max(1.5, (s.n || 0) / stratMax * 100).toFixed(1) + '%"></div></div>' +
        '<div class="bar-val num">' + num(s.n) + '<span>' + pct(s.share, 1) + '</span></div></div>' +
        '<div class="x-bar-sub">OEI 均值 ' + dec(s.oei_mean, 1) + ' · ODR 均值 ' + dec(s.odr_mean, 1) + ' · OCC 均值 ' + dec(s.occ_mean, 1) + '</div>';
    }).join('');

    var slice = list.slice(0, 50);
    var rowsHtml = slice.map(function (r, i) {
      var nameHtml = companyLink(r.__id, r.name || r.__id);
      return '<tr><td class="num">' + (i + 1) + '</td><td>' + nameHtml +
        '<div class="small muted">' + esc(r.industry_l1 || '—') + (r.province ? ' · ' + esc(r.province) : '') + '</div></td>' +
        '<td>' + (r.strategy ? '<span class="tag stage">' + esc(r.strategy) + '</span>' : '—') + '</td>' +
        '<td class="num">' + dec(r.oei, 1) + '</td><td class="num">' + dec(r.odr, 1) + '</td>' +
        '<td class="num">' + dec(r.occ, 1) + '</td>' +
        '<td class="num">' + (r.overseas_ratio == null ? '—' : pct(r.overseas_ratio, 1)) + '</td></tr>';
    }).join('');
    if (!slice.length) rowsHtml = '<tr><td colspan="7" class="muted">无匹配主体，请调整筛选条件。</td></tr>';

    var val = sum.validation || {};
    var odrLevels = method.odr_levels || {}, occTiers = method.occ_tiers || {};
    var html = '<div class="kpi-grid">' + kpis + '</div>';
    html += '<div class="grid grid-2" style="margin-top:16px">';
    html += '<div class="panel"><div class="panel-head"><h3 class="panel-title">战略分类分布</h3><span class="panel-sub">六档规则分类 · 条数 / 占比 / 各档均值</span></div><div class="bars">' + stratBars + '</div></div>';
    html += '<div class="panel"><div class="panel-head"><h3 class="panel-title">OEI / ODR / OCC 分位刻度</h3><span class="panel-sub">p10 · p25 · p50 · p75 · p90（由 rows 现算）</span></div>' +
      quantileBar('OEI 出海意愿', qq.oei) + quantileBar('ODR 需求强度', qq.odr) + quantileBar('OCC 合规信用', qq.occ) + '</div>';
    html += '</div>';

    html += '<div class="panel"><div class="filterbar">' +
      '<input type="search" id="entQ" placeholder="搜索企业名称 / company_id…" value="' + esc(entState.q) + '">' +
      '<select id="entStrategy">' + selOpts(stratOpts, entState.strategy) + '</select>' +
      '<select id="entIndustry">' + selOpts(indOpts, entState.industry) + '</select>' +
      '<select id="entProvince">' + selOpts(provOpts, entState.province) + '</select>' +
      '<select id="entSort">' + selOpts(sortOpts, entState.sort) + '</select>' +
      '</div><div class="result-line"><span>匹配 <b class="num">' + num(list.length) + '</b> 家主体 · 榜单展示前 ' + slice.length + ' 家</span><span class="muted">点击企业名称进入 360 详情</span></div>' +
      '<div class="table-wrap"><table class="data"><thead><tr><th>#</th><th>企业</th><th>战略分类</th><th class="num">OEI</th><th class="num">ODR</th><th class="num">OCC</th><th class="num">境外占比</th></tr></thead><tbody>' + rowsHtml + '</tbody></table></div></div>';

    html += '<div class="panel"><div class="panel-head"><h3 class="panel-title">意愿 × 信用 · 四象限散点</h3><span class="panel-sub">x = OEI 出海意愿 · y = OCC 合规信用 · 取当前筛选前 300 家</span></div>' + entScatterHtml(list) +
      '<div class="small muted" style="margin-top:6px">气泡为主体样本；点击气泡进入企业 360。OCC 分档：A ≥70 · B 55–70 · C 40–55 · D &lt;40。</div></div>';

    html += '<div class="panel"><div class="panel-head"><h3 class="panel-title">口径与收敛效度</h3><span class="panel-sub">AUC 为弱到中等区分度检验，不是违约或出海预测模型</span></div>' +
      '<table class="data compact"><thead><tr><th>检验口径</th><th class="num">AUC</th><th class="num">阳性样本</th></tr></thead><tbody>' +
      '<tr><td>剔除收入暴露后，对境外收入占比 ≥10% 的区分</td><td class="num">' + dec(val.auc_norev_vs_overseas_ratio10pct, 3) + '</td><td class="num">' + num(val.positives_ratio10) + '</td></tr>' +
      '<tr><td>剔除行为信号后，对已有境外主体信号的区分</td><td class="num">' + dec(val.auc_nobeh_vs_has_overseas_signal, 3) + '</td><td class="num">' + num(val.positives_signal) + '</td></tr>' +
      '<tr><td>剔除落地公告后，对已有投资文档的区分</td><td class="num">' + dec(val.auc_nodeal_vs_has_inv_doc, 3) + '</td><td class="num">' + num(val.positives_inv_doc) + '</td></tr>' +
      '</tbody></table>' +
      '<div class="callout" style="margin-top:10px">评分规则：' + esc(method.strategy_rule || '—') + '</div>' +
      '<div class="small muted" style="margin-top:8px">ODR 档位：' + Object.keys(odrLevels).map(function (k) { return esc(k) + ' ' + esc(odrLevels[k]); }).join(' · ') +
      '；OCC 档位：' + Object.keys(occTiers).map(function (k) { return esc(k) + ' ' + esc(occTiers[k]); }).join(' · ') +
      '。OEI 为规则启发式分项加总，仅用于出海意愿分层与优先级排序，不构成信用、授信或违约判断。</div></div>';

    view.innerHTML = html;

    $('#entQ').addEventListener('input', debounce(function (e) { entState.q = e.target.value.trim(); renderEnterprise(view); }, 140));
    [['entStrategy', 'strategy'], ['entIndustry', 'industry'], ['entProvince', 'province'], ['entSort', 'sort']].forEach(function (pair) {
      $('#' + pair[0]).addEventListener('change', function (e) { entState[pair[1]] = e.target.value; renderEnterprise(view); });
    });
    if (entState.viewClick) view.removeEventListener('click', entState.viewClick);
    entState.viewClick = function (ev) {
      var dot = ev.target.closest ? ev.target.closest('[data-cid]') : null;
      if (dot) location.hash = '#/company/' + encodeURIComponent(dot.dataset.cid);
    };
    view.addEventListener('click', entState.viewClick);
  }

  // ------------------------------------------------------------ 09 FLOWS
  var flowState = { sel: null, items: {}, viewClick: null };
  function flowPct(v) { return (v == null || isNaN(v)) ? '—' : (Number(v) > 0 ? '+' : '') + Number(v).toFixed(1) + '%'; }
  function sparklineHtml(series, keys, labels) {
    if (!series || !series.length) return emptyText('暂无月度序列');
    var W = 720, H = 150, padL = 40, padR = 12, padT = 10, padB = 24;
    var all = [];
    series.forEach(function (s) { keys.forEach(function (k) { if (s[k] != null && !isNaN(s[k])) all.push(Number(s[k])); }); });
    var max = Math.max.apply(null, all.concat([1])), min = Math.min.apply(null, all.concat([0]));
    function X(i) { return padL + (series.length <= 1 ? 0 : i * (W - padL - padR) / (series.length - 1)); }
    function Y(v) { return padT + (H - padT - padB) * (1 - (v - min) / (max - min || 1)); }
    var colors = ['#0e7c66', '#b0432f', '#1d4e89'];
    var lines = keys.map(function (k, ki) {
      var pts = series.map(function (s, i) { if (s[k] == null || isNaN(s[k])) return null; return X(i).toFixed(1) + ',' + Y(Number(s[k])).toFixed(1); }).filter(Boolean).join(' L');
      return pts ? '<path class="poly" style="stroke:' + colors[ki % 3] + '" d="M' + pts + '"/>' : '';
    }).join('');
    var xl = '', step = Math.max(1, Math.ceil(series.length / 7));
    series.forEach(function (s, i) { if (i % step === 0 || i === series.length - 1) xl += '<text class="axis" x="' + X(i).toFixed(1) + '" y="' + (H - 8) + '" text-anchor="middle">' + esc(s.ym) + '</text>'; });
    var legend = labels.map(function (l, ki) { return '<span class="mp-flow-legend"><i style="background:' + colors[ki % 3] + '"></i>' + esc(l) + '</span>'; }).join('');
    return '<div class="x-spark">' + legend + '<svg class="chart" viewBox="0 0 ' + W + ' ' + H + '">' + lines + xl + '</svg></div>';
  }
  function flowDetailHtml(kind, item) {
    if (!item) return '<div class="mp-detail-empty">点击上方条目查看明细</div>';
    var rows = [], title = '';
    if (kind === 'chk') {
      title = item.name || '咽喉异动';
      rows = [['所在地区', item.country], ['日期', item.date], ['当日通行（艘）', num(item.total)], ['集装箱（TEU）', num(item.container)], ['变动幅度', flowPct(item.change_pct)], ['z-score', dec(item.zscore, 2)]];
    } else if (kind === 'region') {
      title = item.region || '跨境收支地区';
      rows = [['收入（亿美元）', num(item.income)], ['支出（亿美元）', num(item.expenditure)], ['收支差额（亿美元）', num(item.balance)], ['收入同比', item.income_yoy_pct == null ? '—' : signedPct(item.income_yoy_pct, 1)]];
    } else if (kind === 'settle') {
      title = item.region || '结售汇分地区';
      rows = [['结汇（亿美元）', num(item.settle)], ['售汇（亿美元）', num(item.sell)], ['差额（亿美元）', num(item.balance)]];
    } else if (kind === 'fx') {
      title = item.currency || '主要货币';
      rows = [['人民币汇率（CNY/单位）', dec(item.cny_per_unit, 4)], ['近一年涨跌', item.change_1y_pct == null ? '—' : signedPct(item.change_1y_pct, 1)]];
    } else if (kind === 'shibor') {
      title = 'SHIBOR · ' + (item.tenor || '—');
      rows = [['期限', item.tenor], ['利率（%）', dec(item.rate_pct, 2)], ['日期', item.date]];
    } else if (kind === 'lpr') {
      title = 'LPR · ' + (item.tenor || '—');
      rows = [['期限', item.tenor], ['利率（%）', dec(item.rate_pct, 2)], ['日期', item.date]];
    } else if (kind === 'sofr') {
      title = 'SOFR';
      rows = [['利率（%）', dec(item.rate_pct, 2)], ['日期', item.date]];
    } else if (kind === 'odi') {
      title = item.country || 'ODI 目的地';
      rows = [['事件数', num(item.events)], ['金额下限（USD）', fmtUsd(item.amount_usd_low)], ['金额上限（USD）', fmtUsd(item.amount_usd_high)]];
    } else if (kind === 'country') {
      title = item.host_country || '信息流国别';
      rows = [['涉及主体数', num(item.companies)], ['事件数', num(item.events)]];
    } else if (kind === 'policy') {
      title = item.name || item.policy_key || '政策状态';
      rows = [['政策键', item.policy_key], ['状态代码', item.current_code], ['状态标签', item.current_label], ['监管主体', item.regulator]];
    }
    var html = '<div class="mp-detail"><div class="mp-detail-head"><b>' + esc(title) + '</b></div><div class="mp-detail-grid">' + rows.map(function (r) {
      return '<div><span>' + esc(r[0]) + '</span><b>' + esc(r[1]) + '</b></div>';
    }).join('') + '</div></div>';
    return html;
  }
  function flowRouteRows(routes) {
    if (!routes || !routes.length) return emptyText('暂无分航线运价');
    var max = Math.max.apply(null, routes.map(function (r) { return r.value || 0; }).concat([1]));
    return '<div class="hbar-list">' + routes.map(function (r) {
      var chg = r.change;
      var cls = chg > 0 ? 'up' : chg < 0 ? 'down' : '';
      return '<div class="hbar"><span class="name" title="' + esc(r.route) + '">' + esc(r.route) + '</span>' +
        '<div class="track"><div class="fill" style="width:' + Math.max(1.5, (r.value || 0) / max * 100).toFixed(1) + '%"></div></div>' +
        '<span class="val">' + dec(r.value, 1) + ' <em class="' + cls + '">' + (chg == null ? '' : (chg > 0 ? '+' : '') + dec(chg, 1) + '%') + '</em></span></div>';
    }).join('') + '</div>';
  }
  function flowRegionRows(regions, kind) {
    if (!regions || !regions.length) return emptyText('暂无分地区数据');
    var max = Math.max.apply(null, regions.map(function (r) { return Math.abs(r.income || r.settle || 0) + Math.abs(r.expenditure || r.sell || 0); }).concat([1]));
    var incKey = kind === 'settle' ? 'settle' : 'income';
    var expKey = kind === 'settle' ? 'sell' : 'expenditure';
    return '<div class="x-bi-list">' + regions.map(function (r, i) {
      var inc = Math.abs(r[incKey] || 0), exp = Math.abs(r[expKey] || 0);
      var incW = max > 0 ? inc / max * 50 : 0, expW = max > 0 ? exp / max * 50 : 0;
      var label = kind === 'settle' ? r.region : r.region;
      return '<button type="button" class="x-bi-row" data-fkind="' + (kind === 'settle' ? 'settle' : 'region') + '" data-fid="' + i + '">' +
        '<span class="x-bi-label">' + esc(label) + '</span>' +
        '<span class="x-bi-side"><i class="x-bi-inc" style="width:' + incW.toFixed(1) + '%"></i><b>' + num(r[incKey]) + '</b></span>' +
        '<span class="x-bi-side"><i class="x-bi-exp" style="width:' + expW.toFixed(1) + '%"></i><b>' + num(r[expKey]) + '</b></span>' +
        '<span class="x-bi-bal">差额 ' + num(r.balance) + '</span></button>';
    }).join('') + '</div>';
  }
  function renderFlows(view) {
    var flows = V4.snap && V4.snap.flows;
    if (!flows) {
      view.innerHTML = '<div class="panel error"><b>快照中缺少三流数据（flows）</b><p>请先运行 <code>python -m 数据分析模块.app export</code> 重新生成 v4 快照。</p></div>';
      return;
    }
    var log = flows.logistics || {}, cap = flows.capital || {}, info = flows.info || {};
    var sum = log.summary || {}, cb = cap.crossborder || {}, fxSet = cap.fx_settlement || {}, fx = cap.fx || {}, rates = cap.rates || {}, odi = cap.odi || {};
    var odiRows = odi.by_country || [];
    var infoCountries = info.country_pivot || [];
    var policy = info.policy || {}, states = policy.states || [], recent = policy.recent || [];
    var tenders = info.tenders || {}, tenderRows = (tenders.by_country || []).slice().sort(function (a, b) { return (b.n || 0) - (a.n || 0); });

    var chkSorted = (log.chokepoints || []).slice().sort(function (a, b) { return Math.abs(b.change_pct || 0) - Math.abs(a.change_pct || 0); });
    flowState.items = { chk: chkSorted, region: cb.regions || [], settle: fxSet.regions || [], fx: fx.majors || [], shibor: rates.shibor || [], lpr: rates.lpr || [], sofr: [rates.sofr].filter(Boolean), odi: odiRows, country: infoCountries, policy: states };
    flowState.sel = null;

    var logKpis = [
      { label: '港口', value: sum.ports_total, note: '快照覆盖港口', src: 'logistics.summary' },
      { label: '海上咽喉', value: sum.chokepoints_total, note: '要道监测条目', src: 'logistics.summary' },
      { label: 'CCFI 运价指数', value: sum.ccfi, note: '最新期 ' + esc(sum.freight_period || '—'), src: 'logistics.summary' },
      { label: 'SCFI 运价指数', value: sum.scfi, note: '最新期 ' + esc(sum.freight_period || '—'), src: 'logistics.summary' },
      { label: '到港艘次', value: sum.port_calls_total, note: '快照到港统计', src: 'logistics.summary' }
    ].map(kpiCard).join('');

    var chkRows = chkSorted.map(function (c, i) {
      var chg = c.change_pct, cls = chg > 0 ? 'up' : chg < 0 ? 'down' : '';
      return '<button type="button" class="x-flow-row" data-fkind="chk" data-fid="' + i + '">' +
        '<span class="x-flow-main"><b>' + esc(c.name) + '</b><small>' + esc(c.country || '—') + ' · ' + esc(c.date || '—') + ' · 当日 ' + num(c.total) + ' 艘</small></span>' +
        '<span class="x-flow-chg ' + cls + '">' + flowPct(chg) + '</span></button>';
    }).join('') || emptyText('暂无咽喉异动');

    var fxRows = (fx.majors || []).map(function (m) {
      var chg = m.change_1y_pct, cls = chg > 0 ? 'up' : chg < 0 ? 'down' : '';
      return '<tr><td>' + esc(m.currency) + '</td><td class="num">' + dec(m.cny_per_unit, 4) + '</td><td class="num ' + cls + '">' + (chg == null ? '—' : signedPct(chg, 1)) + '</td></tr>';
    }).join('') || '<tr><td colspan="3" class="muted">暂无主要货币汇率</td></tr>';

    var shiborRows = (rates.shibor || []).map(function (r) {
      return '<tr><td>' + esc(r.tenor) + '</td><td class="num">' + dec(r.rate_pct, 2) + '</td><td class="num small">' + esc(r.date || '—') + '</td></tr>';
    }).join('');
    var lprRows = (rates.lpr || []).map(function (r) {
      return '<tr><td>' + esc(r.tenor) + '</td><td class="num">' + dec(r.rate_pct, 2) + '</td><td class="num small">' + esc(r.date || '—') + '</td></tr>';
    }).join('');
    var sofrRow = rates.sofr || null;

    var cbItemHtml = (cb.items || []).map(function (it) {
      return '<tr><td>' + esc(it.item) + '</td><td class="num">' + num(it.income) + '</td><td class="num">' + num(it.expenditure) + '</td><td class="num">' + num(it.balance) + '</td></tr>';
    }).join('') || '<tr><td colspan="4" class="muted">暂无项目结构</td></tr>';
    var fxItemHtml = (fxSet.items || []).map(function (it) {
      return '<tr><td>' + esc(it.item) + '</td><td class="num">' + num(it.settle) + '</td><td class="num">' + num(it.sell) + '</td><td class="num">' + num(it.balance) + '</td></tr>';
    }).join('') || '<tr><td colspan="4" class="muted">暂无项目结构</td></tr>';

    var odiHtml = odiRows.slice(0, 12).map(function (o, i) {
      return '<button type="button" class="x-flow-row" data-fkind="odi" data-fid="' + i + '">' +
        '<span class="x-flow-main"><b>' + esc(o.country) + '</b><small>事件 ' + num(o.events) + ' 起 · 金额 ' + fmtUsd(o.amount_usd_low) + ' – ' + fmtUsd(o.amount_usd_high) + '</small></span>' +
        '<span class="x-flow-chg">' + num(o.events) + '</span></button>';
    }).join('');
    if (odi.undisclosed && odi.undisclosed.events) odiHtml += '<div class="small muted" style="padding:4px 6px">未披露目的地：事件 ' + num(odi.undisclosed.events) + ' 起</div>';

    var countryHtml = infoCountries.slice(0, 12).map(function (c, i) {
      return '<button type="button" class="x-flow-row" data-fkind="country" data-fid="' + i + '">' +
        '<span class="x-flow-main"><b>' + esc(c.host_country) + '</b><small>主体 ' + num(c.companies) + ' 家 · 事件 ' + num(c.events) + ' 起</small></span>' +
        '<span class="x-flow-chg">' + num(c.events) + '</span></button>';
    }).join('') || emptyText('暂无国别分布');

    var policyHtml = states.map(function (p, i) {
      return '<button type="button" class="x-flow-row" data-fkind="policy" data-fid="' + i + '">' +
        '<span class="x-flow-main"><b>' + esc(p.name) + '</b><small>' + esc(p.policy_key || '') + ' · ' + esc(p.regulator || '—') + '</small></span>' +
        '<span class="tag plain">' + esc(p.current_label || p.current_code || '—') + '</span></button>';
    }).join('') || emptyText('暂无政策状态');

    var tenderHtml = tenderRows.slice(0, 10).map(function (t) {
      return '<div class="hbar"><span class="name" title="' + esc(t.country) + '">' + esc(t.country) + '</span>' +
        '<div class="track"><div class="fill" style="width:' + Math.max(1.5, (t.n || 0) / Math.max(1, tenderRows[0] ? tenderRows[0].n : 1) * 100).toFixed(1) + '%"></div></div>' +
        '<span class="val">' + num(t.n) + '</span></div>';
    }).join('') || emptyText('暂无招标国别');

    var recentHtml = recent.map(function (p) {
      var url = safeHref(p.url);
      return '<tr><td class="wrap">' + esc(p.title) + '</td><td><span class="tag plain">' + esc(p.category || '—') + '</span></td><td>' + esc(p.issuer || '—') + '</td><td class="num small">' + esc(p.pub_date || '—') + '</td><td>' + (url ? '<a class="small" href="' + esc(url) + '" target="_blank" rel="noopener">原文 ↗</a>' : '—') + '</td></tr>';
    }).join('') || '<tr><td colspan="5" class="muted">暂无近期政策</td></tr>';

    var html = '<div class="kpi-grid small">' + logKpis + '</div>';

    // 物流
    html += '<div class="panel" style="margin-top:16px"><div class="panel-head"><h3 class="panel-title">物流 · 港口 / 咽喉 / 运价</h3><span class="panel-sub">来自港航快照 · <a href="#/ports">进入港航地图 →</a></span></div>';
    html += '<div class="grid grid-2"><div><div class="panel-sub" style="margin-bottom:6px">CCFI 分航线（最新期 ' + esc(sum.freight_period || '—') + '）</div>' + flowRouteRows(log.freight_routes) + '</div>' +
      '<div><div class="panel-sub" style="margin-bottom:6px">咽喉异动（按变动幅度排序，点击展开明细）</div><div class="x-flow-list">' + chkRows + '</div></div></div></div>';

    // 资金流
    html += '<div class="panel"><div class="panel-head"><h3 class="panel-title">资金流 · 跨境收支 / 结售汇 / 汇率利率 / ODI</h3><span class="panel-sub">SAFE 口径 · 最新期 ' + esc(cb.period || '—') + ' · 结售汇累计 ' + esc(fxSet.period || '—') + '</span></div>';
    html += '<div class="grid grid-2"><div><div class="panel-sub" style="margin-bottom:6px">分地区跨境收支 TOP 12（左：收入 · 右：支出，亿美元）</div>' + flowRegionRows(cb.regions, 'crossborder') + '</div>' +
      '<div><div class="panel-sub" style="margin-bottom:6px">全国月度收支序列（收入 / 支出 / 差额）</div>' + sparklineHtml(cb.series, ['income', 'expenditure', 'balance'], ['收入', '支出', '差额']) + '</div></div>';
    html += '<div class="grid grid-2" style="margin-top:12px"><div><div class="panel-sub" style="margin-bottom:6px">结售汇分地区（结汇 / 售汇，亿美元）</div>' + flowRegionRows(fxSet.regions, 'settle') + '</div>' +
      '<div><div class="panel-sub" style="margin-bottom:6px">主要货币汇率（截至 ' + esc(fx.date || '—') + '）</div>' +
      '<div class="table-wrap"><table class="data compact"><thead><tr><th>货币</th><th class="num">CNY/单位</th><th class="num">近一年</th></tr></thead><tbody>' + fxRows + '</tbody></table></div></div></div>';
    html += '<div class="grid grid-2" style="margin-top:12px"><div><div class="panel-sub" style="margin-bottom:6px">跨境项目结构（全国合计，亿美元）</div>' +
      '<div class="table-wrap"><table class="data compact"><thead><tr><th>项目</th><th class="num">收入</th><th class="num">支出</th><th class="num">差额</th></tr></thead><tbody>' + cbItemHtml + '</tbody></table></div></div>' +
      '<div><div class="panel-sub" style="margin-bottom:6px">结售汇项目结构（累计，亿美元）</div>' +
      '<div class="table-wrap"><table class="data compact"><thead><tr><th>项目</th><th class="num">结汇</th><th class="num">售汇</th><th class="num">差额</th></tr></thead><tbody>' + fxItemHtml + '</tbody></table></div></div></div>';
    html += '<div class="grid grid-3" style="margin-top:12px">';
    html += '<div><div class="panel-sub" style="margin-bottom:6px">SHIBOR 期限结构</div><div class="table-wrap"><table class="data compact"><tbody>' + shiborRows + '</tbody></table></div></div>';
    html += '<div><div class="panel-sub" style="margin-bottom:6px">LPR / SOFR</div><div class="table-wrap"><table class="data compact"><tbody>' + lprRows +
      (sofrRow ? '<tr><td>SOFR</td><td class="num">' + dec(sofrRow.rate_pct, 2) + '</td><td class="num small">' + esc(sofrRow.date || '—') + '</td></tr>' : '') + '</tbody></table></div>' +
      (rates.cn_us_spread_3m_pct != null ? '<div class="small muted" style="margin-top:4px">中美 3M 利差（SHIBOR − SOFR）：' + dec(rates.cn_us_spread_3m_pct, 2) + ' pct</div>' : '') + '</div>';
    html += '<div><div class="panel-sub" style="margin-bottom:6px">ODI 目的地 TOP 12（事件 ' + num(odi.total_events) + ' 起）</div><div class="x-flow-list">' + odiHtml + '</div></div>';
    html += '</div></div>';

    // 信息流
    html += '<div class="panel"><div class="panel-head"><h3 class="panel-title">信息流 · 事件 / 国别 / 政策 / 招标</h3><span class="panel-sub">统一出海事件与公开政策招标记录</span></div>';
    html += '<div class="grid grid-2"><div><div class="panel-sub" style="margin-bottom:6px">月度事件分布</div>' + monthlyChartHtml(info.timeline_monthly) + '</div>' +
      '<div><div class="panel-sub" style="margin-bottom:6px">事件类型构成</div>' + (info.signal_mix && info.signal_mix.length ? hbarList(info.signal_mix, 'event_subtype', 'n', function (x) { return x.event_type || ''; }) : emptyText('暂无类型构成')) + '</div></div>';
    html += '<div class="grid grid-2" style="margin-top:12px"><div><div class="panel-sub" style="margin-bottom:6px">国别分布 TOP 12（点击展开）</div><div class="x-flow-list">' + countryHtml + '</div></div>' +
      '<div><div class="panel-sub" style="margin-bottom:6px">政策监管状态（点击展开）</div><div class="x-flow-list">' + policyHtml + '</div></div></div>';
    html += '<div class="grid grid-2" style="margin-top:12px"><div><div class="panel-sub" style="margin-bottom:6px">招标记录国别 TOP 10（总量 ' + num(tenders.total) + '）</div><div class="hbar-list">' + tenderHtml + '</div></div>' +
      '<div><div class="panel-sub" style="margin-bottom:6px">近期政策动态</div><div class="table-wrap"><table class="data compact"><thead><tr><th>标题</th><th>类别</th><th>发布方</th><th>日期</th><th>原文</th></tr></thead><tbody>' + recentHtml + '</tbody></table></div></div></div>';
    html += '</div>';

    var notes = flows.notes || [];
    if (notes.length) html += '<div class="panel"><div class="mp-note"><div class="mp-note-title">口径注记</div><ul>' + notes.map(function (n) { return '<li>' + esc(n) + '</li>'; }).join('') + '</ul></div></div>';

    html += '<div id="flowDetail"></div>';
    view.innerHTML = html;

    if (flowState.viewClick) view.removeEventListener('click', flowState.viewClick);
    flowState.viewClick = function (ev) {
      var row = ev.target.closest ? ev.target.closest('[data-fkind]') : null;
      if (!row) return;
      var kind = row.dataset.fkind, list = flowState.items[kind] || [];
      var item = list[Number(row.dataset.fid)] || null;
      flowState.sel = { kind: kind, item: item };
      var box = $('#flowDetail');
      if (box) box.innerHTML = flowDetailHtml(kind, item);
    };
    view.addEventListener('click', flowState.viewClick);
  }

  // ------------------------------------------------------------ 10 CHAIN
  var chainState = { key: '', node: '', viewClick: null };
  function chainPayload() { return (V4.snap && V4.snap.supply_chain) || null; }
  function chainList() { var sc = chainPayload(); return (sc && sc.commodities) || []; }
  function chainCurrent() {
    var list = chainList();
    if (!chainState.key) chainState.key = list.length ? list[0].key : '';
    for (var i = 0; i < list.length; i++) if (list[i].key === chainState.key) return list[i];
    return null;
  }
  function chainNodes(c) {
    var res = (c.import_partners || []).slice(0, 6);
    var ports = (c.logistics && c.logistics.partner_ports) || [];
    var inds = c.industries || [];
    return [
      { id: 'resource', title: '上游 · 资源国', sub: '伙伴国 ' + res.length + ' 个', kind: 'resource' },
      { id: 'scale', title: '进口规模', sub: '同比 ' + (c.import_yoy_pct == null ? '—' : signedPct(c.import_yoy_pct, 1)), kind: 'scale' },
      { id: 'policy', title: '政策监管', sub: c.policy ? (c.policy.state_label || c.policy.name || '—') : '未匹配监管状态', kind: 'policy' },
      { id: 'logistics', title: '物流节点', sub: '代表港口 ' + ports.length + ' 个', kind: 'logistics' },
      { id: 'downstream', title: '下游 · 出口 / 行业', sub: '相关行业 ' + inds.length + ' 个', kind: 'downstream' }
    ];
  }
  function partnerBarHtml(partners, valueKey) {
    var max = Math.max.apply(null, (partners || []).map(function (p) { return p[valueKey] || 0; }).concat([1]));
    return '<div class="hbar-list">' + (partners || []).map(function (p) {
      return '<div class="hbar"><span class="name" title="' + esc(p.partner) + '">' + esc(p.partner) + '</span>' +
        '<div class="track"><div class="fill" style="width:' + Math.max(1.5, (p[valueKey] || 0) / max * 100).toFixed(1) + '%"></div></div>' +
        '<span class="val">' + fmtUsd(p[valueKey]) + '<span>' + pct(p.share, 1) + '</span></span></div>';
    }).join('') + '</div>';
  }
  function chainDetailHtml(c, kind) {
    if (!c) return '<div class="mp-detail-empty">选择上方商品后查看链条明细</div>';
    var html = '';
    if (kind === 'resource') {
      html += '<div class="panel-sub">进口伙伴国份额（中国视角 · 不含 World）</div>' + partnerBarHtml(c.import_partners, 'value_usd');
    } else if (kind === 'scale') {
      var uv = c.unit_value_usd_t || {}, price = c.price || {};
      html += '<table class="kv">' +
        kvRow('进口额（USD）', fmtUsd(c.import_usd)) +
        kvRow('进口额上年同期（USD）', fmtUsd(c.import_usd_prev)) +
        kvRow('进口同比', c.import_yoy_pct == null ? '—' : signedPct(c.import_yoy_pct, 1)) +
        kvRow('出口额（USD）', fmtUsd(c.export_usd)) +
        kvRow('出口同比', c.export_yoy_pct == null ? '—' : signedPct(c.export_yoy_pct, 1)) +
        kvRow('进口单价（USD/吨）', uv.import == null ? '—' : dec(uv.import, 2)) +
        kvRow('出口单价（USD/吨）', uv.export == null ? '—' : dec(uv.export, 2)) +
        kvRow('参考价格', price.series ? esc(price.series) + ' · ' + esc(price.unit || '') + ' · ' + esc(price.period || '—') + ' · ' + dec(price.value, 2) : '—') +
        kvRow('价格近一年涨跌', price.chg_12m_pct == null ? '—' : signedPct(price.chg_12m_pct, 1)) +
        '</table>';
    } else if (kind === 'policy') {
      var p = c.policy;
      html = p ? '<table class="kv">' + kvRow('政策名称', esc(p.name)) + kvRow('政策键', esc(p.policy_key)) + kvRow('状态代码', esc(p.state_code)) + kvRow('状态标签', esc(p.state_label)) + kvRow('监管主体', esc(p.regulator || '—')) + '</table>' : '<div class="muted small">该商品未匹配到 policy_state 监管记录。</div>';
    } else if (kind === 'logistics') {
      var ports = (c.logistics && c.logistics.partner_ports) || [];
      html += '<div class="panel-sub">伙伴国代表港口（按 vessel_total 取最高）</div><div class="table-wrap"><table class="data compact"><thead><tr><th>国家</th><th>港口</th><th class="num">到港艘次</th></tr></thead><tbody>' +
        ports.map(function (p) { return '<tr><td>' + esc(p.country || '—') + '</td><td>' + esc(p.port || '—') + '</td><td class="num">' + num(p.total) + '</td></tr>'; }).join('') +
        '</tbody></table></div>';
    } else if (kind === 'downstream') {
      var comps = c.companies || {}, top = comps.top_oei || [];
      html += '<div class="panel-sub">出口伙伴国</div>' + partnerBarHtml(c.export_partners, 'value_usd');
      html += '<div class="panel-sub" style="margin-top:10px">相关行业（规则映射）</div><div class="chips">' + (c.industries || []).map(function (i) { return '<span class="chip">' + esc(i) + '</span>'; }).join('') + '</div>';
      html += '<div class="panel-sub" style="margin-top:10px">相关主体 ' + num(comps.count) + ' 家 · OEI 前列' + (top.length ? '' : '（CSV 不可读，暂无 Top 名单）') + '</div>';
      if (top.length) html += '<div class="chips">' + top.map(function (t) {
        return '<span class="chip">' + companyLink(t.company_id, t.name || t.company_id) + ' · OEI ' + dec(t.oei, 1) + (t.strategy ? ' · ' + esc(t.strategy) : '') + ' · <a href="#/graph?id=' + encodeURIComponent(t.company_id) + '">图谱 →</a></span>';
      }).join('') + '</div>';
    }
    return '<div class="mp-detail">' + html + '</div>';
  }
  function renderChain(view) {
    var sc = chainPayload();
    if (!sc) {
      view.innerHTML = '<div class="panel error"><b>快照中缺少供应链链条数据（supply_chain）</b><p>请先运行 <code>python -m 数据分析模块.app export</code> 重新生成 v4 快照。</p></div>';
      return;
    }
    var list = chainList();
    if (!list.length) { view.innerHTML = '<div class="panel">暂无商品链条数据。</div>'; return; }
    var c = chainCurrent();
    var nodes = chainNodes(c);
    var sorted = list.slice().sort(function (a, b) { return (b.import_usd || 0) - (a.import_usd || 0); });
    var cmpMax = Math.max.apply(null, sorted.map(function (x) { return x.import_usd || 0; }).concat([1]));
    var cmpHtml = sorted.map(function (x) {
      var active = x.key === chainState.key;
      return '<button type="button" class="x-cmp-row' + (active ? ' active' : '') + '" data-key="' + esc(x.key) + '">' +
        '<span class="x-cmp-name">' + esc(x.name) + '</span>' +
        '<span class="x-cmp-track"><i style="width:' + Math.max(1.5, (x.import_usd || 0) / cmpMax * 100).toFixed(1) + '%"></i></span>' +
        '<span class="x-cmp-val">' + fmtUsd(x.import_usd) + '</span></button>';
    }).join('');
    var nodeHtml = nodes.map(function (n, i) {
      var active = n.id === chainState.node;
      return '<button type="button" class="x-node' + (active ? ' active' : '') + '" data-node="' + n.id + '">' +
        '<span class="x-node-title">' + esc(n.title) + '</span><span class="x-node-sub">' + esc(n.sub) + '</span></button>' +
        (i < nodes.length - 1 ? '<span class="x-chain-arrow">→</span>' : '');
    }).join('');
    var html = '<div class="panel"><div class="panel-head"><h3 class="panel-title">全球供应链链条 · ' + esc(c.name) + '</h3><span class="panel-sub">HS6：' + esc((c.hs6 || []).join(' / ') || '—') + '</span></div>';
    html += '<div class="x-chain">' + nodeHtml + '</div>';
    html += '<div id="chainDetail"></div></div>';
    html += '<div class="panel"><div class="panel-head"><h3 class="panel-title">全商品进口额对比</h3><span class="panel-sub">按进口规模排序 · 点击切换商品</span></div><div class="x-cmp-list">' + cmpHtml + '</div></div>';
    var notes = sc.notes || [];
    if (notes.length) html += '<div class="panel"><div class="mp-note"><div class="mp-note-title">口径注记</div><ul>' + notes.map(function (n) { return '<li>' + esc(n) + '</li>'; }).join('') + '</ul></div></div>';
    view.innerHTML = html;
    if (!chainState.node) chainState.node = 'resource';
    $('#chainDetail').innerHTML = chainDetailHtml(c, chainState.node);

    if (chainState.viewClick) view.removeEventListener('click', chainState.viewClick);
    chainState.viewClick = function (ev) {
      var nb = ev.target.closest ? ev.target.closest('[data-node]') : null;
      if (nb) {
        chainState.node = nb.dataset.node;
        var cur = chainCurrent();
        var box = $('#chainDetail'); if (box) box.innerHTML = chainDetailHtml(cur, chainState.node);
        $$('.x-node').forEach(function (x) { x.classList.toggle('active', x.dataset.node === chainState.node); });
        return;
      }
      var cb = ev.target.closest ? ev.target.closest('[data-key]') : null;
      if (cb) { chainState.key = cb.dataset.key; chainState.node = ''; renderChain(view); }
    };
    view.addEventListener('click', chainState.viewClick);
  }

  // ------------------------------------------------------------ 11 GRAPH
  var graphState = { cid: '', data: null, selected: null, relayout: 0, hostClick: null };
  var GRAPH_KIND_COLOR = { company: '#1d4e89', shareholder: '#8a6d1f', country: '#0e7c66', industry: '#5a4a8a' };
  function graphCandidates() {
    var ent = V4.snap && V4.snap.enterprise;
    if (!ent) return [];
    var rows = ent.rows || {};
    return (ent.top && ent.top.oei || []).map(function (id) { return { id: id, name: (rows[id] && rows[id].name) || id }; });
  }
  function layoutGraph(data) {
    var nodes = data.nodes || [], edges = data.edges || [];
    var W = 760, H = 520, cx = W / 2, cy = H / 2;
    var pos = {};
    nodes.forEach(function (n, i) {
      if (data.center && n.id === data.center.id) { pos[n.id] = { x: cx, y: cy }; return; }
      var a = 2 * Math.PI * Math.max(0, i - 1) / Math.max(1, nodes.length - 1);
      pos[n.id] = { x: cx + Math.cos(a) * 210, y: cy + Math.sin(a) * 150 };
    });
    for (var it = 0; it < 120; it++) {
      for (var i = 0; i < nodes.length; i++) {
        for (var j = 0; j < nodes.length; j++) {
          if (i === j) continue;
          var A = pos[nodes[i].id], B = pos[nodes[j].id];
          var dx = A.x - B.x, dy = A.y - B.y, d = Math.sqrt(dx * dx + dy * dy) || 1;
          if (d < 220) { var f = 1800 / d / d; A.x += dx / d * f; A.y += dy / d * f; }
        }
      }
      edges.forEach(function (e) {
        var A = pos[e.source], B = pos[e.target];
        if (!A || !B) return;
        var dx = B.x - A.x, dy = B.y - A.y, d = Math.sqrt(dx * dx + dy * dy) || 1;
        var f = (d - 150) * 0.02;
        A.x += dx / d * f; A.y += dy / d * f; B.x -= dx / d * f; B.y -= dy / d * f;
      });
      nodes.forEach(function (n) {
        if (data.center && n.id === data.center.id) return;
        pos[n.id].x = Math.max(50, Math.min(W - 50, pos[n.id].x));
        pos[n.id].y = Math.max(50, Math.min(H - 50, pos[n.id].y));
      });
    }
    return pos;
  }
  function graphSvg(data, pos) {
    var W = 760, H = 520;
    var edges = data.edges || [], nodes = data.nodes || [];
    var edgeEls = edges.map(function (e) {
      var A = pos[e.source], B = pos[e.target];
      if (!A || !B) return '';
      var mx = (A.x + B.x) / 2, my = (A.y + B.y) / 2;
      return '<line class="x-edge" x1="' + A.x + '" y1="' + A.y + '" x2="' + B.x + '" y2="' + B.y + '"/>' +
        '<text class="x-edge-label" x="' + mx + '" y="' + my + '" text-anchor="middle">' + esc(e.label || '') + '</text>';
    }).join('');
    var nodeEls = nodes.map(function (n) {
      var p = pos[n.id];
      if (!p) return '';
      var color = GRAPH_KIND_COLOR[n.kind] || GRAPH_KIND_COLOR.company;
      var isCenter = data.center && n.id === data.center.id;
      var r = isCenter ? 16 : 10;
      var label = (n.label || '').slice(0, 14);
      return '<g class="x-node" data-gid="' + esc(n.id) + '">' +
        '<circle cx="' + p.x + '" cy="' + p.y + '" r="' + r + '" fill="' + color + '" stroke="#fff" stroke-width="2"/>' +
        '<text class="x-node-label" x="' + p.x + '" y="' + (p.y - r - 6) + '" text-anchor="middle">' + esc(label) + '</text></g>';
    }).join('');
    return '<svg class="x-svg" viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="企业关联图谱">' + edgeEls + nodeEls + '</svg>';
  }
  function graphDetailHtml(node) {
    if (!node) return '<div class="mp-detail-empty">点击图谱节点查看关联明细；点击空白处重置选择。</div>';
    var d = node.detail || {};
    var rows = (d.rows || []).map(function (r) { return '<tr><td class="k">' + esc(r[0]) + '</td><td>' + esc(r[1]) + '</td></tr>'; }).join('');
    var link = node.link ? '<p><a class="btn primary" href="' + esc(node.link) + '">打开企业 360 →</a></p>' : '';
    return '<div class="mp-detail"><div class="mp-detail-head"><b>' + esc(d.title || node.label || node.id) + '</b>' + (node.sub ? '<div class="mp-detail-sub">' + esc(node.sub) + '</div>' : '') + '</div>' +
      '<table class="kv">' + rows + '</table>' + link + '</div>';
  }
  function renderGraphHost() {
    var host = $('#graphHost');
    if (!host) return;
    var data = graphState.data;
    if (!data) {
      host.innerHTML = '<div class="callout warn">离线快照未包含关联图谱数据。请通过 serve API 访问 <code>/api/v4/graph/company/&lt;id&gt;</code>；若本地已启动服务，切换公司后将自动加载。</div>';
      return;
    }
    var pos = layoutGraph(data);
    var stats = data.stats || {};
    var statChips = Object.keys(stats).map(function (k) { return '<span class="chip">' + esc(k) + ' · <b class="num">' + num(stats[k]) + '</b></span>'; }).join('');
    var legend = Object.keys(GRAPH_KIND_COLOR).map(function (k) { return '<span class="legend-item"><span class="legend-swatch" style="background:' + GRAPH_KIND_COLOR[k] + '"></span>' + esc(k) + '</span>'; }).join('');
    var notes = (data.notes || []).map(function (n) { return '<li>' + esc(n) + '</li>'; }).join('');
    host.innerHTML = '<div class="x-graph-layout"><div class="x-svg-wrap">' + graphSvg(data, pos) + '</div>' +
      '<aside class="x-graph-side"><div id="graphDetail">' + graphDetailHtml(graphState.selected) + '</div>' +
      '<div class="panel-sub" style="margin:10px 0 6px">关联统计</div><div class="chips">' + statChips + '</div>' +
      '<div class="panel-sub" style="margin:10px 0 6px">图例</div><div class="legend">' + legend + '</div>' +
      (notes ? '<div class="mp-note" style="margin-top:10px"><div class="mp-note-title">说明</div><ul>' + notes + '</ul></div>' : '') +
      '</aside></div>';
    if (graphState.hostClick) host.removeEventListener('click', graphState.hostClick);
    graphState.hostClick = function (ev) {
      var g = ev.target.closest ? ev.target.closest('[data-gid]') : null;
      if (g) {
        var node = (data.nodes || []).filter(function (n) { return n.id === g.dataset.gid; })[0] || null;
        graphState.selected = node;
        var box = $('#graphDetail'); if (box) box.innerHTML = graphDetailHtml(node);
      } else {
        graphState.selected = null;
        var box2 = $('#graphDetail'); if (box2) box2.innerHTML = graphDetailHtml(null);
      }
    };
    host.addEventListener('click', graphState.hostClick);
  }
  function loadGraph(cid) {
    graphState.cid = cid; graphState.selected = null;
    var host = $('#graphHost');
    if (!host) return;
    if (!V4.api) { graphState.data = null; renderGraphHost(); return; }
    host.innerHTML = '<div class="loading">正在加载关联图谱 …</div>';
    fetch('/api/v4/graph/company/' + encodeURIComponent(cid) + '?limit=12', { cache: 'no-store' })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (d) { graphState.data = d; renderGraphHost(); })
      .catch(function () { graphState.data = null; renderGraphHost(); });
  }
  function renderGraph(view, r) {
    var candidates = graphCandidates();
    var initId = (r.query && r.query.id) || (candidates[0] && candidates[0].id) || '';
    graphState.data = null; graphState.selected = null; graphState.cid = initId;
    var opts = candidates.map(function (c) { return '<option value="' + esc(c.id) + '"' + (c.id === initId ? ' selected' : '') + '>' + esc(c.name) + '</option>'; }).join('');
    var html = '<div class="panel"><div class="filterbar">' +
      '<select id="gSelect">' + opts + '</select>' +
      '<input type="search" id="gQ" placeholder="搜索候选企业…">' +
      '<button type="button" class="btn" id="gRelayout">重新布局</button>' +
      '<span class="muted small">候选来自 enterprise.top.oei 前 50 · 离线快照需通过 serve API 查看</span>' +
      '</div><div id="graphHost"></div></div>';
    view.innerHTML = html;
    if (initId) loadGraph(initId); else renderGraphHost();
    $('#gSelect').addEventListener('change', function (e) { loadGraph(e.target.value); });
    $('#gQ').addEventListener('input', debounce(function (e) {
      var q = e.target.value.trim().toLowerCase();
      var sel = $('#gSelect');
      if (!sel) return;
      sel.innerHTML = candidates.filter(function (c) { return !q || (c.name || '').toLowerCase().indexOf(q) >= 0; }).map(function (c) { return '<option value="' + esc(c.id) + '">' + esc(c.name) + '</option>'; }).join('');
      if (sel.options.length) loadGraph(sel.options[0].value);
    }, 160));
    $('#gRelayout').addEventListener('click', function () { graphState.relayout++; renderGraphHost(); });
  }

  // ------------------------------------------------------------ init
  document.addEventListener('click', function (ev) {
    var btn = ev.target.closest('[data-evidence]');
    if (btn) { ev.preventDefault(); openEvidence(btn.dataset.evidence); return; }
    if (ev.target.closest('#drawerBackdrop') || ev.target.closest('#drawerClose')) closeDrawer();
  });
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape') closeDrawer(); });

  (async function main() {
    try {
      var res = await loadSnapshot();
      V4.snap = res.snap; V4.api = res.api;
      if (!V4.snap || !V4.snap.overview) throw new Error('快照格式不正确');
      initChrome();
      window.addEventListener('hashchange', render);
      render();
    } catch (e) {
      console.error(e);
      $('#view').innerHTML = '<div class="panel error"><b>无法加载 v4 快照</b><p>' + esc(e.message) + '</p><p>请先运行 <code>python -m 数据分析模块.app export</code>，或使用 <code>python -m 数据分析模块.app serve --port 8788</code> 启动页面后访问 http://127.0.0.1:8788/。</p></div>';
    }
  })();
})();