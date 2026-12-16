import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from pillow_heif.as_plugin import HeifImageFile

from organizer import metadata,scan,storage
from organizer.ai import frames
from organizer.web import jobs,review

ROOT=Path(__file__).resolve().parents[1]


class HeicTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(tmp.cleanup)
        base=Path(tmp.name)
        self.folder=base/"db"
        src=base/"pictures"
        src.mkdir()
        self.path=src/"sample.heic"
        fields=Image.Exif()
        fields[271]="Test"
        fields[272]="Sample"
        fields[36867]="2024:05:06 01:02:03"
        Image.new("RGB",(128,96),"green").save(self.path,"HEIF",exif=fields)
        (base/"out").mkdir()
        self.config=dict(roots=[str(src)],target=str(base/"out"))
        self.db=self.enterContext(storage.database(self.folder))
        review.upgrade(self.db,self.folder)
        review.views(self.db)

    def index(self,deep=False):
        plan=jobs.plan(self.folder,dict(self.config,deep=deep))
        self.assertEqual(plan["deep"],deep)
        return scan.run(self.db,plan,progress=lambda _:None)

    def test_heic_tagging_uses_primary_pixels(self):
        from organizer.ai import engine
        from test_ai import fake
        self.index()
        self.assertEqual(jobs.ai_tasks(self.db,{})["tasks"][0]["heic"],1)
        model=fake()
        model.predict_tags.return_value=set()
        result=engine.execute(self.db,1,model,tag_model="qwen",progress=lambda _:None)
        self.assertEqual(result["处理情况"],{"pending":1})
        im=model.predict_tags.call_args.args[0][0]
        self.assertEqual(im.size,(128,96))
        self.assertGreater(im.getpixel((25,25))[1],100)

    def test_header_and_deep_check(self):
        full=metadata.read(self.path,True)
        with patch.object(HeifImageFile,"load",side_effect=OSError("bad pixels")):
            self.assertEqual(metadata.read(self.path,False),full)
            with self.assertRaises(OSError):
                metadata.read(self.path,True)
        self.assertEqual(self.index()["counts"],{"new":1})
        self.assertEqual(self.index()["counts"],{"unchanged":1})
        self.assertEqual(self.index(True)["counts"],{"verified":1})
        self.assertEqual(self.db.execute("SELECT count(*) FROM versions").fetchone()[0],1)
        self.assertEqual(self.db.execute("SELECT make FROM exif").fetchone()[0],"Test")

    def test_reject_unreadable_before_confirmation(self):
        self.index()
        with patch.object(frames,"_heif_frame",side_effect=OSError("cannot decode")):
            with self.assertRaisesRegex(OSError,"HEIC / HEIF 主图解码失败"):
                review.apply(self.db,self.folder,dict(action="class",revision=0,ids=[1],category="01"))
        self.assertEqual(review.item(self.db,1)["status"],"pending")
        self.assertEqual(self.db.execute("SELECT count(*) FROM reviews").fetchone()[0],0)

    def test_preview_is_independent_and_content_checked(self):
        self.index()
        row=review.item(self.db,1)
        first=frames.read(row)[0]
        expected=first.tobytes()
        first.putpixel((0,0),(255,0,0))
        with patch.object(HeifImageFile,"load",side_effect=AssertionError("redundant decode")):
            self.assertEqual(frames.read(row)[0].tobytes(),expected)
        content=self.path.read_bytes()
        self.path.write_bytes(content[:-1]+bytes([content[-1]^1]))
        row["mtime_ns"]=self.path.stat().st_mtime_ns
        with self.assertRaisesRegex(ValueError,"内容变化"):
            frames.read(row)
