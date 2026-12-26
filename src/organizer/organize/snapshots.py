"""Verified SQLite snapshots. Configuration and both journals live inside SQLite."""
from contextlib import closing
from datetime import datetime
import hashlib
import json
import re
import sqlite3
from uuid import uuid4

from .. import storage,scan,projects
from .winfiles import safe,locked,dispose


def checksum(path):
    with safe(path).open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def verify(db):
    if db.execute("PRAGMA application_id").fetchone()[0]!=storage.APP_ID or db.execute("PRAGMA user_version").fetchone()[0] not in (4,5,6,7):
        raise ValueError("快照版本不匹配")
    projects.project_info(db)
    if db.execute("PRAGMA integrity_check").fetchone()[0]!="ok" or db.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError("快照完整性检查失败")


def stats(db):
    return {name:db.execute(f"SELECT count(*) FROM {name}").fetchone()[0]
            for name in ("files","reviews","operations")}


def save(db, folder, reason):
    path=safe(folder)/f"review-{uuid4().hex}.sqlite3"
    path.touch(exist_ok=False)
    with closing(sqlite3.connect(path)) as copy:
        db.backup(copy)
        verify(copy)
        counts=stats(copy)
    manifest=dict(name=path.name,reason=reason,created=datetime.now().isoformat(timespec="seconds"),
                  sha=checksum(path),counts=counts)
    if info := projects.project_info(db):
        manifest["project"] = info["id"]
    with path.with_suffix(".json").open("x",encoding="utf8") as file:
        json.dump(manifest,file,ensure_ascii=False)
    return path


def metadata(folder,name,project=None):
    if not isinstance(name,str) or not re.fullmatch(r"review-[a-f0-9]{32}\.sqlite3",name):
        raise ValueError("不支持的备份名称")
    path=safe(folder/name)
    data=json.loads(storage.internal_file(folder,path.with_suffix(".json").name).read_text(encoding="utf8"))
    if (not isinstance(data,dict) or data.get("name")!=name
            or not all(isinstance(data.get(k),str) for k in ("created","reason","sha"))
            or not re.fullmatch(r"[a-f0-9]{64}",data["sha"])
            or not isinstance(data.get("counts"),dict)
            or any(type(data["counts"].get(k))!=int for k in ("files","reviews","operations"))
            or not path.is_file() or path.stat().st_nlink!=1):
        raise ValueError("备份文件异常")
    if project is not None:
        if checksum(path) != data["sha"]:
            raise ValueError("备份不属于当前工程或摘要不符")
        if "project" not in data:
            if legacy_manifest(folder, project).get(name) != data["sha"]:
                raise ValueError("旧备份的工程归属尚未核对")
            return data
        if data["project"] != project:
            raise ValueError("备份不属于当前工程或摘要不符")
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro&immutable=1",uri=True)) as copy:
            info = projects.project_info(copy)
            if not info or info["id"] != project:
                raise ValueError("备份工程身份不匹配")
    return data


def legacy_manifest(folder, project):
    path = storage.internal_file(folder, "legacy-backups.json")
    try:
        data = json.loads(path.read_text(encoding="utf8"))
    except FileNotFoundError:
        return {}
    if data["project"] != project or not isinstance(data["entries"], dict):
        raise ValueError("旧备份归属清单无效")
    return data["entries"]


def legacy_candidates(folder, project):
    registered = legacy_manifest(folder, project)
    return [row for row in listing(folder)
            if "project" not in row and row["name"] not in registered]


def register_legacy(folder, name, project):
    data = check(folder, name)
    if "project" in data:
        raise ValueError("这个备份已有工程身份")
    path = safe(folder/name)
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro&immutable=1", uri=True)) as copy:
        verify(copy)
        if projects.project_info(copy):
            raise ValueError("拒绝重新绑定已有工程身份的备份")
    if checksum(path) != data["sha"]:
        raise ValueError("备份核对期间变化")
    entries = legacy_manifest(folder, project)
    entries[name] = data["sha"]
    projects.write_state(storage.internal_file(folder, "legacy-backups.json"),
                         dict(project=project, entries=entries))


def listing(folder,project=None):
    rows=[]
    for entry in folder.glob("review-*.json"):
        try:
            rows.append(metadata(folder,entry.with_suffix(".sqlite3").name,project))
        except (ValueError,KeyError,OSError,TypeError,sqlite3.Error):
            continue
    return sorted(rows,key=lambda x:x["created"],reverse=True)


def deletion_plan(folder,names,all_backups,project=None):
    if (not isinstance(names,list) or not names or type(all_backups) is not bool
            or not all(isinstance(name,str) for name in names) or len(set(names))!=len(names)):
        raise ValueError("请重新勾选要删除的备份")
    if all_backups and set(names)!={row["name"] for row in listing(folder,project)}:
        raise ValueError("备份列表已变化，请重新打开备份恢复")
    entries=[]
    for name in names:
        data=metadata(folder,name,project)
        path=folder/name
        manifest=safe(path.with_suffix(".json"))
        if manifest.stat().st_nlink!=1:
            raise ValueError("备份说明文件存在硬链接，无法删除")
        entries.append(dict(name=name,created=data["created"],reason=data["reason"],
                            db_sig=scan.signature(path),sha=data["sha"],
                            json_sig=scan.signature(manifest),json_sha=checksum(manifest)))
    return entries


