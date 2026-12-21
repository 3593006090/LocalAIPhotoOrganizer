"""Immersive decisions, buffered writes and corrections in a synthetic library."""
from statistics import median

from playwright.sync_api import expect

from browser_single import check
from organizer import storage
from organizer.web import review


def run(page, server, folder, src, target):
    errors=[]
    page.on("pageerror",lambda e:errors.append(str(e)))
    page.set_default_timeout(7000)
    page.goto(server.origin+"/#"+server.token)
    page.select_option("#order","date")
    expect(page.locator("#grid .directory")).to_have_count(0)
    page.click("#immersiveStart")
    dialog=page.locator("#single")
    count=page.locator("#singleCount")
    pending=page.locator("#singlePending")
    size=page.locator("#singleBatch")
    tags=page.locator("#singleEditor")
    press=page.keyboard.press
    expect(count).to_have_text("1 / 24")
    expect(size).to_have_value("20")
    expect(tags).to_contain_text("人物")
    expect(tags).to_contain_text("风景")
    expect(page.locator("#singleTrash")).to_be_hidden()
    for width,height in ((360,760),(960,540),(1280,800)):
        page.set_viewport_size(dict(width=width,height=height))
        assert dialog.evaluate("d=>d.scrollWidth<=d.clientWidth&&d.scrollHeight<=d.clientHeight"),width
    press("q")
    expect(count).to_have_text("1 / 24")
    expect(tags).to_contain_text("改选一个")
    press("Escape")
    expect(dialog).to_be_visible()
    expect(pending).to_contain_text("0 / 20")
    press("q")
    press("2")
    expect(count).to_have_text("2 / 24")
    press("q")
    press("n")
    new=page.locator("#immersiveLabel")
    expect(new).to_be_focused()
    new.fill("坏/名称")
    press("Enter")
    expect(tags).to_contain_text("有效的名称")
    new.fill("手绘")
    press("Enter")
    expect(count).to_have_text("3 / 24")
    press("q")
    page.locator(".immersive-options button").filter(has_text="手绘").click()
    expect(count).to_have_text("4 / 24")
    press("ArrowLeft")
    expect(tags).to_contain_text("手绘")
    press("ArrowRight")
    expect(count).to_have_text("4 / 24")
    press("Delete")
    expect(pending).to_contain_text("3 / 20")
    held=[]
    page.route("**/board",lambda route:held.append(route),times=1)
    page.evaluate("""()=>{
      window.times=[];
      let start;
      document.addEventListener('keydown',e=>{if(e.key===' ')start=performance.now()},true);
      new MutationObserver(()=>{if(start){times.push(performance.now()-start);start=null}})
        .observe(document.getElementById('singlePicture'),{childList:true});
    }""")
    for i in range(4,21):
        press("Space")
        expect(count).to_have_text(f"{i+1} / 24")
        if i==19:
            assert not held
            with storage.reader(folder) as db:
                assert not db.execute("SELECT count(*) FROM decisions WHERE state='confirmed'").fetchone()[0]
    assert len(held)==1 and len(held[0].request.post_data_json["entries"])==20
    page.keyboard.down("Space")
    page.keyboard.down("Space")
    page.keyboard.up("Space")
    expect(count).to_have_text("22 / 24")
    timings=page.evaluate("times")
    print("Space to preview ms median",round(median(timings),1),"max",round(max(timings),1))
    held[0].continue_()
    expect(pending).to_have_text("待保存 1 / 20 张")
    with storage.reader(folder) as db:
        review.views(db)
        assert db.execute("SELECT count(*) FROM decisions WHERE state='confirmed'").fetchone()[0]==20
        for i,name in [(23,"风景"),(22,"手绘"),(21,"手绘")]:
            v=db.execute("SELECT version FROM files WHERE name=?",(f"{i:02}.jpg",)).fetchone()[0]
            assert review.snapshot(db,v)["tags"]==[name]
            assert db.execute("SELECT destination FROM decisions WHERE version=?",(v,)).fetchone()[0]==name
    page.route("**/board",lambda r:r.fulfill(status=400,json={"error":"写入失败"}),times=1)
    press("Control+s")
    expect(pending).to_contain_text("写入失败")
    expect(pending).to_contain_text("1 / 20")
    page.click("#singleSave")
    expect(pending).to_have_text("待保存 0 / 20 张")
    size.fill("50")
    size.press("Enter")
    expect(pending).to_contain_text("0 / 50")
    press("e")
    expect(count).to_have_text("23 / 24")
    expect(page.locator("#singleYes")).to_be_disabled()
    press("q")
    new.fill("手绘")
    press("Enter")
    expect(count).to_have_text("24 / 24")
    press("Escape")
    expect(dialog).to_have_count(0)
    with storage.reader(folder) as db:
        assert db.execute("SELECT count(*) FROM decisions WHERE state='confirmed'").fetchone()[0]==23
    page.reload()
    page.click("#immersiveStart")
    expect(count).to_have_text("1 / 1")
    expect(size).to_have_value("50")
    press("Space")
    expect(pending).to_contain_text("1 / 50")
    press("Escape")
    expect(dialog).to_have_count(0)
    assert len(list(src.glob("*.jpg")))==24 and not list(target.iterdir())
    assert not errors,errors
    print("Edge immersive review OK")


if __name__=="__main__":
    check(run)
