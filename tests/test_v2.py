import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from organizer import scan, schemes, storage
from organizer.organize import snapshots
from organizer.web import jobs, review


class Library(unittest.TestCase):
    count = 3

    def setUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1])))
        self.folder, self.src, self.out = base/"db", base/"src", base/"out"
        self.src.mkdir()
        for i in range(self.count):
            Image.new("RGB", (20, 24), (i, 22, 33)).save(self.src/f"{i:03}.png")
        self.db = self.enterContext(storage.database(self.folder))
        self.cfg = scan.plan([self.src], [], self.out, self.folder)
        scan.run(self.db, self.cfg, progress=lambda _: None)
        for n in range(2, 6):
            self.db.executescript(Path(storage.__file__).with_name(f"00{n}.sql").read_text(encoding="utf8"))

    def upgrade(self):
        review.upgrade(self.db, self.folder)
        review.views(self.db)

    def scalar(self, sql):
        return self.db.execute(sql).fetchone()[0]


class Migration(Library):
    def test_rollback_and_restore(self):
        db = self.db
        with db:
            db.execute("INSERT INTO review_state VALUES(1,'01',1,NULL)")
            db.execute("INSERT INTO tags VALUES(1,'Furry')")
            db.execute("INSERT INTO manual_tags VALUES(1,1,0)")
            db.execute("INSERT INTO operation_events(op,state) VALUES('old','registered')")
        with patch.object(snapshots, "verify", side_effect=[None, ValueError("fail")]):
            with self.assertRaises(ValueError):
                self.upgrade()
        self.assertEqual(self.scalar("pragma user_version"), 5)
        self.assertFalse(self.scalar("select count(*) from sqlite_master where name='schemes'"))
        self.upgrade()
        self.upgrade()
        old = snapshots.listing(self.folder)[0]
        self.assertEqual(self.scalar("select count(*) from schemes"), 1)
        self.assertEqual(schemes.import_history(db, 1, 1), 1)
        self.assertEqual(schemes.import_history(db, 1, 1), 0)
        self.assertIsNone(self.scalar("select destination from decisions"))
        self.assertEqual(self.scalar("select recommended from suggestions"), "照片")
        self.assertEqual(self.scalar("select present from manual_tags"), 0)
        snapshots.restore(db, self.folder, old)
        snapshots.verify(db)
        self.assertEqual(self.scalar("pragma user_version"), 6)
        self.assertEqual(self.scalar("select state from operation_events"), "registered")
        self.assertEqual(self.scalar("select category from review_state"), "01")

    def test_independence(self):
        self.upgrade()
        db = self.db
        source = schemes.load(db, 1)
        copy = schemes.change(db, dict(source, id=None, name="另存"))
        copy["labels"][0].update(name="风景", path="旅行/山")
        before = schemes.change(db, copy)
        self.assertEqual(schemes.load(db, 1), source)
        with self.assertRaises(ValueError):
            schemes.change(db, copy)
        schemes.change(db, dict(before, delete=True))
        self.assertEqual(len(schemes.all_schemes(db)), 1)
        for name in ("..", "A/../B", "D:/abc", "/etc", "A/待删除", "con.txt", "a.", "NUL"):
            with self.assertRaises(ValueError):
                schemes.directory("A", name)

from organizer.ai import candidates, engine, rules, tagging
from test_ai import fake, scores
import numpy as np


def preset():
    return dict(name="示例",model="siglip",labels=[
        dict(name="角色设定",hint="多视角",exclude="头像",path="绘画/设定"),
        dict(name="插画"), dict(name="狼",search=True)])


