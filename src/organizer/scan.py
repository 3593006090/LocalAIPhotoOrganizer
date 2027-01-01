"""Read-only scan and incremental reconciliation."""
import hashlib
import json
import os
import sqlite3
import stat
import time
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from pathlib import Path

import psutil
from PIL import UnidentifiedImageError

from . import index, metadata, storage

VIDEO_SUFFIXES = {".mp4", ".mov", ".m4v", ".avi", ".mkv", ".webm", ".3gp", ".3g2"}
SYSTEM_FILES = {".ds_store", ".nomedia", ".database_uuid", "thumbs.db", "desktop.ini"}


def video_header(header):
    if header[4:8] == b"ftyp":
        return header[8:12] in {b"isom", b"mp41", b"mp42", b"avc1", b"qt  ", b"M4V "} or header[8:11] == b"3gp"
    return (header.startswith(b"RIFF") and header[8:12] == b"AVI ") or header.startswith(b"\x1a\x45\xdf\xa3")


def key(path):
    return os.path.normcase(str(path))


def within(path, roots):
    return any(path.is_relative_to(root) for root in roots)


def local(value):
    raw = Path(value).absolute()
    if raw.drive.startswith("\\\\") or not raw.drive:
        raise ValueError("仅接受本地盘符路径")
    path = Path(os.path.abspath(raw))
    if path.resolve() != path or any(p.is_junction() or p.is_symlink() or
            (p.exists() and p.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)
            for p in (path,*path.parents)):
        raise ValueError(f"拒绝链接路径 {path}")
    return path


def plan(roots, excluded, target, folder, deep=False):
    roots = list(dict.fromkeys(map(local, roots)))
    excluded = list(dict.fromkeys(map(local, excluded)))
    target, folder = local(target), local(folder)
    if any(within(root,[target]) for root in roots):
        raise ValueError("整理目标目录不能与图片目录相同，也不能包含图片目录")
    if not roots or any(within(root,[*excluded,folder]) for root in roots):
        raise ValueError("扫描根不能为空或位于排除范围内")
    if within(folder,[*roots,target]) or within(target,[folder]):
        raise ValueError("内部数据目录须与图库及整理目标分离")
    return dict(roots=list(map(str,roots)),exclude=list(map(str,excluded)),
                target=str(target),folder=str(folder),deep=deep)


def validate_directories(config):
    """Validate interactive scan settings without creating or writing any files."""
    for label,paths in (("图片目录",config["roots"]),("整理目标目录",[config["target"]])):
        for path in paths:
            try:
                with os.scandir(local(path)):
                    pass
            except OSError as exc:
                raise ValueError(f"{label}不存在或无法访问，请先创建或重新选择：{path}") from exc
    return config


def identity(s):
    return f"{s.st_dev}:{s.st_ino}"


def signature(path):
    s = path.lstat()
    if not stat.S_ISREG(s.st_mode) or s.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError("非普通文件")
    return identity(s), s.st_size, s.st_mtime_ns, s.st_birthtime_ns


def roots_ok(db, task, roots):
    known = dict(db.execute("SELECT path,identity FROM roots WHERE task=?", (task,)))
    for root in roots:
        if not local(root).is_dir():
            raise OSError(f"根目录不可用 {root}")
        ident = identity(root.stat())
        if str(root) in known and known[str(root)] != ident:
            raise OSError(f"扫描根已被替换 {root}")
        prior = db.execute("SELECT identity FROM roots WHERE path=? AND task<? ORDER BY task DESC LIMIT 1",
                           (str(root),task)).fetchone()
        if prior and prior[0] != ident:
            raise OSError(f"目录身份与历史不符 {root}")
        db.execute("INSERT OR IGNORE INTO roots VALUES(?,?,?)",(task,str(root),ident))


def pending_copies(db):
    # An interrupted move may leave two files. Indexing the unregistered
    # side as a new image would occupy the path needed by recheck/finish.
    copies={}
    for row in db.execute("""SELECT o.* FROM operations o JOIN files f
            ON f.image=o.image AND f.version=o.version AND f.sha256=o.digest
            WHERE (o.state='registered' AND f.path=o.dst AND f.identity=json_extract(o.dst_sig,'$[0]')
                   AND f.ctime_ns=json_extract(o.dst_sig,'$[3]'))
               OR (o.kind='undo_move' AND o.state='ready' AND f.path=o.src
                   AND f.identity=json_extract(o.src_sig,'$[0]') AND f.ctime_ns=json_extract(o.src_sig,'$[3]'))"""):
        side="src" if row["state"]=="registered" else "dst"
        copies[key(row[side])]=tuple(json.loads(row[side+"_sig"]))
    return copies


