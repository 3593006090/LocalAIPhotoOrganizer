import io
import json
from . import review
from ..ai import frames
from ..search import dates,vectors


def library(db,data):
    conditions=[]
    args=[]
    status=data.get("status","")
    if status=="hidden":
        conditions.append("status IN ('ignored','excluded')")
    elif status in ("pending","confirmed"):
        conditions.append("status=?")
        args.append(status)
    else:
        conditions.append("status IN ('pending','confirmed')")
    if data.get("category"):
        conditions.append("coalesce(category,'00')=?")
        args.append(data["category"])
    if data.get("q"):
        conditions.append("instr(lower(name),lower(?))>0")
        args.append(data["q"])
    if data.get("tag"):
        conditions.append("version IN (SELECT version FROM effective_tags WHERE tag=?)")
        args.append(int(data["tag"]))
    dates.conditions(db,data,conditions,args)
    where=" FROM library WHERE "+" AND ".join(conditions)
    total=db.execute("SELECT count(*)"+where,args).fetchone()[0]
    query=data.get("semantic","").strip()
    reference=int(data.get("similar") or 0)
    ranked=None
    if query or reference:
        ranked=vectors.rank(db,where,args,query,reference) if total else []
        total=len(ranked)
    page=min(max(int(data.get("page",0)),0),max(0,(total-1)//24))
    columns="SELECT version,name,category,status,capture_time,ctime_ns,mtime_ns"
    if ranked is None:
        items=[dict(r) for r in db.execute(columns+where+" ORDER BY version DESC LIMIT 24 OFFSET ?",
                                          (*args,page*24))]
    else:
        items=[]
        for version,score in ranked[page*24:page*24+24]:
            row=db.execute(columns+" FROM library WHERE version=?",(version,)).fetchone()
            items.append(dict(row,score=round(score,5)))
    for obj in items:
        obj["day"],obj["dateSource"]=dates.date_info(obj.pop("capture_time"),obj.pop("ctime_ns"),obj.pop("mtime_ns"))
    settings=db.execute("SELECT * FROM review_settings").fetchone()
    return dict(items=items,tags=review.catalog(db),total=total,page=page,
                config=json.loads(settings["config"] or "{}"),revision=settings["revision"],
                counts=dict(db.execute("""SELECT coalesce(category,'00'),count(*) FROM library
                    WHERE status IN ('pending','confirmed') GROUP BY category""")),
                statuses=dict(db.execute("SELECT status,count(*) FROM library GROUP BY status")))


def detail(db,version):
    obj=review.item(db,version)
    obj["tags"]=review.tags(db,version)
    obj["exif"]=dict(db.execute("SELECT * FROM exif WHERE version=?",(version,)).fetchone())
    obj["day"],obj["dateSource"]=dates.date_info(obj["capture_time"],obj["ctime_ns"],obj["mtime_ns"])
    obj["searchable"]=bool(db.execute("SELECT 1 FROM features WHERE version=? AND encoder=?",
                                      (version,vectors.ENCODER)).fetchone())
    obj["history"]=[dict(r) for r in db.execute("SELECT * FROM reviews WHERE version=? ORDER BY id DESC",(version,))]
    obj["predictions"]=[dict(r) for r in db.execute("""SELECT t.name,a.decision,a.confidence FROM image_tags a
        JOIN tags t ON a.tag=t.id WHERE a.version=? AND a.pipeline=?""",(version,obj["pipeline"]))]
    return obj


def thumb(db,version):
    row=review.item(db,version)
    if row["status"]=="excluded":
        raise ValueError("已排除，恢复后可预览")
    im=frames.read(row)[0]
    buf=io.BytesIO()
    im.save(buf,"JPEG",quality=87,exif=b"")
    return buf.getvalue()


def reports(db):
    return dict(tasks=[dict(r) for r in db.execute("""SELECT t.id,t.state,t.started,
                 (SELECT count(*) FROM work_items w WHERE w.task=t.id) total,
                 (SELECT count(*) FROM errors e WHERE e.task=t.id) errors
                 FROM tasks t ORDER BY t.id DESC LIMIT 50""")],
        runs=[dict(r) for r in db.execute("""SELECT a.id,a.task,a.state,a.started,
               (SELECT count(*) FROM ai_items i WHERE i.run=a.id) total,
               (SELECT count(*) FROM ai_items i WHERE i.run=a.id AND i.reason IS NOT NULL) errors
               FROM ai_runs a ORDER BY a.id DESC LIMIT 50""")],
        edits=[dict(r) for r in db.execute("SELECT * FROM reviews ORDER BY id DESC LIMIT 50")])


def report(db,data):
    identifier=int(data["id"])
    if data["type"]=="scan":
        from ..storage import report as scan_report
        return scan_report(db,identifier)
    from ..ai.repository import results
    result=results(db,identifier)
    return dict(counts=result["处理情况"],errors=result["异常"],classes=result["主类建议"])