class Inference(Library):
    def setUp(self):
        super().setUp()
        self.upgrade()
        entry = schemes.change(self.db, preset())
        self.plan = schemes.freeze(self.db,entry["id"])

    def test_model_specific_questions(self):
        rules={"截图":("界面","拍摄的屏幕"),"兽人插画":("立绘","兽装")}
        small=tagging.question(list(rules),rules,large=False)
        large=tagging.question(list(rules),rules,large=True)
        self.assertNotEqual(small,large)
        self.assertIn("plain photograph",large)
        expanded=dict(rules,照片=("实拍","截图"))
        self.assertIn("perspective",tagging.question(list(expanded),expanded,large=True))
        daily=dict(rules,兽装照片=("头套","插画"))
        for big in (False,True):
            q=tagging.question(list(daily),daily,large=big,filename_hint="疑似相机照片")
            for part in ("头套","拍摄的屏幕","疑似相机照片","JSON"):
                self.assertIn(part,q)
        for prompt in small,large:
            self.assertIn("拍摄的屏幕",prompt)
            self.assertIn("兽装",prompt)
        self.assertNotIn("疑似相机照片",small)
        self.assertIn("疑似相机照片",tagging.question(list(rules),rules,filename_hint="疑似相机照片"))

    def test_filename_evidence(self):
        self.assertEqual(candidates.filename_hint("Screenshot_20261201.png"),"疑似屏幕截图")
        self.assertEqual(candidates.filename_hint("IMG_20261201_112201.jpg"),"疑似相机照片")
        self.assertEqual(candidates.filename_hint(".trashed-123-Screenshot_test.png"),"疑似屏幕截图、疑似回收站来源")
        for name in ("MVIMG_20261201_120000.jpg","DSC_01234.jpg","IMG_0012.HEIC"):
            self.assertEqual(candidates.filename_hint(name),"疑似相机照片")
        self.assertEqual(candidates.filename_hint(".trashed-123-MVIMG_20261201_120000.jpg"),"疑似相机照片、疑似回收站来源")
        self.assertEqual(candidates.filename_hint("mmqrcode12345.png"),"疑似二维码")
        for name in ("IMG_abcd.jpg","image_1234567890123_456.jpg","IMG_20269999.jpg","mmexport12345.jpg"):
            self.assertEqual(candidates.filename_hint(name),"")

    def test_run_model_override(self):
        args=dict(task=1,scheme=self.plan["id"],tagModel="qwen")
        preview=jobs.preview_ai(self.db,args)
        self.assertEqual(preview["scheme"]["model"],"qwen")
        self.assertEqual(preview["tagModel"],"qwen")
        self.assertEqual(schemes.load(self.db,args["scheme"])["model"],"siglip")
        with self.assertRaisesRegex(ValueError,"有效的识别模型"):
            jobs.preview_ai(self.db,dict(args,tagModel="unknown"))
        with patch.object(jobs.download,"large_ready",return_value=False):
            with self.assertRaisesRegex(ValueError,"4B"):
                jobs.preview_ai(self.db,dict(args,tagModel="qwen4"))
        with self.db:
            self.db.execute("INSERT INTO ai_runs(task,config,state) VALUES(1,?,'interrupted')",
                            (schemes.dump(dict(scheme=preview["scheme"])),))
            self.db.execute("INSERT INTO ai_items VALUES(1,1,'queued',NULL),(1,2,'failed',NULL)")
        for mode in ("retry","resume"):
            original=jobs.preview_ai(self.db,{"task":1,mode:1,"tagModel":"siglip"})
            self.assertEqual(original["tagModel"],"qwen")
            self.assertEqual(original["count"],1)

    def test_model_inputs(self):
        sel = candidates.Candidates(self.plan)
        self.assertIn("多视角",sel.prompts())
        self.assertIn("头像",sel.prompts())
        ev=sel.suggest([scores()+[-3 if t!="头像" else -1 for t in sel.prompts()]],
                       dict(model=None,make=None,width=10,height=10),False)
        self.assertFalse(ev["votes"]["角色设定"]["yes"])
        for model in ["qwen","qwen4"]:
            sel=candidates.Candidates(dict(self.plan,model=model))
            prompt=tagging.question(sel.names,sel.conditions)
            self.assertIn("多视角",prompt)
            self.assertIn("头像",prompt)
            self.assertNotIn("新名称",tagging.parse_selection('["狼","新名称"]',sel.names))

    def test_second_opinion_retains_disagreement(self):
        sel = candidates.Candidates(self.plan)
        values = scores()+[-3 if t!="头像" else -11 for t in sel.prompts()]
        row = dict(model=None,make=None,width=24,height=24)
        ev = sel.suggest([values],row,True)
        self.assertTrue(ev["needsTags"])
        sel.refine(ev, {"插画", "狼"})
        result = candidates.result(ev, ["00", "N"])
        self.assertEqual(set(result["matches"]), {"插画", "狼"})
        self.assertTrue(result["conflict"])
        disputed = result["votes"]["角色设定"]
        self.assertTrue(disputed["first"])
        self.assertFalse(disputed["second"])
        self.assertEqual(disputed["score"], -3)
        self.assertFalse(sel.suggest([values],row,False).get("needsTags"))

    def test_reorder_cache_resume(self):
        model=fake()
        model.predict_tags.return_value={"角色设定","插画","狼"}
        model.predict.side_effect=lambda ims,vl=False: ["01","N"] if vl else [
            (scores()+[-2 if p!="头像" else -11 for p in model.extra_prompts],np.ones(2)) for _ in ims]
        def run(**args):
            return engine.execute(self.db,1,model,batch_size=1,total=3,**args)
        def pause(msg):
            if "复判已检查" in msg:
                raise KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            run(scheme=self.plan,progress=pause)
        self.assertEqual([(r["id"],r["resume"],r["failed"]) for r in queries.recognition_runs(self.db)],[(1,1,0)])
        self.assertEqual(self.scalar("select count(*) from suggestions"),1)
        self.plan["labels"].reverse()
        run(resume=1)
        self.assertEqual(queries.recognition_runs(self.db),[])
        self.assertEqual(self.scalar("select count(*) from suggestions where recommended='绘画/设定'"),3)
        self.assertEqual(run(scheme=self.plan)["处理情况"],dict(cached=3))
        self.assertEqual(self.scalar("select count(*) from suggestions where recommended='插画'"),3)
        self.plan["labels"][0]["hint"]="白狼"
        model.predict.side_effect=ValueError("失效")
        self.assertEqual(run(scheme=self.plan)["处理情况"],dict(failed=3))
        self.assertEqual(self.scalar("select count(*) from decisions where state='failed'"),3)
        self.assertEqual(len(candidates.scope(self.db,1,3)),3)
        self.assertEqual(queries.recognition_runs(self.db,1),[])
        self.assertEqual([(r["id"],r["resume"],r["failed"]) for r in queries.recognition_runs(self.db,3)],[(3,0,1)])

