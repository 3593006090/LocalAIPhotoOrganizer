import tempfile
import threading
from pathlib import Path
from playwright.sync_api import sync_playwright, expect
from organizer.web.server import Server
from test_oc import ROOT, seed


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(dir=ROOT) as d, Server(seed(Path(d))) as server, sync_playwright() as pw:
        threading.Thread(target=server.serve_forever,daemon=True).start()
        browser = pw.chromium.launch(channel="msedge",headless=True)
        page = browser.new_page()
        page.goto(server.origin+"/#"+server.token)
        page.locator('.card input[type=checkbox]').first.check()
        def click(label):
            page.get_by_role('button',name=label,exact=True).first.click()
        click('找同一角色')
        page.get_by_label('左',exact=True).first.fill("10")
        click("预览当前筛选 · 所有页")
        click("指定为插画并查找")
        panel = page.locator('.subject-search')
        expect(panel).to_contain_text('待核对 5',timeout=90000)
        click("是")
        expect(panel).to_contain_text('已确认 1')
        panel.get_by_text("撤销",exact=True).click()
        expect(panel).to_contain_text('已确认 0')
        for width in [390,900,1366,1920]:
            page.set_viewport_size(dict(width=width,height=860))
            assert panel.evaluate("e=>e.scrollWidth<=e.clientWidth+1")
            if width==1366:
                page.screenshot(path=str(ROOT/'subject-demo.png'))
        browser.close()
        server.shutdown()
