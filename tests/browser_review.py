"""Headless Windows Edge integration check using project-local copies."""
import os
import shutil
import tempfile
import threading
import sqlite3
from contextlib import closing
import offline_check
from pathlib import Path

from playwright.sync_api import sync_playwright,expect
from organizer.web.server import Server

ROOT=Path(__file__).resolve().parents[1]


def check():
    with tempfile.TemporaryDirectory(dir=ROOT) as d:
        base=Path(d)
        samples=base/"测试样本"
        samples.mkdir()
        (base/"output").mkdir()
        for name in ["dog.jpg","astronaut.png"]:
            shutil.copyfile(ROOT/name,samples/name)
        with Server(base/"state") as server, sync_playwright() as pw:
            threading.Thread(target=server.serve_forever,daemon=True).start()
            browser=pw.chromium.launch(channel="msedge",headless=True)
            page=browser.new_page(viewport={"width":1360,"height":840})
            page.set_default_timeout(10000)
            page.on("dialog",lambda dialog:dialog.accept())
            page.on("pageerror",lambda e:print("JS ERROR",e))
            page.on("response",lambda r: print("HTTP",r.status,r.url) if r.status>=400 else None)
            outside=[]
            def restrict(route):
                if route.request.url.startswith(server.origin+"/"):
                    return route.continue_()
                outside.append(route.request.resource_type)
                route.abort()
            page.route("**/*",restrict)
            page.goto(server.origin+"/#"+server.token+":settings")
            expect(page.locator("#empty button")).to_have_text("设置图片目录")
            expect(page.locator("#detailTab")).to_be_disabled()
            roots=page.get_by_label("1. 图片目录（必填）",exact=True)
            target=page.get_by_label("2. 整理目标目录（必填）",exact=True)
            for width,height in [(1024,480),(390,640),(1360,840)]:
                page.set_viewport_size({"width":width,"height":height})
                expect(target).to_be_in_viewport(ratio=0.99)
                expect(page.get_by_role("button",name="选择目标目录")).to_be_in_viewport(ratio=0.99)
            page.get_by_text("预览索引",exact=True).click()
            expect(roots).to_be_focused()
            roots.fill(str(samples))
            page.get_by_text("预览索引",exact=True).click()
            expect(target).to_be_focused()
            expect(page.locator("#directory-warning")).to_contain_text("整理目标目录")
            assert not server.jobs.status["busy"]
            target.fill(str(base/"absent"))
            page.get_by_text("预览索引",exact=True).click()
            expect(page.locator("#directory-warning")).to_contain_text("整理目标目录不存在")
            expect(target).to_be_focused()
            roots.fill(str(base/"missing-source"))
            page.get_by_text("预览索引",exact=True).click()
            expect(page.locator("#directory-warning")).to_contain_text("图片目录不存在")
            expect(roots).to_be_focused()
            roots.fill(str(samples))
            assert not server.jobs.status["busy"] and not (base/"absent").exists()
            assert not (base/"missing-source").exists()
            page.route(server.origin+"/pick",lambda route:route.fulfill(json={"path":str(base/"output")}))
            page.get_by_role("button",name="选择目标目录").click()
            expect(target).to_have_value(str(base/"output"))
            expect(page.locator("#directory-warning")).to_be_empty()
            ai=bool(os.getenv("REVIEW_AI"))
            mode=page.get_by_label("索引检查方式")
            expect(mode).to_have_value("fast")
            if not ai:
                mode.select_option("deep")
            page.get_by_text("预览索引",exact=True).click()
            expect(page.locator(".card")).to_have_count(2,timeout=150000)
            expect(page.locator("#detail")).to_contain_text("尚未分析")
            with closing(sqlite3.connect(base/"state"/"index.sqlite3")) as db:
                assert db.execute("SELECT json_extract(plan,'$.deep') FROM tasks").fetchone()[0]==int(not ai)
                for table in ("ai_runs","ai_predictions","features","image_tags"):
                    assert db.execute("SELECT count(*) FROM "+table).fetchone()[0]==0
            assert not list((base/"state").glob("AI*.html"))
            if ai:
                page.locator("#ai").click()
                expect(page.locator("#body")).to_contain_text("2 张 · HEIC")
                page.get_by_text("预览打标签 #1",exact=True).click()
                expect(page.locator("#job")).to_have_text("AI 打标签完成",timeout=150000)
                expect(page.locator("#detail")).to_contain_text("普通动物")
                assert len(list((base/"state").glob("AI*.html")))==1
                page.goto("about:blank")
                page.goto(server.origin+"/#"+server.token+":ai")
                expect(page.locator("#body")).to_contain_text("可复用 2 张")
                page.get_by_text("预览打标签 #1",exact=True).click()
                for _ in range(120):
                    if len(list((base/"state").glob("AI*.html")))==2 and not server.jobs.status["busy"]:
                        break
                    page.wait_for_timeout(250)
                expect(page.locator("#reports")).not_to_have_attribute("inert","")
                assert len(list((base/"state").glob("AI*.html")))==2
                with closing(sqlite3.connect(base/"state"/"index.sqlite3")) as db:
                    assert db.execute("SELECT count(*) FROM tasks").fetchone()[0]==1
                page.locator("#reports").click()
                page.locator("dialog summary").filter(has_text="#2 ").first.click()
                expect(page.locator("#body")).to_contain_text("复用结果 2")
                expect(page.locator("#body")).to_contain_text("推荐目录")
                page.get_by_text("重新生成报告",exact=True).click()
                expect(page.locator("#body")).to_contain_text("已保存")
                assert len(list((base/"state").glob("AI*.html")))==3
                page.locator("#close").click()
            expect(page.locator("#detail img")).to_have_attribute("alt","图片预览")
            for pos in (0,1):
                page.locator(".card").nth(pos).click()
                expect(page.locator("#detail h3").first).to_have_text(page.locator(".card p").nth(pos).inner_text())
                page.locator("#detail .addLabel").fill("测试归档")
                page.locator("#detail .addLabel").press("Enter")
                page.locator("#detail .destination").select_option("测试归档")
            page.locator("#select").click()
            page.locator("#apply").click()
            expect(page.locator(".card small").first).to_contain_text("已确认")
            expect(page.locator("#logLines")).to_contain_text("已保存 2 张图片的判定")
            page.locator(".card").first.click()
            expect(page.locator("#detail")).to_contain_text("已确认 · 测试归档")
            page.locator("#manage").click()
            page.locator("dialog input").fill("收藏")
            page.get_by_text("新建标签",exact=True).click()
            page.locator("#detail select").last.select_option(label="收藏")
            page.locator("#detail button").filter(has_text="添加标签").click()
            expect(page.locator("#detail .chip").filter(has_text="收藏")).to_have_count(1)
            page.reload()
            expect(page.locator("#detail .chip").filter(has_text="收藏")).to_have_count(1)
            page.locator("#filter").select_option(label="收藏")
            expect(page.locator(".card")).to_have_count(1)
            page.locator("#reports").click()
            expect(page.locator("#body")).to_contain_text("确认标签和目标")
            page.locator("#close").click()
            page.locator("#filter").select_option("")
            expect(page.locator(".card")).to_have_count(2)
            page.locator("#detail .quick-tags").click()
            page.locator("#tagNames").fill("旅行、海边，旅行")
            expect(page.locator("#body .tag-list").first.locator("button")).to_have_count(2)
            page.get_by_text("确认添加",exact=True).click()
            expect(page.locator("#detail .chip").filter(has_text="海边")).to_have_count(1)
            page.locator("#select").click()
            page.locator("#bulk .quick-tags").click()
            page.locator("#tagNames").fill("假期,旅")
            page.locator("#body .chip").filter(has_text="旅行").click()
            page.get_by_text("确认添加",exact=True).click()
            expect(page.locator("#detail .chip").filter(has_text="假期")).to_have_count(1)
            page.reload()
            page.locator("#filter").select_option(label="海边")
            expect(page.locator(".card")).to_have_count(1)
            page.locator("#filter").select_option(label="旅行")
            expect(page.locator(".card")).to_have_count(2)
            page.locator("#filter").select_option("")
            page.mouse.move(0,0)
            page.wait_for_timeout(500)
            if os.getenv("REVIEW_FILES"):
                def click(text):
                    page.get_by_role("button",name=text,exact=True).click()
                def confirm():
                    click("确认执行")
                    expect(page.locator("#body > pre").first).to_contain_text("成功 1 项")
                source=samples/"dog.jpg"
                dest=base/"output"/"测试归档"/source.name
                original=source.read_bytes()
                for mode in ("复制","移动"):
                    page.locator(".card input").first.check()
                    click("文件整理")
                    page.get_by_label("整理方式").select_option("move" if mode=="移动" else "copy")
                    click("预览整理")
                    expect(page.locator("#body")).to_contain_text(str(dest))
                    if mode=="复制":
                        page.screenshot(path=str(base/"organize-check.png"))
                    confirm()
                    assert dest.read_bytes()==original==source.read_bytes()
                    if mode=="移动":
                        click("批量完成移动（1）")
                        confirm()
                        assert not source.exists()
                    click("撤销本批（1）")
                    confirm()
                    assert not dest.exists() and source.read_bytes()==original
                    click("关闭")
                click("备份恢复")
                click("手动备份")
                click("确认执行")
                expect(page.locator("#body > pre").first).to_contain_text("备份已校验")
                page.locator("dialog summary").filter(has_text="手动备份").first.click()
                click("预览恢复")
                click("确认执行")
                expect(page.locator("#body > pre").first).to_contain_text("已恢复")
                assert source.read_bytes()==original
            else:
                page.screenshot(path=str(base/"review-check.png"))
            assert not outside and not offline_check.blocked,(outside,offline_check.blocked)
            browser.close()
            server.shutdown()
            print("Edge review OK")


if __name__=="__main__":
    check()
