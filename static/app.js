const state = {
  status: null,
  dashboard: null,
  expertsData: null,
  scoringRows: null,
  sources: null,
  files: [],
  priceCache: new Map(),
  loading: { experts: null, scoring: null, process: null },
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
    cross_match: "交集分析", technical_market_sentiment: "双源核验与打分", export_validate: "CSV与校验"
  };
  const descriptions = {
    universe: "主板范围、ST与停牌状态", financials: "十年财务、五年估值、七年分红",
    expert_screen: "权重归一与Top10", cross_match: "共识池与唯一候选",
    technical_market_sentiment: "财务双源核验、K线与市场数据", export_validate: "CSV模板字段和最终池"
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
    const stages = ["universe","financials","expert_screen","cross_match","technical_market_sentiment","export_validate"];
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
        state.priceCache.clear();
        await loadDashboard(true);
        const currentPage = pageAliases[location.hash.replace("#", "")] || "overview";
        if (currentPage === "experts") await loadExperts();
        if (currentPage === "scoring") await loadScoring();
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
