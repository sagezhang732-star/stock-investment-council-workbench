const state = {
  status: null,
  dashboard: null,
  expertsData: null,
  scoringRows: null,
  tracking: null,
  trackingPerformance: null,
  trackingDetails: new Map(),
  trackingCombo: null,
  trackingHorizon: "1w",
  trackingDetailTab: "positions",
  cohortDate: null,
  sources: null,
  files: [],
  priceCache: new Map(),
  loading: { experts: null, scoring: null, tracking: null, trackingPerformance: null, process: null },
  expert: "munger",
  modalCode: null,
  modalCodes: [],
  modalIndex: -1,
  lastError: null,
};

const APP_MODE = document.querySelector('meta[name="app-mode"]')?.content || "dynamic";
const STATIC_MODE = APP_MODE === "static";
const APP_VERSION = document.querySelector('meta[name="app-version"]')?.content || "";

function assetUrl(path, versioned = false) {
  const url = new URL(path, document.baseURI);
  if (versioned && APP_VERSION) url.searchParams.set("v", APP_VERSION);
  return url.href;
}

const pageAliases = {
  overview: "overview",
  experts: "experts",
  scoring: "scoring",
  tracking: "tracking",
  process: "process",
  "second-stage": "scoring",
  sources: "process",
  files: "process",
};

const fmt = {
  num(value, digits = 1) {
    if (value === null || value === undefined || Number.isNaN(Number(value))) return "—";
    return Number(value).toLocaleString("zh-CN", { minimumFractionDigits: digits, maximumFractionDigits: digits });
  },
  pct(value, digits = 1) {
    if (value === null || value === undefined || Number.isNaN(Number(value))) return "—";
    return `${Number(value) >= 0 ? "+" : ""}${Number(value).toFixed(digits)}%`;
  },
  money(value) {
    if (value === null || value === undefined || Number.isNaN(Number(value))) return "—";
    const n = Number(value);
    if (Math.abs(n) >= 1e12) return `${(n / 1e12).toFixed(2)}万亿`;
    if (Math.abs(n) >= 1e8) return `${(n / 1e8).toFixed(1)}亿`;
    if (Math.abs(n) >= 1e4) return `${(n / 1e4).toFixed(1)}万`;
    return n.toFixed(0);
  },
  time(value) {
    if (!value) return "—";
    const d = new Date(value);
    return d.toLocaleString("zh-CN", { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" });
  },
  score(value) {
    return value === null || value === undefined || Number.isNaN(Number(value)) ? "—" : Number(value).toFixed(1);
  }
};

const metricLabels = {
  roic_proxy: "ROIC代理", roe3_avg: "三年平均ROE", roe_latest: "最新ROE", fcf_conversion: "自由现金流转换率",
  debt_ratio: "资产负债率", capex_intensity: "资本开支强度", eps_cagr_10y: "10年EPS CAGR", pe_ttm: "PE TTM",
  total_mv: "总市值", eps_yoy: "EPS同比", pe_pct5y: "PE五年分位", netprofit_yoy: "净利润同比",
  payout_5y_min: "五年最低派息率", eps_cagr_3y: "三年EPS CAGR", revenue_cagr_3y: "三年营收CAGR",
  revenue_yoy: "营收同比", netmargin_3y_min: "三年最低净利率", peg: "PEG", gross_margin_stability: "毛利率稳定性",
  sales_inventory_spread: "销售增速-存货增速", graham_number: "格雷厄姆数", pe_avg3y: "三年平均PE", pb: "PB",
  current_ratio: "流动比率", positive_earnings_10y: "十年正利润年数", profit_quality_3y: "三年盈利质量",
  dividend_years_7y: "七年分红年数", solvency_proxy: "权益/总负债", eps_growth_10y: "十年EPS增幅",
  trr_rel_market: "TRR相对市场", dividend_yield: "股息率", dividend_years_5y: "五年分红年数",
  relative_pe_discount: "行业PE折价"
};

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;").replaceAll("'", "&#039;");
}

async function getJson(url, options) {
  const response = await fetch(url, { cache: "no-store", ...(options || {}) });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    const error = new Error(payload.message || payload.error || `请求失败 ${response.status}`);
    error.payload = payload;
    throw error;
  }
  return payload;
}

function showToast(message) {
  const toast = document.getElementById("toast");
  toast.textContent = message;
  toast.classList.add("show");
  clearTimeout(showToast.timer);
  showToast.timer = setTimeout(() => toast.classList.remove("show"), 2600);
}

function setPage(name) {
  name = pageAliases[name] || "overview";
  document.querySelectorAll(".page").forEach(el => el.classList.toggle("active", el.id === `page-${name}`));
  document.querySelectorAll(".nav-item").forEach(el => {
    const active = el.dataset.page === name;
    el.classList.toggle("active", active);
    if (active) el.setAttribute("aria-current", "page");
    else el.removeAttribute("aria-current");
  });
  history.replaceState(null, "", `#${name}`);
  window.scrollTo({
    top: 0,
    behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth",
  });
  ensurePageData(name);
}

function initNav() {
  document.querySelectorAll(".nav-item").forEach(btn => btn.addEventListener("click", () => setPage(btn.dataset.page)));
  const hash = pageAliases[location.hash.replace("#", "")];
  if (hash) setPage(hash);
}

async function ensurePageData(name) {
  if (name === "experts" && !state.expertsData && !state.loading.experts) {
    state.loading.experts = loadExperts().finally(() => { state.loading.experts = null; });
  }
  if (name === "scoring" && !state.scoringRows && !state.loading.scoring) {
    state.loading.scoring = loadScoring().finally(() => { state.loading.scoring = null; });
  }
  if (name === "tracking" && !state.tracking && !state.loading.tracking) {
    state.loading.tracking = loadTracking().finally(() => { state.loading.tracking = null; });
  }
  if (name === "process" && !state.loading.process) {
    state.loading.process = Promise.all([loadSources(), loadFiles()]).finally(() => {
      state.loading.process = null;
    });
  }
}

async function loadExperts() {
  try {
    const payload = await getJson(
      STATIC_MODE ? assetUrl("api/experts.json", true) : "/api/experts"
    );
    if (state.dashboard?.snapshot_date && payload.snapshot_date !== state.dashboard.snapshot_date) {
      throw new Error("专家数据快照不一致，请刷新页面。");
    }
    state.expertsData = payload.experts || {};
    renderExperts({ experts: state.expertsData });
  } catch (error) {
    showToast(error.message);
  }
}

async function loadScoring() {
  try {
    const payload = await getJson(
      STATIC_MODE ? assetUrl("api/scoring.json", true) : "/api/scoring"
    );
    if (state.dashboard?.snapshot_date && payload.snapshot_date !== state.dashboard.snapshot_date) {
      throw new Error("综合打分数据快照不一致，请刷新页面。");
    }
    state.scoringRows = payload.second_stage || [];
    renderSecondStage(state.scoringRows);
  } catch (error) {
    showToast(error.message);
  }
}

async function pollStatus() {
  try {
    const status = await getJson(STATIC_MODE ? assetUrl("api/status.json", true) : "/api/status");
    state.status = status;
    renderStatus(status);
    state.lastError = null;
  } catch (error) {
    state.lastError = error;
    renderOffline(error.message);
  }
}

function renderStatus(status) {
  const runStrip = document.getElementById("run-strip");
  const stateName = status.state || "idle";
  runStrip.classList.toggle("failed", stateName === "failed");
  const stageNames = {
    idle: "等待首次运行", running: "筛选任务运行中", complete: "筛选完成", failed: "任务需要处理", cancelled: "任务已停止"
  };
  document.getElementById("run-title").textContent = stageNames[stateName] || stateName;
  document.getElementById("run-message").textContent = status.message || "准备数据";
  document.getElementById("run-percent").textContent = `${Math.round(status.percent || 0)}%`;
  document.getElementById("run-progress-fill").style.width = `${Math.max(1, status.percent || 0)}%`;
  document.getElementById("snapshot-date").textContent = status.latest_snapshot || status.target_date || "尚未生成";
  const dot = document.getElementById("side-status-dot");
  dot.className = `status-dot ${stateName === "complete" ? "ok" : stateName === "failed" ? "fail" : ""}`;
  document.getElementById("side-status-text").textContent =
    stateName === "running" ? `${status.message || "运行中"} · ${Math.round(status.percent || 0)}%` :
    stateName === "complete" ? `本地引擎正常 · ${status.latest_snapshot}` :
    stateName === "failed" ? "最近任务失败，可强制重跑" : "本地引擎已连接";
  renderStages(status.stages || {});
  const regime = state.dashboard?.market_regime;
  if (regime) {
    document.getElementById("market-regime").textContent = `${regime.label || "—"} · ${fmt.score(regime.score)}`;
    document.getElementById("market-detail").textContent = `沪深300 ${fmt.num(regime.csi300,2)} · 上涨广度 ${fmt.num(regime.breadth,1)}%`;
  }
}

function renderOffline(message) {
  document.getElementById("side-status-dot").className = "status-dot fail";
  document.getElementById("side-status-text").textContent = "本地引擎连接中断";
  showToast(message);
}

function renderStages(stages) {
  const container = document.getElementById("stage-list");
  const labels = {
    universe: "主数据快照", financials: "财务与估值", expert_screen: "六专家评分",
    cross_match: "交集分析", technical_market_sentiment: "双源核验与打分", export_validate: "CSV与校验",
    tracking: "模拟跟踪"
  };
  const descriptions = {
    universe: "主板范围、ST与停牌状态", financials: "十年财务、五年估值、七年分红",
    expert_screen: "权重归一与Top10", cross_match: "共识池与唯一候选",
    technical_market_sentiment: "财务双源核验、K线与市场数据", export_validate: "CSV模板字段和最终池",
    tracking: "自然组合建档、长期行情与入选后净值"
  };
  container.innerHTML = Object.entries(labels).map(([key, label], index) => {
    const stage = stages[key] || {};
    return `<article class="stage-card ${escapeHtml(stage.state || "pending")}">
      <span class="stage-no">0${index + 1}</span>
      <h3>${escapeHtml(label)}</h3>
      <p>${escapeHtml(stage.message || descriptions[key])}</p>
      <div class="mini-bar"><i style="width:${stage.progress || 0}%"></i></div>
    </article>`;
  }).join("");
}

