"""Use synthetic test cards while another connection holds the actual writer lock."""
from pathlib import Path
import tempfile
import threading
import os
from PIL import Image
from playwright.sync_api import sync_playwright,expect

from organizer import scan,storage
from organizer.web.server import Server
from test_oc import seed,ROOT


def check():
    with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
        base=Path(tmp)
        folder=seed(base)
        src=base/"pictures"
        for i in range(6,32):
            Image.new("RGB",(64,64),(i*6,135,155)).save(src/f"item{i}.png")
        with storage.database(folder) as db:
            scan.run(db,scan.plan([src],[],base/"target",folder),progress=lambda _:None)
        with Server(folder) as server,sync_playwright() as pw:
            threading.Thread(target=server.serve_forever,daemon=True).start()
            browser=pw.chromium.launch(channel="msedge",headless=True)
            try:
                page=browser.new_page(viewport={"width":1320,"height":820})
                errors=[]
                page.on("pageerror",lambda exc:errors.append(str(exc)))
                jobs=server.jobs
                with jobs.gate,storage.database(folder) as db:
                    db.execute("UPDATE review_settings SET revision=999")
                    jobs.activity.publish("加载本地模型",kind="AI 打标签")
                    for n in range(1,21):
                        jobs.progress(f"第一轮已检查 {n} 张")
                    page.goto(server.origin+"/#"+server.token)
                    expect(page.locator(".card")).to_have_count(24)
                    expect(page.locator("#ai")).to_be_disabled()
                    expect(page.locator("#next")).to_be_enabled()
                    page.click("#next")
                    expect(page.locator(".card")).to_have_count(8)
                    page.fill("#search","item31")
                    expect(page.locator(".card")).to_have_count(1)
                    expect(page.locator("#detail")).to_contain_text("item31.png")
                    expect(page.locator("#detail img")).to_have_attribute("alt","图片预览")
                    page.click("#reports")
                    expect(page.locator("#body")).to_contain_text("扫描任务")
                    page.click("#close")
                    page.click("#collapseLog")
                    expect(page.locator("#logLines")).to_be_hidden()
                    page.click("#collapseLog")
                    page.locator("#logLines").evaluate("e=>e.scrollTop=0")
                    expect(page.locator("#follow")).to_have_text("回到最新")
                    jobs.progress("第一轮已检查 21 张")
                    expect(page.locator("#logLines")).to_contain_text("第一轮已检查 21 张")
                    assert page.locator("#logLines").evaluate("e=>e.scrollTop===0")
                    page.click("#follow")
                    page.click("#resetFilters")
                    expect(page.locator(".card")).to_have_count(24)
                    expect(page.locator('.card img[alt="图片预览"]')).to_have_count(24,timeout=20000)
                    if os.getenv("ACTIVITY_SCREENSHOT"):
                        page.screenshot(path=str(ROOT/"docs"/"任务日志示例.png"))
                    with page.context.expect_page() as new:
                        page.click("#workspace")
                    task=new.value
                    expect(task.locator("#layout")).to_be_hidden()
                    expect(task.locator("#job")).to_contain_text("21 张")
                    task.reload()
                    expect(task.locator("#layout")).to_be_hidden()
                    task.click("#pause")
                    assert jobs.pause.wait(5)
                    db.rollback()
                jobs.activity.publish("AI 已暂停",False)
                expect(page.locator("#job")).to_have_text("AI 已暂停",timeout=12000)
                expect(page.locator("#ai")).to_be_enabled()
                expect(task.locator("#logLines")).to_contain_text("AI 已暂停")
                assert not errors,errors
                print("Concurrent gallery + task tab OK")
            finally:
                browser.close()
                server.shutdown()


if __name__=="__main__":
    check()
