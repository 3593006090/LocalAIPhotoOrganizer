import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock,MagicMock,patch

import numpy as np
from PIL import Image

from organizer import scan,storage
from organizer.ai import calibration,engine,models,repository as repo,rules,report,tagging

ROOT=Path(__file__).resolve().parents[1]


def preview_dng():
    """Classic TIFF/DNG with a JPEG preview in a SubIFD, no decodable sensor data."""
    import io
    import struct
    jpeg=io.BytesIO()
    Image.new("RGB",(640,480),"red").save(jpeg,"JPEG")
    data=jpeg.getvalue()
    def directory(entries):
        return (struct.pack("<H",len(entries))+
                b"".join(struct.pack("<HHII",*e) for e in entries)+bytes(4))
    return (b"II*\0\x08\0\0\0"+
            directory([(330,4,1,38),(50706,1,4,0x0401)])+
            directory([(259,3,1,7),(273,4,1,80),(279,4,1,len(data))])+data)


def scores(label="01",furry=-5):
    values=[-14.]*len(rules.PROMPTS)
    values[list(rules.CLASSES).index(label)]=-6.
    values[5]=-8.+furry
    values[8]=-8.
    return values


def fake():
    model=Mock(budget=0)
    model.predict.side_effect=lambda ims,vl=False: ["01","N"] if vl else [
        (scores(),np.array([3.,4.])) for _ in ims]
    return model


