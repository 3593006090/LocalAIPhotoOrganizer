"""Index lifecycles exercised against disposable test images only."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from organizer import scan,storage
from organizer.ai import repository
from organizer.web import jobs,queries,review
from test_oc import ROOT,seed


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(tmp.cleanup)
        base=Path(tmp.name)
        self.folder=seed(base)
        self.src=base/"pictures"
        self.target=base/"target"
        self.target.mkdir()
        self.data=dict(roots=[str(self.src)],target=str(self.target))
        self.config=jobs.plan(self.folder,self.data)
        self.db=self.enterContext(storage.database(self.folder))
        review.views(self.db)

    def scan(self,**kwargs):
        return scan.run(self.db,self.config,progress=lambda _:None,**kwargs)

    def edit(self,action,version,**kwargs):
        rev=self.db.execute("SELECT revision FROM review_settings").fetchone()[0]
        review.apply(self.db,self.folder,dict(action=action,ids=[version],revision=rev,**kwargs))

    def test_move_and_real_content_change(self):
        self.edit("class",1,category="01")
        self.edit("custom",1,names=["旅行"])
        before=queries.detail(self.db,1)
        moved=Path(before["path"]).rename(self.src/"renamed.png")
        self.assertEqual(self.scan()["counts"]["moved"],1)
        after=queries.detail(self.db,1)
        self.assertEqual(after["path"],str(moved))
        for field in ("category","status","tags","history","searchable"):
            self.assertEqual(before[field],after[field])
        Image.new("RGB",(18,24),"yellow").save(moved)
        self.scan()
        new=self.db.execute("SELECT version FROM files WHERE image=?",(before["image"],)).fetchone()[0]
        self.assertNotEqual(new,1)
        self.assertEqual(review.snapshot(self.db,new),dict(status="pending",category=None,tags=[]))

    def test_exclusion_follows_identity_not_reused_path(self):
        path=Path(review.item(self.db,1)["path"])
        self.edit("exclude",1)
        path.rename(self.src/"hidden.png")
        self.scan()
        self.assertEqual(review.item(self.db,1)["status"],"excluded")
        Image.new("RGB",(23,26),"yellow").save(path)
        self.assertEqual(self.scan()["counts"]["new"],1)
        row,=queries.library(self.db,dict(q=path.name))["items"]
        self.edit("exclude",row["version"])
        self.assertEqual(queries.library(self.db,dict(status="hidden"))["total"],2)
        self.assertEqual(self.scan()["total"],5)

    def test_cancel_only_keeps_processed_items_for_ai(self):
        task=self.scan(limit=3)["task"]
        storage.cancel(self.db,task)
        batches=repository.indexed_tasks(self.db)
        self.assertEqual({r["task"]:r["total"] for r in batches},{1:3,task:3})
        self.assertEqual(jobs.ai_plan(self.db,task)["count"],3)
        self.assertEqual(len(list(repository.images(self.db,task))),3)

    def test_pause_during_enumeration_resumes(self):
        def interrupt(*args):
            raise KeyboardInterrupt
        with patch.object(scan,"enumerate_files",interrupt):
            outcome=self.scan()
        self.assertEqual(outcome["state"],"paused")
        self.assertEqual(outcome["total"],0)
        resumed=self.scan(resume=outcome["task"])
        self.assertEqual(resumed["state"],"done")
        self.assertEqual(resumed["total"],6)

    def test_pause_before_first_file_is_not_reported_as_done(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
            folder=seed(Path(tmp))
            config=scan.plan([Path(tmp)/"pictures"],[],Path(tmp)/"target",folder)
            runner=jobs.Jobs(folder)
            runner.pause.set()
            runner.run_index(config,None)
            self.assertIn("已暂停",runner.status["message"])
            runner.pause.clear()
            runner.run_index(config,2)
            self.assertIn("已完成",runner.status["message"])
            with storage.reader(folder) as db:
                self.assertEqual(storage.report(db,2)["total"],6)

    def test_excluded_path_reused_before_next_scan(self):
        path=Path(review.item(self.db,1)["path"])
        self.edit("exclude",1)
        path.rename(self.src/"elsewhere.png")
        Image.new("RGB",(32,18),"green").save(path)
        self.scan()
        self.assertEqual(review.item(self.db,1)["status"],"excluded")
        self.assertEqual(queries.library(self.db,dict(q=path.name))["total"],1)
        self.assertEqual(self.db.execute("PRAGMA foreign_key_check").fetchall(),[])

    def test_invalid_paths_and_legacy_failed_enumeration(self):
        bad=self.src.parent/"does-not-exist"
        for changes,label in ((dict(roots=[str(bad)]),"图片目录"),(dict(target=str(bad)),"整理目标目录")):
            with self.assertRaisesRegex(ValueError,label):
                jobs.plan(self.folder,{**self.data,**changes})
        with self.assertRaises(OSError):
            scan.run(self.db,dict(self.config,roots=[str(bad)]))
        self.assertEqual(self.db.execute("SELECT count(*) FROM tasks").fetchone()[0],1)
        with self.db:
            self.db.execute("INSERT INTO tasks(id,state,plan) VALUES(2,'enumerating',?)",
                            (json.dumps(dict(self.config,roots=[str(bad)])),))
            self.db.execute("INSERT INTO errors(task,stage) VALUES(2,'scope')")
        runner=jobs.Jobs(self.folder)
        with patch.object(runner,"launch") as launch:
            runner.start(self.db,dict(self.data,plan=self.config))
            self.assertIsNone(launch.call_args.args[-1])
        self.assertEqual(self.db.execute("SELECT state FROM tasks WHERE id=2").fetchone()[0],"cancelled")