from organizer.web import board,queries


class Prepared(Library):
    def setUp(self):
        super().setUp()
        self.upgrade()
        db=self.db
        key=schemes.change(db,preset())["id"]
        with db:
            self.plan=schemes.freeze(db,key)
            db.execute("UPDATE review_settings SET config=?",(json.dumps(self.cfg),))
            db.execute("INSERT INTO ai_runs VALUES(1,1,?,'done',NULL,NULL)",(schemes.dump(dict(scheme=self.plan)),))
            for v in range(1,self.count+1):
                ev=dict(matches=["角色设定","插画","狼"],extras=["Furry"])
                if v==self.count:
                    ev["matches"]=["狼"]
                schemes.publish(db,1,v,self.plan,ev)

    def entry(self,v,**kw):
        b=board.info(self.db,v)
        return dict(dict(version=v,sha256=review.item(self.db,v)["sha256"],stamp=b["stamp"],
                         selected=b["selected"],target=b["target"]),**kw)

    def save(self,*entries,**kw):
        return board.save(self.db,self.folder,dict(revision=self.scalar("SELECT revision FROM review_settings"),
                                                  entries=list(entries),**kw))


class Confirm(Prepared):
    def test_choices(self):
        with self.assertRaises(ValueError):
            self.save(self.entry(1),self.entry(3))
        self.assertFalse(self.scalar("select count(*) from manual_tags"))
        self.save(self.entry(1,target="插画"),self.entry(2,selected=["插画","Furry"],target="插画"))
        self.assertEqual(board.info(self.db,1)["destination"],"插画")
        self.assertEqual(len(review.tags(self.db,1)),3)
        self.assertEqual({t["name"] for t in review.tags(self.db,2)},{"插画","Furry"})
        self.assertFalse(self.scalar("select count(*) from manual_tags where version=1 and present=0"))
        self.assertEqual(candidates.scope(self.db,1),[3])
        with self.assertRaises(ValueError):
            self.save(self.entry(1))
        self.save(self.entry(1,action="reopen"),self.entry(3,action="skip"))
        self.assertIsNone(board.info(self.db,1)["destination"])
        self.assertEqual(board.info(self.db,3)["state"],"skipped")
        self.save(self.entry(3,action="reopen"))
        self.save(self.entry(3,selected=["狼","收藏"],target="收藏",add=[dict(name="收藏",save=True)]))
        self.assertEqual(schemes.load(self.db,2)["labels"][-1]["name"],"收藏")
        self.assertEqual(self.scalar("select count(*) from reviews where version=1"),2)

    def test_group(self):
        self.save(self.entry(1,action="deny",selected=["角色设定"]))
        self.assertEqual(board.info(self.db,1)["target"],"插画")
        f=dict(folder="dir/绘画/设定",board=True,pageSize=10)
        s=self.save(group=True,filter=f,preview=True)
        with self.assertRaises(ValueError):
            self.save(group=True,filter=dict(f,q="002"),digest=s["digest"])
        self.save(group=True,filter=f,digest=s["digest"])
        self.assertEqual(queries.library(self.db,dict(board=True,status="confirmed"))["total"],2)


