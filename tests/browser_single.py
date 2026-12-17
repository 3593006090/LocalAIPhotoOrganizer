"""Keyboard review, failed writes, cross-page navigation and reversible trash."""
import json
from pathlib import Path
from statistics import median
from unittest.mock import patch
import tempfile
import threading

from PIL import Image
from playwright.sync_api import sync_playwright,expect

from organizer import scan,storage,schemes
from organizer.ai import repository
from organizer.web import review
from organizer.web.server import Server


def run(page,server,folder,src,target):
    errors=[]
    page.on("pageerror",lambda e:errors.append(str(e)))
    page.set_default_timeout(7000)
    page.goto(server.origin+"/#"+server.token)
    page.select_option("#order","date")
    expect(page.locator("#grid .directory")).to_have_count(0)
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
    tags=page.locator("#singleEditor")
    count=page.locator("#singleCount")
    pending=page.locator("#singlePending")
    size=page.locator("#singleBatch")
    expect(tags).to_contain_text("双标签")
    expect(tags).to_contain_text("人物")
    expect(tags).to_contain_text("风景")
    expect(size).to_have_value("10")
    def saved():
        with storage.reader(folder) as db:
            return db.execute("SELECT count(*) FROM reviews WHERE action in ('accept','deny')").fetchone()[0]
    tags.locator("button").filter(has_text="风景").click()
    page.keyboard.press("q")
    expect(name).to_have_text(names[9])
    page.keyboard.press("e")
    expect(count).to_have_text("11 / 24")
    page.keyboard.press("ArrowLeft")
    expect(tags).to_contain_text("已确认")
    page.keyboard.press("ArrowLeft")
    expect(tags).to_contain_text("已否认")
    expect(status).to_contain_text("待确认")
    expect(pending).to_contain_text("2 / 10")
    assert saved()==0
    auto.uncheck()
    expect(note).to_contain_text("已关闭")
    page.keyboard.press("p")
    expect(tags).to_contain_text("已确认")
    expect(name).to_have_text(names[8])
    expect(pending).to_contain_text("2 / 10")
    page.keyboard.press("Escape")
    expect(page.locator("#single")).to_have_count(0)
    assert saved()==2
    with storage.reader(folder) as db:
        review.views(db)
        v=db.execute("SELECT version FROM files WHERE name=?",(names[8],)).fetchone()[0]
        assert review.snapshot(db,v)==dict(category="01",status="pending",tags=["人物"])
        assert db.execute("select destination from decisions where version=?",(v,)).fetchone()[0]=="人物"
    # V2 locks accepted results until an explicit re-review.
    page.locator("#statuses button").filter(has_text="已确认").click()
    expect(cards).to_have_count(2)
    page.click("#select")
    page.select_option("#operation","reopen")
    page.once("dialog",lambda d:d.accept())
    page.click("#apply")
    expect(cards).to_have_count(0)
    page.reload()
    page.select_option("#order","date")
    page.click("#singleStart")
    expect(page.locator("#singleYes")).to_be_enabled()
    expect(auto).not_to_be_checked()
    auto.check()
    expect(note).to_contain_text("已开启")
    held=[]
    page.route("**/board",lambda r:held.append(r),times=1)
    page.evaluate("""()=>{
      window.latencies=[];
      let start;
      document.addEventListener('keydown',e=>{if(e.key==='p')start=performance.now()},true);
      new MutationObserver(()=>{if(start){latencies.push(performance.now()-start);start=null}})
        .observe(document.getElementById('singlePicture'),{childList:true});
    }""")
    for i in range(1,11):
        if i in (9,10):
            page.click("#singleAll")
        page.keyboard.press("p")
        expect(count).to_have_text(f"{i+1} / 24")
        if i==9:
            assert not held and saved()==2
    assert len(held)==1 and len(held[0].request.post_data_json["entries"])==10
    timings=page.evaluate("latencies")
    assert len(timings)==10
    print("P to decoded preview ms median",round(median(timings),1),"max",round(max(timings),1),flush=True)
    page.keyboard.down("q")
    page.keyboard.down("q")
    page.keyboard.up("q")
    expect(count).to_have_text("12 / 24")
    held[0].continue_()
    expect(pending).to_have_text("待保存 1 / 10 张")
    assert saved()==12
    size.fill("2")
    size.press("Tab")
    expect(note).to_contain_text("每 2 张保存")
    page.route("**/board",lambda r:r.fulfill(status=400,json={"error":"模拟保存失败"}),times=1)
    page.keyboard.press("e")
    expect(pending).to_contain_text("模拟保存失败")
    assert saved()==12
    page.click("#singleSave")
    expect(pending).to_have_text("待保存 0 / 2 张")
    assert saved()==14
    current=name.inner_text()
    path=src/current
    moved=target/"待删除"/current
    content=path.read_bytes()
    page.keyboard.press("Delete")
    expect(pending).to_have_text("待保存 1 / 2 张")
    assert path.exists() and not moved.exists()
    page.click("#singleSave")
    page.get_by_text("取消移动",exact=True).click()
    expect(pending).to_have_text("待保存 0 / 2 张")
    assert path.exists() and not moved.exists()
    page.keyboard.press("ArrowLeft")
    expect(name).to_have_text(current)
    page.keyboard.press("Delete")
    expect(count).to_have_text("14 / 24")
    page.keyboard.press("p")
    page.get_by_text("确认移动",exact=True).click()
    expect(pending).to_have_text("待保存 0 / 2 张")
    assert moved.read_bytes()==content and not path.exists()
    expect(name).not_to_have_text(current)
    with storage.database(folder) as db:
        review.views(db)
        rev=db.execute("SELECT revision FROM review_settings").fetchone()[0]
        version=db.execute("SELECT version FROM files WHERE name=?",(name.inner_text(),)).fetchone()[0]
        review.apply(db,folder,dict(revision=rev,action="class",ids=[version],category="04"))
    page.keyboard.press("q")
    page.click("#singleClose")
    expect(pending).to_contain_text("图库已更新")
    page.once("dialog",lambda d:d.accept())
    page.click("#singleDiscard")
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
    expect(size).to_have_value("2")
    expect(tags).to_contain_text("待确认")
    page.keyboard.press("q")
    expect(note).to_contain_text("最后一张")
    expect(name).to_have_text("00.jpg")
    expect(page.locator("#singleNext")).to_be_disabled()
    page.keyboard.press("Escape")
    expect(page.locator("#single")).to_have_count(0)
    expect(cards).to_contain_text("人物 · 待确认")
    page.click("#singleStart")
    expect(page.locator("#singleTrash")).to_be_enabled()
    with patch("organizer.organize.executor.execute_one",side_effect=PermissionError("test busy")):
        page.keyboard.press("Delete")
        page.click("#singleSave")
        page.get_by_text("确认移动",exact=True).click()
        expect(pending).to_contain_text("成功 0 项")
    expect(name).to_have_text("00.jpg")
    expect(count).to_have_text("1 / 1")
    assert (src/"00.jpg").exists()
    page.once("dialog",lambda d:d.accept())
    page.click("#singleClose")
    expect(page.locator("#single")).to_have_count(0)
    page.fill("#search","01.jpg")
    expect(cards).to_contain_text("01.jpg")
    page.click("#singleStart")
    expect(name).to_have_text("01.jpg")
    expect(tags).to_contain_text("暂无 AI 标签")
    page.locator("#singleEditor .addLabel").fill("人物")
    page.locator("#singleEditor .addLabel").press("Enter")
    chips=page.locator("#singleEditor .chip")
    expect(chips).to_have_count(1)
    custom=page.locator("#singleEditor .addLabel")
    custom.click()
    page.keyboard.type("pqe")
    page.keyboard.press("Home")
    page.keyboard.press("Delete")
    expect(custom).to_have_value("qe")
    expect(status).not_to_contain_text("待移动")
    custom.press("Enter")
    expect(chips).to_have_count(2)
    expect(pending).to_have_text("待保存 0 / 2 张")
    chips.last.click()
    expect(chips).to_have_count(1)
    expect(page.locator("#existingLabels option[value=qe]")).to_have_count(0)
    custom.fill("  旅行  ")
    page.get_by_text("添加归档标签",exact=True).last.click()
    expect(chips).to_have_count(2)
    custom.fill("旅行")
    custom.press("Enter")
    expect(chips).to_have_count(2)
    auto.uncheck()
    expect(note).to_contain_text("已关闭")
    page.keyboard.press("e")
    expect(pending).to_have_text("待保存 1 / 2 张")
    page.click("#singleSave")
    expect(pending).to_have_text("待保存 0 / 2 张")
    expect(page.locator("#singleEditor")).to_contain_text("旅行")
    page.keyboard.press("Escape")
    expect(page.locator("#single")).to_have_count(0)
    with storage.reader(folder) as db:
        review.views(db)
        v=db.execute("SELECT version FROM files WHERE name='01.jpg'").fetchone()[0]
        snap=review.snapshot(db,v)
        assert set(snap["tags"])=={"人物","旅行"} and snap["category"]=="01" and snap["status"]=="pending"
        assert "qe" not in review.catalog(db).values()
    page.fill("#search","pq")
    page.keyboard.press("Delete")
    expect(page.locator("#single")).to_have_count(0)
    assert not errors,errors
    print("Edge single review OK")


