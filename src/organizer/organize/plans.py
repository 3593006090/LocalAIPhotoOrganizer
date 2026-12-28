"""Bind source files to server-side records and validate all destination rules."""
import json
import os
import secrets
import shutil
import time
from pathlib import Path

from .. import scan,projects
from ..web import review
from . import snapshots,tag_routes
from .winfiles import safe,locked


def free_name(path,reserved):
    n=1
    candidate=path
    while scan.key(candidate) in reserved or os.path.lexists(candidate):
        n+=1
        candidate=path.with_name(f"{path.stem}_{n}{path.suffix}")
    reserved.add(scan.key(candidate))
    return safe(candidate)


def signature(row):
    return [row[k] for k in ("identity","size","mtime_ns","ctime_ns")]


def matches_operation(file,op):
    # Journal entries survive a database restore, integer IDs can be reused.
    if not file or (file["image"],file["sha256"])!=(op["image"],op["digest"]):
        return False
    for field in ("src_sig","dst_sig"):
        if op[field]:
            sig=json.loads(op[field])
            if (file["identity"],file["ctime_ns"])==(sig[0],sig[3]):
                return True
    return False


def source(db,version):
    row=review.item(db,version)
    if row["status"]!="confirmed" or row["category"] not in review.CATEGORIES:
        raise ValueError(f"{row['name']} 尚未人工确认或已忽略")
    return row


def destination(db,folder):
    config=json.loads(db.execute("SELECT config FROM review_settings").fetchone()[0] or "{}")
    if not config.get("target"):
        raise ValueError("请先在目录设置中指定整理目标并扫描")
    target=safe(config["target"])
    if not target.is_dir() or scan.within(folder,[target]) or scan.within(target,[folder]):
        raise ValueError("请选择独立且存在的目标目录")
    for root in config["roots"]:
        if scan.within(safe(root),[target]):
            raise ValueError("目标目录不能包含图片目录")
    return config,target


def forward(db,folder,data,action):
    from ..schemes import directory
    deleting=action=="delete_marked"
    trash=deleting or action=="trash"
    config,target=destination(db,folder)
    if "routing" in data:
        raise ValueError("旧版规则不能授权整理，请在工作台确认唯一目标")
    if data.get("retry") and not trash:
        op=db.execute("SELECT * FROM operations WHERE id=? AND state='error' AND kind=?",(data["retry"],action)).fetchone()
        if not op or not matches_operation(review.item(db,op["version"]),op):
            raise ValueError("原记录已失效，请核对")
        ids=[op["version"]]
    elif "filter" in data and not trash:
        from ..web import queries
        if "ids" in data or not isinstance(data["filter"],dict):
            raise ValueError("请重新选择整理范围")
        ids=queries.library(db,dict(data["filter"],reviewQueue=True))["ids"]
        if len(ids)!=data.get("total"):
            raise ValueError("筛选结果已变化，请刷新图库")
    else:
        ids=data.get("ids")
        if not isinstance(ids,list) or not 1<=len(ids)<=100 or any(type(i)!=int for i in ids) or len(set(ids))!=len(ids):
            raise ValueError("请选择本页 1 至 100 张图片")
    mode="once" if action=="move" and data.get("once") is True else "twice" if action=="move" else action
    items,skipped,reserved=[],{},set()
    from . import rejections
    marked=rejections.marked_ids(db)
    if trash:
        rejections.check_keepers(db,folder,set(ids))
    usage=0
    for version in ids:
        row=review.item(db,version)
        src=safe(row["path"])
        reason=None
        if row["status"] not in ("pending","confirmed"):
            reason="已忽略或排除"
        elif not scan.within(src,list(map(Path,config["roots"]))) or scan.within(src,[target,folder,*map(Path,config["exclude"])]):
            reason="已整理或不在来源中"
        elif any(matches_operation(row,op) for op in db.execute("""SELECT * FROM operations
                 WHERE version=? AND state IN ('ready','registered','writing')""",(version,))):
            reason="已有未结束的操作"
        if not trash:
            if version in marked:
                reason="已加入待删除组"
            rule=tag_routes.archive_route(db,version)
            if not rule:
                reason=reason or "未确认有效归档目标"
        if reason:
            if trash:
                raise ValueError(reason)
            skipped.setdefault(reason,[]).append(str(src))
            continue
        with locked(src,signature(row),row["sha256"]):
            pass
        if deleting:
            items.append(dict(image=row["image"],version=version,src=str(src),dst=str(src),
                              src_sig=signature(row),digest=row["sha256"]))
            usage+=row["size"]
            continue
        relative="待删除" if trash else directory(rule["name"],rule["path"])
        dest=safe(target/relative)
        if dest==target or not dest.is_relative_to(target):
            raise ValueError("目标超出结果根目录")
        anchor=dest
        while not anchor.exists() and anchor!=target:
            anchor=anchor.parent
        if not anchor.is_dir():
            raise ValueError("目录不可用或已被文件占用")
        dst=free_name(dest/src.name,reserved)
        item=dict(image=row["image"],version=version,src=str(src),dst=str(dst),
                  src_sig=signature(row),digest=row["sha256"],renamed=dst.name!=src.name)
        if not trash:
            item["route"]=dict(rule,base=str(anchor),identity=scan.identity(anchor.stat()),
                               root=str(target),mode=mode)
        items.append(item)
        usage+=row["size"]
    if not items:
        raise ValueError("没有可整理的图片。"+"、".join(skipped))
    if deleting:
        return dict(items=items,size=usage)
    if usage>shutil.disk_usage(target).free:
        raise ValueError("目标磁盘空间不足")
    if any(parent in reserved for item in items for parent in map(scan.key,Path(item["dst"]).parents)):
        raise ValueError("计划中的文件和目录同名，请调整标签目录")
    return dict(items=items,target=str(target),identity=scan.identity(target.stat()),size=usage,
                mode=mode,skipped=skipped,total=len(ids))


