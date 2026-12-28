import csv
import hashlib
import io
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image,ImageEnhance

from organizer import scan,storage
from organizer.web import queries,review
from organizer.web.server import GalleryReader
from organizer.search import duplicates,exports,vectors,dates

ROOT=Path(__file__).resolve().parents[1]


class TextSearchTests(unittest.TestCase):
    def test_reuse_and_release(self):
        search=vectors.TextSearch()
        self.addCleanup(search.release)
        with patch.object(vectors,"Models") as models,patch.object(vectors,"embed") as embed:
            search("花")
            old=search.timer
            search("草")
            models.assert_called_once_with(2048)
            self.assertEqual(embed.call_count,2)
            with patch("threading.current_thread",return_value=old):
                search._expire()
            models.return_value.release.assert_not_called()
            with patch("threading.current_thread",return_value=search.timer):
                search._expire()
            models.return_value.release.assert_called_once()
            self.assertIsNone(search.model)
            self.assertIsNone(search.timer)

    def test_error_releases_search_model(self):
        search=vectors.TextSearch()
        with patch.object(vectors,"Models") as models,patch.object(vectors,"embed",side_effect=ValueError):
            with self.assertRaises(ValueError):
                search("花")
            models.return_value.release.assert_called_once()
            self.assertIsNone(search.model)


class SearchTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(tmp.cleanup)
        base=Path(tmp.name)
        self.folder=base/"db"
        self.src=base/"samples"
        self.src.mkdir()
        self.db=self.enterContext(storage.database(self.folder))
        review.upgrade(self.db,self.folder)
        review.views(self.db)
        for name in ("dog.jpg","astronaut.png"):
            shutil.copyfile(ROOT/name,self.src/name)
        shutil.copyfile(self.src/"dog.jpg",self.src/"copy.jpg")
        with Image.open(self.src/"dog.jpg") as im:
            im.resize((300,240)).save(self.src/"scaled.jpg")
            im.save(self.src/"compressed.jpg",quality=28)
            ImageEnhance.Color(im).enhance(.7).save(self.src/"color.png")
            im.crop((36,36,im.width-36,im.height-36)).save(self.src/"crop.png")
        self.plan=scan.plan([self.src],[],base/"out",self.folder)
        scan.run(self.db,self.plan,progress=lambda _:None)
        self.ids=dict(self.db.execute("SELECT name,version FROM files"))

    def vector(self,name,values,encoder=vectors.ENCODER):
        with self.db:
            self.db.execute("INSERT INTO features VALUES(?,?,?,?)",
                            (self.ids[name],encoder,len(values),np.array(values,dtype="<f4").tobytes()))

    def edit(self,action,ids,**params):
        rev=self.db.execute("SELECT revision FROM review_settings").fetchone()[0]
        review.apply(self.db,self.folder,dict(action=action,ids=ids,revision=rev,**params))

    def test_review_queue_preserves_filtered_similarity_order(self):
        self.vector("dog.jpg",[1,0])
        self.vector("copy.jpg",[1,0.1])
        self.vector("scaled.jpg",[1,0.5])
        self.vector("astronaut.png",[1,0.01])
        request=dict(similar=self.ids["dog.jpg"],q="jpg")
        reader=GalleryReader(self.folder)
        self.addCleanup(reader.close)
        items=reader.read(request)["items"]
        ids=reader.read(dict(request,reviewQueue=True))["ids"]
        self.assertEqual(ids,[self.ids["copy.jpg"],self.ids["scaled.jpg"]])
        self.assertEqual(ids,[i["version"] for i in items])

    def test_pre_ai_cleanup(self):
        from organizer.ai import candidates
        from organizer.organize import rejections
        result=duplicates.detect(self.db)
        before=candidates.scope(self.db,1)
        choice=dict(token=result["token"],allExact=True,rule="old")
        self.assertEqual(duplicates.choose(self.db,self.folder,result,choice)["count"],1)
        rows=rejections.marks(self.db,self.folder,{})["rows"]
        self.assertEqual(set(before)-set(candidates.scope(self.db,1)),{rows[0]["version"]})
        self.assertEqual(duplicates.detect(self.db)["exact"],0)
        with self.assertRaises(ValueError):
            duplicates.choose(self.db,self.folder,result,choice)
        rejections.marks(self.db,self.folder,dict(action="remove",items=rows))
        self.assertEqual(candidates.scope(self.db,1),before)
        keep=result["groups"][1]["items"][0]
        duplicates.choose(self.db,self.folder,result,dict(token=result["token"],group=1,keep=keep["version"]))
        self.assertNotIn(keep["version"],rejections.marked_ids(self.db))
        Path(keep["path"]).write_bytes(b"changed")
        with self.assertRaises(ValueError):
            rejections.check_keepers(self.db,self.folder,rejections.marked_ids(self.db))

    def test_exact_and_near(self):
        def hashes():
            return {p.name:hashlib.sha256(p.read_bytes()).digest() for p in self.src.iterdir()}
        before=hashes()
        result=duplicates.detect(self.db)
        self.assertEqual((result["exact"],result["near"]),(1,1))
        exact,near=result["groups"]
        self.assertEqual({r["name"] for r in exact["items"]},{"dog.jpg","copy.jpg"})
        names={r["name"] for r in near["items"]}
        self.assertTrue({"crop.png","scaled.jpg","compressed.jpg","color.png"}<=names)
        self.assertNotIn("astronaut.png",names)
        self.assertEqual(before,hashes())

    def test_changed_and_hidden(self):
        self.edit("exclude",[self.ids["astronaut.png"]])
        self.edit("ignore",[self.ids["scaled.jpg"]])
        (self.src/"copy.jpg").write_bytes(b"changed after scan")
        result=duplicates.detect(self.db)
        self.assertEqual(result["total"],5)
        self.assertEqual(len(result["errors"]),1)
        self.assertFalse(result["exact"])

    def test_report(self):
        result=duplicates.detect(self.db)
        item=result["groups"][0]["items"][0]
        item["name"]="=123<script>"
        self.assertIn("&lt;script&gt;",exports.report(result,"html"))
        rows=list(csv.reader(io.StringIO(exports.report(result,"csv"))))
        self.assertEqual(rows[1][2],"'=123<script>")
        self.assertEqual(rows[1][7],item["sha256"])

    def test_similar_rank(self):
        self.vector("dog.jpg",[1,0])
        self.vector("copy.jpg",[1,0])
        self.vector("astronaut.png",[0,1])
        self.vector("color.png",[1,0],"other")
        rows=queries.library(self.db,{"similar":self.ids["dog.jpg"]})["items"]
        self.assertEqual([r["name"] for r in rows],["copy.jpg","astronaut.png"])
        self.assertEqual([r["score"] for r in rows],[1,0])
        with self.assertRaises(ValueError):
            queries.library(self.db,{"similar":self.ids["scaled.jpg"]})

    def test_near_tie_prefers_exact_match_over_lower_id(self):
        self.vector("dog.jpg",[1,0])
        near,exact=sorted(["copy.jpg","scaled.jpg"],key=self.ids.get)
        self.vector(near,[1,0.0001])
        self.vector(exact,[1,0])
        rows=queries.library(self.db,{"similar":self.ids["dog.jpg"]})["items"]
        self.assertEqual([r["name"] for r in rows],[exact,near])

    def test_search_cache_filter_change_and_commit(self):
        for name,v in [("dog.jpg",[1,0]),("copy.jpg",[1,0]),("astronaut.png",[0,1])]:
            self.vector(name,v)
        reader=GalleryReader(self.folder)
        self.addCleanup(reader.close)
        read=reader.read
        with patch.object(vectors,"text_vector",return_value=np.array([1,0],dtype=np.float32)) as encode:
            rows=read({"semantic":"狗"})["items"]
            self.assertEqual(len(rows),3)
            self.assertEqual([r["version"] for r in rows[:2]],sorted([self.ids["dog.jpg"],self.ids["copy.jpg"]]))
            self.assertEqual(read({"semantic":"狗","pageSize":100})["items"],rows)
            encode.assert_called_once()
            index=next(iter(reader.features.values()))
            near=read({"similar":self.ids["dog.jpg"]})["items"]
            self.assertIs(index,next(iter(reader.features.values())))
            self.assertEqual([r["name"] for r in near],["copy.jpg","astronaut.png"])
            self.assertEqual(read({"semantic":"狗","q":"dog"})["total"],1)
            self.assertEqual(read({"semantic":"狗","q":"missing"})["total"],0)
            self.assertEqual(read({"semantic":"狗"})["total"],3)
            self.edit("exclude",[self.ids["copy.jpg"]])
            self.assertEqual(read({"semantic":"狗"})["total"],2)
            self.assertEqual(read({"semantic":"狗","status":"hidden"})["total"],0)
            with self.assertRaises(ValueError):
                read({"similar":self.ids["copy.jpg"]})
            reader.discard()
            self.assertFalse(reader.features or reader.matches or reader.expiry)

    def test_invalid_vectors_and_memory_fallback(self):
        for name,values in [("dog.jpg",[1,0]),("copy.jpg",[0,0]),("scaled.jpg",[np.nan,1]),
                            ("astronaut.png",[-1,0]),("color.png",[1,0,1])]:
            self.vector(name,values)
        self.vector("crop.png",[])
        features={}
        with patch.object(vectors,"MAX_FEATURE_BYTES",1):
            result=queries.library(self.db,dict(similar=self.ids["dog.jpg"]),features=features)
        self.assertEqual([(x["name"],x["score"]) for x in result["items"]],[("astronaut.png",-1)])
        self.assertFalse(features)
        with self.assertRaises(ValueError):
            queries.library(self.db,dict(similar=self.ids["crop.png"]))

    def test_semantic_tag_date(self):
        self.vector("dog.jpg",[1,0])
        self.vector("astronaut.png",[0,1])
        dog=self.ids["dog.jpg"]
        self.edit("create",[],name="测试标签")
        self.edit("add",[dog],tag=1)
        with self.db:
            self.db.execute("UPDATE exif SET capture_time='2020:02:29 12:23:34' WHERE version=?",(dog,))
        with patch("organizer.search.vectors.text_vector",return_value=np.array([1,0])):
            result=queries.library(self.db,dict(semantic="白色的狗",tag="1",fromDate="2020-02-29",toDate="2020-02-29"))
            self.assertEqual(result["total"],1)
            self.assertEqual(result["items"][0]["dateSource"],"拍摄时间")
        self.assertEqual(dates.date_info("invalid",1000000000,0)[1],"文件创建")
        self.assertEqual(dates.date_info(None,0,1000000000)[1],"文件修改")
        with self.assertRaises(ValueError):
            queries.library(self.db,dict(fromDate="2024-03-01",toDate="2023-03-01"))