class FormatScope(Prepared):
    count = 116

    def test_format_scope(self):
        from organizer.web.queries import library
        from organizer.organize import rejections
        db = self.db
        with db:
            db.execute("UPDATE versions SET format=CASE WHEN id<=110 THEN 'RAW' ELSE 'JPEG' END")
            db.execute("UPDATE files SET name=name||CASE WHEN version<=101 THEN '.Cr3' WHEN version<=110 THEN '.ARW' ELSE '.jpg' END")
        f = dict(board=True,pageSize=100,page=1,formats=["CR3","ARW"])
        result = library(db,f)
        self.assertEqual((result["total"],len(result["items"])),(110,10))
        self.assertEqual(library(db,dict(f,formatCounts=True))["counts"],dict(CR3=101,ARW=9,JPEG=6))
        self.assertEqual(library(db,dict(formats=["RAW","CR3"]))["total"],110)
        self.assertEqual(library(db,dict(f,formats=["NEF"]))["total"],0)
        with self.assertRaises(ValueError):
            library(db,dict(formats=["unknown"]))
        self.save(*(self.entry(i,target="插画") for i in (1,2,3)))
        data=dict(action="batch",ids=[4,5],revision=library(db,f)["revision"])
        plan=rejections.marks(db,self.folder,dict(data,preview=True))
        rejections.marks(db,self.folder,dict(data,digest=plan["digest"]))
        request=dict(task="all",filter=f,scheme=self.plan["id"])
        request["plan"]=jobs.preview_ai(db,request)
        self.assertEqual(request["plan"]["count"],105)
        self.save(self.entry(6,target="插画"))
        with self.assertRaisesRegex(ValueError,"重新预览"):
            jobs.Jobs.start_ai(None,db,request)


class CrossPage(Prepared):
    count=103

    def test_pixels_and_cross_page_mark(self):
        from organizer.web.queries import library
        from organizer.organize import rejections
        with self.db:
            self.db.execute("UPDATE versions SET width=100,height=100")
            self.db.execute("UPDATE versions SET width=3000,height=4000 WHERE id=1")
            self.db.execute("UPDATE versions SET width=4000,height=3000 WHERE id=2")
            self.db.execute("UPDATE versions SET width=NULL WHERE id=3")
        f=dict(board=True,pageSize=10,pixels=dict(edge="long",op="lt",value=101))
        result=library(self.db,f)
        self.assertEqual(result["total"],100)
        self.assertEqual(result["items"][0]["width"],100)
        data=dict(action="batch",filter=f,all=True,revision=result["revision"])
        preview=rejections.marks(self.db,self.folder,dict(data,preview=True))
        self.assertEqual(preview["count"],100)
        rejections.marks(self.db,self.folder,dict(data,digest=preview["digest"]))
        self.assertEqual(self.save(allFiltered=True,filter=f,preview=True)["count"],0)
        f["pixels"].update(op="ge",value=4000)
        self.assertEqual(library(self.db,f)["total"],2)
        self.assertEqual(self.save(allFiltered=True,filter=f,preview=True)["count"],2)
        f["pixels"].update(edge="short")
        self.assertEqual(library(self.db,f)["total"],0)
        with self.assertRaises(ValueError):
            rejections.marks(self.db,self.folder,dict(data,digest=preview["digest"]))

    def test_cross(self):
        db=self.db
        with db:
            db.execute("update files set name='outside.png' where version=102")
        f=dict(folder="dir/绘画/设定",board=True,pageSize=10,q="0")
        data=self.save(self.entry(5,target="插画"),group=True,filter=f,preview=True)
        self.assertEqual((data["total"],data["count"],data["pages"]),(101,101,11))
        self.save(self.entry(5,target="插画"),group=True,filter=f,digest=data["digest"])
        self.assertEqual(board.info(db,5)["destination"],"插画")
        self.assertEqual(self.scalar("select count(*) from decisions where state='confirmed'"),101)
        self.assertFalse(self.scalar("select destination from decisions where version=102"))

