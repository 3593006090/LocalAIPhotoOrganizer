"""Exercise local AI search, dates, similarity, duplicate preview and downloads."""
import shutil
import tempfile
import threading
from time import perf_counter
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
            page.locator("#ai").click()
            page.get_by_text("预览打标签 #1",exact=True).click()
            expect(page.locator("#job")).to_have_text("AI 打标签完成",timeout=150000)
            expect(page.locator("#detail")).not_to_contain_text("尚未分析")
            detail=page.locator("#detail")
            cards.filter(has_text="dog.jpg").click()
            expect(detail.locator("h3").first).to_have_text("dog.jpg")
            detail.locator(".addLabel").fill("个人收藏")
            detail.locator(".addLabel").press("Enter")
            detail.locator(".destination").select_option("个人收藏")
            detail.get_by_text("确认标签和目标",exact=True).click()
            expect(cards.filter(has_text="dog.jpg")).to_contain_text("已确认")
            cards.filter(has_text="copy.jpg").click()
            expect(detail).to_contain_text("根据人工审核推荐")
            expect(cards.filter(has_text="copy.jpg")).to_contain_text("待确认")
            detail.get_by_text("添加标签 · 个人收藏",exact=True).click()
            expect(detail.locator(".chip").filter(has_text="个人收藏")).to_have_count(1)
            expect(cards.filter(has_text="copy.jpg")).to_contain_text("待确认")
            expect(detail).to_contain_text("修改记录 (1)")
            print("Edge feedback OK",flush=True)
            page.select_option("#mode","text")
            page.fill("#search","一名宇航员")
            page.locator("#find button").first.click()
            expect(cards.first.locator(".match")).to_be_visible(timeout=60000)
            expect(cards.first).to_contain_text("astronaut.png")
            page.fill("#search","一只白色的狗")
            start=perf_counter()
            page.locator("#find button").first.click()
            expect(cards.last).to_contain_text("astronaut.png")
            print("Second text search ms",round((perf_counter()-start)*1000),flush=True)
            # Alternate the expected subject so a stale page cannot satisfy the check.
            for text, person in (("穿着太空服的女性", True), ("毛茸茸的宠物犬", False), ("宇航服人像", True)):
                page.fill("#search", text)
                page.locator("#find button").first.click()
                expect(cards.first if person else cards.last).to_contain_text("astronaut.png")
            print("Semantic top result on the two public subjects: 5/5", flush=True)
            page.wait_for_timeout(500)
            page.screenshot(path=str(base/"search-check.png"))
            page.get_by_text("查找相似图片",exact=True).click()
            expect(cards).to_have_count(3)
            page.click("#resetFilters")
            expect(cards).to_have_count(4)
            page.click("#dates")
            page.locator("input[type=date]").first.fill("2099-01-01")
            page.get_by_text("应用日期").click()
            expect(cards).to_have_count(0)
            page.click("#resetFilters")
            expect(cards).to_have_count(4)
            page.click("#duplicates")
            page.get_by_text("开始检查",exact=True).click()
            expect(page.locator("#body")).to_contain_text("完全重复 1 组 · 视觉近似 1 组")
            expect(page.locator(".comparison img[alt=图片预览]")).to_have_count(2)
            for kind in ("CSV","HTML"):
                with page.expect_download() as event:
                    page.get_by_text("导出 "+kind).click()
                report=event.value.path().read_text(encoding="utf-8-sig")
                assert "完全重复" in report and "视觉近似" in report and "scaled.jpg" in report
            page.get_by_text("下一组",exact=True).click()
            expect(page.locator(".comparison")).to_contain_text("scaled.jpg")
            expect(page.locator(".comparison img[alt=图片预览]")).to_have_count(2)
            page.screenshot(path=str(base/"duplicate-check.png"))
            assert len(list(src.iterdir()))==4
            browser.close()
            server.shutdown()
            print("Edge search OK")


if __name__=="__main__":
    check()
