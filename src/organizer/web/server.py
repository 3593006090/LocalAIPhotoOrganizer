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
from ..organize import plans,executor
from ..search import exports
from ..oc import service as characters
from . import feedback,jobs,queries,review
from .previews import Previews

STATIC=Path(__file__).with_name("static")
READ_ROUTES={"/list","/thumb","/detail","/feedback","/reports","/report","/config"}
ACTION_LABELS={"trash":"移至待删除","backup":"备份索引","delete_backups":"删除备份","restore":"恢复索引","copy":"复制已确认的图片","undo_batch":"撤销本批",
               "move":"创建并校验移动副本","finish":"完成移动","undo_copy":"撤销复制",
               "undo_move":"撤销移动","recheck":"核对中断记录"}
ASSETS={"/catalog.js":("catalog.js","text/javascript"),"/board.js":("board.js","text/javascript"),"/schemes.js":("schemes.js","text/javascript"),"/":("index.html","text/html"),"/app.js":("app.js","text/javascript"),
        "/lpo.svg":("lpo.svg","image/svg+xml"),
        "/welcome.svg":("welcome.svg","image/svg+xml"),
        "/single.js":("single.js","text/javascript"),
        "/immersive.js":("immersive.js","text/javascript"),
        "/sampling.js":("sampling.js","text/javascript"),
        "/power.js":("power.js","text/javascript"),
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
        self.matches={}
        self.features={}
        self.expiry=None

    def _clear(self):
        self.matches.clear()
        self.features.clear()
        if self.expiry:
            self.expiry.cancel()
            self.expiry=None

    def discard(self):
        with self.lock:
            self._clear()

    def _expire(self):
        with self.lock:
            if self.expiry is threading.current_thread():
                self._clear()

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
                    self._clear()
                    self.version=version
                result=queries.library(db,data,self.stats,self.matches,self.features)
                if self.features:
                    if self.expiry:
                        self.expiry.cancel()
                    self.expiry=threading.Timer(60,self._expire)
                    self.expiry.daemon=True
                    self.expiry.start()
                return result

    def close(self):
        with self.lock:
            self._clear()
            self.resources.close()


class Server(ThreadingHTTPServer):
    def __init__(self,folder):
        self.jobs=jobs.Jobs(folder)
        self.gallery=GalleryReader(folder)
        # A cold text encoder must not block ordinary gallery navigation.
        self.search=GalleryReader(folder)
        self.previews=Previews(folder)
        self.authorizations=plans.Authorizations()
        self.review_session=None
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
        self.search.close()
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
        self.send_header("Content-Security-Policy","default-src 'self'; img-src 'self' blob:; frame-ancestors 'none'; object-src 'none'; base-uri 'none'")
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
            # Up to 100 images with 20 additional Unicode tag names each.
            if not 0<length<=(524288 if self.path in ("/review/tags","/board","/organize/preview","/schemes/save","/schemes/cleanup","/ai/start") else 65536):
                raise ValueError("请求长度无效")
            data=json.loads(self.rfile.read(length))
            if not isinstance(data,dict):
                raise ValueError("请求格式无效")
            jobs_state=self.server.jobs
            if self.path in ("/power","/power/apply"):
                from .power import control
                return self.send(200,control(data if self.path=="/power/apply" else None))
            if self.path=="/sample/result":
                sample=jobs_state.sample
                if not sample or data.get("token")!=sample["token"]:
                    raise ValueError("抽样已过期，请重新抽取")
                return self.send(200,dict(result=sample.get("result"),message=jobs_state.status["message"]))
            if self.path=="/status":
                return self.send(200,jobs_state.activity.snapshot(data.get("after",0)))
            if self.path=="/pause":
                jobs_state.request_pause()
                return self.send(200,{"ok":True})
            # Text-to-image search loads a GPU model, so it still uses the exclusive gate.
            if self.path in READ_ROUTES and not (self.path=="/list" and data.get("semantic")):
                if self.path=="/list":
                    reader=self.server.search if data.get("similar") else self.server.gallery
                    return self.send(200,reader.read(data))
                if self.path=="/thumb":
                    result=self.server.previews.get(int(data["version"]),data.get("sha256"),
                                                    large=data.get("large") is True)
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
                if self.path=="/list":
                    jobs_state.activity.note("中文找图","正在本地模型中匹配图片")
                    result=self.server.search.read(data)
                    jobs_state.activity.note("中文找图",f"匹配完成 · 共 {result['total']} 张候选图片")
                else:
                    if self.path in ("/ai/start","/start","/duplicates/start"):
                        self.server.search.discard()
                    with storage.database(jobs_state.folder) as db:
                        review.views(db)
                        result=self.route(db,data,jobs_state)
            self.send(200,result,"image/jpeg" if isinstance(result,bytes) else "application/json")
        except (ConnectionError,TimeoutError):
            return
        except Exception as exc:
            logging.warning("审核请求失败 %s",exc)
            if self.path in ("/edit","/organize/confirm","/report/write","/ai/start","/start","/oc/change","/list"):
                self.server.jobs.activity.note("提示","操作未完成，请查看页面提示")
            self.send(400,{"error":str(exc)})

    def read_only(self,state,data):
        with storage.reader(state.folder) as db:
            review.views(db)
            db.execute("PRAGMA query_only=ON")
            db.execute("BEGIN")
            return self.route(db,data,state)

    def route(self,db,data,state):
        if self.path=="/board":
            from . import board
            continuing=self.server.review_session==(data.get("session"),data.get("revision"))
            result=board.save(db,state.folder,data,continuing)
            if not data.get("preview"):
                result["session"]=secrets.token_urlsafe(24)
                self.server.review_session=(result["session"],result["revision"])
                state.duplicate_result=None
                state.activity.note("工作台",f"已保存 {result['count']} 张图片的判定")
            return result
        if self.path=="/review/tags":
            # One pre-review snapshot for a continuous session. An intervening
            # writer or another session requires a fresh one.
            continuing=self.server.review_session==(data.get("session"),data.get("revision"))
            result=review.apply_tag_reviews(db,state.folder,data,continuing=continuing)
            result["session"]=secrets.token_urlsafe(24)
            self.server.review_session=(result["session"],result["revision"])
            state.duplicate_result=None
            state.activity.note("人工审核",f"已保存 {result['count']} 张图片的标签判定")
            return result
        if self.path=="/review/options":
            if type(data.get("autoNext")) is not bool:
                raise ValueError("无效的自动跳转设置")
            size=data.get("batchSize")
            if "batchSize" in data and (type(size)!=int or not 1<=size<=100):
                raise ValueError("保存间隔请填写 1 至 100 的整数")
            with db:
                config=json.loads(db.execute("SELECT config FROM review_settings").fetchone()[0] or "{}")
                if data.get("immersive") is True and size is not None:
                    config["immersiveBatchSize"]=size
                else:
                    config["reviewAutoNext"]=data["autoNext"]
                    if size is not None:
                        config["reviewBatchSize"]=size
                db.execute("UPDATE review_settings SET config=?",(json.dumps(config),))
            return {"ok":True}
        if self.path=="/config":
            return {"config":json.loads(db.execute("SELECT config FROM review_settings").fetchone()[0] or "{}")}
        if self.path=="/sample/draw":
            from . import sampling
            state.sample=sampling.draw(db,data)
            return state.sample
        if self.path=="/sample/analyze":
            from . import sampling
            sample=state.sample
            if not sample or sample["token"]!=data.get("token"):
                raise ValueError("抽样已过期，请重新抽取")
            if sample["revision"]!=db.execute("SELECT revision FROM review_settings").fetchone()[0]:
                raise ValueError("图库已更新，请重新抽样")
            self.server.search.discard()
            sample["hints"]=sampling.vocabulary(data)
            sample.pop("result",None)
            return state.launch("抽样推荐","正在准备抽样分析",sampling.run,state,sample)
        if self.path.startswith("/schemes"):
            from .. import schemes
            from ..ai import tagging,candidates,repository,download
            from . import catalog as choices
            if self.path=="/schemes/choices":
                return choices.choices(db)
            if self.path=="/schemes/cleanup":
                return choices.update(db,data)
            if self.path=="/schemes/save":
                review.backup(db,state.folder)
                return schemes.change(db,data)
            if self.path=="/schemes/import":
                review.backup(db,state.folder)
                return dict(count=schemes.import_history(db,data["id"],data["task"]))
            if data.get("run"):
                return dict(runs=queries.recognition_runs(db,data["run"]))
            hidden=choices.hidden(db)
            saved=schemes.all_schemes(db)
            entries=[s for s in saved if choices.scheme_key(s["id"]) not in hidden]
            last=db.execute("""SELECT json_extract(config,'$.scheme.id'),json_extract(config,'$.scheme.model')
                               FROM ai_runs WHERE json_extract(config,'$.scheme.id') IS NOT NULL
                               AND json_extract(config,'$.history') IS NULL ORDER BY id DESC LIMIT 1""").fetchone()
            info=dict(list=entries,last=last and last[0])
            if data.get("edit"):
                from . import sampling
                return dict(info,reservedNames=[s["name"] for s in saved],
                            options=[n for n in tagging.options(db) if choices.tag_key(n) not in hidden],
                            scopes=sampling.scopes(db))
            active=next((s for s in entries if last and s["id"]==last[0]),None)
            selection=None
            if active:
                catalog={v:k for k,v in review.catalog(db).items()}
                if all(t["name"] in catalog for t in active["labels"]):
                    selection=candidates.Candidates(dict(active,model=last[1],labels=[dict(t,id=catalog[t["name"]]) for t in active["labels"]]))
            tasks=repository.indexed_tasks(db,selection)
            return dict(info,runs=queries.recognition_runs(db),largeReady=download.large_ready(),lastModel=last and last[1],
                        tasks=[dict(t,key=active["id"] if selection else None) for t in tasks])
        if self.path in ("/ai/start","/ai/preview") and not any(data.get(k) for k in ("scheme","retry","resume")):
            raise ValueError("请先选择分类方案")
        if self.path=="/ai/tasks":
            return jobs.ai_tasks(db,data)
        if self.path=="/ai/preview":
            return jobs.preview_ai(db,data)
        if self.path=="/report/write":
            from ..ai.report import write
            run=data.get("id")
            if type(run)!=int or not db.execute("SELECT 1 FROM ai_runs WHERE id=? AND state IN ('done','partial')",(run,)).fetchone():
                raise ValueError("请先完成分析")
            state.activity.note("报告",f"正在重新生成分析报告 #{run}")
            path=write(db,run,state.folder)
            state.activity.note("报告",f"分析报告 #{run} 已保存")
            csv=path.with_suffix(".csv")
            return {"path":str(path),"csv":str(csv) if csv.exists() else None}
        if self.path=="/ai/start":
            return state.start_ai(db,data)
        if self.path=="/oc/list":
            return characters.panel(db,data.get("mode","strict"))
        if self.path=="/oc/change":
            result=characters.update(db,state.folder,data)
            state.activity.note("角色分组","已保存角色分组修改")
            return result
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
            label=ACTION_LABELS[plan["action"]]
            state.activity.note("文件整理",f"正在{label}")
            result=executor.execute(db,state.folder,plan)
            if plan["action"]=="trash":
                result["revision"]=db.execute("SELECT revision FROM review_settings").fetchone()[0]
                if result["errors"]:
                    result["hiddenVersions"]=[v for v, in db.execute(
                        "SELECT version FROM operations WHERE batch=? AND state IN ('done','registered')",
                        (result["batch"],))]
            summary=result["message"] if "items" in plan or plan["action"]=="delete_backups" else "操作结束，请查看结果"
            state.activity.note("文件整理",f"{label} · {summary}")
            return result
        if self.path=="/detail":
            return queries.detail(db,int(data["version"]))
        if self.path=="/feedback":
            revision=db.execute("SELECT revision FROM review_settings").fetchone()[0]
            if data.get("revision")!=revision:
                return []
            return feedback.recommendations(db,int(data["version"]))
        if self.path=="/edit":
            if data.get("action") in ("class","confirm","reject","pending"):
                raise ValueError("请在工作台确认标签与目标")
            if data.get("action")=="clear_tags":
                from .clear_tags import clear
                result=clear(db,state.folder,data)
                if "revision" in result:
                    self.server.review_session=None
                    state.activity.note("人工审核",f"已清除 {result['count']} 张图片的标签")
                return result
            result=review.apply(db,state.folder,data)
            count=len(set(data.get("ids",[])))
            scope=f" · {count} 张图片" if count else ""
            state.activity.note("人工审核",f"{review.ACTIONS[data['action']]}已保存{scope}")
            return result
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