async function loadDashboard(force = false) {
  if (state.dashboard && !force) return;
  try {
    const dashboard = await getJson(
      STATIC_MODE ? assetUrl("api/summary.json", true) : "/api/dashboard"
    );
    if (dashboard.state === "not_ready") return false;
    state.dashboard = dashboard;
    renderDashboard();
    return true;
  } catch (error) {
    if (error.payload?.state !== "not_ready") showToast(error.message);
    return false;
  }
}

function renderDashboard() {
  const d = state.dashboard;
  if (!d || !d.counts) return;
  document.getElementById("snapshot-date").textContent = d.snapshot_date;
  document.getElementById("market-regime").textContent = `${d.market_regime?.label || "—"} · ${fmt.score(d.market_regime?.score)}`;
  document.getElementById("market-detail").textContent = `沪深300 ${fmt.num(d.market_regime?.csi300,2)} · 上涨广度 ${fmt.num(d.market_regime?.breadth,1)}%`;
  renderStats(d);
  renderFinalPool(d.final_pool || []);
  renderOverlap(d.overlap_matrix || []);
}

function renderStats(d) {
  const c = d.counts;
  const cells = [
    ["主板覆盖", c.mainboard_universe, "沪深A股主板"],
    ["可评分", c.eligible_universe, "剔除风险警示"],
    ["专家命中记录", c.expert_records, "六位专家各Top10"],
    ["去重候选", c.unique_expert_candidates, "进入二阶段"],
    ["优选池", c.final_pool, "共识优先"]
  ];
  document.getElementById("overview-stats").innerHTML = cells.map(([label, value, note], i) =>
    `<div class="stat-cell"><small>${label}</small><strong>${fmt.num(value,0)}</strong><span>${note}</span></div>`
  ).join("");
}

function renderFinalPool(rows) {
  document.getElementById("final-count").textContent = `${rows.length} 只`;
  const container = document.getElementById("final-pool");
  container.classList.remove("skeleton-block");
  if (!rows.length) {
    container.innerHTML = `<div class="empty-state"><strong>等待筛选结果</strong><span>任务完成后，这里会展示共识优先的6只候选。</span></div>`;
    return;
  }
  const orderedCodes = rows.map(row => String(row.code));
  container.innerHTML = rows.map(row => `
    <button class="final-row" type="button" data-code="${escapeHtml(row.code)}" aria-label="查看${escapeHtml(row.name)}详情">
      <span class="final-rank">${String(row.final_rank || "·").padStart(2,"0")}</span>
      <span class="final-copy">
        <span class="stock-name"><strong>${escapeHtml(row.name)}</strong><span>${escapeHtml(row.code)} · ${escapeHtml(row.industry)}</span></span>
        <span class="stock-thesis">${escapeHtml(row.comment)}</span>
      </span>
      <span class="score-stamp">
        <small>综合分</small>
        <strong>${fmt.score(row.second_stage_score)}</strong>
        <span>${row.consensus ? `共识 ${row.expert_hits} 人` : "评分补位"}</span>
        <span>${escapeHtml(row.validation_status || "待核验")}</span>
      </span>
    </button>
  `).join("");
  container.querySelectorAll("[data-code]").forEach(el => el.addEventListener("click", () => openStockModal(el.dataset.code, orderedCodes)));
}

function renderOverlap(matrix) {
  const target = document.getElementById("overlap-matrix");
  target.classList.remove("skeleton-block");
  if (!matrix.length) {
    target.innerHTML = `<div class="empty-state">等待交集计算</div>`;
    return;
  }
  const names = matrix.map(row => row.expert);
  const expertLabel = name => name === "格雷厄姆" ? "格雷<br>厄姆" : escapeHtml(name);
  let html = `<div class="matrix-grid"><div class="matrix-label">专家</div>${names.map(name => `<div class="matrix-label">${expertLabel(name)}</div>`).join("")}`;
  matrix.forEach(row => {
    html += `<div class="matrix-label">${expertLabel(row.expert)}</div>`;
    names.forEach(name => {
      const count = Number(row[name] || 0);
      html += `<div class="matrix-cell" data-level="${Math.min(count,6)}">${count}</div>`;
    });
  });
  html += `</div>`;
  target.innerHTML = html;
}

function renderExperts(d) {
  const experts = Object.values(d.experts || {});
  const tabs = document.getElementById("expert-tabs");
  tabs.setAttribute("role", "tablist");
  tabs.setAttribute("aria-label", "专家筛选方法");
  tabs.innerHTML = experts.map(expert =>
    `<button class="expert-tab ${expert.id === state.expert ? "active" : ""}" role="tab" aria-selected="${expert.id === state.expert}" tabindex="${expert.id === state.expert ? "0" : "-1"}" data-expert="${expert.id}">${escapeHtml(expert.name)}</button>`
  ).join("");
  const expertButtons = [...tabs.querySelectorAll("[data-expert]")];
  expertButtons.forEach((btn, index) => {
    btn.addEventListener("click", () => {
      state.expert = btn.dataset.expert;
      renderExperts({ experts: state.expertsData || {} });
    });
    btn.addEventListener("keydown", event => {
      if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
      event.preventDefault();
      let next = index;
      if (event.key === "ArrowLeft") next = (index - 1 + expertButtons.length) % expertButtons.length;
      if (event.key === "ArrowRight") next = (index + 1) % expertButtons.length;
      if (event.key === "Home") next = 0;
      if (event.key === "End") next = expertButtons.length - 1;
      state.expert = expertButtons[next].dataset.expert;
      renderExperts({ experts: state.expertsData || {} });
      requestAnimationFrame(() => document.querySelector(`.expert-tab[data-expert="${state.expert}"]`)?.focus());
    });
  });
  renderExpertDetail(experts.find(item => item.id === state.expert) || experts[0]);
}

function renderExpertDetail(expert) {
  const container = document.getElementById("expert-content");
  if (!expert) {
    container.innerHTML = `<div class="empty-state">等待专家评分</div>`;
    return;
  }
  const weights = Object.entries(expert.weights).sort((a,b) => b[1]-a[1]);
  const rows = expert.top10 || [];
  const orderedCodes = rows.map(row => String(row.code));
  container.innerHTML = `
    <div class="expert-hero">
      <article class="expert-manifesto">
        <div><h2>${escapeHtml(expert.name)}</h2><p>${escapeHtml(expert.thesis)}</p></div>
        <div class="leader"><span>本轮榜首</span><div><strong>${escapeHtml(expert.leader?.name || "—")}</strong><small> ${escapeHtml(expert.leader?.code || "")} · ${fmt.score(expert.leader?.score)}分</small></div></div>
      </article>
      <article class="weights-panel">
        <div class="panel-head" style="padding:0 0 14px;min-height:auto"><div><h2>权重拆解</h2></div><span class="muted">合计100</span></div>
        ${weights.map(([key,value]) => `<div class="weight-row"><span>${escapeHtml(metricLabels[key] || key)}</span><div class="weight-bar"><i style="width:${value * 2}%"></i></div><b>${value}</b></div>`).join("")}
      </article>
    </div>
    <section class="panel table-panel">
      <div class="panel-head"><div><h2>${escapeHtml(expert.short_name)} Top10</h2></div><span class="muted">点击或回车查看日K与关键指标</span></div>
      <div class="table-scroll">
        <table class="data-table">
          <thead><tr><th>#</th><th>股票</th><th>行业</th><th>专家分</th><th>PE</th><th>PB</th><th>ROE</th><th>EPS同比</th><th>市值</th><th>覆盖</th></tr></thead>
          <tbody>${rows.map(row => {
            const coverage = row[`coverage_${expert.id}`] ?? row.data_coverage;
            return `
            <tr data-code="${escapeHtml(row.code)}" tabindex="0" role="button" aria-label="查看${escapeHtml(row.name)}详情">
              <td class="num">${row[`rank_${expert.id}`] || row.rank || "·"}</td>
              <td class="table-stock"><strong>${escapeHtml(row.name)}</strong><span>${escapeHtml(row.code)}</span></td>
              <td>${escapeHtml(row.industry)}</td>
              <td class="num">${fmt.score(row[`score_${expert.id}`])}</td>
              <td class="num">${fmt.num(row.pe_ttm,1)}</td>
              <td class="num">${fmt.num(row.pb,2)}</td>
              <td class="num">${fmt.num(row.roe3_avg,1)}%</td>
              <td class="num ${Number(row.eps_yoy) >= 0 ? "up" : "down"}">${fmt.pct(row.eps_yoy)}</td>
              <td class="num">${fmt.money(row.total_mv)}</td>
              <td class="num">${fmt.num((coverage || 0) * 100,0)}%</td>
            </tr>`;
          }).join("")}</tbody>
        </table>
      </div>
    </section>`;
  container.querySelectorAll("[data-code]").forEach(el => el.addEventListener("click", () => openStockModal(el.dataset.code, orderedCodes)));
  container.querySelectorAll("tr[data-code]").forEach(el => {
    el.addEventListener("keydown", event => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        openStockModal(el.dataset.code, orderedCodes);
      }
    });
  });
}

