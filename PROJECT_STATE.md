# 项目当前状态

更新时间：2026-12-16

## 运行结构

- 本机服务：`http://127.0.0.1:8765/`，Windows 登录任务 `StockInvestmentWorkbenchServer` 自动启动。
- 每日任务：`StockInvestmentWorkbenchDaily`，每天 **22:00** 触发；入口先查交易日历，只有当天是交易日才筛选并自动发布公网快照，非交易日直接跳过。
- 公网地址：`https://sagezhang732-star.github.io/stock-investment-council-workbench/`
- 公开仓库：`https://github.com/sagezhang732-star/stock-investment-council-workbench`
- 定时链路：筛选 → 双源核验 → 导出 CSV/分段 JSON → 构建 `site/` → 推送 `main` → GitHub Actions 部署 Pages。

## 数据加载

- 首屏只加载 `summary`：市场状态、计数、交集矩阵、最终 6 只股票，约 50 KB。
- 进入“专家筛选”才加载六位专家 Top10。
- 进入“综合打分”才加载候选总表。
- 进入“过程信息”才加载信源、CSV 列表和运行日志。
- 打开某只股票详情时才加载该股价格历史；本机动态版还会追加实时报价形成最新日 K。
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

## 常用验证

```powershell
node --check static\app.js
python -m unittest discover -s tests -p "test_*.py" -v
python tests\playwright_smoke.py
```

公网静态回归：设置 `TEST_BASE_URL` 为 Pages 地址后运行 `tests\playwright_smoke.py`。
