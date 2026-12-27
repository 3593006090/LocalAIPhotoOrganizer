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
    expect(page.locator("#singleTrash")).to_be_visible()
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
    expect(count).to_have_text("5 / 24")
    press("ArrowLeft")
    expect(page.locator("#singleTrash")).to_contain_text("取消待删除")
    press("Delete")
    expect(page.locator("#singleTrash")).to_contain_text("标记待删除")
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


def direct_delete(page,server,folder,src,target):
    page.set_default_timeout(10000)
    page.goto(server.origin+"/#"+server.token)
    expect(page.locator("#rejectCount")).to_have_text("0")
    cards=page.locator("#grid .card")
    names=[cards.nth(i).locator("p").inner_text() for i in range(2)]
    for i in range(2):
        cards.nth(i).locator("input").check()
    page.once("dialog",lambda d:d.accept())
    page.keyboard.press("Delete")
    expect(page.locator(".reject-grid article")).to_have_count(2)
    page.click("#close")
    expect(page.locator("#rejectCount")).to_have_text("2")
    expect(page.locator("#grid .reject-mark")).to_have_count(2)
    cards.nth(2).locator("input").check()
    page.once("dialog",lambda d:d.accept())
    page.click("#markSelected")
    expect(page.locator(".reject-grid article")).to_have_count(3)
    page.click("#close")
    page.click("#rejectSection")
    page.locator("#body").get_by_text("全选本页",exact=True).click()
    page.get_by_text("永久删除原图",exact=True).click()
    page.once("dialog",lambda d:d.dismiss())
    page.get_by_text("确认执行",exact=True).click()
    assert len(list(src.glob("*.jpg")))==24
    page.once("dialog",lambda d:d.accept("永久删除"))
    page.get_by_text("确认执行",exact=True).click()
    expect(page.locator("#body")).to_contain_text("已永久删除 3 张")
    page.click("#close")
    expect(page.locator("#rejectCount")).to_have_text("0")
    expect(page.locator("#total")).to_contain_text("21 张")
    assert len(list(src.glob("*.jpg")))==21 and not list(target.rglob("*.jpg"))
    page.reload()
    expect(page.locator("#total")).to_contain_text("21 张")
    for name in names:
        page.fill("#search",name)
        page.press("#search","Enter")
        expect(page.locator("#total")).to_contain_text("共 0 张")
    print("Edge marked originals and index OK")


def deletion(page,server,folder,src,target):
    page.goto(server.origin+"/#"+server.token)
    page.click("#immersiveStart")
    expect(page.locator("#singleCount")).to_have_text("1 / 24")
    page.keyboard.press("Delete")
    expect(page.locator("#singleCount")).to_have_text("2 / 24")
    page.keyboard.press("Escape")
    expect(page.locator("#single")).to_have_count(0)
    assert len(list(src.glob("*.jpg")))==24
    page.reload()
    page.click("#rejectList")
    expect(page.locator(".reject-grid img[src]")).to_have_count(1)
    page.locator(".reject-grid input").check()
    page.locator("#body").get_by_text("移至待删除",exact=True).click()
    page.once("dialog",lambda d:d.accept())
    page.get_by_text("确认执行",exact=True).click()
    expect(page.locator(".reject-grid img[src]")).to_have_count(1)
    assert len(list(src.glob("*.jpg")))==23
    page.locator(".reject-grid input").check()
    page.get_by_text("预览永久删除",exact=True).click()
    page.once("dialog",lambda d:d.dismiss())
    page.get_by_text("确认执行",exact=True).click()
    assert len(list(target.rglob("*.jpg")))==1
    page.once("dialog",lambda d:d.accept("永久删除"))
    page.get_by_text("确认执行",exact=True).click()
    expect(page.locator("#body")).to_contain_text("已永久删除 1 张")
    assert len(list(src.glob("*.jpg")))==23 and not list(target.rglob("*.jpg"))
    print("Edge delete queue OK")


def check_widths(page,selector):
    original=page.viewport_size
    for w in (360,960,1280,2552):
        page.set_viewport_size(dict(width=w,height=800))
        assert page.locator(selector).evaluate("n=>n.scrollWidth<=n.clientWidth+1"), (selector,w)
    page.set_viewport_size(original)


def filters(page,server,folder,src,target):
    page.goto(server.origin+"/#"+server.token)
    cards=page.locator("#grid .card")
    a,b=[cards.nth(i).bounding_box() for i in range(2)]
    page.mouse.move(a["x"]+50,a["y"]+55)
    page.mouse.down()
    page.mouse.move(b["x"]+50,b["y"]+55,steps=12)
    page.mouse.up()
    expect(page.locator("#grid .card.picked")).to_have_count(2)
    page.click("#clear")
    check_widths(page,"#gallery")
    page.click("#resolution")
    check_widths(page,"#modal")
    page.get_by_label("像素数").fill("2000")
    page.get_by_text("应用筛选",exact=True).click()
    expect(page.locator("#queryInfo")).to_contain_text("2000")
    page.click("#filteredBatch")
    expect(page.locator("#body")).to_contain_text("全部 24 张")
    page.once("dialog",lambda d:d.accept())
    page.locator("#body").get_by_text("标记待删除",exact=True).click()
    expect(page.locator(".reject-grid article")).to_have_count(24)
    check_widths(page,"#modal")
    page.get_by_text("全选本页",exact=True).last.click()
    page.get_by_text("取消标记",exact=True).click()
    expect(page.locator("#body")).to_contain_text("暂无标记")
    page.click("#close")
    page.click("#filteredBatch")
    page.once("dialog",lambda d:d.accept())
    page.locator("#body").get_by_text("批量确认",exact=True).click()
    expect(page.locator("#progressText")).to_contain_text("23 / 24")
    assert len(list(src.glob("*.jpg")))==24
    print("Edge resolution and cross-page review OK")


if __name__=="__main__":
    check(direct_delete)
    check(filters)
    check(deletion)
    check(run)