function renderSecondStage(rows) {
  document.getElementById("second-stage-count").textContent = `${rows.length} 只候选`;
  const averages = ["technical_score","market_score","sentiment_score"].map((key,index) => {
    const values = rows.map(row => Number(row[key])).filter(Number.isFinite);
    const avg = values.length ? values.reduce((a,b)=>a+b,0)/values.length : null;
    const labels = ["技术面","市场面","情绪面"];
    const notes = ["趋势、强弱、波动与流动性","行业位置、市场环境与估值","成交异动、热度与强势收盘"];
    return `<article class="triplet-card"><small>${labels[index]}平均分</small><strong>${fmt.score(avg)}</strong><p>${notes[index]}</p></article>`;
  });
  document.getElementById("score-triplet").innerHTML = averages.join("");
  const orderedCodes = rows.map(row => String(row.code));
  const table = document.getElementById("second-stage-table");
  table.innerHTML = `
    <thead><tr><th>最终</th><th>股票</th><th>专家命中</th><th>共识</th><th>核验</th><th>综合</th><th>技术</th><th>市场</th><th>情绪</th><th>20日</th><th>60日</th><th>PE</th><th>风险</th></tr></thead>
    <tbody>${rows.map(row => `
      <tr data-code="${escapeHtml(row.code)}" tabindex="0" role="button" aria-label="查看${escapeHtml(row.name)}详情">
        <td class="num">${row.final_rank || "·"}</td>
        <td class="table-stock"><strong>${escapeHtml(row.name)}</strong><span>${escapeHtml(row.code)} · ${escapeHtml(row.industry)}</span></td>
        <td>${(row.expert_names || "").split("、").filter(Boolean).map(name => `<span class="tag">${escapeHtml(name)}</span>`).join("")}</td>
        <td>${row.consensus ? `<span class="tag jade">共识</span>` : `<span class="tag">未共识</span>`}</td>
        <td>${renderValidationTag(row.validation_status)}</td>
        <td class="num"><div class="score-bar"><i style="width:${Math.min(row.second_stage_score || 0,100)}%"></i></div>${fmt.score(row.second_stage_score)}</td>
        <td class="num">${fmt.score(row.technical_score)}</td>
        <td class="num">${fmt.score(row.market_score)}</td>
        <td class="num">${fmt.score(row.sentiment_score)}</td>
        <td class="num ${Number(row.ret20) >= 0 ? "up" : "down"}">${fmt.pct(row.ret20)}</td>
        <td class="num ${Number(row.ret60) >= 0 ? "up" : "down"}">${fmt.pct(row.ret60)}</td>
        <td class="num">${fmt.num(row.pe_ttm,1)}</td>
        <td>${escapeHtml(row.risk_flags || "—")}</td>
      </tr>`).join("")}</tbody>`;
  table.querySelectorAll("tbody [data-code]").forEach(el => el.addEventListener("click", () => openStockModal(el.dataset.code, orderedCodes)));
  table.querySelectorAll("tr[data-code]").forEach(el => {
    el.addEventListener("keydown", event => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        openStockModal(el.dataset.code, orderedCodes);
      }
    });
  });
}

function renderValidationTag(status) {
  const value = status || "待核验";
  const className = value === "通过" ? "tag jade" : value === "部分通过" ? "tag" : "tag red";
  return `<span class="${className}">${escapeHtml(value)}</span>`;
}

async function loadSources(force = false) {
  if (state.sources && !force) return;
  try {
    state.sources = await getJson(
      STATIC_MODE ? assetUrl("api/sources.json", true) : "/api/sources"
    );
    renderSources();
  } catch (error) { showToast(error.message); }
}

function renderSources() {
  const sources = state.sources;
  if (!sources) return;
  const all = sources.categories.flatMap(c => c.sources);
  const counts = ["A","B","C"].map(level => all.filter(s => String(s.confidence).startsWith(level)).length);
  document.getElementById("source-summary").innerHTML = [
    [all.length, "已登记信源"], [counts[0], "A级信源"], [counts[1], "B级信源"],
    [all.filter(s => s.runtime?.state === "ok" || s.status === "active" || s.status === "verified").length, "本轮可用"]
  ].map(([value,label]) => `<div><strong>${value}</strong><span>${label}</span></div>`).join("");
  document.getElementById("source-groups").innerHTML = sources.categories.map(category => `
    <section class="source-group">
      <h2>${escapeHtml(category.name)}</h2>
      <div class="source-rows">
        ${category.sources.map(source => {
          const level = String(source.confidence || "B")[0];
          const runtimeState = source.runtime?.state || source.status || "registered";
          return `<article class="source-row">
            <div class="confidence ${level}">${escapeHtml(source.confidence)}</div>
            <div><strong>${escapeHtml(source.name)}</strong><a href="${escapeHtml(source.url)}" target="_blank" rel="noreferrer">${escapeHtml(source.url)}</a>${source.validation_file ? `<a href="${escapeHtml(assetUrl(`evidence/${source.validation_file.split("/").pop()}`, true))}" target="_blank">交叉校验记录</a>` : ""}</div>
            <p>${escapeHtml((source.used_for || []).join(" · ") || source.role || "")}<br>${escapeHtml(source.publisher || "")} ${source.runtime_note ? "· " + escapeHtml(source.runtime_note) : ""}</p>
            <span class="source-state ${escapeHtml(runtimeState)}">${escapeHtml(runtimeState)}</span>
          </article>`;
        }).join("")}
      </div>
    </section>`).join("");
}

async function loadFiles() {
  try {
    const payload = await getJson(
      STATIC_MODE ? assetUrl("api/files.json", true) : "/api/files"
    );
    state.files = payload.files || [];
    renderFiles();
    const events = await getJson(
      STATIC_MODE ? assetUrl("api/events.json", true) : "/api/events"
    );
    renderEvents(events.events || []);
  } catch (error) { showToast(error.message); }
}

function renderFiles() {
  const table = document.getElementById("files-table");
  table.innerHTML = `<thead><tr><th>文件</th><th>更新时间</th><th>大小</th><th>下载</th></tr></thead>
    <tbody>${state.files.map(file => `<tr>
      <td><strong>${escapeHtml(file.name)}</strong></td>
      <td class="num">${escapeHtml(fmt.time(file.updated_at))}</td>
      <td class="num">${(file.size/1024).toFixed(1)} KB</td>
      <td><a class="tag jade" href="${escapeHtml(assetUrl(`files/${encodeURIComponent(file.name)}`, true))}">下载CSV</a></td>
    </tr>`).join("")}</tbody>`;
}

function renderEvents(events) {
  document.getElementById("event-log").innerHTML = events.length ? events.slice().reverse().map(event =>
    `<div class="event-line ${escapeHtml(event.level || "")}"><span>${escapeHtml(fmt.time(event.timestamp))}</span><span class="muted">${escapeHtml(event.stage || "system")}</span><span>${escapeHtml(event.message || "")}</span></div>`
  ).join("") : `<div class="empty-state">暂无运行日志</div>`;
}

const trackingStatusLabels = {
  pending_entry: "待建仓", active: "跟踪中", dormant: "休眠",
  normal: "正常", pending_sell: "停牌待卖", settled: "已结算"
};

function signedClass(value) {
  const number = Number(value);
  if (!Number.isFinite(number) || number === 0) return "";
  return number > 0 ? "up" : "down";
}

function signedPct(value, digits = 2) {
  return `<span class="${signedClass(value)}">${fmt.pct(value, digits)}</span>`;
}

function dateOnly(value) {
  return value ? String(value).slice(0, 10) : "—";
}

function renderTrackingStats(summary) {
  const counts = summary.counts || {};
  const cells = [
    ["已生成组合", counts.observed_combos || 0, "只统计真实出现过的专家集合"],
    ["今日正式入选", counts.today_stocks || 0, `${summary.snapshot_date || "—"} 筛选快照`],
    ["周期观察账户", counts.accounts || 0, `${(summary.horizons || []).length} 档复核周期`],
    ["累计模拟交易", counts.trades || 0, "费用、现金与份额分别记账"]
  ];
  document.getElementById("tracking-stats").innerHTML = cells.map(([label, value, note]) =>
    `<div class="stat-cell"><small>${label}</small><strong>${fmt.num(value, 0)}</strong><span>${note}</span></div>`
  ).join("");
}

async function loadTracking(force = false) {
  if (state.tracking && !force) return;
  try {
    const payload = await getJson(STATIC_MODE ? assetUrl("api/tracking.json", true) : "/api/tracking");
    if (payload.state === "not_ready") {
      document.getElementById("tracking-content").innerHTML =
        `<div class="empty-state"><strong>等待首次跟踪</strong><span>下一轮完整筛选完成后，会按真实入选股票自动建档。</span></div>`;
      return;
    }
    state.tracking = payload;
    if (!payload.combos?.some(item => item.combo_id === state.trackingCombo)) {
      state.trackingCombo = payload.combos?.[0]?.combo_id || null;
    }
    renderTracking();
    if (!state.trackingPerformance) loadTrackingPerformance();
    if (state.trackingCombo) await loadTrackingDetail(state.trackingCombo);
  } catch (error) {
    if (error.payload?.state === "not_ready") return;
    showToast(error.message);
  }
}

async function loadTrackingPerformance() {
  if (state.loading.trackingPerformance) return state.loading.trackingPerformance;
  state.loading.trackingPerformance = (async () => {
    try {
      const payload = await getJson(
        STATIC_MODE ? assetUrl("api/tracking-performance.json", true) : "/api/tracking/performance"
      );
      if (payload.state === "not_ready") return;
      state.trackingPerformance = payload;
      if (!payload.cohorts?.some(item => item.snapshot_date === state.cohortDate)) {
        state.cohortDate = payload.cohorts?.[0]?.snapshot_date || null;
      }
      renderTrackingPerformance();
    } catch (error) {
      showToast(error.message);
    } finally {
      state.loading.trackingPerformance = null;
    }
  })();
  return state.loading.trackingPerformance;
}

