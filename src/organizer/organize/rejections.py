"""Per-project review marks. Permanent deletion requires verified marks or journaled trash."""
import json
import hashlib
from pathlib import Path

from .. import projects, storage, index
from ..web import review
from . import plans, winfiles


def entry(row):
    return dict(version=row["version"],sha256=row["sha256"],path=row["path"],
                signature=plans.signature(row))


def pending(db,row):
    decision = db.execute("SELECT state FROM decisions WHERE version=?",(row["version"],)).fetchone()
    return row["status"] in ("pending","confirmed") and (not decision or decision[0]=="pending")


def queue(folder):
    path=storage.internal_file(folder,"lpo-rejections.json")
    return json.loads(path.read_text(encoding="utf8")) if path.exists() else {"marks":{}}


def marked_ids(db):
    file=db.execute("PRAGMA database_list").fetchone()[2]
    return {int(k) for k in queue(Path(file).parent)["marks"]} if file else set()


def check_keepers(db,folder,ids):
    state=queue(folder)
    links=state.get("keepers",{})
    checked=set()
    for v in ids:
        keeper=links.get(str(v))
        if not keeper or keeper["version"] in checked:
            continue
        k=keeper["version"]
        row=review.item(db,k)
        if k in ids or str(k) in state["marks"] or entry(row)!=keeper:
            raise ValueError("保留图已变化或也在待删除组，请重新核对")
        with winfiles.locked(Path(row["path"]),keeper["signature"],keeper["sha256"]):
            pass
        checked.add(k)


def marks(db,folder,data):
    path = storage.internal_file(folder,"lpo-rejections.json")
    state=queue(folder)
    records=state["marks"]
    action = data.get("action","list")
    if action == "count":
        # Only inspect the current page for badges, even for a large queue.
        page=data.get("page",[])
        if not isinstance(page,list) or len(page)>100:
            raise ValueError("无效的图库页面")
        marked=[v for v in page if type(v) is int and str(v) in records]
        return dict(count=len(records)+staged(db,count=True),marked=marked)
    if action == "batch":
        if data.get("revision") != db.execute("SELECT revision FROM review_settings").fetchone()[0]:
            raise ValueError("图库有更新，请刷新后重新选择")
        if data.get("all"):
            from ..web.queries import library
            ids = library(db,dict(data["filter"],board=True,reviewQueue=True))["ids"]
        else:
            ids = data.get("ids")
            if not isinstance(ids,list) or not 1<=len(ids)<=100 or not all(type(v) is int for v in ids):
                raise ValueError("请先勾选图片")
        batch = {}
        for v in ids:
            row = review.item(db,v)
            if row["status"] in ("pending","confirmed"):
                batch[str(v)] = entry(row)
        digest = hashlib.sha256(json.dumps(batch,sort_keys=True).encode()).hexdigest()
        if data.get("preview"):
            return dict(count=len(batch),digest=digest)
        if not batch or digest!=data.get("digest"):
            raise ValueError("范围有变化，请重新核对")
        records.update(batch)
    elif action == "mark":
        row = review.item(db,data["version"])
        if not pending(db,row) or row["sha256"] != data.get("sha256"):
            raise ValueError("图片状态已变化，请刷新后再标记")
        records[str(row["version"])] = entry(row)
    elif action == "remove":
        for item in data["items"]:
            key = str(item["version"])
            if records.get(key,{}).get("sha256") == item["sha256"]:
                del records[key]
    elif action != "list":
        raise ValueError("未知标记操作")
    if action != "list":
        links={k:v for k,v in state.get("keepers",{}).items() if k in records}
        if any(str(v["version"]) in records for v in links.values()):
            raise ValueError("保留图仍有关联待删除副本，请先处理副本")
        projects.write_state(path,dict(marks=records,keepers=links))
        return dict(ok=True)
    rows = []
    for record in records.values():
        try:
            row = review.item(db,record["version"])
            valid = row["status"] in ("pending","confirmed") and entry(row)==record
        except ValueError:
            valid = False
        rows.append(dict(record,valid=valid))
    return dict(rows=rows)


def staged(db,*,count=False):
    source=""" FROM operations o JOIN files f
              ON f.version=o.version AND f.image=o.image AND f.path=o.dst AND f.sha256=o.digest
              WHERE o.kind='trash' AND o.state='done' AND f.state='online'
              """
    if count:
        return db.execute("SELECT count(*)"+source).fetchone()[0]
    return [dict(id=r["id"],version=r["version"],path=r["dst"],sha256=r["digest"])
            for r in db.execute("SELECT o.*"+source+" ORDER BY o.rowid DESC")]


def purge_items(db,folder,ids):
    if not isinstance(ids,list) or not 1<=len(ids)<=100 or not all(isinstance(i,str) for i in ids) or len(set(ids))!=len(ids):
        raise ValueError("每次请选择 1 至 100 张已暂存图片")
    _, target = plans.destination(db,folder)
    items = []
    for uid in ids:
        op = db.execute("SELECT * FROM operations WHERE id=? AND kind='trash' AND state='done'",(uid,)).fetchone()
        if not op:
            raise ValueError("暂存记录已变化，请刷新")
        row = review.item(db,op["version"],allow_trash=True)
        path = winfiles.safe(op["dst"])
        sig = json.loads(op["dst_sig"])
        if (path.parent != target/"待删除" or row["status"]!="trash" or row["path"]!=str(path)
                or row["sha256"]!=op["digest"] or plans.signature(row)!=sig or row["image"]!=op["image"]):
            raise ValueError("暂存图片位置或身份已变化，请重新核对")
        with winfiles.locked(path,sig,op["digest"]):
            pass
        items.append(dict(id=uid,src=str(path),dst=str(path),version=op["version"],
                          digest=op["digest"],src_sig=sig))
    return items


def delete_file(db,op,item):
    from . import executor
    row=db.execute("SELECT * FROM files WHERE version=? AND state='online'",(item["version"],)).fetchone()
    if not row or row["path"]!=item["src"] or row["sha256"]!=item["digest"] or plans.signature(row)!=item["src_sig"]:
        raise ValueError("索引已变化，已停止删除")
    with winfiles.locked(item["src"],item["src_sig"],item["digest"],remove=True) as stream:
        with db:
            db.execute("INSERT INTO operation_events(op,state) VALUES(?, 'purging')",(op,))
        winfiles.dispose(stream)
    with db:
        index.retire(db,row["last_task"],row,"missing")
        executor.event(db,op,"purged")
        db.execute("UPDATE review_settings SET revision=revision+1")


def purge(db,folder,items):
    from . import snapshots
    snapshots.save(db,folder,"永久删除暂存图片前")
    errors = []
    for item in items:
        try:
            delete_file(db,item["id"],item)
        except (OSError,ValueError) as exc:
            errors.append(f"{item['src']} · {exc}")
            break
    return dict(message="已停止，请核对文件和记录" if errors else f"已永久删除 {len(items)} 张",errors=errors)
