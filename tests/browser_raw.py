"""Exercise the local camera fixture in Edge without touching a user library."""
import shutil
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from PIL import Image
from playwright.sync_api import expect, sync_playwright

from organizer import scan, storage
from organizer.web import review
from organizer.web.server import Server


def main():
    root = Path(__file__).resolve().parents[1]
    with TemporaryDirectory(dir=root) as work:
        state, source, output = (Path(work) / n for n in ("index", "相机", "result"))
        source.mkdir()
        output.mkdir()
        camera = source / "测试.01.Cr2"
        shutil.copyfile(root / "rawpy-main/test/RAW_CANON_5DMARK2_PREPROD.CR2", camera)
        Image.new("RGB", (40,40), "green").save(camera.with_suffix(".jpg"))
        config = scan.plan([source], [], output, state)
        with storage.database(state) as db:
            scan.run(db, config, progress=lambda _: None)
            review.upgrade(db, state)
            with db:
                db.execute("UPDATE review_settings SET config=?", (json.dumps(config),))
        with Server(state) as server, sync_playwright() as pw:
            Thread(target=server.serve_forever, daemon=True).start()
            browser = pw.chromium.launch(channel="msedge", headless=True)
            try:
                page = browser.new_page()
                errors = []
                page.on("pageerror", lambda exc: errors.append(str(exc)))
                page.goto(server.origin + "/#" + server.token)
                expect(page.locator("#total")).to_have_text("共 2 张")
                page.click("#formats")
                page.get_by_label("全部 RAW (1)", exact=True).check()
                expect(page.get_by_label("CR2 (1)", exact=True)).to_be_checked()
                page.get_by_label("NEF (0)", exact=True).uncheck()
                page.locator("#body").get_by_text("应用", exact=True).click()
                expect(page.locator("#total")).to_have_text("共 1 张")
                expect(page.locator("#detail")).to_contain_text("缩略图", timeout=15000)
                page.click("#formats")
                page.get_by_text("清除格式", exact=True).click()
                expect(page.locator("#total")).to_have_text("共 2 张")
                assert not errors, errors
            finally:
                browser.close()
                server.shutdown()
        assert len(list(source.iterdir())) == 2 and not list(output.iterdir())
        print("Edge RAW filter and preview OK")


if __name__ == "__main__":
    main()
