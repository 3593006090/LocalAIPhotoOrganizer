"""Keyboard review, failed writes, cross-page navigation and reversible trash."""
import json
from pathlib import Path
from statistics import median
import tempfile
import threading

from PIL import Image
from playwright.sync_api import sync_playwright,expect

from organizer import scan,storage
from organizer.web import review
from organizer.web.server import Server


def run(page,server,folder,src,target):
    errors=[]
    page.on("pageerror",lambda e:errors.append(str(e)))
    page.set_default_timeout(7000)
    page.goto(server.origin+"/#"+server.token)
    page.select_option("#pageSize","10")
    page.locator("#statuses button").filter(has_text="待确认").click()
    cards=page.locator(".card")
    expect(cards).to_have_count(10)
    names=cards.locator("p").all_text_contents()
    cards.nth(8).click()
    page.click("#singleStart")
    name=page.locator("#singleName")
    status=page.locator("#singleStatus")
    note=page.locator("#singleMessage")
    auto=page.locator("#singleAuto")
    expect(name).to_have_text(names[8])
    expect(auto).to_be_checked()
    assert page.locator("#singlePicture img").evaluate("img=>img.naturalWidth")==1440
    for width,height in ((390,760),(960,540),(1180,720)):
        page.set_viewport_size(dict(width=width,height=height))
        assert page.locator("#single").evaluate(
            "d=>d.scrollWidth<=d.clientWidth&&d.scrollHeight<=d.clientHeight")
    assert page.locator("#singleTrash").bounding_box()["x"]>800
    page.keyboard.press("q")
    expect(name).to_have_text(names[9])
    page.keyboard.press("p")
    expect(page.locator("#singleCount")).to_have_text("11 / 24")
    page.keyboard.press("ArrowLeft")
    expect(status).to_have_text("已确认")
    page.keyboard.press("ArrowLeft")
    expect(status).to_contain_text("已否认")
    auto.uncheck()
    expect(note).to_contain_text("已关闭")
    page.select_option("#singleClass","03")
    page.keyboard.press("p")
    expect(status).to_have_text("已确认")
    expect(name).to_have_text(names[8])
    page.keyboard.press("Escape")
    expect(page.locator("#single")).to_have_count(0)
    expect(page.locator("#total")).to_have_text("共 22 张")
    page.reload()
    page.click("#singleStart")
    expect(page.locator("#singleYes")).to_be_enabled()
    expect(auto).not_to_be_checked()
    auto.check()
    expect(note).to_contain_text("已开启")
    first=name.inner_text()
    page.route("**/edit",lambda r:r.fulfill(status=400,json={"error":"模拟保存失败"}),times=1)
    page.keyboard.press("p")
    expect(note).to_have_text("模拟保存失败")
    expect(name).to_have_text(first)
    held=[]
    page.route("**/edit",lambda r:held.append(r),times=1)
    with page.expect_request("**/edit"):
        page.keyboard.down("q")
    page.keyboard.down("q")
    page.keyboard.press("p")
    page.keyboard.up("q")
    page.keyboard.press("Escape")
    expect(name).to_have_text(first)
    held[0].continue_()
    expect(page.locator("#singleCount")).to_have_text("2 / 24")
    with storage.reader(folder) as db:
        assert db.execute("SELECT count(*) FROM reviews").fetchone()[0]==4
    # Measure within the browser, from real keydown to replacement of the decoded picture.
    page.evaluate("""()=>{
      window.latencies=[];
      let start;
      document.addEventListener('keydown',e=>{if(e.key==='p')start=performance.now()},true);
      new MutationObserver(()=>{if(start){latencies.push(performance.now()-start);start=null}})
        .observe(document.getElementById('singlePicture'),{childList:true});
    }""")
    for i in range(3,13):
        page.keyboard.press("p")
        expect(page.locator("#singleCount")).to_have_text(f"{i} / 24")
    timings=page.evaluate("latencies")
    assert len(timings)==10
    print("P to decoded preview ms median",round(median(timings),1),"max",round(max(timings),1),flush=True)
    current=name.inner_text()
    path=src/current
    moved=target/"待删除"/current
    content=path.read_bytes()
    page.once("dialog",lambda dialog:dialog.dismiss())
    page.keyboard.press("Delete")
    expect(note).to_have_text("已取消移动")
    assert path.exists() and not moved.exists()
    page.once("dialog",lambda dialog:dialog.accept())
    page.keyboard.press("Delete")
    expect(note).to_contain_text("可在文件整理记录中撤销")
    assert moved.read_bytes()==content and not path.exists()
    expect(name).not_to_have_text(current)
    # An external review must never be overwritten by this session.
    with storage.database(folder) as db:
        review.views(db)
        rev=db.execute("SELECT revision FROM review_settings").fetchone()[0]
        version=db.execute("SELECT version FROM files WHERE name=?",(name.inner_text(),)).fetchone()[0]
        review.apply(db,folder,dict(revision=rev,action="class",ids=[version],category="04"))
    page.keyboard.press("q")
    expect(note).to_contain_text("内容已更新")
    page.click("#singleClose")
    expect(page.locator("#total")).to_have_text("共 23 张")
    page.click("#organize")
    page.locator("dialog summary").filter(has_text=current).first.click()
    page.get_by_text("撤销",exact=True).click()
    page.once("dialog",lambda dialog:dialog.accept())
    page.get_by_text("确认执行",exact=True).click()
    expect(page.locator("#body > pre").first).to_contain_text("成功 1 项")
    assert path.read_bytes()==content and not moved.exists()
    page.click("#close")
    page.fill("#search","00.jpg")
    expect(cards).to_have_count(1)
    page.click("#singleStart")
    expect(name).to_have_text("00.jpg")
    expect(auto).to_be_checked()
    page.keyboard.press("p")
    expect(note).to_contain_text("请先选择主分类")
    page.keyboard.press("q")
    expect(note).to_contain_text("最后一张")
    expect(name).to_have_text("00.jpg")
    expect(page.locator("#singleNext")).to_be_disabled()
    page.keyboard.press("Escape")
    expect(cards).to_contain_text("已否认")
    page.fill("#search","pq")
    page.keyboard.press("Delete")
    expect(page.locator("#single")).to_have_count(0)
    assert not errors,errors
    print("Edge single review OK")


def check():
    with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]) as tmp:
        base=Path(tmp)
        folder,src,target=base/"state",base/"images",base/"target"
        src.mkdir()
        target.mkdir()
        for i in range(24):
            Image.new("RGB",(1920,1080),(i*10,105,180)).save(src/f"{i:02}.jpg")
        with storage.database(folder) as db:
            review.upgrade(db,folder)
            plan=scan.plan([src],[],target,folder)
            scan.run(db,plan,progress=lambda _:None)
            with db:
                db.execute("UPDATE review_settings SET config=?",(json.dumps(plan),))
                db.execute("INSERT INTO review_state(version,category) SELECT version,'01' FROM files WHERE name!='00.jpg'")
        with Server(folder) as server,sync_playwright() as pw:
            threading.Thread(target=server.serve_forever,daemon=True).start()
            browser=pw.chromium.launch(channel="msedge",headless=True)
            try:
                run(browser.new_page(),server,folder,src,target)
            finally:
                browser.close()
                server.shutdown()


if __name__=="__main__":
    check()
