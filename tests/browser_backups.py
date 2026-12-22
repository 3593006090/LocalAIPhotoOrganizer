"""Exercise backup selection and permanent deletion in an isolated local index."""
from pathlib import Path
import tempfile
import threading

from playwright.sync_api import sync_playwright,expect

from organizer import storage
from organizer.organize import snapshots
from organizer.web.server import Server


def main():
    with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]) as tmp, \
         Server(Path(tmp)/"db") as server, sync_playwright() as pw:
        folder=Path(tmp)/"db"
        with storage.database(folder) as db:
            for i in range(32):
                snapshots.save(db,folder,f"测试 {i}")
        files={r["name"] for r in snapshots.listing(folder)}
        threading.Thread(target=server.serve_forever,daemon=True).start()
        browser=pw.chromium.launch(channel="msedge",headless=True)
        try:
            page=browser.new_page()
            errors=[]
            page.on("pageerror",lambda e:errors.append(str(e)))
            page.goto(server.origin+"/#"+server.token)
            page.click("#backups")
            panel=page.locator("#body")
            def button(name):
                return panel.get_by_role("button",name=name,exact=True)
            checks=panel.get_by_role("checkbox")
            expect(button("删除所选")).to_be_disabled()
            def choose():
                check=checks.first
                check.check()
                return check.get_attribute("aria-label").split()[-1]
            selected={choose()}
            button("下一页").click()
            selected.add(choose())
            button("上一页").click()
            expect(checks.first).to_be_checked()
            button("删除所选").click()
            expect(panel).to_contain_text("永久删除 2 份")
            button("取消").click()
            expect(checks.first).to_be_checked()
            assert {r["name"] for r in snapshots.listing(folder)}==files
            button("删除所选").click()
            button("确认永久删除").click()
            expect(panel).to_contain_text("已删除 2 / 2")
            assert {r["name"] for r in snapshots.listing(folder)}==files-selected
            page.set_viewport_size(dict(width=360,height=740))
            panel.locator("summary").first.click()
            assert panel.evaluate("p=>p.scrollWidth<=p.clientWidth+1")
            button("删除全部").click()
            expect(panel).to_contain_text("没有可恢复的快照")
            button("确认永久删除").click()
            expect(panel).to_contain_text("暂无快照",timeout=15000)
            expect(button("删除全部")).to_have_count(0)
            assert not snapshots.listing(folder)
            page.on("dialog",lambda dialog:dialog.accept())
            button("手动备份").click()
            button("确认执行").click()
            expect(panel).to_contain_text("备份已校验")
            panel.locator("summary").first.click()
            button("预览恢复").click()
            button("确认执行").click()
            expect(panel).to_contain_text("已恢复")
            assert not errors,errors
            print("Backup deletion Edge OK")
        finally:
            browser.close()
            server.shutdown()


if __name__=="__main__":
    main()
