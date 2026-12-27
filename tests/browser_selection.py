"""Regression checks for delayed navigation and version reuse after a restore."""
import json
import tempfile
import threading
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from playwright.sync_api import sync_playwright, expect

from organizer import scan, storage
from organizer.organize import snapshots
from organizer.web import review
from organizer.web.server import Server
from test_oc import ROOT, seed
from test_ai import fake


def check_page(page,server):
    held=[]
    page.route(server.origin+"/list",lambda route:held.append(route))
    page.locator(".card input").first.check()
    expect(page.locator("#bulk")).to_be_visible()
    with page.expect_request(server.origin+"/list"):
        page.click("#next")
    try:
        expect(page.locator(".card input").first).to_be_disabled()
        expect(page.locator("#select")).to_be_disabled()
        expect(page.locator("#organize")).to_be_disabled()
        expect(page.locator("#bulk")).to_be_hidden()
    finally:
        held[0].continue_()
    expect(page.locator(".card")).to_have_count(11)
    expect(page.locator("#bulk")).to_be_hidden()
    expect(page.locator(".card input:checked")).to_have_count(0)
    expect(page.locator("#number")).to_have_text("已选 0 张")
    expect(page.locator(".card input").first).to_be_enabled()
    dialogs=[]
    def dismiss(dialog):
        dialogs.append(dialog.message)
        dialog.dismiss()
    page.once("dialog",dismiss)
    page.locator(".card input").first.check()
    page.select_option("#operation","exclude")
    page.click("#apply")
    assert len(dialogs)==1 and page.locator(".card p").first.inner_text() in dialogs[0]


def check_failed_page(page,server):
    page.click("#select")
    page.route(server.origin+"/list",lambda route:route.fulfill(
        status=400,json={"error":"模拟加载失败"}),times=1)
    page.select_option("#pageSize","10")
    expect(page.locator("#notice")).to_contain_text("模拟加载失败")
    expect(page.locator("#bulk")).to_be_hidden()
    expect(page.locator(".card")).to_have_count(0,timeout=2000)
    expect(page.locator("#select")).to_be_disabled()
    expect(page.locator("#detail img")).to_have_count(0)
    page.click("#reloadGallery")
    expect(page.locator(".card")).to_have_count(10)
    expect(page.locator("#select")).to_be_enabled()
    page.select_option("#pageSize","20")
    expect(page.locator(".card")).to_have_count(20)


def check_trash(page,src,target):
    for size,count in [(10,10),(40,31),(100,31),(20,20)]:
        page.click("#select")
        page.select_option("#pageSize",str(size))
        expect(page.locator(".card")).to_have_count(count)
        expect(page.locator("#bulk")).to_be_hidden()
        expect(page.locator("#select")).to_be_enabled()
    page.fill("#search","extra.png")
    expect(page.locator(".card")).to_have_count(1)
    page.click("#select")
    page.click("#trash")
    moved=target/"待删除"/"extra.png"
    original=src/"extra.png"
    payload=original.read_bytes()
    expect(page.locator("#body")).to_contain_text(str(moved))
    page.once("dialog",lambda dialog:dialog.dismiss())
    page.get_by_text("确认执行",exact=True).click()
    assert original.exists() and not moved.exists()
    def confirm():
        page.once("dialog",lambda dialog:dialog.accept())
        page.get_by_text("确认执行",exact=True).click()
        expect(page.locator("#body > pre").first).to_contain_text("成功 1 项")
    confirm()
    assert moved.read_bytes()==payload and not original.exists()
    expect(page.locator(".card")).to_have_count(0)
    page.locator("dialog summary").filter(has_text="移至待删除").first.click()
    page.get_by_text("撤销",exact=True).click()
    confirm()
    assert original.read_bytes()==payload and not moved.exists()
    page.click("#close")
    expect(page.locator(".card")).to_have_count(20)


def pixel(page):
    card=page.locator(".card img").first
    expect(card).to_have_attribute("alt","图片预览")
    return card.evaluate("""async im=>{
        await im.decode();
        const ctx=document.createElement('canvas').getContext('2d');
        ctx.drawImage(im,0,0);
        return [...ctx.getImageData(1,1,1,1).data];
    }""")


