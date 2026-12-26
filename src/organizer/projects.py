"""Local project identity, validation and exclusive session ownership."""
import json
import msvcrt
import os
import re
import shutil
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path
from uuid import UUID, uuid4

from . import scan, storage

VERSION = 7


class ProjectError(ValueError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def identity(path):
    stat = path.stat()
    return stat.st_dev, stat.st_ino


def local_folder(value):
    from .organize.winfiles import safe
    return safe(scan.local(value))


def project_info(db):
    if db.execute("PRAGMA user_version").fetchone()[0] < VERSION:
        return None
    rows = db.execute("SELECT project_id,name,created_utc FROM project_info").fetchall()
    if len(rows) != 1:
        raise ValueError("工程身份记录异常")
    uid, name, created = rows[0]
    if str(UUID(uid)) != uid or not name.strip():
        raise ValueError("工程身份记录异常")
    return dict(id=uid, name=name, created=created)


def migrate(db, name, info=None):
    sql = Path(__file__).with_name("007.sql").read_text(encoding="utf8")
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(sql)
        if info:
            db.execute("INSERT INTO project_info VALUES(1,?,?,?)",
                       (info["id"], info["name"], info["created"]))
        else:
            db.execute("INSERT INTO project_info(singleton,project_id,name) VALUES(1,?,?)",
                       (str(uuid4()), name))
        db.execute("PRAGMA user_version=7")
        from .organize.snapshots import verify
        verify(db)


def inspect(folder):
    """Read database metadata only. Stored photo paths are never opened here."""
    try:
        folder = local_folder(folder)
        path = storage.existing_index(folder)
        directory, database = identity(folder), identity(path)
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True, timeout=2)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            if db.execute("PRAGMA application_id").fetchone()[0] != storage.APP_ID:
                raise ValueError("该文件不是 LPO 索引")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if not 1 <= version <= VERSION:
                raise ValueError("索引版本不兼容，请使用支持该版本的 LPO")
            names = {row[0] for row in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
            required = {"images", "files", "versions", "tasks", "roots"}
            if version >= 4:
                required.update(("operations", "operation_events"))
            if version >= 6:
                required.update(("decisions", "schemes", "review_settings"))
            if version == VERSION:
                required.add("project_info")
            if not required <= names or db.execute("PRAGMA quick_check(1)").fetchone()[0] != "ok":
                raise ValueError("索引结构不完整或已损坏")
            info = project_info(db) or dict(id=None, name="默认工程", created=None)
            indexed = db.execute("SELECT count(*) FROM files").fetchone()[0]
            confirmed = db.execute("""SELECT count(*) FROM decisions d JOIN files f
                                      ON f.version=d.version WHERE d.state='confirmed'""").fetchone()[0] if version >= 6 else None
        if (identity(folder), identity(path)) != (directory, database):
            raise ValueError("工程位置在读取时发生变化")
        return dict(info, path=str(folder), directory=list(directory), database=list(database),
                    version=version, indexed=indexed, confirmed=confirmed)
    except FileNotFoundError as exc:
        raise ProjectError("PROJECT_MISSING", "找不到工程索引，请接回工程盘或重新定位") from exc
    except (sqlite3.Error, OSError, ValueError, TypeError) as exc:
        message = str(exc) if isinstance(exc, ValueError) else "无法读取工程索引，请检查文件和目录权限"
        raise ProjectError("PROJECT_FORMAT", message) from exc


def overlaps(a, b):
    return a.is_relative_to(b) or b.is_relative_to(a)


def new_location(parent, name, protected):
    if not isinstance(name, str):
        raise ValueError("请输入工程名称")
    name = name.strip()
    if (not name or name.endswith(".") or re.search(r'[<>:"/\\|?*\x00-\x1f]', name)
            or os.path.isreserved(name) or len(name.encode("utf-16-le")) > 510):
        raise ValueError("请输入有效的 Windows 文件夹名称")
    parent = local_folder(parent)
    if not parent.is_dir():
        raise ValueError("保存位置不可用，请重新选择文件夹")
    folder = parent / name
    if len(str(folder).encode("utf-16-le")) // 2 + 80 >= 260:
        raise ValueError("工程路径过长，请选择更短的位置或名称")
    if any(overlaps(folder, item) for item in protected):
        raise ValueError("工程位置须与已有工程、内部数据、照片来源及整理目标分开")
    if os.path.lexists(folder):
        raise ValueError("同名文件或目录已存在，请更改名称或保存位置")
    return folder


def create(folder):
    """Publish only a complete database, using Windows' no-replacement rename."""
    path = Path(tempfile.mkdtemp(prefix=".lpo-new-", dir=folder.parent))
    marker = identity(path)
    try:
        with storage.database(path) as db:
            for version in range(2, 7):
                with db:
                    db.executescript(Path(__file__).with_name(f"{version:03}.sql").read_text(encoding="utf8"))
            migrate(db, folder.name)
        inspect(path)
        path.rename(folder)
    finally:
        if path.is_dir() and scan.local(path) == path and identity(path) == marker:
            shutil.rmtree(path)


def session_lock(folder):
    folder = local_folder(folder)
    path = storage.internal_file(folder, "project.lock")
    stream = path.open("a+b")
    try:
        stream.seek(0)
        msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError as exc:
        stream.close()
        raise ProjectError("PROJECT_OCCUPIED", "工程正在使用，请在原窗口关闭后重试") from exc
    return stream


def upgrade(folder, expected):
    from .web import review
    if expected["version"] < VERSION:
        with storage.database(folder, existing=True) as db:
            # One complete rollback copy also covers upgrades traversing several versions.
            rollback = None
            if expected["version"] >= 4:
                from .organize.snapshots import save
                rollback = save(db, folder, "工程接入前完整回退备份")
            else:
                with closing(sqlite3.connect(folder / f"before-project-{uuid4().hex}.sqlite3")) as copy:
                    db.backup(copy)
                    if copy.execute("PRAGMA integrity_check").fetchone()[0] != "ok" or copy.execute("PRAGMA foreign_key_check").fetchone():
                        raise ValueError("升级前备份校验失败")
            review.upgrade(db, folder)
            migrate(db, "默认工程")
            if rollback:
                from .organize.snapshots import register_legacy
                register_legacy(folder, rollback.name, project_info(db)["id"])


def write_state(path, data):
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf8") as stream:
            tmp = Path(stream.name)
            json.dump(data, stream, ensure_ascii=False)
        tmp.replace(path)
    finally:
        if tmp:
            tmp.unlink(missing_ok=True)


def configured_paths(config):
    return [Path(value) for value in [*config.get("roots", []), config.get("target")] if value]


def validate_scope(folder, config, protected):
    for path in configured_paths(config):
        if not path.is_absolute() or path.drive.startswith("\\\\"):
            raise ValueError("工程记录中的照片或整理路径无效，请重新设置目录")
        if any(overlaps(path, item) for item in [folder, *protected]):
            raise ValueError("照片来源及整理目标须与工程和程序内部数据分开")


class Recent:
    def __init__(self, home):
        self.folder = home / ".lpo-state"
        self.rows = []
        self.last = None
        self.warning = None
        try:
            scan.local(self.folder)
            with storage.internal_file(self.folder, "projects.json").open(encoding="utf8") as stream:
                data = json.load(stream)
            if data["version"] != 1 or not isinstance(data["rows"], list):
                raise ValueError
            for row in data["rows"]:
                if str(UUID(row["id"])) != row["id"]:
                    raise ValueError
                if not all(isinstance(row[k], str) for k in ("name", "path", "opened")):
                    raise ValueError
                if not all(isinstance(row[k], list) and len(row[k]) == 2 and
                           all(type(n) is int for n in row[k]) for k in ("directory", "database")):
                    raise ValueError
                self.rows.append(row)
            self.last = data["last"]
        except FileNotFoundError:
            pass
        except (OSError, ValueError, TypeError, KeyError):
            self.rows = []
            self.warning = "无法读取最近工程，请手动打开工程"

    def save(self):
        try:
            scan.local(self.folder).mkdir(exist_ok=True)
            path = storage.internal_file(self.folder, "projects.json")
            write_state(path, dict(version=1, last=self.last, rows=self.rows))
            self.warning = None
        except (OSError, ValueError):
            self.warning = "最近工程列表未能保存，工程数据已独立保存"
