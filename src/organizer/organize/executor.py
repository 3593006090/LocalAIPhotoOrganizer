"""Durably record intent before writing. Never automatically replay a removal."""
import json
import logging
from uuid import uuid4

from .. import scan
from . import plans,snapshots
from .winfiles import safe,locked,dispose,publish


def event(db,op,state,detail=None):
    db.execute("INSERT INTO operation_events(op,state,detail) VALUES(?,?,?)",(op,state,detail))
    db.execute("UPDATE operations SET state=?,error=?,updated=CURRENT_TIMESTAMP WHERE id=?",
               (state,detail,op))


def relocate(db,task,path,sig):
    changed=db.execute("""UPDATE files SET path=?,key=?,name=?,identity=?,size=?,mtime_ns=?,ctime_ns=?
        WHERE version=? AND image=? AND sha256=?""",
        (str(path),scan.key(path),path.name,*sig,task["version"],task["image"],task["digest"]))
    if changed.rowcount!=1:
        raise ValueError("图片索引已变化，请人工核对")
    db.execute("UPDATE review_settings SET revision=revision+1")


def transfer(db,op,item,src,dst,sig,undo_of=None):
    with locked(dst,sig,item["digest"]):
        with locked(src,item["src_sig"],item["digest"],remove=True) as original:
            with db:
                relocate(db,item,dst,sig)
                event(db,op,"registered")
            dispose(original)
    with db:
        event(db,op,"done")
        if undo_of:
            event(db,undo_of,"undone")


def execute_one(db,op,item,action,stage,plan):
    src,dst=safe(item["src"]),safe(item["dst"])
    parent=item.get("parent")
    if action=="recheck":
        resolution=item["resolution"]
        with locked(src,item["src_sig"],item["digest"]):
            with db:
                if resolution=="ready":
                    with locked(dst,item["dst_sig"],item["digest"]):
                        relocate(db,item,dst,item["dst_sig"])
                else:
                    if dst.exists() or not dst.parent.is_dir():
                        raise ValueError("路径状态变化，请重新核对")
                    relocate(db,item,src,item["src_sig"])
                    if item.get("undo_of"):
                        event(db,item["undo_of"],"undone")
                event(db,parent,resolution)
                event(db,op,"done")
        return
    if action=="undo_copy":
        with locked(dst,item["dst_sig"],item["digest"]):
            with locked(src,item["src_sig"],item["digest"],remove=True) as copy:
                dispose(copy)
        with db:
            event(db,parent,"undone")
            event(db,op,"done")
        return
    if action=="finish":
        transfer(db,parent,item,src,dst,item["dst_sig"],item.get("undo_of"))
        with db:
            event(db,op,"done")
        return
    if action in ("copy","move","trash"):
        target=safe(plan["target"])
        if scan.identity(target.stat())!=plan["identity"]:
            raise ValueError("目标目录发生变化")
        if "route" in item:
            route=item["route"]
            anchor=safe(route["base"])
            if scan.identity(anchor.stat())!=route["identity"] or not dst.is_relative_to(anchor):
                raise ValueError("标签目录发生变化")
            safe(dst.parent).mkdir(parents=True,exist_ok=True)
        else:
            for directory in plans.folders(target,action=="trash"):
                safe(directory).mkdir(exist_ok=True)
    with locked(src,item["src_sig"],item["digest"]) as original:
        sig=publish(original,stage,dst,item["digest"])
        with locked(dst,sig,item["digest"]):
            with db:
                db.execute("UPDATE operations SET dst_sig=? WHERE id=?",(json.dumps(sig),op))
                event(db,op,"done" if action=="copy" else "ready")
    if action in ("undo_move","trash"):
        transfer(db,op,item,src,dst,sig,parent)


def execute(db,folder,plan):
    action=plan["action"]
    if action=="restore":
        return snapshots.restore(db,folder,plan["backup"])
    backup=snapshots.save(db,folder,"手动备份" if action=="backup" else "文件操作前 · "+action)
    if action=="backup":
        return {"message":"备份已校验："+backup.name}
    batch=("tags-" if "routing" in plan else "")+uuid4().hex
    entries=[]
    with db:
        if "routing" in plan:
            db.execute("""UPDATE review_settings SET config=json_set(config,'$.organizeTags',json(?))""",
                       (json.dumps(plan["routing"]),))
        for item in plan["items"]:
            op=uuid4().hex
            stage=safe(item["dst"]).parent/(".organizer-"+op+".part")
            db.execute("""INSERT INTO operations(id,batch,kind,image,version,src,dst,digest,src_sig,dst_sig,
                       stage,state,parent,backup) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                       (op,batch,item.get("step",action),item["image"],item["version"],item["src"],item["dst"],
                        item["digest"],json.dumps(item["src_sig"]),
                        json.dumps(item["dst_sig"]) if "dst_sig" in item else None,
                        str(stage),"planned",item.get("parent"),backup.name))
            event(db,op,"planned",json.dumps(item["route"]) if "route" in item else None)
            entries.append((op,item,stage))
    failures=[]
    for op,item,stage in entries:
        with db:
            event(db,op,"writing")
        try:
            execute_one(db,op,item,item.get("step",action),stage,plan)
        except Exception as exc:
            logging.exception("整理操作 %s 已停止",op)
            failures.append(f"{item['src']}：{exc}")
            with db:
                state=db.execute("SELECT state FROM operations WHERE id=?",(op,)).fetchone()[0]
                event(db,op,state if state in ("ready","registered") else "error",str(exc))
    text=f"共 {len(entries)} 项，成功 {len(entries)-len(failures)} 项。"
    if action=="move":
        text+="已验证的目标副本已保留。请在记录中按批次或逐张确认完成移动。"
    return {"message":text,"errors":failures,"batch":batch}


def history(db,folder):
    return {"records":[dict(r) for r in db.execute("SELECT * FROM operations ORDER BY rowid DESC")],
            "backups":snapshots.listing(folder)}