async function loadTrackingDetail(comboId, force = false) {
  if (!comboId) return;
  const target = document.getElementById("tracking-detail");
  if (!state.trackingDetails.has(comboId) || force) {
    if (target) target.innerHTML = `<div class="empty-state">正在读取组合账本</div>`;
  }
  try {
    let payload;
    if (STATIC_MODE) {
      payload = await getJson(assetUrl(`api/tracking/${encodeURIComponent(comboId)}.json`, !force));
    } else {
      payload = await getJson(`/api/tracking/${encodeURIComponent(comboId)}${force ? "?t=" + Date.now() : ""}`);
    }
    state.trackingDetails.set(comboId, payload);
    if (state.trackingCombo === comboId) renderTrackingDetail(payload);
  } catch (error) {
    if (target) target.innerHTML = `<div class="empty-state">${escapeHtml(error.message)}</div>`;
  }
}

function statusTag(status) {
  const label = trackingStatusLabels[status] || status || "—";
  const tone = status === "active" || status === "normal" || status === "settled" ? "jade"
    : status === "pending_sell" || status === "pending_entry" ? "gold" : "";
  return `<span class="tag ${tone}">${escapeHtml(label)}</span>`;
}

function renderTracking() {
  const summary = state.tracking;
  if (!summary) return;
  renderTrackingStats(summary);
  const container = document.getElementById("tracking-content");
  container.classList.remove("skeleton-block");
  const today = (summary.combos || []).filter(combo => combo.seen_today);
  const naturalHtml = today.length ? today.map(combo => `
    <article class="natural-row">
      <div class="natural-copy">
        <div><h3>${escapeHtml(combo.display_name)}</h3>${combo.is_new ? `<span class="tag red">本次新建档</span>` : `<span class="tag jade">已有档案</span>`}</div>
        <p>${combo.latest_stocks.map(stock =>
          `<button class="stock-chip" type="button" data-tracking-stock="${escapeHtml(stock.code)}">${escapeHtml(stock.name)} <small>${escapeHtml(stock.code)}</small></button>`
        ).join("")}</p>
      </div>
      <button class="btn btn-text" type="button" data-open-combo="${escapeHtml(combo.combo_id)}">查看跟踪账本</button>
    </article>`).join("") : `<div class="empty-state"><span>本次 Top6 尚未形成可归档组合。</span></div>`;

  const comboRows = (summary.combos || []).map(combo => {
    const selected = combo.combo_id === state.trackingCombo;
    const accounts = combo.accounts || [];
    const active = accounts.find(item => item.horizon_key === "1w") || accounts[0] || {};
    return `<tr class="${selected ? "selected-row" : ""}" data-open-combo="${escapeHtml(combo.combo_id)}" tabindex="0" role="button" aria-label="查看${escapeHtml(combo.display_name)}组合档案">
      <td class="table-stock"><strong>${escapeHtml(combo.display_name)}</strong><span>${combo.expert_count} 位专家 · ${combo.latest_stocks?.length || 0} 只股票</span></td>
      <td class="num">${dateOnly(combo.first_seen_date)}</td>
      <td class="num">${combo.occurrence_count} 次</td>
      <td>${combo.seen_today ? statusTag(active.status || "pending_entry") : `<span class="tag">本期未见</span>`}</td>
      <td class="num">${combo.best_horizon_key ? escapeHtml(accounts.find(item => item.horizon_key === combo.best_horizon_key)?.horizon_label || "—") : `<span class="missing">样本不足</span>`}</td>
      <td class="num">${fmt.num(active.nav, 4)}</td>
      <td class="num">${signedPct(active.cumulative_return_pct)}</td>
    </tr>`;
  }).join("");

  container.innerHTML = `
    <section class="panel tracking-natural-panel">
      <div class="panel-head">
        <div><h2>今日自然组合</h2><span class="muted">${summary.snapshot_date} · 只按正式优选 Top6 归组</span></div>
        <button class="btn btn-text refresh-stage refresh-tracking" type="button" data-refresh-tracking>重新刷新</button>
      </div>
      <div class="natural-list">${naturalHtml}</div>
    </section>

    <section class="panel tracking-combination-panel">
      <div class="panel-head">
        <div><h2>已生成组合</h2><span class="muted">相同专家集合沿用同一档案，不预填尚未出现的组合</span></div>
        <span class="pill">${(summary.combos || []).length} 个实际组合</span>
      </div>
      <div class="table-scroll">
        <table class="data-table tracking-combo-table">
          <thead><tr><th>专家组合</th><th>首次出现</th><th>累计出现</th><th>当前状态</th><th>暂居较优周期</th><th>周度账户净值</th><th>累计收益</th></tr></thead>
          <tbody>${comboRows || `<tr><td colspan="7"><div class="empty-state">等待自然组合</div></td></tr>`}</tbody>
        </table>
      </div>
    </section>

    <section id="tracking-detail" class="tracking-detail"></section>
    <section id="tracking-performance" class="tracking-performance"></section>
  `;

  const codes = (summary.today_stocks || []).map(stock => String(stock.code));
  container.querySelectorAll("[data-tracking-stock]").forEach(button => {
    button.addEventListener("click", event => {
      event.stopPropagation();
      openStockModal(button.dataset.trackingStock, codes);
    });
  });
  container.querySelectorAll("[data-open-combo]").forEach(element => {
    const activate = event => {
      if (event.target.closest("[data-tracking-stock]")) return;
      selectTrackingCombo(element.dataset.openCombo, true);
    };
    element.addEventListener("click", activate);
    if (element.tagName === "TR") {
      element.addEventListener("keydown", event => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          activate(event);
        }
      });
    }
  });
  container.querySelector("[data-refresh-tracking]")?.addEventListener("click", () => refresh("tracking", true));
  if (!state.trackingPerformance) {
    document.getElementById("tracking-performance").innerHTML =
      `<section class="panel"><div class="empty-state">正在读取历史五年与入选后表现</div></section>`;
  } else {
    renderTrackingPerformance();
  }
}

function selectTrackingCombo(comboId, scroll = false) {
  if (!comboId) return;
  state.trackingCombo = comboId;
  document.querySelectorAll(".tracking-combo-table tr[data-open-combo]").forEach(row => {
    row.classList.toggle("selected-row", row.dataset.openCombo === comboId);
  });
  const detail = state.trackingDetails.get(comboId);
  if (detail) renderTrackingDetail(detail);
  else loadTrackingDetail(comboId);
  if (scroll) {
    requestAnimationFrame(() => document.getElementById("tracking-detail")?.scrollIntoView({
      behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth",
      block: "start"
    }));
  }
}

function renderTrackingDetail(detail) {
  const target = document.getElementById("tracking-detail");
  if (!target || !detail) return;
  const periods = detail.periods || [];
  if (!periods.some(item => item.horizon_key === state.trackingHorizon)) {
    state.trackingHorizon = periods[0]?.horizon_key || "1w";
  }
  const period = periods.find(item => item.horizon_key === state.trackingHorizon) || periods[0];
  if (!period) {
    target.innerHTML = `<section class="panel"><div class="empty-state">该组合尚无周期账户</div></section>`;
    return;
  }
  const m = period.metrics || {};
  const cards = [
    ["最新净值", fmt.num(m.nav, 4), m.latest_date ? `${m.latest_date} 收盘` : "等待建仓", ""],
    ["累计收益", fmt.pct(m.cumulative_return_pct), "费后、前复权总回报单位", signedClass(m.cumulative_return_pct)],
    ["当日收益", fmt.pct(m.daily_return_pct), `${m.trading_days || 0} 个净值日`, signedClass(m.daily_return_pct)],
    ["相对沪深300", fmt.pct(m.excess_return_pct), m.benchmark_cumulative_pct === null ? "基准数据不足" : `基准 ${fmt.pct(m.benchmark_cumulative_pct)}`, signedClass(m.excess_return_pct)],
    ["成立以来回撤", fmt.pct(m.drawdown_pct), "按每日净值计算", signedClass(m.drawdown_pct)],
    ["下次复核", dateOnly(period.next_review_date), period.actual_entry_date ? `建仓 ${period.actual_entry_date}` : "等待下一交易日", ""]
  ];
  const periodTabs = (state.tracking?.horizons || periods.map(item => ({key: item.horizon_key, label: item.horizon_label})))
    .map(horizon => `<button class="tracking-period-tab ${horizon.key === period.horizon_key ? "active" : ""}" type="button" data-horizon="${escapeHtml(horizon.key)}">${escapeHtml(horizon.label)}</button>`).join("");
  const subTabs = [
    ["positions", "当前持仓"], ["rebalances", "调仓记录"], ["trades", "交易流水"],
    ["nav", "每日净值"], ["rules", "规则与数据"]
  ];

  target.innerHTML = `
    <section class="panel tracking-account-panel">
      <div class="tracking-account-head">
        <div>
          <p class="muted">自然形成组合档案 · 首次出现 ${escapeHtml(detail.first_seen_date)}</p>
          <h2>${escapeHtml(detail.display_name)}</h2>
          <p>累计出现 ${detail.occurrence_count} 次 · 账户 ${statusTag(period.status)} · ${period.entry_exec_date ? `计划入场 ${period.entry_exec_date}` : "等待下一交易日"}</p>
        </div>
        <div class="tracking-period-tabs" role="tablist" aria-label="复核周期">${periodTabs}</div>
      </div>
      <div class="tracking-metrics">${cards.map(([label,value,note,klass]) =>
        `<div class="tracking-metric ${klass}"><small>${label}</small><strong>${value}</strong><span>${note}</span></div>`
      ).join("")}</div>
      <div class="tracking-account-meta">
        <span>初始资金 ${fmt.money(period.initial_cash)}</span>
        <span>现金占比 ${fmt.num(m.cash_weight_pct, 1)}%</span>
        <span>累计费用 ${fmt.money((period.trades || []).reduce((sum, trade) => sum + Number(trade.fee || 0), 0))}</span>
        <span>单边费用 ${fmt.num((state.tracking?.fee_rate || 0) * 100, 1)}‰</span>
        <span>复权单位账本</span>
      </div>
      <div class="tracking-chart-wrap">
        <div class="chart-tools"><span>费后净值与沪深300 · <b>${escapeHtml(dateOnly(m.latest_date))}</b></span><div class="chart-legend"><span><i class="legend-line tracking"></i>组合净值</span><span><i class="legend-line benchmark"></i>沪深300</span></div><span class="muted">悬停查看每日净值</span></div>
        <svg id="tracking-nav-chart" viewBox="0 0 860 260" role="img" aria-label="${escapeHtml(detail.display_name)}模拟组合净值曲线"></svg>
      </div>
      <div class="tracking-subtabs" role="tablist" aria-label="组合账本">${subTabs.map(([key,label]) =>
        `<button class="tracking-subtab ${key === state.trackingDetailTab ? "active" : ""}" type="button" data-detail-tab="${key}">${label}</button>`
      ).join("")}</div>
      <div id="tracking-detail-body">${renderTrackingDetailBody(period)}</div>
    </section>`;

  target.querySelectorAll("[data-horizon]").forEach(button => button.addEventListener("click", () => {
    state.trackingHorizon = button.dataset.horizon;
    renderTrackingDetail(detail);
  }));
  target.querySelectorAll("[data-detail-tab]").forEach(button => button.addEventListener("click", () => {
    state.trackingDetailTab = button.dataset.detailTab;
    renderTrackingDetail(detail);
  }));
  const orderedCodes = (period.positions || []).map(item => String(item.code));
  target.querySelectorAll("#tracking-detail-body tr[data-code]").forEach(row => {
    row.addEventListener("click", () => openStockModal(row.dataset.code, orderedCodes));
    row.addEventListener("keydown", event => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        openStockModal(row.dataset.code, orderedCodes);
      }
    });
  });
  renderTrackingNavChart(period);
}

