"""Local Edge check of tag routing, completing a batch and undoing it."""
import json
from pathlib import Path
import tempfile
import threading

from PIL import Image
from playwright.sync_api import sync_playwright, expect

from organizer import scan, storage, schemes
from organizer.web import review
from organizer.web.server import Server


def responsive_board(page):
    expect(page.locator('link[rel=icon]')).to_have_attribute("href", "/lpo.svg")
    assert page.locator("header img").evaluate("img=>img.complete && img.naturalWidth>0")
    for width, height in [(320, 600), (390, 760), (860, 680), (861, 650), (1050, 700), (1280, 800)]:
        page.set_viewport_size(dict(width=width, height=height))
        brand = page.locator("header strong")
        expected = "LocalPhotoOrganizer" if width >= 860 else "LPO"
        expect(brand).to_have_text(expected, use_inner_text=True)
        assert brand.evaluate("node=>node.scrollWidth<=node.clientWidth"), width
        expect(brand).to_be_in_viewport(ratio=1)
        assert page.evaluate("""() => [...document.querySelectorAll(
            'html,body,header,#panes,#layout,main,nav,aside,#activity'
        )].every(node=>node.scrollWidth<=node.clientWidth+1)"""), width
        if width > 860:
            expect(page.locator("#panes")).to_be_hidden()
            expect(page.locator("#detail")).to_be_visible()
            continue
        expect(page.locator("#detail")).to_be_hidden()
        page.locator(".card input").first.check()
        expect(page.locator("#bulk")).to_be_visible()
        page.click("#clear")
        page.locator(".card").last.click()
        expect(page.locator("#detail")).to_be_visible()
        expect(page.locator("#detail h3").first).to_have_text(page.locator(".card p").last.text_content())
        page.click('[aria-controls="filters"]')
        expect(page.locator("#filters")).to_be_visible()
        page.locator("#statuses button").first.click()
        expect(page.locator("#gallery")).to_be_visible()
        page.fill("#search", "no-such-item")
        expect(page.locator("#detailTab")).to_be_disabled()
        expect(page.locator("#empty")).to_be_visible()
        page.click("#resetFilters")
        expect(page.locator(".card")).to_have_count(2)
        expect(page.locator("#detailTab")).to_be_enabled()
        if width == 390:
            # Type and open a thumbnail in the same turn, before the 300 ms lookup.
            for query, matched in [(".png", True), (page.locator(".card p").first.inner_text(), False)]:
                card = page.locator(".card").last.element_handle()
                name = card.query_selector("p").inner_text()
                card.evaluate("""(card, value) => {
                    const search = document.getElementById('search');
                    search.value = value;
                    search.dispatchEvent(new Event('input'));
                    card.click();
                }""", query)
                page.wait_for_function("card => !card.isConnected", arg=card)
                if matched:
                    expect(page.locator("#detail")).to_be_visible()
                    expect(page.locator("#detail h3").first).to_have_text(name)
                    page.click('[aria-controls="gallery"]')
                else:
                    expect(page.locator("#detail")).to_be_hidden()
                    expect(page.locator("#gallery")).to_be_visible()
            page.click("#resetFilters")
            expect(page.locator(".card")).to_have_count(2)


