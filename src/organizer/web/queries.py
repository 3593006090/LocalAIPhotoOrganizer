import io
import json
from collections import Counter
from . import review
from ..ai import frames
from ..search import dates,vectors


def summary(db):
    counts,statuses=Counter(),Counter()
    for status,category,n in db.execute("""SELECT f.status,
            coalesce(f.manual_category,p.candidate,'00'),count(*)
            FROM gallery_files f LEFT JOIN current_ai p ON p.version=f.version
            GROUP BY 1,2"""):
        statuses[status]+=n
        if status in ("pending","confirmed"):
            counts[category]+=n
    return dict(counts),dict(statuses)


def library(db,data,stats=None):
    counts,statuses=stats if stats is not None else summary(db)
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
    clause=" WHERE "+" AND ".join(conditions)
    where=" FROM library"+clause
    source="library" if data.get("category") or data.get("fromDate") or data.get("toDate") else "gallery_files"
    visible=statuses.get("pending",0)+statuses.get("confirmed",0)
    if not data.get("q") and not data.get("tag") and not data.get("fromDate") and not data.get("toDate") and not (status and data.get("category")):
        if data.get("category"):
            total=counts.get(data["category"],0)
        elif status=="hidden":
            total=statuses.get("ignored",0)+statuses.get("excluded",0)
        elif status in ("pending","confirmed"):
            total=statuses.get(status,0)
        else:
            total=visible
    else:
        total=db.execute("SELECT count(*) FROM "+source+clause,args).fetchone()[0]
    query=data.get("semantic","").strip()
    reference=int(data.get("similar") or 0)
    ranked=None
    if query or reference:
        ranked=vectors.rank(db,where,args,query,reference) if total else []
        total=len(ranked)
    size=data.get("pageSize",20)
    if type(size)!=int or size not in (10,20,40,100):
        raise ValueError("每页可选 10、20、40 或 100 张")
    page=min(max(int(data.get("page",0)),0),max(0,(total-1)//size))
    offset=page*size
    columns="SELECT version,sha256,name,category,status,capture_time,ctime_ns,mtime_ns"
    if not total:
        items=[]
    elif ranked is None:
        # Walk the version primary key in display order, joining only current files.
        # Narrow searches are cheaper starting from matching files.
        if data.get("q") or data.get("tag") or total<offset+2*size:
            ids="SELECT version FROM "+source+clause+" ORDER BY version DESC"
        else:
            ids=("SELECT f.version FROM versions v CROSS JOIN "+source+
                 " f ON f.image=v.image AND f.version=v.id"+clause+" ORDER BY v.id DESC")
        versions=db.execute(ids+" LIMIT ? OFFSET ?",(*args,size,offset))
        items=[dict(db.execute(columns+review.BY_VERSION,(v,)).fetchone()) for v, in versions]
    else:
        items=[]
        for version,score in ranked[offset:offset+size]:
            row=db.execute(columns+review.BY_VERSION,(version,)).fetchone()
            items.append(dict(row,score=round(score,5)))
    for obj in items:
        obj["day"],obj["dateSource"]=dates.date_info(obj.pop("capture_time"),obj.pop("ctime_ns"),obj.pop("mtime_ns"))
    settings=db.execute("SELECT * FROM review_settings").fetchone()
    return dict(items=items,tags=review.catalog(db),total=total,page=page,pageSize=size,
                config=json.loads(settings["config"] or "{}"),revision=settings["revision"],
                counts=counts,statuses=statuses)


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


def preview_source(db,version):
    row=db.execute("""SELECT f.*,v.format,v.preview,x.image AS excluded
        FROM versions v JOIN files f ON f.image=v.image AND f.version=v.id
        LEFT JOIN excluded_images x ON x.image=f.image
        WHERE v.id=? AND f.state='online'""",(version,)).fetchone()
    if not row:
        raise ValueError("图片版本已变化，请刷新")
    if row["excluded"] is not None:
        raise ValueError("已排除，恢复后可预览")
    return dict(row)


def thumb(db,version):
    row=preview_source(db,version)
    return render_preview(row,frames.snapshot(row))


def render_preview(row,payload):
    im=frames.decode(row,payload,first_only=True)[0]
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