function renderTrackingDetailBody(period) {
  if (state.trackingDetailTab === "rebalances") {
    const rows = period.rebalances || [];
    return `<div class="table-scroll"><table class="data-table">
      <thead><tr><th>结算日</th><th>信号快照</th><th>目标</th><th>连续保留</th><th>退出</th><th>新增</th><th>待卖 / 跳过</th><th>现金变化</th><th>费用</th><th>状态</th></tr></thead>
      <tbody>${rows.length ? rows.map(row => `<tr>
        <td class="num">${escapeHtml(row.due_date)}</td><td class="num">${escapeHtml(row.signal_date || "—")}</td>
        <td>${escapeHtml(row.target_codes?.join("、") || "—")}</td><td>${escapeHtml(row.held_codes?.join("、") || "—")}</td>
        <td>${escapeHtml(row.sold_codes?.join("、") || "—")}</td><td>${escapeHtml(row.bought_codes?.join("、") || "—")}</td>
        <td>${escapeHtml([...(row.pending_sell_codes || []), ...(row.skipped_buy_codes || [])].join("、") || "—")}</td>
        <td class="num">${fmt.money(row.cash_before)} → ${fmt.money(row.cash_after)}</td><td class="num">${fmt.num(row.fees,2)}</td><td>${escapeHtml(row.status)}</td>
      </tr>`).join("") : `<tr><td colspan="10"><div class="empty-state">尚未到复核日</div></td></tr>`}</tbody>
    </table></div>`;
  }
  if (state.trackingDetailTab === "trades") {
    const rows = period.trades || [];
    return `<div class="table-scroll"><table class="data-table">
      <thead><tr><th>结算日</th><th>股票</th><th>方向</th><th>价格</th><th>份额</th><th>成交额</th><th>费用</th><th>现金影响</th><th>原因</th></tr></thead>
      <tbody>${rows.length ? rows.map(row => `<tr>
        <td class="num">${escapeHtml(row.trade_date)}</td><td class="table-stock"><strong>${escapeHtml(row.name)}</strong><span>${escapeHtml(row.code)}</span></td>
        <td><span class="tag ${row.side === "BUY" ? "red" : "jade"}">${row.side === "BUY" ? "买入" : "卖出"}</span></td>
        <td class="num">${fmt.num(row.price,2)}</td><td class="num">${fmt.num(row.shares,3)}</td><td class="num">${fmt.money(row.gross_amount)}</td>
        <td class="num">${fmt.num(row.fee,2)}</td><td class="num ${row.net_cash >= 0 ? "up" : "down"}">${fmt.money(row.net_cash)}</td><td>${escapeHtml(row.reason)}</td>
      </tr>`).join("") : `<tr><td colspan="9"><div class="empty-state">尚无交易</div></td></tr>`}</tbody>
    </table></div>`;
  }
  if (state.trackingDetailTab === "nav") {
    const rows = (period.nav_history || []).slice().reverse();
    return `<div class="table-scroll"><table class="data-table">
      <thead><tr><th>日期</th><th>组合净值</th><th>当日收益</th><th>累计收益</th><th>回撤</th><th>现金</th><th>持仓市值</th><th>沪深300净值</th><th>基准累计</th><th>净值日</th></tr></thead>
      <tbody>${rows.map(row => `<tr>
        <td class="num">${escapeHtml(row.date)}</td><td class="num">${fmt.num(row.nav,4)}</td><td class="num">${signedPct(row.daily_return_pct)}</td>
        <td class="num">${signedPct(row.cumulative_return_pct)}</td><td class="num">${signedPct(row.drawdown_pct)}</td><td class="num">${fmt.money(row.cash)}</td>
        <td class="num">${fmt.money(row.holdings_value)}</td><td class="num">${fmt.num(row.benchmark_nav,4)}</td><td class="num">${signedPct(row.benchmark_cumulative_pct)}</td><td class="num">${row.trading_days}</td>
      </tr>`).join("")}</tbody>
    </table></div>`;
  }
  if (state.trackingDetailTab === "rules") {
    const rules = state.tracking?.methodology || {};
    return `<div class="tracking-rules">${Object.entries(rules).map(([key,value]) =>
      `<article><small>${escapeHtml({combos:"组合识别",execution:"成交时点",cash:"现金分配",fees:"费用",prices:"价格与分红",forward:"年化展示"}[key] || key)}</small><p>${escapeHtml(value)}</p></article>`
    ).join("")}</div>`;
  }
  const positions = period.positions || [];
  return `<div class="table-scroll"><table class="data-table">
    <thead><tr><th>股票</th><th>持有份额</th><th>最新价</th><th>市值</th><th>权重</th><th>成本</th><th>浮动盈亏</th><th>持有起始</th><th>状态</th></tr></thead>
    <tbody>${positions.length ? positions.map(row => `<tr data-code="${escapeHtml(row.code)}" tabindex="0" role="button" aria-label="查看${escapeHtml(row.name)}日K线">
      <td class="table-stock"><strong>${escapeHtml(row.name)}</strong><span>${escapeHtml(row.code)}</span></td>
      <td class="num">${fmt.num(row.shares,3)}</td><td class="num">${fmt.num(row.price,2)}</td><td class="num">${fmt.money(row.market_value)}</td>
      <td class="num">${fmt.num(row.weight_pct,2)}%</td><td class="num">${fmt.money(row.cost_basis)}</td><td class="num">${signedPct(row.unrealized_pnl_pct)}</td>
      <td class="num">${escapeHtml(row.first_entry_date)}</td><td>${statusTag(row.status)}</td>
    </tr>`).join("") : `<tr><td colspan="9"><div class="empty-state"><strong>${trackingStatusLabels[period.status] || period.status || "等待中"}</strong><span>${period.status === "pending_entry" ? "下一交易日开盘按实际入选股票等额建仓" : "当前没有持仓"}</span></div></td></tr>`}</tbody>
  </table></div>`;
}

