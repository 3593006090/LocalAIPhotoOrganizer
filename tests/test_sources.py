import unittest
from unittest.mock import patch

from test_ai import scores, fake
from test_v2 import Library, preset
from organizer import sources, schemes
from organizer.web import queries, source_panel, jobs
from organizer.ai import candidates, repository, engine
import numpy as np


class Evidence(unittest.TestCase):
    def test_profile(self):
        profile=sources.source_profile
        self.assertEqual([profile(row)["meta"] for row in ({},dict(status="error"),
            dict(status="absent"),dict(status="ok",orientation=1))],
            ["未读取","读取异常","未读到支持字段","仅部分字段"])
        row=dict(status="ok",make=" ＳＯＮＹ ",model="  ILCE-7M4 ",capture_time="2025:02:29 10:00:00")
        self.assertEqual(profile(row)["device"],"独立相机")
        self.assertEqual(profile(row)["capture_strength"],"弱")
        row.update(model="XQ-CT72",format="RAW",lens="Lens",name="Screenshot.png")
        self.assertEqual(profile(row)["device"],"手机")
        self.assertTrue(profile(row)["conflicts"])
        self.assertEqual(profile(row,{"sony · xq-ct72":"其他"})["device"],"其他")
        self.assertEqual(profile(dict(row,model="other"))["device"],"未知")

    def test_modes(self):
        row=dict(width=30,height=80,make="M",model="A",lens="L",capture_time=None,status="ok")
        scheme=dict(model="siglip",labels=[dict(id=1,name="自定义")],roles={"1":"实拍"})
        def predict(mode,value=-8.7,**kwargs):
            sel=candidates.Candidates(dict(scheme,sourceMode=mode))
            return sel.suggest([scores()+[value]*len(sel.prompts())],dict(row,**kwargs),False)
        self.assertEqual(predict("legacy")["votes"],predict("display")["votes"])
        self.assertEqual(predict("visual")["votes"],predict("assist",status="absent")["votes"])
        corrected=predict("assist")
        self.assertFalse(corrected["visualVotes"]["自定义"]["yes"])
        self.assertTrue(corrected["votes"]["自定义"]["yes"])
        self.assertIn("choice_changed",corrected["sourceConflicts"])
        self.assertFalse(predict("assist",-9)["adjustments"])
        self.assertFalse(predict("assist",name="截图.png")["adjustments"])
        scheme["roles"]["1"]="插画"
        self.assertIn("capture_visual",predict("assist",-3)["sourceConflicts"])
        for role in ("实拍","聊天界面","插画"):
            scheme["roles"]["1"]=role
            self.assertEqual(predict("assist",-3,status="absent")["visual"],role)

    def test_segments(self):
        rows={i:dict(model="A",clock=f"2027-01-01T11:{i:02d}:00",offset="",screen=False,
                     scene="未定",event=[],visual="实拍") for i in range(10)}
        rows[0]["model"]="B"
        rows[1]["visual"]="截图"
        rows[2]["visual"]="插画"
        groups=source_panel.segments(rows,{3,4},{})
        self.assertEqual(groups[0]["ids"],[5,6,7,8,9])
        self.assertFalse(groups[0]["hint"])
        self.assertFalse(source_panel.segments(rows,{3,4},dict(limit=3)))


class Indexed(Library):
    def setUp(self):
        super().setUp()
        self.upgrade()
        with self.db:
            self.db.execute("DELETE FROM exif WHERE version=1")
            self.db.execute("UPDATE exif SET status='error' WHERE version=2")
            self.db.execute("""UPDATE exif SET status='ok',model='M',make='A',
                capture_time='2025:01:01 12:00:00' WHERE version>=3""")

    def save(self,action,**params):
        source_panel.save(self.db,self.folder,dict(action=action,
            revision=self.scalar("SELECT revision FROM review_settings"),**params))

