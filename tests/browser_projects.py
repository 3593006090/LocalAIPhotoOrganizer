"""Two-window Edge exercise for independent workspaces and offline annotations."""
import hashlib
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from playwright.sync_api import expect, sync_playwright

from organizer import projects, storage
from organizer.web.server import Handler
from test_projects import ROOT, seed
from test_project_switch import running


def main():
    with tempfile.TemporaryDirectory(dir=ROOT) as tmp, sync_playwright() as pw:
        home=Path(tmp)
        source,target=home/"source",home/"target"
        source.mkdir()
        target.mkdir()
        for i in range(2):
            Image.new("RGB",(30,24),color=(i,40,90)).save(source/f"{i}.png")
        def hashes():
            return {p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in source.iterdir()}
        original=hashes()
        browser=pw.chromium.launch(channel="msedge",headless=True)
        errors=[]
        try:
            with running(home) as server, patch.object(Handler,"pick",return_value=str(home)) as choose:
                url=server.origin+"/#"+server.token
                page=browser.new_page(viewport={"width":390,"height":780})
                page.on("pageerror",lambda e:errors.append(str(e)))
                dialog=page.locator("#projectDialog")
                def slow_picker():
                    time.sleep(1.6)
                    return str(home)
                choose.side_effect=slow_picker
                def button(name):
                    return dialog.get_by_role("button",name=name,exact=True)
                def create(name,close=False,slow=False):
                    button("选择保存位置").click()
                    if close:
                        expect(page.locator("#projectStage")).to_contain_text("系统窗口")
                        expect(page.locator("#projectTime")).to_contain_text("已等待")
                        expect(page.locator("#projectClose")).to_be_disabled()
                    expect(page.locator("#projectProgress")).to_be_hidden()
                    page.locator("#projectName").fill(name)
                    if close:
                        button("关闭工程窗口").click()
                    else:
                        button("预览新建").click()
                        expect(dialog).to_contain_text(name)
                        button("创建并打开").click()
                        if slow:
                            expect(page.locator("#projectStage")).to_contain_text("正在创建工程")
                            expect(page.locator("#projectBody")).to_have_attribute("aria-busy","true")
                        expect(page.locator("#projectMenu")).to_contain_text(name)
                page.goto(url)
                expect(page.get_by_role("heading",name="选择工程")).to_be_visible()
                page.get_by_role("button",name="新建工程",exact=True).click()
                create("取消新建",True)
                choose.side_effect=None
                assert not (home/"取消新建").exists()
                page.get_by_role("button",name="新建工程",exact=True).click()
                original_create=projects.create
                def slow_create(folder):
                    time.sleep(1)
                    original_create(folder)
                with patch.object(projects,"create",side_effect=slow_create) as publish:
                    create("假日 相册",slow=True)
                    assert publish.call_count==1
                a=home/"假日 相册"
                page.click("#plans")
                picker=page.locator("#schemePick")
                expect(picker.locator("option").filter(has_text="（预设）")).to_have_count(6)
                picker.select_option("original")
                page.fill("#schemeName","工程专用副本")
                page.fill("#label0","测试标签")
                page.click(".scheme-actions .primary")
                expect(picker.locator("option").filter(has_text="工程专用副本")).to_have_count(1)
                expect(picker.locator("option").filter(has_text="（预设）")).to_have_count(6)
                page.click("#close")
                for width in (2560,1440,1280,980,360,390):
                    page.set_viewport_size(dict(width=width,height=800))
                    header=page.locator("header")
                    expect(page.locator("#projectMenu")).to_be_visible()
                    assert header.evaluate("h=>h.scrollWidth<=h.clientWidth+1"),width
                    assert header.bounding_box()["height"] <= (90 if width>1350 else 155),width
                page.locator("#settings").click()
                choose.return_value=""
                for field,label in (("roots","选择图片目录"),("target","选择目标目录"),("exclude","选择排除目录")):
                    if field=="exclude":
                        page.locator(".directory-form summary").click()
                    entry=page.locator("#scan-"+field)
                    select=page.get_by_role("button",name=label,exact=True)
                    select.click()
                    expect(page.locator("#close")).to_be_enabled()
                    expect(entry).to_have_value("")
                    value=str(target if field=="target" else source)
                    choose.return_value=value
                    select.click()
                    expect(entry).to_have_value(value)
                    choose.return_value=""
                    select.click()
                    expect(page.locator("#close")).to_be_enabled()
                    expect(entry).to_have_value(value)
                page.locator("#scan-exclude").fill("")
                with page.expect_event("dialog") as preview:
                    page.once("dialog",lambda prompt:prompt.dismiss())
                    page.get_by_role("button",name="预览索引",exact=True).click()
                assert preview.value.type=="confirm"
                expect(page.locator("#scan-roots")).to_have_value(str(source))
                with storage.reader(a) as db:
                    assert db.execute("SELECT count(*) FROM tasks").fetchone()[0]==0
                page.locator("#close").click()
                page.locator("#settings").click()
                expect(page.locator("#scan-roots")).to_have_value("")
                page.locator("#close").click()
                page.locator("#projectMenu").click()
                button("打开工程…").click()
                expect(dialog).to_be_hidden()
                expect(page.locator("#projectMenu")).to_contain_text("假日 相册")
                choose.return_value=str(home)
                page.locator("#projectMenu").click()
                button("新建工程…").click()
                button("选择保存位置").click()
                expect(page.locator("#projectProgress")).to_be_hidden()
                choose.return_value=""
                button("选择保存位置").click()
                expect(page.locator("#projectProgress")).to_be_hidden()
                page.locator("#projectName").fill("预览取消")
                button("预览新建").click()
                expect(dialog).to_contain_text(str(home/"预览取消"))
                button("关闭工程窗口").click()
                assert not (home/"预览取消").exists()
                choose.return_value=str(home)
                seed(a,source,target,"海边")
                page.reload()
                expect(page.locator("#projectMenu")).to_contain_text("假日 相册")
                page.locator("#projectMenu").click()
                button("新建工程…").click()
                button("选择保存位置").click()
                page.locator("#projectName").fill("假日 相册")
                button("预览新建").click()
                expect(page.locator("#projectError")).to_contain_text("已有工程")
                expect(button("预览新建")).to_be_enabled()
                button("关闭工程窗口").click()
                page.locator("#projectMenu").click()
                button("新建工程…").click()
                create("素材 整理")
                b=home/"素材 整理"
                seed(b,source,target,"蓝色")
                page.reload()
                other=browser.new_page()
                other.on("pageerror",lambda e:errors.append(str(e)))
                other.goto(url)
                expect(other.locator("#projectMenu")).to_contain_text("素材 整理")
                other.locator("#plans").click()
                scheme=other.locator("#schemeName")
                expect(scheme).to_be_visible()
                b_pick=other.locator("#schemePick")
                expect(b_pick.locator("option").filter(has_text="工程专用副本")).to_have_count(0)
                expect(b_pick.locator("option").filter(has_text="（预设）")).to_have_count(6)
                b_pick.select_option("original")
                expect(other.locator("#label0")).to_have_value("兽人插画")
                scheme.fill("有未保存内容")
                expect(other.locator("#body")).to_contain_text("有未保存的修改")
                page.locator("#projectMenu").click()
                button("假日 相册").click()
                button("确认打开").click()
                expect(dialog).to_contain_text("未保存的分类方案")
                expect(page.locator("#projectMenu")).to_contain_text("素材 整理")
                other.once("dialog",lambda prompt:prompt.accept())
                other.locator("#close").click()
                expect(page.locator("#projectMenu")).to_contain_text("假日 相册",timeout=15000)
                expect(other.get_by_role("heading",name="当前工程已切换")).to_be_visible()
                page.locator("#projectMenu").click()
                button("工程信息").click()
                expect(dialog).to_contain_text("索引总量 2")
                expect(dialog).to_contain_text("已确认 1")
                button("关闭工程窗口").click()
                with storage.database(a,existing=True) as db,db:
                    db.execute("UPDATE files SET state='missing' WHERE version=1")
                page.locator("#projectMenu").click()
                button("工程信息").click()
                button("查看不可用照片").click()
                expect(dialog).to_contain_text("海边")
                expect(dialog).to_contain_text("原图不可用")
                button("关闭工程窗口").click()
                page.locator("#projectMenu").click()
                choose.return_value=str(b)
                original_inspect=projects.inspect
                def slow_inspect(folder):
                    time.sleep(1)
                    return original_inspect(folder)
                with patch.object(projects,"inspect",side_effect=slow_inspect):
                    button("打开工程…").click()
                    expect(page.locator("#projectStage")).to_contain_text("正在检查工程版本")
                    expect(dialog).to_contain_text("素材 整理")
                    button("确认打开").click()
                    expect(page.locator("#projectStage")).to_contain_text("正在打开工程")
                    expect(page.locator("#projectMenu")).to_contain_text("素材 整理")
                assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
                page.close()
                other.close()
            with running(home) as server:
                page=browser.new_page()
                page.goto(server.origin+"/#"+server.token)
                expect(page.locator("#projectMenu")).to_contain_text("素材 整理")
                assert page.title()=="素材 整理 · 确认工作台 · LPO"
                dialog=page.locator("#projectDialog")
                page.locator("#projectMenu").click()
                button("工程管理").click()
                button("删除工程").click()
                button("取消").click()
                assert (a/"index.sqlite3").exists()
                button("删除工程").click()
                button("确认删除").click()
                button("已删除 · 1").click()
                assert not (a/"index.sqlite3").exists()
                button("恢复工程").click()
                button("确认恢复").click()
                button("加载工程").click()
                button("确认打开").click()
                expect(page.locator("#projectMenu")).to_contain_text("假日 相册")
                page.locator("#projectMenu").click()
                button("工程管理").click()
                button("忽略此工程").click()
                button("取消").click()
                button("忽略此工程").click()
                button("确认忽略").click()
                expect(dialog).to_contain_text("我的工程 · 1")
                assert (b/"index.sqlite3").exists()
                button("关闭工程").click()
                button("确认关闭").click()
                expect(page.locator("#projectSplash")).to_contain_text("选择工程")
                moved=a.rename(home/"moved")
                page.locator("#projectSplash").get_by_text("工程管理").click()
                button("打开目录").click()
                expect(dialog).to_contain_text("工程目录已移走")
                button("忽略此工程").click()
                button("确认忽略").click()
                expect(dialog).to_contain_text("我的工程 · 0")
                moved.rename(a)
                page.close()
            for folder,tag in ((a,"海边"),(b,"蓝色")):
                with storage.reader(folder) as db:
                    assert db.execute("SELECT destination FROM decisions").fetchone()[0]=="结果/"+tag
                    for table,expected in (("tasks",1),("ai_runs",0),("operations",0)):
                        assert db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]==expected
                    assert projects.project_info(db)["name"]==folder.name
            assert hashes()==original
            assert not errors,errors
        finally:
            browser.close()
        print("Projects Edge OK")


if __name__=="__main__":
    main()