def enumerate_files(db, task, roots, excluded,progress=None):
    permanent = {}
    schema=db.execute("PRAGMA user_version").fetchone()[0]
    copies=pending_copies(db) if schema>=4 else {}
    if schema>=3:
        permanent = {k:(ident,born) for k,ident,born in db.execute("""
            SELECT f.key,f.identity,f.ctime_ns FROM files f JOIN excluded_images x ON x.image=f.image
            WHERE f.state!='missing'""")}
    pending = list(roots)
    count=0
    last=time.monotonic()
    visited = set()
    while pending:
        folder = pending.pop()
        if folder in visited or within(folder, excluded):
            continue
        visited.add(folder)
        try:
            with os.scandir(local(folder)) as entries:
                for entry in entries:
                    path = Path(entry.path)
                    if within(path, excluded):
                        continue
                    try:
                        info = entry.stat(follow_symlinks=False)
                        if info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                            continue
                        if stat.S_ISDIR(info.st_mode):
                            pending.append(path)
                        elif stat.S_ISREG(info.st_mode):
                            file_key=key(path)
                            if file_key in copies and signature(path)==copies[file_key]:
                                continue
                            prior=permanent.get(file_key)
                            if prior:
                                # Windows directory enumeration can omit the file ID.
                                current=path.lstat()
                                if prior==(identity(current),current.st_birthtime_ns):
                                    continue
                            db.execute("INSERT OR IGNORE INTO work_items(task,key,path) VALUES(?,?,?)",
                                       (task,file_key,str(path)))
                            count+=1
                            if progress and time.monotonic()-last>=1:
                                progress(f"正在读取目录 · 已发现 {count} 个文件")
                                last=time.monotonic()
                    except OSError as exc:
                        storage.error(db, task, path, "enumeration", exc)
        except (OSError, ValueError) as exc:
            if folder in roots:
                raise OSError(f"根目录读取失败 {folder}: {exc}") from exc
            storage.error(db, task, folder, "enumeration", exc)


def swapped_file(db, task, old, path, sig, digest, scope):
    """NTFS tunneling can preserve creation times by name across a two-way swap."""
    identity, size, modified, born = sig
    if identity.endswith(":0"):
        return None
    rows = db.execute("""SELECT * FROM files WHERE identity=? AND sha256=?
                         AND size=? AND mtime_ns=? LIMIT 2""",
                      (identity,digest,size,modified)).fetchall()
    if len(rows)!=1 or path.stat().st_nlink!=1:
        return None
    candidate = rows[0]
    previous = Path(candidate["path"])
    if previous==path or not scope(previous) or previous.parent!=path.parent:
        return None
    if old:
        if candidate["state"]!="online" or old["ctime_ns"]!=born or old["identity"]==identity:
            return None
        peer = old
    else:
        # The first half has already moved and displaced this row in this task.
        if candidate["state"]!="missing" or candidate["last_task"]!=task:
            return None
        peer = db.execute("""SELECT f.* FROM files f JOIN path_history h ON f.image=h.image
            WHERE f.path=? AND f.state='online' AND h.task=? AND h.event='moved' AND h.path=f.path
            AND EXISTS(SELECT 1 FROM path_history WHERE task=h.task AND image=?
                       AND event='displaced' AND path=f.path)""",
            (str(previous),task,candidate["image"])).fetchone()
        if not peer:
            return None
    try:
        other = local(previous)
        before = signature(other)
        if (before[:3]!=(peer["identity"],peer["size"],peer["mtime_ns"]) or
                before[0].endswith(":0") or other.stat().st_nlink!=1 or
                before[3]!=(candidate["ctime_ns"] if old else peer["ctime_ns"])):
            return None
        with other.open("rb") as stream:
            if hashlib.file_digest(stream,"sha256").hexdigest()!=peer["sha256"]:
                return None
        if signature(other)!=before or signature(path)!=sig:
            return None
    except (OSError,ValueError):
        return None
    return candidate


