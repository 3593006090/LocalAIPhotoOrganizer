import random
from unittest import TestCase
from unittest.mock import patch

import test_v2
from organizer.web import sampling, surveys


class Allocation(TestCase):
    def test_balanced_and_random(self):
        groups={"a":list(range(80)),"b":list(range(80,100))}
        samples=[sampling.stratified(groups,10,random.Random(i)) for i in range(10)]
        for ids in samples:
            self.assertEqual(len(set(ids)),10)
            self.assertEqual(sum(v>=80 for v in ids),2)
        self.assertNotEqual(samples[0],samples[1])

    def test_large_sample(self):
        groups={"a":list(range(3600)),"b":list(range(3600,4000))}
        ids=sampling.stratified(groups,3000,random.Random(1))
        self.assertEqual(len(set(ids)),3000)
        self.assertEqual(sum(v>=3600 for v in ids),300)

    def test_custom_categories(self):
        current=dict(names=["自定义收藏","人像"],onlyCurrent=True)
        self.assertEqual(set(sampling.vocabulary(current)),set(current["names"]))
        self.assertIn("自定义收藏",sampling.vocabulary(dict(names=current["names"])))
        with self.assertRaises(ValueError):
            sampling.vocabulary(dict(onlyCurrent=True))

    def test_sparse_and_capped(self):
        groups={i:[i] for i in range(71)}
        self.assertEqual(len(set(sampling.stratified(groups,12,random.Random(0)))),12)
        self.assertEqual(len(set(sampling.stratified(groups,500,random.Random(1)))),71)
        with self.assertRaises(ValueError):
            sampling.stratified({},3,random.Random())


