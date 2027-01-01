import io
import json
from array import array
from collections import Counter
from . import review,catalog
from ..metadata import RAW
from ..ai import frames,repository
from ..organize import IN_TRASH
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


def matching_versions(db,source,clause,args,cache,order="version DESC"):
    # Reuse just the last filtered ordering, never image contents or review data.
    key=(source,clause,tuple(args),order)
    if key not in cache:
        cache.clear()
        rows=db.execute("SELECT version FROM "+source+clause+" ORDER BY "+order,args)
        cache[key]=array("q",(v for v, in rows))
    return cache[key]


RAW_TYPES = sorted(ext[1:].upper() for ext in RAW)
FORMATS = {*RAW_TYPES, "RAW", "OTHER_RAW", "JPEG", "PNG", "WEBP", "GIF", "BMP", "MPO", "HEIF", "HEIC"}
# Only registered constant suffixes participate in this SQL expression.
FILE_TYPE = "CASE WHEN v.format='RAW' THEN CASE " + " ".join(
    f"WHEN upper(f.name) LIKE '%.{kind}' THEN '{kind}'" for kind in RAW_TYPES
) + " ELSE 'OTHER_RAW' END ELSE v.format END"
FILE_TYPES = f"SELECT f.version, {FILE_TYPE} AS kind FROM files f JOIN versions v ON v.id=f.version"


