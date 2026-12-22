"""Local UI exercise with generated colour cards and controlled vectors."""
import tempfile
import threading
from pathlib import Path

from playwright.sync_api import expect,sync_playwright
from organizer.web.server import Server
from test_oc import ROOT,seed


def main():
    with tempfile.TemporaryDirectory(dir=ROOT) as d:
        folder=seed(Path(d))
        with Server(folder) as server,sync_playwright() as pw:
            threading.Thread(target=server.serve_forever,daemon=True).start()
            browser=pw.chromium.launch(channel="msedge",headless=True)
            page=browser.new_page(viewport={"width":1360,"height":860})
            page.set_default_timeout(8000)
            prompts=iter(["测试甲","测试乙","新名字"])
            def answer(dialog):
                if dialog.type=="prompt":
                    dialog.accept(next(prompts))
                elif dialog.type=="confirm":
                    dialog.accept()
                else:
                    print(dialog.message)
                    dialog.dismiss()
            page.on("dialog",answer)
            page.on("pageerror",lambda exc:print("JS ERROR",exc))
            page.goto(server.origin+"/#"+server.token)
            def click(label):
                scope=page if label=="OC 角色分组" else page.locator("#body")
                scope.get_by_role("button",name=label,exact=True).click()
            expect(page.locator(".card")).to_have_count(6)
            click("OC 角色分组")
            expect(page.locator("#body")).to_contain_text("候选 2 组")
            expect(page.locator(".oc-cover img")).to_have_count(5)
            search=page.get_by_placeholder("搜索角色名或文件名")
            search.fill("item0.png")
            expect(page.locator(".oc-cover")).to_have_count(1)
            page.get_by_text("候选 1",exact=True).click()
            page.locator(".oc-zoom").first.click()
            expect(page.locator(".oc-large img")).to_be_visible()
            page.keyboard.press("Escape")
            expect(page.locator(".oc-item input:checked")).to_have_count(0)
            click("‹ 全部分组")
            expect(search).to_have_value("item0.png")
            search.fill("")
            page.get_by_text("候选 1",exact=True).click()
            click("全选本页")
            click("确认并命名")
            page.locator(".oc-grid").get_by_text("测试甲",exact=True).click()
            page.locator(".oc-item input").first.check()
            click("拆出新组")
            page.locator(".oc-shell nav").get_by_text("草稿").click()
            expect(page.locator(".oc-cover")).to_have_count(1)
            page.locator(".oc-grid").get_by_text("测试乙",exact=True).click()
            click("确认分组")
            page.locator(".oc-grid").get_by_text("测试乙",exact=True).click()
            click("改名")
            page.locator(".oc-grid").get_by_text("新名字",exact=True).click()
            page.locator(".oc-controls select").select_option("1")
            click("整组合并")
            expect(page.locator("#body")).to_contain_text("已保存 1 组")
            page.reload()
            expect(page.locator(".card")).to_have_count(6)
            click("OC 角色分组")
            page.locator(".oc-grid").get_by_text("测试甲",exact=True).click()
            expect(page.locator(".oc-item")).to_have_count(3)
            page.locator(".oc-item input").first.check()
            click("设为参考图")
            expect(page.locator("#body")).to_contain_text("已保存 1 组")
            page.set_viewport_size({"width":390,"height":820})
            def check_width():
                assert page.locator("#modal").evaluate("d=>d.scrollWidth<=d.clientWidth+1")
            check_width()
            search.fill("测试甲")
            expect(page.locator(".oc-cover")).to_have_count(1)
            page.locator(".oc-grid").get_by_text("测试甲",exact=True).click()
            check_width()
            expect(page.locator(".oc-grid")).to_contain_text("已确认参考图")
            browser.close()
            server.shutdown()
            print("OC browser OK")


if __name__=="__main__":
    main()
