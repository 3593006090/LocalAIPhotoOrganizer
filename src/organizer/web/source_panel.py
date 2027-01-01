from collections import Counter, defaultdict
from datetime import datetime
import json
from uuid import uuid4

from .. import sources
from ..ai import candidates, repository
from ..organize.rejections import marked_ids
from . import review


FIELDS = ("quick","meta","capture_strength","device","model","lens","visual","review","time_source","scene","event")


def select(db, ids, filters, facets=False, *, keep_profiles=False):
    prefs = sources.preferences(db)
    counts = {k: Counter() for k in FIELDS}
    chosen = {k:set(filters[k]) for k in FIELDS if filters.get(k)}
    start, end = [datetime.fromisoformat(filters[k]).isoformat() if filters.get(k) else ""
                  for k in ("start","end")]
    if start and end and start>end:
        raise ValueError("开始时间不能晚于结束时间")
    unknown = set(filters)-set(FIELDS)-{"start","end","strict"}
    if unknown or any(not isinstance(filters[k],list) for k in chosen):
        raise ValueError("来源筛选条件无效")
    found = {}
    for v,p in sources.profiles(db,ids,prefs):
        clock = p["clock"]
        if (start or end or filters.get("strict")) and (not clock or clock<start or (end and clock>end)):
            continue
        def values(key):
            return p[key] if isinstance(p[key],list) else [p[key]]
        missed = [k for k in chosen if chosen[k].isdisjoint(values(k))]
        if not missed:
            found[v] = p if keep_profiles else True
        if facets and len(missed)<=1:
            for k in missed or FIELDS:
                counts[k].update(values(k))
    return [v for v in ids if v in found], counts, found


def eligible(db, ids):
    allowed = set(ids)
    batches = []
    for row in repository.indexed_tasks(db):
        versions = [v for v in candidates.scope(db,row["task"]) if v in allowed]
        if versions:
            batches.append(dict(task=row["task"],count=len(versions),versions=versions))
    return batches


def segments(rows, marked, options):
    gap, minimum, limit = [int(options.get(k,d)) for k,d in (("gap",30),("minimum",5),("limit",240))]
    if not (1<=gap<=1440 and 2<=minimum<=10000 and 1<=limit<=10080):
        raise ValueError("请检查间隔、最少张数和最长分钟数")
    buckets = defaultdict(list)
    for v,p in rows.items():
        if (v in marked or not p["clock"] or p["screen"] or p["model"]=="未知"
                or p["visual"] in ("截图","插画","聊天界面","应用界面","混合")):
            continue
        buckets[p["model"],p["offset"]].append((datetime.fromisoformat(p["clock"]),v))
    groups = []
    for (model,zone),items in buckets.items():
        group = []
        for t,v in sorted(items):
            if group and ((t-group[-1][0]).total_seconds()>gap*60 or (t-group[0][0]).total_seconds()>limit*60):
                group = []
            group.append((t,v))
            if len(group)==minimum:
                groups.append((model,zone,group))
    return [dict(model=model,zone=zone,start=g[0][0].isoformat(),end=g[-1][0].isoformat(),
                 ids=[v for _,v in g],hint=any(rows[v]["scene"]=="活动候选" or rows[v]["event"] for _,v in g))
            for model,zone,g in groups]


def model_counts(db):
    counts = Counter()
    for make,model,n in db.execute("""SELECT make,model,count(*) FROM gallery_files JOIN exif USING(version)
            WHERE model IS NOT NULL AND gallery_files.status!='trash' GROUP BY make,model"""):
        key = sources.model_key(make,model)
        if key:
            counts[key] += n
    return counts


def panel(db, data):
    from .queries import library
    query = data["filter"]
    ids = library(db,dict(query,source=None,reviewQueue=True))["ids"]
    selected, counts, rows = select(db,ids,query.get("source") or {},True,keep_profiles=bool(data.get("segments")))
    marked = marked_ids(db)
    prefs = sources.preferences(db)
    models = model_counts(db)
    return dict(counts=counts,total=db.execute("SELECT count(*) FROM gallery_files WHERE status IN ('pending','confirmed')").fetchone()[0],current=len(selected),
                eligible=sum(b["count"] for b in eligible(db,selected)),marked=len(marked.intersection(selected)),
                revision=db.execute("SELECT revision FROM review_settings").fetchone()[0],
                models=models,devices=prefs.get("devices",{}),favorites=prefs.get("favorites",[]),
                mode=prefs.get("mode","legacy"),bindings=prefs.get("bindings",{}),
                groups=segments(rows,marked,data["segments"]) if data.get("segments") else [],
                ids=[v for v in selected if v not in marked] if data.get("preview") else [])


