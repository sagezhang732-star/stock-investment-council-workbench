import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import {
  PANEL_ID,
  ROUTE,
  buildTrackerState,
  diagnoseError,
  expectedTradeDate,
  incidentsFromEvents,
  name,
} from "../index.js";

const calendar = [
  "2026-12-17",
  "2026-12-18",
  "2026-12-21",
];

test("declares the task tracker plugin identity", () => {
  assert.equal(name, "dsh-task-tracker");
  assert.equal(PANEL_ID, "task-tracker");
  assert.equal(ROUTE, "/api/dsh-task-tracker");
});

test("computes the last completed Shanghai trading date before and after close", () => {
  assert.equal(expectedTradeDate(calendar, new Date("2026-12-20T14:00:00Z")), "2026-12-18");
  assert.equal(expectedTradeDate(calendar, new Date("2026-12-21T10:00:00Z")), "2026-12-18");
  assert.equal(expectedTradeDate(calendar, new Date("2026-12-21T13:00:00Z")), "2026-12-21");
});

test("diagnoses the string-price TypeError with a concrete repair suggestion", () => {
  const result = diagnoseError(
    "unsupported operand type(s) for /: 'str' and 'str'",
    "File scoring.py line 658 in market_metrics\nTypeError: unsupported operand type(s) for /: 'str' and 'str'",
  );
  assert.equal(result.category, "data-type");
  assert.match(result.suggestion, /数值转换/);
});

test("distinguishes resolved log failures from active incidents", () => {
  const events = [
    { timestamp: "2026-12-18T22:07:00", run_id: "20261218-220000-aaaaaa", level: "error", stage: "technical_market_sentiment", message: "unsupported operand type(s) for /: 'str' and 'str'", trace: "" },
    { timestamp: "2026-12-20T10:00:00", run_id: "20261218-100000-bbbbbb", level: "success", stage: "system", message: "任务完成" },
  ];
  const incidents = incidentsFromEvents(events);
  assert.equal(incidents.length, 1);
  assert.equal(incidents[0].resolved, true);
  assert.equal(incidents[0].category, "data-type");
});

test("uses the number of abnormal tasks as the red dock badge count", () => {
  const state = buildTrackerState({
    tasks: [{
      name: "StockInvestmentWorkbenchDaily",
      exists: true,
      state: "Ready",
      lastRunTime: "2026-12-18T22:00:00+08:00",
      lastTaskResult: 1,
      nextRunTime: "2026-12-19T22:00:00+08:00",
      missedRuns: 0,
    }],
    runtimeStatus: {
      state: "failed",
      run_id: "20261218-220000-aaaaaa",
      target_date: "2026-12-18",
      current_stage: "technical_market_sentiment",
      message: "运行失败",
      last_error: "unsupported operand type(s) for /: 'str' and 'str'",
    },
    events: [{
      timestamp: "2026-12-18T22:07:00",
      run_id: "20261218-220000-aaaaaa",
      level: "error",
      stage: "technical_market_sentiment",
      message: "unsupported operand type(s) for /: 'str' and 'str'",
      trace: "",
    }],
    dashboard: { snapshot_date: "2026-12-17", generated_at: "2026-12-17T22:06:00+08:00" },
    calendar,
    now: new Date("2026-12-19T14:10:00Z"),
  });
  assert.equal(state.overall, "error");
  assert.equal(state.badgeCount, 1);
  assert.equal(state.tasks[0].status, "error");
  assert.equal(state.tasks[0].canContinue, true);
  assert.match(state.tasks[0].headline, /类型|失败/);
});

test("healthy current snapshot produces no badge", () => {
  const state = buildTrackerState({
    tasks: [{
      name: "StockInvestmentWorkbenchDaily", exists: true, state: "Ready",
      lastRunTime: "2026-12-18T22:00:00+08:00", lastTaskResult: 0,
      nextRunTime: "2026-12-20T22:00:00+08:00", missedRuns: 0,
    }],
    runtimeStatus: { state: "complete", target_date: "2026-12-18", message: "完成", stages: {} },
    events: [],
    dashboard: { snapshot_date: "2026-12-18", generated_at: "2026-12-18T22:06:00+08:00" },
    calendar,
    now: new Date("2026-12-20T02:00:00Z"),
  });
  assert.equal(state.overall, "ok");
  assert.equal(state.badgeCount, 0);
});

test("client mounts the red bold dock badge, task panel and continue action", async () => {
  const source = await readFile(new URL("../client.js", import.meta.url), "utf8");
  assert.match(source, /dsh-task-tracker-dock-badge/);
  assert.match(source, /background:#e5484d/);
  assert.match(source, /font-weight:900/);
  assert.match(source, /data-panel-id/);
  assert.match(source, /继续执行/);
  assert.match(source, /name: "main", key: PANEL_ID/);
  assert.match(source, /name: "sidebar\.panellist"/);
});
