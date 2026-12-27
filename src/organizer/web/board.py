"""Review commands use one scope, revision and transaction for tags and destination."""
import hashlib
import json
from collections import Counter
from uuid import uuid4

from .. import schemes
from ..ai import frames
from . import review


def info(db, version):
    r = db.execute("""SELECT d.*,s.evidence,s.recommended,a.config,a.task
        FROM decisions d LEFT JOIN suggestions s USING(run,version)
        LEFT JOIN ai_runs a ON a.id=d.run WHERE d.version=?""", (version,)).fetchone()
    scheme = json.loads(r["config"]).get("scheme") if r and r["config"] else None
    evidence = json.loads(r["evidence"]) if r and r["evidence"] else dict(matches=[],extras=[])
    labels = (scheme["labels"] if scheme else []) + (json.loads(r["additions"]) if r else [])
    veto = {n for n, in db.execute("""SELECT name FROM names JOIN manual_tags ON id=tag
                                    WHERE version=? AND present=0""", (version,))}
    selected = [n for n in evidence["matches"] if n not in veto]
    if r and (r["state"]=="confirmed" or r["additions"]!="[]"):
        selected = json.loads(r["selected"])
    target = schemes.recommend(labels, selected)
    if r and r["target"]:
        target = next((x for x in labels if x.get("id")==r["target"]),None)
    return dict(labels=labels, evidence=evidence, selected=selected, scheme=scheme,
                state=r["state"] if r else "pending", target=target and target["name"],
                destination=r and r["destination"], recommended=r and r["recommended"],
                run=r and r["run"], task=r and r["task"], stamp=r and r["stamp"])


def scope(db, data, folder_path=None):
    from .queries import library
    filters = data.get("filter",{})
    if data.get("allFiltered") is True:
        ids = library(db,dict(filters,board=True,reviewQueue=True))["ids"]
    elif data.get("group"):
        if not filters.get("folder") or not filters["folder"].startswith("dir/"):
            raise ValueError("请先选定一个建议目录")
        ids = library(db,dict(filters,board=True,reviewQueue=True))["ids"]
    else:
        ids = data.get("ids",[])
        if not 1<=len(ids)<=100 or len(set(ids))!=len(ids):
            raise ValueError("请重新勾选图片")
    drafts = {x["version"]: x for x in data.get("entries",[])}
    items, skipped, paths = [], Counter(), Counter()
    marked=set()
    if folder_path:
        from ..organize import rejections
        marked={r["version"] for r in rejections.marks(db,folder_path,{})["rows"] if r["valid"]}
    for v in ids:
        if v in marked:
            skipped["已标记待删除"]+=1
            continue
        row = review.item(db,v)
        b = info(db,v)
        if b["state"]!="pending" or row["status"] not in ("pending","confirmed"):
            skipped["已确认、已跳过、隐藏或失败"]+=1
            continue
        entry = dict(drafts.get(v,dict(version=v,selected=b["selected"],target=b["target"],
                                       sha256=row["sha256"], stamp=b["stamp"])))
        if entry.get("stamp")!=b["stamp"] or entry.get("sha256")!=row["sha256"]:
            raise ValueError("存在未保存的冲突项，请重新核对")
        if data.get("target"):
            entry["target"]=data["target"]
        labels = b["labels"]+entry.get("add",[])
        folder = next((x["path"] for x in labels if x["name"]==entry["target"]
                       and x["name"] in entry["selected"]),None)
        if not folder:
            skipped["目标无效或未勾选"]+=1
            continue
        items.append(entry)
        paths[folder]+=1
    summary = dict(total=len(ids),count=len(items),pages=(len(ids)-1)//filters.get("pageSize",20)+1,
                   paths=dict(paths), skipped=dict(skipped))
    summary["digest"]=hashlib.sha256(schemes.dump([filters,ids,items,summary]).encode()).hexdigest()
    return summary,items


