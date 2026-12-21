import hashlib
import io
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from organizer import launcher,storage
from organizer.ai import download,models
from organizer.web import review,queries,reopen
from organizer.web.server import Server

ROOT=Path(__file__).resolve().parents[1]


class Delivery(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(tmp.cleanup)
        self.home=Path(tmp.name)

    def test_reopen_running_gallery(self):
        path=self.home/reopen.NAME
        with Server(self.home/"db") as server, patch.object(reopen,"ROOT",self.home):
            threading.Thread(target=server.serve_forever,daemon=True).start()
            try:
                url=server.origin+"/#"+server.token+":settings"
                with patch("builtins.input",return_value=url) as prompt, patch.object(reopen.webbrowser,"open") as opened:
                    reopen.main()
                    reopen.main()
                    prompt.assert_called_once()
                    self.assertEqual(opened.call_count,2)
                    opened.assert_called_with(url)
                    self.assertEqual(reopen.read_link(path),url)
                with reopen.shortcut(url,self.home):
                    with reopen.shortcut(url.split("#")[0]+"#"+"A"*43,self.home):
                        self.assertFalse(reopen.active(reopen.read_link(path)))
                self.assertFalse(path.exists())
                with reopen.shortcut(url,self.home):
                    self.assertTrue(reopen.active(reopen.read_link(path)))
                self.assertFalse(path.exists())
            finally:
                server.shutdown()

    def test_reopen_rejects_unrelated_links(self):
        path=self.home/reopen.NAME
        url="http://127.0.0.1:12345/#"+"A"*43
        for bad in ("https://example.org",url+"\r\nIconFile=x",url[:-1]):
            with self.assertRaises(ValueError):
                reopen.save_link(path,bad)
        path.write_bytes(b"unrelated")
        with reopen.shortcut(url,self.home):
            self.assertEqual(path.read_bytes(),b"unrelated")
        self.assertEqual(path.read_bytes(),b"unrelated")

    def test_initialize_twice(self):
        folder=self.home/"db"
        launcher.initialize(folder)
        with storage.database(folder) as db,db:
            db.execute("INSERT INTO tags(name) VALUES('自定义')")
        launcher.initialize(folder)
        with storage.database(folder) as db:
            self.assertEqual(db.execute("SELECT name FROM tags").fetchone()[0],"自定义")
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0],6)

    def test_shortcuts(self):
        choices=iter([*launcher.PAGES,"","14","n","12"])
        path=self.home/reopen.NAME
        output=io.StringIO()
        def choose(prompt):
            url=reopen.read_link(path)
            self.assertIn(url,output.getvalue())
            self.assertTrue(reopen.active(url))
            return next(choices)
        with patch.object(launcher,"ROOT",self.home),patch("organizer.runtime.configure"), \
             patch("builtins.input",side_effect=choose),patch.object(launcher,"initialize") as init, \
             patch.object(launcher.webbrowser,"open") as opened,patch("sys.stdout",output):
            launcher.main()
            init.assert_not_called()
        url=opened.call_args.args[0]
        self.assertEqual([c.args[0] for c in opened.call_args_list],
                         [url+(":"+page if page else "") for page in [*launcher.PAGES.values(),""]])
        self.assertFalse(path.exists())

    def test_download_and_no_overwrite(self):
        url="https://example.invalid/model"
        path=self.home/"model.safetensors"
        digest=hashlib.sha256(b"abc").hexdigest()
        def stream(content):
            obj=io.BytesIO(content)
            obj.geturl=lambda:url
            return obj
        with patch("urllib.request.urlopen",side_effect=[stream(b"bad"),stream(b"abc")]) as request:
            with self.assertRaises(ValueError):
                download.fetch(path,url,3,digest)
            self.assertFalse(path.exists())
            download.fetch(path,url,3,digest)
            self.assertEqual(path.read_bytes(),b"abc")
            download.fetch(path,url,3,digest)
            path.write_bytes(b"bad")
            with self.assertRaises(ValueError):
                download.fetch(path,url,3,digest)
            self.assertEqual(path.read_bytes(),b"bad")
            self.assertEqual(request.call_count,2)

    def test_missing_model_offline(self):
        with patch.object(download,"ROOT",self.home),patch("urllib.request.urlopen") as network:
            with self.assertRaises(ValueError):
                models.Models(5300)
            network.assert_not_called()

    def test_scale(self):
        folder=self.home/"index"
        launcher.initialize(folder)
        with storage.database(folder) as db:
            review.views(db)
            db.execute("INSERT INTO tasks(id,plan,state) VALUES(1,'{}','done')")
            start=1
            for count in (10000,50000):
                with db:
                    db.executemany("INSERT INTO images(id,original_name) VALUES(?,?)",
                                   ((i,f"样本{i}.png") for i in range(start,count+1)))
                    db.execute("INSERT INTO versions(id,image,task) SELECT id,id,1 FROM images WHERE id>=?",(start,))
                    db.execute("""INSERT INTO files(image,version,key,name,state,last_task)
                                SELECT id,id,original_name,original_name,'online',1 FROM images WHERE id>=?""",(start,))
                import time
                before=time.perf_counter()
                page=queries.library(db,{"page":(count-1)//20})
                elapsed=time.perf_counter()-before
                self.assertEqual(page["total"],count)
                self.assertEqual(page["items"][-1]["version"],1)
                match=queries.library(db,{"q":f"样本{count}.png"})
                self.assertEqual(match["total"],1)
                print("Index",count,"last page ms",round(elapsed*1000,1))
                start=count+1

