"""Character proposals and explicit, versioned human decisions."""
from collections import defaultdict
import json
from uuid import uuid4

import numpy as np

from ..ai import frames,rules
from ..ai.models import ENCODER
from ..search.vectors import unit
from ..web import review
from . import cluster


def eligible(db):
    return db.execute("""SELECT l.version,l.name,l.sha256,f.vector FROM library l
        JOIN furry_versions fv ON l.version=fv.version
        LEFT JOIN features f ON f.version=l.version AND f.encoder=?
        WHERE l.status IN ('pending','confirmed') ORDER BY l.version""",(ENCODER,))


def usable_features(db,*,keep_vectors=False):
    # A single encoder has one output size. A damaged row must not break
    # clustering or allow selecting an image that the panel cannot display.
    by_size=defaultdict(dict)
    total=0
    for row in eligible(db):
        total+=1
        blob=row["vector"]
        if not isinstance(blob,bytes):
            continue
        try:
            vector=unit(np.frombuffer(blob,dtype="<f4"))
        except ValueError:
            continue
        by_size[len(vector)][row["version"]]=(row["name"],row["sha256"],vector) if keep_vectors else None
    return total,max(by_size.values(),key=len,default={})


def memberships(db):
    result={}
    for row in db.execute("SELECT * FROM oc_groups ORDER BY confirmed DESC,id"):
        result[row["id"]]=dict(row,ids=[],references=[])
    for member in db.execute("SELECT * FROM oc_members ORDER BY version"):
        obj=result[member["group_id"]]
        obj["ids"].append(member["version"])
        if member["reference"]:
            obj["references"].append(member["version"])
    return result


def panel(db,mode):
    if mode not in cluster.THRESHOLDS:
        raise ValueError("请选择有效的聚类范围")
    total,features=usable_features(db,keep_vectors=True)
    names,hashes,vectors={},{},{}
    for v,(name,digest,vector) in features.items():
        names[v],hashes[v],vectors[v]=name,digest,vector
    excluded={r[0] for r in db.execute("SELECT version FROM oc_exclusions")}
    groups=memberships(db)
    assigned=set()
    reference={}
    for gid,group in groups.items():
        visible=[v for v in group["ids"] if v in vectors]
        group["hidden"]=len(group["ids"])-len(visible)
        group["ids"]=visible
        assigned.update(visible)
        group["representative"]=cluster.representative(visible,vectors) if visible else None
        group["references"]=[v for v in group["references"] if v in visible]
        if group["confirmed"]:
            reference[gid]=group["references"]
    free=set(vectors)-assigned-excluded
    copies={}
    for v in sorted(free):
        copies.setdefault(hashes[v],[]).append(v)
    unique=[items[0] for items in copies.values()]
    proposals,matches=cluster.discover(vectors,unique,reference,mode)
    suggestions={v:match for i,match in matches.items() for v in copies[hashes[i]]}
    candidates=[]
    for ids in proposals:
        members=[v for i in ids for v in copies[hashes[i]]]
        free.difference_update(members)
        rep=cluster.representative(ids,vectors)
        candidates.append(dict(ids=members,representative=rep,distinct=len(ids)))
    return dict(revision=db.execute("SELECT revision FROM review_settings").fetchone()[0],
                total=total,unavailable=total-len(names),names=names,groups=list(groups.values()),
                candidates=candidates,suggestions=suggestions,loose=sorted(free),
                excluded=sorted(excluded.intersection(vectors)))


def validate_name(db,name,gid=None):
    if not isinstance(name,str) or not 1<=len(name.strip())<=40:
        raise ValueError("角色名应为 1～40 个字")
    name=name.strip()
    if name.casefold()=="furry" or name in rules.BUILTIN_TAGS:
        raise ValueError("请勿使用系统标签作为角色名")
    if db.execute("SELECT 1 FROM oc_groups WHERE name=? AND id IS NOT ?",(name,gid)).fetchone():
        raise ValueError("已有同名分组")
    if db.execute("""SELECT 1 FROM names WHERE name=? COLLATE NOCASE AND id NOT IN
        (SELECT tag FROM oc_groups WHERE id=? AND tag IS NOT NULL)""",(name,gid)).fetchone():
        raise ValueError("已有同名标签，请换一个角色名")
    return name


def tag_group(db,gid,name):
    tag=db.execute("INSERT INTO tags(name) VALUES(?)",("oc-"+uuid4().hex,)).lastrowid
    db.execute("INSERT INTO tag_names VALUES(?,?)",(tag,name))
    db.execute("UPDATE oc_groups SET confirmed=1,tag=? WHERE id=?",(tag,gid))


def retire(db,group):
    db.execute("DELETE FROM oc_groups WHERE id=?",(group["id"],))
    if group["tag"]:
        db.execute("DELETE FROM tag_names WHERE tag=?",(group["tag"],))
        db.execute("INSERT INTO tag_routes VALUES(?,NULL)",(group["tag"],))