def prepare(db, entry):
    v = entry["version"]
    obj = review.item(db,v)
    b = info(db,v)
    action = entry.get("action","accept")
    if obj["status"] not in ("confirmed","pending") or obj["sha256"]!=entry["sha256"] or b["stamp"]!=entry.get("stamp"):
        raise ValueError("图片或决定已变化，请刷新")
    if action=="reopen":
        if b["state"] not in ("skipped","confirmed","pending"):
            raise ValueError("识别失败请先重试")
        return obj,b,[],{}
    if b["state"]!="pending":
        raise ValueError("请先重审、重新打开或重试失败图片")
    if action=="skip":
        return obj,b,[],{}
    if action not in ("accept","deny"):
        raise ValueError("无效判定")
    selected = set(entry.get("selected",[]))
    evidence = b["evidence"]
    suggestions = set(evidence["matches"])
    extras = set(evidence["extras"])
    if action=="deny":
        if not selected or selected-(suggestions|extras):
            raise ValueError("只能否认已选择的 AI 建议")
        return obj,b,[],{n:False for n in selected}
    tags = {x["name"]:x for x in b["labels"]}
    additions = []
    for value in entry.get("add",[]):
        name = review.tag_name(value["name"])
        if name in tags or name not in selected or name in extras:
            raise ValueError("附加标签重复或未勾选，额外建议仅用于搜索")
        item = dict(name=name,path=schemes.directory(name,value.get("path")),save=value.get("save") is True)
        additions.append(item)
        tags[name]=item
    target=tags.get(entry.get("target"))
    if not target or not target["path"] or target["name"] not in selected or selected-tags.keys()-extras:
        raise ValueError("请补选归档标签并确认唯一目标")
    if obj["format"] in ("HEIC","HEIF"):
        frames.read(obj)
    else:
        frames.verify(obj)
    # Extra suggestions are opt-in. Existing unrelated manual decisions stay untouched.
    votes = {n:n in selected for n in suggestions|selected}
    return obj,b,additions,votes


def save(db,folder,data,continuing=False):
    revision = db.execute("SELECT revision FROM review_settings").fetchone()[0]
    if revision!=data["revision"]:
        raise ValueError("图库已更新，请刷新并重新核对范围")
    if data.get("preview") or data.get("digest"):
        summary,entries=scope(db,data,folder)
        if data.get("preview"):
            return summary
        if data["digest"]!=summary["digest"]:
            raise ValueError("范围、标签或目标已变化，请重新核对")
    else:
        entries=data["entries"]
        if len(entries)>100:
            raise ValueError("每次保存最多 100 张")
    if not entries or len({e["version"] for e in entries})!=len(entries):
        raise ValueError("无可确认项或图片重复")
    prepared = [prepare(db,e) for e in entries]
    if not continuing:
        review.backup(db,folder)
    batch = uuid4().hex
    updates = {}
    with db:
        db.execute("UPDATE review_settings SET revision=revision+1")
        for e,(obj,b,additions,votes) in zip(entries,prepared):
            version=obj["version"]
            frames.check(obj)
            action=e.get("action","accept")
            before=dict(review.snapshot(db,version),board=b)
            ids={}
            for name,value in votes.items():
                tag,=review.resolve_tags(db,[name],batch)
                existing=next((x for x in b["labels"] if x["name"]==name),None)
                if existing and existing.get("id")!=tag:
                    raise ValueError("标签已重命名或合并，请重新识别后核对")
                ids[name]=tag
                db.execute("INSERT OR REPLACE INTO manual_tags VALUES(?,?,?)",(version,tag,value))
            old=db.execute("SELECT additions FROM decisions WHERE version=?",(version,)).fetchone()
            extra=json.loads(old[0]) if old else []
            for item in additions:
                item["id"]=ids[item["name"]]
                if item.pop("save"):
                    if not b["scheme"]:
                        raise ValueError("请先运行一套方案")
                    key=b["scheme"]["id"]
                    updated=updates.setdefault(key,schemes.load(db,key))
                    if not any(t["name"]==item["name"] for t in updated["labels"]):
                        updated["labels"].append(item)
                extra.append(item)
            tag=path=None
            state="skipped" if action=="skip" else "pending"
            selected=[n for n in b["selected"] if n not in votes]
            if action=="accept":
                selected=e["selected"]
                state="confirmed"
                tag=ids[e["target"]]
                path=next(t["path"] for t in b["labels"]+additions if t["name"]==e["target"])
            db.execute("""INSERT OR REPLACE INTO decisions
                (version,run,state,selected,destination,target,additions,stamp) VALUES(?,?,?,?,?,?,?,?)""",
                (version,b["run"],state,schemes.dump(selected),path,tag,schemes.dump(extra),uuid4().hex))
            after=dict(review.snapshot(db,version),board=info(db,version),judgments=list(votes.items()))
            review.record(db,version,batch,action,before,after)
        for key,updated in updates.items():
            settings=schemes.normalize(updated)
            db.execute("UPDATE schemes SET settings=?,revision=revision+1 WHERE id=?",(schemes.dump(settings),key))
    return dict(count=len(entries),revision=revision+1)