def reverse(db,action,op_id,metadata=None):
    row=db.execute("SELECT * FROM operations WHERE id=?",(op_id,)).fetchone()
    if not row or row["kind"] not in ("move","copy","undo_move","trash") or row["state"] not in ("ready","done","registered"):
        raise ValueError("该操作不可撤销或已失效")
    if row["kind"]=="undo_move" and action not in ("recheck","finish"):
        raise ValueError("请核对已中断的撤销操作")
    if action=="finish" and (row["state"]!="ready" or row["kind"]=="copy"):
        raise ValueError("当前不能移除源文件")
    src,dst=safe(row["src"]),safe(row["dst"])
    original=json.loads(row["src_sig"])
    saved=json.loads(row["dst_sig"])
    with locked(dst,saved,row["digest"]):
        pass
    item=dict(version=row["version"],image=row["image"],src=str(dst),dst=str(src),
              digest=row["digest"],src_sig=saved,dst_sig=original,parent=op_id)
    if row["state"]=="registered":
        if action!="recheck":
            raise ValueError("上次移动中断，需先重新核对")
        current=db.execute("SELECT * FROM files WHERE image=? AND version=?",(row["image"],row["version"])).fetchone()
        if not matches_operation(current,row):
            raise ValueError("当前索引与移动记录不一致")
        if os.path.lexists(src):
            with locked(src,original,row["digest"]):
                pass
            item["resolution"]="ready"
        else:
            if not src.parent.is_dir():
                raise ValueError("来源目录不可用，不能判定原文件是否存在")
            item["resolution"]="done"
        if row["kind"]=="undo_move":
            item["undo_of"]=row["parent"]
        return "recheck",item
    if action=="recheck":
        raise ValueError("无需重新核对")
    if row["kind"] in ("move","trash") and row["state"]=="done":
        if os.path.lexists(src) or not src.parent.is_dir():
            raise ValueError("原路径已占用或原目录不可用，停止恢复")
        current=review.item(db,row["version"],allow_trash=row["kind"]=="trash")
        if current["path"]!=str(dst) or signature(current)!=saved:
            raise ValueError("当前索引与移动记录不一致")
        return "undo_move",item
    with locked(src,original,row["digest"]):
        pass
    if action=="finish":
        undo=row["kind"]=="undo_move"
        trash=row["kind"]=="trash"
        archive=row["batch"].startswith("archive-")
        tagged=row["batch"].startswith("tags-")
        current=review.item(db,row["version"],allow_trash=undo) if undo or trash or tagged or archive else source(db,row["version"])
        if current["path"]!=str(src) or signature(current)!=original:
            raise ValueError("源文件索引发生变化")
        if trash and (dst.parent.name!="待删除" or current["status"] not in ("pending","confirmed")):
            raise ValueError("待删除图片状态变化，请撤回副本后重新选择")
        if archive:
            if metadata is None:
                metadata=tag_routes.metadata(db,row["batch"])
            item["route"]=metadata.get(op_id)
            tag_routes.validate(db,current,item["route"],dst)
        elif tagged:
            if metadata is None:
                metadata=tag_routes.metadata(db,row["batch"])
            tag_routes.verify(db,current,metadata.get(op_id),dst)
        elif not undo and not trash and dst.parent.name!=f"{current['category']}_{review.CATEGORIES[current['category']]}":
            raise ValueError("分类已更改，不能继续移动")
        item.update(src=str(src),dst=str(dst),src_sig=original,dst_sig=saved)
        if undo:
            item["undo_of"]=row["parent"]
        return "finish",item
    if db.execute("SELECT 1 FROM files WHERE key=? AND state!='missing'",(scan.key(dst),)).fetchone():
        raise ValueError("副本已被单独纳入图库，暂停自动移除")
    return "undo_copy",item


