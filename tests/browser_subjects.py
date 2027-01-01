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
        stage = page.locator('.subject-stage').first
        expect(stage.locator('img')).to_have_attribute("alt","图片预览")
        box = stage.bounding_box()
        page.mouse.move(box["x"]+5,box["y"]+5)
        page.mouse.down()
        page.mouse.move(box["x"]+box["width"]-5,box["y"]+box["height"]-5)
        page.mouse.up()
        assert float(page.get_by_label('右',exact=True).first.input_value())<100
        page.get_by_label('左',exact=True).first.fill("10")
        click("标记当前框为特征")
        expect(page.get_by_text("编辑特征 1",exact=True)).to_be_visible()
        page.get_by_label("探索跨画风",exact=False).check()
        click("预览当前筛选 · 所有页")
        click("指定为插画并查找")
        panel = page.locator('.subject-search')
        expect(panel).to_contain_text('待核对 5',timeout=90000)
        panel.get_by_text("排除此框",exact=True).first.click()
        expect(panel).to_contain_text('待核对 5')
        panel.get_by_text("撤销",exact=True).click()
        click("是")
        expect(panel).to_contain_text('已确认 1')
        panel.get_by_text("撤销",exact=True).click()
        expect(panel).to_contain_text('已确认 0')
        for width in [390,900,1366,1920]:
            page.set_viewport_size(dict(width=width,height=860))
            assert panel.evaluate("e=>e.scrollWidth<=e.clientWidth+1")
            if width==1366:
                page.screenshot(path=str(ROOT/'subject-demo.png'))
        panel.get_by_placeholder('相册名称').fill('演示')
        click('保存参考及确认结果')
        expect(panel).to_contain_text('已保存')
        click('查看相册')
        expect(page.locator('.card')).to_have_count(1)
        click('找同一角色')
        expect(page.locator('.subject-search')).to_contain_text('演示')
        page.locator('.subject-search').get_by_text('继续查找',exact=True).click()
        expect(page.locator('.subject-stage')).to_have_count(1)
        page.keyboard.press('Escape')
        click('找同一人物')
        expect(page.locator('.subject-search')).to_contain_text('人脸特征仅用于本次本地检索')
        page.keyboard.press('Escape')
        browser.close()
        server.shutdown()