def check_prompt_guide(page):
    guide=page.locator(".prompt-guide")
    summary=guide.locator("summary")
    expect(summary).to_have_text("提示词示例")
    expect(guide.locator(".prompt-topics")).to_be_hidden()
    page.fill("#hint0","保留我的说明")
    page.fill("#exclude0","保留我的排除条件")
    size=page.viewport_size
    # Never touch the user's system clipboard.
    page.evaluate("""() => Object.defineProperty(navigator,'clipboard',{
        configurable:true,value:{writeText:async text=>{window.copied=text}}
    })""")
    try:
        summary.click()
        topics=guide.locator(".prompt-topics button")
        expect(topics).to_have_count(5)
        for i,word in enumerate(["配色色块","拟人化","站姿","环境背景","贴纸"]):
            topics.nth(i).click()
            expect(topics.nth(i)).to_have_attribute("aria-pressed","true")
            fields=guide.locator(".prompt-field")
            expect(fields.first).to_contain_text(word)
            for j,title in enumerate(["识别说明","排除条件"]):
                text=fields.nth(j).locator("p").inner_text()
                assert 0<len(text)<=240
                fields.nth(j).get_by_text("复制"+title,exact=True).click()
                expect(guide.get_by_role("status")).to_have_text("已复制"+title)
                assert page.evaluate("window.copied")==text
        page.set_viewport_size({"width":360,"height":760})
        assert guide.evaluate("node=>node.scrollWidth<=node.clientWidth")
        page.evaluate("()=>{navigator.clipboard.writeText=async()=>{throw Error('denied')}}")
        guide.get_by_text("复制识别说明",exact=True).click()
        expect(guide.get_by_role("status")).to_contain_text("手动选中")
        summary.click()
        expect(guide.locator(".prompt-topics")).to_be_hidden()
        expect(page.locator("#hint0")).to_have_value("保留我的说明")
        expect(page.locator("#exclude0")).to_have_value("保留我的排除条件")
    finally:
        page.evaluate("()=>{delete navigator.clipboard;delete window.copied}")
        page.set_viewport_size(size)
        page.fill("#hint0","")
        page.fill("#exclude0","")