def update(db,folder,data):
    action=data.get("action")
    ids=data.get("ids",[])
    if not isinstance(ids,list) or any(type(v)!=int for v in ids) or len(ids)!=len(set(ids)):
        raise ValueError("无效图片列表")
    if db.execute("SELECT revision FROM review_settings").fetchone()[0]!=data.get("revision"):
        raise ValueError("分组或图片已变化，请重新打开角色分组")
    before=memberships(db)
    gid=data.get("group")
    current=before.get(gid)
    target=before.get(data.get("target"))
    _,valid=usable_features(db)
    denied={r[0] for r in db.execute("SELECT version FROM oc_exclusions")}
    if action not in ("create","exclude","restore") and not current:
        raise ValueError("分组不存在")
    if action in ("create","add","split","exclude","restore","remove","references") and not ids:
        raise ValueError("请勾选图片")
    if action in ("split","remove","references") and not set(ids)<=set(current["ids"]):
        raise ValueError("所选图片不在该组")
    if action=="merge" and (not target or gid==target["id"]):
        raise ValueError("请选择不同的目标组")
    if action in ("merge","confirm"):
        ids=current["ids"]
        if not ids:
            raise ValueError("空分组不能确认或合并")
    if not set(ids)<=valid.keys() or (action!="restore" and set(ids)&denied):
        raise ValueError("只能使用当前可见且已分析的 Furry 图片")
    for v in ids:
        frames.snapshot(review.item(db,v))
    review.backup(db,folder)
    with db:
        if action in ("create","split"):
            name=validate_name(db,data.get("name"))
            gid=db.execute("INSERT INTO oc_groups(name) VALUES(?)",(name,)).lastrowid
            db.executemany("INSERT INTO oc_members(group_id,version) VALUES(?,?)",[(gid,v) for v in ids])
            if action=="split":
                if len(ids)>=len(current["ids"]):
                    raise ValueError("拆分后原组至少保留一张图片")
                db.executemany("DELETE FROM oc_members WHERE group_id=? AND version=?",
                               [(current["id"],v) for v in ids])
            if data.get("confirm") is True:
                tag_group(db,gid,name)
                db.execute("UPDATE oc_members SET reference=1 WHERE group_id=?",(gid,))
        elif action=="confirm":
            if current["confirmed"]:
                raise ValueError("该组已确认")
            tag_group(db,gid,validate_name(db,current["name"],gid))
            db.execute("UPDATE oc_members SET reference=1 WHERE group_id=?",(gid,))
        elif action=="rename":
            name=validate_name(db,data.get("name"),gid)
            db.execute("UPDATE oc_groups SET name=? WHERE id=?",(name,gid))
            if current["tag"]:
                db.execute("UPDATE tag_names SET name=? WHERE tag=?",(name,current["tag"]))
        elif action=="add":
            db.executemany("INSERT OR IGNORE INTO oc_members(group_id,version) VALUES(?,?)",[(gid,v) for v in ids])
        elif action=="merge":
            if current["confirmed"] and not target["confirmed"]:
                raise ValueError("已确认的组只能合并到另一个已确认的组")
            for v in ids:
                db.execute("""INSERT INTO oc_members(group_id,version,reference) VALUES(?,?,?)
                    ON CONFLICT(group_id,version) DO UPDATE SET reference=max(reference,excluded.reference)""",
                    (target["id"],v,int(v in current["references"])))
            retire(db,current)
        elif action=="references":
            if not current["confirmed"]:
                raise ValueError("请先确认分组")
            db.execute("UPDATE oc_members SET reference=0 WHERE group_id=?",(gid,))
            db.executemany("UPDATE oc_members SET reference=1 WHERE group_id=? AND version=?",[(gid,v) for v in ids])
        elif action=="remove":
            db.executemany("DELETE FROM oc_members WHERE group_id=? AND version=?",[(gid,v) for v in ids])
        elif action=="exclude":
            if any(set(ids)&set(g["ids"]) for g in before.values()):
                raise ValueError("请先将这些图片从已有分组移出")
            db.executemany("INSERT INTO oc_exclusions VALUES(?)",[(v,) for v in ids])
        elif action=="restore":
            db.executemany("DELETE FROM oc_exclusions WHERE version=?",[(v,) for v in ids])
        elif action=="dissolve":
            retire(db,current)
        else:
            raise ValueError("未知操作")
        db.execute("INSERT INTO oc_history(action,before_json,after_json,encoder) VALUES(?,?,?,?)",
                   (action,json.dumps(before),json.dumps(dict(groups=memberships(db),ids=ids),ensure_ascii=False),ENCODER))
        db.execute("UPDATE review_settings SET revision=revision+1")
    return {"ok":True}