def save(db,folder,data):
    prefs = sources.preferences(db)
    action = data["action"]
    if data["revision"]!=db.execute("SELECT revision FROM review_settings").fetchone()[0]:
        raise ValueError("图库已更新，请重新预览")
    devices = ("手机","独立相机","其他","未知")
    if action=="reread":
        from concurrent.futures import ProcessPoolExecutor
        from .. import metadata
        from ..ai import frames
        v = int(data["version"])
        row = review.item(db,v)
        if db.execute("SELECT 1 FROM exif WHERE version=? AND status!='error'",(v,)).fetchone():
            raise ValueError("仅重读未读取或读取异常的图片")
        frames.verify(row)
        pool = ProcessPoolExecutor(max_workers=1)
        try:
            _,fields,_ = pool.submit(metadata.read,frames.check(row),False).result(timeout=90)
        finally:
            pool.kill_workers()
        frames.verify(row)
        if fields[-1]=="error":
            raise ValueError("拍摄信息仍无法读取，原索引已保留")
    elif action=="map":
        key = data["model"]
        n = model_counts(db)[key]
        if not n or n!=data["count"] or key=="未知" or data["device"] not in (*devices,""):
            raise ValueError("型号范围已变化，请重新预览")
        mapping = prefs.setdefault("devices",{})
        mapping.pop(key,None)
        if data["device"]:
            mapping[key] = data["device"]
        favorites = set(prefs.get("favorites",[]))
        (favorites.add if data["favorite"] else favorites.discard)(key)
        prefs["favorites"] = sorted(favorites)
    elif action=="manual":
        v = int(data["version"])
        review.item(db,v)
        if data["device"] not in (*devices,"") or data["visual"] not in (*sources.VISUAL,""):
            raise ValueError("来源纠正无效")
        manual = prefs.setdefault("manual",{})
        manual.pop(str(v),None)
        if data["device"] or data["visual"]:
            manual[str(v)] = {k:data[k] for k in ("visual","device") if data[k]}
    elif action=="mode":
        if data["mode"] not in ("legacy","display","assist"):
            raise ValueError("请选择辅助模式")
        prefs["mode"] = data["mode"]
    elif action=="event":
        ids = set(map(int,data["ids"]))
        if not ids or ids.intersection(marked_ids(db)) or len(ids)!=db.execute(
                """SELECT count(*) FROM gallery_files WHERE status IN ('pending','confirmed')
                AND version IN (SELECT value FROM json_each(?))""",(json.dumps(list(ids)),)).fetchone()[0]:
            raise ValueError("活动范围已变化，请重新预览")
        name = review.tag_name(data["name"])
    else:
        raise ValueError("来源操作无效")
    review.backup(db,folder)
    with db:
        if action=="reread":
            db.execute("INSERT OR REPLACE INTO exif VALUES(?,?,?,?,?,?,?,?)",(v,*fields))
        if action=="mode" and data.get("scheme"):
            from .. import schemes
            labels = schemes.freeze(db,int(data["scheme"]))["labels"]
            roles = {str(t["id"]):data["roles"][t["name"]] for t in labels
                     if data["roles"].get(t["name"]) in sources.ROLES}
            prefs.setdefault("bindings",{})[str(data["scheme"])] = roles
        if action=="event":
            tag, = review.resolve_tags(db,[name],uuid4().hex)
            db.executemany("INSERT OR REPLACE INTO manual_tags VALUES(?,?,1)", ((v,tag) for v in ids))
            events = prefs.setdefault("eventTags",[])
            if tag not in events:
                events.append(tag)
        db.execute("CREATE TABLE IF NOT EXISTS source_preferences(body TEXT NOT NULL)")
        db.execute("DELETE FROM source_preferences")
        db.execute("INSERT INTO source_preferences VALUES(?)",(json.dumps(prefs),))
        db.execute("UPDATE review_settings SET revision=revision+1")
    return dict(ok=True)
