import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from organizer import storage,scan
from organizer.organize import executor,plans,snapshots
from organizer.web import review


class Safety(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1])
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.folder=self.root/"db"
        self.db=self.enterContext(storage.database(self.folder))
        self.src=self.root/"来源"
        self.dst=self.root/"输出"
        self.src.mkdir()
        self.dst.mkdir()
        self.pic=self.src/"测试.png"
        Image.new("RGB",(40,40),"green").save(self.pic)
        self.payload=self.pic.read_bytes()
        self.config=scan.plan([self.src],[],self.dst,self.folder)
        scan.run(self.db,self.config,progress=lambda _:None)
        review.upgrade(self.db,self.folder)
        review.views(self.db)
        with self.db:
            self.db.execute("UPDATE review_settings SET config=?",(json.dumps(self.config),))
        self.auth=plans.Authorizations()
        self.choose()
        self.out=self.dst/"01_照片"/self.pic.name

    def choose(self,action="class"):
        revision=self.db.execute("SELECT revision FROM review_settings").fetchone()[0]
        review.apply(self.db,self.folder,dict(action=action,ids=[1],revision=revision,category="01"))

    def preview(self,action,**data):
        return self.auth.preview(self.db,self.folder,dict(action=action,**data))["token"]

    def commit(self,token):
        plan=self.auth.consume(self.db,self.folder,token)
        return executor.execute(self.db,self.folder,plan)

    def act(self,action,**data):
        result=self.commit(self.preview(action,**data))
        self.assertFalse(result.get("errors"),result)
        return result

    def operation(self):
        return self.db.execute("SELECT * FROM operations WHERE kind IN ('copy','move') ORDER BY rowid DESC").fetchone()

    def test_no_confirmation_or_unreviewed(self):
        with self.assertRaises(ValueError):
            self.commit("no")
        token=self.preview("copy",ids=[1])
        self.choose("pending")
        with self.assertRaises(ValueError):
            self.commit(token)
        with self.assertRaises(ValueError):
            self.preview("copy",ids=[1])
        self.assertEqual(list(self.dst.iterdir()),[])

    def test_copy_collision_and_undo(self):
        self.out.parent.mkdir()
        self.out.write_bytes(b"existing")
        token=self.preview("copy",ids=[1])
        self.assertFalse(self.commit(token)["errors"])
        with self.assertRaises(ValueError):
            self.commit(token)
        saved=self.out.with_name("测试_2.png")
        self.assertEqual(saved.read_bytes(),self.payload)
        self.assertEqual(len(list(self.dst.iterdir())),5)
        self.act("undo",id=self.operation()["id"])
        self.assertFalse(saved.exists())
        self.assertEqual(self.out.read_bytes(),b"existing")
        self.assertEqual(self.pic.read_bytes(),self.payload)

    def test_new_conflict(self):
        token=self.preview("copy",ids=[1])
        self.out.parent.mkdir()
        self.out.write_bytes(b"other")
        with self.assertRaises(ValueError):
            self.commit(token)
        self.assertEqual(self.out.read_bytes(),b"other")

    def test_move_reverse_conflict(self):
        self.act("move",ids=[1])
        op=self.operation()["id"]
        self.assertEqual(self.pic.read_bytes(),self.out.read_bytes())
        self.act("finish",id=op)
        self.assertFalse(self.pic.exists())
        self.assertEqual(review.item(self.db,1)["path"],str(self.out))
        self.pic.write_bytes(b"occupied")
        with self.assertRaises(ValueError):
            self.preview("undo",id=op)
        self.pic.rename(self.src/"occupied")
        self.act("undo",id=op)
        self.assertEqual(self.pic.read_bytes(),self.payload)
        self.assertFalse(self.out.exists())
        self.assertEqual(review.item(self.db,1)["path"],str(self.pic))
        self.assertEqual(self.operation()["state"],"undone")

    def test_external_modification(self):
        self.act("move",ids=[1])
        op=self.operation()["id"]
        self.out.write_bytes(b"edited")
        for action in ("finish","undo"):
            with self.assertRaises(ValueError):
                self.preview(action,id=op)
        self.assertEqual(self.pic.read_bytes(),self.payload)
        self.assertEqual(self.out.read_bytes(),b"edited")

    def test_failure_keeps_source(self):
        with patch("organizer.organize.executor.publish",side_effect=OSError("disk full")):
            failure=self.commit(self.preview("move",ids=[1]))
        self.assertTrue(failure["errors"])
        self.assertEqual(self.operation()["state"],"error")
        self.assertEqual(self.pic.read_bytes(),self.payload)
        self.assertFalse(self.out.exists())

    def test_registered_failure_recovery(self):
        self.act("move",ids=[1])
        op=self.operation()["id"]
        with patch("organizer.organize.executor.dispose",side_effect=PermissionError("busy")):
            result=self.commit(self.preview("finish",id=op))
        self.assertTrue(result["errors"])
        self.assertEqual(self.operation()["state"],"registered")
        self.act("recheck",id=op)
        self.assertEqual(self.operation()["state"],"ready")
        self.assertEqual(self.pic.read_bytes(),self.out.read_bytes())
        self.act("undo",id=op)
        self.assertFalse(self.out.exists())

    def test_restore_preserves_disk_and_journal(self):
        path=snapshots.save(self.db,self.folder,"manual")
        self.act("move",ids=[1])
        self.act("finish",id=self.operation()["id"])
        self.choose("pending")
        self.act("restore",name=path.name)
        self.assertEqual(review.item(self.db,1)["status"],"confirmed")
        self.assertEqual(review.item(self.db,1)["path"],str(self.out))
        self.assertFalse(self.pic.exists())
        self.assertEqual(self.out.read_bytes(),self.payload)
        self.assertEqual(self.operation()["state"],"done")
        self.assertEqual(self.db.execute("PRAGMA integrity_check").fetchone()[0],"ok")
        self.assertFalse(self.db.execute("PRAGMA foreign_key_check").fetchall())

    def test_corrupt_backup(self):
        path=snapshots.save(self.db,self.folder,"manual")
        token=self.preview("restore",name=path.name)
        path.write_bytes(b"damaged")
        with self.assertRaises(ValueError):
            self.commit(token)
        self.assertEqual(review.item(self.db,1)["status"],"confirmed")

    def test_undo_interrupted_before_cleanup(self):
        self.act("move",ids=[1])
        parent=self.operation()["id"]
        self.act("finish",id=parent)
        with patch("organizer.organize.executor.dispose",side_effect=PermissionError("busy")):
            result=self.commit(self.preview("undo",id=parent))
        self.assertTrue(result["errors"])
        reverse=self.db.execute("SELECT id FROM operations WHERE kind='undo_move'").fetchone()[0]
        self.act("recheck",id=reverse)
        self.assertEqual(self.pic.read_bytes(),self.out.read_bytes())
        self.act("finish",id=reverse)
        self.assertEqual(self.pic.read_bytes(),self.payload)
        self.assertFalse(self.out.exists())
        self.assertEqual(self.operation()["state"],"undone")

    def test_source_replaced_before_final_confirmation(self):
        self.act("move",ids=[1])
        token=self.preview("finish",id=self.operation()["id"])
        self.pic.rename(self.src/"original.png")
        self.pic.write_bytes(self.payload)
        with self.assertRaises(ValueError):
            self.commit(token)
        self.assertTrue(self.pic.exists() and self.out.exists())

    def test_abort_before_backup(self):
        token=self.preview("move",ids=[1])
        with patch("organizer.organize.snapshots.save",side_effect=OSError("full")):
            with self.assertRaises(OSError):
                self.commit(token)
        self.assertFalse(self.out.exists())
        self.assertEqual(self.pic.read_bytes(),self.payload)
        self.assertIsNone(self.operation())

    def test_batch_name_reservations(self):
        nested=self.src/"sub"
        nested.mkdir()
        (nested/self.pic.name).write_bytes(self.payload)
        scan.run(self.db,self.config,progress=lambda _:None)
        review.apply(self.db,self.folder,dict(action="class",category="01",ids=[2],revision=1))
        self.act("copy",ids=[1,2])
        self.assertEqual(self.out.read_bytes(),self.payload)
        self.assertEqual(self.out.with_name("测试_2.png").read_bytes(),self.payload)
        self.assertEqual(self.db.execute("SELECT count(DISTINCT batch) FROM operations").fetchone()[0],1)
