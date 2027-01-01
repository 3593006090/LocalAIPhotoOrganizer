"""Responsive workbench checks with a disposable local index."""
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import os

from playwright.sync_api import expect, sync_playwright
from browser_crosspage import seed
from organizer.web.server import Server


def main():
    root = Path(__file__).resolve().parents[1]
    with TemporaryDirectory(dir=root) as work:
        state, source, out = (Path(work)/name for name in ("index", "source", "out"))
        seed(state, source, out)
        with Server(state) as server, sync_playwright() as pw:
            Thread(target=server.serve_forever, daemon=True).start()
            browser = pw.chromium.launch(channel="msedge", headless=True)
            errors = []
            try:
                page = browser.new_page(device_scale_factor=0.75)
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.goto(server.origin + "/#" + server.token)
                expect(page.locator("#total")).to_have_text("共 103 张")
                for width, height in [(1366,768),(1024,700),(390,844),(900,600),(1920,1080)]:
                    page.set_viewport_size(dict(width=width,height=height))
                    page.locator("#select").click()
                    expect(page.locator("#bulk")).to_be_visible()
                    if os.getenv("LPO_LAYOUT_SHOTS") and width in (390,1366):
                        page.screenshot(path=f".layout-{width}-bulk.png")
                    page.select_option("#operation", "target")
                    expect(page.locator("#value")).to_be_visible()
                    assert page.locator("#bulk").evaluate("e=>e.scrollWidth<=e.clientWidth+2"), width
                    page.select_option("#operation", "accept")
                    page.locator("#clear").click()
                    for key in ("gallery","formats","resolution","sources","settings","plans","ai","organize","reports","dates","rejectList","power"):
                        if key != "gallery":
                            if key == "power" and page.locator("#panes").is_visible():
                                page.locator('[aria-controls="filters"]').click()
                            page.locator("#"+key).click(timeout=4000)
                            expect(page.locator("#modal")).to_be_visible()
                        page.wait_for_timeout(140)
                        if os.getenv("LPO_LAYOUT_SHOTS") and width in (390,1366):
                            page.screenshot(path=f".layout-{width}-{key}.png")
                        bad = page.evaluate("""() => [...document.querySelectorAll(
                          'body,header,.steps,#gallery,#detail,#filters,#modal,#body,#find,.toolbar,#layout'
                        )].filter(n=>n.clientWidth && n.scrollWidth>n.clientWidth+2).map(n=>n.id||n.className||n.tagName)""")
                        if bad:
                            errors.append((width,key,bad))
                        if key != "gallery":
                            page.locator("#close").click()
                            if key == "power" and page.locator("#panes").is_visible():
                                page.locator('[aria-controls="gallery"]').click()
                assert not errors,errors
                print("Responsive gallery and eleven dialogs OK")
            finally:
                browser.close()
                server.shutdown()


if __name__ == "__main__":
    main()