def process(db, task, item, pool, deep, scope):
    path = local(item["path"])
    sig = signature(path)
    old = db.execute("SELECT * FROM files WHERE key=? AND state!='missing'",(item["key"],)).fetchone()
    same = old and old["state"] == "online" and index.matches(old, path, sig)
    if same and not deep:
        db.execute("UPDATE files SET last_task=? WHERE image=?", (task,old["image"]))
        return "unchanged"
    with path.open("rb") as stream:
        if not old and path.suffix.lower() in VIDEO_SUFFIXES and video_header(stream.peek(12)[:12]):
            return "video"
        digest = hashlib.file_digest(stream,"sha256").hexdigest()
    if same and old["sha256"] == digest:
        fmt=db.execute("SELECT format FROM versions WHERE id=?",(old["version"],)).fetchone()[0]
        if fmt in ("HEIF","HEIC"):
            pool.submit(metadata.read,path,True).result(timeout=90)
        if signature(path) != sig:
            raise OSError("校验期间发生变化")
        db.execute("UPDATE files SET last_task=? WHERE image=?", (task,old["image"]))
        return "verified"
    try:
        result = pool.submit(metadata.read,path,deep).result(timeout=90)
    except UnidentifiedImageError as exc:
        # Preserve valid images with unusual names and surface changes to indexed files.
        if not old:
            if path.name.lower() in SYSTEM_FILES:
                return "system_file"
            if path.suffix.lower() in VIDEO_SUFFIXES:
                return "video"
            if path.suffix.lower() == ".jpg" and any(part.lower() in {".gs_fs0", ".gs_fs6"} for part in path.parts):
                return "unreadable_cache"
        raise ValueError("无法识别图片，请检查文件是否完整或格式是否受支持") from exc
    if signature(path) != sig or local(path) != path:
        raise OSError("读取期间发生变化")
    chosen, event = index.match_file(db, old, path, sig, digest, scope, local)
    if chosen is None:
        chosen = swapped_file(db,task,old,path,sig,digest,scope)
        if chosen:
            event = "moved"
    if old and chosen != old:
        index.retire(db, task, old, "displaced")
    status = storage.save(db,task,path,item["key"],sig,digest,result,chosen,verified_move=event=="moved")
    if db.execute("PRAGMA user_version").fetchone()[0]>=3:
        # A vacated path may now belong to another file. Retain exclusions by image ID.
        db.execute("""UPDATE excluded_images SET key='image:'||image WHERE key=?
                   AND image!=(SELECT image FROM files WHERE key=? AND state='online')""",
                   (item["key"],item["key"]))
        if chosen:
            db.execute("UPDATE excluded_images SET key=? WHERE image=?",(item["key"],chosen["image"]))
    if event:
        db.execute("INSERT INTO path_history VALUES(?,?,?,?)", (chosen["image"],task,str(path),event))
    return event or status


def recheck(db, task, deep):
    rows = db.execute("""SELECT f.* FROM files f JOIN work_items w ON w.key=f.key
        WHERE w.task=? AND f.last_task=? AND f.state='online' AND w.state!='pending'""",(task,task))
    for row in rows.fetchall():
        path = Path(row["path"])
        try:
            if index.matches(row,local(path),signature(path)):
                if not deep:
                    continue
                with path.open("rb") as stream:
                    if hashlib.file_digest(stream,"sha256").hexdigest()==row["sha256"]:
                        continue
        except FileNotFoundError:
            index.retire(db,task,row,"missing")
            db.execute("UPDATE work_items SET state='missing' WHERE task=? AND key=?", (task,row["key"]))
            continue
        except (OSError,ValueError):
            pass  # Retry through the normal worker for per-file errors.
        db.execute("UPDATE work_items SET state='pending' WHERE task=? AND key=?", (task,row["key"]))


def reconcile(db, task, scope):
    permanent = set()
    if db.execute("PRAGMA user_version").fetchone()[0]>=3:
        permanent = {row[0] for row in db.execute("SELECT image FROM excluded_images")}
    rows = db.execute("SELECT * FROM files WHERE last_task!=? AND state!='missing'", (task,))
    for row in rows.fetchall():
        path = Path(row["path"])
        if row["image"] in permanent or not scope(path):
            continue
        try:
            local(path).lstat()
        except FileNotFoundError:
            index.retire(db, task, row, "missing")
        except (OSError, ValueError) as exc:
            storage.error(db, task, path, "enumeration", exc)