def library(db,data,stats=None,matches=None,features=None,*,counts_only=False):
    size=data.get("pageSize",20)
    if type(size)!=int or size not in (10,20,40,100):
        raise ValueError("每页可选 10、20、40 或 100 张")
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
    if data.get("subjectIds"):
        from .subjects import albums
        groups = albums(db)
        members = {v for key in data["subjectIds"] if key in groups
                   for v in groups[key]["body"]["members"]}
        conditions.append("version IN (SELECT value FROM json_each(?))")
        args.append(json.dumps(sorted(members)))
    if data.get("category"):
        conditions.append("coalesce(category,'00')=?")
        args.append(data["category"])
    if data.get("q"):
        conditions.append("instr(lower(name),lower(?))>0")
        args.append(data["q"])
    if data.get("tag"):
        tag=int(data["tag"])
        group=db.execute("SELECT 1 FROM oc_groups WHERE tag=? AND confirmed=1",(tag,)).fetchone()
        # Ordinary tags do not require resolving Furry membership for the whole library.
        table="effective_tags" if group else "base_tags"
        conditions.append("version IN (SELECT version FROM "+table+" WHERE tag=?)")
        args.append(tag)
    formats = data.get("formats", [])
    if not isinstance(formats, list) or any(type(k) is not str or k not in FORMATS for k in formats):
        raise ValueError("文件格式条件无效")
    if data.get("formatCounts"):
        # Use the same membership as the queue, including ranked and source filters.
        scope = dict(data, formats=[], formatCounts=False, reviewQueue=True)
        ids = library(db, scope, stats, matches, features, counts_only=True)["ids"]
        # A single membership query avoids rescanning files for each 500-ID page.
        counts = dict(db.execute(
            f"SELECT kind,count(*) FROM ({FILE_TYPES}) "
            "WHERE version IN (SELECT value FROM json_each(?)) GROUP BY kind",
            (json.dumps(ids),)))
        return dict(counts=counts, rawTypes=RAW_TYPES + ["OTHER_RAW"])
    if formats:
        kinds = set(formats)
        if "RAW" in kinds:
            kinds.remove("RAW")
            kinds.update(RAW_TYPES + ["OTHER_RAW"])
        marks = ",".join("?" for _ in kinds)
        conditions.append(f"version IN (SELECT version FROM ({FILE_TYPES}) WHERE kind IN ({marks}))")
        args.extend(sorted(kinds))
    pixels = data.get("pixels")
    if pixels:
        if not isinstance(pixels,dict):
            raise ValueError("分辨率条件无效")
        edge = {"long":"max(width,height)","short":"min(width,height)"}.get(pixels.get("edge"))
        op = {"lt":"<","ge":">=","gt":">","le":"<="}.get(pixels.get("op"))
        value = pixels.get("value")
        if not edge or not op or type(value) is not int or not 1 <= value <= 1000000:
            raise ValueError("请选择有效的边长和像素数")
        conditions.append(f"version IN (SELECT id FROM versions WHERE width>0 AND height>0 AND {edge}{op}?)")
        args.append(value)
    dates.conditions(db,data,conditions,args)
    board=data.get("board")
    if board:
        if status in ("pending","confirmed"):
            conditions.pop(0)
            args.pop(0)
            conditions.insert(0,"status IN ('pending','confirmed') AND "+("phase='confirmed'" if status=="confirmed" else "phase='pending'"))
        if data.get("folder"):
            conditions.append("folder=?")
            args.append(data["folder"])
        if data.get("scheme"):
            conditions.append("run IN (SELECT id FROM ai_runs WHERE json_extract(config,'$.scheme.id')=?)")
            args.append(int(data["scheme"]))
        if data.get("flag") in ("low","conflict"):
            conditions.append("(run,version) IN (SELECT run,version FROM suggestions WHERE json_extract(evidence,?))")
            args.append("$."+data["flag"])
    clause=" WHERE "+" AND ".join(conditions)
    source="gallery_files"
    if data.get("category"):
        source="library"
    elif data.get("fromDate") or data.get("toDate"):
        # Dates need EXIF but not AI predictions, original names or image metadata.
        source="(SELECT f.*,e.capture_time FROM gallery_files f LEFT JOIN exif e USING(version))"
    if board:
        source="board_files"
        if data.get("fromDate") or data.get("toDate"):
            source="(SELECT f.*,e.capture_time FROM board_files f LEFT JOIN exif e USING(version))"
    visible=statuses.get("pending",0)+statuses.get("confirmed",0)
    query=data.get("semantic","").strip()
    reference=int(data.get("similar") or 0)
    filtered=None
    ranked=None
    order="folder COLLATE NOCASE,version DESC" if board and data.get("grouped") and not data.get("folder") else "version DESC"
    if query or reference:
        where=" FROM "+source+clause
        key=(where,tuple(args),query,reference)
        if matches is not None and key in matches:
            ranked=matches[key]
        else:
            ranked=[] if status=="hidden" else vectors.rank(db,where,args,query,reference,features)
            if matches is not None:
                matches.clear()
                matches[key]=ranked
        total=len(ranked)
    elif not formats and not pixels and not board and not data.get("q") and not data.get("tag") and not data.get("fromDate") and not data.get("toDate") and not (status and data.get("category")):
        if data.get("category"):
            total=counts.get(data["category"],0)
        elif status=="hidden":
            total=statuses.get("ignored",0)+statuses.get("excluded",0)
        elif status in ("pending","confirmed"):
            total=statuses.get(status,0)
        else:
            total=visible
    elif matches is not None or board or formats:
        filtered=matching_versions(db,source,clause,args,matches if matches is not None else {},order)
        total=len(filtered)
    else:
        total=db.execute("SELECT count(*) FROM "+source+clause,args).fetchone()[0]
    if data.get("source"):
        from .source_panel import select
        if ranked is not None:
            ids = [v for v,_ in ranked]
        else:
            ids = filtered if filtered is not None else [v for v, in db.execute(
                "SELECT version FROM "+source+clause+" ORDER BY "+order,args)]
        selected, _, found = select(db,list(ids),data["source"])
        total = len(selected)
        if ranked is not None:
            ranked = [(v,s) for v,s in ranked if v in found]
        else:
            filtered = array("q",selected)
    if data.get("reviewQueue"):
        # Freeze just the order. Decisions can remove items from a live filter.
        if status=="hidden" and not counts_only:
            raise ValueError("请先恢复图片再审核")
        if ranked is not None:
            ids=[v for v,_ in ranked]
        elif filtered is not None:
            ids=filtered.tolist()
        else:
            ids=[v for v, in db.execute("SELECT version FROM "+source+clause+" ORDER BY version DESC",args)]
        settings=db.execute("SELECT revision,config FROM review_settings").fetchone()
        config=json.loads(settings["config"] or "{}")
        return dict(ids=ids,revision=settings["revision"],batchSize=config.get("reviewBatchSize",10),
                    immersiveBatchSize=config.get("immersiveBatchSize",20),
                    roleTags=[t for t, in db.execute("SELECT tag FROM oc_groups WHERE tag IS NOT NULL")],
                    autoNext=bool(config.get("reviewAutoNext",True)))
    page=min(max(int(data.get("page",0)),0),max(0,(total-1)//size))
    offset=page*size
    columns="""SELECT version,sha256,name,width,height,category,status,capture_time,ctime_ns,mtime_ns,
        status='pending' AND coalesce((SELECT action FROM reviews WHERE version=?1
        AND action IN ('reject','confirm','class','pending') ORDER BY id DESC LIMIT 1)='reject',0) rejected"""
    if not total:
        items=[]
    elif filtered is not None:
        items=[dict(db.execute(columns+review.BY_VERSION,(v,)).fetchone())
               for v in filtered[offset:offset+size]]
    elif ranked is None:
        # Seek from the nearer end. A partial last page must not borrow previous rows.
        take=min(size,total-offset)
        tail=total-offset-take
        reverse=tail<offset
        ids=("SELECT f.version FROM versions v CROSS JOIN "+source+
             " f ON f.image=v.image AND f.version=v.id"+clause+" ORDER BY v.id "+
             ("ASC" if reverse else "DESC"))
        versions=db.execute(ids+" LIMIT ? OFFSET ?",(*args,take,min(offset,tail)))
        items=[dict(db.execute(columns+review.BY_VERSION,(v,)).fetchone()) for v, in versions]
        if reverse:
            items.reverse()
    else:
        items=[]
        for version,score in ranked[offset:offset+size]:
            row=db.execute(columns+review.BY_VERSION,(version,)).fetchone()
            items.append(dict(row,score=round(score,5)))
    for obj in items:
        obj["day"],obj["dateSource"]=dates.date_info(obj.pop("capture_time"),obj.pop("ctime_ns"),obj.pop("mtime_ns"))
    settings=db.execute("SELECT * FROM review_settings").fetchone()
    groups={}
    schemes={}
    if board:
        from .board import info
        for obj in items:
            b=info(db,obj["version"])
            obj.update(group=db.execute("SELECT folder FROM board_files WHERE version=?",(obj["version"],)).fetchone()[0],phase=b["state"],folder=b["destination"] or b["recommended"],stamp=b["stamp"],
                       low=b["evidence"].get("low"),conflict=b["evidence"].get("conflict"))
        key="boardGroups"
        if matches is not None and key in matches:
            groups,phases,schemes=matches[key]
        else:
            phases=Counter()
            for folder,phase,count in db.execute("""SELECT folder,phase,count(*) FROM board_files
                    WHERE status IN ('pending','confirmed') GROUP BY folder,phase ORDER BY folder"""):
                groups[folder]=count
                phases[phase]+=count
            schemes=dict(db.execute("""SELECT json_extract(config,'$.scheme.id'),json_extract(config,'$.scheme.name')
                           FROM ai_runs WHERE json_extract(config,'$.scheme.id') IS NOT NULL ORDER BY id"""))
            if matches is not None:
                matches[key]=groups,phases,schemes
        statuses=dict(statuses,pending=phases["pending"],confirmed=phases["confirmed"],visible=visible)
    hidden=catalog.hidden(db)
    tags={k:v for k,v in review.catalog(db).items() if catalog.tag_key(v) not in hidden}
    schemes={k:v for k,v in schemes.items() if catalog.scheme_key(k) not in hidden}
    return dict(groups=groups,schemes=schemes,items=items,tags=tags,total=total,page=page,pageSize=size,
                config=json.loads(settings["config"] or "{}"),revision=settings["revision"],
                counts=counts,statuses=statuses)


def detail(db,version):
    obj=review.item(db,version)
    from .board import info
    obj["board"]=info(db,version)
    obj["tags"]=review.tags(db,version)
    obj["aiTags"]=review.suggested_tags(db,version)
    from .. import sources
    obj["exif"]=dict(db.execute("SELECT * FROM exif WHERE version=?",(version,)).fetchone() or {})
    obj["source"]=next(sources.profiles(db,[version],sources.preferences(db)))[1]
    obj["sourceText"]=sources.explanation(obj["source"])
    obj["day"],obj["dateSource"]=dates.date_info(obj["capture_time"],obj["ctime_ns"],obj["mtime_ns"])
    obj["searchable"]=bool(db.execute("SELECT 1 FROM features WHERE version=? AND encoder=?",
                                      (version,vectors.ENCODER)).fetchone())
    obj["history"]=[dict(r) for r in db.execute("SELECT * FROM reviews WHERE version=? ORDER BY id DESC",(version,))]
    obj["predictions"]=[dict(r) for r in db.execute("""SELECT n.name,a.decision,a.confidence FROM image_tags a
        LEFT JOIN tag_routes r ON r.source=a.tag JOIN names n ON n.id=coalesce(r.target,a.tag)
        WHERE a.version=? AND a.pipeline=?""",(version,obj["pipeline"]))]
    return obj


def preview_source(db,version,*,staged=False):
    row=db.execute(f"""SELECT f.*,v.format,v.preview,x.image AS excluded,{IN_TRASH} AS trashed
        FROM versions v JOIN files f ON f.image=v.image AND f.version=v.id
        LEFT JOIN excluded_images x ON x.image=f.image
        WHERE v.id=? AND f.state='online'""",(version,)).fetchone()
    if not row:
        raise ValueError("图片版本已变化，请刷新")
    if row["excluded"] is not None:
        raise ValueError("已排除，恢复后可预览")
    if bool(row["trashed"])!=staged:
        raise ValueError("图片已移至待删除，请刷新图库")
    return dict(row)


def thumb(db,version):
    row=preview_source(db,version)
    return render_preview(row,frames.snapshot(row))


def render_preview(row,payload,edge=448):
    buf=io.BytesIO()
    with frames.decode(row,payload,first_only=True,edge=edge)[0] as im:
        im.save(buf,"JPEG",quality=87,exif=b"")
    return buf.getvalue()


def recognition_runs(db, run=None):
    """Keep recovery tied to the original snapshot, even for deleted schemes."""
    return [dict(r) for r in db.execute("""
        WITH recent AS (
            SELECT id,task,state,config FROM ai_runs WHERE (? IS NULL OR id=?)
            ORDER BY id DESC LIMIT 50
        )
        SELECT id,task,json_extract(config,'$.scheme.name') name,
               json_extract(config,'$.scheme.revision') revision,json_extract(config,'$.scheme.model') model,
               state IN ('interrupted','running') AND EXISTS(
                   SELECT 1 FROM ai_items WHERE run=recent.id AND state IN ('queued','second')) resume,
               EXISTS(SELECT 1 FROM ai_items WHERE run=recent.id AND state='failed') failed
        FROM recent WHERE name IS NOT NULL AND (resume OR failed) ORDER BY id DESC
    """,(run,run))]


def reports(db):
    return dict(tasks=[dict(r) for r in db.execute("""SELECT t.id,t.state,t.started,
                 (SELECT count(*) FROM work_items w WHERE w.task=t.id) total,
                 (SELECT count(*) FROM errors e WHERE e.task=t.id) errors
                 FROM tasks t ORDER BY t.id DESC LIMIT 50""")],
        runs=[dict(r) for r in db.execute(f"""SELECT a.id,a.task,a.state,a.started,json_extract(a.config,'$.scheme.name') scheme,
               (SELECT count(*) FROM ai_items i WHERE i.run=a.id) total,
               (SELECT count(*) FROM ai_items i WHERE i.run=a.id AND {repository.ITEM_ERROR}) errors
               FROM ai_runs a ORDER BY a.id DESC LIMIT 50""")],
        edits=[dict(r) for r in db.execute("SELECT * FROM reviews ORDER BY id DESC LIMIT 50")])


def report(db,data):
    identifier=int(data["id"])
    if data["type"]=="scan":
        from ..storage import report as scan_report
        return scan_report(db,identifier)
    result=repository.results(db,identifier)
    destinations=dict(db.execute("""SELECT recommended,count(*) FROM suggestions
                             WHERE run=? AND recommended IS NOT NULL GROUP BY recommended""",(identifier,)))
    return dict(destinations=destinations,counts=result["处理情况"],errors=result["异常"],classes=result["主类建议"])
