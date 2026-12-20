# 项目当前状态

更新时间：2026-12-17

## 运行结构

- 本机服务：`http://127.0.0.1:8765/`，Windows 登录任务 `StockInvestmentWorkbenchServer` 自动启动。
- 每日任务：`StockInvestmentWorkbenchDaily`，每天 **22:00** 触发；入口先查交易日历，只有当天是交易日才执行，非交易日直接跳过。交易日会从头运行 `all` 全链路：主数据、财务估值、六专家、交集、综合打分、CSV与校验、模拟跟踪，再构建并发布公网快照。
- 公网地址：`https://sagezhang732-star.github.io/stock-investment-council-workbench/`
- 公开仓库：`https://github.com/sagezhang732-star/stock-investment-council-workbench`
- 定时链路：筛选 → 双源核验 → 导出 CSV/分段 JSON → 模拟跟踪结算与长期行情补齐 → 构建 `site/` → 推送 `main` → GitHub Actions 部署 Pages。每个交易日产生的专家、评分、模拟跟踪和过程信息文件均使用同一轮完整运行结果。
- 发布脚本检查构建、暂存、提交和推送退出码；默认代理或 GitHub 接入线路异常时，只在本次 git 进程切换官方接入地址重试，并补推上次已提交但未推送的快照。

## 数据加载

- 首屏只加载 `summary`：市场状态、计数、交集矩阵、最终 6 只股票，约 50 KB。
- 进入“专家筛选”才加载六位专家 Top10。
- 进入“综合打分”才加载候选总表。
- 进入“过程信息”才加载信源、CSV 列表和运行日志。
- 打开某只股票详情时才加载该股价格历史；本机动态版还会追加实时报价形成最新日 K。
- 进入“模拟跟踪”才读取自然组合摘要；点击某个组合才读取该组合的账本详情，历史五年与入选后表现单独读取。
- 全量明细仍保留在 CSV、`latest_dashboard.json` 和 `data/exports/prices/` 供追溯。
- 公网构建会为 CSS、JS、JSON 和价格文件写入统一构建版本；已打开的页面每 60 秒检查快照版本，发现新发布后自动换版重载。
- 发布门禁会逐个检查六位专家的 Top10、综合打分候选数量、最终池和对应日期 CSV，任何一项不一致都会阻止部署。

## 数据口径

- 默认目标交易日：最近一个已完成且数据稳定的交易日。
- 手动回补：`python run_daily.py --target-date YYYY-MM-DD --stage all`。
- 单项续跑：`python run_daily.py --target-date YYYY-MM-DD --stage technical_market_sentiment`。
- 临时指定目标日后，须在依赖前面的阶段时确保同日期状态缓存存在，例如 `runtime/cache/state/pipeline_YYYY-MM-DD.pkl.gz`。
- PE 历史不足五年时使用实际可用历史并标注“上市以来/近一年/近两年/近五年”；亏损或 PE 无效时才留空。
- 专家候选使用东方财富主源，新浪财务与腾讯行情做二次核验；核验未通过或数据不足者不进入最终池。

## 模拟跟踪

- SQLite 账本：`data/tracking/tracking.sqlite3`，当前包含自然形成的专家组合、六个复核周期账户、持仓、交易、调仓和每日净值。
- 组合只从正式优选 Top6 中实际出现的专家支持集合生成，不预设或补造尚未出现的组合。
- 初始模拟资金 100 万元；下一交易日开盘结算；已持有股票不调整份额；退出净回款等额买入新增股票；买卖单边 2‰；允许小数份额。
- 六档复核周期为 1周、1个月、3个月、6个月、12个月、24个月。24 个月仅为一年后的周期观察，不保证一定在 24 个月时卖出。
- 入选前历史表现使用最长五年的前复权总回报序列；上市不足五年不参与五年平均。入选后表现以首个有效开盘价起算，按 5/20/60/120/250/750/1250 个交易日标记阶段。
- 账本采用复权单位记账，现金分红视同再投资，不模拟真实股东行动进入现金账户。该口径在页面“规则与数据”中明示。
- 每日导出 `模拟组合_日期.csv`、`历史五年表现_日期.csv`、`模拟跟踪持仓_日期.csv`、`模拟跟踪交易_日期.csv`、`模拟跟踪净值_日期.csv`。
- 公网只发布聚合 JSON、组合详情和个股价格文件，不上传本机 SQLite。

## DSH Dock 跟踪器

- 插件：`integrations/dsh-task-tracker/`，以链接依赖安装在 DSH desktop profile，并在 `D:\DSH\.dsh\profiles\desktop\dsh-dock.json` 注册 `task-tracker` 图标。
- 宿主路由：`/api/dsh-task-tracker/health`、`GET /state`、`POST /run`。
- 状态来源：Windows Scheduled Task、`runtime/status.json`、`runtime/run_events.jsonl`、`data/exports/latest_dashboard.json` 和交易日历。
- 异常数为异常任务数量；插件客户端把红色粗体数字角标叠加到 Dock 图标右上角。后续成功补跑会解决对应交易日的旧错误，保留为已恢复历史。
- “继续执行”调用 `Start-ScheduledTask` 立即重新触发监控任务，不在插件进程内直接跑 Python；因此与计划任务共用同一入口和公网发布链路。
- 运行 `node --check index.js && node --check client.js && npm test` 验证宿主、客户端和诊断规则。

## 常用验证

```powershell
node --check static\app.js
python -m unittest discover -s tests -p "test_*.py" -v
python tests\playwright_smoke.py
```

模拟跟踪相关文件：

- `stock_workbench/tracking.py`：SQLite 账本、周期结算、历史年化和前向表现。
- `data/exports/tracking_latest.json`：模拟跟踪摘要。
- `data/exports/tracking_performance_latest.json`：历史五年与入选后表现。
- `data/exports/tracking_details/`：按自然组合拆分的账本详情。
- `data/exports/tracking_prices/`：跟踪涉及股票的按需价格序列。

公网静态回归：设置 `TEST_BASE_URL` 为 Pages 地址后运行 `tests\playwright_smoke.py`。