def delete_backups(folder,entries):
    deleted=0
    errors=[]
    for entry in entries:
        path=folder/entry["name"]
        try:
            # Open both members before removing either. Never follow a replaced path.
            with locked(path,entry["db_sig"],entry["sha"],remove=True) as database, \
                 locked(path.with_suffix(".json"),entry["json_sig"],entry["json_sha"],remove=True) as manifest:
                dispose(database)
                deleted+=1
                dispose(manifest)
        except (ValueError,OSError) as exc:
            errors.append(f"{path.name} · {exc}")
    message=f"已删除 {deleted} / {len(entries)} 份备份"
    if errors:
        message+="，部分文件未删除，请核对详情"
    return dict(message=message,errors=errors)


def check(folder,name,project=None):
    data=metadata(folder,name,project)
    if checksum(folder/name)!=data["sha"]:
        raise ValueError("备份摘要不符，禁止恢复")
    return data


def live_file(db,row):
    # Restoring an older database can reuse both integer IDs. Equal bytes
    # alone cannot distinguish the reviewed file from an independent copy.
    current=db.execute("SELECT * FROM files WHERE image=? AND version=? AND sha256=?",
                       (row["image"],row["version"],row["sha256"])).fetchone()
    if current is None:
        return row
    original=(row["identity"],row["ctime_ns"])
    latest=(current["identity"],current["ctime_ns"])
    if original==latest:
        return current
    # A verified move creates a new file identity, as does an undo. Follow
    # only recorded transfers of this version, in execution order.
    known={original}
    for src,dst in db.execute("""SELECT src_sig,dst_sig FROM operations
            WHERE version=? AND image=? AND digest=? AND kind IN ('move','trash','undo_move')
              AND state IN ('registered','done','undone') ORDER BY rowid""",
            (row["version"],row["image"],row["sha256"])):
        source=json.loads(src)
        if (source[0],source[3]) in known:
            target=json.loads(dst)
            known.add((target[0],target[3]))
    return current if latest in known else row


def restore(db,folder,data):
    # Keep newer operation history; never replay file mutations during restore.
    path=safe(folder/data["name"])
    info = projects.project_info(db)
    if check(folder,path.name,info and info["id"])!=data:
        raise ValueError("备份发生变化")
    before=save(db,folder,"恢复前自动备份")
    work=folder/f"restore-{uuid4().hex}.tmp"
    work.touch(exist_ok=False)
    stale=0
    try:
        with closing(sqlite3.connect(work)) as dest:
            dest.row_factory=sqlite3.Row
            with closing(sqlite3.connect(path.as_uri()+"?mode=ro&immutable=1",uri=True)) as src:
                verify(src)
                origin = projects.project_info(src)
                if info and origin and origin != info:
                    raise ValueError("备份工程身份不匹配")
                src.backup(dest)
            if dest.execute("PRAGMA user_version").fetchone()[0]==4 and db.execute("PRAGMA user_version").fetchone()[0]>=5:
                from pathlib import Path
                dest.executescript(Path(__file__).parents[1].joinpath("005.sql").read_text(encoding="utf8"))
            if dest.execute("PRAGMA user_version").fetchone()[0]==5:
                from ..web.review import migrate_six
                migrate_six(dest)
            if info and not origin:
                projects.migrate(dest, info["name"], info=info)
            if checksum(path)!=data["sha"]:
                raise ValueError("备份读取期间变化")
            with dest:
                for table in ("operations","operation_events"):
                    dest.execute(f"DELETE FROM {table}")
                    rows=db.execute(f"SELECT * FROM {table}")
                    placeholders=",".join("?" for _ in rows.description)
                    dest.executemany(f"INSERT INTO {table} VALUES({placeholders})",rows)
                dest.execute("UPDATE review_settings SET revision=?",
                             (db.execute("SELECT revision+1 FROM review_settings").fetchone()[0],))
                dest.execute("UPDATE tasks SET state='cancelled' WHERE state IN ('running','enumerating','paused')")
                dest.execute("UPDATE ai_runs SET state='interrupted' WHERE state='running'")
                # Release the old path keys together in the private copy. Two
                # verified files may have exchanged names since the snapshot.
                online=dest.execute("SELECT * FROM files WHERE state='online'").fetchall()
                dest.execute("UPDATE files SET state='missing' WHERE state='online'")
                for row in online:
                    live=live_file(db,row)
                    sig=[live[k] for k in ("identity","size","mtime_ns","ctime_ns")]
                    try:
                        with locked(live["path"],sig,row["sha256"]):
                            pass
                    except (ValueError,OSError):
                        stale+=1
                        continue
                    key=scan.key(live["path"])
                    dest.execute("UPDATE files SET state='missing' WHERE key=? AND state!='missing' AND state='failed'",(key,))
                    dest.execute("""UPDATE files SET state='online',key=?,path=?,name=?,identity=?,size=?,mtime_ns=?,ctime_ns=?
                                    WHERE image=?""",(key,live["path"],live["name"],*sig,row["image"]))
            verify(dest)
            dest.backup(db)
    finally:
        work.unlink(missing_ok=True)
    return {"message":f"已恢复。{stale} 项无法核实，已标为缺失。未修改磁盘图片。恢复前快照 {before.name}"}
