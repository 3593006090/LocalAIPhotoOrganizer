"""Local Edge check of tag routing, completing a batch and undoing it."""
import json
from pathlib import Path
import tempfile
import threading

from PIL import Image
from playwright.sync_api import sync_playwright, expect

from organizer import scan, storage
from organizer.web import review
from organizer.web.server import Server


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
                def click(label):
                    try:
                        page.get_by_role("button", name=label, exact=True).click(timeout=12000)
                    except Exception:
                        print(errors, page.locator("#body").inner_text()[:550])
                        raise
                click("文件整理")
                click("按标签整理")
                expect(page.get_by_label("整理范围")).to_have_value("all")
                page.get_by_label("旅行 的目标目录").fill("假期/旅行")
                click("预览按标签复制")
                expect(page.locator("#body")).to_contain_text("生成 4 个文件")
                click("返回")
                if page.locator(".route-row label").first.inner_text() != "旅行":
                    click("上移 · 旅行")
                click("预览按标签移动")
                expect(page.locator("#body")).to_contain_text("生成 2 个文件")
                assert not list(dst.iterdir())
                click("确认执行")
                click("批量完成移动（2）")
                assert len(list(src.iterdir())) == len(list((dst / "假期/旅行").iterdir())) == 2
                click("确认执行")
                click("撤销本批（2）")
                assert not list(src.iterdir())
                click("确认执行")
                expect(page.locator("#body")).to_contain_text("成功 2 项")
                assert len(list(src.iterdir())) == 2 and not list((dst / "假期/旅行").iterdir())
                click("按标签整理")
                expect(page.get_by_label("旅行 的目标目录")).to_have_value("假期/旅行")
                assert not errors, errors
                print("Tag organization in Edge OK")
            finally:
                browser.close()
                server.shutdown()


if __name__ == "__main__":
    main()