from organizer.organize import executor,plans


class Move(Prepared):
    def setUp(self):
        super().setUp()
        self.out.mkdir()
        self.auth=plans.Authorizations()
        self.save(self.entry(1),self.entry(2))

    def run_plan(self,action,**opts):
        result=self.auth.preview(self.db,self.folder,dict(action=action,**opts))
        return executor.execute(self.db,self.folder,self.auth.consume(self.db,self.folder,result["token"]))

    def publish_failure(self):
        with self.db:
            self.db.execute("INSERT INTO ai_runs VALUES(2,1,?,'done',NULL,NULL)",(schemes.dump(dict(scheme=self.plan)),))
            schemes.publish(self.db,2,3,self.plan,dict(matches=[],error="识别失败"))
        return Path(review.item(self.db,3)["path"])

    def test_marked_archive(self):
        from organizer.organize import rejections
        batch=dict(action="batch",ids=[1],revision=self.scalar("SELECT revision FROM review_settings"))
        preview=rejections.marks(self.db,self.folder,dict(batch,preview=True))
        rejections.marks(self.db,self.folder,dict(batch,digest=preview["digest"]))
        plan=plans.forward(self.db,self.folder,dict(ids=[1,2]),"move")
        self.assertEqual([item["version"] for item in plan["items"]],[2])
        self.assertIn("已加入待删除组",plan["skipped"])

    def test_failed_archive(self):
        src=self.publish_failure()
        dst=self.out/"识别失败"/src.name
        original=src.read_bytes()
        result=self.run_plan("move",filter=dict(board=True),total=3)
        self.assertEqual(dst.read_bytes(),original)
        self.assertTrue(src.exists())
        self.run_plan("finish",batch=result["batch"])
        self.assertFalse(src.exists())
        self.assertEqual(board.info(self.db,3)["state"],"failed")
        self.run_plan("undo",batch=result["batch"])
        self.assertEqual(src.read_bytes(),original)

    def test_failed_archive_copy(self):
        src=self.publish_failure()
        dst=self.out/"识别失败"/src.name
        dst.parent.mkdir()
        dst.write_bytes(b"existing")
        self.run_plan("copy",filter=dict(board=True,folder="failed"),total=1)
        self.assertEqual(dst.read_bytes(),b"existing")
        self.assertEqual(dst.with_name(src.stem+"_2.png").read_bytes(),src.read_bytes())

    def test_failed_archive_retry(self):
        src=self.publish_failure()
        result=self.run_plan("move",ids=[3])
        with self.db:
            self.db.execute("UPDATE decisions SET state='pending' WHERE version=3")
        with self.assertRaises(ValueError):
            self.run_plan("finish",batch=result["batch"])
        self.assertTrue(src.exists())

    def test_bad_staged_bytes_never_published(self):
        source = self.src/"000.png"
        original = source.read_bytes()
        for action, once in (("copy", False), ("move", False), ("move", True)):
            with self.subTest(action=action, once=once), patch(
                "organizer.organize.winfiles.shutil.copyfileobj",
                side_effect=lambda src, dst, size: dst.write(b"corrupt temporary copy"),
            ):
                result = self.run_plan(action, ids=[1], once=once)
                self.assertEqual(len(result["errors"]), 1)
                self.assertIn("内容校验不一致", result["errors"][0])
                self.assertEqual(source.read_bytes(), original)
                self.assertEqual(list(self.out.rglob("*.png")), [])
                self.assertEqual(self.scalar("SELECT count(*) FROM operations WHERE state!='error'"), 0)
                self.assertEqual(self.scalar("SELECT path FROM files WHERE version=1"), str(source))

    def test_junction_after_preview(self):
        import _winapi
        outside = self.out.parent/"outside"
        outside.mkdir()
        link = self.out/"绘画"
        token = self.auth.preview(self.db, self.folder, dict(action="move", ids=[1], once=True))["token"]
        _winapi.CreateJunction(str(outside), str(link))
        try:
            self.assertTrue(link.is_junction())
            with self.assertRaises(ValueError):
                self.auth.consume(self.db, self.folder, token)
            with self.assertRaises(ValueError):
                self.auth.preview(self.db, self.folder, dict(action="copy", ids=[1]))
            self.assertFalse(list(outside.iterdir()))
            self.assertTrue((self.src/"000.png").is_file())
        finally:
            link.rmdir()

    def test_one_partial_retry(self):
        real=executor.publish
        def publish(source,temp,target,sha):
            if target.name=="001.png":
                raise OSError("test interruption")
            return real(source,temp,target,sha)
        with patch.object(executor,"publish",publish):
            result=self.run_plan("move",ids=[1,2,3],once=True)
        self.assertEqual(len(result["errors"]),1)
        self.assertTrue((self.src/"001.png").exists())
        self.assertFalse((self.src/"000.png").exists())
        self.assertTrue((self.src/"002.png").exists())
        op=self.scalar("select id from operations where state='error'")
        self.run_plan("move",retry=op)
        self.assertTrue((self.src/"001.png").exists())
        self.assertEqual(self.scalar("select count(*) from operations where state='ready'"),1)
        self.run_plan("undo",batch=result["batch"])
        self.assertTrue((self.src/"000.png").exists())

    def test_registered_rescan(self):
        with patch.object(executor,"dispose",side_effect=PermissionError("busy")):
            result=self.run_plan("move",ids=[1],once=True)
        self.assertEqual(len(result["errors"]),1)
        op=self.scalar("select id from operations where state='registered'")
        scan.run(self.db,self.cfg,progress=lambda _:None)
        self.assertEqual(self.scalar("select count(*) from files"),3)
        self.run_plan("recheck",id=op)
        self.assertTrue((self.src/"000.png").exists())
        self.run_plan("finish",id=op)
        self.assertFalse((self.src/"000.png").exists())
        self.run_plan("undo",id=op)
        self.assertTrue((self.src/"000.png").exists())

    def test_reopen_blocks_both_steps(self):
        token=self.auth.preview(self.db,self.folder,dict(action="move",ids=[1],once=True))["token"]
        self.save(self.entry(1,action="reopen"))
        with self.assertRaises(ValueError):
            self.auth.consume(self.db,self.folder,token)
        result=self.run_plan("move",ids=[2])
        self.save(self.entry(2,action="reopen"))
        with self.assertRaises(ValueError):
            self.run_plan("finish",batch=result["batch"])
        self.assertEqual(len(list(self.src.iterdir())),3)