def check_manual_tenth(page,server,folder,src,target):
    page.goto(server.origin+"/#"+server.token)
    page.select_option("#order","date")
    expect(page.locator("#grid .directory")).to_have_count(0)
    page.click("#singleStart")
    count=page.locator("#singleCount")
    pending=page.locator("#singlePending")
    note=page.locator("#singleMessage")
    expect(count).to_have_text("1 / 24")
    for i in range(2,11):
        page.keyboard.press("e")
        expect(count).to_have_text(f"{i} / 24")
    expect(pending).to_contain_text("9 / 10")
    name=page.locator("#singleName").inner_text()
    page.keyboard.press("e")
    expect(pending).to_contain_text("9 / 10")
    expect(note).to_contain_text("确认唯一目标")
    page.locator("#singleEditor .addLabel").fill("人物")
    page.locator("#singleEditor .addLabel").press("Enter")
    expect(count).to_have_text("10 / 24")
    expect(pending).to_contain_text("9 / 10")
    page.keyboard.press("e")
    expect(count).to_have_text("11 / 24")
    expect(pending).to_have_text("待保存 0 / 10 张")
    with storage.reader(folder) as db:
        review.views(db)
        version=db.execute("SELECT version FROM files WHERE name=?",(name,)).fetchone()[0]
        assert review.snapshot(db,version)==dict(category="01",status="pending",tags=["人物"])
        assert tuple(db.execute("SELECT count(*),count(distinct batch) FROM reviews WHERE version IS NOT NULL").fetchone())==(10,1)
    page.keyboard.press("ArrowLeft")
    expect(page.locator("#singleEditor")).to_contain_text("已确认")
    page.keyboard.press("e")
    expect(note).to_contain_text("已确认")
    expect(pending).to_have_text("待保存 0 / 10 张")
    page.locator("#singleAuto").uncheck()
    expect(note).to_contain_text("已关闭")
    page.keyboard.press("ArrowRight")
    expect(count).to_have_text("11 / 24")
    expect(page.locator("#singleEditor")).to_contain_text("暂无 AI 标签")
    page.fill("#singleEditor .addLabel","自定义")
    page.locator("#singleEditor .addLabel").press("Enter")
    expect(note).to_contain_text("请按")
    expect(count).to_have_text("11 / 24")
    page.keyboard.press("e")
    expect(note).to_contain_text("已确认")
    expect(pending).to_have_text("待保存 1 / 10 张")
    page.keyboard.press("Escape")
    expect(page.locator("#single")).to_have_count(0)
    print("Manual tenth OK")


