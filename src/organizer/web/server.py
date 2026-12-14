import hmac
import json
import logging
import secrets
import subprocess
import sys
import threading
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .. import storage
from ..ai import repository
from ..organize import plans,executor
from ..search import exports
from ..oc import service as characters
from . import jobs,queries,review
from .previews import Previews

STATIC=Path(__file__).with_name("static")
READ_ROUTES={"/list","/thumb","/detail","/reports","/report","/config"}
ASSETS={"/":("index.html","text/html"),"/app.js":("app.js","text/javascript"),
        "/activity.js":("activity.js","text/javascript"),
        "/tags.js":("tags.js","text/javascript"),
        "/characters.js":("characters.js","text/javascript"),
        "/search.js":("search.js","text/javascript"),
        "/style.css":("style.css","text/css"),"/organize.js":("organize.js","text/javascript")}


class GalleryReader:
    """Serialize only list reads. SQLite data_version is local to one connection."""
    def __init__(self,folder):
        self.folder=folder
        self.lock=threading.Lock()
        self.resources=ExitStack()
        self.db=None
        self.version=None

    def read(self,data):
        with self.lock:
            if self.db is None:
                db=self.resources.enter_context(storage.reader(self.folder,shared=True))
                review.views(db)
                db.execute("PRAGMA query_only=ON")
                self.db=db
            with self.db as db:
                db.execute("BEGIN")
                version=db.execute("PRAGMA data_version").fetchone()[0]
                if self.version!=version:
                    self.stats=queries.summary(db)
                    self.version=version
                return queries.library(db,data,self.stats)

    def close(self):
        with self.lock:
            self.resources.close()


