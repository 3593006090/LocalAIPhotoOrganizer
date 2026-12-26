"""Coordinate a single active project and its browser windows."""
import json
import os
import secrets
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from .. import projects, scan, storage
from ..projects import ProjectError

WINDOW_IDLE = 12
SWITCH_TIMEOUT = 20
PICK_TIMEOUT = 300


def token():
    return secrets.token_urlsafe(24)


class ProjectManager:
    def __init__(self, home, build):
        self.home = scan.local(home)
        self.legacy = self.home / ".local-index"
        self.recent = projects.Recent(home)
        self.build = build
        self.current = None
        self.lock = threading.RLock()
        self.in_flight = 0
        self.pages = {}
        self.picks = {}
        self.switch = None
        self.problem = None
        if row := next((row for row in self.recent.rows if not row.get("deleted") and row["id"] == self.recent.last), None):
            try:
                self.open(Path(row["path"]), remembered=row)
            except (ValueError, OSError, sqlite3.Error) as exc:
                self.problem = str(exc)

    def internal_paths(self):
        return [self.legacy, self.recent.folder, *[self.home / name for name in
                ("src", "weights", "packaging", "docs", "dist", "runtime", ".venv", ".git")]]

    def protected(self, exclude=None):
        known = [Path(row["path"]) for row in self.recent.rows]
        if self.current:
            known.append(self.current.jobs.folder)
        return [path for path in self.internal_paths()+known if path != exclude]

    def active_paths(self):
        if self.current is None:
            return []
        try:
            self.current.check()
            with storage.reader(self.current.jobs.folder) as db:
                config = json.loads(db.execute("SELECT config FROM review_settings").fetchone()[0] or "{}")
                paths = projects.configured_paths(config)
                paths.extend(Path(path) for path, in db.execute("SELECT DISTINCT path FROM roots"))
                self.current.source_paths = paths
        except (OSError, ProjectError):
            pass
        return self.current.source_paths

    def validate_location(self, folder):
        if (folder != self.legacy and folder in self.internal_paths()) or any(projects.overlaps(folder, path) for path in
               self.protected(exclude=folder)+self.active_paths()):
            raise ValueError("工程位置须和其他工程、程序内部数据、照片来源及整理目标分开")

    def check_remembered(self, info, remembered=None):
        if remembered is None:
            remembered = next((row for row in self.recent.rows if Path(row["path"]) == Path(info["path"])), None)
        if remembered and any(info[key] != remembered[key] for key in ("id", "directory", "database")):
            raise ProjectError("PROJECT_IDENTITY", "工程身份已变化，请重新定位原工程")
        for row in self.recent.rows:
            if row["id"] == info["id"] and (row["directory"], row["database"]) != (info["directory"], info["database"]):
                raise ProjectError("PROJECT_IDENTITY", "发现相同工程编号的另一份索引，请选择原工程目录")

    def current_summary(self):
        if self.current is None:
            return None
        return {k: self.current.info[k] for k in ("id", "name", "path", "created", "version")}

    def open(self, folder, expected=None, remembered=None, upgrade=False):
        folder = projects.local_folder(folder)
        self.validate_location(folder)
        if expected is None:
            expected = projects.inspect(folder)
        lease = projects.session_lock(folder)
        try:
            info = projects.inspect(folder)
            if expected and any(expected[key] != info[key] for key in ("id", "directory", "database", "version")):
                raise ProjectError("PROJECT_IDENTITY", "预检后工程已变化，请重新选择")
            self.check_remembered(info, remembered)
            if info["version"] < projects.VERSION:
                if not upgrade or folder != self.legacy:
                    raise ValueError("旧图库需要从「继续使用原图库」确认升级")
                try:
                    projects.upgrade(folder, info)
                except Exception as exc:
                    raise ProjectError("PROJECT_UPGRADE", "升级未完成。请核对升级前完整备份与当前索引版本，再重试") from exc
                info = projects.inspect(folder)
            # Verify the actual writer and the saved configuration before publishing.
            with storage.database(folder, existing=True) as db:
                if projects.project_info(db)["id"] != info["id"]:
                    raise ProjectError("PROJECT_IDENTITY", "工程身份已变化，请重新选择")
                db.execute("BEGIN IMMEDIATE")
                db.rollback()
                config = json.loads(db.execute("SELECT config FROM review_settings").fetchone()[0] or "{}")
                projects.validate_scope(folder, config, self.protected(exclude=folder))
                roots = [path for path, in db.execute("SELECT DISTINCT path FROM roots")]
                projects.validate_scope(folder, {"roots": roots}, self.protected(exclude=folder))
            context = self.build(folder, info, lease, self.protected)
            context.check()
            context.source_paths = projects.configured_paths(config) + list(map(Path, roots))
        except BaseException:
            lease.close()
            raise
        old, self.current = self.current, context
        if old:
            old.close()
        self.pages.clear()
        self.picks.clear()
        self.switch = None
        self.problem = None
        self.remember(info)

    def remember(self, info):
        row = {key: info[key] for key in ("id", "name", "path", "directory", "database")}
        row["opened"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self.recent.rows = [row]+[r for r in self.recent.rows if r["id"] != row["id"]]
        self.recent.last = row["id"]
        self.recent.save()

    def expire(self):
        now = time.monotonic()
        if self.switch and self.switch["expires"] < now:
            self.switch = None
        self.picks = {key: pick for key, pick in self.picks.items() if pick["expires"] > now}

    def generation(self):
        return self.current.generation if self.current else ""

    def verify(self, headers, *, require_current=False):
        info = self.current.info if self.current else None
        if (headers.get("X-LPO-Generation", "") != self.generation()
                or headers.get("X-LPO-Project", "") != (info["id"] if info else "")):
            raise ProjectError("PROJECT_CHANGED", "当前工程已切换，请重新载入页面")
        page = headers.get("X-LPO-Page")
        if page not in self.pages or require_current and not self.current:
            raise ProjectError("PROJECT_CHANGED", "页面或工程已失效，请重新载入")
        return page

    @contextmanager
    def business(self, headers):
        with self.lock:
            self.expire()
            page = self.verify(headers, require_current=True)
            if self.switch and page in self.switch["ready"]:
                raise ProjectError("PROJECT_SWITCHING", "工程切换中，请稍候")
            context = self.current
            if context.restoring or context.restored:
                raise ProjectError("PROJECT_CHANGED", "已恢复工程，请重新载入页面")
            context.check()
            self.in_flight += 1
        try:
            yield context
        finally:
            with self.lock:
                self.in_flight -= 1
                if context.restored and not self.in_flight:
                    context.generation = token()
                    context.restored = False
                    self.pages.clear()
                    self.picks.clear()
                    self.switch = None

    def state(self, data, headers):
        if data.get("register") is True:
            if self.switch and self.switch["started"]:
                raise ProjectError("PROJECT_SWITCHING", "工程切换中，请稍后重新载入")
            page = token()
            self.pages[page] = dict(seen=time.monotonic(), dirty="")
        else:
            page = self.verify(headers)
            self.pages[page]["seen"] = time.monotonic()
            if isinstance(data.get("dirty"), str) and len(data["dirty"]) <= 120:
                self.pages[page]["dirty"] = data["dirty"]
                if data["dirty"] and self.switch:
                    self.switch["ready"].discard(page)
        return dict(current=self.current_summary(), generation=self.generation(), page=page,
                    recent=[r for r in self.recent.rows if not r.get("deleted") and not r.get("hidden")][:10], warning=self.recent.warning, problem=self.problem,
                    legacy=str(self.legacy) if (self.legacy / "index.sqlite3").is_file() else None,
                    switching=self.switch and self.switch["started"] and self.switch["id"])

    def prepare(self, data, page):
        if self.switch:
            raise ProjectError("PROJECT_SWITCHING", "已有工程切换正在等待确认")
        action = data.get("action")
        remembered = next((row for row in self.recent.rows if row["id"] == data.get("recent")), None)
        pick = self.picks.get(data.get("pick"))
        if action == "close" and self.current:
            self.switch = dict(id=token(), owner=page, ready=set(), pages=set(), started=False,
                               expires=time.monotonic()+PICK_TIMEOUT, action=action, folder=self.current.jobs.folder)
            return dict(switching=self.switch["id"], summary=self.current_summary())
        if action == "open" and remembered:
            folder = Path(remembered["path"])
        elif action == "open" and data.get("legacy") is True:
            folder = self.legacy
        elif pick and pick["page"] == page and pick["action"] == action:
            folder = pick["folder"]
        else:
            raise ValueError("请选择工程文件夹或新建位置")
        if action == "create":
            expected = None
            folder = projects.new_location(folder, data.get("name"), self.protected()+self.active_paths())
        else:
            expected = projects.inspect(folder)
            self.check_remembered(expected, remembered)
            if self.current and expected["id"] == self.current.info["id"]:
                return dict(same=True)
            if expected["version"] < projects.VERSION and folder != self.legacy:
                raise ValueError("这个文件夹还没有工程身份，只有原默认图库可在此处升级")
            self.validate_location(folder)
        self.switch = dict(id=token(), owner=page, ready=set(), pages=set(), started=False,
                           expires=time.monotonic()+PICK_TIMEOUT, action=action, folder=folder,
                           expected=expected, remembered=remembered,
                           parent=projects.identity(folder.parent) if action=="create" else None)
        public = ("name", "path", "indexed", "confirmed", "version")
        return dict(switching=self.switch["id"], summary={k: expected[k] for k in public} if expected
                    else dict(name=folder.name,path=str(folder)))

    def activation(self, data, page):
        switch = self.switch
        if not switch or not switch["started"] or switch["id"] != data.get("switching") or switch["owner"] != page:
            raise ProjectError("PROJECT_SWITCHING", "切换确认已失效，请重新预检")
        waiting = switch["pages"]-switch["ready"]
        if waiting:
            dirty = [self.pages[p]["dirty"] for p in waiting if self.pages[p]["dirty"]]
            return dict(waiting=True, dirty=dirty, offline=any(
                time.monotonic()-self.pages[p]["seen"] > WINDOW_IDLE for p in waiting))
        if self.in_flight:
            return dict(waiting=True, dirty=[])
        if self.current:
            job = self.current.jobs
            if job.status["busy"] or not job.gate.acquire(blocking=False):
                self.switch = None
                raise ProjectError("PROJECT_BUSY", "当前工程仍有任务或写入，请到任务中心处理后重试")
            job.gate.release()
        folder = switch["folder"]
        published = False
        try:
            if switch["action"] == "close":
                self.current.close()
                self.current = None
                self.pages.clear()
                self.picks.clear()
                self.recent.last = None
                self.recent.save()
                return dict(ok=True)
            if switch["action"] == "create":
                if projects.identity(folder.parent) != switch["parent"]:
                    raise ValueError("保存位置发生变化，请重新选择")
                folder = projects.new_location(folder.parent, folder.name, self.protected()+self.active_paths())
                projects.create(folder)
                published = True
            self.open(folder, switch["expected"], switch["remembered"], data.get("upgrade") is True)
        except (OSError, ValueError, sqlite3.Error) as exc:
            if published:
                raise ProjectError("PROJECT_OPEN", "工程已创建，打开失败。可从磁盘重新打开。"+str(exc)) from exc
            if isinstance(exc, (OSError, sqlite3.Error)):
                raise ProjectError("PROJECT_OPEN", "无法取得工程读写权限，请检查索引和目录后重试") from exc
            raise
        finally:
            self.switch = None
        return dict(ok=True)

    def recycle(self, row, restore):
        """Retire only the database. Leave unrelated files and snapshots in place."""
        if self.current and row["id"] == self.current.info["id"]:
            raise ValueError("请先关闭当前工程，再删除")
        if bool(row.get("deleted")) != restore:
            raise ValueError("工程状态已变化，请刷新列表")
        folder = projects.local_folder(row["path"])
        self.validate_location(folder)
        if list(projects.identity(folder)) != row["directory"]:
            raise ValueError("工程目录已变化，请重新核对")
        with projects.session_lock(folder):
            index = storage.internal_file(folder, "index.sqlite3")
            retired = storage.internal_file(folder, "deleted-"+row["id"]+".sqlite3")
            source, target = (retired,index) if restore else (index,retired)
            if target.exists() or list(projects.identity(source)) != row["database"]:
                raise ValueError("索引已变化或目标被占用，已停止操作")
            if not restore:
                self.check_remembered(projects.inspect(folder), row)
                with storage.database(folder, existing=True) as db:
                    if db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0]:
                        raise ValueError("工程仍在使用，请稍后重试")
            if any((folder/("index.sqlite3"+suffix)).exists() for suffix in ("-wal","-shm","-journal")):
                raise ValueError("工程有未处理的数据库文件，请先核对")
            source.rename(target)
            previous = row.copy()
            last = self.recent.last
            try:
                if restore:
                    self.check_remembered(projects.inspect(folder), row)
                elif last == row["id"]:
                    self.recent.last = None
                row.update(deleted=not restore, hidden=False)
                self.recent.save()
                if self.recent.warning:
                    raise ValueError("无法保存工程列表，已取消操作")
            except Exception:
                row.clear()
                row.update(previous)
                self.recent.last = last
                target.rename(source)
                raise

    def control(self, route, data, headers, picker):
        if route == "pick":
            with self.lock:
                page = self.verify(headers)
                action = data.get("action")
                if self.switch or action not in ("create", "open"):
                    raise ValueError("请先结束正在进行的切换")
            chosen = picker()
            if not chosen:
                return {}
            folder = projects.local_folder(chosen)
            with self.lock:
                self.verify(headers)
                key = token()
                self.picks[key] = dict(page=page, action=action, folder=folder, expires=time.monotonic()+PICK_TIMEOUT)
                return dict(pick=key, path=str(folder))
        with self.lock:
            self.expire()
            if route == "state":
                return self.state(data, headers)
            page = self.verify(headers)
            if route == "prepare":
                return self.prepare(data, page)
            if route == "activate":
                return self.activation(data, page)
            if (route == "begin" and self.switch and self.switch["id"] == data.get("switching")
                    and self.switch["owner"] == page and not self.switch["started"]):
                self.switch.update(started=True, pages=set(self.pages), expires=time.monotonic()+SWITCH_TIMEOUT)
                return dict(ok=True)
            if route == "ready" and self.switch and self.switch["started"] and self.switch["id"] == data.get("switching"):
                if not self.pages[page]["dirty"]:
                    self.switch["ready"].add(page)
                return dict(ok=True)
            if route == "cancel" and self.switch and self.switch["owner"] == page:
                self.switch = None
                return dict(ok=True)
            if route == "leave" and not self.pages[page]["dirty"]:
                if self.switch:
                    self.switch["pages"].discard(page)
                del self.pages[page]
                return dict(ok=True)
            if route == "drop" and self.switch and self.switch["owner"] == page:
                closed = {p for p in self.switch["pages"] if p != page and
                          time.monotonic()-self.pages[p]["seen"] > WINDOW_IDLE}
                self.switch["pages"].difference_update(closed)
                for p in closed:
                    del self.pages[p]
                return dict(ok=True)
            if route == "library":
                return dict(rows=self.recent.rows)
            if route in ("delete","restore","folder","ignore"):
                row = next((r for r in self.recent.rows if r["id"] == data.get("id")), None)
                if self.switch or not row or data.get("confirmPath") != row["path"]:
                    raise ValueError("请在工程管理中重新核对工程位置")
                if route == "folder":
                    try:
                        folder = projects.local_folder(row["path"])
                        if not folder.is_dir() or list(projects.identity(folder)) != row["directory"]:
                            raise ValueError
                    except (ValueError, OSError):
                        raise ValueError("工程目录已移走、不可用或被替换。请检查磁盘连接，或忽略此工程。") from None
                    os.startfile(str(folder), "explore")
                    return dict(ok=True)
                if route == "ignore":
                    if self.current and row["id"] == self.current.info["id"]:
                        raise ValueError("请先关闭当前工程")
                    if bool(row.get("deleted")) != data.get("deleted"):
                        raise ValueError("工程状态已变化，请重新打开工程管理")
                    previous, last = self.recent.rows, self.recent.last
                    self.recent.rows = [r for r in previous if r is not row]
                    if last == row["id"]:
                        self.recent.last = None
                    self.recent.save()
                    if self.recent.warning:
                        self.recent.rows, self.recent.last = previous, last
                        raise ValueError("工程列表保存失败，尚未忽略该工程")
                    if last == row["id"]:
                        self.problem = None
                    return dict(rows=self.recent.rows, problem=self.problem)
                else:
                    self.recycle(row, route == "restore")
                return dict(rows=self.recent.rows)
            if route == "forget":
                uid = data.get("recent")
                if self.current and uid == self.current.info["id"]:
                    raise ValueError("请先离开当前工程")
                for row in self.recent.rows:
                    if row["id"] == uid:
                        row["hidden"] = True
                if self.recent.last == uid:
                    self.recent.last = None
                self.recent.save()
                return dict(ok=True)
            raise ValueError("工程请求已失效，请重试")