def build(db,folder,data,protected=None):
    if db.execute("SELECT 1 FROM tasks WHERE state IN ('running','paused','enumerating')").fetchone():
        raise ValueError("请先结束未完成的扫描")
    action=data["action"]
    plan=dict(action=action,revision=db.execute("SELECT revision FROM review_settings").fetchone()[0])
    if action in ("copy","move","trash","delete_marked"):
        if protected:
            config=json.loads(db.execute("SELECT config FROM review_settings").fetchone()[0] or "{}")
            projects.validate_scope(folder, config, protected(exclude=folder))
        if data.get("revision",plan["revision"])!=plan["revision"]:
            raise ValueError("图库已变化，请刷新后重新选择")
        if action=="delete_marked" or (action=="trash" and data.get("fromRejects")):
            from . import rejections
            valid={r["version"] for r in rejections.marks(db,folder,{})["rows"] if r["valid"]}
            if not isinstance(data.get("ids"),list) or any(type(v)!=int or v not in valid for v in data["ids"]):
                raise ValueError("待删除标记已变化，请重新选择")
        plan.update(forward(db,folder,data,action))
    elif action in ("finish","undo") and "batch" in data:
        batch=data["batch"]
        if not isinstance(batch,str) or not batch:
            raise ValueError("无效的整理批次")
        rows=db.execute("""SELECT id,state,kind FROM operations WHERE batch=?
            AND kind IN ('copy','move') AND state IN ('ready','done') ORDER BY rowid""",(batch,))
        metadata=tag_routes.metadata(db,batch) if batch.startswith(("tags-","archive-")) else {}
        items=[]
        for op,state,kind in rows:
            if action=="finish" and (kind!="move" or state!="ready"):
                continue
            step,item=reverse(db,action,op,metadata)
            items.append(dict(item,step=step))
        if not items:
            raise ValueError("本批没有可执行的操作，请刷新记录")
        plan.update(items=items,batch=batch,action="undo_batch" if action=="undo" else "finish")
    elif action in ("finish","undo","recheck"):
        plan["action"],item=reverse(db,action,data["id"])
        plan["items"]=[item]
    elif action=="purge":
        from . import rejections
        plan["items"]=rejections.purge_items(db,folder,data.get("operations"))
    elif action=="delete_backups":
        info=projects.project_info(db)
        plan.update(backups=snapshots.deletion_plan(folder,data.get("names"),data.get("all",False),info and info["id"]))
    elif action=="restore":
        info=projects.project_info(db)
        plan.update(backup=snapshots.check(folder,data["name"],info and info["id"]),current=snapshots.stats(db))
    elif action=="backup":
        plan.update(current=snapshots.stats(db))
    else:
        raise ValueError("未知操作")
    if action=="finish":
        from . import rejections
        if rejections.marked_ids(db).intersection(i["version"] for i in plan["items"] if i.get("route")):
            raise ValueError("移动批次包含待删除图片，请先撤回副本或解除标记")
    if protected:
        for item in plan.get("items", []):
            projects.validate_scope(folder, {"roots":[item["src"], item["dst"]]}, protected(exclude=folder))
    return plan


class Authorizations:
    def __init__(self):
        self.pending={}

    def preview(self,db,folder,data,protected=None):
        plan=build(db,folder,data,protected)
        token=secrets.token_urlsafe(32)
        self.pending={token:(time.monotonic(),data,plan)}
        return dict(token=token,plan=plan)

    def consume(self,db,folder,token,protected=None):
        value=self.pending.pop(token,None)
        if not value or time.monotonic()-value[0]>300:
            raise ValueError("预览已失效，请重新预览")
        _,data,plan=value
        if build(db,folder,data,protected)!=plan:
            raise ValueError("目录、文件或审核记录发生变化，请重新预览")
        return plan