class Server(ThreadingHTTPServer):
    def __init__(self,folder):
        self.jobs=jobs.Jobs(folder)
        self.gallery=GalleryReader(folder)
        self.previews=Previews(folder)
        self.authorizations=plans.Authorizations()
        self.token=secrets.token_urlsafe(32)
        with storage.database(folder) as db:
            review.upgrade(db,folder)
        super().__init__(("127.0.0.1",0),Handler)
        self.host=f"127.0.0.1:{self.server_port}"
        self.origin="http://"+self.host

    def server_close(self):
        from ..search.vectors import release_search
        super().server_close()
        self.gallery.close()
        release_search()


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(15)

    def log_message(self,*args):
        pass

    def send(self,status,obj,mime="application/json"):
        payload=obj if isinstance(obj,bytes) else json.dumps(obj,ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type",mime+("; charset=utf-8" if mime!="image/jpeg" else ""))
        self.send_header("Content-Length",str(len(payload)))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Referrer-Policy","no-referrer")
        self.send_header("Content-Security-Policy","default-src 'self'; img-src blob:; frame-ancestors 'none'; object-src 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        if self.path not in ASSETS or self.headers.get("Host")!=self.server.host:
            return self.send(404,{})
        name,mime=ASSETS[self.path]
        self.send(200,(STATIC/name).read_bytes(),mime)

    def do_POST(self):
        if (self.headers.get("Host")!=self.server.host or self.headers.get("Origin")!=self.server.origin
                or not hmac.compare_digest(self.headers.get("X-Review","").encode(),self.server.token.encode())):
            return self.send(403,{"error":"会话失效，请从启动窗口重新打开"})
        try:
            length=int(self.headers.get("Content-Length","0"))
            if not 0<length<=65536:
                raise ValueError("请求长度无效")
            data=json.loads(self.rfile.read(length))
            if not isinstance(data,dict):
                raise ValueError("请求格式无效")
            jobs_state=self.server.jobs
            if self.path=="/status":
                return self.send(200,jobs_state.activity.snapshot(data.get("after",0)))
            if self.path=="/pause":
                jobs_state.request_pause()
                return self.send(200,{"ok":True})
            # Text-to-image search loads a GPU model, so it still uses the exclusive gate.
            if self.path in READ_ROUTES and not (self.path=="/list" and data.get("semantic")):
                if self.path=="/list" and not data.get("similar"):
                    return self.send(200,self.server.gallery.read(data))
                if self.path=="/thumb":
                    result=self.server.previews.get(int(data["version"]),data.get("sha256"))
                    return self.send(200,result,"image/jpeg")
                return self.send(200,self.read_only(jobs_state,data))
            if jobs_state.status["busy"]:
                raise ValueError("任务运行中，请稍后再试")
            if self.path=="/pick":
                chosen=subprocess.run([sys.executable,"-X","utf8","-m","organizer.web.picker"],
                                      capture_output=True,encoding="utf8",timeout=300,check=True)
                return self.send(200,{"path":chosen.stdout.strip()})
            with jobs_state.gate:
                if jobs_state.status["busy"]:
                    raise ValueError("任务运行中")
                with storage.database(jobs_state.folder) as db:
                    review.views(db)
                    result=self.route(db,data,jobs_state)
            self.send(200,result,"image/jpeg" if isinstance(result,bytes) else "application/json")
        except (ConnectionError,TimeoutError):
            return
        except Exception as exc:
            logging.warning("审核请求失败 %s",exc)
            self.send(400,{"error":str(exc)})

    def read_only(self,state,data):
        with storage.reader(state.folder) as db:
            review.views(db)
            db.execute("PRAGMA query_only=ON")
            db.execute("BEGIN")
            return self.route(db,data,state)

    def route(self,db,data,state):
        if self.path=="/config":
            return {"config":json.loads(db.execute("SELECT config FROM review_settings").fetchone()[0] or "{}")}
        if self.path=="/ai/tasks":
            return repository.indexed_tasks(db)
        if self.path=="/ai/preview":
            return jobs.ai_plan(db,data.get("task"),data.get("retry"))
        if self.path=="/report/write":
            from ..ai.report import write
            run=data.get("id")
            if type(run)!=int or not db.execute("SELECT 1 FROM ai_runs WHERE id=? AND state IN ('done','partial')",(run,)).fetchone():
                raise ValueError("请先完成分析")
            return {"path":str(write(db,run,state.folder))}
        if self.path=="/ai/start":
            return state.start_ai(db,data)
        if self.path=="/oc/list":
            return characters.panel(db,data.get("mode","strict"))
        if self.path=="/oc/change":
            return characters.update(db,state.folder,data)
        if self.path in ("/edit","/organize/confirm","/start"):
            state.duplicate_result=None
        if self.path=="/duplicates/start":
            return state.check_duplicates()
        if self.path=="/duplicates/list":
            result=state.duplicate_result
            if not result:
                return {"checked":False}
            number=max(0,min(int(data.get("group",0)),len(result["groups"])-1))
            group=result["groups"][number] if result["groups"] else None
            entries=group["items"] if group else []
            offset=max(0,int(data.get("offset",0)))
            return dict(checked=True,total=result["total"],exact=result["exact"],near=result["near"],
                        errors=len(result["errors"]),examples=result["errors"][:10],number=number,
                        kind=group["kind"] if group else None,count=len(entries),items=entries[offset:offset+12])
        if self.path=="/duplicates/export":
            if not state.duplicate_result:
                raise ValueError("请重新检查重复图片")
            return {"text":exports.report(state.duplicate_result,data["kind"])}
        if self.path=="/organize/history":
            return executor.history(db,state.folder)
        if self.path=="/organize/preview":
            return self.server.authorizations.preview(db,state.folder,data)
        if self.path=="/organize/confirm":
            plan=self.server.authorizations.consume(db,state.folder,data["token"])
            return executor.execute(db,state.folder,plan)
        if self.path=="/list":
            return queries.library(db,data)
        if self.path=="/detail":
            return queries.detail(db,int(data["version"]))
        if self.path=="/edit":
            return review.apply(db,state.folder,data)
        if self.path=="/reports":
            return queries.reports(db)
        if self.path=="/report":
            return queries.report(db,data)
        if self.path=="/plan":
            return jobs.plan(state.folder,data)
        if self.path=="/start":
            return state.start(db,data)
        if self.path=="/cancel":
            return storage.cancel(db,int(data["id"]))
        raise ValueError("未知操作")
