"""Check pre-AI duplicate selection on an isolated sample library."""
import shutil
import tempfile
import threading
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright,expect
from organizer.web.server import Server

ROOT=Path(__file__).resolve().parents[1]


def check():
    with tempfile.TemporaryDirectory(dir=ROOT) as d:
        base=Path(d)
        src=base/"示例图片"
        src.mkdir()
        (base/"output").mkdir()
        for name in ["dog.jpg","astronaut.png"]:
            shutil.copyfile(ROOT/name,src/name)
        shutil.copyfile(src/"dog.jpg",src/"copy.jpg")
        with Image.open(src/"dog.jpg") as im:
            im.resize((380,300)).save(src/"scaled.jpg")
        with Server(base/"state") as server,sync_playwright() as pw:
            threading.Thread(target=server.serve_forever,daemon=True).start()
            browser=pw.chromium.launch(channel="msedge",headless=True)
            page=browser.new_page(viewport={"width":1400,"height":860})
            page.set_default_timeout(20000)
            page.on("dialog",lambda dialog:dialog.accept())
            page.on("pageerror",lambda e:print("JS ERROR",e))
            page.on("response",lambda r: print("HTTP",r.status,r.url) if r.status>=400 else None)
            page.goto(server.origin+"/#"+server.token)
            page.locator("#empty button").click()
            page.locator("textarea").first.fill(str(src))
            page.locator("dialog input").fill(str(base/"output"))
            page.get_by_text("预览索引").click()
            cards=page.locator(".card")
            expect(cards).to_have_count(4,timeout=150000)
            page.click("#sources")
            expect(page.locator("#body")).to_contain_text("当前筛选 4")
            page.get_by_text("元数据",exact=True).click()
            page.locator("#body button").filter(has_text="未读到支持字段").first.click()
            expect(page.locator("#body summary").filter(has_text="元数据")).to_contain_text("未读到支持字段")
            page.get_by_text("应用来源筛选",exact=True).click()
            expect(page.locator("#queryInfo")).to_contain_text("未读到支持字段")
            page.click("#sources")
            page.get_by_text("清除来源条件",exact=True).click()
            page.locator(".card input[type=checkbox]").first.check()
            page.click("#sources")
            page.get_by_text("活动时间段与集中拍摄",exact=True).click()
            page.get_by_text("手动补入所选图片",exact=True).click()
            page.get_by_placeholder("活动标签名称").fill("演示活动")
            page.get_by_text("添加活动标签",exact=True).click()
            expect(page.locator("#modal")).not_to_be_visible()
            page.click("#sources")
            expect(page.locator("#body")).to_contain_text("演示活动 · 1")
            page.click("#close")
            page.click("#duplicates")
            page.get_by_text("开始检查",exact=True).click()
            expect(page.locator("#body")).to_contain_text("完全重复 1 组 · 视觉近似 1 组")
            expect(page.locator(".comparison img[alt=图片预览]")).to_have_count(2)
            for kind in ("CSV","HTML"):
                with page.expect_download() as event:
                    page.get_by_text("导出 "+kind).click()
                report=event.value.path().read_text(encoding="utf-8-sig")
                assert "完全重复" in report and "视觉近似" in report and "scaled.jpg" in report
            page.get_by_text("批量择优 · 仅完全重复组").click()
            expect(page.locator("#body")).to_contain_text("已加入待删除组 1 张")
            expect(page.locator("#rejectCount")).to_have_text("1")
            assert len(list(src.iterdir()))==4
            browser.close()
            server.shutdown()
            print("Edge pre-AI dedup OK")

if __name__=="__main__":
    check()
