import { execFile } from "node:child_process";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { promisify } from "node:util";

const execFileAsync = promisify(execFile);
const HERE = path.dirname(fileURLToPath(import.meta.url));

export const name = "dsh-task-tracker";
export const inject = ["webServer"];
export const PANEL_ID = "task-tracker";
export const ROUTE = "/api/dsh-task-tracker";

export const WORKBENCH_ROOT = process.env.DSH_TASK_TRACKER_ROOT
  || "C:/Users/sagezhang/Documents/ChatGPT/工作台-股票投资天团";
export const MONITORED_TASKS = Object.freeze(
  (process.env.DSH_TASK_TRACKER_TASKS || "StockInvestmentWorkbenchDaily")
    .split(",")
    .map((item) => item.trim())
    .filter((item) => /^[A-Za-z0-9_. -]+$/u.test(item)),
);

const POLL_MS = 3_000;
const STALE_RUN_MS = 3 * 60 * 60 * 1_000;
const RUNNING_RESULT = 267009;
const NOT_RUN_RESULT = 267011;
const MAX_EVENT_BYTES = 512 * 1024;

const isObject = (value) => value !== null && typeof value === "object" && !Array.isArray(value);
const safeString = (value, fallback = "") => typeof value === "string" ? value : fallback;

function shanghaiParts(now = new Date()) {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Shanghai",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hourCycle: "h23",
  }).formatToParts(now);
  const map = Object.fromEntries(parts.map((item) => [item.type, item.value]));
  return {
    date: `${map.year}-${map.month}-${map.day}`,
    hour: Number(map.hour),
    minute: Number(map.minute),
    second: Number(map.second),
  };
}

export function expectedTradeDate(calendarDates, now = new Date()) {
  const clock = shanghaiParts(now);
  const afterClose = clock.hour * 60 + clock.minute >= 20 * 60;
  const eligible = calendarDates
    .filter((item) => /^\d{4}-\d{2}-\d{2}$/u.test(item))
    .filter((item) => afterClose ? item <= clock.date : item < clock.date)
    .sort();
  return eligible.at(-1) || null;
}

export function tracebackFrames(trace, limit = 12) {
  const lines = safeString(trace).split(/\r?\n/u).map((item) => item.trimEnd());
  const interesting = lines.filter((line) =>
    /File "|^\w*(?:Error|Exception):|^fatal:|^TypeError:/u.test(line),
  );
  return (interesting.length ? interesting : lines.slice(-8)).slice(-limit);
}

export function diagnoseError(message, trace = "") {
  const haystack = `${message}\n${trace}`;
  if (/unsupported operand type|str.*str|could not convert string to float|invalid literal for int/iu.test(haystack)) {
    return {
      category: "data-type",
      title: "数据字段类型不一致",
      detail: "上游接口或缓存中的字符串被直接用于数值计算，任务因此在该阶段中断。",
      suggestion: "在数据入口统一做数值转换并校验字段类型；补对应回归测试后点击“继续执行”。",
    };
  }
  if (/已有另一个筛选任务|pipeline\.lock|正在运行/iu.test(haystack)) {
    return {
      category: "run-lock",
      title: "任务锁冲突",
      detail: "已有流水线进程占用运行锁，当前触发没有获得执行权。",
      suggestion: "确认旧进程是否仍在运行；若进程已退出，清理过期锁后继续执行。",
    };
  }
  if (/timed out|timeout|connection|proxy|curl|ssl|schannel|recv failure|connect/iu.test(haystack)) {
    return {
      category: "network",
      title: "网络或行情接口连接失败",
      detail: "任务访问上游数据源或发布线路时超时、被重置或代理不可达。",
      suggestion: "先继续执行触发重试；若重复出现，切换已验证的数据源或 GitHub 接入线路。",
    };
  }
  if (/HTTP Error 403|HTTP Error 429|too many requests|rate.?limit/iu.test(haystack)) {
    return {
      category: "rate-limit",
      title: "上游接口限流",
      detail: "数据源暂时拒绝请求，通常与请求频率或临时风控有关。",
      suggestion: "稍后继续执行并降低并发；持续出现时切换备用信源。",
    };
  }
  if (/为空|缺少|KeyError|JSONDecode|Expecting value|No such file/iu.test(haystack)) {
    return {
      category: "missing-data",
      title: "关键数据缺失或格式异常",
      detail: "任务期待的文件、字段或接口响应没有返回，当前阶段无法继续。",
      suggestion: "检查对应缓存和上游响应；重新采集该数据源后继续执行。",
    };
  }
  if (/git push|git commit|publish|github\.com|snapshot push/iu.test(haystack)) {
    return {
      category: "publish",
      title: "公网快照发布失败",
      detail: "本地结果可能已经生成，但提交或推送公网仓库没有完成。",
      suggestion: "检查网络和 GitHub 权限，点击继续执行会补推未发布的本地提交。",
    };
  }
  return {
    category: "unknown",
    title: "未归类的运行错误",
    detail: safeString(message) || "任务返回了未识别的错误。",
    suggestion: "查看下方堆栈中第一个业务代码帧，修复后继续执行；保留完整日志用于复盘。",
  };
}

