"""Project persistence tests with synthetic photos and private temporary indexes."""
import hashlib
import json
from contextlib import closing
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from organizer import projects, scan, storage
from organizer.organize import snapshots
from organizer.web import board, review

ROOT = Path(__file__).resolve().parents[1]


def seed(folder, source, target, name):
    config = scan.plan([source], [], target, folder)
    with storage.database(folder, existing=True) as db:
        scan.run(db, config, progress=lambda _: None)
        with db:
            db.execute("UPDATE review_settings SET config=json(?)", (
                json.dumps(config),))
        review.views(db)
        rev = db.execute("SELECT revision FROM review_settings").fetchone()[0]
        file = db.execute("SELECT version,sha256 FROM files ORDER BY version LIMIT 1").fetchone()
        board.save(db, folder, dict(revision=rev, entries=[dict(file, stamp=None,
                   selected=[name, "搜索项"], target=name,
                   add=[dict(name=name,path="结果/"+name), dict(name="搜索项",path=None)])]))


class ProjectStorageTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory(dir=ROOT)))

    def test_create_names_and_failed_publication(self):
        for name in ("", "..", "a.", "CON.txt", "a/b", "a\\b", "a:b", "a"*250):
            with self.subTest(name=name), self.assertRaises(ValueError):
                projects.new_location(self.base, name, [])
        a = projects.new_location(self.base, " 合成 工程 ", [])
        with patch.object(projects, "migrate", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                projects.create(a)
        self.assertEqual(list(self.base.iterdir()), [])
        projects.create(a)
        self.assertEqual(projects.inspect(a)["name"], "合成 工程")
        self.assertEqual(len(list(a.glob("*.sqlite3"))), 1)
        with self.assertRaises(ValueError):
            projects.new_location(self.base, a.name, [])
        with self.assertRaises(ValueError):
            projects.new_location(a, "嵌套工程", [a])
        with storage.reader(a) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM schemes").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT count(*) FROM files").fetchone()[0], 0)

    def test_shared_photos_and_snapshot_identity(self):
        a, b, source, out = (self.base/name for name in ("a", "b", "source", "out"))
        for folder in (a,b):
            projects.create(folder)
        source.mkdir()
        out.mkdir()
        for name in ("one.png", "two.png"):
            Image.new("RGB", (16, 16), color="yellow").save(source/name)
        before = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in source.iterdir()}
        seed(a, source, out, "海边")
        seed(b, source, out, "蓝色")
        for folder, tag in ((a,"海边"),(b,"蓝色"),(a,"海边")):
            with storage.reader(folder) as db:
                review.views(db)
                self.assertEqual(tuple(db.execute("SELECT version,destination FROM decisions").fetchone()), (1,"结果/"+tag))
                self.assertEqual(db.execute("SELECT count(*) FROM ai_runs").fetchone()[0], 0)
                self.assertEqual(db.execute("SELECT count(*) FROM operations").fetchone()[0], 0)
                self.assertEqual(db.execute("SELECT count(*) FROM tasks").fetchone()[0], 1)
        with storage.database(a, existing=True) as db:
            copy = snapshots.save(db, a, "测试")
        shutil.copyfile(copy, b/copy.name)
        shutil.copyfile(copy.with_suffix(".json"), (b/copy.name).with_suffix(".json"))
        info = projects.inspect(b)
        with self.assertRaisesRegex(ValueError, "不属于"):
            snapshots.check(b, copy.name, info["id"])
        self.assertEqual(before, {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in source.iterdir()})

    def test_reject_missing_empty_invalid_and_future(self):
        folder = self.base/"project"
        folder.mkdir()
        path = folder/"index.sqlite3"
        for contents in (None, b"", b"bad file"*50):
            if contents is not None:
                path.write_bytes(contents)
            with self.assertRaises(projects.ProjectError):
                projects.inspect(folder)
            self.assertEqual(path.read_bytes() if path.exists() else None, contents)
        path.unlink()
        with storage.database(folder) as db:
            db.execute("PRAGMA user_version=8")
        with self.assertRaisesRegex(projects.ProjectError, "版本不兼容"):
            projects.inspect(folder)
        with self.assertRaises(FileNotFoundError):
            with storage.database(self.base/"missing", existing=True):
                pass
        self.assertFalse((self.base/"missing").exists())

    def test_old_upgrade_and_transactional_rollback(self):
        for version in (5, 6):
            with self.subTest(version=version):
                folder=self.base/str(version)
                with storage.database(folder) as db:
                    for step in range(2, version+1):
                        with db:
                            db.executescript(Path(storage.__file__).with_name(f"{step:03}.sql").read_text(encoding="utf8"))
                    db.execute("INSERT INTO tags(name) VALUES('旧标签')")
                    db.commit()
                before=projects.inspect(folder)
                original=snapshots.verify
                def fail_v7(db):
                    if db.execute("PRAGMA user_version").fetchone()[0]==7:
                        raise ValueError("模拟验证错误")
                    original(db)
                with patch.object(snapshots,"verify",side_effect=fail_v7):
                    with self.assertRaises(ValueError):
                        projects.upgrade(folder,before)
                self.assertEqual(projects.inspect(folder)["version"],6)
                backups=snapshots.listing(folder)
                self.assertTrue(backups)
                with closing(sqlite3.connect(folder/backups[-1]["name"])) as db:
                    self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0],version)
                projects.upgrade(folder,projects.inspect(folder))
                info=projects.inspect(folder)
                projects.upgrade(folder,info)
                self.assertEqual(projects.inspect(folder)["id"],info["id"])
                rollback = snapshots.listing(folder,info["id"])[0]
                with storage.database(folder, existing=True) as db:
                    snapshots.restore(db,folder,rollback)
                    self.assertEqual(projects.project_info(db)["id"],info["id"])
                with storage.reader(folder) as db:
                    self.assertTrue(db.execute("SELECT id FROM tags WHERE name='旧标签'").fetchone())

    def test_process_lease(self):
        folder=self.base/"a"
        projects.create(folder)
        with projects.session_lock(folder):
            with self.assertRaisesRegex(projects.ProjectError,"正在使用"):
                projects.session_lock(folder)
        with projects.session_lock(folder):
            self.assertEqual(projects.inspect(folder)["version"],7)
