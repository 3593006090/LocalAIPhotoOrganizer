from contextlib import ExitStack
from playwright.sync_api import sync_playwright, expect
from test_model_management import fixtures
from test_project_switch import running


def main():
    with ExitStack() as stack:
        base,_=fixtures(stack)
        server=stack.enter_context(running(base))
        pw=stack.enter_context(sync_playwright())
        browser=pw.chromium.launch(channel="msedge",headless=True)
        stack.callback(browser.close)
        page=browser.new_page()
        page.on("dialog",lambda dialog:dialog.accept())
        page.goto(server.origin+"/#"+server.token)
        page.locator("#projectSplash").get_by_text("模型管理").click()
        rows=page.locator(".model-row")
        expect(rows).to_have_count(3)
        for width in (1440,390):
            page.set_viewport_size(dict(width=width,height=820))
            assert page.locator("#modal").evaluate("n=>n.scrollWidth<=n.clientWidth+1")
        for i in (1,2):
            rows.nth(i).get_by_text("下载模型").click()
            expect(rows.nth(i)).to_contain_text("已安装")
        rows.nth(1).get_by_text("删除模型").click()
        expect(rows.nth(1)).to_contain_text("未安装")
        expect(rows.nth(2)).to_contain_text("已安装")
        rows.nth(1).get_by_text("下载模型").click()
        expect(rows.nth(1)).to_contain_text("已安装")
        print("Edge model management OK")


if __name__=="__main__":
    main()
