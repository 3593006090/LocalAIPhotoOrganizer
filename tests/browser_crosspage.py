"""Edge regression for per-image drafts and a 101-picture filtered group."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from PIL import Image
from playwright.sync_api import expect, sync_playwright

from organizer import scan, schemes, storage
from organizer.web import review
from organizer.web.server import Server


def seed(state, source, output):
    source.mkdir()
    output.mkdir()
    for i in range(103):
        name = f"trip-{i}.png" if i < 102 else "outside.png"
        Image.new("RGB", (40, 40), (i, 70, 90)).save(source / name)
    config = scan.plan([source], [], output, state)
    with storage.database(state) as db:
        scan.run(db, config, progress=lambda _: None)
        review.upgrade(db, state)
        review.views(db)
        scheme = schemes.change(db, dict(name="假期", model="siglip", labels=[
            dict(name="海边"), dict(name="城市"), dict(name="晴天", search=True)]))
        with db:
            db.execute("UPDATE review_settings SET config=?", (json.dumps(config),))
            frozen = schemes.freeze(db, scheme["id"])
            db.execute("INSERT INTO ai_runs VALUES(1,1,?,'done',NULL,NULL)",
                       (schemes.dump(dict(scheme=frozen)),))
            for version, name in db.execute("SELECT version,name FROM files"):
                labels = ["城市"] if name == "trip-101.png" else ["海边", "城市", "晴天"]
                schemes.publish(db, 1, version, frozen, dict(matches=labels, extras=["Furry"]))


def main():
    with TemporaryDirectory(dir=Path(__file__).resolve().parents[1]) as work:
        state, source, output = (Path(work) / n for n in ("index", "source", "result"))
        seed(state, source, output)
        with Server(state) as server, sync_playwright() as pw:
            Thread(target=server.serve_forever, daemon=True).start()
            browser = pw.chromium.launch(channel="msedge", headless=True)
            try:
                page = browser.new_page()
                dialogs, errors = [], []
                page.on("pageerror", lambda exc: errors.append(str(exc)))

                def respond(dialog):
                    dialogs.append(dialog.message)
                    if len(dialogs) == 1:
                        dialog.dismiss()
                    else:
                        dialog.accept()

                page.on("dialog", respond)
                page.goto(server.origin + "/#" + server.token)
                expect(page.locator("#total")).to_have_text("共 103 张")
                page.locator("#categories button").filter(has_text="海边").click()
                expect(page.locator("#total")).to_have_text("共 102 张")
                page.fill("#search", "trip")
                page.press("#search", "Enter")
                expect(page.locator("#total")).to_have_text("共 101 张")
                expect(page.locator("#page")).to_have_text("1 / 6")
                page.click("#select")
                expect(page.locator("#number")).to_have_text("已选 20 张")
                with page.expect_event("dialog"):
                    page.click("#apply")
                assert "可确认 20 张" in dialogs[0], dialogs
                page.click("#clear")
                page.locator(".destination").select_option("城市")
                page.locator("#detail .vote").filter(has_text="Furry").click()
                page.click("#next")
                expect(page.locator("#page")).to_have_text("2 / 6")
                page.click("#groupConfirm")
                expect(page.locator("#total")).to_have_text("共 0 张", timeout=60000)
                assert "101 张 / 6 页" in dialogs[1] and "城市 · 1 张" in dialogs[1], dialogs
                assert not errors, errors
            finally:
                browser.close()
                server.shutdown()
        with storage.reader(state) as db:
            rows = db.execute("SELECT destination,selected FROM decisions WHERE state='confirmed'").fetchall()
            assert len(rows) == 101
            assert sum(p == "城市" for p, _ in rows) == 1
            for path, selected in rows:
                assert set(json.loads(selected)) == {"晴天", "城市", "海边"} | ({"Furry"} if path == "城市" else set())
            assert {r[0] for r in db.execute("""SELECT name FROM files JOIN decisions USING(version)
                                              WHERE decisions.state='pending'""")} == {"trip-101.png", "outside.png"}
        assert not list(output.iterdir()) and len(list(source.iterdir())) == 103
        print("Edge filtered cross-page confirmation OK (101 of 103)")


if __name__ == "__main__":
    main()
