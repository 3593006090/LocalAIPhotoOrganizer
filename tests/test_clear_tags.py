from unittest.mock import patch

import test_v2
from organizer import schemes
from organizer.web import board, review
from organizer.web.clear_tags import clear


class ClearTags(test_v2.Prepared):
    def preview(self):
        self.rev=self.scalar("SELECT revision FROM review_settings")
        return clear(self.db,self.folder,dict(revision=self.rev,preview=True))

    def commit(self,preview):
        return clear(self.db,self.folder,dict(revision=self.rev,confirm=preview["token"]))

    def test_all_and_recognition(self):
        sources={p:p.read_bytes() for p in self.src.iterdir()}
        self.save(self.entry(1,target="插画"))
        review.apply(self.db,self.folder,dict(action="custom",ids=[2],names=["旅行"],
                     revision=self.scalar("SELECT revision FROM review_settings")))
        preview=self.preview()
        self.assertEqual((preview["count"],preview["confirmed"]),(3,1))
        self.assertTrue(review.tags(self.db,2))
        backups=set(self.folder.glob("review-*.sqlite3"))
        self.commit(preview)
        self.assertEqual(len(set(self.folder.glob("review-*.sqlite3"))-backups),1)
        self.assertEqual(self.preview()["count"],0)
        for v in (1,2,3):
            self.assertFalse(review.tags(self.db,v))
            info=board.info(self.db,v)
            self.assertFalse(info["selected"])
            self.assertIsNone(info["destination"])
            self.assertEqual(info["state"],"pending")
        self.assertEqual(self.scalar("SELECT count(*) FROM suggestions"),3)
        self.assertEqual({p:p.read_bytes() for p in self.src.iterdir()},sources)
        with self.db:
            self.db.execute("INSERT INTO ai_runs SELECT 2,task,config,'done',NULL,NULL FROM ai_runs WHERE id=1")
            schemes.publish(self.db,2,1,self.plan,dict(matches=["插画"],extras=[]))
        self.assertEqual(board.info(self.db,1)["selected"],["插画"])

    def test_guards(self):
        preview=self.preview()
        with self.assertRaises(ValueError):
            clear(self.db,self.folder,dict(revision=self.rev))
        with patch("organizer.organize.snapshots.save",side_effect=OSError),self.assertRaises(OSError):
            self.commit(preview)
        self.assertEqual(preview,self.preview())
        self.save(self.entry(1,target="插画"))
        with self.assertRaises(ValueError):
            self.commit(preview)
        self.assertEqual(board.info(self.db,1)["destination"],"插画")