def check_cancelled_task(page,folder,config):
    with storage.database(folder) as db:
        task=scan.run(db,config,limit=3,progress=lambda _:None)["task"]
        storage.cancel(db,task)
    requests=[]
    def record(request):
        if request.url.endswith(("/schemes/save","/ai/start","/ai/preview")):
            requests.append(request.url.rsplit("/",1)[1])
    page.on("request",record)
    model=fake()
    model.predict_tags.return_value=set()
    with patch("organizer.ai.models.Models",return_value=model) as create:
        page.click("#plans")
        expect(page.locator("#heading")).to_have_text("分类方案")
        expect(page.locator("#tagProfile,#forceTags,.ai-index")).to_have_count(0)
        expect(page.locator("#body")).not_to_contain_text("预览打标签")
        expect(page.locator("#body")).not_to_contain_text("导入旧确认")
        expect(page.locator("#tagModel")).to_have_count(0)
        picker=page.locator("#schemePick")
        for key,count in (("phone",9),("original",15),("art",7),("records",7),("travel",8),("daily",15)):
            if key!="phone":
                page.once("dialog",lambda d:d.accept())
            picker.select_option(key)
            expect(page.locator("#tagChoices .candidate")).to_have_count(count)
            if key=="original":
                expect(page.locator("#label0")).to_have_value("兽人插画")
                expect(page.locator("#label14")).to_have_value("卫衣")
                expect(page.locator("#exclude14")).to_have_value("手绘或数字绘画作品")
            expect(page.get_by_text("删除方案",exact=True)).to_be_disabled()
        page.once("dialog",lambda d:d.dismiss())
        picker.select_option("art")
        expect(picker).to_have_value("daily")
        expect(page.locator("#tagChoices .candidate")).to_have_count(15)
        expect(page.locator("#label0")).to_have_value("票据凭证")
        expect(page.locator("#exclude4")).to_have_value("插画、真实动物、普通玩偶")
        page.once("dialog",lambda dialog:dialog.accept())
        page.select_option("#schemePick","1")
        expect(page.locator("#tagChoices .candidate")).to_have_count(5)
        page.get_by_text("复制",exact=True).click()
        page.fill("#schemeName","单标签")
        page.get_by_text("清空",exact=True).click()
        expect(page.locator("#body")).to_contain_text("请至少勾选一个标签")
        page.fill("#newTagName","食物")
        page.get_by_text("新建并勾选",exact=True).click()
        expect(page.locator("#tagChoices .candidate")).to_have_count(1)
        expect(page.locator("#label0")).to_have_value("食物")
        check_prompt_guide(page)
        page.fill("#hint0","餐盘中的披萨")
        expect(page.get_by_text("前往 AI 识别",exact=True)).to_be_hidden()
        save=page.locator(".scheme-actions .primary")
        notice=page.locator("#modalNotice")
        held=[]
        page.route("**/schemes/save",lambda route:held.append(route),times=1)
        with page.expect_request("**/schemes/save"):
            save.click()
        expect(notice).to_contain_text("正在保存方案")
        expect(notice).to_be_in_viewport()
        expect(save).to_be_disabled()
        page.keyboard.press("Escape")
        expect(page.locator("#modal")).to_be_visible()
        save.evaluate("b=>b.click()")
        expect(notice).to_contain_text("已等待")
        assert requests==["save"]
        held[0].fulfill(status=400,json={"error":"模拟保存失败"})
        expect(notice).to_contain_text("模拟保存失败")
        expect(notice).to_have_attribute("data-kind","error")
        expect(save).to_be_enabled()
        expect(page.locator("#schemeName")).to_have_value("单标签")
        expect(page.locator("#hint0")).to_have_value("餐盘中的披萨")
        requests.clear()
        save.click()
        expect(notice).to_have_text("方案已保存")
        expect(notice).to_have_attribute("data-kind","success")
        expect(page.locator("#schemePick")).to_have_value("2")
        expect(page.locator("#heading")).to_have_text("分类方案")
        assert requests==["save"]
        page.get_by_text("前往 AI 识别",exact=True).click()
        expect(page.locator("#heading")).to_have_text("AI 识别")
        expect(page.locator("#aiScheme")).to_have_value("2")
        expect(page.locator("#schemeName,#tagChoices")).to_have_count(0)
        expect(page.locator("#body")).not_to_contain_text("保存方案")
        expect(page.locator("#tagModel")).to_have_value("siglip")
        for key,example in [("qwen4","多个无关角色"),("siglip","单幅场景"),("qwen","仅有单幅")]:
            page.select_option("#tagModel",key)
            expect(page.locator("#body")).to_contain_text(example)
            expect(page.locator(".scheme-summary")).to_contain_text("餐盘中的披萨")
        page.select_option("#aiScheme","1")
        expect(page.locator(".scheme-summary")).to_contain_text("5 个候选标签")
        page.select_option("#aiScheme","2")
        expect(page.locator("#tagModel")).to_have_value("qwen")
        expect(page.locator(".scheme-summary")).to_contain_text("食物")
        page.check("#forceTags")
        expect(page.locator("#tagProfile")).to_have_value("standard")
        page.select_option("#tagProfile","light")
        expect(page.locator("#body")).to_contain_text("已取消，仅已保存部分")
        preview=page.get_by_text(f"预览打标签 #{task}",exact=True)
        page.once("dialog",lambda dialog:dialog.dismiss())
        with page.expect_event("dialog") as cancelled:
            preview.click()
        assert "单标签 v1" in cancelled.value.message and "Qwen3-VL 2B" in cancelled.value.message
        assert requests==["save","preview"]
        page.once("dialog",lambda dialog:dialog.accept())
        preview.click()
        expect(page.locator("#job")).to_have_text("AI 打标签完成",timeout=15000)
        assert requests==["save","preview","preview","start"]
        create.assert_called_once_with(4608,cpu_threads=2)
        assert model.predict_tags.call_count==3
        assert model.predict_tags.call_args.args[1]==["食物"]
        for message in ("低占用模式","正在读取图片","第一轮已检查 3/3","正在生成本地审核报告"):
            expect(page.locator("#logLines")).to_contain_text(message)
    with storage.reader(folder) as db:
        assert db.execute("SELECT count(*) FROM ai_items WHERE state='pending'").fetchone()[0]==3
        config=json.loads(db.execute("SELECT config FROM ai_runs ORDER BY id DESC LIMIT 1").fetchone()[0])
        assert config["low_usage"] and config["batch"]==2 and config["force"]
        assert config["tagModel"]==config["scheme"]["model"]=="qwen"
        assert db.execute("SELECT json_extract(settings,'$.model') FROM schemes WHERE id=2").fetchone()[0]=="siglip"
    page.click("#ai")
    expect(page.locator("#aiScheme")).to_have_value("2")
    expect(page.locator("#forceTags")).not_to_be_checked()
    expect(page.locator(".scheme-summary")).to_contain_text("1 个候选标签")
    expect(page.locator("#body")).to_contain_text("可复用 3 张")
    expect(page.locator("#tagModel")).to_have_value("qwen")
    page.select_option("#tagModel","siglip")
    expect(page.locator("#body")).not_to_contain_text("可复用 3 张")
    page.select_option("#tagModel","qwen")
    expect(page.locator("#body")).to_contain_text("可复用 3 张")
    page.check("#forceTags")
    expect(page.locator("#body")).not_to_contain_text("可复用 3 张")
    page.remove_listener("request",record)