class Exports(Prepared):
    def test_report(self):
        import csv
        from organizer.ai import report,exports
        db=self.db
        with db:
            db.execute("INSERT INTO ai_items SELECT 1,version,'pending',NULL FROM files")
            db.execute("INSERT INTO errors(task,path,stage,kind,reason) VALUES(1,'bad.dng','read','error','<坏图>')")
        self.save(self.entry(1,target="插画"),self.entry(2,action="skip"))
        path=report.write(db,1,self.folder)
        html=path.read_text(encoding="utf8")
        self.assertEqual(html.count("data:image/jpeg;base64,"),3)
        self.assertNotIn("GPS",html)
        self.assertIn("RAW 解码失败 · 1",html)
        self.assertIn("&lt;坏图&gt;",html)
        with path.with_suffix(".csv").open(encoding="utf-8-sig") as f:
            rows=list(csv.DictReader(f))
        self.assertEqual(list(rows[0]),exports.FIELDS)
        self.assertEqual(len(exports.FIELDS),15)
        self.assertEqual({r["review_status"] for r in rows},{"待补选","已跳过","已确认"})
        r=next(x for x in rows if x["confirmed_destination"])
        self.assertEqual((r["suggested_destination"],r["confirmed_destination"]),("绘画/设定","插画"))
        self.assertEqual(json.loads(r["extra_suggestions"]),["Furry"])
        self.assertNotIn("Furry",json.loads(r["tags"]))

    def test_metrics_and_protection(self):
        from organizer.validation.scheme_metrics import evaluate
        self.save(self.entry(1))
        with self.assertRaisesRegex(ValueError,"重审"):
            review.apply(self.db,self.folder,dict(revision=2,action="delete",tag=self.plan["labels"][0]["id"]))
        keys=[r[0] for r in self.db.execute("select sha256 from versions order by id")]
        report=evaluate(self.db,1,{keys[0]:["狼","Furry"],keys[2]:[]})
        self.assertEqual(report["labels"]["狼"]["precision"],.5)
        self.assertEqual(report["labels"]["Furry"]["false_positive"],1)
        self.assertEqual(report["labels"]["角色设定"]["kind"],"自定义")
        self.assertIsNone(evaluate(self.db,1,{})["labels"]["Furry"]["precision"])
