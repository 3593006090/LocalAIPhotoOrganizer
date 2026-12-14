"""Reader isolation, bounded history and controls while a background writer is active."""
import http.client
import json
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest

from organizer import storage
from organizer.web.activity import Activity
from organizer.web.server import Server
from test_oc import seed,ROOT


class ActivityTests(unittest.TestCase):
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
