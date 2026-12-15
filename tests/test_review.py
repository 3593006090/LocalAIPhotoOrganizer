import hashlib
import http.client
import json
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

from organizer import scan,storage
from organizer.ai import repository,rules
from organizer.web import review,queries,feedback
from organizer.web.server import Server

ROOT=Path(__file__).resolve().parents[1]


class TestReview(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name)
        self.folder=self.base/"db"
        self.root=self.base/"images"
        self.root.mkdir()
        for i in range(2):
            Image.new("RGB",(18+i,20)).save(self.root/f"{i}.png")
        self.cfg=scan.plan([self.root],[],self.base/"out",self.folder)
        self.db=self.enterContext(storage.database(self.folder))
        self.run_scan()
        review.upgrade(self.db,self.folder)
        review.views(self.db)

    def run_scan(self):
        return scan.run(self.db,self.cfg,progress=lambda _:None)

    def edit(self,action,ids=None,**kw):
        revision=self.db.execute("SELECT revision FROM review_settings").fetchone()[0]
        return review.apply(self.db,self.folder,dict(revision=revision,action=action,ids=ids or [],**kw))

    def tag_batch(self):
        entries=[]
        with self.db:
            self.db.execute("INSERT INTO ai_runs VALUES(1,1,'{}','done',NULL,NULL)")
            for v in (1,2):
                repository.save(self.db,1,v,dict(primary="01",scores={"01":2},reasons=[],
                    tags={"人物":["Y",2],"风景":["Y",2],"漫画":["N",-2]}))
                entries.append(dict(version=v,sha256=review.item(self.db,v)["sha256"],votes={"1":v==1}))
        return dict(entries=entries,revision=0)

    def test_tag_batch_independent_of_class_and_original_ai(self):
        data=self.tag_batch()
        self.edit("class",[1],category="04")
        self.edit("custom",[2],names=["收藏"])
        data["revision"]=2
        result=review.apply_tag_reviews(self.db,self.folder,data)
        self.assertEqual(result,dict(count=2,revision=3))
        first,second=(queries.detail(self.db,v) for v in (1,2))
        self.assertEqual((first["category"],first["status"]),("04","confirmed"))
        self.assertEqual((second["category"],second["status"]),("01","pending"))
        self.assertEqual({t["name"] for t in second["tags"]},{"风景","收藏"})
        self.assertEqual({t["name"]:t["present"] for t in second["aiTags"]},{"人物":0,"风景":None})
        self.assertEqual(first["history"][0]["batch"],second["history"][0]["batch"])
        self.assertEqual(json.loads(second["history"][0]["after_json"])["judgments"],[["人物",False]])
        with self.assertRaises(ValueError):
            review.apply_tag_reviews(self.db,self.folder,data)

    def test_bad_tag_batch_rejects_all(self):
        data=self.tag_batch()
        second=data["entries"][1]
        for bad in (dict(votes={"3":True}),dict(votes={"2":1}),dict(votes={}),
                    dict(sha256="wrong"),data["entries"][0]):
            with self.assertRaises(ValueError):
                review.apply_tag_reviews(self.db,self.folder,dict(revision=0,entries=[data["entries"][0],second|bad]))
        Path(review.item(self.db,2)["path"]).write_bytes(b"changed")
        with self.assertRaises(ValueError):
            review.apply_tag_reviews(self.db,self.folder,data)
        self.assertEqual(self.db.execute("SELECT count(*) FROM manual_tags").fetchone()[0],0)

    def test_tag_batch_rollback_after_first_write(self):
        data=self.tag_batch()
        self.db.execute("""CREATE TEMP TRIGGER simulate_error BEFORE INSERT ON manual_tags
            WHEN new.version=2 BEGIN SELECT RAISE(ABORT,'test'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            review.apply_tag_reviews(self.db,self.folder,data)
        for table in ("manual_tags","reviews"):
            self.assertEqual(self.db.execute("SELECT count(*) FROM "+table).fetchone()[0],0)
        self.assertEqual(self.db.execute("SELECT revision FROM review_settings").fetchone()[0],0)

    def test_single_add_without_ai_and_reuse_in_batch(self):
        self.edit("create",name="旅行")
        entries=[dict(version=v,sha256=review.item(self.db,v)["sha256"],votes={},
                      add=["旅行"," Beach ","beach"] if v==1 else ["BEACH"]) for v in (1,2)]
        saved=review.apply_tag_reviews(self.db,self.folder,dict(entries=entries,revision=1))
        self.assertEqual(len(saved["added"][1]),2)
        self.assertEqual(set(review.catalog(self.db).values()),{"旅行","Beach"})
        self.assertEqual(set(review.snapshot(self.db,1)["tags"]),{"旅行","Beach"})
        self.assertEqual(review.snapshot(self.db,2),dict(category=None,status="pending",tags=["Beach"]))

    def test_single_mixed_vote_and_custom_tag_rollback(self):
        data=self.tag_batch()
        data["entries"][0]["add"]=["新建"]
        data["entries"][1]["add"]=["人物"]
        with self.assertRaises(ValueError):
            review.apply_tag_reviews(self.db,self.folder,data)
        self.assertNotIn("新建",review.catalog(self.db).values())
        self.assertEqual(self.db.execute("SELECT count(*) FROM manual_tags").fetchone()[0],0)
        data["entries"][1]["add"]=[]
        review.apply_tag_reviews(self.db,self.folder,data)
        self.assertIn("新建",review.snapshot(self.db,1)["tags"])
        self.assertNotIn("人物",review.snapshot(self.db,2)["tags"])

    def test_batch_atomic_revision_and_backup(self):
        self.edit("class",[1],category="01")
        with self.assertRaises(ValueError):
            self.edit("confirm",[2,1])
        self.assertEqual(len(queries.detail(self.db,1)["history"]),1)
        self.edit("class",[1,2],category="04")
        self.assertEqual(queries.library(self.db,dict(category="04",status="confirmed"))["total"],2)
        self.edit("pending",[1,2])
        self.assertEqual(queries.library(self.db,dict(status="pending"))["total"],2)
        with self.assertRaises(ValueError):
            review.apply(self.db,self.folder,dict(revision=0,action="class",ids=[1],category="03"))
        backups=list(self.folder.glob("review-*.sqlite3"))
        self.assertGreaterEqual(len(backups),4)
        for path in backups:
            check=sqlite3.connect(path)
            try:
                self.assertEqual(check.execute("PRAGMA integrity_check").fetchone()[0],"ok")
                self.assertEqual(check.execute("SELECT count(*) FROM files").fetchone()[0],2)
            finally:
                check.close()

    def test_custom_multi_create_reuse_and_filter(self):
        self.edit("create",name="Trip")
        self.edit("class",[1],category="01")
        self.edit("custom",[1,2],names=[" trip ","TRIP","海边","人物"])
        tags={name:key for key,name in review.catalog(self.db).items()}
        self.assertEqual(set(tags),{"Trip","海边","人物"})
        self.assertEqual(queries.library(self.db,dict(tag=tags["海边"]))["total"],2)
        self.assertEqual(self.db.execute("SELECT id FROM tags WHERE name='人物'").fetchone()[0],tags["人物"])
        self.assertEqual(review.snapshot(self.db,1)["category"],"01")
        self.assertEqual(review.snapshot(self.db,1)["status"],"confirmed")
        self.edit("remove",[1],tag=tags["Trip"])
        self.assertNotIn("Trip",review.snapshot(self.db,1)["tags"])
        self.assertIn("Trip",review.snapshot(self.db,2)["tags"])

    def test_custom_atomic_validation(self):
        for invalid in ([],["a"*41],["   "],[None],["a"]*21,"abc"):
            with self.assertRaises(ValueError):
                self.edit("custom",[1],names=invalid)
        Path(review.item(self.db,2)["path"]).write_bytes(b"changed")
        with self.assertRaises(ValueError):
            self.edit("custom",[1,2],names=["旅行","海边"])
        self.assertEqual(review.catalog(self.db),{})
        self.assertEqual(queries.detail(self.db,1)["history"],[])
        self.assertEqual(self.db.execute("SELECT count(*) FROM manual_tags").fetchone()[0],0)

    def test_custom_tags_merge(self):
        self.edit("create",name="标签甲")
        self.edit("create",name="标签乙")
        self.edit("add",[1,2],tag=1)
        self.edit("add",[2],tag=2)
        self.edit("rename",tag=1,name="新名")
        self.edit("merge",tag=1,target=2)
        self.assertEqual(queries.library(self.db,dict(tag=2))["total"],2)
        self.assertEqual(review.snapshot(self.db,2)["tags"],["标签乙"])
        self.edit("remove",[1,2],tag=2)
        self.edit("delete",tag=2)
        self.assertEqual(review.catalog(self.db),{})
        self.assertEqual(len(list(self.root.glob("*.png"))),2)
        self.assertFalse(self.db.execute("PRAGMA foreign_key_check").fetchall())

    def suggest_landscape(self):
        raw=[-15.]*len(rules.PROMPTS)
        raw[1]=raw[8]=-4
        ev=rules.suggest([raw],next(iter(repository.images(self.db,1))))
        ev["tags"]["风景"]=["Y",4.]
        with self.db:
            self.db.execute("INSERT INTO ai_runs VALUES(1,1,'{}','done',NULL,NULL)")
            for version in (1,2):
                repository.save(self.db,1,version,ev,np.ones(3))

    def test_merge_preserves_removals_and_ai_provenance(self):
        self.suggest_landscape()
        self.edit("create",name="景色")
        ids={n:t for t,n in review.catalog(self.db).items()}
        self.edit("remove",[1],tag=ids["风景"])
        self.edit("merge",tag=ids["风景"],target=ids["景色"])
        self.assertNotIn("景色",review.snapshot(self.db,1)["tags"])
        self.assertEqual(queries.library(self.db,dict(tag=ids["景色"]))["total"],1)
        self.assertEqual([(t["name"],t["manual"]) for t in review.tags(self.db,2)],[("景色",0)])
        votes=self.db.execute("SELECT version,tag,present FROM manual_tags").fetchall()
        self.assertEqual(list(map(tuple,votes)),[(1,ids["景色"],0)])

    def test_rename_before_ai_does_not_create_duplicate_tag(self):
        self.edit("custom",[1],names=["景色"])
        self.edit("rename",tag=1,name="风景")
        self.suggest_landscape()
        self.assertEqual(list(review.catalog(self.db).values()).count("风景"),1)
        self.assertEqual(review.snapshot(self.db,1)["tags"],["风景"])
        self.assertEqual(queries.library(self.db,dict(tag=1))["total"],2)
        self.edit("custom",[2],names=["风景"])

    def test_exact_feedback_live_independent_and_protected(self):
        source=Path(review.item(self.db,1)["path"])
        for name in ("copy","again"):
            (self.root/(name+".png")).write_bytes(source.read_bytes())
        self.run_scan()
        self.edit("class",[1],category="03")
        self.edit("custom",[1],names=["家人"])
        tag=next(iter(review.catalog(self.db)))
        def tips():
            return feedback.recommendations(self.db,3)
        self.assertEqual({t["action"] for t in tips()},{"class","add"})
        self.assertTrue(all(t["exact"] for t in tips()))
        self.assertEqual(review.snapshot(self.db,3)["status"],"pending")
        self.edit("class",[4],category="04")
        self.assertEqual([t["action"] for t in tips()],["add"])
        self.edit("exclude",[4])
        self.assertEqual(len(tips()),2)
        self.edit("remove",[3],tag=tag)
        self.assertEqual([t["category"] for t in tips()],["03"])
        self.edit("pending",[1])
        self.assertEqual(tips(),[])
        self.edit("class",[3],category="02")
        self.edit("class",[1],category="04")
        self.assertEqual(tips(),[])

    def test_visual_feedback_deduplicates_and_rejects_conflict(self):
        from organizer.ai.models import ENCODER
        for i in (20,21,22):
            Image.new("RGB",(i,20)).save(self.root/f"{i}.png")
        (self.root/"duplicate.png").write_bytes((self.root/"1.png").read_bytes())
        self.run_scan()
        with self.db:
            for version in range(1,7):
                self.db.execute("INSERT INTO features VALUES(?,?,2,?)",
                                (version,ENCODER,np.array([1.,0.01*version],dtype="<f4").tobytes()))
        def tips():
            return feedback.recommendations(self.db,1)
        self.edit("class",[2,3,6],category="02")
        self.assertEqual(tips(),[])
        self.edit("class",[4],category="02")
        self.assertEqual(tips(),[dict(action="class",category="02",exact=False,count=3)])
        self.edit("class",[5],category="03")
        self.assertEqual(tips(),[])
        self.edit("ignore",[5])
        self.assertEqual(tips()[0]["count"],3)
        self.db.execute("UPDATE features SET encoder='other' WHERE version=4")
        self.assertEqual(tips(),[])

    def test_feedback_removes_ai_tag_only_with_explicit_negative(self):
        path=Path(review.item(self.db,1)["path"])
        (self.root/"copy.png").write_bytes(path.read_bytes())
        self.run_scan()
        raw=[-15.]*len(rules.PROMPTS)
        raw[1]=raw[5]=-4
        ev=rules.suggest([raw],next(iter(repository.images(self.db,2))))
        with self.db:
            self.db.execute("INSERT INTO ai_runs VALUES(1,2,'{}','done',NULL,NULL)")
            repository.save(self.db,1,3,ev,np.ones(3))
        self.assertFalse(feedback.recommendations(self.db,3))
        self.edit("remove",[1],tag=1)
        tip,=feedback.recommendations(self.db,3)
        self.assertEqual((tip["action"],tip["name"]),("remove","Furry"))
        self.edit("add",[3],tag=1)
        self.assertFalse(feedback.recommendations(self.db,3))

    def test_reject_keeps_category_tags_and_records_pending_review(self):
        self.edit("class",[1],category="04")
        self.edit("custom",[1],names=["笔记"])
        self.edit("reject",[1])
        self.assertEqual(review.snapshot(self.db,1),dict(category="04",status="pending",tags=["笔记"]))
        self.assertEqual(queries.detail(self.db,1)["history"][0]["action"],"reject")
        self.edit("custom",[1],names=["练习"])
        self.assertTrue(queries.library(self.db,{"category":"04"})["items"][0]["rejected"])
        self.edit("confirm",[1])
        self.assertFalse(queries.library(self.db,{"category":"04"})["items"][0]["rejected"])
        self.edit("ignore",[1])
        with self.assertRaises(ValueError):
            self.edit("reject",[1])

    def test_reject_changed_file_keeps_confirmed_decision(self):
        self.edit("class",[1],category="01")
        Path(review.item(self.db,1)["path"]).write_bytes(b"changed")
        with self.assertRaises(ValueError):
            self.edit("reject",[1])
        self.assertEqual(review.item(self.db,1)["status"],"confirmed")
        self.assertEqual(len(queries.detail(self.db,1)["history"]),1)

    def test_single_queue_stays_independent_of_subsequent_filter_changes(self):
        request=dict(status="pending",reviewQueue=True)
        queue=queries.library(self.db,request)
        self.assertEqual(queue["ids"],[2,1])
        self.assertTrue(queue["autoNext"])
        self.edit("class",[2],category="01")
        self.assertEqual(queries.library(self.db,request)["ids"],[1])
        self.assertEqual(queue["ids"],[2,1])
        with self.assertRaises(ValueError):
            queries.library(self.db,dict(status="hidden",reviewQueue=True))

    def test_ignore_scope(self):
        self.edit("ignore",[1])
        self.edit("exclude",[2])
        self.assertEqual(queries.library(self.db,{"status":"hidden"})["total"],2)
        self.assertFalse(list(repository.images(self.db,1)))
        self.assertEqual(self.run_scan()["total"],1)
        self.assertEqual(queries.library(self.db,{})["total"],1)
        self.edit("restore",[2])
        self.assertEqual(self.run_scan()["total"],2)

    def test_keep_human_decisions_and_evidence(self):
        raw=[-15.]*len(rules.PROMPTS)
        raw[1]=-4
        raw[5]=-3
        evidence=rules.suggest([raw],next(iter(repository.images(self.db,1))))
        with self.db:
            run=self.db.execute("INSERT INTO ai_runs VALUES(1,1,'{}','done',NULL,NULL)").lastrowid
            repository.save(self.db,run,1,evidence,np.ones(3))
        self.assertIn("Furry",review.snapshot(self.db,1)["tags"])
        self.edit("class",[1],category="03")
        self.edit("remove",[1],tag=1)
        with self.db:
            repository.save(self.db,run,1,evidence)
        d=queries.detail(self.db,1)
        self.assertEqual((d["category"],d["candidate"]),("03","01"))
        self.assertNotIn("Furry",review.snapshot(self.db,1)["tags"])
        self.assertTrue(queries.thumb(self.db,1).startswith(b"\xff\xd8"))

    def test_previous_pipeline_and_human_labels(self):
        from unittest.mock import patch
        from organizer.ai import models,report
        from organizer.validation import labels
        raw=[-15.]*len(rules.PROMPTS)
        raw[1]=-4
        raw[5]=-3
        ev=rules.suggest([raw],next(iter(repository.images(self.db,1))))
        old=models.PREVIOUS_PIPELINE
        with self.db,patch.object(repository,"PIPELINE",old):
            self.db.execute("INSERT INTO ai_runs VALUES(1,1,?,'done',NULL,NULL)",(json.dumps(dict(pipeline=old)),))
            repository.save(self.db,1,1,ev,np.ones(3))
        self.assertEqual(queries.detail(self.db,1)["pipeline"],old)
        self.assertIn("Furry",review.snapshot(self.db,1)["tags"])
        self.edit("class",[1],category="03")
        self.edit("remove",[1],tag=1)
        with self.db:
            self.db.execute("INSERT INTO ai_runs VALUES(2,1,'{}','done',NULL,NULL)")
            repository.save(self.db,2,1,ev,np.ones(3))
        self.assertEqual(queries.detail(self.db,1)["pipeline"],models.PIPELINE)
        self.assertEqual(queries.library(self.db,{})["total"],2)
        self.assertEqual(review.snapshot(self.db,1)["category"],"03")
        self.assertNotIn("Furry",review.snapshot(self.db,1)["tags"])
        self.assertIn(old,report.write(self.db,1,self.folder).read_text(encoding="utf8"))
        self.assertEqual(len(labels.predictions(self.db)),1)

    def test_external_change_rolls_back(self):
        path=Path(review.item(self.db,2)["path"])
        path.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            self.edit("class",[1,2],category="01")
        self.assertEqual(review.item(self.db,1)["status"],"pending")
        self.assertEqual(hashlib.sha256(path.read_bytes()).digest(),hashlib.sha256(b"changed").digest())

    def test_http_restrictions(self):
        with Server(self.base/"other") as server:
            threading.Thread(target=server.serve_forever,daemon=True).start()
            try:
                for origin,token,route,expected in [
                    ("https://example.invalid",server.token,"list",403),
                    (server.origin,"invalid","list",403),
                    (server.origin,server.token,"list",200),
                    (server.origin,server.token,"thumb",400)]:
                    client=http.client.HTTPConnection(server.host,timeout=4)
                    client.request("POST","/"+route,json.dumps({"version":"../other"}),
                                   {"Origin":origin,"X-Review":token})
                    response=client.getresponse()
                    self.assertEqual(response.status,expected)
                    response.read()
                    client.close()
            finally:
                server.shutdown()
