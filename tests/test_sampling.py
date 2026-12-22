import random
from unittest import TestCase
from unittest.mock import patch

import test_v2
from organizer.web import sampling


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

    def test_draw_three_thousand(self):
        db=self.db
        with db:
            db.executemany("INSERT INTO images(id) VALUES(?)",[(i,) for i in range(4,4001)])
            db.execute("""INSERT INTO versions(id,image,task,sha256)
                       SELECT id,id,1,printf('%064x',id) FROM images WHERE id>3""")
            db.execute("""INSERT INTO files(image,version,key,path,state,last_task,mtime_ns)
                       SELECT id,id,'sample'||id,'folder'||(id%10)||'/'||id,'online',1,1000000000
                       FROM images WHERE id>3""")
        sample=sampling.draw(db,dict(task=1,count=3000))
        self.assertEqual(sample["total"],4000)
        self.assertEqual(len(sample["items"]),3000)
        self.assertEqual(len({t["version"] for t in sample["items"]}),3000)

    def test_scope_and_visibility(self):
        with self.db:
            self.db.execute("INSERT INTO tasks(plan,state) SELECT plan,state FROM tasks WHERE id=1")
            self.db.execute("UPDATE files SET last_task=2 WHERE version=3")
            self.db.execute("INSERT INTO excluded_images SELECT image,key FROM files WHERE version=2")
        self.assertEqual([r["total"] for r in sampling.scopes(self.db)],[1,1])
        for task,expected in [(1,[1]),(2,[3]),(0,[1,3])]:
            result=sampling.draw(self.db,dict(task=task,count=3000))
            self.assertCountEqual([r["version"] for r in result["items"]],expected)
        for invalid in (0,3001,True,3.5,None):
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