def main():
    root = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory(dir=root) as work:
        folder, src, dst = (Path(work) / p for p in ("state", "样本", "输出"))
        src.mkdir()
        dst.mkdir()
        for i in range(2):
            Image.new("RGB", (60, 80), (50, i * 100, 90)).save(src / f"{i}.png")
        config = scan.plan([src], [], dst, folder)
        with storage.database(folder) as db:
            scan.run(db, config, progress=lambda _: None)
            review.upgrade(db, folder)
            review.views(db)
            with db:
                db.execute("UPDATE review_settings SET config=?", (json.dumps(config),))
            rev = db.execute("SELECT revision FROM review_settings").fetchone()[0]
            review.apply(db, folder, dict(action="custom", ids=[1, 2], names=["旅行", "海边"], revision=rev))
            key=schemes.change(db,dict(name="旅行分类",model="siglip",labels=[
                dict(name="海边"),dict(name="旅行",path="假期/旅行")]))["id"]
            with db:
                plan=schemes.freeze(db,key)
                db.execute("INSERT INTO ai_runs VALUES(1,1,?,'done',NULL,NULL)",(schemes.dump(dict(scheme=plan)),))
                for version in (1,2):
                    schemes.publish(db,1,version,plan,dict(matches=["旅行","海边"],extras=["Furry"]))
        with Server(folder) as server, sync_playwright() as pw:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            browser = pw.chromium.launch(channel="msedge", headless=True)
            try:
                page = browser.new_page(viewport={"width": 1280, "height": 800})
                errors = []
                page.on("pageerror", lambda exc: errors.append(str(exc)))
                def handle_dialog(dialog):
                    if dialog.type == "alert":
                        errors.append(dialog.message)
                    dialog.accept()
                page.on("dialog", handle_dialog)
                page.goto(server.origin + "/#" + server.token)
                expect(page.locator(".card")).to_have_count(2)
                expect(page.locator(".steps button")).to_have_text(["更新索引","智能去重","分类方案","AI 识别","确认工作台","文件整理"])
                expect(page.locator("#detail .destination")).to_have_value("海边")
                page.click("#ai")
                page.locator("#body summary").filter(has_text="来源辅助").click()
                page.locator("#body select[aria-label='海边']").select_option("活动线索")
                old=page.locator("#aiScheme").element_handle()
                page.get_by_text("保存辅助设置",exact=True).click()
                page.wait_for_function("old=>!old.isConnected",arg=old)
                expect(page.locator("#body select[aria-label='海边']")).to_have_value("活动线索")
                expect(page.get_by_text("仅识别当前筛选",exact=True)).to_be_visible()
                page.click("#close")
                responsive_board(page)
                if __import__("os").environ.get("V2_CAPTURE"):
                    page.screenshot(path=str(root/"tmp-v2/board.png"))
                def click(label):
                    try:
                        page.get_by_role("button", name=label, exact=True).click(timeout=12000)
                    except Exception:
                        print(errors, page.locator("#body").inner_text()[:550])
                        raise
                page.locator("#categories button").filter(has_text="海边").click()
                page.locator("#detail .destination").select_option("旅行")
                page.locator("#detail .vote").filter(has_text="Furry").click()
                click("跨页确认整组")
                expect(page.locator(".card")).to_have_count(0)
                page.click("#resetFilters")
                expect(page.locator(".card")).to_have_count(2)
                click("文件整理")
                expect(page.get_by_label("整理范围")).to_have_value("all")
                page.get_by_label("整理方式").select_option("copy")
                click("预览整理")
                expect(page.locator("#body")).to_contain_text("生成 2 个文件")
                expect(page.locator("#body")).to_contain_text("假期")
                click("返回")
                click("预览整理")
                expect(page.locator("#body")).to_contain_text("生成 2 个文件")
                expect(page.locator("#moveOnce")).not_to_be_checked()
                assert not list(dst.iterdir())
                click("确认执行")
                click("批量完成移动（2）")
                assert len(list(src.iterdir())) == len(list(dst.rglob("*.png"))) == 2
                click("确认执行")
                click("撤销本批（2）")
                assert not list(src.iterdir())
                click("确认执行")
                expect(page.locator("#body")).to_contain_text("成功 2 项")
                assert len(list(src.iterdir())) == 2 and not list((dst / "假期/旅行").iterdir())
                click("预览整理")
                page.check("#moveOnce")
                expect(page.locator("#body")).to_contain_text("立即移除对应来源")
                click("确认执行")
                expect(page.locator("#body")).to_contain_text("成功 2 项")
                assert len(list(dst.rglob("*.png")))==2 and not list(src.iterdir())
                click("撤销本批（2）")
                click("确认执行")
                expect(page.locator("#body")).to_contain_text("成功 2 项")
                assert len(list(src.iterdir()))==2
                page.click("#close")
                page.click("#clearTags")
                expect(page.locator("#body")).to_contain_text("重置 2 个已确认")
                page.locator("#body button").filter(has_text="取消").click()
                page.click("#clearTags")
                page.click("#confirmClearTags")
                expect(page.locator("#modal")).not_to_be_visible()
                expect(page.locator(".card")).to_have_count(2)
                page.click("#clearTags")
                expect(page.locator("#body")).to_contain_text("没有可清除")
                assert len(list(src.iterdir()))==2
                assert not errors, errors
                print("Tag organization in Edge OK")
            finally:
                browser.close()
                server.shutdown()


if __name__ == "__main__":
    main()