class RuleTests(unittest.TestCase):
    row=dict(width=120,height=100,model=None,make=None,capture_time=None)

    def test_dng_retry_and_invalid_preview(self):
        import io
        from organizer.ai import frames
        row=dict(path="old.dng",format="RAW",preview="libraw")
        data=preview_dng()
        self.assertEqual(frames.decode(row,data,edge=160)[0].size,(160,120))
        with self.assertRaisesRegex(ValueError,"DNG"):
            frames.decode(row,data[:-100])
        rgb=io.BytesIO()
        Image.new("RGB",(120,90),"green").save(rgb,"TIFF",tiffinfo={254:1,50706:b"\1\4\0\0"})
        self.assertEqual(frames.decode(row,rgb.getvalue())[0].getpixel((0,0)),(0,128,0))

    def test_bounded_prefetch_order_and_close(self):
        from threading import Event
        from unittest.mock import patch
        from organizer.ai import prefetch
        ready=Event()
        submitted=[]

        def read(row):
            if row==1:
                ready.set()
            return [row]

        def source():
            for i in range(100):
                submitted.append(i)
                yield i,None

        with patch.object(prefetch.frames,"read",read):
            groups=prefetch.batches(source(),1)
            try:
                first,=next(groups)
                self.assertTrue(ready.wait(3))
                self.assertEqual(first[2].result(),[0])
                self.assertEqual(submitted,[0,1])
            finally:
                groups.close()
            self.assertEqual(submitted,[0,1])

    def test_categories_and_furry(self):
        for code in rules.CLASSES:
            result=rules.suggest([scores(code,4)],self.row)
            self.assertEqual(result["primary"],code)
            self.assertEqual(result["tags"]["Furry"][0],"Y")
        for index in range(8,13):
            raw=scores(furry=3)
            raw[index]=0
            self.assertEqual(rules.suggest([raw],self.row)["tags"]["Furry"][0],"N")

    def test_priority_and_review(self):
        raw=scores("02",0)
        raw[0]=-6.2
        ev=rules.suggest([raw],self.row)
        self.assertEqual(ev["primary"],"04")
        self.assertIn("兽人边界",ev["reasons"])
        main,tags,_=rules.combine(ev,["01","Y"])
        self.assertIsNone(main)
        self.assertEqual(tags["Furry"][0],"U")
        self.assertIsNone(rules.combine(rules.suggest([scores()],self.row,True),["01","N"])[0])

    def test_close_primary_needs_independent_support(self):
        raw=scores("03")
        raw[1]=-6.3
        ev=rules.suggest([raw],self.row)
        self.assertEqual(ev["primary"],"01")
        self.assertEqual(rules.combine(ev,["03","N"])[0],"03")
        self.assertIsNone(rules.combine(ev,["02","N"])[0])
        raw[1]=-6
        self.assertIsNone(rules.combine(rules.suggest([raw],self.row),["03","N"])[0])
        raw[1],raw[3]=-13.3,-13
        self.assertIsNone(rules.combine(rules.suggest([raw],self.row),["03","N"])[0])

    def test_conflicting_frame_tag_does_not_inherit_majority(self):
        a,b=scores(),scores()
        i=len(a)-2*len(rules.TAGS)
        a[i],b[i]=-4,-16
        ev=rules.suggest([a,a,b],self.row)
        self.assertEqual(ev["disputed"],["人物"])
        main,tags,_=rules.combine(ev)
        self.assertEqual((main,tags["人物"][0],tags["Furry"][0]),("01","U","N"))

    def test_restricted_output(self):
        self.assertEqual(rules.parse("插画 兽人"),["03","Y"])
        self.assertEqual(rules.parse("插画，非兽人。"),["03","N"])
        self.assertEqual(rules.parse_codes("C Y"),["03","Y"])
        self.assertEqual(rules.parse_codes("UU"),["00","U"])
        for invalid in ["YY","CY ABC","UNN",""]:
            with self.assertRaises(ValueError):
                rules.parse_codes(invalid)
        with self.assertRaises(ValueError):
            rules.parse("插画 兽人 任意文本")

    def test_tag_vocabulary_is_bounded_and_output_restricted(self):
        names=["食物","披萨"]
        self.assertEqual(tagging.parse_selection('["食物","未知"]',names),{"食物"})
        self.assertEqual(tagging.parse_selection('```json\n["披萨","食物"]\n```',names),set(names))
        for bad in ('["未知"]','"食物"','["食物",1]','{}','[]解释'):
            with self.assertRaises(ValueError):
                tagging.parse_selection(bad,names)
        model=models.Models.__new__(models.Models)
        model.predict=Mock(side_effect=lambda images,vl:{vl[0]})
        self.assertEqual(model.predict_tags([None],list(map(str,range(33)))),{"0","16","32"})
        self.assertNotIn("<|",tagging.question(["<|image_pad|>"]))

    def test_person_boundary_needs_agreement(self):
        values=scores("03",4)
        values[len(rules.CLASSES)+len(rules.FURRY)+len(rules.NEGATIVE)]=0
        evidence=rules.suggest([values],self.row)
        self.assertIn("人物与兽人需区分",evidence["reasons"])
        for tag,want in (("Y","Y"),("N","U"),("U","U")):
            main,tags,_=rules.combine(evidence,["03",tag])
            self.assertEqual((main,tags["Furry"][0]),("03",want))

    def test_constrained_retry_once(self):
        model=models.Models.__new__(models.Models)
        model.model=MagicMock()
        model.processor=MagicMock()
        model.format_retries=0
        model.processor.batch_decode.side_effect=[["bad"],["CN"],["bad"],["invalid"]]
        self.assertEqual(model.classify([None],"cpu",True),["03","N"])
        with self.assertRaises(ValueError):
            model.classify([None],"cpu",False)
        self.assertEqual(model.format_retries,2)
        self.assertEqual(model.model.generate.call_count,4)

    def test_calibration(self):
        groups,table=calibration.fit([(str(i),"tag:Furry",3.5,True) for i in range(100)])
        self.assertNotIn(("main:01",3),table)
        with self.assertRaises(ValueError):
            calibration.evaluate((groups,table),[("1","tag:Furry",3.4,True)])
        metrics=calibration.evaluate((groups,table),[("test","tag:Furry",3.1,True),
                                                     ("other","main:01",3.2,True)])
        self.assertEqual(metrics["tag:Furry"]["precision"],1)
        self.assertIsNone(metrics["main:01"]["precision"])

    def test_oom_reduction_and_cpu(self):
        model=models.Models.__new__(models.Models)
        model.devices=set()
        model.peak=0
        model.budget=5300
        model.torch=Mock()
        model.torch.cuda.mem_get_info.return_value=(6000*2**20,8000*2**20)
        model.torch.cuda.memory_reserved.return_value=0
        model.torch.cuda.OutOfMemoryError=MemoryError
        model.release=Mock()
        model.infer=Mock(side_effect=lambda ims,vl,device: ims if device=="cpu" else
                         (_ for _ in ()).throw(MemoryError()))
        self.assertEqual(model.predict([1,2,3]),[1,2,3])
        self.assertEqual(model.devices,{"cpu"})

    def test_pair_oom_disables_pair_before_retry(self):
        model=models.Models.__new__(models.Models)
        model.budget=5300
        model.torch=Mock()
        cuda=model.torch.cuda
        cuda.mem_get_info.return_value=(6000*2**20,8000*2**20)
        cuda.memory_reserved.return_value=0
        cuda.OutOfMemoryError=MemoryError
        model.release=Mock()
        model.infer=Mock(side_effect=MemoryError)
        with self.assertRaisesRegex(ValueError,"切换单张"):
            model.predict_group([([1],True),([2],False)])
        self.assertTrue(model.group_disabled)
        model.release.assert_called_once()

    def test_separate_pair_prompts(self):
        model=models.Models.__new__(models.Models)
        model.model=MagicMock()
        model.processor=MagicMock()
        model.processor.batch_decode.return_value=["插画 兽人","照片 非兽人"]
        model.load=Mock()
        model.torch=MagicMock()
        result=model.infer([([1],True),([2],False)],"group","cuda")
        self.assertEqual(result,[["03","Y"],["01","N"]])
        call=model.processor.apply_chat_template.call_args
        self.assertNotIn("padding",call.kwargs)
        self.assertTrue(call.kwargs["processor_kwargs"]["padding"])
        chats=call.args[0]
        self.assertEqual([chat[0]["content"][0]["image"] for chat in chats],[1,2])
        self.assertIn(rules.BOUNDARY,chats[0][0]["content"][1]["text"])
        self.assertNotIn(rules.BOUNDARY,chats[1][0]["content"][1]["text"])