function normalizeEvent(raw) {
  if (!isObject(raw)) return null;
  return {
    timestamp: safeString(raw.timestamp),
    runId: raw.run_id == null ? null : String(raw.run_id),
    level: safeString(raw.level, "info"),
    stage: safeString(raw.stage, "system"),
    message: safeString(raw.message),
    trace: safeString(raw.trace),
  };
}

function eventTargetDate(runId) {
  const match = /^(\d{4})(\d{2})(\d{2})-/u.exec(runId || "");
  return match ? `${match[1]}-${match[2]}-${match[3]}` : null;
}

export function incidentsFromEvents(rawEvents, runtimeStatus = null) {
  const events = rawEvents.map(normalizeEvent).filter(Boolean);
  const successByTarget = new Map();
  for (const event of events) {
    if (event.level !== "success") continue;
    const target = eventTargetDate(event.runId);
    if (!target) continue;
    const previous = successByTarget.get(target);
    if (!previous || Date.parse(event.timestamp) > Date.parse(previous)) {
      successByTarget.set(target, event.timestamp);
    }
  }

  const errorRuns = new Map();
  events.forEach((event, index) => {
    if (event.level !== "error") return;
    const key = event.runId || `error-${event.timestamp}-${index}`;
    errorRuns.set(key, event);
  });
  if (
    runtimeStatus?.state === "failed"
    && runtimeStatus.run_id
    && !errorRuns.has(String(runtimeStatus.run_id))
  ) {
    errorRuns.set(String(runtimeStatus.run_id), {
      timestamp: safeString(runtimeStatus.completed_at || runtimeStatus.started_at),
      runId: String(runtimeStatus.run_id),
      level: "error",
      stage: safeString(runtimeStatus.current_stage, "system"),
      message: safeString(runtimeStatus.last_error || runtimeStatus.message, "任务失败"),
      trace: "",
    });
  }

  return [...errorRuns.values()].map((event) => {
    const targetDate = eventTargetDate(event.runId);
    const recoveredAt = targetDate ? successByTarget.get(targetDate) : null;
    const resolved = Boolean(
      recoveredAt
      && Date.parse(recoveredAt) > Date.parse(event.timestamp || "1970-01-01"),
    );
    const diagnosis = diagnoseError(event.message, event.trace);
    return {
      id: `run-${event.runId || `${event.timestamp}-${event.stage}`}`,
      runId: event.runId,
      targetTradeDate: targetDate,
      timestamp: event.timestamp,
      stage: event.stage,
      level: event.level,
      message: event.message,
      ...diagnosis,
      frames: tracebackFrames(event.trace),
      resolved,
      recoveredAt,
    };
  }).sort((left, right) => Date.parse(right.timestamp) - Date.parse(left.timestamp));
}

function pipelineStageSummary(status) {
  if (!isObject(status)) return [];
  return Object.entries(status.stages || {}).map(([id, stage]) => ({
    id,
    state: safeString(stage?.state, "pending"),
    message: safeString(stage?.message),
    progress: Number.isFinite(Number(stage?.progress)) ? Number(stage.progress) : 0,
    startedAt: stage?.started_at || null,
    completedAt: stage?.completed_at || null,
  }));
}

function taskSeverity(task, issues) {
  if (task?.running && !issues.some((item) => item.severity === "error")) return "running";
  if (issues.some((item) => item.severity === "error")) return "error";
  if (issues.some((item) => item.severity === "warning")) return "warning";
  return "ok";
}

