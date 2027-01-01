"""One local SQLite writer. All completed items are transaction checkpoints."""
import json
import logging
import sqlite3
from contextlib import contextmanager
from pathlib import Path

APP_ID = 1280331599


def internal_file(folder, name):
    import stat
    entry = folder / name
    if entry.is_symlink() or entry.is_junction() or (entry.exists() and
            (not entry.is_file() or entry.stat().st_nlink != 1 or
             entry.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)):
        raise ValueError(f"不安全的内部文件 {entry}")
    return entry


def _index_path(folder):
    if folder.is_symlink() or folder.is_junction():
        raise ValueError("索引目录不可为链接")
    path = folder / "index.sqlite3"
    for name in ("writer.lock", "project.lock", path.name, path.name+"-wal", path.name+"-shm", path.name+"-journal"):
        internal_file(folder, name)
    return path


def existing_index(folder):
    path = _index_path(folder)
    if path.stat().st_size == 0:
        raise ValueError("工程索引为空，无法打开")
    return path


@contextmanager
def reader(folder,*,shared=False):
    """Read committed WAL data without taking the exclusive application writer lock."""
    path=_index_path(folder)
    db=sqlite3.connect(path.as_uri()+"?mode=ro",uri=True,timeout=2,check_same_thread=not shared)
    try:
        db.execute("PRAGMA temp_store=MEMORY")
        db.row_factory=sqlite3.Row
        if db.execute("PRAGMA application_id").fetchone()[0]!=APP_ID or db.execute("PRAGMA user_version").fetchone()[0] not in (6,7):
            raise ValueError("图库数据库类型或版本不匹配")
        yield db
    finally:
        db.close()


@contextmanager
def database(folder, *, existing=False):
    import msvcrt
    if not existing and folder.is_dir() and not (folder/"index.sqlite3").exists() and any(folder.glob("deleted-*.sqlite3")):
        raise ValueError("该工程已删除，请先在工程管理中恢复")
    if not existing:
        folder.mkdir(exist_ok=True)
    path=existing_index(folder) if existing else _index_path(folder)
    with (folder / "writer.lock").open("a+b") as lock:
        lock.seek(0)
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        fresh = not path.exists()
        db = sqlite3.connect(path.as_uri()+"?mode=rw",uri=True) if existing else sqlite3.connect(path)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA temp_store=MEMORY")
            db.execute("PRAGMA foreign_keys=ON")
            if not existing and (fresh or path.stat().st_size == 0):
                db.executescript(Path(__file__).with_name("001.sql").read_text(encoding="utf8"))
            if (db.execute("PRAGMA application_id").fetchone()[0] != APP_ID or
                    db.execute("PRAGMA user_version").fetchone()[0] not in (1,2,3,4,5,6,7)):
                raise ValueError("数据库类型或版本不匹配，拒绝写入")
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA synchronous=FULL")
            yield db
        finally:
            db.close()


def error(db, task, path, stage, exc):
    logging.warning("%s %s %s", stage, path, exc)
    db.execute("INSERT INTO errors(task,path,stage,kind,reason) VALUES(?,?,?,?,?)",
               (task, str(path), stage, type(exc).__name__, str(exc)[:1000]))


def state(db, task, value):
    with db:
        db.execute("UPDATE tasks SET state=?,updated=CURRENT_TIMESTAMP WHERE id=?", (value, task))


def cancel(db, task):
    with db:
        changed = db.execute("""UPDATE tasks SET state='cancelled',updated=CURRENT_TIMESTAMP
                 WHERE id=? AND state IN ('enumerating','running','paused')""", (task,))
        if not changed.rowcount:
            raise ValueError("任务不存在或已经结束")
        db.execute("UPDATE work_items SET state='cancelled' WHERE task=? AND state='pending'", (task,))
    return report(db,task)


def save(db, task, path, key, signature, digest, result, old, *, verified_move=False):
    meta, fields, warning = result
    if old:
        image = old["image"]
    else:
        image = db.execute("INSERT INTO images(original_path,original_name,original_hash) VALUES(?,?,?)",
                           (str(path), path.name, digest)).lastrowid
        db.execute("INSERT INTO path_history VALUES(?,?,?,?)", (image, task, str(path), "new"))
    fmt, width, height, frames, preview = meta
    # The identity matcher has already ruled out ambiguous moves. Keep all
    # version-bound decisions and features when only the location changed.
    if (old and old["sha256"]==digest and old["identity"]==signature[0]
            and (verified_move or old["ctime_ns"]==signature[3])):
        version=old["version"]
    else:
        version = db.execute("""INSERT INTO versions(image,task,sha256,format,width,height,frames,preview)
                                VALUES(?,?,?,?,?,?,?,?)""",
                             (image,task,digest,fmt,width,height,json.dumps(frames),preview)).lastrowid
        db.execute("INSERT INTO exif VALUES(?,?,?,?,?,?,?,?)", (version,*fields))
    if warning is not None:
        error(db,task,path,"exif",ValueError(warning))
    db.execute("""INSERT INTO files VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(image) DO UPDATE SET version=excluded.version,key=excluded.key,
        path=excluded.path,name=excluded.name,identity=excluded.identity,size=excluded.size,
        mtime_ns=excluded.mtime_ns,ctime_ns=excluded.ctime_ns,sha256=excluded.sha256,
        state=excluded.state,last_task=excluded.last_task""",
        (image,version,key,str(path),path.name,*signature,digest,"online",task))
    return "updated" if old else "new"


def report(db, task):
    counts = dict(db.execute("SELECT state,count(*) FROM work_items WHERE task=? GROUP BY state",(task,)))
    info = db.execute("SELECT * FROM tasks WHERE id=?",(task,)).fetchone()
    formats = dict(db.execute("SELECT format,count(*) FROM versions WHERE task=? GROUP BY format",(task,)))
    return dict(task=task, state=info["state"], started_utc=info["started"],updated_utc=info["updated"],
                scope=json.loads(info["plan"]), indexed_formats=formats,
                total=sum(counts.values()), counts=counts,
                missing=db.execute("SELECT count(*) FROM path_history WHERE task=? AND event='missing'",(task,)).fetchone()[0],
                errors=[dict(r) for r in db.execute("SELECT * FROM errors WHERE task=?",(task,))])
