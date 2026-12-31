"""Manual end-to-end test with installed language packs, Chrome and Playwright."""
from pathlib import Path
import sys
import threading



ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import app
import pymupdf
from playwright.sync_api import sync_playwright, expect

def exercise():
    artifacts = ROOT / "tmp" / "browser"
    artifacts.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", headless=True)
        ctx = browser.new_context(viewport={"width":1366,"height":880}, locale="zh-TW", accept_downloads=True)
        page = ctx.new_page()
        errors = []
        page.on("dialog", lambda dialog: dialog.accept())
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: print(m.type, m.text) if m.type == "error" else None)
        page.set_default_timeout(45000)
        page.goto(app.URL)
        expect(page.locator("#health")).to_contain_text("本機已就緒")
        expect(page.locator("#domain")).to_have_value("auto")
        assert page.locator("#domain option").count() >= 21
        expect(page.locator("#domainNote")).to_be_hidden()
        page.screenshot(path=artifacts / "home.png",full_page=True)
        page.set_viewport_size({"width":390,"height":844})
        page.screenshot(path=artifacts / "mobile.png",full_page=True)
        assert page.evaluate("document.documentElement.scrollWidth") <= 390
        page.set_viewport_size({"width":1366,"height":880})
        page.click("#sample")
        page.click("#action")
        expect(page.locator("#result")).to_be_visible()
        page.screenshot(path=artifacts/"proof.png",full_page=True)
        page.click("#preview")
        expect(page.locator("#viewer")).to_be_visible()
        page.wait_for_function("document.getElementById('proof').naturalWidth > 0")
        page.screenshot(path=artifacts/"preview.png",full_page=True)
        for mode in ("single","both"):
            page.locator('[name=mode][value='+mode+']').check()
            with page.expect_download() as d:
                page.click("#action")
            path = artifacts / d.value.suggested_filename
            d.value.save_as(path)
            with pymupdf.open(path) as doc:
                assert len(doc)==1 and abs(doc[0].rect.width-(595 if mode=="single" else 1190))<1
                text = doc[0].get_text()
                assert "太陽能" in text and ("Solar energy report" in text) == (mode=="both")
        page.click("#again")
        page.click("#textTab")
        page.click("#flip")
        expect(page.locator("#domain")).to_be_hidden()
        page.click("#flip")
        page.fill("#original","Refrigerated display cases\nCase temperature\nUse cases")
        page.click("#action")
        expect(page.locator("#summary")).to_contain_text("冷凍空調術語")
        expect(page.locator("#domainNote")).to_contain_text("refrigerated display case")
        expect(page.locator("#domain")).to_be_disabled()
        assert [item.input_value() for item in page.locator("#pairs textarea").all()] == [
            "冷藏展示櫃", "櫃內溫度", "應用情境"]
        page.click("#again")
        expect(page.locator("#domainNote")).to_be_hidden()
        page.fill("#original","Randomized controlled trial\nCase\nControl group")
        page.click("#action")
        expect(page.locator("#summary")).to_contain_text("臨床醫學術語")
        expect(page.locator("#domainNote")).to_contain_text("randomized controlled trial")
        expect(page.locator("#pairs textarea").nth(1)).to_have_value("病例")
        page.screenshot(path=artifacts/"domain.png",full_page=True)
        page.click("#again")
        page.select_option("#domain","law")
        page.fill("#original","Case")
        page.click("#action")
        expect(page.locator("#pairs textarea").first).to_have_value("案件")
        expect(page.locator("#domainNote")).to_be_hidden()
        page.click("#again")
        page.select_option("#domain","refrigeration")
        page.fill("#original","Open cases")
        page.click("#action")
        expect(page.locator("#pairs textarea").first).to_have_value("開放式展示櫃")
        page.click("#again")
        page.select_option("#domain","general")
        page.fill("#original","Refrigerated cases")
        page.click("#action")
        expect(page.locator("#result")).to_be_visible()
        expect(page.locator("#summary")).not_to_contain_text("冷凍空調術語")
        page.click("#again")
        page.select_option("#domain","auto")
        page.fill("#original","The meeting starts at nine in the morning.\n\nThank you for your help.")
        page.click("#action")
        expect(page.locator("#result")).to_be_visible()
        expect(page.locator("#domainNote")).to_contain_text("一般翻譯")
        page.locator("#pairs textarea").first.fill("明早九點開會。")
        # Hold the local export response to exercise both recovery paths.
        failed = lambda route: None
        page.route("**/api/export?*", failed)
        page.click("#action")
        expect(page.locator("#outputStatus")).to_contain_text("正在產生檔案")
        page.click("#stopOutput")
        expect(page.locator("#notice")).to_contain_text("已停止等待")
        expect(page.locator("#action")).to_be_enabled()
        expect(page.locator("#pairs textarea").first).to_have_value("明早九點開會。")
        page.evaluate("""() => {
          const timer = window.setTimeout;
          window.setTimeout = (fn, ms, ...args) => {
            if (ms !== 180000) return timer(fn, ms, ...args);
            window.setTimeout = timer;
            return timer(fn, 80, ...args);
          };
        }""")
        page.click("#action")
        expect(page.locator("#notice")).to_contain_text("未在 3 分鐘內回應")
        expect(page.locator("#action")).to_be_enabled()
        page.unroute("**/api/export?*", failed)
        with page.expect_download() as d:
            page.click("#action")
        content = d.value.path().read_text(encoding="utf-8")
        assert "明早九點開會。" in content and "The meeting" in content
        page.click("#again")
        page.click("#docsTab")
        page.click("#remove")
        page.set_input_files("#picker", {"name":"bad.pdf","mimeType":"application/pdf","buffer":b"Bad file"})
        page.click("#action")
        expect(page.locator("#notice")).to_be_visible()
        assert not errors, errors
        ctx.close()
        browser.close()
        print("Browser smoke passed")

if __name__ == "__main__":
    with app.LocalServer(("127.0.0.1",app.PORT), app.Handler) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            exercise()
        finally:
            server.shutdown()