export function buildTrackerState({
  tasks = [],
  runtimeStatus = null,
  events = [],
  dashboard = null,
  now = new Date(),
  calendar = [],
  pollError = null,
} = {}) {
  const expected = expectedTradeDate(calendar, now);
  const latestSnapshot = safeString(dashboard?.snapshot_date) || null;
  const snapshotGeneratedAt = safeString(dashboard?.generated_at) || null;
  const stale = Boolean(expected && (!latestSnapshot || latestSnapshot < expected));
  const normalizedEvents = events.map(normalizeEvent).filter(Boolean);
  const allIncidents = incidentsFromEvents(events, runtimeStatus);
  const activeEventIncidents = allIncidents.filter((item) => !item.resolved);
  const resolvedIncidents = allIncidents.filter((item) => item.resolved);
  const runtimeState = safeString(runtimeStatus?.state, "idle");
  const runtimeStartedMs = Date.parse(runtimeStatus?.started_at || "");
  const runtimeAgeMs = Number.isFinite(runtimeStartedMs) ? now.getTime() - runtimeStartedMs : 0;
  const runtimeStuck = runtimeState === "running" && runtimeAgeMs > STALE_RUN_MS;

  const normalizedTasks = tasks.map((raw) => {
    const issues = [];
    const task = isObject(raw) ? raw : { name: String(raw) };
    const result = Number(task.lastTaskResult);
    const running = task.state === "Running" || result === RUNNING_RESULT;
    const resultFailure = !running
      && Number.isFinite(result)
      && ![0, RUNNING_RESULT, NOT_RUN_RESULT].includes(result);
    const recoveredBySnapshot = Boolean(
      resultFailure
      && snapshotGeneratedAt
      && task.lastRunTime
      && Date.parse(snapshotGeneratedAt) >= Date.parse(task.lastRunTime),
    );
    if (!task.exists && task.error) {
      issues.push({
        id: "task-missing", severity: "error", category: "scheduler",
        title: "计划任务不存在或无法读取",
        detail: task.error,
        suggestion: "检查 Windows 计划任务名称、权限和任务是否已注册。",
      });
    }
    if (runtimeStuck) {
      issues.push({
        id: "run-stuck", severity: "error", category: "stuck",
        title: "流水线运行超过3小时",
        detail: `任务从 ${runtimeStatus.started_at} 开始，仍停在 ${runtimeStatus.current_stage || "未知阶段"}。`,
        suggestion: "确认进程是否卡死；结束后从失败阶段继续执行，并检查最后一条进度日志。",
      });
    } else if (runtimeState === "failed") {
      issues.push({
        id: `runtime-failed-${runtimeStatus.run_id || "latest"}`, severity: "error", category: "runtime",
        title: "最近一次流水线执行失败",
        detail: safeString(runtimeStatus.last_error || runtimeStatus.message, "流水线返回失败状态。"),
        suggestion: activeEventIncidents[0]?.suggestion || "查看错误日志定位原因，修复后继续执行。",
      });
    }
    if (resultFailure && !recoveredBySnapshot) {
      issues.push({
        id: `scheduler-result-${result}`, severity: "error", category: "scheduler",
        title: "Windows 计划任务返回失败",
        detail: `最近一次触发结果代码 ${result}（0x${(result >>> 0).toString(16).toUpperCase()}）。`,
        suggestion: "打开下方运行日志查看失败阶段，处理后点击“继续执行”。",
      });
    }
    if (task.state === "Disabled") {
      issues.push({
        id: "task-disabled", severity: "warning", category: "scheduler",
        title: "计划任务已停用",
        detail: "任务已注册但当前处于 Disabled 状态，后续不会自动触发。",
        suggestion: "确认是否为预期停用；若不是，请在 Windows 任务计划程序中重新启用。",
      });
    }
    if (Number(task.missedRuns || 0) > 0) {
      issues.push({
        id: "missed-runs", severity: "warning", category: "scheduler",
        title: "存在错过的计划运行",
        detail: `Windows 报告 ${task.missedRuns} 次计划触发被错过。`,
        suggestion: "检查当时电脑是否休眠或任务是否被延迟，并确认最新交易日快照已经补齐。",
      });
    }
    if (stale && !running && !runtimeStuck) {
      issues.push({
        id: "stale-snapshot", severity: "error", category: "freshness",
        title: "最新成功数据落后于应有交易日",
        detail: `当前快照 ${latestSnapshot || "缺失"}，最近一个已完成交易日应为 ${expected || "未知"}。`,
        suggestion: "选择一个失败任务点击“继续执行”，系统会重新运行并补齐快照。",
      });
    }
    if (activeEventIncidents.length && !issues.some((item) => item.severity === "error") && !running) {
      const first = activeEventIncidents[0];
      issues.push({
        id: `incident-${first.id}`, severity: "error", category: first.category,
        title: first.title, detail: first.detail, suggestion: first.suggestion,
      });
    }
    if (recoveredBySnapshot) {
      issues.push({
        id: "recovered-last-scheduler-failure", severity: "info", category: "recovered",
        title: "最近一次计划触发曾失败，数据已补跑恢复",
        detail: `失败触发时间 ${task.lastRunTime || "未知"}，后续成功快照生成于 ${snapshotGeneratedAt}。`,
        suggestion: "已恢复，无需操作；保留记录用于复盘。",
      });
    }
    const activeIssues = issues.filter((item) => item.severity !== "info");
    const status = taskSeverity({ ...task, running }, activeIssues);
    let headline = "运行正常";
    if (status === "running") headline = runtimeState === "running"
      ? `正在执行：${runtimeStatus.current_stage || "处理中"} ${Math.round(Number(runtimeStatus.percent || 0))}%`
      : "计划任务正在执行";
    else if (status === "error") headline = activeIssues.find((item) => item.severity === "error")?.title || "执行异常";
    else if (status === "warning") headline = activeIssues.find((item) => item.severity === "warning")?.title || "需要留意";
    return {
      name: task.name || task.TaskName || "未知任务",
      label: task.name === "StockInvestmentWorkbenchDaily" ? "股票投资评估天团 · 每日更新" : (task.name || "定时任务"),
      exists: task.exists !== false,
      state: safeString(task.state, "Unknown"),
      running,
      lastRunTime: task.lastRunTime || null,
      lastTaskResult: Number.isFinite(result) ? result : null,
      lastTaskResultHex: Number.isFinite(result) ? `0x${(result >>> 0).toString(16).toUpperCase()}` : null,
      nextRunTime: task.nextRunTime || null,
      missedRuns: Number(task.missedRuns || 0),
      description: safeString(task.description),
      status,
      headline,
      issues,
      activeIssueCount: activeIssues.length,
      incidents: activeEventIncidents,
      resolvedIncidents,
      logs: normalizedEvents.slice(-100).reverse(),
      pipeline: {
        state: runtimeState,
        targetDate: runtimeStatus?.target_date || null,
        message: safeString(runtimeStatus?.message),
        percent: Number(runtimeStatus?.percent || 0),
        currentStage: runtimeStatus?.current_stage || null,
        startedAt: runtimeStatus?.started_at || null,
        completedAt: runtimeStatus?.completed_at || null,
        lastError: runtimeStatus?.last_error || null,
        stages: pipelineStageSummary(runtimeStatus),
      },
      freshness: {
        expectedTradeDate: expected,
        latestSnapshot,
        snapshotGeneratedAt,
        stale,
      },
      canContinue: Boolean(task.exists !== false && !running),
    };
  });

  const abnormalTasks = normalizedTasks.filter((item) => ["error", "warning"].includes(item.status));
  const overall = pollError
    ? "error"
    : abnormalTasks.some((item) => item.status === "error")
      ? "error"
      : abnormalTasks.length
        ? "warning"
        : normalizedTasks.some((item) => item.status === "running")
          ? "running"
          : "ok";
  return {
    id: PANEL_ID,
    generatedAt: now.toISOString(),
    overall,
    badgeCount: abnormalTasks.length,
    summary: {
      monitored: normalizedTasks.length,
      abnormal: abnormalTasks.length,
      running: normalizedTasks.filter((item) => item.status === "running").length,
      expectedTradeDate: expected,
      latestSnapshot,
      stale,
      pollError,
    },
    tasks: normalizedTasks,
  };
}