class Survey(test_v2.Library):
    def setUp(self):
        super().setUp()
        self.upgrade()

    def test_draw_five_thousand(self):
        db=self.db
        with db:
            db.executemany("INSERT INTO images(id) VALUES(?)",[(i,) for i in range(4,6001)])
            db.execute("""INSERT INTO versions(id,image,task,sha256)
                       SELECT id,id,1,printf('%064x',id) FROM images WHERE id>3""")
            db.execute("""INSERT INTO files(image,version,key,path,state,last_task,mtime_ns)
                       SELECT id,id,'sample'||id,'folder'||(id%10)||'/'||id,'online',1,1000000000
                       FROM images WHERE id>3""")
        sample=sampling.draw(db,dict(task=1,count=5000))
        self.assertEqual(sample["total"],6000)
        self.assertEqual(len(sample["items"]),5000)
        self.assertEqual(len({t["version"] for t in sample["items"]}),5000)

    def test_scope_and_visibility(self):
        with self.db:
            self.db.execute("INSERT INTO tasks(plan,state) SELECT plan,state FROM tasks WHERE id=1")
            self.db.execute("UPDATE files SET last_task=2 WHERE version=3")
            self.db.execute("INSERT INTO excluded_images SELECT image,key FROM files WHERE version=2")
        self.assertEqual([r["total"] for r in sampling.scopes(self.db)],[1,1])
        for task,expected in [(1,[1]),(2,[3]),(0,[1,3])]:
            result=sampling.draw(self.db,dict(task=task,count=5000))
            self.assertCountEqual([r["version"] for r in result["items"]],expected)
        for invalid in (0,5001,True,3.5,None):
            with self.assertRaises(ValueError):
                sampling.draw(self.db,dict(task=0,count=invalid))

    def test_failed_image_and_revision(self):
        sample=sampling.draw(self.db,dict(task=1,count=3))
        next(self.src.iterdir()).unlink()
        with patch.object(sampling.models,"Models") as model:
            scores=[0]*len(sampling.rules.PROMPTS)+[-14]*len(sampling.TYPES)
            model.return_value.predict.return_value=[(scores,None),(scores,None)]
            result=sampling.analyze(self.db,sample,lambda _:None)
            self.assertEqual((result["failed"],result["uncertain"]),(1,2))
            model.return_value.release.assert_called_once()
        self.assertFalse(self.scalar("SELECT count(*) FROM decisions"))
        with self.db:
            self.db.execute("UPDATE review_settings SET revision=revision+1")
        with self.assertRaises(ValueError):
            sampling.analyze(self.db,sample,lambda _:None)

    def test_sample_models(self):
        sample=sampling.draw(self.db,dict(task=1,count=3))
        sample["hints"]={"人物":"人物","合影":"多人合影"}
        for key in ("qwen","qwen4"):
            with patch.object(sampling.models,"Models") as factory:
                model=factory.return_value
                model.predict_tags.side_effect=[{"人物","合影"},{"人物"},set()]
                result=sampling.analyze(self.db,dict(sample,model=key),lambda _:None)
                self.assertEqual(model.enable_large.called,key=="qwen4")
                self.assertEqual(result["model"],key)
                self.assertEqual(result["uncertain"],1)
                self.assertEqual([r["count"] for r in result["recommendations"]],[2,1])
                model.release.assert_called_once()
        with self.assertRaises(ValueError):
            sampling.selected_model({"model":"unknown"})

    def test_skip_unknown_and_continue(self):
        sample=sampling.draw(self.db,dict(task=1,count=3))
        sample.update(model="qwen",hints={"人物":"人物"})
        with patch.object(sampling.models,"Models") as factory, patch.object(sampling.frames,"decode") as decode:
            decode.side_effect=[KeyError("unknown format"),[object()],[object()]]
            factory.return_value.predict_tags.side_effect=[RuntimeError("bad image"),{"人物"}]
            result=sampling.analyze(self.db,sample,lambda _:None)
            self.assertEqual(result["failed"],2)
            self.assertEqual(result["labels"][sample["items"][2]["version"]],"人物")

    def test_batch_retry_and_stop(self):
        with patch.object(sampling.models,"Models") as factory:
            model=factory.return_value
            model.predict.side_effect=[ValueError(),KeyError(),[([0]*(len(sampling.rules.PROMPTS)+1),None)]]
            self.assertEqual(sampling.classify_sample(model,"siglip",[1,2],{"a":"a"}),[None,["a"]])
            model.predict_tags.side_effect=KeyboardInterrupt
            with self.assertRaises(KeyboardInterrupt):
                sampling.classify_sample(model,"qwen",[1],{"a":"a"})

    def test_two_b_survives_middle_failure(self):
        sample=sampling.draw(self.db,dict(task=1,count=1))
        sample.update(model="qwen",hints={"a":"a"},
                      items=[dict(version=i,sha256="abc") for i in range(3000)])
        def decode(row,*args,**kwargs):
            if row["version"]==1500:
                raise LookupError("unknown file type")
            return [row["version"]]
        with (patch.object(sampling.models,"Models") as factory,
              patch.object(sampling.review,"item",lambda db,v:dict(version=v,status="pending",sha256="abc")),
              patch.object(sampling.frames,"snapshot",lambda row:None),
              patch.object(sampling.frames,"decode",decode)):
            factory.return_value.predict_tags.return_value={"a"}
            result=sampling.analyze(self.db,sample,lambda _:None)
            self.assertEqual(result["failed"],1)
            self.assertEqual(result["labels"][2999],"a")
            self.assertEqual(result["recommendations"][0]["count"],2999)

    def test_discover_exact_and_subset(self):
        sample=sampling.draw(self.db,dict(task=1,count=3))
        ids=[item["version"] for item in sample["items"][:2]]
        with self.assertRaises(ValueError):
            surveys.configure(sample,dict(mode="discover"),"siglip",{})
        with self.assertRaises(ValueError):
            surveys.configure(sample,dict(min=3,max=2),"qwen",{})
        with self.assertRaises(ValueError):
            surveys.configure(sample,dict(subset=[-1]),"qwen",{})
        surveys.configure(sample,dict(mode="discover",min=2,max=2,subset=ids,direction="动物"),"qwen",{})
        with patch.object(sampling.models,"Models") as factory:
            model=factory.return_value
            model.predict.side_effect=[[1,0],[1,0],"小猫","小狗"]
            result=sampling.analyze(self.db,sample,lambda _:None)
            self.assertFalse(factory.call_args.kwargs["require_encoder"])
            self.assertEqual([c.kwargs["vl"] for c in model.predict.call_args_list],
                             ["survey-vector"]*2+["survey-title"]*2)
            self.assertIn("动物",model.survey_prompt)
            self.assertEqual(set(result["matches"]),set(ids))
            self.assertEqual(set(result["labels"].values()),{"小猫","小狗"})

    def test_count_range(self):
        groups=list(surveys.groups([[1,0],[1,0],[0,1],[0,-1]],2,3))
        self.assertEqual(len(groups),3)
        self.assertEqual(sorted(sum(groups,[])),[0,1,2,3])
        sample=dict(low=2,high=2)
        result=sampling.summary(sample,{1:["a","b"],2:["a","c"],3:None},dict(a="",b="",c=""))
        self.assertEqual(result["matches"],{1:["a","b"],2:["a"],3:None})

    def test_all_indexes_and_manual_history(self):
        from organizer import schemes
        from organizer.web import jobs
        db = self.db
        with db:
            db.execute("INSERT INTO tasks(plan,state) SELECT plan,state FROM tasks WHERE id=1")
            db.execute("UPDATE files SET last_task=2 WHERE version=3")
        scheme = schemes.change(db,dict(name="推荐",model="siglip",labels=[dict(name="人物")]))
        state = jobs.Jobs(self.folder)
        state.sample = sampling.draw(db,dict(task=0,count=3))
        state.sample.update(result=dict(model="siglip"))
        edit = dict(scope="0",tags=[dict(name="人物")], picks=[[0],[],None])
        saved = surveys.history(state,"save",dict(title="抽样",token=state.sample["token"],edit=edit))
        key = dict(id=saved["rows"][0]["id"])
        other = jobs.Jobs(self.folder)
        self.assertEqual(surveys.history(other,"load",key)["edit"],edit)
        self.assertFalse(surveys.history(other,"delete",key)["rows"])
        data = dict(task="all",scheme=scheme["id"])
        plan = jobs.preview_ai(db,data)
        self.assertEqual(plan["count"],3)
        self.assertEqual(plan["batches"],[dict(task=2,count=1),dict(task=1,count=2)])
        from contextlib import nullcontext
        with (patch.object(state,"database",return_value=nullcontext(db)),
              patch.object(state,"launch",side_effect=lambda kind,msg,fn,*args:fn(*args)),
              patch("organizer.ai.models.Models"), patch("organizer.ai.report.write") as write,
              patch("organizer.ai.engine.execute",return_value={"任务":1,"异常":[],"处理情况":{}}) as execute):
            state.start_ai(db,dict(data,plan=plan))
            self.assertEqual([call.args[1] for call in execute.call_args_list],[2,1])
            self.assertEqual(write.call_count,2)

    def test_gpu_only_never_uses_cpu(self):
        from unittest.mock import Mock
        model = object.__new__(sampling.models.Models)
        model.budget = 6144
        model.gpu_only = True
        model.torch = Mock()
        model.torch.cuda.is_available.return_value = False
        model.infer = Mock()
        with self.assertRaises(sampling.models.SurveyDeviceError):
            model.predict([object()], vl="survey-vector")
        with self.assertRaises(sampling.models.SurveyDeviceError):
            sampling.classify_sample(model,"qwen",[object()],{"a":"a"})
        model.torch.cuda.is_available.return_value = True
        model.torch.cuda.mem_get_info.return_value = (512*2**20,8192*2**20)
        model.torch.cuda.memory_reserved.return_value = 0
        with self.assertRaises(sampling.models.SurveyDeviceError):
            model.predict([object()], vl="survey-vector")
        model.infer.assert_not_called()
