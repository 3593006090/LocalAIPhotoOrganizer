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
            result=scan.run(db,scan.plan([src],[],base/"target",folder),progress=lambda _:None)
            with db:
                db.executemany("INSERT INTO errors(task,path,stage,kind,reason) VALUES(?,?,'read','ValueError','无法识别')",
                               [(result["task"],f"sample-{i}.jpg") for i in range(21)])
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
                    # Hold two slow previews so the last clicked image must jump the queue.
                    held=[]
                    requested=[]
                    def slow_preview(route):
                        requested.append(route.request.post_data_json["version"])
                        if len(requested)<=2:
                            held.append(route)
                        else:
                            route.continue_()
                    page.route(server.origin+"/thumb",slow_preview)
                    page.goto(server.origin+"/#"+server.token)
                    expect(page.locator(".card")).to_have_count(20)
                    expect(page.locator("#detail .quick-tags")).to_be_disabled()
                    page.locator(".card").last.click()
                    expect(page.locator("#detail h3").first).to_have_text(page.locator(".card p").last.inner_text())
                    assert len(held)==2
                    held[0].continue_()
                    expect(page.locator("#detail img")).to_have_attribute("alt","图片预览")
                    assert requested[2]==int(page.locator(".card").last.get_attribute("data-id"))
                    held[1].continue_()
                    page.unroute(server.origin+"/thumb",slow_preview)
                    expect(page.locator("#ai")).to_be_disabled()
                    expect(page.locator("#next")).to_be_enabled()
                    page.click("#next")
                    expect(page.locator(".card")).to_have_count(12)
                    page.fill("#search","item31")
                    expect(page.locator(".card")).to_have_count(1)
                    expect(page.locator("#detail")).to_contain_text("item31.png")
                    expect(page.locator("#detail img")).to_have_attribute("alt","图片预览")
                    page.click("#reports")
                    expect(page.locator("#body")).to_contain_text("扫描任务")
                    page.locator("dialog summary").filter(has_text="21 条异常").click()
                    next_errors=page.get_by_role("button",name="下一页异常")
                    expect(page.locator("#body")).to_contain_text("sample-0.jpg")
                    expect(page.locator("#body")).not_to_contain_text("sample-20.jpg")
                    next_errors.click()
                    expect(next_errors).to_be_disabled()
                    expect(page.locator("#body")).to_contain_text("sample-20.jpg")
                    page.get_by_role("button",name="上一页异常").click()
                    expect(page.locator("#body")).to_contain_text("sample-0.jpg")
                    page.click("#close")
                    expect(page.locator("#elapsed")).to_contain_text("已用")
                    bottom="() => {const e=document.getElementById('logLines'); return e.scrollHeight-e.clientHeight-e.scrollTop<2}"
                    page.wait_for_function(bottom,timeout=3000)
                    jobs.progress("正在核对图片特征")
                    expect(page.locator("#logLines .log-row").last).to_contain_text("正在核对图片特征")
                    page.wait_for_function(bottom,timeout=3000)
                    page.click("#collapseLog")
                    expect(page.locator("#logLines")).to_be_hidden()
                    page.click("#collapseLog")
                    page.locator("#logLines").evaluate("e=>e.scrollTop=0")
                    expect(page.locator("#follow")).to_have_text("回到最新")
                    jobs.progress("第一轮已检查 21 张")
                    expect(page.locator("#logLines")).to_contain_text("第一轮已检查 21 张")
                    expect(page.locator("#unread")).to_have_text("新 1 条")
                    assert page.locator("#logLines").evaluate("e=>e.scrollTop===0")
                    page.click("#follow")
                    page.wait_for_function(bottom,timeout=3000)
                    expect(page.locator("#unread")).to_be_hidden()
                    for i in range(305):
                        jobs.progress(f"第一轮已检查 21 张 · 测试记录 {i}")
                    expect(page.locator("#logLines .log-row")).to_have_count(300)
                    page.wait_for_function(bottom,timeout=3000)
                    expect(page.locator("#follow")).to_have_attribute("aria-pressed","true")
                    page.click("#resetFilters")
                    expect(page.locator(".card")).to_have_count(20)
                    expect(page.locator('.card img[alt="图片预览"]')).to_have_count(20,timeout=20000)
                    expect(page.locator("#detail .quick-tags")).to_be_disabled()
                    details=[]
                    def record_detail(route):
                        details.append(route.request.post_data_json["version"])
                        route.continue_()
                    page.route(server.origin+"/detail",record_detail)
                    elapsed=page.evaluate("""async () => {
                        const cards=[...document.querySelectorAll('.card')];
                        const start=performance.now();
                        for(const card of cards.slice(0,10))card.click();
                        while(!document.querySelector('#detail .quick-tags')){
                            if(performance.now()-start>5000)throw Error('detail timeout');
                            await new Promise(requestAnimationFrame);
                        }
                        return performance.now()-start;
                    }""")
                    assert len(details)==2,details
                    assert details[-1]==int(page.locator(".card").nth(9).get_attribute("data-id"))
                    print("10 rapid selections, final detail ms",round(elapsed))
                    page.unroute(server.origin+"/detail",record_detail)
                    if os.getenv("ACTIVITY_SCREENSHOT"):
                        for message in (
                            "正在读取图片并核验缓存 · 本批第 9–16 张，共 32 张 · 首张 item8.png",
                            "正在用本地模型分类并生成标签 · 本批 8 张 · 首张 item8.png",
                            "第一轮已检查 16/32 张 · 2.7 张/秒 · 本轮预计还需 6 秒 · GPU · NVIDIA GeForce RTX 3070",
                            "正在读取图片并核验缓存 · 本批第 17–24 张，共 32 张 · 首张 item16.png",
                            "正在用本地模型分类并生成标签 · 本批 8 张 · 首张 item16.png",
                        ):
                            jobs.progress(message)
                        expect(page.locator("#job")).to_have_text(message)
                        page.wait_for_function(bottom,timeout=3000)
                        page.screenshot(path=str(ROOT/"docs"/"任务日志示例.png"))
                        jobs.progress("第一轮已检查 21 张")
                    with page.context.expect_page() as new:
                        page.click("#workspace")
                    task=new.value
                    expect(task.locator("#layout")).to_be_hidden()
                    expect(task.locator("#job")).to_contain_text("21 张")
                    expect(task.locator("header strong")).to_have_text("LocalPhotoOrganizer", use_inner_text=True)
                    task.reload()
                    expect(task.locator("#layout")).to_be_hidden()
                    task.click("#pause")
                    assert jobs.pause.wait(5)
                    db.rollback()
                jobs.activity.publish("AI 已暂停",False)
                expect(page.locator("#job")).to_have_text("AI 已暂停",timeout=12000)
                expect(page.locator("#elapsed")).to_be_hidden()
                expect(page.locator("#ai")).to_be_enabled()
                expect(task.locator("#logLines")).to_contain_text("AI 已暂停")
                # The selection toolbar must leave room to operate the gallery above it.
                page.set_viewport_size(dict(width=568, height=320))
                expect(page.locator("#logLines")).to_be_visible()
                page.click('[aria-controls="gallery"]')
                page.click("#select")
                expect(page.locator("#bulk")).to_be_visible()
                page.select_option("#operation","add")
                expect(page.locator("#value")).to_be_visible()
                page.locator("#gallery").evaluate("node=>node.scrollTop=0")
                page.click("#search", timeout=3000)
                expect(page.locator("#search")).to_be_focused()
                page.click("#singleStart", trial=True, timeout=3000)
                page.click("#clear", timeout=3000)
                expect(page.locator("#bulk")).to_be_hidden()
                assert not errors,errors
                print("Concurrent gallery + task tab OK")
            finally:
                browser.close()
                server.shutdown()


if __name__=="__main__":
    check()
