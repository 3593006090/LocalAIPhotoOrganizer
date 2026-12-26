"""HTTP project switch tests, including old generations and in-flight requests."""
import contextlib
import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from organizer import projects
from organizer.web.server import Handler, Server

from test_projects import ROOT


@contextlib.contextmanager
def running(base):
    with Server(home=base) as server:
        worker = threading.Thread(target=server.serve_forever)
        worker.start()
        try:
            yield server
        finally:
            server.shutdown()
            worker.join()


def request(server, route, data=None, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=10)
    try:
        conn.request("POST", "/"+route, json.dumps(data or {}).encode(), {
            "Origin":server.origin,"X-Review":server.token, **(headers or {})})
        with conn.getresponse() as response:
            return response.status,json.loads(response.read())
    finally:
        conn.close()


def register(server):
    status,data=request(server,"projects/state",{"register":True})
    assert status==200,data
    headers={"X-LPO-Project":(data["current"] or {}).get("id",""),
             "X-LPO-Generation":data["generation"], "X-LPO-Page":data["page"]}
    return data,headers


class ProjectSwitchTests(unittest.TestCase):
    def test_ignore_missing_and_open_directory(self):
        _, headers = register(self.server)
        self.activate(headers,self.begin(headers,"create",self.base,"a"))
        state, headers = register(self.server)
        row = state["current"]
        folder = Path(row["path"])
        data = dict(id=row["id"],confirmPath=row["path"],deleted=False)
        self.post("ignore",data,headers,status=400)
        with patch("os.startfile") as launch:
            self.post("folder",dict(data,confirmPath=str(self.base)),headers,status=400)
            self.post("folder",data,headers)
            launch.assert_called_once_with(str(folder),"explore")
        self.activate(headers,self.begin(headers,"create",self.base,"b"))
        _, headers = register(self.server)
        moved = folder.rename(self.base/"moved")
        with patch("os.startfile") as launch:
            self.post("folder",data,headers,status=400)
            folder.mkdir()
            self.post("folder",data,headers,status=400)
            launch.assert_not_called()
            folder.rmdir()
        with patch.object(projects,"write_state",side_effect=OSError("full")):
            self.post("ignore",data,headers,status=400)
        self.assertEqual(len(self.post("library",{},headers)["rows"]),2)
        self.assertEqual(len(self.post("ignore",data,headers)["rows"]),1)
        self.assertEqual(len(projects.Recent(self.base).rows),1)
        self.assertTrue((moved/"index.sqlite3").is_file())

    def test_recycle_and_restore_after_restart(self):
        _, headers = register(self.server)
        self.activate(headers,self.begin(headers,"create",self.base,"a"))
        state,headers=register(self.server)
        row=state["current"]
        data=dict(id=row["id"],confirmPath=row["path"])
        self.post("delete",data,headers,status=400)
        folder=Path(row["path"])
        marker=folder/"keep.txt"
        marker.write_bytes(b"unchanged")
        self.activate(headers,self.begin(headers,"create",self.base,"b"))
        _,headers=register(self.server)
        with projects.session_lock(folder):
            self.post("delete",data,headers,status=409)
        with patch.object(projects,"write_state",side_effect=OSError("full")):
            self.post("delete",data,headers,status=400)
        self.assertEqual(projects.inspect(folder)["id"],row["id"])
        self.post("delete",data,headers)
        self.assertFalse((folder/"index.sqlite3").exists())
        with running(self.base) as second:
            _,other=register(second)
            self.assertEqual(request(second,"projects/restore",data,other)[0],200)
        self.assertEqual(projects.inspect(folder)["id"],row["id"])
        self.assertEqual(marker.read_bytes(),b"unchanged")

    def setUp(self):
        self.base=Path(self.enterContext(tempfile.TemporaryDirectory(dir=ROOT)))
        self.server=self.enterContext(running(self.base))

    def post(self,route,data=None,headers=None,status=200):
        code,result=request(self.server,"projects/"+route,data,headers)
        self.assertEqual(code,status,result)
        return result

    def begin(self, headers, action, location, name=None, begin=True):
        with patch.object(Handler,"pick",return_value=str(location)):
            picked=self.post("pick",{"action":action},headers)
        result=self.post("prepare",{"action":action,"pick":picked["pick"],"name":name},headers)
        if begin:
            self.post("begin",{"switching":result["switching"]},headers)
        return {"switching":result["switching"]}

    def activate(self,headers,ticket,expected=200):
        self.post("ready",ticket,headers)
        return self.post("activate",ticket,headers,status=expected)

    def test_picker_cancel_has_no_path(self):
        from unittest.mock import Mock
        with patch("organizer.web.server.subprocess.run") as picker:
            for output in ("", "\n", "()\n"):
                picker.return_value = Mock(stdout=output)
                self.assertEqual(Handler.pick(), "")
            picker.return_value = Mock(stdout=str(self.base)+"\n")
            self.assertEqual(Handler.pick(), str(self.base))

    def test_welcome_cancel_reopen_stale_generation(self):
        state,welcome=register(self.server)
        self.assertIsNone(state["current"])
        self.assertFalse((self.base/".local-index").exists())
        ticket=self.begin(welcome,"create",self.base,"invalidated",False)
        self.post("cancel",ticket,welcome)
        self.assertFalse((self.base/"invalidated").exists())
        a=self.begin(welcome,"create",self.base,"甲 工程")
        self.assertTrue(self.activate(welcome,a)["ok"])
        a_state,a_headers=register(self.server)
        b=self.begin(a_headers,"create",self.base,"乙")
        self.assertTrue(self.activate(a_headers,b)["ok"])
        b_state,b_headers=register(self.server)
        self.assertNotEqual(a_state["current"]["id"],b_state["current"]["id"])
        old=self.begin(b_headers,"open",self.base/"甲 工程")
        self.assertTrue(self.activate(b_headers,old)["ok"])
        for route in ("status","thumb","board","pause","organize/confirm","config"):
            result=request(self.server,route,{},a_headers)
            self.assertEqual((result[0],result[1]["code"]),(409,"PROJECT_CHANGED"))
        self.assertEqual(request(self.server,"health")[0],200)
        with running(self.base) as duplicate:
            state,_=register(duplicate)
            self.assertIsNone(state["current"])
            self.assertIn("正在使用",state["problem"])

    def test_busy_dirty_and_replaced_target_keep_active(self):
        _,headers=register(self.server)
        self.assertTrue(self.activate(headers,self.begin(headers,"create",self.base,"a"))["ok"])
        _,headers=register(self.server)
        _,other=register(self.server)
        self.post("state",{"dirty":"未保存方案"},other)
        ticket=self.begin(headers,"create",self.base,"b")
        self.post("ready",ticket,other)
        self.assertEqual(self.activate(headers,ticket)["dirty"],["未保存方案"])
        self.post("state",{"dirty":""},other)
        self.post("ready",ticket,other)
        state=self.server.jobs
        with state.gate:
            self.assertEqual(self.activate(headers,ticket,409)["code"],"PROJECT_BUSY")
        self.assertFalse((self.base/"b").exists())
        self.post("leave",headers=other)
        folder=self.base/"b"
        projects.create(folder)
        ticket=self.begin(headers,"open",folder)
        folder.rename(self.base/"moved")
        projects.create(folder)
        self.assertEqual(self.activate(headers,ticket,409)["code"],"PROJECT_IDENTITY")
        self.assertEqual(self.post("state",headers=headers)["current"]["name"],"a")

    def test_restores_last_after_restart_and_refuses_lost_database(self):
        _,headers=register(self.server)
        self.activate(headers,self.begin(headers,"create",self.base,"a"))
        _,a=register(self.server)
        self.activate(a,self.begin(a,"create",self.base,"b"))
        _,b=register(self.server)
        path=self.base/"b"/"index.sqlite3"
        path.rename(path.with_suffix(".saved"))
        result=request(self.server,"config",{},b)
        self.assertEqual((result[0],result[1]["code"]),(409,"PROJECT_MISSING"))
        self.assertFalse(path.exists())
        path.with_suffix(".saved").rename(path)

    def test_restore_invalidates_existing_page_and_authorization(self):
        _, headers = register(self.server)
        self.activate(headers,self.begin(headers,"create",self.base,"a"))
        state, headers = register(self.server)
        result = request(self.server,"organize/preview",{"action":"backup"},headers)
        self.assertEqual(result[0],200,result)
        result = request(self.server,"organize/confirm",{"token":result[1]["token"]},headers)
        self.assertEqual(result[0],200,result)
        result = request(self.server,"organize/history",headers=headers)
        name = result[1]["backups"][0]["name"]
        result = request(self.server,"organize/preview",{"action":"restore","name":name},headers)
        self.assertEqual(result[0],200,result)
        token = result[1]["token"]
        self.assertEqual(request(self.server,"organize/confirm",{"token":token},headers)[0],200)
        self.assertEqual(request(self.server,"config",headers=headers)[1]["code"],"PROJECT_CHANGED")
        fresh, new_headers = register(self.server)
        self.assertEqual(fresh["current"]["id"],state["current"]["id"])
        self.assertNotEqual(new_headers["X-LPO-Generation"],headers["X-LPO-Generation"])

    def test_relocate_original_rejects_copy_and_accepts_rename(self):
        import shutil
        _, headers = register(self.server)
        self.activate(headers,self.begin(headers,"create",self.base,"a"))
        _, headers = register(self.server)
        self.activate(headers,self.begin(headers,"create",self.base,"b"))
        _, headers = register(self.server)
        original, duplicate = self.base/"a", self.base/"copy"
        shutil.copytree(original,duplicate)
        with patch.object(Handler,"pick",return_value=str(duplicate)):
            picked=self.post("pick",{"action":"open"},headers)
        rejected=self.post("prepare",{"action":"open","pick":picked["pick"]},headers,status=409)
        self.assertEqual(rejected["code"],"PROJECT_IDENTITY")
        moved=self.base/"moved"
        original.rename(moved)
        self.assertTrue(self.activate(headers,self.begin(headers,"open",moved))["ok"])
        state,_=register(self.server)
        self.assertEqual(Path(state["current"]["path"]),moved)