def run(db, config, resume=None, limit=None, progress=print):
    roots = list(map(Path,config["roots"]))
    excluded = list(map(Path,[*config["exclude"],config["target"],config["folder"]]))
    task = resume
    if task is None:
        with db:
            active = db.execute("SELECT id FROM tasks WHERE state NOT IN ('done','partial','cancelled')").fetchone()
            if active:
                raise ValueError(f"存在未完成任务 {active[0]}，请先继续或取消")
            task = db.execute("INSERT INTO tasks(plan,state) VALUES(?,'enumerating')",
                              (json.dumps(config),)).lastrowid
            roots_ok(db,task,roots)
            for kind, paths in (("user",config["exclude"]),("target",[config["target"]])):
                db.executemany("INSERT INTO exclusions VALUES(?,?,?)",[(task,p,kind) for p in paths])
    current = db.execute("SELECT * FROM tasks WHERE id=?", (task,)).fetchone()
    if not current or current["state"] in ("done","partial","cancelled") or json.loads(current["plan"])!=config:
        raise ValueError("任务不存在、已完成或计划变化")
    pool = ProcessPoolExecutor(max_workers=1)
    try:
        progress(f"任务 {task} 检查扫描范围")
        with db:
            roots_ok(db,task,roots)
            # Enumeration and queue insertion commit together. An early pause
            # rolls both back, so resume must enumerate again, not skip the queue.
            if current["state"]=="enumerating" or (current["state"]=="paused" and
                    not db.execute("SELECT 1 FROM work_items WHERE task=? LIMIT 1",(task,)).fetchone()):
                progress(f"正在列出 {len(roots)} 个图片目录中的文件，跳过排除范围")
                enumerate_files(db,task,roots,excluded,progress)
                db.execute("UPDATE tasks SET state='running' WHERE id=?",(task,))
            else:
                progress("正在核对上次已处理的文件，准备继续索引")
                recheck(db,task,config["deep"])
        blocked = [Path(r[0]) for r in db.execute(
            "SELECT path FROM errors WHERE task=? AND stage='enumeration'", (task,))]
        protected = excluded + blocked

        def scope(path):
            return within(path, roots) and not within(path, protected)

        storage.state(db,task,"running")
        total = db.execute("SELECT count(*) FROM work_items WHERE task=?", (task,)).fetchone()[0]
        start = time.monotonic()
        last_progress = start
        items = db.execute("SELECT * FROM work_items WHERE task=? AND state='pending'",(task,)).fetchall()
        progress(f"文件列表已就绪 · 共 {total} 项，待检查 {len(items)} 项")
        last_file=None
        for i,item in enumerate(items):
            if limit is not None and i>=limit:
                storage.state(db,task,"paused")
                return storage.report(db,task)
            if last_file is None or time.monotonic()-last_file>=0.6:
                last_file=time.monotonic()
                mode="深度检查" if config["deep"] else "检查文件信息"
                progress(f"正在{mode} {total-len(items)+i+1}/{total} · {Path(item['path']).name}")
            with db:
                try:
                    result = process(db,task,item,pool,config["deep"],scope)
                except (BrokenProcessPool,TimeoutError) as exc:
                    pool.kill_workers()
                    pool = ProcessPoolExecutor(max_workers=1)
                    result = "failed"
                    storage.error(db,task,item["path"],"worker",exc)
                except sqlite3.Error:
                    raise
                except Exception as exc:
                    result = "failed"
                    storage.error(db,task,item["path"],"read",exc)
                if result=="failed":
                    db.execute("UPDATE files SET state='failed',last_task=? WHERE key=? AND state!='missing'",
                               (task,item["key"]))
                db.execute("UPDATE work_items SET state=? WHERE task=? AND key=?",(result,task,item["key"]))
            now = time.monotonic()
            if i%25==0 or i+1==len(items) or now-last_progress>=1:
                last_progress = now
                speed = (i+1)/max(now-start,0.001)
                left = len(items)-i-1
                errors = db.execute("SELECT count(*) FROM errors WHERE task=?", (task,)).fetchone()[0]
                progress(f"已检查 {total-left}/{total} 项 · {speed:.1f} 项/秒 · 预计剩余 {left/speed:.0f} 秒 (ETA) · "
                         f"异常 {errors} 条 · CPU {psutil.cpu_percent()}% · 内存 {psutil.virtual_memory().percent}%")
        progress("正在核对缺失文件和目录变化，汇总索引结果")
        with db:
            roots_ok(db,task,roots)
            reconcile(db,task,scope)
            incomplete = db.execute("SELECT 1 FROM errors WHERE task=? AND stage='enumeration' LIMIT 1",
                                    (task,)).fetchone()
            db.execute("UPDATE tasks SET state=?,updated=CURRENT_TIMESTAMP WHERE id=?",
                       ("partial" if incomplete else "done",task))
    except KeyboardInterrupt:
        db.rollback()
        pool.kill_workers()
        if db.execute("SELECT state FROM tasks WHERE id=?", (task,)).fetchone()[0] in ("enumerating","running"):
            storage.state(db,task,"paused")
    except OSError as exc:
        db.rollback()
        with db:
            storage.error(db,task,";".join(config["roots"]),"scope",exc)
            db.execute("""UPDATE tasks SET state='cancelled',updated=CURRENT_TIMESTAMP
                          WHERE id=? AND state='enumerating'
                          AND NOT EXISTS(SELECT 1 FROM work_items WHERE task=?)""",(task,task))
        raise
    finally:
        pool.shutdown()
    return storage.report(db,task)
