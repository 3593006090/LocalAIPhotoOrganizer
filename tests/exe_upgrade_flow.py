"""Opt-in real 1.1 -> 2.0 upgrade, Edge and offline installed runtime test."""
import hashlib
from importlib.metadata import distribution
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tempfile

from playwright.sync_api import expect, sync_playwright

ROOT=Path(__file__).resolve().parents[1]


def menu(base,version):
    name=f"LPO-{version}-win-x64.exe"
    exe=base/name
    source=ROOT/"dist"/name
    if version=="1.1.0" and not source.exists():
        source,=(ROOT/"dist").glob("*-1.1.0-win-x64.exe")
    shutil.copyfile(source,exe)
    subprocess.run([exe,"--menu"],cwd=base,input=b"14\nY\n12\n",capture_output=True,check=True,timeout=150)
    return exe


def seed_ai(home):
    """Copy pinned local dependencies. Never alter the source environment."""
    site=home/"runtime/Lib/site-packages"
    packages=[line.split("==")[0] for line in (home/"requirements.txt").read_text().splitlines()]
    for name in packages+["torch","torchvision"]:
        dist=distribution(name)
        for rel in dist.files:
            if ".." in rel.parts or rel.is_absolute() or rel.suffix==".pyc" or rel.name=="direct_url.json":
                continue
            target=site/rel
            if not target.exists():
                target.parent.mkdir(exist_ok=True,parents=True)
                shutil.copyfile(dist.locate_file(rel),target)
    for name in json.loads((home/"src/organizer/ai/weights.json").read_text()):
        target=home/"weights"/name
        target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(ROOT/"weights"/name,target)


SERVER="""
import sys,threading,os,time
os.environ.update(HF_HUB_OFFLINE="1",HF_HUB_DISABLE_TELEMETRY="1",TRANSFORMERS_OFFLINE="1")
from pathlib import Path
def guard(event,args):
    if event in ('socket.connect','socket.sendto','socket.getaddrinfo'):
        raise RuntimeError('offline test')
sys.addaudithook(guard)
from organizer.web.server import Server
with Server(Path.cwd()/'.local-index') as s:
    threading.Thread(target=s.serve_forever,daemon=True).start()
    print(s.origin+'/#'+s.token,flush=True)
    while not Path("stop.test").exists():
        time.sleep(0.2)
    s.shutdown()
"""


def exercise(home,base):
    src,out=base/"source",base/"result"
    src.mkdir()
    out.mkdir()
    pic=src/"sample.jpg"
    shutil.copyfile(ROOT/"dog.jpg",pic)
    digest=hashlib.sha256(pic.read_bytes()).digest()
    with subprocess.Popen([home/"runtime/python.exe","-I","-X","utf8","-u","-c",SERVER],
            cwd=home,stdout=subprocess.PIPE,stdin=subprocess.PIPE) as child:
        try:
            url=child.stdout.readline().decode().strip()
            assert url.startswith("http://127.0.0.1:")
            with sync_playwright() as pw:
                browser=pw.chromium.launch(channel="msedge",headless=True)
                page=browser.new_page(viewport=dict(width=1380,height=880))
                page.set_default_timeout(20000)
                errors=[]
                page.on("pageerror",lambda e:errors.append(str(e)))
                def respond(dialog):
                    if dialog.type == "alert":
                        print("UI alert",dialog.message[:250],flush=True)
                    dialog.accept()
                page.on("dialog",respond)
                page.route("**/*",lambda r:r.continue_() if r.request.url.startswith(url.split("#")[0]) else r.abort())
                page.goto(url+":settings")
                page.fill("#scan-roots",str(src))
                page.fill("#scan-target",str(out))
                def click(text):
                    page.get_by_role("button",name=text,exact=True).click()
                click("预览索引")
                try:
                    expect(page.locator(".card")).to_have_count(1,timeout=30000)
                except AssertionError:
                    print("UI",errors,page.locator("body").inner_text()[-900:])
                    with sqlite3.connect(home/".local-index/index.sqlite3") as db:
                        print("DB", db.execute("SELECT state FROM tasks").fetchall(),
                              db.execute("SELECT stage,reason FROM errors").fetchall())
                    db.close()
                    raise
                print("Installed scan OK",flush=True)
                page.click("#plans")
                click("复制")
                page.fill("#schemeName","升级练习")
                click("保存方案")
                expect(page.locator("#schemePick")).to_have_value("2")
                page.click("#close")
                page.click("#ai")
                # The pinned 2.0.2 package still has the combined dialog.
                page.locator("#aiScheme,#schemePick").select_option(label="升级练习")
                click("预览打标签 #1")
                expect(page.locator("#job")).to_have_text("AI 打标签完成",timeout=210000)
                expect(page.locator("#detail")).to_contain_text("升级练习")
                expect(page.locator("#detail")).to_contain_text("Furry 独立判断")
                page.fill("#detail .addLabel","练习")
                page.locator("#detail .addLabel").press("Enter")
                page.locator("#detail .destination").select_option("练习")
                click("确认标签和目标")
                expect(page.locator(".card")).to_contain_text("已确认")
                click("文件整理")
                click("预览整理")
                click("确认执行")
                expect(page.locator("#body")).to_contain_text("成功 1 项")
                target=out/"练习"/pic.name
                assert pic.read_bytes()==target.read_bytes()
                click("批量完成移动（1）")
                click("确认执行")
                expect(page.locator("#body")).to_contain_text("成功 1 项")
                assert not pic.exists()
                click("撤销本批（1）")
                click("确认执行")
                expect(page.locator("#body")).to_contain_text("成功 1 项")
                assert not target.exists() and hashlib.sha256(pic.read_bytes()).digest()==digest
                assert not errors,errors
                assert list((home/".local-index").glob("AI*.csv")) and list((home/".local-index").glob("AI*.html"))
                browser.close()
        finally:
            (home/"stop.test").touch()
            child.wait(timeout=60)
        assert child.returncode==0


def main():
    with tempfile.TemporaryDirectory(dir=ROOT,prefix="tmp-exe-") as work:
        base=Path(work)
        home=base/"ShiGuang-v1"
        dbfile=home/".local-index/index.sqlite3"
        menu(base,"1.1.0")
        with sqlite3.connect(dbfile) as db:
            assert db.execute("pragma user_version").fetchone()==(5,)
            db.execute("insert into tags(name) values('保留')")
            db.execute("insert into operation_events(op,state) values('sample','done')")
        db.close()
        rollback=base/"rollback"
        shutil.copytree(home,rollback/"ShiGuang-v1")
        exe=menu(base,"2.0.2")
        with sqlite3.connect(dbfile) as db:
            assert db.execute("pragma user_version").fetchone()==(6,)
            assert db.execute("select name from tags").fetchone()==("保留",)
            assert db.execute("select state from operation_events").fetchone()==("done",)
        db.close()
        menu(rollback,"1.1.0")
        with sqlite3.connect(rollback/"ShiGuang-v1/.local-index/index.sqlite3") as db:
            assert db.execute("pragma user_version").fetchone()==(5,)
            assert db.execute("select name from tags").fetchone()==("保留",)
        db.close()
        print("EXE upgrade and isolated rollback OK",flush=True)
        seed_ai(home)
        subprocess.run([exe,"--check"],cwd=base,check=True,stdin=subprocess.DEVNULL,timeout=240)
        exercise(home,base)
        print("Packaged runtime offline Edge flow OK")


if __name__=="__main__":
    main()