class SourceLibrary(Indexed):
    def test_rescan_swap(self):
        from organizer import scan
        self.save("manual",version=1,device="手机",visual="实拍")
        a,b=[self.src/queries.detail(self.db,i)["name"] for i in (1,2)]
        tmp=a.rename(self.src/"hold.png")
        b.rename(a)
        tmp.rename(b)
        scan.run(self.db,self.cfg,progress=lambda _:None)
        result=queries.detail(self.db,1)
        self.assertEqual(result["name"],b.name)
        self.assertEqual(result["source"]["device"],"手机")

    def test_reread(self):
        self.save("reread",version=1)
        self.assertEqual(queries.detail(self.db,1)["source"]["meta"],"未读到支持字段")

    def test_restore(self):
        from organizer.organize import snapshots
        self.save("manual",version=1,device="手机",visual="实拍")
        path=snapshots.save(self.db,self.folder,"test")
        before=snapshots.metadata(self.folder,path.name)
        self.save("manual",version=1,device="",visual="")
        snapshots.restore(self.db,self.folder,before)
        self.assertEqual(queries.detail(self.db,1)["source"]["visual"],"实拍")

    def test_isolation(self):
        self.save("map",model="a · m",count=1,device="手机",favorite=True)
        other=Indexed()
        self.addCleanup(other.doCleanups)
        other.setUp()
        self.assertEqual(queries.detail(other.db,3)["source"]["device"],"未知")
        self.assertEqual(queries.detail(self.db,3)["source"]["device"],"手机")

    def test_qwen(self):
        db=self.db
        with db:
            scheme=schemes.freeze(db,schemes.change(db,preset())["id"])
            db.execute("UPDATE exif SET model='Camera',make='Maker',lens='Lens',status='ok' WHERE version=2")
        scheme.update(sourceMode="assist",model="qwen",roles={str(scheme["labels"][1]["id"]):"插画"})
        seen=[]
        model=fake()
        model.filename_hint=""
        def choose(images,names):
            seen.append(model.filename_hint)
            return {"狼"} if model.filename_hint else {"插画"}
        model.predict_tags.side_effect=choose
        model.predict.side_effect=lambda ims,vl=False:["01","N"] if vl else [(scores(),np.ones(2)) for _ in ims]
        engine.execute(db,1,model,batch_size=1,total=3,scheme=scheme)
        self.assertEqual(seen,["","","存在相机拍摄线索，仍以画面为准","","存在相机拍摄线索，仍以画面为准"])
        self.assertEqual(model.filename_hint,"")
        result=queries.detail(db,2)["board"]["evidence"]
        self.assertIn("choice_changed",result["sourceConflicts"])
        self.assertEqual(result["matches"],["插画"])

    def test_map_manual_event(self):
        db=self.db
        self.assertEqual(len(list(repository.images(db,1))),3)
        self.assertEqual(queries.detail(db,1)["source"]["meta"],"未读取")
        self.save("map",model="a · m",count=1,device="手机",favorite=True)
        query=dict(board=True,source=dict(device=["手机"],strict=True))
        self.assertEqual(queries.library(db,query)["total"],1)
        self.save("manual",version=3,device="其他",visual="实拍")
        self.assertEqual(queries.library(db,query)["total"],0)
        self.save("manual",version=3,device="",visual="")
        self.save("event",ids=[1,3],name="示例活动")
        self.assertEqual(queries.library(db,dict(source=dict(event=["示例活动"])))["total"],2)
        self.assertEqual(queries.library(db,query)["total"],1)
        self.assertEqual(self.scalar("SELECT count(*) FROM decisions WHERE state='confirmed'"),0)

    def test_scope(self):
        db=self.db
        key=schemes.change(db,preset())["id"]
        self.save("mode",mode="assist",scheme=key,roles={"插画":"插画"})
        args=dict(scheme=key,task="all",filter=dict(source=dict(meta=["未读取","读取异常"])))
        frozen=[]
        plan=jobs.preview_ai(db,args,frozen=frozen)
        self.assertEqual(plan["count"],2)
        with patch("organizer.organize.rejections.marked_ids",return_value={1}):
            self.assertNotEqual(jobs.preview_ai(db,args)["scopeDigest"],plan["scopeDigest"])
        with self.assertRaises(ValueError):
            jobs.preview_ai(db,dict(args,filter=dict(q="nothing")))
        model=fake()
        model.predict_tags.return_value={"插画"}
        model.predict.side_effect=lambda ims,vl=False:["01","N"] if vl else [
            (scores()+[-2]*len(model.extra_prompts),np.ones(2)) for _ in ims]
        engine.execute(db,1,model,total=2,scheme=plan["scheme"],scope_ids=frozen[0]["versions"])
        self.assertEqual([v for v, in db.execute("SELECT version FROM suggestions ORDER BY version")],[1,2])
        self.assertEqual(queries.library(db,dict(source=dict(visual=["插画"])))["total"],2)


class Paging(Indexed):
    count=107

    def test_paging(self):
        query=dict(board=True,source=dict(strict=True),pageSize=100,page=1)
        result=queries.library(self.db,query)
        self.assertEqual((result["total"],len(result["items"])),(105,5))
        self.assertEqual(len(queries.library(self.db,dict(query,reviewQueue=True))["ids"]),105)
        result=source_panel.panel(self.db,dict(filter=dict(query,source=dict(meta=["未读取"]))))
        self.assertEqual(result["current"],1)
        self.assertEqual(result["counts"]["meta"]["有拍摄依据"],105)