def check_history(page,folder):
    page.click("#close")
    with storage.database(folder) as db:
        with db:
            db.execute("DELETE FROM schemes")
            db.execute("UPDATE ai_runs SET state='interrupted' WHERE id=1")
            db.execute("UPDATE ai_items SET state='queued' WHERE run=1")
            db.execute("UPDATE ai_items SET state='failed' WHERE version=(SELECT min(version) FROM ai_items WHERE run=1)")
    page.click("#reports")
    page.locator("#body summary").last.click()
    page.get_by_text("前往 AI 识别继续或重试",exact=True).click()
    expect(page.locator("#heading")).to_have_text("AI 识别")
    expect(page.locator("#body")).to_contain_text("单标签 v1")
    for action,count in [("按原方案继续",2),("仅重试失败图片",1)]:
        page.once("dialog",lambda dialog:dialog.dismiss())
        with page.expect_event("dialog") as preview:
            page.get_by_text(action,exact=True).click()
        assert f"单标签 v1 · {count} 张" in preview.value.message
        assert "Qwen3-VL 2B" in preview.value.message
    page.get_by_text("查看全部识别任务",exact=True).click()
    expect(page.locator("#body")).to_contain_text("还没有分类方案")
    expect(page.locator("#body")).not_to_contain_text("预览打标签")
    page.get_by_text("前往分类方案",exact=True).click()
    expect(page.locator("#heading")).to_have_text("分类方案")
    expect(page.locator("#schemeName")).to_have_value("")

    # A write can succeed even if the next gallery read fails.
    page.set_viewport_size({"width":360,"height":640})
    page.fill("#schemeName","刷新演练")
    page.fill("#newTagName","风景")
    page.get_by_text("新建并勾选",exact=True).click()
    page.route("**/list",lambda route:route.fulfill(status=400,json={"error":"模拟刷新异常"}),times=1)
    page.get_by_text("保存方案",exact=True).click()
    expect(page.locator("#modalNotice")).to_contain_text("方案已保存，刷新图库失败")
    expect(page.locator("#modalNotice")).to_be_in_viewport()
    expect(page.locator("#schemeName")).to_have_value("刷新演练")
    with storage.reader(folder) as db:
        assert db.execute("SELECT name,revision FROM schemes").fetchone()[:]==("刷新演练",1)
    page.click("#close")
    page.click("#reloadGallery")
    expect(page.locator("#notice")).to_have_text("图库已刷新")
    expect(page.locator("#notice")).to_be_in_viewport()


def check():
    with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
        base=Path(tmp)
        folder=seed(base)
        src=base/"pictures"
        target=base/"target"
        target.mkdir()
        cfg=scan.plan([src],[],target,folder)
        def index():
            with storage.database(folder) as db:
                scan.run(db,cfg,progress=lambda _:None)
                with db:
                    db.execute("UPDATE review_settings SET config=?",(json.dumps(cfg),))
        for i in range(6,30):
            Image.new("RGB",(22,30),"orange").save(src/f"added{i}.png")
        index()
        with storage.database(folder) as db:
            backup=snapshots.save(db,folder,"before-extra")
        Image.new("RGB",(22,30),"red").save(src/"extra.png")
        index()
        with Server(folder) as server,sync_playwright() as pw:
            threading.Thread(target=server.serve_forever,daemon=True).start()
            browser=pw.chromium.launch(channel="msedge",headless=True)
            try:
                page=browser.new_page()
                page.goto(server.origin+"/#"+server.token)
                expect(page.locator(".card")).to_have_count(20)
                first=page.locator(".card").first
                old=first.get_attribute("data-id")
                assert pixel(page)[0]>240
                with storage.database(folder) as db:
                    review.views(db)
                    snapshots.restore(db,folder,snapshots.check(folder,backup.name))
                Image.new("RGB",(22,30),"blue").save(src/"extra.png")
                index()
                with page.expect_response(server.origin+"/detail"):
                    page.click("#reloadGallery")
                assert old==first.get_attribute("data-id")
                assert pixel(page)[2]>240
                check_failed_page(page,server)
                check_trash(page,src,target)
                check_page(page,server)
                page.unroute(server.origin+"/list")
                check_cancelled_task(page,folder,cfg)
                check_history(page,folder)
                print("Edge restore + selection + tagging (mock model) + history OK")
            finally:
                browser.close()
                server.shutdown()


if __name__=="__main__":
    check()
