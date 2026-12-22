"""Real local web UI and requests, with the driver replaced by a test double."""
import tempfile
import threading
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright,expect

from organizer.web.server import Server


def main():
    changes=[]
    def fake(data=None):
        if data is not None:
            assert data==dict(mode=data["mode"],confirm=True)
            changes.append(data["mode"])
        return dict(exe="python.exe",mode=changes[-1] if changes else "default",
                    gpus=[["Test GPU","P3","780","50","87","1400"]])
    with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]) as tmp, \
         patch("organizer.web.power.control",side_effect=fake), \
         Server(Path(tmp)/"db") as server, sync_playwright() as pw:
        threading.Thread(target=server.serve_forever,daemon=True).start()
        browser=pw.chromium.launch(channel="msedge",headless=True)
        try:
            page=browser.new_page()
            errors=[]
            page.on("pageerror",lambda e:errors.append(str(e)))
            page.goto(server.origin+"/#"+server.token)
            page.click("#power")
            panel=page.locator(".power-panel")
            high=panel.get_by_role("button",name="最高性能优先")
            restore=panel.get_by_role("button",name="恢复默认")
            expect(panel).to_contain_text("780 MHz")
            expect(restore).to_be_disabled()
            page.once("dialog",lambda d:d.dismiss())
            high.click()
            assert not changes
            page.once("dialog",lambda d:d.accept())
            high.click()
            expect(restore).to_be_enabled()
            expect(high).to_be_disabled()
            page.set_viewport_size(dict(width=360,height=720))
            assert panel.evaluate("p=>p.scrollWidth<=p.clientWidth+1")
            page.once("dialog",lambda d:d.accept())
            restore.click()
            expect(high).to_be_enabled()
            assert changes==["high","default"]
            with patch("organizer.web.power.control",return_value=dict(
                    exe="python.exe",mode="unavailable",gpus=[],reason="模拟无驱动")):
                panel.get_by_text("刷新读数").click()
                expect(panel).to_contain_text("模拟无驱动")
                expect(high).to_be_disabled()
                expect(restore).to_be_disabled()
            assert not errors,errors
            print("Power UI Edge OK")
        finally:
            browser.close()
            server.shutdown()


if __name__=="__main__":
    main()