class Integration(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name)
        root=self.base/"samples"
        root.mkdir()
        self.path=root/"a.png"
        im=Image.new("RGB",(32,32))
        im.putpixel((2,2),(255,0,0))
        im.save(self.path)
        Image.new("RGB",(24,24)).save(root/"b.png")
        self.folder=self.base/"db"
        self.db=self.enterContext(storage.database(self.folder))
        scan.run(self.db,scan.plan([root],[],self.base/"out",self.folder),progress=lambda _:None)
        self.backup=repo.upgrade(self.db,self.folder)

    def execute(self,model):
        return engine.execute(self.db,1,model,progress=lambda _:None)

    def test_custom_tags_invalidate_cache_and_keep_identity(self):
        from organizer.web import review,queries
        review.upgrade(self.db,self.folder)
        review.views(self.db)
        self.execute(fake())
        with self.db:
            tag=review.manage(self.db,"create",dict(name="食物"),"t")
        self.assertEqual(repo.indexed_tasks(self.db)[0]["pending"],2)
        model=fake()
        model.predict.side_effect=lambda ims,vl=False: ["01","N"] if vl else [
            (scores()+[-4,-6],np.ones(2)) for _ in ims]
        self.assertEqual(self.execute(model)["处理情况"],{"pending":2})
        self.assertIn("食物",model.extra_prompts)
        self.assertEqual([t["id"] for t in review.tags(self.db,1)],[tag])
        self.assertFalse(review.tags(self.db,2))  # flat image
        self.assertIn("食物",[t["name"] for t in queries.detail(self.db,1)["predictions"]])
        self.assertEqual(self.execute(fake())["处理情况"],{"cached":2})
        with self.db:
            review.manage(self.db,"rename",dict(tag=tag,name="早餐"),"t")
        self.assertEqual(self.execute(model)["处理情况"],{"pending":2})
        self.assertIn("早餐",model.extra_prompts)
        with self.db:
            review.manage(self.db,"delete",dict(tag=tag),"t")
        self.assertEqual(self.execute(fake())["处理情况"],{"pending":2})
        self.assertFalse(self.db.execute("SELECT 1 FROM image_tags WHERE tag=?",(tag,)).fetchone())

    def test_qwen_switch_force_and_manual_overlays(self):
        from organizer.web import review,jobs
        review.upgrade(self.db,self.folder)
        review.views(self.db)
        with self.db:
            food=review.manage(self.db,"create",dict(name="食物"),"t")
            pet=review.manage(self.db,"create",dict(name="宠物"),"t")
            role=review.manage(self.db,"create",dict(name="角色"),"t")
            self.db.execute("INSERT INTO oc_groups(name,tag) VALUES('角色',?)",(role,))
            self.db.execute("INSERT INTO manual_tags VALUES(1,?,0)",(food,))
            self.db.execute("INSERT INTO manual_tags VALUES(1,?,1)",(pet,))
            self.db.execute("INSERT INTO review_state(version,category,confirmed) VALUES(1,'03',1)")
        model=fake()
        model.predict_tags.return_value={"食物","风景"}
        def run(**kw):
            return engine.execute(self.db,1,model,tag_model="qwen",progress=lambda _:None,**kw)["处理情况"]
        self.assertEqual(run(),{"pending":2})
        self.assertEqual(model.predict_tags.call_count,2)
        self.assertEqual(model.predict_tags.call_args.args[1],list(rules.TAGS)+["食物","宠物"])
        self.assertEqual({t["name"] for t in review.tags(self.db,1)},{"风景","宠物"})
        self.assertEqual(run(),{"cached":2})
        self.assertEqual(model.predict_tags.call_count,2)
        self.assertEqual(jobs.ai_tasks(self.db,dict(tagModel="qwen"))["tasks"][0]["pending"],0)
        self.assertEqual(jobs.ai_tasks(self.db,dict(tagModel="siglip"))["tasks"][0]["pending"],2)
        model.predict_tags.return_value={"食物"}
        self.assertEqual(run(force=True),{"pending":2})
        self.assertEqual(model.predict_tags.call_count,4)
        self.assertEqual(review.snapshot(self.db,1),dict(tags=["宠物"],status="confirmed",category="03"))
        self.assertEqual(run(use_custom=False),{"pending":2})
        self.assertEqual(model.predict_tags.call_args.args[1],list(rules.TAGS))
        for bad in (dict(tagModel="other"),dict(force=1),dict(useCustom="false")):
            with self.assertRaises(ValueError):
                jobs.preview_ai(self.db,dict(task=1,**bad))

    def test_select_only_food_batch_and_cache(self):
        from organizer.web import review,jobs
        review.upgrade(self.db,self.folder)
        review.views(self.db)
        with self.db:
            food=review.manage(self.db,"create",dict(name="食物"),"t")
            drink=review.manage(self.db,"create",dict(name="饮料"),"t")
        omit=[*tagging.BUILTINS,str(drink)]
        plan=jobs.preview_ai(self.db,dict(task=1,tagModel="qwen",omitTags=omit))
        self.assertEqual(plan["examples"],["食物"])
        with self.assertRaises(ValueError):
            jobs.preview_ai(self.db,dict(task=1,omitTags=omit+[str(food)]))
        with self.assertRaises(ValueError):
            jobs.preview_ai(self.db,dict(task=1,revision=-1))
        model=fake()
        model.group_disabled=False
        model.predict_tag_batch.return_value=[{"食物"},set()]
        def run(omit):
            return engine.execute(self.db,1,model,tag_model="qwen",omit=omit,progress=lambda _:None)["处理情况"]
        self.assertEqual(run(omit),{"pending":2})
        self.assertEqual(model.predict_tag_batch.call_args.args[1],["食物"])
        self.assertEqual([r["id"] for r in review.tags(self.db,1)],[food])
        self.assertEqual(run(omit),{"cached":2})
        self.assertEqual(run([*tagging.BUILTINS,str(food)]),{"pending":2})
        self.assertEqual(model.predict_tag_batch.call_args.args[1],["饮料"])
        self.assertFalse(review.tags(self.db,1))
        model.predict_tag_batch.side_effect=ValueError("bad group")
        model.predict_tags.return_value={"食物"}
        self.assertEqual(run(omit),{"pending":2})
        self.assertEqual(model.predict_tags.call_count,2)

    def test_quantized_option_requires_installation(self):
        from organizer.web import jobs,review
        review.upgrade(self.db,self.folder)
        with patch("organizer.ai.download.large_ready",return_value=False):
            with self.assertRaisesRegex(ValueError,"install_qwen4"):
                jobs.ai_plan(self.db,1,tag_model="qwen4")
        self.assertNotEqual(tagging.snapshot(self.db,"qwen").key,tagging.snapshot(self.db,"qwen4").key)

    def test_incomplete_qwen_selection_resumes(self):
        from organizer.web import review
        review.upgrade(self.db,self.folder)
        model=fake()
        model.predict_tags.side_effect=[ValueError("格式错误"),set()]
        def run():
            return engine.execute(self.db,1,model,tag_model="qwen",progress=lambda _:None)["处理情况"]
        self.assertEqual(run(),{"review":1,"pending":1})
        selection=tagging.snapshot(self.db,"qwen")
        self.assertEqual(repo.indexed_tasks(self.db,selection)[0]["pending"],1)
        model.predict_tags.side_effect=[{"人物"}]
        model.predict.reset_mock()
        self.assertEqual(run(),{"cached":1,"pending":1})
        model.predict.assert_not_called()
        self.assertEqual(run(),{"cached":2})

    def test_previous_stills_reuse_evidence_and_preserve_old_result(self):
        raw=scores("03")
        raw[1]=-6.3
        ev=rules.suggest([raw],next(iter(repo.images(self.db,1))))
        with self.db,patch.object(repo,"PIPELINE",models.PREVIOUS_PIPELINE):
            self.db.execute("INSERT INTO ai_runs VALUES(1,1,'{}','done',NULL,NULL)")
            for version in (1,2):
                repo.save(self.db,1,version,ev,np.ones(3),["03","N"])
            self.db.execute("UPDATE ai_predictions SET candidate=NULL")
        model=fake()
        self.execute(model)
        model.predict.assert_not_called()
        rows=dict(self.db.execute("SELECT pipeline,candidate FROM ai_predictions WHERE version=1"))
        self.assertEqual(rows,{models.PREVIOUS_PIPELINE:None,models.PIPELINE:"03"})

    def test_low_usage_profile_and_cached_file_verification(self):
        from organizer.web import jobs,review
        review.upgrade(self.db,self.folder)
        plan=jobs.ai_plan(self.db,1,None,True)
        self.assertEqual(plan["count"],2)
        with self.assertRaises(ValueError):
            jobs.Jobs(self.folder).start_ai(self.db,dict(task=1,plan=plan))
        with self.assertRaises(ValueError):
            jobs.ai_plan(self.db,1,None,"false")
        model=fake()
        model.predict.side_effect=[[(scores(furry=0),np.ones(3))]*2,["01","N"],["01","N"]]
        report=engine.execute(self.db,1,model,batch_size=2,low_usage=True,progress=lambda _:None)
        self.assertEqual(report["处理情况"],{"pending":2})
        model.predict_group.assert_not_called()
        config=json.loads(self.db.execute("SELECT config FROM ai_runs").fetchone()[0])
        self.assertTrue(config["low_usage"])
        with patch.object(Path,"read_bytes",side_effect=AssertionError("缓存校验不应整张载入")):
            self.assertEqual(self.execute(fake())["处理情况"],{"cached":2})
        with self.db:
            self.db.execute("UPDATE files SET sha256='bad' WHERE version=1")
        self.assertEqual(self.execute(fake())["处理情况"],{"cached":1,"failed":1})

    def test_index_batches_and_cached_versions(self):
        from organizer.web import jobs,review
        review.upgrade(self.db,self.folder)
        review.views(self.db)
        with self.assertRaisesRegex(ValueError,"已分开"):
            jobs.plan(self.folder,dict(analyse=True))
        task,=repo.indexed_tasks(self.db)
        self.assertEqual((task["task"],task["total"],task["pending"]),(1,2,2))
        self.execute(fake())
        self.assertEqual(repo.indexed_tasks(self.db)[0]["pending"],0)
        Image.new("RGB",(32,24)).save(self.path.parent/"new.png")
        scan.run(self.db,repo.select_task(self.db,1),progress=lambda _:None)
        task,=repo.indexed_tasks(self.db)
        self.assertEqual((task["task"],task["total"],task["pending"]),(2,3,1))
        review.apply(self.db,self.folder,dict(action="ignore",ids=[1],revision=0))
        review.apply(self.db,self.folder,dict(action="exclude",ids=[2],revision=1))
        task,=repo.indexed_tasks(self.db)
        self.assertEqual(task["total"],jobs.ai_plan(self.db,2)["count"])
        self.assertEqual((task["total"],task["pending"]),(1,1))
        with self.db:
            self.db.execute("UPDATE tasks SET state='paused' WHERE id=2")
        self.assertEqual(repo.indexed_tasks(self.db),[])

    def test_upgrade_cache_and_routing(self):
        backup=sqlite3.connect(self.backup)
        self.addCleanup(backup.close)
        self.assertEqual(backup.execute("PRAGMA user_version").fetchone()[0],1)
        self.assertEqual(backup.execute("SELECT count(*) FROM files").fetchone()[0],2)
        self.assertIsNone(repo.upgrade(self.db,self.folder))
        model=fake()
        self.assertEqual(self.execute(model)["处理情况"],{"pending":2})
        self.assertEqual(model.predict.call_count,2)
        self.assertEqual(self.execute(model)["处理情况"],{"cached":2})
        self.assertEqual(model.predict.call_count,2)
        self.assertEqual(self.db.execute("SELECT count(*) FROM features").fetchone()[0],2)
        self.assertEqual(self.db.execute("SELECT count(confidence) FROM image_tags").fetchone()[0],0)
        self.assertFalse(self.db.execute("PRAGMA foreign_key_check").fetchall())
        output=report.write(self.db,1,self.folder).read_text(encoding="utf8")
        self.assertIn("a.png",output)
        self.assertIn("待确认",output)

    def test_report_survives_rescan(self):
        self.execute(fake())
        original=report.write(self.db,1,self.folder)
        before=original.read_bytes()
        Image.new("RGB",(53,41)).save(self.path)
        scan.run(self.db,repo.select_task(self.db,1),progress=lambda _:None)
        output=report.write(self.db,1,self.folder).read_text(encoding="utf8")
        self.assertEqual(output.count("<tr><td>"),2)
        self.assertIn("a.png",output)
        self.assertIn("旧版本",output)
        self.assertEqual(original.read_bytes(),before)

    def test_report_empty_failure_reason(self):
        model=fake()
        model.predict.side_effect=RuntimeError()
        self.execute(model)
        output=report.write(self.db,1,self.folder).read_text(encoding="utf8")
        self.assertEqual(output.count("处理失败"),2)
        self.assertIn("RuntimeError",output)
        with self.db:
            self.db.execute("UPDATE ai_items SET reason='' WHERE run=1")
        legacy=report.write(self.db,1,self.folder).read_text(encoding="utf8")
        self.assertEqual(legacy.count("未记录异常详情"),2)

    def test_mixed_report_after_retry_and_rescan(self):
        from organizer.web import review,queries
        review.upgrade(self.db,self.folder)
        model=fake()
        model.predict.side_effect=[[(scores(),np.ones(3))]*2,RuntimeError("error")]
        self.assertEqual(self.execute(model)["处理情况"],{"pending":1,"failed":1})
        engine.execute(self.db,1,fake(),retry=1,progress=lambda _:None)
        self.assertEqual(self.execute(fake())["处理情况"],{"cached":2})
        Image.new("RGB",(35,33)).save(self.path)
        scan.run(self.db,repo.select_task(self.db,1),progress=lambda _:None)
        with self.db:
            self.db.execute("UPDATE ai_items SET reason=NULL WHERE run=1 AND state='failed'")
        runs={r["id"]:r for r in queries.reports(self.db)["runs"]}
        for run,total,errors,classes in [(1,2,1,{"照片":1}),(2,1,0,{"未确定":1}),
                                         (3,2,0,{"照片":1,"未确定":1})]:
            stats=queries.report(self.db,dict(id=run,type="ai"))
            self.assertEqual((runs[run]["total"],runs[run]["errors"]),(total,errors))
            self.assertEqual(len(stats["errors"]),errors)
            self.assertEqual(stats["classes"],classes)
            output=report.write(self.db,run,self.folder).read_text(encoding="utf8")
            self.assertEqual(output.count("<tr><td>"),total)
            self.assertIn(f"共 {total} 张 · 异常 {errors} 张",output)
            if errors:
                self.assertEqual(stats["errors"][0]["reason"],"未记录异常详情")
                self.assertEqual(stats["errors"][0]["state"],"failed")
                self.assertIn("旧版本",output)
                self.assertIn("处理失败",output)

    def test_file_change_during_second_pass_is_retryable_failure(self):
        model=fake()
        predict=model.predict.side_effect
        def change(images,vl=False):
            if vl:
                (self.path.parent/"b.png").write_bytes(b"changed")
            return predict(images,vl)
        model.predict.side_effect=change
        result=self.execute(model)
        self.assertEqual(result["处理情况"],{"pending":1,"failed":1})
        self.assertIn("重新扫描",result["异常"][0]["reason"])
        self.assertEqual(repo.image_count(self.db,1,retry=1),1)

    def test_later_retry_does_not_rewrite_review(self):
        model=fake()
        # Force the non-flat sample into the second pass as well.
        model.predict.side_effect=[[(scores(furry=0),np.ones(3))]*2,
                                   ValueError("invalid"),ValueError("invalid")]
        self.execute(model)
        before=repo.results(self.db,1)["主类建议"]
        self.assertEqual(before,{"未确定":2})
        self.execute(fake())
        self.assertEqual(repo.results(self.db,1)["主类建议"],before)
        output=report.write(self.db,1,self.folder).read_text(encoding="utf8")
        self.assertNotIn("<td>照片</td>",output)

    def test_changed_file(self):
        self.path.write_bytes(b"changed")
        self.assertEqual(self.execute(fake())["处理情况"],{"failed":1,"pending":1})

    def test_pair_failure_isolated_and_progress(self):
        class PairModel:
            budget=5300
            last_device="GPU · test"
            release=Mock()
            predict_group=Mock(side_effect=ValueError("invalid"))
            predict=Mock(side_effect=[[(scores(),np.ones(3))]*2,
                                      ValueError("invalid"),["01","N"]])

        Image.new("RGB",(32,32)).save(self.path)
        scan.run(self.db,repo.select_task(self.db,1),progress=lambda _:None)
        messages=[]
        report=engine.execute(self.db,2,PairModel(),progress=messages.append)
        PairModel.predict_group.assert_called_once()
        self.assertEqual(report["处理情况"],{"review":1,"pending":1})
        self.assertIn("单张 · GPU · test",messages[-1])

    def test_interrupt_then_resume(self):
        def stop(_):
            raise KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):
            engine.execute(self.db,1,fake(),batch_size=1,progress=stop)
        self.assertEqual(self.db.execute("SELECT state FROM ai_runs").fetchone()[0],"interrupted")
        self.assertEqual(self.execute(fake())["处理情况"],{"cached":1,"pending":1})

    def test_dng_subifd_tagging(self):
        from organizer.ai import frames
        from organizer.web.queries import render_preview
        root=self.path.parent
        path=root/"测试.DNG"
        data=preview_dng()
        path.write_bytes(data)
        scan.run(self.db,scan.plan([root],[],self.base/"out",self.folder),progress=lambda _:None)
        rows=[r for r in repo.images(self.db,2) if r["name"]==path.name]
        self.assertEqual(len(rows),1)
        row=rows[0]
        self.assertEqual(row["format"],"RAW")
        self.assertEqual(frames.read(row)[0].size,(448,336))
        self.assertTrue(render_preview(row,data).startswith(b"\xff\xd8"))
        engine.execute(self.db,2,fake(),progress=lambda _:None)
        self.assertTrue(self.db.execute("SELECT 1 FROM image_tags WHERE version=?",
                                        (row["version"],)).fetchone())
        version=row["version"]
        with self.db:
            self.db.execute("UPDATE ai_predictions SET evidence=json_remove(evidence,'$.rawDecoder') WHERE version=?", (version,))
            self.db.execute("UPDATE features SET vector=zeroblob(length(vector)) WHERE version=?", (version,))
        engine.execute(self.db,2,fake(),progress=lambda _:None)
        self.assertTrue(self.db.execute("SELECT json_extract(evidence,'$.rawDecoder') FROM ai_predictions WHERE version=?", (version,)).fetchone()[0])
        self.assertTrue(any(self.db.execute("SELECT vector FROM features WHERE version=?", (version,)).fetchone()[0]))
        self.assertEqual(path.read_bytes(),data)

    def test_raw_and_gif(self):
        import shutil
        from organizer.ai import frames
        root=self.path.parent
        shutil.copyfile(ROOT/"rawpy-main/test/RAW_CANON_5DMARK2_PREPROD.CR2",root/"raw.CR2")
        ims=[Image.new("RGB",(16,16),(i*40,0,0)) for i in range(5)]
        ims[0].save(root/"x.gif",save_all=True,append_images=ims[1:])
        scan.run(self.db,scan.plan([root],[],self.base/"out",self.folder),progress=lambda _:None)
        samples={r["format"]:r for r in repo.images(self.db,2)}
        self.assertEqual([im.getpixel((0,0))[0] for im in frames.read(samples["GIF"])],[0,80,160])
        self.assertLessEqual(max(frames.read(samples["RAW"])[0].size),448)

    def test_retry_second(self):
        model=fake()
        model.predict.side_effect=[[(scores(),np.ones(3))]*2,ValueError("invalid")]
        self.assertEqual(self.execute(model)["处理情况"]["review"],1)
        retry=fake()
        self.assertEqual(self.execute(retry)["处理情况"],{"cached":1,"pending":1})
        self.assertEqual(retry.predict.call_count,1)

    def test_retry_failed_only(self):
        from organizer.web import jobs,review
        review.upgrade(self.db,self.folder)
        model=fake()
        model.predict.side_effect=[[(scores(),np.ones(3))]*2,RuntimeError("interrupted")]
        self.assertEqual(self.execute(model)["处理情况"],{"pending":1,"failed":1})
        plan=jobs.ai_plan(self.db,1,1)
        self.assertEqual(plan["count"],1)
        with self.assertRaises(ValueError):
            jobs.Jobs(self.folder).start_ai(self.db,dict(task=1,retry=1,plan={**plan,"count":2}))
        result=engine.execute(self.db,1,fake(),retry=1,progress=lambda _:None)
        self.assertEqual(result["处理情况"],{"pending":1})
        with self.assertRaises(ValueError):
            jobs.ai_plan(self.db,1,2)
