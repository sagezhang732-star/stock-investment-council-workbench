window.__ModuleLoader__.load({
  id: "dsh-task-tracker",
  factory: (require) => {
    const React = require("react");
    const h = React.createElement;
    const { useEffect, useSyncExternalStore } = React;
    const module = { exports: {} };
    const exports = module.exports;
    Object.defineProperty(exports, Symbol.toStringTag, { value: "Module" });

    const PANEL_ID = "task-tracker";
    const API = "/api/dsh-task-tracker";
    const STYLE_ID = "dsh-task-tracker-style";
    const BADGE_CLASS = "dsh-task-tracker-dock-badge";

    const runtime = {
      state: null,
      loading: true,
      busy: null,
      notice: null,
      listeners: new Set(),
      pollTimer: null,
      observer: null,
      paintQueued: false,
    };
    runtime.snapshot = { ...runtime };

    function emit(patch) {
      runtime.state = patch && Object.hasOwn(patch, "state")
        ? patch.state
        : runtime.state;
      for (const key of Object.keys(patch || {})) {
        if (key !== "state") runtime[key] = patch[key];
      }
      runtime.snapshot = { ...runtime };
      for (const listener of runtime.listeners) {
        try {
          listener();
        } catch {
          // Keep the shared store alive when one subscriber fails.
        }
      }
      queueBadgePaint();
    }

    function subscribe(listener) {
      runtime.listeners.add(listener);
      return () => runtime.listeners.delete(listener);
    }

    function useTrackerState() {
      return useSyncExternalStore(subscribe, () => runtime.snapshot, () => runtime.snapshot);
    }

    async function requestJson(pathname, init) {
      const response = await fetch(`${API}${pathname}`, {
        cache: "no-store",
        ...init,
        headers: {
          ...(init?.body ? { "content-type": "application/json" } : {}),
          ...(init?.headers || {}),
        },
      });
      const payload = await response.json().catch(() => ({}));
      if (!response.ok) {
        const error = new Error(payload.error || `跟踪器返回 ${response.status}`);
        error.payload = payload;
        throw error;
      }
      return payload;
    }

    async function refreshState(silent = true) {
      try {
        const state = await requestJson("/state");
        emit({ state, loading: false, notice: silent ? runtime.notice : null });
      } catch (error) {
        if (!silent || !runtime.state) {
          emit({
            loading: false,
            notice: {
              tone: "error",
              text: error instanceof Error ? error.message : String(error),
            },
          });
        }
      }
      return runtime.state;
    }

    async function continueTask(taskName) {
      if (runtime.busy) return;
      emit({ busy: taskName, notice: null });
      try {
        const payload = await requestJson("/run", {
          method: "POST",
          body: JSON.stringify({ taskName }),
        });
        emit({
          state: payload.state || runtime.state,
          busy: null,
          notice: { tone: "success", text: payload.message || "任务已重新启动。" },
        });
      } catch (error) {
        emit({
          state: error.payload?.state || runtime.state,
          busy: null,
          notice: { tone: "error", text: error instanceof Error ? error.message : String(error) },
        });
      }
    }

    function queueBadgePaint() {
      if (runtime.paintQueued || typeof document === "undefined") return;
      runtime.paintQueued = true;
      queueMicrotask(() => {
        runtime.paintQueued = false;
        paintDockBadge();
      });
    }

    function paintDockBadge() {
      if (typeof document === "undefined") return;
      const button = document.querySelector(`.dshdock-item[data-panel-id="${PANEL_ID}"]`);
      const existing = button?.querySelector(`.${BADGE_CLASS}`) || null;
      const count = Math.max(0, Number(runtime.state?.badgeCount || 0));
      if (!button || !count) {
        existing?.remove();
        return;
      }
      const badge = existing || document.createElement("span");
      badge.className = BADGE_CLASS;
      badge.textContent = count > 99 ? "99+" : String(count);
      badge.setAttribute("aria-label", `${count} 个定时任务异常`);
      badge.setAttribute("title", `${count} 个定时任务异常`);
      badge.style.cssText = [
        "position:absolute",
        "top:-7px",
        "right:-7px",
        "z-index:12",
        "min-width:22px",
        "height:22px",
        "padding:0 5px",
        "display:grid",
        "place-items:center",
        "box-sizing:border-box",
        "border-radius:999px",
        "border:2px solid rgba(255,255,255,.92)",
        "background:#e5484d",
        "color:#ffffff",
        "font-family:ui-sans-serif,-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif",
        "font-size:12px",
        "font-weight:900",
        "line-height:1",
        "letter-spacing:-.02em",
        "box-shadow:0 3px 10px rgba(190,25,35,.45)",
        "pointer-events:none",
        "transform:scale(calc(1 / var(--dshdock-scale, 1)))",
        "transform-origin:top right",
      ].join(";");
      if (!existing) button.appendChild(badge);
    }

    function startBadgeObserver() {
      if (typeof document === "undefined" || typeof MutationObserver === "undefined") return;
      runtime.observer = new MutationObserver(() => queueBadgePaint());
      runtime.observer.observe(document.body || document.documentElement, {
        childList: true,
        subtree: true,
      });
      queueBadgePaint();
    }

    const CSS = String.raw`
      .dtt-page {
        --dtt-ink: #17252f;
        --dtt-muted: #586971;
        --dtt-bg: #f1f4f0;
        --dtt-card: #ffffff;
        --dtt-border: rgba(23,37,47,.14);
        --dtt-accent: #176b73;
        --dtt-red: #d9474f;
        --dtt-green: #248468;
        --dtt-amber: #b47820;
        position: relative;
        width: 100%;
        height: 100%;
        min-height: 0;
        overflow: auto;
        background:
          radial-gradient(circle at 12% 2%, color-mix(in srgb, var(--dtt-accent) 10%, transparent), transparent 30rem),
          var(--dtt-bg);
        color: var(--dtt-ink);
        font-family: "Microsoft YaHei UI", "PingFang SC", ui-sans-serif, sans-serif;
      }
      .dtt-page * { box-sizing: border-box; }
      .dtt-wrap { width: min(1180px, 100%); margin: 0 auto; padding: 34px 38px 64px; }
      .dtt-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 24px; margin-bottom: 22px; }
      .dtt-title { display: flex; align-items: center; gap: 13px; }
      .dtt-title-mark {
        width: 46px; height: 46px; display: grid; place-items: center; flex: 0 0 auto;
        border-radius: 14px; color: #fff; background: #173447;
        box-shadow: 0 10px 24px rgba(23,52,71,.2);
      }
      .dtt-title h1 { margin: 0; font-family: "STZhongsong", "Songti SC", serif; font-size: 30px; line-height: 1.15; font-weight: 600; letter-spacing: -.02em; }
      .dtt-title p { margin: 5px 0 0; color: var(--dtt-muted); font-size: 12px; }
      .dtt-head-tools { display: flex; align-items: center; gap: 9px; }
      .dtt-btn {
        min-height: 38px; padding: 8px 14px; border: 1px solid var(--dtt-border); border-radius: 10px;
        background: var(--dtt-card); color: var(--dtt-ink); cursor: pointer; font: inherit; font-size: 12px; font-weight: 650;
      }
      .dtt-btn:hover:not(:disabled) { border-color: color-mix(in srgb, var(--dtt-accent) 55%, var(--dtt-border)); }
      .dtt-btn:focus-visible { outline: 2px solid var(--dtt-accent); outline-offset: 2px; }
      .dtt-btn:disabled { opacity: .48; cursor: default; }
      .dtt-btn-primary { border-color: #176b73; background: #176b73; color: #fff; box-shadow: 0 6px 18px rgba(23,107,115,.2); }
      .dtt-btn-danger { border-color: color-mix(in srgb, var(--dtt-red) 58%, transparent); background: var(--dtt-red); color: #fff; }
      .dtt-btn-ghost { background: transparent; }
      .dtt-active { font-family: "Cascadia Mono", Consolas, monospace; font-size: 10px; color: var(--dtt-muted); }

      .dtt-hero {
        display: grid; grid-template-columns: auto minmax(0, 1fr) auto; align-items: center; gap: 18px;
        padding: 20px 22px; margin-bottom: 16px; border: 1px solid var(--dtt-border); border-radius: 18px;
        background: color-mix(in srgb, var(--dtt-card) 88%, transparent);
        box-shadow: 0 16px 44px rgba(23,37,47,.06);
      }
      .dtt-hero.is-error { border-color: color-mix(in srgb, var(--dtt-red) 46%, var(--dtt-border)); background: color-mix(in srgb, var(--dtt-red) 8%, var(--dtt-card)); }
      .dtt-hero.is-running { border-color: color-mix(in srgb, var(--dtt-accent) 36%, var(--dtt-border)); }
      .dtt-hero-count {
        min-width: 66px; height: 66px; padding: 0 12px; display: grid; place-items: center; border-radius: 20px;
        background: var(--dtt-ink); color: #fff; font-family: "Cascadia Mono", Consolas, monospace; font-size: 30px; font-weight: 800;
      }
      .dtt-hero.is-error .dtt-hero-count { background: var(--dtt-red); box-shadow: 0 10px 26px color-mix(in srgb, var(--dtt-red) 34%, transparent); }
      .dtt-hero.is-ok .dtt-hero-count { background: var(--dtt-green); }
      .dtt-hero h2 { margin: 0 0 4px; font-family: "STZhongsong", "Songti SC", serif; font-size: 23px; line-height: 1.2; font-weight: 600; }
      .dtt-hero p { margin: 0; color: var(--dtt-muted); font-size: 12px; line-height: 1.65; }
      .dtt-hero-facts { display: grid; gap: 3px; min-width: 180px; padding-left: 18px; border-left: 1px solid var(--dtt-border); }
      .dtt-hero-facts small { color: var(--dtt-muted); font-size: 9px; }
      .dtt-hero-facts strong { font-family: "Cascadia Mono", Consolas, monospace; font-size: 13px; font-weight: 600; }
      .dtt-hero-facts strong.is-bad { color: var(--dtt-red); }

      .dtt-notice { margin-bottom: 14px; padding: 11px 14px; border-radius: 11px; font-size: 12px; border: 1px solid var(--dtt-border); background: var(--dtt-card); }
      .dtt-notice.success { color: var(--dtt-green); border-color: color-mix(in srgb, var(--dtt-green) 36%, var(--dtt-border)); }
      .dtt-notice.error { color: var(--dtt-red); border-color: color-mix(in srgb, var(--dtt-red) 36%, var(--dtt-border)); }

      .dtt-task { margin-top: 16px; border: 1px solid var(--dtt-border); border-radius: 18px; overflow: hidden; background: var(--dtt-card); box-shadow: 0 14px 36px rgba(23,37,47,.05); }
      .dtt-task.is-error { border-color: color-mix(in srgb, var(--dtt-red) 40%, var(--dtt-border)); }
      .dtt-task-head { display: flex; align-items: center; justify-content: space-between; gap: 20px; padding: 20px 22px; }
      .dtt-task-title { display: flex; align-items: center; gap: 11px; min-width: 0; }
      .dtt-dot { width: 10px; height: 10px; flex: 0 0 auto; border-radius: 50%; background: var(--dtt-green); box-shadow: 0 0 0 5px color-mix(in srgb, var(--dtt-green) 14%, transparent); }
      .dtt-task.is-error .dtt-dot { background: var(--dtt-red); box-shadow: 0 0 0 5px color-mix(in srgb, var(--dtt-red) 16%, transparent); }
      .dtt-task.is-running .dtt-dot { background: var(--dtt-accent); animation: dtt-pulse 1.2s ease-in-out infinite; }
      .dtt-task h3 { margin: 0; font-size: 16px; line-height: 1.3; font-weight: 700; }
      .dtt-task-id { margin-top: 2px; color: var(--dtt-muted); font-family: "Cascadia Mono", Consolas, monospace; font-size: 9px; }
      .dtt-task-actions { display: flex; align-items: center; gap: 8px; flex: 0 0 auto; }
      .dtt-state { display: inline-flex; align-items: center; min-height: 28px; padding: 0 10px; border-radius: 999px; border: 1px solid var(--dtt-border); color: var(--dtt-muted); font-size: 10px; }
      .dtt-task.is-error .dtt-state { color: var(--dtt-red); border-color: color-mix(in srgb, var(--dtt-red) 35%, var(--dtt-border)); background: color-mix(in srgb, var(--dtt-red) 8%, transparent); }

      .dtt-facts { display: grid; grid-template-columns: repeat(4, minmax(0,1fr)); border-top: 1px solid var(--dtt-border); border-bottom: 1px solid var(--dtt-border); background: color-mix(in srgb, var(--dtt-ink) 3%, transparent); }
      .dtt-fact { padding: 13px 18px; border-left: 1px solid var(--dtt-border); min-width: 0; }
      .dtt-fact:first-child { border-left: 0; }
      .dtt-fact small { display: block; color: var(--dtt-muted); font-size: 9px; }
      .dtt-fact strong { display: block; margin-top: 3px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-family: "Cascadia Mono", Consolas, monospace; font-size: 12px; font-weight: 600; }
      .dtt-fact strong.bad { color: var(--dtt-red); }

      .dtt-section { padding: 20px 22px; border-top: 1px solid var(--dtt-border); }
      .dtt-section:first-of-type { border-top: 0; }
      .dtt-section-title { display: flex; align-items: center; justify-content: space-between; gap: 14px; margin-bottom: 12px; }
      .dtt-section-title h4 { margin: 0; font-size: 13px; font-weight: 700; }
      .dtt-section-title span { color: var(--dtt-muted); font-size: 10px; }
      .dtt-progress { height: 8px; border-radius: 999px; overflow: hidden; background: color-mix(in srgb, var(--dtt-ink) 9%, transparent); }
      .dtt-progress i { display: block; height: 100%; border-radius: inherit; background: var(--dtt-accent); transition: width 260ms ease; }
      .dtt-pipeline-message { margin: 9px 0 0; color: var(--dtt-muted); font-size: 11px; }

      .dtt-issue { padding: 15px 16px; margin-top: 10px; border: 1px solid color-mix(in srgb, var(--dtt-red) 28%, var(--dtt-border)); border-radius: 12px; background: color-mix(in srgb, var(--dtt-red) 5%, transparent); }
      .dtt-issue.is-warning { border-color: color-mix(in srgb, var(--dtt-amber) 35%, var(--dtt-border)); background: color-mix(in srgb, var(--dtt-amber) 6%, transparent); }
      .dtt-issue.is-info { border-color: var(--dtt-border); background: transparent; }
      .dtt-issue-head { display: flex; align-items: baseline; gap: 9px; }
      .dtt-issue-index { color: var(--dtt-red); font-family: "Cascadia Mono", Consolas, monospace; font-size: 10px; font-weight: 800; }
      .dtt-issue h5 { margin: 0; font-size: 13px; font-weight: 700; }
      .dtt-issue p { margin: 6px 0 0; color: var(--dtt-muted); font-size: 11px; line-height: 1.7; }
      .dtt-issue-advice { margin-top: 8px; padding: 9px 11px; border-radius: 8px; background: color-mix(in srgb, var(--dtt-ink) 5%, transparent); color: var(--dtt-ink); font-size: 11px; line-height: 1.65; }
      .dtt-issue-advice strong { color: var(--dtt-accent); }

      .dtt-details { margin-top: 10px; border: 1px solid var(--dtt-border); border-radius: 11px; padding: 0 13px; background: color-mix(in srgb, var(--dtt-ink) 2%, transparent); }
      .dtt-details summary { min-height: 40px; display: flex; align-items: center; cursor: pointer; font-size: 11px; font-weight: 650; }
      .dtt-trace { margin: 0 0 12px; padding: 12px; overflow: auto; border-radius: 8px; background: #17232b; color: #dce7e9; font-family: "Cascadia Mono", Consolas, monospace; font-size: 10px; line-height: 1.7; white-space: pre-wrap; }
      .dtt-resolved-row { display: grid; grid-template-columns: 142px minmax(0,1fr); gap: 12px; padding: 10px 0; border-top: 1px solid var(--dtt-border); }
      .dtt-resolved-row:first-of-type { border-top: 0; }
      .dtt-resolved-row time { color: var(--dtt-muted); font-family: "Cascadia Mono", Consolas, monospace; font-size: 9px; }
      .dtt-resolved-row strong { display: block; font-size: 11px; }
      .dtt-resolved-row p { margin: 3px 0 0; color: var(--dtt-muted); font-size: 10px; line-height: 1.6; }
      .dtt-log { max-height: 340px; overflow: auto; border: 1px solid var(--dtt-border); border-radius: 11px; }
      .dtt-log-row { display: grid; grid-template-columns: 132px 78px 92px minmax(0,1fr); gap: 10px; padding: 8px 11px; border-bottom: 1px solid var(--dtt-border); align-items: baseline; font-size: 10px; }
      .dtt-log-row:last-child { border-bottom: 0; }
      .dtt-log-row.error { background: color-mix(in srgb, var(--dtt-red) 7%, transparent); }
      .dtt-log-row time, .dtt-log-stage { color: var(--dtt-muted); font-family: "Cascadia Mono", Consolas, monospace; font-size: 9px; }
      .dtt-log-level { font-weight: 700; }
      .dtt-log-row.error .dtt-log-level, .dtt-log-row.error .dtt-log-message { color: var(--dtt-red); }
      .dtt-log-message { line-height: 1.5; overflow-wrap: anywhere; }
      .dtt-loading { min-height: 100%; display: grid; place-items: center; padding: 48px; color: var(--dtt-muted); }
      .dtt-empty { padding: 18px; border: 1px dashed var(--dtt-border); border-radius: 11px; color: var(--dtt-muted); font-size: 11px; text-align: center; }
      .dtt-foot { margin-top: 18px; display: flex; flex-wrap: wrap; gap: 8px 18px; color: var(--dtt-muted); font-size: 10px; }

      .${BADGE_CLASS} { font-variant-numeric: tabular-nums; }
      @keyframes dtt-pulse { 0%,100% { opacity: 1; transform: scale(1); } 50% { opacity: .46; transform: scale(.82); } }
      @media (prefers-reduced-motion: reduce) {
        .dtt-page *, .dtt-page *::before, .dtt-page *::after { animation-duration: .001ms !important; transition-duration: .001ms !important; }
      }
      @media (max-width: 860px) {
        .dtt-wrap { padding: 24px 20px 48px; }
        .dtt-head { align-items: flex-start; }
        .dtt-hero { grid-template-columns: auto minmax(0,1fr); }
        .dtt-hero-facts { grid-column: 1 / -1; grid-template-columns: repeat(2,1fr); padding: 13px 0 0; border-left: 0; border-top: 1px solid var(--dtt-border); }
        .dtt-facts { grid-template-columns: repeat(2,minmax(0,1fr)); }
        .dtt-fact:nth-child(3) { border-left: 0; border-top: 1px solid var(--dtt-border); }
        .dtt-fact:nth-child(4) { border-top: 1px solid var(--dtt-border); }
        .dtt-task-head { align-items: flex-start; flex-direction: column; }
        .dtt-task-actions { width: 100%; justify-content: space-between; }
        .dtt-log-row { grid-template-columns: 118px 66px minmax(0,1fr); }
        .dtt-log-stage { display: none; }
      }
    `;

    function installStyle() {
      if (typeof document === "undefined" || document.getElementById(STYLE_ID)) return;
      const style = document.createElement("style");
      style.id = STYLE_ID;
      style.textContent = CSS;
      document.head.appendChild(style);
    }

    function TrackerIcon({ size = 20 }) {
      return h(
        "svg",
        {
          width: size, height: size, viewBox: "0 0 24 24", fill: "none",
          stroke: "currentColor", strokeWidth: 1.7, strokeLinecap: "round", strokeLinejoin: "round",
          "aria-hidden": "true",
        },
        h("rect", { x: 3.5, y: 4.5, width: 17, height: 16, rx: 3 }),
        h("path", { d: "M8 3v3m8-3v3M3.5 9h17M7.5 13h3m-3 3h6" }),
        h("circle", { cx: 17.4, cy: 6.1, r: 2.6, fill: "currentColor", stroke: "none" }),
      );
    }

    function formatTime(value) {
      if (!value) return "—";
      const date = new Date(value);
      if (Number.isNaN(date.getTime())) return String(value).replace("T", " ").slice(0, 19);
      return date.toLocaleString("zh-CN", {
        timeZone: "Asia/Shanghai", month: "2-digit", day: "2-digit",
        hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false,
      });
    }

    function stateLabel(value) {
      return {
        ok: "运行正常", error: "执行异常", warning: "需要留意",
        running: "正在执行", Unknown: "状态未知", Ready: "已就绪",
        Running: "执行中", Disabled: "已停用", complete: "已完成",
        failed: "执行失败", cancelled: "已停止", idle: "等待运行",
      }[value] || value || "未知";
    }

    function levelLabel(value) {
      return { info: "信息", success: "成功", error: "错误", warning: "警告" }[value] || value || "信息";
    }

    function overallCopy(state) {
      if (state.overall === "error") {
        return {
          title: `${state.badgeCount} 个定时任务需要处理`,
          note: "异常任务已经在 Dock 图标右上角用红色数字标出。展开任务卡片可看失败原因、诊断建议和完整日志。",
        };
      }
      if (state.overall === "warning") {
        return {
          title: `${state.badgeCount} 个定时任务需要留意`,
          note: "任务没有完全失败，但存在停用、错过触发或配置风险，建议打开任务卡片确认。",
        };
      }
      if (state.overall === "running") {
        return {
          title: "定时任务正在执行",
          note: "流水线正在运行。页面会自动刷新阶段进度，完成后异常角标会自动消失。",
        };
      }
      return {
        title: "所有定时任务运行正常",
        note: "最近一次任务结果、交易快照和流水线状态一致，Dock 图标不显示异常角标。",
      };
    }

    function StatusHero({ state }) {
      const copy = overallCopy(state);
      const count = state.badgeCount || 0;
      return h(
        "section",
        { className: `dtt-hero is-${state.overall}` },
        h("div", { className: "dtt-hero-count", "aria-label": state.overall === "error" ? `${count} 个异常任务` : stateLabel(state.overall) },
          state.overall === "ok" ? "✓" : state.overall === "running" ? "…" : count),
        h("div", null, h("h2", null, copy.title), h("p", null, copy.note)),
        h("div", { className: "dtt-hero-facts" },
          h("small", null, "最近成功快照"),
          h("strong", null, state.summary.latestSnapshot || "尚未生成"),
          h("small", null, "当前应完成交易日"),
          h("strong", { className: state.summary.stale ? "is-bad" : "" }, state.summary.expectedTradeDate || "—"),
        ),
      );
    }

    function IssueList({ task }) {
      const issues = task.issues || [];
      if (!issues.length) {
        return h("div", { className: "dtt-empty" }, "没有发现需要处理的异常。最近一次执行结果与展示数据一致。");
      }
      return h("div", null, issues.map((issue, index) => h(
        "article",
        { key: issue.id || index, className: `dtt-issue${issue.severity === "warning" ? " is-warning" : issue.severity === "info" ? " is-info" : ""}` },
        h("div", { className: "dtt-issue-head" },
          h("span", { className: "dtt-issue-index" }, issue.severity === "info" ? "✓" : String(index + 1).padStart(2, "0")),
          h("h5", null, issue.title),
        ),
        h("p", null, issue.detail),
        h("div", { className: "dtt-issue-advice" }, h("strong", null, "建议："), issue.suggestion),
      )));
    }

    function IncidentTraces({ incidents = [] }) {
      const active = incidents.filter((item) => !item.resolved && item.frames?.length);
      if (!active.length) return null;
      return h("details", { className: "dtt-details" },
        h("summary", null, `查看最近失败堆栈（${active.length} 条）`),
        active.slice(0, 5).map((incident) => h("div", { key: incident.id },
          h("div", { className: "dtt-task-id" }, `${formatTime(incident.timestamp)} · ${incident.runId || "无运行编号"} · ${incident.stage}`),
          h("pre", { className: "dtt-trace" }, (incident.frames || []).join("\n") || incident.message),
        )),
      );
    }

    function ResolvedHistory({ incidents = [] }) {
      const resolved = incidents.slice(0, 6);
      if (!resolved.length) return null;
      return h("details", { className: "dtt-details" },
        h("summary", null, `已恢复的历史异常（${incidents.length} 条）`),
        h("div", null, resolved.map((incident) => h(
          "div",
          { key: incident.id, className: "dtt-resolved-row" },
          h("time", null, formatTime(incident.timestamp)),
          h("div", null,
            h("strong", null, `${incident.title} · ${incident.stage}`),
            h("p", null, `恢复时间 ${formatTime(incident.recoveredAt)}。${incident.suggestion}`),
          ),
        ))),
      );
    }

    function LogList({ logs = [] }) {
      if (!logs.length) return h("div", { className: "dtt-empty" }, "当前没有可显示的运行日志。");
      return h("div", { className: "dtt-log" }, logs.slice(0, 80).map((event, index) => h(
        "div",
        { key: `${event.timestamp}-${event.runId}-${index}`, className: `dtt-log-row ${event.level}` },
        h("time", null, formatTime(event.timestamp)),
        h("span", { className: "dtt-log-level" }, levelLabel(event.level)),
        h("span", { className: "dtt-log-stage" }, event.stage || "system"),
        h("span", { className: "dtt-log-message" }, event.message),
      )));
    }

    function TaskCard({ task, busy }) {
      const pipeline = task.pipeline || {};
      const freshness = task.freshness || {};
      const isBusy = busy === task.name;
      return h(
        "article",
        { className: `dtt-task is-${task.status}`, "data-task-name": task.name },
        h("div", { className: "dtt-task-head" },
          h("div", { className: "dtt-task-title" },
            h("span", { className: "dtt-dot", "aria-hidden": "true" }),
            h("div", null,
              h("h3", null, task.label),
              h("div", { className: "dtt-task-id" }, `${task.name} · ${stateLabel(task.state)}`),
            ),
          ),
          h("div", { className: "dtt-task-actions" },
            h("span", { className: "dtt-state" }, task.headline),
            h("button", {
              type: "button",
              className: `dtt-btn ${task.status === "error" ? "dtt-btn-danger" : "dtt-btn-primary"}`,
              disabled: !task.canContinue || Boolean(busy),
              onClick: () => void continueTask(task.name),
            }, isBusy ? "正在触发…" : task.running ? "执行中" : "继续执行"),
          ),
        ),
        h("div", { className: "dtt-facts" },
          h("div", { className: "dtt-fact" }, h("small", null, "最近触发"), h("strong", null, formatTime(task.lastRunTime))),
          h("div", { className: "dtt-fact" }, h("small", null, "计划任务结果"), h("strong", { className: task.status === "error" && task.lastTaskResult && !task.running ? "bad" : "" }, task.lastTaskResult == null ? "—" : `${task.lastTaskResult} · ${task.lastTaskResultHex}`)),
          h("div", { className: "dtt-fact" }, h("small", null, "下次触发"), h("strong", null, formatTime(task.nextRunTime))),
          h("div", { className: "dtt-fact" }, h("small", null, "成功快照 / 应有日期"), h("strong", { className: freshness.stale ? "bad" : "" }, `${freshness.latestSnapshot || "—"} / ${freshness.expectedTradeDate || "—"}`)),
        ),
        h("section", { className: "dtt-section" },
          h("div", { className: "dtt-section-title" },
            h("h4", null, "流水线执行进度"),
            h("span", null, `${pipeline.state || "idle"} · ${Math.round(Number(pipeline.percent || 0))}%`),
          ),
          h("div", { className: "dtt-progress", role: "progressbar", "aria-valuemin": 0, "aria-valuemax": 100, "aria-valuenow": Math.round(Number(pipeline.percent || 0)) },
            h("i", { style: { width: `${Math.max(2, Math.min(100, Number(pipeline.percent || 0)))}%` } }),
          ),
          h("p", { className: "dtt-pipeline-message" },
            pipeline.currentStage ? `${pipeline.currentStage} · ${pipeline.message || "处理中"}` : pipeline.message || "等待下一次调度",
          ),
        ),
        h("section", { className: "dtt-section" },
          h("div", { className: "dtt-section-title" },
            h("h4", null, "状态诊断与处理方案"),
            h("span", null, `${(task.issues || []).length} 条观察`),
          ),
          h(IssueList, { task }),
          h(IncidentTraces, { incidents: task.incidents || [] }),
          h(ResolvedHistory, { incidents: task.resolvedIncidents || [] }),
        ),
        h("section", { className: "dtt-section" },
          h("div", { className: "dtt-section-title" },
            h("h4", null, "运行日志"),
            h("span", null, `最近 ${Math.min(80, task.logs?.length || 0)} 条 · 自动刷新`),
          ),
          h(LogList, { logs: task.logs || [] }),
        ),
      );
    }

    function TaskTrackerPanel() {
      const store = useTrackerState();
      const state = store.state;
      if (!state && store.loading) {
        return h("div", { className: "dtt-page" }, h("div", { className: "dtt-loading" }, "正在读取 Windows 计划任务与流水线状态…"));
      }
      if (!state) {
        return h("div", { className: "dtt-page" }, h("div", { className: "dtt-loading" }, store.notice?.text || "跟踪器暂时不可用"));
      }
      return h(
        "div",
        { className: "dtt-page", "data-task-tracker": "1" },
        h("div", { className: "dtt-wrap" },
          h("header", { className: "dtt-head" },
            h("div", { className: "dtt-title" },
              h("span", { className: "dtt-title-mark" }, h(TrackerIcon, { size: 26 })),
              h("div", null,
                h("h1", null, "定时任务跟踪器"),
                h("p", null, "异常角标、失败原因、运行日志和继续执行都集中在这里。"),
              ),
            ),
            h("div", { className: "dtt-head-tools" },
              h("span", { className: "dtt-active" }, `刷新 ${formatTime(state.generatedAt)}`),
              h("button", { type: "button", className: "dtt-btn dtt-btn-ghost", disabled: Boolean(store.busy), onClick: () => void refreshState(false) }, "重新扫描"),
            ),
          ),
          store.notice ? h("div", { className: `dtt-notice ${store.notice.tone}` }, store.notice.text) : null,
          h(StatusHero, { state }),
          (state.tasks || []).map((task) => h(TaskCard, { key: task.name, task, busy: store.busy })),
          h("footer", { className: "dtt-foot" },
            h("span", null, "监控来源：Windows 计划任务、runtime/status.json、run_events.jsonl、latest_dashboard.json"),
            h("span", null, "交易规则：工作日定时触发；非交易日正常跳过，不计入异常。"),
          ),
        ),
      );
    }

    function apply(ctx) {
      installStyle();
      startBadgeObserver();
      void refreshState(true);
      runtime.pollTimer = setInterval(() => void refreshState(true), 2500);

      const disposers = [];
      disposers.push(ctx.slots.inject("main", () =>
        ctx.slots.register({ name: "main", key: PANEL_ID }, TaskTrackerPanel)));
      disposers.push(ctx.slots.inject("sidebar.panellist", () =>
        ctx.slots.register({
          name: "sidebar.panellist",
          id: PANEL_ID,
          order: 18,
          label: "定时任务跟踪器",
        }, TrackerIcon)));

      ctx.effect(() => () => {
        if (runtime.pollTimer !== null) clearInterval(runtime.pollTimer);
        runtime.pollTimer = null;
        runtime.observer?.disconnect();
        runtime.observer = null;
        document.querySelector(`.${BADGE_CLASS}`)?.remove();
        for (const dispose of disposers.splice(0)) {
          try {
            if (typeof dispose === "function") dispose();
          } catch {
            // The slot may already be disposed by the host.
          }
        }
        runtime.listeners.clear();
      }, "dsh-task-tracker: client lifecycle");
    }

    exports.apply = apply;
    exports.inject = ["slots"];
    exports.PANEL_ID = PANEL_ID;
    return module.exports;
  },
});