function renderTrackingNavChart(period) {
  const svg = document.getElementById("tracking-nav-chart");
  if (!svg) return;
  const all = period.nav_history || [];
  if (!all.length) {
    svg.innerHTML = `<text x="430" y="130" text-anchor="middle" fill="#566a72" font-size="13">等待净值数据</text>`;
    return;
  }
  const stride = Math.max(1, Math.ceil(all.length / 360));
  const rows = all.filter((_, index) => index % stride === 0 || index === all.length - 1);
  const values = rows.flatMap(row => [Number(row.nav), Number(row.benchmark_nav)]).filter(Number.isFinite);
  const rawMin = Math.min(...values), rawMax = Math.max(...values);
  const spread = rawMax - rawMin;
  const min = rawMin - (spread || Math.max(Math.abs(rawMin) * 0.002, 0.002));
  const max = rawMax + (spread || Math.max(Math.abs(rawMax) * 0.002, 0.002));
  const W = 860, H = 260, left = 54, right = 20, top = 24, bottom = 34, plotH = H - top - bottom;
  const x = index => left + (rows.length === 1 ? (W - left - right) / 2 : index / (rows.length - 1) * (W - left - right));
  const y = value => top + (max - value) / (max - min) * plotH;
  const pathFor = key => {
    const points = rows.map((row, index) => Number.isFinite(Number(row[key])) ? `${x(index)},${y(Number(row[key]))}` : null).filter(Boolean);
    return points.length ? `M ${points.join(" L ")}` : "";
  };
  let content = `<defs><linearGradient id="trackingArea" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#1d5b6e" stop-opacity=".16"/><stop offset="1" stop-color="#1d5b6e" stop-opacity="0"/></linearGradient></defs>`;
  for (let i = 0; i < 4; i++) {
    const yy = top + i / 3 * plotH;
    const value = max - i / 3 * (max - min);
    content += `<line x1="${left}" x2="${W-right}" y1="${yy}" y2="${yy}" stroke="rgba(20,43,56,.1)"/><text x="${left-8}" y="${yy+4}" text-anchor="end" font-family="Cascadia Mono" font-size="9" fill="#566a72">${value.toFixed(3)}</text>`;
  }
  const navPath = pathFor("nav");
  if (rows.length > 1 && navPath) {
    content += `<path d="${navPath} L ${x(rows.length-1)},${top+plotH} L ${x(0)},${top+plotH} Z" fill="url(#trackingArea)"/>`;
  }
  content += `<path d="${navPath}" fill="none" stroke="#1d5b6e" stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke"/>`;
  content += `<path d="${pathFor("benchmark_nav")}" fill="none" stroke="#a9823f" stroke-width="1.45" stroke-dasharray="5 4" stroke-linejoin="round" vector-effect="non-scaling-stroke"/>`;
  rows.forEach((row, index) => {
    if (index === 0 || index === rows.length - 1) {
      content += `<circle cx="${x(index)}" cy="${y(Number(row.nav))}" r="3.2" fill="#1d5b6e" stroke="#fbfcf8" stroke-width="1.5"/>`;
    }
  });
  const labelIndexes = [...new Set([0, Math.floor((rows.length - 1) / 2), rows.length - 1])];
  labelIndexes.forEach(index => {
    content += `<text x="${x(index)}" y="${H-10}" text-anchor="${index === 0 ? "start" : index === rows.length - 1 ? "end" : "middle"}" font-family="Cascadia Mono" font-size="9" fill="#566a72">${escapeHtml(dateOnly(rows[index].date).slice(5))}</text>`;
  });
  content += `<line id="tracking-crosshair" x1="0" x2="0" y1="${top}" y2="${top+plotH}" stroke="rgba(20,43,56,.28)" stroke-dasharray="3 3" visibility="hidden"/>`;
  content += `<g id="tracking-chart-tip" visibility="hidden" pointer-events="none"><rect width="190" height="74" rx="6" fill="#102634" opacity=".96"/><text x="10" y="17" fill="#fff" font-size="9" data-tip="date"></text><text x="10" y="35" fill="#d9e0dd" font-size="9" data-tip="nav"></text><text x="10" y="51" fill="#d9e0dd" font-size="9" data-tip="day"></text><text x="10" y="65" fill="#d9e0dd" font-size="9" data-tip="bench"></text></g>`;
  content += `<rect id="tracking-chart-hit" x="${left}" y="${top}" width="${W-left-right}" height="${plotH}" fill="transparent"/>`;
  svg.innerHTML = content;
  const hit = svg.querySelector("#tracking-chart-hit");
  const cross = svg.querySelector("#tracking-crosshair");
  const tip = svg.querySelector("#tracking-chart-tip");
  hit.addEventListener("mousemove", event => {
    const rect = svg.getBoundingClientRect();
    const px = (event.clientX - rect.left) / rect.width * W;
    const ratio = Math.max(0, Math.min(1, (px - left) / (W - left - right)));
    const index = rows.length === 1 ? 0 : Math.round(ratio * (rows.length - 1));
    const row = rows[index];
    const xx = x(index);
    cross.setAttribute("x1", xx); cross.setAttribute("x2", xx); cross.setAttribute("visibility", "visible");
    tip.setAttribute("transform", `translate(${Math.min(Math.max(left, xx + 12), W - 202)},${top + 10})`);
    tip.setAttribute("visibility", "visible");
    tip.querySelector('[data-tip="date"]').textContent = row.date;
    tip.querySelector('[data-tip="nav"]').textContent = `组合 ${Number(row.nav).toFixed(4)}  ${fmt.pct(row.cumulative_return_pct)}`;
    tip.querySelector('[data-tip="day"]').textContent = `当日 ${fmt.pct(row.daily_return_pct)}  回撤 ${fmt.pct(row.drawdown_pct)}`;
    tip.querySelector('[data-tip="bench"]').textContent = `沪深300 ${Number(row.benchmark_nav || 1).toFixed(4)}  ${fmt.pct(row.benchmark_cumulative_pct)}`;
  });
  hit.addEventListener("mouseleave", () => {
    cross.setAttribute("visibility", "hidden");
    tip.setAttribute("visibility", "hidden");
  });
}

function renderTrackingPerformance() {
  const target = document.getElementById("tracking-performance");
  if (!target) return;
  const payload = state.trackingPerformance;
  if (!payload) {
    target.innerHTML = `<section class="panel"><div class="empty-state">正在读取历史五年与入选后表现</div></section>`;
    return;
  }
  const cohort = payload.cohorts.find(item => item.snapshot_date === state.cohortDate) || payload.cohorts?.[0];
  if (!cohort) {
    target.innerHTML = `<section class="panel"><div class="empty-state"><strong>尚无入选记录</strong><span>下一批 Top6 生成后开始积累。</span></div></section>`;
    return;
  }
  const summary = cohort.summary || {};
  const milestoneHeaders = (payload.milestones || []).map(item => `<th>入选后 ${escapeHtml(item.label)}</th>`).join("");
  const rows = cohort.stocks || [];
  target.innerHTML = `
    <section class="panel tracking-performance-panel">
      <div class="panel-head">
        <div><h2>Top6 历史与入选后表现</h2><span class="muted">入选前看长期履历，入选后看真实时点兑现</span></div>
        <label class="cohort-picker">查看批次 <select id="cohort-select">${payload.cohorts.map(item =>
          `<option value="${escapeHtml(item.snapshot_date)}" ${item.snapshot_date === cohort.snapshot_date ? "selected" : ""}>${escapeHtml(item.snapshot_date)}</option>`
        ).join("")}</select></label>
      </div>
      <div class="cohort-summary">
        <div><small>五年CAGR算术平均</small><strong>${fmt.pct(summary.average_cagr_5y_pct,2)}</strong><span>仅完整五年股票</span></div>
        <div><small>五年CAGR中位数</small><strong>${fmt.pct(summary.median_cagr_5y_pct,2)}</strong><span>降低极端值影响</span></div>
        <div><small>等权组合五年年化</small><strong>${fmt.pct(summary.equal_weight_basket_cagr_5y_pct,2)}</strong><span>不是个股CAGR简单平均</span></div>
        <div><small>五年历史覆盖</small><strong>${summary.five_year_coverage || 0} / ${summary.stock_count || 0}</strong><span>不足五年不参与平均</span></div>
      </div>
      <div class="table-scroll performance-scroll">
        <table class="data-table performance-table">
          <thead><tr>
            <th>股票与自然组合</th><th>入选前 1年</th><th>入选前 3年</th><th>入选前 5年</th><th>五年最大回撤</th><th>相对沪深300</th>
            <th>入选后至今</th><th>入场日</th>${milestoneHeaders}
          </tr></thead>
          <tbody>${rows.map(row => {
            const forward = row.forward || {};
            const milestones = forward.milestones || {};
            const trailing5 = row.has_5y
              ? signedPct(row.cagr_5y_pct)
              : `<span class="missing">不足五年</span><small class="cell-note">上市以来 ${fmt.pct(row.since_listing_cagr_pct)}</small>`;
            return `<tr data-code="${escapeHtml(row.code)}" tabindex="0" role="button" aria-label="查看${escapeHtml(row.name)}日K线">
              <td class="table-stock"><strong>${escapeHtml(row.name)}</strong><span>${escapeHtml(row.code)} · ${escapeHtml(row.combo_id)}</span></td>
              <td class="num">${signedPct(row.cagr_1y_pct)}</td><td class="num">${signedPct(row.cagr_3y_pct)}</td><td class="num">${trailing5}</td>
              <td class="num">${signedPct(row.max_drawdown_5y_pct)}</td><td class="num">${signedPct(row.excess_cagr_5y_pct)}</td>
              <td class="num">${forward.status === "跟踪中" ? signedPct(forward.current_return_pct) : `<span class="missing">${escapeHtml(forward.status || "等待")}</span>`}</td>
              <td class="num">${escapeHtml(forward.entry_date || "—")}</td>
              ${(payload.milestones || []).map(item => {
                const milestone = milestones[item.key] || {};
                return `<td class="num">${milestone.matured ? signedPct(milestone.return_pct) : `<span class="missing">未到期</span>`}</td>`;
              }).join("")}
            </tr>`;
          }).join("")}</tbody>
        </table>
      </div>
      <div class="tracking-method-note">
        <p><strong>入选前：</strong>截至 ${escapeHtml(cohort.snapshot_date)}，按前复权总回报价格计算；近五年收益可能包含估值扩张，是历史表现，不是未来收益预测。</p>
        <p><strong>入选后：</strong>从下一交易日首个有效开盘价起步，个股阶段表现不扣费；组合净值另按实际买卖扣除费用。长周期窗口未到时间会明确显示“未到期”。</p>
      </div>
    </section>`;
  document.getElementById("cohort-select")?.addEventListener("change", event => {
    state.cohortDate = event.target.value;
    renderTrackingPerformance();
  });
  const codes = rows.map(item => String(item.code));
  target.querySelectorAll("tr[data-code]").forEach(row => {
    const open = () => openStockModal(row.dataset.code, codes);
    row.addEventListener("click", open);
    row.addEventListener("keydown", event => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        open();
      }
    });
  });
}

