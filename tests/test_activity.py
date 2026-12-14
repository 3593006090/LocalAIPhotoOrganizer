"""Reader isolation, bounded history and controls while a background writer is active."""
import http.client
from io import BytesIO
import json
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import patch
from PIL import Image

from organizer import storage
from organizer.web.activity import Activity
from organizer.web.server import Server
from organizer.web import queries,review
from test_oc import seed,ROOT


class ActivityTests(unittest.TestCase):
    def test_notes_and_elapsed_do_not_finish_or_restart_tasks(self):
        activity=Activity()
        first=activity.snapshot(0)["finished"]
        with patch("organizer.web.activity.monotonic",side_effect=[10,15,18]):
            activity.publish("开始读取",kind="索引")
            self.assertEqual(activity.snapshot(first)["elapsed"],5)
            activity.publish("正在解码")
            activity.note("索引","等待当前步骤结束")
            state=activity.snapshot(first)
            self.assertEqual(state["elapsed"],8)
            self.assertEqual(state["finished"],first)
            self.assertTrue(state["busy"])
        activity.publish("完成",False)
        end=activity.snapshot(0)["finished"]
        activity.note("人工审核","已保存")
        state=activity.snapshot(end)
        self.assertEqual(state["finished"],end)
        self.assertIsNone(state["elapsed"])
        self.assertEqual(state["entries"][0]["kind"],"人工审核")

    def test_gallery_cache_tracks_other_commits(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
            folder=seed(Path(tmp))
            with Server(folder) as server,storage.database(folder) as writer:
                review.views(writer)
                read=server.gallery.read
                with patch.object(queries,"summary",wraps=queries.summary) as summary:
                    self.assertEqual(read({})["total"],6)
                    self.assertEqual(read({"category":"00"})["total"],6)
                    self.assertEqual(summary.call_count,1)
                    writer.execute("INSERT INTO review_state(version,confirmed,category) VALUES(1,1,'01')")
                    self.assertEqual(read({"status":"confirmed"})["total"],0)
                    writer.commit()
                    self.assertEqual(read({"status":"confirmed"})["total"],1)
                    self.assertEqual(read({"category":"01"})["total"],1)
                    self.assertEqual(summary.call_count,2)
                    self.assertFalse(server.gallery.db.in_transaction)

    def test_filtered_pages_reuse_only_current_matches(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
            folder=seed(Path(tmp))
            with Server(folder) as server,storage.database(folder) as writer:
                review.views(writer)
                read=server.gallery.read
                self.assertEqual(read({"tag":1})["total"],5)
                previous=next(iter(server.gallery.matches.values()))
                self.assertEqual(read({"tag":"1","pageSize":100})["total"],5)
                self.assertIs(previous,next(iter(server.gallery.matches.values())))
                self.assertEqual(read({"q":"item0"})["total"],1)
                self.assertEqual(read({"q":"none"})["total"],0)
                self.assertEqual(read({"tag":1})["total"],5)
                review.apply(writer,folder,dict(action="remove",ids=[1],tag=1,revision=0))
                self.assertEqual(read({"tag":1})["total"],4)
                self.assertEqual(len(server.gallery.matches),1)

    def test_rotated_jpeg_preview(self):
        source=Image.new("RGB",(1800,900),"red")
        source.paste("blue",(900,0,1800,900))
        exif=Image.Exif()
        exif[274]=6
        buf=BytesIO()
        source.save(buf,"JPEG",exif=exif)
        data=queries.render_preview({"format":"JPEG"},buf.getvalue())
        with Image.open(BytesIO(data)) as result:
            self.assertEqual(result.size,(224,448))
            self.assertGreater(result.getpixel((10,10))[0],200)
            self.assertGreater(result.getpixel((10,400))[2],200)
            self.assertFalse(result.getexif())

    def test_thumbnail_byte_limit(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
            folder=seed(Path(tmp))
            with Server(folder) as server:
                previews=server.previews
                previews.max_bytes=100
                with patch.object(queries,"render_preview",return_value=b"x"*60) as render:
                    for version in (1,2,2,1):
                        previews.get(version)
                    self.assertEqual(render.call_count,3)
                    self.assertEqual(previews.cached_bytes,60)

    def test_preview_rechecks_hash_and_exclusion(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
            folder=seed(Path(tmp))
            with Server(folder) as server,storage.database(folder) as writer:
                review.views(writer)
                get=server.previews.get
                with patch.object(queries,"render_preview",wraps=queries.render_preview) as render:
                    self.assertEqual(get(1),get(1))
                    self.assertEqual(render.call_count,1)
                    with self.assertRaisesRegex(ValueError,"图片内容已变更"):
                        get(1,"wrong-digest")
                    get(2)
                    review.apply(writer,folder,dict(action="exclude",ids=[1],revision=0))
                    with self.assertRaisesRegex(ValueError,"已排除"):
                        get(1)
                    with writer:
                        writer.execute("UPDATE files SET sha256='invalid' WHERE version=2")
                    with self.assertRaisesRegex(ValueError,"内容变化"):
                        get(2)

    def test_log_cursor_and_limit(self):
        activity=Activity()
        for i in range(330):
            activity.publish(f"进度 {i}",kind="索引")
        history=activity.snapshot(0)
        self.assertEqual(len(history["entries"]),300)
        last=history["entries"][-1]["id"]
        self.assertFalse(activity.snapshot(last)["entries"])
        activity.publish("完成",False)
        end=activity.snapshot(last)
        self.assertFalse(end["busy"])
        self.assertEqual(end["finished"],last+1)
        self.assertEqual([e["message"] for e in end["entries"]],["完成"])
        with self.assertRaises(ValueError):
            activity.snapshot(-1)

    def test_reader_during_job(self):
        tmp=tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(tmp.cleanup)
        folder=seed(Path(tmp.name))
        server=self.enterContext(Server(folder))
        threading.Thread(target=server.serve_forever,daemon=True).start()
        self.addCleanup(server.shutdown)
        def call(route,data=None,code=200):
            client=http.client.HTTPConnection(server.host,timeout=5)
            try:
                client.request("POST","/"+route,json.dumps(data or {}),
                               {"Origin":server.origin,"X-Review":server.token})
                response=client.getresponse()
                body=response.read()
                self.assertEqual(response.status,code,body[:120])
                return body if route=="thumb" else json.loads(body)
            finally:
                client.close()
        with server.jobs.gate,storage.database(folder) as writer:
            server.jobs.activity.publish("第一轮已检查 4 张",kind="AI 打标签")
            writer.execute("UPDATE review_settings SET revision=99")
            with storage.reader(folder) as reader:
                with self.assertRaises(sqlite3.OperationalError):
                    reader.execute("DELETE FROM files")
            self.assertNotEqual(call("list")["revision"],99)
            self.assertEqual(call("list",dict(q="item0"))["total"],1)
            self.assertEqual(call("detail",dict(version=1))["version"],1)
            self.assertTrue(call("thumb",dict(version=1)).startswith(b"\xff\xd8"))
            self.assertTrue(call("reports")["tasks"])
            self.assertEqual(call("report",dict(type="scan",id=1))["total"],6)
            for route in ("edit","start","ai/start","organize/confirm","duplicates/start"):
                self.assertIn("任务运行中",call(route,code=400)["error"])
            self.assertIn("任务运行中",call("list",dict(semantic="文字"),400)["error"])
            self.assertTrue(call("status")["busy"])
            self.assertTrue(call("pause")["ok"])
            with self.assertRaises(KeyboardInterrupt):
                server.jobs.progress("暂停检查")
            writer.rollback()
