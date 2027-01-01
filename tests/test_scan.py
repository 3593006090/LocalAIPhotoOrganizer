import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from organizer import scan,storage

ROOT=Path(__file__).resolve().parents[1]


class ScanTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(temp.cleanup)
        self.base=Path(temp.name)
        self.a=self.base/"手机"
        self.b=self.base/"电脑"
        self.sub=self.a/"nested"
        self.target=self.a/"out"
        self.skip=self.b/"skip"
        self.data=self.base/"state"
        for p in (self.sub,self.target,self.skip):
            p.mkdir(parents=True)
        self.cfg=scan.plan([self.a,self.sub,self.b],[self.skip],self.target,self.data)
        self.db=self.enterContext(storage.database(self.data))

    def execute_scan(self,**kwargs):
        return scan.run(self.db,self.cfg,progress=lambda msg:None,**kwargs)

    def rows(self,sql):
        return self.db.execute(sql).fetchall()

    def test_junction_and_new_root(self):
        import _winapi
        another = self.base/"another"
        another.mkdir()
        Image.new("RGB", (16,16)).save(another/"sample.png")
        link = self.a/"alias"
        _winapi.CreateJunction(str(another), str(link))
        try:
            self.assertTrue(link.is_junction())
            self.execute_scan()
            self.assertEqual(self.rows("SELECT count(*) FROM files")[0][0], 0)
            self.cfg = scan.plan([self.a,self.sub,self.b,another],[self.skip],self.target,self.data)
            self.execute_scan()
            self.assertEqual(self.rows("SELECT count(*) FROM files")[0][0], 1)
            self.assertEqual(self.rows("SELECT path FROM files")[0][0], str(another/"sample.png"))
        finally:
            link.rmdir()

    def test_resume_missing(self):
        for i in range(2):
            Image.new("RGB",(10,10)).save(self.a/f"{i}.png")
        self.execute_scan(limit=1)
        first=Path(self.rows("SELECT path FROM files")[0][0])
        first.rename(self.base/"outside.png")
        result=self.execute_scan(resume=1)
        self.assertEqual(result["missing"],1)
        self.assertEqual(len(self.rows("SELECT * FROM files WHERE state='online'")),1)

    def test_resume_changed(self):
        for i in range(2):
            Image.new("RGB",(10,10)).save(self.a/f"{i}.png")
        self.execute_scan(limit=1)
        first=Path(self.rows("SELECT path FROM files")[0][0])
        Image.new("RGB",(42,30)).save(first)
        self.execute_scan(resume=1)
        self.assertEqual(self.rows("SELECT count(*) FROM versions WHERE width=42")[0][0],1)

    def test_return_same_file(self):
        photo=self.a/"original.png"
        Image.new("RGB",(16,16)).save(photo)
        self.execute_scan()
        away=photo.rename(self.base/"outside.png")
        self.assertEqual(self.execute_scan()["missing"],1)
        away.rename(photo)
        self.assertEqual(self.execute_scan()["counts"],{"restored":1})
        self.assertEqual(len(self.rows("SELECT * FROM images")),1)

    def test_path_reused(self):
        original=self.a/"a.png"
        Image.new("RGB",(8,8)).save(original)
        self.execute_scan()
        original.rename(self.a/"b.png")
        Image.new("RGB",(20,20)).save(original)
        self.assertEqual(self.execute_scan()["counts"],{"new":1,"moved":1})
        self.assertEqual(self.rows("SELECT name FROM files WHERE image=1")[0][0],"b.png")
        self.assertEqual(self.rows("PRAGMA foreign_key_check"),[])

    def test_partial_folder(self):
        from unittest.mock import patch
        blocked=self.b/"blocked"
        blocked.mkdir()
        Image.new("RGB",(8,8)).save(blocked/"old.png")
        self.execute_scan()
        (blocked/"old.png").rename(self.base/"away.png")
        Image.new("RGB",(9,9)).save(self.b/"later.png")
        real=os.scandir
        def denied(path):
            if path==blocked:
                raise PermissionError("access denied")
            return real(path)
        with patch("organizer.scan.os.scandir",denied):
            result=self.execute_scan()
        self.assertEqual(result["state"],"partial")
        self.assertEqual(result["errors"][0]["path"],str(blocked))
        self.assertEqual(result["counts"],{"new":1})
        self.assertEqual(result["missing"],0)
        self.assertEqual(self.execute_scan()["missing"],1)

    def test_swap_names(self):
        a,b=self.a/"a.png",self.a/"b.png"
        Image.new("RGB",(8,8)).save(a)
        Image.new("RGB",(12,12)).save(b)
        self.execute_scan()
        temp=a.rename(self.base/"hold.png")
        b.rename(a)
        temp.rename(b)
        self.assertEqual(self.execute_scan()["counts"],{"moved":2})
        pairs=self.rows("SELECT original_name,name FROM images JOIN files ON id=image")
        self.assertEqual(dict(pairs),{"a.png":"b.png","b.png":"a.png"})
        self.assertEqual(self.rows("PRAGMA foreign_key_check"),[])

    def test_hard_links_stay_separate(self):
        a,b=self.a/"a.png",self.a/"b.png"
        Image.new("RGB",(16,16)).save(a)
        os.link(a,b)
        self.assertEqual(self.execute_scan()["counts"],{"new":2})
        self.assertEqual(self.execute_scan()["counts"],{"unchanged":2})

    def test_formats(self):
        from organizer import metadata
        exif=Image.Exif()
        exif[271]="sample"
        exif[274]=6
        exif[36867]="2024:05:06 01:02:03"
        im=Image.new("RGB",(48,32),"green")
        for fmt in ("JPEG","PNG","WEBP","HEIF"):
            im.save(self.sub/("x."+fmt),fmt,exif=exif)
        frames=[Image.new("RGB",(8,8),(i*40,0,0)) for i in range(5)]
        frames[0].save(self.a/"demo.gif",save_all=True,append_images=frames[1:])
        cr2=self.b/"test.CR2"
        shutil.copyfile(ROOT/"rawpy-main/test/RAW_CANON_5DMARK2_PREPROD.CR2",cr2)
        before=hashlib.sha256(cr2.read_bytes()).hexdigest()
        for p in (self.target,self.skip):
            im.save(p/"ignored.png")
        (self.b/"bad.jpg").write_bytes(b"bad")
        (self.a/"notes.txt").write_bytes(b"text")
        result=self.execute_scan()
        self.assertEqual(result["counts"],{"new":6,"failed":2},result)
        self.assertEqual(len(result["errors"]),2)
        self.assertEqual(self.rows("SELECT frames FROM versions WHERE format='GIF'")[0][0],"[0, 2, 4]")
        self.assertEqual(self.rows("SELECT count(*) FROM exif WHERE orientation=6 AND make='sample'")[0][0],4)
        self.assertEqual(self.rows("SELECT count(*) FROM exif WHERE model LIKE '%5D%'")[0][0],1)
        self.assertEqual(self.rows("SELECT preview FROM versions WHERE format='RAW'")[0][0],"embedded-jpeg")
        self.assertEqual(hashlib.sha256(cr2.read_bytes()).hexdigest(),before)
        self.assertEqual(self.rows("SELECT sha256 FROM files WHERE name='test.CR2'")[0][0],before)
        self.assertEqual(self.rows("PRAGMA foreign_key_check"),[])

    def test_phone_folder(self):
        from organizer.ai.frames import decode

        cache = self.a/".gs_fs6"/"0"
        cache.mkdir(parents=True)
        for path in (cache/"0.jpg", self.a/".nomedia", self.a/".DS_Store", self.a/"broken.jpg"):
            path.write_bytes(b"invalid")
        (self.a/"clip.MP4").write_bytes(b"\x00\x00\x00\x18ftypisom")
        image = Image.new("RGB", (24, 16), "red")
        image.save(cache/"valid.jpg")
        image.save(self.a/"renamed.mp4", "PNG")
        image.save(self.a/"sample.bmp")
        image.save(self.a/"multi.jpeg", "MPO", save_all=True,
                   append_images=[Image.new("RGB", image.size, "blue")])
        report = self.execute_scan()
        self.assertEqual(report["counts"], {"new":4, "failed":1, "video":1,
                         "system_file":2, "unreadable_cache":1}, report)
        self.assertEqual(len(report["errors"]), 1)
        for name, fmt in (("multi.jpeg", "MPO"), ("sample.bmp", "BMP")):
            self.assertEqual(report["indexed_formats"][fmt], 1)
            for preview in (True, False):
                frames = decode({"format":fmt}, (self.a/name).read_bytes(), first_only=preview)
                self.assertEqual(len(frames), 1)
                self.assertGreater(frames[0].getpixel((0, 0))[0], 240)

    def test_video_and_cache_rescan(self):
        cache = self.a/".gs_fs0"
        cache.mkdir()
        (cache/"corrupt.png").write_bytes(b"bad")
        (cache/"1.JPG").write_bytes(b"bad")
        (self.a/"clip.MOV").write_bytes(b"\x00\x00\x00\x14ftypqt  ")
        video = self.a/"renamed.avi"
        Image.new("RGB", (16,16)).save(video, "WEBP")
        counts = {"failed":1, "unreadable_cache":1, "video":1}
        self.assertEqual(self.execute_scan()["counts"], dict(counts, new=1))
        self.assertEqual(self.execute_scan()["counts"], dict(counts, unchanged=1))
        video.write_bytes(b"RIFF1234AVI ")
        self.assertEqual(self.execute_scan()["counts"], dict(counts, failed=2))
        self.assertEqual(self.rows("SELECT state FROM files")[0][0], "failed")

    def test_incremental(self):
        one=self.sub/"a.png"
        two=self.b/"b.png"
        Image.new("RGB",(16,16)).save(one)
        shutil.copyfile(one,two)
        self.assertEqual(self.execute_scan()["counts"],{"new":2})
        self.assertEqual(self.execute_scan()["counts"],{"unchanged":2})
        renamed=self.b/"moved.png"
        two.rename(renamed)
        Image.new("RGB",(12,12)).save(one)
        self.assertEqual(self.execute_scan()["counts"],{"updated":1,"moved":1})
        self.assertEqual(len(self.rows("SELECT * FROM images")),2)
        self.assertEqual(self.rows("SELECT original_name FROM images JOIN files ON images.id=files.image WHERE name='moved.png'")[0][0],"b.png")
        renamed.unlink()
        self.assertEqual(self.execute_scan()["missing"],1)
        self.assertEqual(self.rows("PRAGMA integrity_check")[0][0],"ok")
        self.assertEqual(self.rows("PRAGMA foreign_key_check"),[])

    def test_pause_and_offline(self):
        for i in range(3):
            Image.new("RGB",(16,16)).save(self.a/f"{i}.png")
        first=self.execute_scan(limit=1)
        self.assertEqual(first["state"],"paused")
        self.assertEqual(self.execute_scan(resume=first["task"])["counts"],{"new":3})
        self.b.rename(self.base/"offline")
        with self.assertRaises(OSError):
            self.execute_scan()
        self.assertEqual(len(self.rows("SELECT * FROM files WHERE state='online'")),3)

    def test_safety(self):
        with self.assertRaises(ValueError):
            scan.plan([self.a],[],self.base,self.data)
        with self.assertRaises(ValueError):
            scan.plan([self.a],[],self.target,self.a/"data")
        with self.assertRaises(OSError):
            with storage.database(self.data):
                self.fail("second writer")

    def test_deep_and_corrupt(self):
        path=self.a/"photo.png"
        Image.new("RGB",(16,16),"red").save(path,compress_level=0)
        self.execute_scan()
        original=path.stat()
        Image.new("RGB",(16,16),"blue").save(path,compress_level=0)
        self.assertEqual(path.stat().st_size,original.st_size)
        os.utime(path,ns=(original.st_atime_ns,original.st_mtime_ns))
        self.cfg["deep"]=True
        self.assertEqual(self.execute_scan()["counts"],{"updated":1})
        self.assertEqual(self.execute_scan()["counts"],{"verified":1})
        path.write_bytes(b"broken")
        self.assertEqual(self.execute_scan()["counts"],{"failed":1})
        self.assertEqual(self.rows("SELECT state FROM files")[0][0],"failed")
        self.assertEqual(len(self.rows("SELECT * FROM versions")),2)

    def test_cancel_and_changed_scope(self):
        for i in range(2):
            Image.new("RGB",(8,8)).save(self.b/f"{i}.png")
        self.execute_scan(limit=1)
        with self.assertRaises(ValueError):
            scan.run(self.db,dict(self.cfg,deep=True),resume=1)
        with self.assertRaises(ValueError):
            self.execute_scan()
        self.assertEqual(storage.cancel(self.db,1)["state"],"cancelled")
        self.assertEqual(self.execute_scan()["counts"],{"new":1,"unchanged":1})

    def test_bad_raw_does_not_block_batch(self):
        (self.a/"empty.Cr3").write_bytes(b"")
        (self.a/"broken.NeF").write_bytes(b"II*\0")
        Image.new("RGB",(8,8),"red").save(self.a/"fake.ARW",format="JPEG")
        Image.new("RGB",(8,8),"blue").save(self.a/"valid.jpg")
        self.execute_scan()
        self.assertEqual([r[0] for r in self.rows("SELECT name FROM files")],["valid.jpg"])
        self.assertEqual(len(self.rows("SELECT * FROM errors")),3)

    def test_raw_fallback(self):
        from organizer.metadata import raw_preview
        from unittest.mock import Mock
        raw=Mock()
        raw.extract_thumb.side_effect=OSError("preview unavailable")
        import numpy as np
        raw.postprocess.return_value=np.zeros((2,3,3),dtype=np.uint8)
        image, method=raw_preview(raw)
        image.close()
        self.assertEqual(method,"libraw")
        raw.postprocess.assert_called_once_with(half_size=True)

    def test_preview(self):
        internal=ROOT/".local-index"
        before=internal.exists()
        child=subprocess.run([sys.executable,"-X","utf8","-m","organizer","--root",str(self.a),
                              "--target",str(self.target)],capture_output=True,encoding="utf8",timeout=30)
        self.assertEqual(child.returncode,0,child.stderr)
        self.assertIn("未执行",child.stdout)
        self.assertEqual(internal.exists(),before)

    def test_cli_end_to_end(self):
        # Run a copy of the package so the CLI cannot open the project index.
        package=self.base/"src"/"organizer"
        shutil.copytree(ROOT/"src"/"organizer",package)
        Image.new("RGB",(10,10)).save(self.a/"一.png")
        env=dict(os.environ,PYTHONPATH=str(package.parent))
        def cli(*args):
            return subprocess.run([sys.executable,"-X","utf8","-m","organizer",*args],
                                  cwd=self.base,env=env,timeout=30,capture_output=True,
                                  encoding="utf8",check=True).stdout
        scope=["--root",str(self.a),"--target",str(self.target)]
        cli(*scope)
        self.assertFalse((self.base/".local-index").exists())
        first=cli(*scope,"--confirm")
        self.assertIn('"new": 1',first)
        self.assertIn("新增 1 项",first)
        self.assertIn('"unchanged": 1',cli(*scope,"--confirm"))
        self.assertIn('"PNG": 1',cli("--report","1","--confirm"))

    def test_foreign_database(self):
        import sqlite3
        folder=self.base/"foreign"
        folder.mkdir()
        path=folder/"index.sqlite3"
        db=sqlite3.connect(path)
        db.execute("PRAGMA user_version=42")
        db.close()
        before=path.read_bytes()
        with self.assertRaises(ValueError):
            with storage.database(folder):
                self.fail("foreign database accepted")
        self.assertEqual(path.read_bytes(),before)

    def test_crash(self):
        for i in range(3):
            Image.new("RGB",(24,24)).save(self.sub/f"{i}.png")
        folder=self.base/"crash"
        config=dict(self.cfg,folder=str(folder))
        code="""import os,sys,json
from pathlib import Path
from organizer import scan,storage
cfg=json.loads(sys.argv[1])
with storage.database(Path(cfg['folder'])) as db:
    scan.run(db,cfg,progress=lambda msg: os._exit(17) if 'ETA' in msg else None)
"""
        import json
        # A killed scan cannot close its decoder pool. Track only this child's
        # workers so orphan processes cannot retain the test runner's pipes.
        import psutil
        workers=set()
        with subprocess.Popen([sys.executable,"-c",code,json.dumps(config)]) as child:
            try:
                parent=psutil.Process(child.pid)
                import time
                deadline=time.monotonic()+60
                while child.poll() is None and time.monotonic()<deadline:
                    try:
                        workers.update(parent.children(recursive=True))
                    except psutil.NoSuchProcess:
                        break
                    time.sleep(.025)
                child.wait(timeout=5)
            finally:
                for process in workers:
                    try:
                        if process.is_running():
                            process.terminate()
                    except psutil.NoSuchProcess:
                        pass
        self.assertEqual(child.returncode,17)
        with storage.database(folder) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM versions").fetchone()[0],1)
            self.assertEqual(scan.run(db,config,resume=1)["counts"],{"new":3})
            self.assertEqual(db.execute("SELECT count(*) FROM versions").fetchone()[0],3)
