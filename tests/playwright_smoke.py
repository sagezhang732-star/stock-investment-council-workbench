from __future__ import annotations

from datetime import date
import os
from pathlib import Path

from playwright.sync_api import sync_playwright


ROOT = Path(__file__).resolve().parent.parent
ARTIFACTS = ROOT / "runtime" / "ui-artifacts"
ARTIFACTS.mkdir(parents=True, exist_ok=True)
BASE_URL = os.environ.get("TEST_BASE_URL", "http://127.0.0.1:8765").rstrip("/")


def main() -> int:
    console_errors: list[str] = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1510, "height": 1000})
        page.on(
            "console",
            lambda message: console_errors.append(message.text)
            if message.type == "error"
            else None,
        )
        page.goto(BASE_URL, wait_until="networkidle")
        page.wait_for_selector(".final-row")
        assert page.title() == "股票投资评估天团"
        assert page.locator(".final-row").count() == 6
        assert page.locator(".final-row .score-stamp").count() == 6
        assert page.locator(".stat-cell").count() == 5
        assert "格雷<br>厄姆" in page.locator("#overlap-matrix").inner_html()
        assert float(page.locator(".matrix-note").evaluate("el => getComputedStyle(el).paddingLeft.replace('px','')")) >= 16
        page.locator(".final-row").first.click()
        page.wait_for_selector("#stock-modal.open")
        page.wait_for_function("document.getElementById('modal-position').textContent.trim() === '1 / 6'")
        assert page.locator("#stock-prev").is_disabled()
        assert page.locator("#stock-next").is_enabled()
        for expected in range(2, 7):
            page.get_by_role("button", name="下一只").click()
            page.wait_for_function(
                f"document.getElementById('modal-position').textContent.trim() === '{expected} / 6'"
            )
            if expected == 2:
                page.wait_for_function(
                    "document.getElementById('stock-modal-title').textContent.trim() === '悍高集团'"
                )
                metrics_text = page.locator("#modal-metrics").inner_text()
                assert "PE分位（近一年）" in metrics_text
                assert "双源核验" in metrics_text
                assert "—" not in page.locator("#modal-metrics .metric-cell").nth(7).inner_text()
        assert page.locator("#stock-prev").is_enabled()
        assert page.locator("#stock-next").is_disabled()
        page.keyboard.press("Escape")
        page.wait_for_function(
            "document.getElementById('stock-modal').classList.contains('open') === false"
        )
        page.screenshot(path=str(ARTIFACTS / "overview.png"), full_page=True)

        page.get_by_role("button", name="专家筛选").click()
        page.wait_for_selector(".expert-tab")
        assert page.locator(".expert-tab").count() == 6
        snapshot_date = page.locator("#snapshot-date").inner_text().strip()
        for expert_index in range(6):
            page.locator(".expert-tab").nth(expert_index).click()
            page.wait_for_function(
                "document.querySelectorAll('#expert-content .data-table tbody tr').length === 10"
            )
            assert page.locator("#snapshot-date").inner_text().strip() == snapshot_date
        page.locator(".expert-tab").nth(2).click()
        page.wait_for_selector("#expert-content .data-table tbody tr")
        assert page.locator("#expert-content .data-table tbody tr").count() == 10
        first_row = page.locator("#expert-content .data-table tbody tr").first
        first_row.focus()
        page.keyboard.press("Enter")
        page.wait_for_selector("#stock-modal.open")
        page.wait_for_function("document.activeElement.id === 'modal-close'")
        assert page.evaluate("document.activeElement.id") == "modal-close"
        assert page.locator("#stock-prev").is_disabled()
        assert page.locator("#stock-next").is_enabled()
        page.wait_for_function("document.getElementById('modal-position').textContent.trim() === '1 / 10'")
        page.wait_for_selector("#kline-chart rect")
        page.wait_for_timeout(250)
        assert page.locator("#chart-asof").inner_text()
        if os.environ.get("TEST_EXPECT_LIVE_KLINE") == "1":
            assert page.locator("#chart-asof").inner_text() == date.today().isoformat()
        assert page.locator("#kline-chart rect").count() > 20
        assert page.locator('#kline-chart path[stroke="#c77b2b"]').count() == 1
        assert page.locator('#kline-chart path[stroke="#2f7190"]').count() == 1
        assert page.locator('#kline-chart path[stroke="#66736f"]').count() == 1
        assert page.locator('#kline-chart rect[fill="#5b2a86"]').count() >= 1
        chart_box = page.locator("#kline-chart").bounding_box()
        page.mouse.move(
            chart_box["x"] + chart_box["width"] * 0.72,
            chart_box["y"] + chart_box["height"] * 0.4,
        )
        page.wait_for_function("document.getElementById('chart-tooltip').style.display === 'block'")
        assert "%" in page.locator("#tip-pct").text_content()
        assert "%" in page.locator("#tip-turnover").text_content()
        page.screenshot(path=str(ARTIFACTS / "stock-modal.png"), full_page=False)
        page.keyboard.press("Escape")
        page.wait_for_function(
            "document.getElementById('stock-modal').classList.contains('open') === false"
        )
        assert page.evaluate("document.activeElement.dataset.code") == first_row.get_attribute("data-code")

        page.get_by_role("button", name="综合打分").click()
        page.wait_for_selector("#second-stage-table tbody tr")
        assert page.locator("#second-stage-table tbody tr").count() >= 1
        assert page.locator(".triplet-card").count() == 3
        assert page.locator("#snapshot-date").inner_text().strip() == snapshot_date
        page.wait_for_timeout(500)
        page.screenshot(path=str(ARTIFACTS / "second-stage.png"), full_page=True)

        page.get_by_role("button", name="模拟跟踪").click()
        page.wait_for_selector(".natural-row")
        page.wait_for_selector("#tracking-nav-chart path")
        page.wait_for_selector(".performance-table tbody tr")
        assert page.locator("#primary-nav .nav-item").all_inner_texts() == [
            "今日总览", "专家筛选", "综合打分", "模拟跟踪", "过程信息"
        ]
        assert page.locator("#tracking-stats .stat-cell").count() == 4
        assert page.locator(".tracking-combo-table tbody tr").count() >= 1
        assert page.locator(".tracking-period-tab").count() == 6
        assert page.locator(".tracking-metric").count() == 6
        assert page.locator(".performance-table tbody tr").count() == 6
        page.locator('[data-detail-tab="trades"]').click()
        assert page.locator("#tracking-detail-body tbody tr").count() >= 1
        page.locator('[data-detail-tab="positions"]').click()
        performance_row = page.locator(".performance-table tbody tr").first
        performance_row.click()
        page.wait_for_selector("#stock-modal.open")
        page.wait_for_selector("#kline-chart rect")
        assert page.locator("#modal-position").inner_text().strip() == "1 / 6"
        page.keyboard.press("Escape")
        page.wait_for_function(
            "document.getElementById('stock-modal').classList.contains('open') === false"
        )
        page.wait_for_timeout(350)
        page.screenshot(path=str(ARTIFACTS / "tracking.png"), full_page=True)

        page.get_by_role("button", name="过程信息").click()
        page.wait_for_selector(".source-row")
        assert page.locator(".source-group").count() == 4
        page.wait_for_timeout(500)
        page.screenshot(path=str(ARTIFACTS / "sources.png"), full_page=True)

        page.get_by_role("tab", name="CSV与运行日志").click()
        page.wait_for_selector("#files-table tbody tr")
        assert "专家筛选" in page.locator("#files-table").inner_text()

        mobile = browser.new_page(viewport={"width": 390, "height": 844})
        mobile.goto(BASE_URL, wait_until="networkidle")
        mobile.wait_for_selector(".final-row")
        assert mobile.locator("#primary-nav .nav-item").count() == 5
        assert mobile.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        mobile.screenshot(path=str(ARTIFACTS / "mobile-overview.png"), full_page=True)

        browser.close()
    if console_errors:
        raise AssertionError(f"浏览器控制台错误: {console_errors}")
    print(f"screenshots: {ARTIFACTS}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
