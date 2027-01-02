import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

from organizer import scan,storage
from organizer.ai.models import ENCODER
from organizer.oc import service
from organizer.organize import snapshots
from organizer.web import review,queries

ROOT=Path(__file__).resolve().parents[1]


def seed(base, artwork=None):
    src=base/"pictures"
    src.mkdir()
    folder=base/"state"
    for i in range(6):
        im=Image.new("RGB",(100,100),[(64,120,200),(61,130,200),(70,123,197),(201,94,64),(202,90,75),(40,44,60)][i])
        if artwork:
            im = artwork(i)
        im.save(src/f"item{i}.png")
    with storage.database(folder) as db:
        review.upgrade(db,folder)
        review.views(db)
        scan.run(db,scan.plan([src],[],base/"target",folder),progress=lambda _:None)
        with db:
            db.execute("INSERT INTO tags(name) VALUES('Furry')")
            for v in range(1,7):
                if v<=5:
                    db.execute("INSERT INTO manual_tags VALUES(?,1,1)",(v,))
                vec=np.array([1,v/100] if v<=3 else [v/100,1],dtype="<f4")
                db.execute("INSERT INTO features VALUES(?,?,?,?)",(v,ENCODER,len(vec),vec.tobytes()))
    return folder


class CharacterTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name)
        self.folder=seed(self.base)
        self.db=self.enterContext(storage.database(self.folder))
        review.views(self.db)

    def panel(self):
        return service.panel(self.db,"strict")

    def change(self,action,**data):
        data.setdefault("revision",self.panel()["revision"])
        return service.update(self.db,self.folder,dict(action=action,**data))

    def test_candidates_and_non_furry(self):
        p=self.panel()
        self.assertEqual(p["total"],5)
        self.assertEqual([len(g["ids"]) for g in p["candidates"]],[3,2])
        self.assertFalse(p["groups"])
        self.assertTrue(all(g["representative"] in g["ids"] for g in p["candidates"]))
        with self.assertRaises(ValueError):
            self.change("create",ids=[6],name="不符合")
        self.assertEqual(review.catalog(self.db),{1:"Furry"})

    def test_identical_content_never_forms_a_character_alone(self):
        with self.db:
            for a,b in [(1,2),(4,5)]:
                self.db.execute("UPDATE files SET sha256=(SELECT sha256 FROM files WHERE version=?) WHERE version=?",(a,b))
        panel=self.panel()
        group,=panel["candidates"]
        self.assertEqual(group["distinct"],2)
        self.assertCountEqual(group["ids"],[1,2,3])
        self.assertEqual(panel["loose"],[4,5])

    def test_invalid_features_are_not_manual_candidates(self):
        with self.db:
            self.db.execute("DELETE FROM features WHERE version=4")
            self.db.execute("UPDATE features SET vector=zeroblob(8) WHERE version=5")
        data=self.panel()
        self.assertEqual((data["total"],data["unavailable"]),(5,2))
        self.assertEqual(set(data["names"]),{1,2,3})
        for version in (4,5):
            with self.assertRaises(ValueError):
                self.change("create",ids=[version],name="无效")
        with self.assertRaises(ValueError):
            self.change("create",ids=[1],name="风景",confirm=True)

    def test_incompatible_feature_does_not_break_other_groups(self):
        self.change("create",ids=[1,2],name="测试",confirm=True)
        with self.db:
            self.db.execute("UPDATE features SET dimensions=3,vector=? WHERE version=1",
                            (np.ones(3,dtype="<f4").tobytes(),))
        panel=self.panel()
        self.assertEqual(panel["unavailable"],1)
        self.assertEqual(panel["groups"][0]["ids"],[2])
        self.assertEqual(panel["candidates"][0]["ids"],[4,5])

    def test_confirm_reference_and_hint(self):
        self.change("create",ids=[1,2],name="初始")
        self.assertNotIn("初始",review.snapshot(self.db,1)["tags"])
        self.change("confirm",group=1)
        self.change("rename",group=1,name="蓝色")
        self.change("references",group=1,ids=[2])
        data=self.panel()
        self.assertEqual(data["groups"][0]["references"],[2])
        self.assertEqual(data["suggestions"][3][0],1)
        self.assertEqual(data["groups"][0]["ids"],[1,2])
        self.assertEqual(queries.library(self.db,dict(tag=data["groups"][0]["tag"]))["total"],2)
        self.assertNotIn("蓝色",review.snapshot(self.db,3)["tags"])
        self.change("add",group=1,ids=[3])
        self.assertIn("蓝色",review.snapshot(self.db,3)["tags"])
        self.assertEqual(self.panel()["groups"][0]["references"],[2])

    def test_split_merge_and_exclude(self):
        self.change("create",ids=[1,2,3],name="甲",confirm=True)
        self.change("split",group=1,ids=[2,3],name="乙")
        self.assertNotIn("甲",review.snapshot(self.db,2)["tags"])
        self.change("confirm",group=2)
        self.change("merge",group=2,target=1)
        self.assertEqual(self.panel()["groups"][0]["ids"],[1,2,3])
        self.assertNotIn("乙",review.catalog(self.db).values())
        self.change("remove",group=1,ids=[2])
        self.change("exclude",ids=[2])
        self.assertEqual(self.panel()["excluded"],[2])
        self.change("restore",ids=[2])
        self.assertFalse(self.panel()["excluded"])
        self.assertEqual(self.db.execute("PRAGMA foreign_key_check").fetchall(),[])

    def test_multicharacter_and_revision(self):
        self.change("create",ids=[1],name="角色一",confirm=True)
        with self.assertRaises(ValueError):
            self.change("create",ids=[2],name="过期",revision=0)
        self.change("create",ids=[1,4],name="角色二",confirm=True)
        self.assertEqual(len(review.snapshot(self.db,1)["tags"]),3)
        self.change("dissolve",group=1)
        self.assertIn("角色二",review.snapshot(self.db,1)["tags"])
        self.assertEqual(len(self.panel()["groups"]),1)

    def test_furry_removed_and_ignore(self):
        self.change("create",ids=[1,2],name="示例",confirm=True)
        review.apply(self.db,self.folder,dict(action="remove",tag=1,ids=[1],revision=1))
        review.apply(self.db,self.folder,dict(action="ignore",ids=[2],revision=2))
        self.assertEqual(self.panel()["groups"][0]["ids"],[])
        self.assertNotIn("示例",review.snapshot(self.db,1)["tags"])

    def test_restore_v4_and_manual_furry_before_ai(self):
        old,=(s for s in snapshots.listing(self.folder) if s["reason"]!="升级至 v6 前")
        self.assertEqual(old["counts"]["files"],0)
        snapshots.restore(self.db,self.folder,old)
        self.assertEqual(self.db.execute("PRAGMA user_version").fetchone()[0],6)
        self.assertEqual(self.db.execute("PRAGMA foreign_key_check").fetchall(),[])
        self.assertFalse(self.panel()["groups"])
        review.apply(self.db,self.folder,dict(action="create",name="fUrRy",revision=self.panel()["revision"]))
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO tags(name) VALUES('Furry')")
        self.assertEqual(list(review.catalog(self.db).values()),["Furry"])

    def test_restore(self):
        self.change("create",ids=[1,2],name="原名",confirm=True)
        backup=snapshots.save(self.db,self.folder,"test")
        self.change("rename",group=1,name="新名")
        snapshots.restore(self.db,self.folder,snapshots.check(self.folder,backup.name))
        self.assertEqual(self.panel()["groups"][0]["name"],"原名")
        self.assertEqual(self.panel()["groups"][0]["references"],[1,2])
        self.assertEqual(self.db.execute("PRAGMA user_version").fetchone()[0],6)