async function readOptional(filePath) {
  try {
    return await readFile(filePath, "utf8");
  } catch {
    return null;
  }
}

async function readJson(filePath, fallback = null) {
  const raw = await readOptional(filePath);
  if (!raw) return fallback;
  try {
    return JSON.parse(raw.replace(/^\uFEFF/u, ""));
  } catch {
    return fallback;
  }
}

async function readCalendar(filePath) {
  const raw = await readOptional(filePath);
  if (!raw) return [];
  return raw.split(/\r?\n/u).slice(1).map((line) => line.trim()).filter(Boolean);
}

async function readEvents(filePath) {
  const raw = await readOptional(filePath);
  if (!raw) return [];
  const source = raw.length > MAX_EVENT_BYTES ? raw.slice(-MAX_EVENT_BYTES) : raw;
  const lines = source.split(/\r?\n/u).slice(-600);
  const rows = [];
  for (const line of lines) {
    if (!line.trim()) continue;
    try {
      rows.push(JSON.parse(line));
    } catch {
      // A torn final line should not hide earlier valid events.
    }
  }
  return rows;
}

function psQuote(value) {
  return `'${String(value).replaceAll("'", "''")}'`;
}

export async function queryScheduledTasks(taskNames = MONITORED_TASKS) {
  if (!taskNames.length) return [];
  const names = taskNames.map(psQuote).join(",");
  const script = [
    "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8;",
    "$ErrorActionPreference='Stop';",
    `$names=@(${names});`,
    "$out=@();",
    "foreach($name in $names){",
    " try {",
    "  $t=Get-ScheduledTask -TaskName $name -ErrorAction Stop;",
    "  $i=Get-ScheduledTaskInfo -TaskName $name -ErrorAction Stop;",
    "  $last=if($i.LastRunTime.Year -gt 2000){$i.LastRunTime.ToString('yyyy-MM-ddTHH:mm:ssK')}else{$null};",
    "  $next=if($i.NextRunTime.Year -gt 2000){$i.NextRunTime.ToString('yyyy-MM-ddTHH:mm:ssK')}else{$null};",
    "  $out+=[pscustomobject]@{name=$name;exists=$true;state=$t.State.ToString();lastRunTime=$last;lastTaskResult=[int]$i.LastTaskResult;nextRunTime=$next;missedRuns=[int]$i.NumberOfMissedRuns;description=[string]$t.Description};",
    " } catch { $out+=[pscustomobject]@{name=$name;exists=$false;error=$_.Exception.Message}; }",
    "};",
    "ConvertTo-Json -InputObject @($out) -Compress -Depth 5",
  ].join(" ");
  try {
    const { stdout } = await execFileAsync(
      "powershell.exe",
      ["-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script],
      { encoding: "utf8", timeout: 12_000, windowsHide: true, maxBuffer: 2 * 1024 * 1024 },
    );
    const parsed = JSON.parse(stdout.replace(/^\uFEFF/u, "").trim() || "[]");
    return Array.isArray(parsed) ? parsed : [parsed];
  } catch (error) {
    return taskNames.map((taskName) => ({
      name: taskName,
      exists: false,
      error: error instanceof Error ? error.message : String(error),
    }));
  }
}

export async function startScheduledTask(taskName) {
  if (!MONITORED_TASKS.includes(taskName)) {
    throw new Error("该任务不在跟踪器允许启动的列表中。");
  }
  const script = [
    "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8;",
    "$ErrorActionPreference='Stop';",
    `Start-ScheduledTask -TaskName ${psQuote(taskName)};`,
    `(Get-ScheduledTask -TaskName ${psQuote(taskName)}).State.ToString()`,
  ].join(" ");
  const { stdout } = await execFileAsync(
    "powershell.exe",
    ["-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script],
    { encoding: "utf8", timeout: 12_000, windowsHide: true },
  );
  return stdout.trim();
}

export function createCollector({
  root = WORKBENCH_ROOT,
  taskNames = MONITORED_TASKS,
  now = () => new Date(),
} = {}) {
  let cached = null;
  let inflight = null;
  async function collect() {
    try {
      const [tasks, runtimeStatus, events, dashboard, calendar] = await Promise.all([
        queryScheduledTasks(taskNames),
        readJson(path.join(root, "runtime", "status.json")),
        readEvents(path.join(root, "runtime", "run_events.jsonl")),
        readJson(path.join(root, "data", "exports", "latest_dashboard.json")),
        readCalendar(path.join(root, "runtime", "cache", "calendar.csv")),
      ]);
      cached = buildTrackerState({
        tasks,
        runtimeStatus,
        events,
        dashboard,
        calendar,
        now: now(),
      });
    } catch (error) {
      cached = buildTrackerState({
        tasks: cached?.rawTasks || [],
        runtimeStatus: null,
        events: [],
        dashboard: null,
        now: now(),
        pollError: error instanceof Error ? error.message : String(error),
      });
    }
    return cached;
  }
  return {
    collect,
    refresh() {
      if (!inflight) {
        inflight = collect().finally(() => {
          inflight = null;
        });
      }
      return inflight;
    },
    cached() {
      return cached;
    },
  };
}

function sendJson(response, status, payload) {
  const body = JSON.stringify(payload);
  response.writeHead(status, {
    "content-type": "application/json; charset=utf-8",
    "content-length": Buffer.byteLength(body),
    "cache-control": "no-store",
    "x-content-type-options": "nosniff",
  });
  response.end(body);
}

function allowedRequest(request) {
  if (String(request.headers["sec-fetch-site"] || "").toLowerCase() === "cross-site") return false;
  const origin = String(request.headers.origin || "");
  if (!origin) return true;
  return origin === "dsh-app://app"
    || /^https?:\/\/(?:127\.0\.0\.1|localhost|\[::1\])(?::\d+)?$/u.test(origin);
}

async function readJsonBody(request) {
  const chunks = [];
  let size = 0;
  for await (const chunk of request) {
    size += chunk.length;
    if (size > 64_000) throw new Error("请求内容过大。");
    chunks.push(chunk);
  }
  if (!chunks.length) return {};
  return JSON.parse(Buffer.concat(chunks).toString("utf8"));
}

export function apply(ctx) {
  const collector = createCollector({ logger: ctx.logger || console });
  let timer = null;
  let disposed = false;
  const schedule = () => {
    if (disposed) return;
    timer = setTimeout(async () => {
      await collector.refresh();
      schedule();
    }, POLL_MS);
    timer.unref?.();
  };
  void collector.refresh().finally(schedule);

  const disposeRoute = ctx.webServer.register({
    kind: "prefix",
    path: ROUTE,
    async handler(request, response) {
      if (!allowedRequest(request)) {
        sendJson(response, 403, { error: "只接受本机同源请求。" });
        return;
      }
      const url = new URL(request.url || "/", "http://localhost");
      try {
        if (request.method === "GET" && url.pathname === `${ROUTE}/health`) {
          sendJson(response, 200, { ok: true, id: name, version: "0.1.0" });
          return;
        }
        if (request.method === "GET" && url.pathname === `${ROUTE}/state`) {
          sendJson(response, 200, collector.cached() || await collector.refresh());
          return;
        }
        if (request.method === "POST" && url.pathname === `${ROUTE}/run`) {
          const payload = await readJsonBody(request);
          const taskName = safeString(payload.taskName);
          const current = collector.cached() || await collector.refresh();
          const task = current.tasks.find((item) => item.name === taskName);
          if (!task) {
            sendJson(response, 404, { error: "找不到要执行的已跟踪任务。" });
            return;
          }
          if (task.running) {
            sendJson(response, 409, { error: "任务已经在运行，无需重复启动。", state: current });
            return;
          }
          await startScheduledTask(taskName);
          await new Promise((resolve) => setTimeout(resolve, 450));
          const state = await collector.refresh();
          sendJson(response, 200, { ok: true, message: `已触发 ${task.label}，任务正在重新执行。`, state });
          return;
        }
        sendJson(response, 404, { error: "接口不存在。" });
      } catch (error) {
        sendJson(response, 400, { error: error instanceof Error ? error.message : String(error) });
      }
    },
  });

  ctx.effect(() => () => {
    disposed = true;
    if (timer !== null) clearTimeout(timer);
    disposeRoute();
  }, "dsh-task-tracker: scheduler monitor lifecycle");
  ctx.logger?.info?.(`dsh-task-tracker: monitoring ${MONITORED_TASKS.join(", ")} in ${WORKBENCH_ROOT}`);
}
