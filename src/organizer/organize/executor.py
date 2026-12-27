"""Durably record intent before writing. Never automatically replay a removal."""
import json
import logging
from uuid import uuid4

from .. import projects,scan
from . import plans,snapshots,tag_routes
from ..web import review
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
    if item.get("route"):
        tag_routes.validate(db,review.item(db,item["version"]),item["route"],dst)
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
            tag_routes.validate(db,review.item(db,item["version"]),route,dst)
            safe(dst.parent).mkdir(parents=True,exist_ok=True)
            route["folderIdentity"]=scan.identity(safe(dst.parent).stat())
        else:
            safe(target/"待删除").mkdir(exist_ok=True)
    with locked(src,item["src_sig"],item["digest"]) as original:
        sig=publish(original,stage,dst,item["digest"])
        with locked(dst,sig,item["digest"]):
            with db:
                db.execute("UPDATE operations SET dst_sig=? WHERE id=?",(json.dumps(sig),op))
                if "route" in item:
                    event(db,op,"verified",json.dumps(item["route"]))
                event(db,op,"done" if action=="copy" else "ready")
    if action in ("undo_move","trash") or (action=="move" and plan["mode"]=="once"):
        transfer(db,op,item,src,dst,sig,parent)


def execute(db,folder,plan):
    action=plan["action"]
    if action=="purge":
        from . import rejections
        return rejections.purge(db,folder,plan["items"])
    if action=="delete_backups":
        return snapshots.delete_backups(folder,plan["backups"])
    if action=="restore":
        return snapshots.restore(db,folder,plan["backup"])
    backup=snapshots.save(db,folder,"手动备份" if action=="backup" else "文件操作前 · "+action)
    if action=="backup":
        return {"message":"备份已校验："+backup.name}
    batch=("archive-" if action in ("move","copy") else "")+uuid4().hex
    entries=[]
    with db:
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
    removed=[]
    for op,item,stage in entries:
        with db:
            event(db,op,"writing")
        try:
            if action=="delete_marked":
                from . import rejections
                rejections.delete_file(db,op,item)
            else:
                execute_one(db,op,item,item.get("step",action),stage,plan)
            if action in ("trash","delete_marked"):
                removed.append(dict(version=item["version"],sha256=item["digest"]))
        except Exception as exc:
            logging.exception("整理操作 %s 已停止",op)
            failures.append(f"{item['src']}：{exc}")
            with db:
                state=db.execute("SELECT state FROM operations WHERE id=?",(op,)).fetchone()[0]
                event(db,op,state if state in ("ready","registered") else "error",str(exc))
    if removed:
        from . import rejections
        try:
            rejections.marks(db,folder,dict(action="remove",items=removed))
        except (OSError,ValueError):
            failures.append("文件操作已完成，待删除标记未能清理，请刷新后核对。")
    text=f"共 {len(entries)} 项，成功 {len(entries)-len(failures)} 项。"
    if action=="delete_marked":
        text=f"已永久删除 {len(removed)} 张，图库索引已更新。"
    if action=="move" and plan["mode"]=="once":
        text+="一次确认批次。请核对逐项结果，异常项请先对账。"
    elif action=="move":
        text+="已验证的目标副本已保留。请在记录中按批次或逐张确认完成移动。"
    return {"message":text,"errors":failures,"batch":batch}


def history(db,folder):
    return {"records":[dict(r) for r in db.execute("SELECT o.*,(SELECT json_extract(detail,'$.mode') FROM operation_events         WHERE op=o.id AND state='planned' AND json_valid(detail)) mode FROM operations o ORDER BY o.rowid DESC")],
            "backups":snapshots.listing(folder,(projects.project_info(db) or {}).get("id"))}