def check(scenario=run):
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
                db.execute("INSERT INTO ai_runs VALUES(1,1,'{}','done',NULL,NULL)")
                for version,filename in db.execute("SELECT version,name FROM files"):
                    if (version in (14,15) if scenario==check_manual_tenth else filename=="01.jpg"):
                        continue
                    ev=dict(primary="01",scores={"01":1},tags={"人物":["Y",4],"风景":["Y",2],"Furry":["N",-2]},
                            reasons=["多个主类接近"] if filename=="00.jpg" else [],device=False)
                    repository.save(db,1,version,ev)
            review.views(db)
            with db:
                labels=[dict(name=n,path=n,id=t) for t,n in review.catalog(db).items() if n in ("人物","风景")]
                labels.sort(key=lambda t:t["name"])
                plan=dict(id=1,name="双标签",revision=1,labels=labels)
                db.execute("UPDATE ai_runs SET config=?",(schemes.dump(dict(scheme=plan)),))
                for v, in db.execute("SELECT version FROM files WHERE version IN (SELECT version FROM ai_items)"):
                    schemes.publish(db,1,v,plan,dict(matches=["人物","风景"],extras=[]))
        with Server(folder) as server,sync_playwright() as pw:
            threading.Thread(target=server.serve_forever,daemon=True).start()
            browser=pw.chromium.launch(channel="msedge",headless=True)
            try:
                scenario(browser.new_page(),server,folder,src,target)
            finally:
                browser.close()
                server.shutdown()


if __name__=="__main__":
    check(check_manual_tenth)
    check()