async function refresh(stage = "all", force = false) {
  if (STATIC_MODE) {
    showToast("公网版为最新数据快照；重新筛选请在本机工作台操作。");
    return;
  }
  const buttons = document.querySelectorAll("#refresh-all, #refresh-chain, .refresh-stage");
  buttons.forEach(btn => btn.disabled = true);
  try {
    const result = await getJson("/api/refresh", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ stage, force })
    });
    showToast(result.message || "已启动");
    await pollStatus();
  } catch (error) {
    if (error.payload?.message) showToast(error.payload.message);
    else showToast(error.message);
  } finally { buttons.forEach(btn => btn.disabled = false); }
}

function initRefresh() {
  document.getElementById("refresh-all").addEventListener("click", () => refresh("all", true));
  document.getElementById("refresh-chain").addEventListener("click", () => refresh("export_validate", true));
  document.getElementById("reload-files").addEventListener("click", loadFiles);
  document.getElementById("stage-list").addEventListener("click", event => {
    const card = event.target.closest(".stage-card");
    if (!card) return;
    const index = [...document.getElementById("stage-list").children].indexOf(card);
    const stages = ["universe","financials","expert_screen","cross_match","technical_market_sentiment","export_validate","tracking"];
    refresh(stages[index], true);
  });
}

function setProcessTab(name) {
  document.querySelectorAll(".process-tab").forEach(button => {
    const active = button.dataset.processTab === name;
    button.classList.toggle("active", active);
    button.setAttribute("aria-selected", String(active));
    button.tabIndex = active ? 0 : -1;
  });
  document.querySelectorAll(".process-view").forEach(view => {
    view.classList.toggle("active", view.id === `process-${name}`);
  });
}

function initProcessTabs() {
  const tabs = [...document.querySelectorAll(".process-tab")];
  tabs.forEach((button, index) => {
    button.addEventListener("click", () => setProcessTab(button.dataset.processTab));
    button.addEventListener("keydown", event => {
      if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
      event.preventDefault();
      let next = index;
      if (event.key === "ArrowLeft") next = (index - 1 + tabs.length) % tabs.length;
      if (event.key === "ArrowRight") next = (index + 1) % tabs.length;
      if (event.key === "Home") next = 0;
      if (event.key === "End") next = tabs.length - 1;
      tabs[next].focus();
      setProcessTab(tabs[next].dataset.processTab);
    });
  });
  setProcessTab("sources");
}

let modalReturnFocus = null;
let modalLoadToken = 0;

function setModalNavigation() {
  const previous = document.getElementById("stock-prev");
  const next = document.getElementById("stock-next");
  const total = state.modalCodes.length;
  const index = state.modalIndex;
  previous.disabled = index <= 0;
  next.disabled = index < 0 || index >= total - 1;
  previous.setAttribute("aria-disabled", String(previous.disabled));
  next.setAttribute("aria-disabled", String(next.disabled));
  document.getElementById("modal-position").textContent =
    total > 0 && index >= 0 ? `${index + 1} / ${total}` : "1 / 1";
}

async function loadStockModal(code) {
  state.modalCode = code;
  setModalNavigation();
  const requestToken = ++modalLoadToken;
  let detail = null;
  if (!STATIC_MODE) {
    try { detail = await getJson(`/api/stock/${encodeURIComponent(code)}`); } catch {}
  }
  if (requestToken !== modalLoadToken) return;
  const stock = detail?.stock || findStock(code) || { code };
  let history = detail?.price_history || [];
  if (!history.length && STATIC_MODE) {
    if (!state.priceCache.has(code)) {
      try {
        state.priceCache.set(
          code,
          await getJson(assetUrl(`api/prices/${encodeURIComponent(code)}.json`, true))
        );
      } catch {
        state.priceCache.set(code, []);
      }
    }
    history = state.priceCache.get(code) || [];
  }
  const latestKlineDate = detail?.kline_as_of || history.at(-1)?.date || "--";
  document.getElementById("modal-code").textContent = `${stock.code || code} · ${stock.industry || "行业待同步"}`;
  document.getElementById("stock-modal-title").textContent = stock.name || "股票详情";
  document.getElementById("modal-score").innerHTML = stock.second_stage_score !== undefined
    ? `<strong>${fmt.score(stock.second_stage_score)}</strong><span>综合分</span>`
    : `<strong>${fmt.score(stock[`score_${state.expert}`] || stock.data_coverage * 100)}</strong><span>${stock[`score_${state.expert}`] !== undefined ? "专家筛选分" : "数据覆盖"}</span>`;
  renderMetricRack(stock);
  document.getElementById("modal-comment").textContent = stock.comment || buildFallbackComment(stock);
  document.getElementById("chart-asof").textContent = String(latestKlineDate).slice(0, 10);
  renderKline(history, stock.free_shares);
}

async function openStockModal(code, orderedCodes = null) {
  modalReturnFocus = document.activeElement;
  const codes = Array.isArray(orderedCodes) && orderedCodes.length
    ? orderedCodes.map(String)
    : [String(code)];
  state.modalCodes = codes;
  state.modalIndex = codes.indexOf(String(code));
  if (state.modalIndex < 0) {
    state.modalCodes = [String(code)];
    state.modalIndex = 0;
  }
  const modal = document.getElementById("stock-modal");
  modal.classList.remove("closing");
  modal.classList.add("open");
  modal.setAttribute("aria-hidden", "false");
  document.body.style.overflow = "hidden";
  const shell = document.querySelector(".app-shell");
  if (shell) shell.inert = true;
  await loadStockModal(String(code));
  requestAnimationFrame(() => document.getElementById("modal-close").focus());
}

async function navigateStock(direction) {
  const nextIndex = state.modalIndex + direction;
  if (nextIndex < 0 || nextIndex >= state.modalCodes.length) return;
  const originId = document.activeElement?.id;
  state.modalIndex = nextIndex;
  await loadStockModal(state.modalCodes[nextIndex]);
  if (originId === "stock-next" && document.getElementById("stock-next").disabled) {
    document.getElementById("stock-prev").focus();
  } else if (originId === "stock-prev" && document.getElementById("stock-prev").disabled) {
    document.getElementById("stock-next").focus();
  }
}

function findStock(code) {
  if (!state.dashboard) return null;
  const finalStock = (state.dashboard.final_pool || []).find(row => String(row.code) === String(code));
  if (finalStock) return finalStock;
  const second = (state.scoringRows || []).find(row => String(row.code) === String(code));
  if (second) return second;
  for (const expert of Object.values(state.expertsData || {})) {
    const found = (expert.top10 || []).find(row => String(row.code) === String(code));
    if (found) return found;
  }
  for (const combo of state.tracking?.combos || []) {
    const found = (combo.latest_stocks || []).find(row => String(row.code) === String(code));
    if (found) return found;
  }
  for (const cohort of state.trackingPerformance?.cohorts || []) {
    const found = (cohort.stocks || []).find(row => String(row.code) === String(code));
    if (found) return { ...found, name: found.name || code };
  }
  return null;
}

function renderMetricRack(stock) {
  const peBasis = stock.pe_pct_basis || "历史";
  const metrics = [
    ["PE TTM", fmt.num(stock.pe_ttm,1)], ["PB", fmt.num(stock.pb,2)],
    ["20日收益", fmt.pct(stock.ret20)], ["60日收益", fmt.pct(stock.ret60)],
    ["总市值", fmt.money(stock.total_mv)], ["ROE", `${fmt.num(stock.roe3_avg,1)}%`],
    ["FCF转换率", fmt.num(stock.fcf_conversion,2)], [`PE分位（${peBasis}）`, `${fmt.num(stock.pe_pct5y,1)}%`],
    ["双源核验", stock.validation_status || "—"], ["核验得分", fmt.score(stock.validation_score)]
  ];
  document.getElementById("modal-metrics").innerHTML = metrics.map(([label,value]) =>
    `<div class="metric-cell"><small>${label}</small><strong>${value}</strong></div>`
  ).join("");
}

function buildFallbackComment(stock) {
  return `${stock.name || "该股"}入选主要基于专家框架下的基本面与估值表现。当前应继续核对最新财报中的现金流、利润率、负债与估值分位；本弹窗仅为研究档案，不构成投资建议。`;
}

