import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from organizer import scan, schemes, storage
from organizer.organize import snapshots
from organizer.web import review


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