function renderKline(rawRows, freeShares) {
  const svg = document.getElementById("kline-chart");
  const sourceRows = rawRows.slice(-181).map(row => ({
    date: String(row.date || "").slice(0,10), open: Number(row.open), close: Number(row.close),
    high: Number(row.high), low: Number(row.low), volume: Number(row.amount || row.volume || 0),
    pct_change: Number(row.pct_change),
    turnover: Number(row.turnover)
  })).filter(row => [row.open,row.close,row.high,row.low].every(Number.isFinite));
  const shareCount = Number(freeShares);
  const rows = sourceRows.slice(-180).map((row, index, values) => {
    const previousClose = index > 0 ? values[index - 1].close : NaN;
    const pctChange = Number.isFinite(row.pct_change)
      ? row.pct_change
      : Number.isFinite(previousClose) && previousClose > 0
        ? (row.close / previousClose - 1) * 100
        : NaN;
    const turnover = Number.isFinite(row.turnover)
      ? row.turnover
      : Number.isFinite(shareCount) && shareCount > 0
        ? row.volume * 100 / shareCount * 100
        : NaN;
    return {...row, pct_change: pctChange, turnover};
  });
  if (!rows.length) {
    svg.innerHTML = `<text x="430" y="170" text-anchor="middle" fill="#687a82" font-size="13">暂无可用日K数据</text>`;
    return;
  }
  const movingAverage = period => rows.map((_, index) => {
    if (index + 1 < period) return null;
    const values = rows.slice(index + 1 - period, index + 1).map(row => row.close);
    return values.reduce((sum, value) => sum + value, 0) / period;
  });
  const ma5 = movingAverage(5);
  const ma10 = movingAverage(10);
  const ma20 = movingAverage(20);
  const W = 860, H = 340, left = 44, right = 18, top = 24, priceH = 230, gap = 24, volH = 62;
  const lows = rows.map(r=>r.low), highs = rows.map(r=>r.high);
  const min = Math.min(...lows), max = Math.max(...highs);
  const pad = (max-min)*0.06 || 1;
  const y = v => top + (max+pad-v)/(max-min+2*pad)*priceH;
  const maxVol = Math.max(...rows.map(r=>r.volume),1);
  const step = (W-left-right)/rows.length;
  const candleW = Math.max(1.4, Math.min(6, step*0.65));
  const xPosition = index => left + step*index + step/2;
  const linePath = values => {
    const points = values
      .map((value, index) => value === null || !Number.isFinite(value) ? null : `${xPosition(index)},${y(value)}`)
      .filter(Boolean);
    return points.length ? `M ${points.join(" L ")}` : "";
  };
  let content = `<defs><linearGradient id="volFade" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#1a7568" stop-opacity=".55"/><stop offset="1" stop-color="#1a7568" stop-opacity=".08"/></linearGradient></defs>`;
  for (let i=0;i<5;i++) {
    const yy = top + i/4*priceH;
    const value = max+pad - i/4*(max-min+2*pad);
    content += `<line x1="${left}" x2="${W-right}" y1="${yy}" y2="${yy}" stroke="rgba(16,38,52,.09)" stroke-width="1"/><text x="${left-8}" y="${yy+4}" text-anchor="end" font-family="Cascadia Mono" font-size="9" fill="#687a82">${value.toFixed(1)}</text>`;
  }
  rows.forEach((r,i) => {
    const x = xPosition(i);
    const up = r.close >= r.open;
    const isLimitUp = Number.isFinite(r.pct_change) && r.pct_change >= 9.5;
    const color = isLimitUp ? "#5b2a86" : up ? "#c54538" : "#1a7568";
    const bodyTop = y(Math.max(r.open,r.close));
    const bodyH = Math.max(1, Math.abs(y(r.open)-y(r.close)));
    content += `<line x1="${x}" x2="${x}" y1="${y(r.high)}" y2="${y(r.low)}" stroke="${color}" stroke-width="1"/>`;
    content += `<rect x="${x-candleW/2}" y="${bodyTop}" width="${candleW}" height="${bodyH}" fill="${isLimitUp ? "#5b2a86" : up ? "#f4ded9" : color}" stroke="${color}" stroke-width="1"/>`;
    const vh = r.volume/maxVol*volH;
    content += `<rect x="${x-candleW/2}" y="${top+priceH+gap+volH-vh}" width="${candleW}" height="${vh}" fill="${isLimitUp ? "#7b52a0" : up ? "#d9958c" : "#6d9f95"}" opacity=".78"/>`;
  });
  [
    [ma5, "#c77b2b"],
    [ma10, "#2f7190"],
    [ma20, "#66736f"],
  ].forEach(([values, color]) => {
    content += `<path d="${linePath(values)}" fill="none" stroke="${color}" stroke-width="1.35" stroke-linecap="round" stroke-linejoin="round" vector-effect="non-scaling-stroke"/>`;
  });
  const stepLabel = Math.max(1,Math.floor(rows.length/6));
  rows.forEach((r,i) => {
    if (i%stepLabel===0 || i===rows.length-1) {
      const x = xPosition(i);
      content += `<text x="${x}" y="${H-8}" text-anchor="middle" font-family="Cascadia Mono" font-size="8" fill="#687a82">${r.date.slice(5)}</text>`;
    }
  });
  content += `<rect id="hover-band" x="0" y="${top}" width="${W}" height="${priceH+gap+volH}" fill="transparent"/>`;
  svg.innerHTML = content;
  const tooltip = document.createElementNS("http://www.w3.org/2000/svg","g");
  tooltip.setAttribute("id","chart-tooltip"); tooltip.style.pointerEvents = "none"; tooltip.style.display = "none";
  tooltip.innerHTML = `<rect width="178" height="98" rx="6" fill="#102634" opacity=".95"/><text x="10" y="17" fill="#fff" font-size="9" id="tip-date"></text><text x="10" y="34" fill="#d9e0dd" font-size="9" id="tip-price"></text><text x="10" y="50" fill="#d9e0dd" font-size="9" id="tip-range"></text><text x="10" y="66" fill="#d9e0dd" font-size="9" id="tip-pct"></text><text x="98" y="66" fill="#d9e0dd" font-size="9" id="tip-turnover"></text><text x="10" y="84" fill="#d9e0dd" font-size="9" id="tip-volume"></text>`;
  svg.appendChild(tooltip);
  svg.onmousemove = event => {
    const rect = svg.getBoundingClientRect();
    const x = (event.clientX-rect.left)/rect.width*W;
    if (x < left || x > W-right) { tooltip.style.display="none"; return; }
    const idx = Math.max(0,Math.min(rows.length-1,Math.floor((x-left)/step)));
    const r = rows[idx];
    const tx = Math.min(Math.max(left, x+12), W-188);
    tooltip.setAttribute("transform", `translate(${tx},${top+10})`);
    tooltip.style.display = "block";
    tooltip.querySelector("#tip-date").textContent = r.date;
    tooltip.querySelector("#tip-price").textContent = `收 ${r.close.toFixed(2)}  开 ${r.open.toFixed(2)}`;
    tooltip.querySelector("#tip-range").textContent = `高 ${r.high.toFixed(2)}  低 ${r.low.toFixed(2)}`;
    tooltip.querySelector("#tip-pct").textContent = `涨跌 ${Number.isFinite(r.pct_change) ? `${r.pct_change >= 0 ? "+" : ""}${r.pct_change.toFixed(2)}%` : "—"}`;
    tooltip.querySelector("#tip-turnover").textContent = `换手 ${Number.isFinite(r.turnover) ? `${r.turnover.toFixed(2)}%` : "—"}`;
    tooltip.querySelector("#tip-volume").textContent = `成交量 ${fmt.money(r.volume)}`;
  };
  svg.onmouseleave = () => { tooltip.style.display = "none"; };
}

function closeModal() {
  const modal = document.getElementById("stock-modal");
  if (!modal.classList.contains("open") || modal.classList.contains("closing")) return;
  modal.classList.add("closing");
  setTimeout(() => {
    modal.classList.remove("open", "closing");
    modal.setAttribute("aria-hidden", "true");
    document.body.style.overflow = "";
    const shell = document.querySelector(".app-shell");
    if (shell) shell.inert = false;
    state.modalCode = null;
    state.modalCodes = [];
    state.modalIndex = -1;
    if (modalReturnFocus && typeof modalReturnFocus.focus === "function") {
      modalReturnFocus.focus();
    }
  }, 120);
}

function initModal() {
  document.getElementById("modal-close").addEventListener("click", closeModal);
  document.getElementById("stock-prev").addEventListener("click", () => navigateStock(-1));
  document.getElementById("stock-next").addEventListener("click", () => navigateStock(1));
  document.getElementById("stock-modal").addEventListener("click", event => {
    if (event.target.id === "stock-modal") closeModal();
  });
  document.addEventListener("keydown", event => {
    const modal = document.getElementById("stock-modal");
    if (!modal.classList.contains("open")) return;
    if (event.key === "Escape") {
      closeModal();
      return;
    }
    if (event.key === "ArrowUp" || event.key === "ArrowDown") {
      event.preventDefault();
      navigateStock(event.key === "ArrowUp" ? -1 : 1);
      return;
    }
    if (event.key !== "Tab") return;
    const focusable = [...modal.querySelectorAll(
      'button:not([disabled]), a[href], [tabindex]:not([tabindex="-1"])'
    )].filter(element => element.offsetParent !== null);
    if (!focusable.length) return;
    const first = focusable[0];
    const last = focusable[focusable.length - 1];
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  });
}

function startClock() {
  const tick = () => {
    document.getElementById("clock").textContent = new Date().toLocaleTimeString("zh-CN", { hour12: false });
  };
  tick();
  setInterval(tick, 1000);
}

async function bootstrap() {
  initNav(); initRefresh(); initProcessTabs(); initModal(); startClock();
  if (STATIC_MODE) {
    document.getElementById("refresh-all").textContent = "公网只读";
    document.getElementById("refresh-all").title = "公网版展示最新已发布快照";
    document.getElementById("refresh-chain").textContent = "查看快照";
  }
  await pollStatus();
  await loadDashboard();
  await ensurePageData(pageAliases[location.hash.replace("#", "")] || "overview");
  if (!STATIC_MODE) {
    setInterval(async () => {
      const previousState = state.status?.state;
      const previousSnapshot = state.status?.latest_snapshot;
      await pollStatus();
      if (state.status?.state === "complete" && (previousState !== "complete" || previousSnapshot !== state.status?.latest_snapshot)) {
        state.expertsData = null;
        state.scoringRows = null;
        state.tracking = null;
        state.trackingPerformance = null;
        state.trackingDetails.clear();
        state.priceCache.clear();
        await loadDashboard(true);
        const currentPage = pageAliases[location.hash.replace("#", "")] || "overview";
        if (currentPage === "experts") await loadExperts();
        if (currentPage === "scoring") await loadScoring();
        if (currentPage === "tracking") await loadTracking(true);
        if (currentPage === "process") await loadFiles();
        if (currentPage === "process") await loadSources(true);
      }
    }, 2500);
  } else {
    setInterval(async () => {
      try {
        const url = new URL("api/status.json", document.baseURI);
        url.searchParams.set("ts", String(Date.now()));
        const next = await getJson(url.href);
        if (
          next.latest_snapshot !== state.status?.latest_snapshot ||
          next.generated_at !== state.status?.generated_at
        ) {
          location.replace(`${location.pathname}?v=${Date.now()}${location.hash}`);
        }
      } catch {
        return;
      }
    }, 60000);
  }
}

document.addEventListener("DOMContentLoaded", bootstrap);
