"""One disposable illustration query per project context."""
import json
from uuid import uuid4
from . import queries
from ..ai import frames
from ..subject_encoder import Encoder, WINDOWS, crop
from ..subjects import rank, freeze, agreement


def source(db, v):
    row = queries.preview_source(db,v)
    frames.check(row)
    return row


def cached_whole(db,v):
    import numpy as np
    from ..ai.models import ENCODER
    from ..search.vectors import unit
    row = db.execute("SELECT vector FROM features WHERE version=? AND encoder=? AND dimensions=768",
                     (v,ENCODER)).fetchone()
    if row and isinstance(row[0],bytes) and len(row[0])==768*4:
        try:
            return unit(np.frombuffer(row[0],dtype="<f4"))
        except ValueError:
            pass
    return None


def typed_ids(db, ids, data, kind):
    """Per-query explicit scope or stable tag mapping. Ambiguity never widens scope."""
    mapping = data.get('types') or {}
    if not mapping:
        return ids
    choices = {}
    for v,tag,manual in db.execute("SELECT version,tag,manual FROM base_tags"):
        media = mapping.get(str(tag))
        if media in ('art','photo') and (manual or data.get("allowAI") is True):
            choices.setdefault(v,[set(),set()])[manual].add(media)
    return [v for v in ids if v in choices and (choices[v][1] or choices[v][0])=={kind}]


def handle(db, state, data):
    action = data["action"]
    revision = db.execute("SELECT revision FROM review_settings").fetchone()[0]
    from . import assisted
    if action == "save" and "requestId" in data:
        if result := assisted.replay(db,data):
            return result
    if action == "preview" and data.get("mode")=="assisted":
        return assisted.preview(db,state,data,revision)
    if action == "albums":
        from ..oc.service import memberships
        return dict(albums=albums(db),legacy=[g for g in memberships(db).values()
                    if g["confirmed"] and g["references"]])
    if action == "undo":
        from .review import backup
        backup(db,state.folder)
        with db:
            db.execute('BEGIN IMMEDIATE')
            if assisted.undo(db,data):
                return {}
            if not db.execute("""UPDATE subject_albums SET body=previous,previous=NULL,revision=revision+1
                    WHERE id=? AND revision=? AND previous IS NOT NULL""",
                    (data["album"],data["revision"])).rowcount:
                raise ValueError("没有可撤销的修改")
        return {}
    if action == "preview":
        key = data.get("album") or uuid4().hex
        old = albums(db).get(key)
        if data.get("album") and (not old or old["revision"] != data["albumRevision"]):
            raise ValueError("请重开相册")
        body = old["body"] if old else dict(refs={},members=[],negative=[],regions=[])
        scope = data["filter"]
        if scope.get("semantic") or scope.get("similar"):
            raise ValueError("请先退出语义或相似搜索")
        ids = queries.library(db,dict(scope,reviewQueue=True,formatCounts=False))["ids"]
        ids = typed_ids(db,ids,data,"art")
        refs = {int(k):tuple(box) for k,box in data["refs"].items()}
        if not 1 <= len(refs) <= 12:
            raise ValueError("请勾选 1 至 12 张插画参考")
        marks = {int(v):[tuple(b) for b in boxes] for v,boxes in data.get("marks",{}).items()}
        if not set(marks)<=set(refs) or any(len(boxes)>3 for boxes in marks.values()):
            raise ValueError("每张参考最多三个特征框")
        for box in list(refs.values())+[b for boxes in marks.values() for b in boxes]:
            if len(box)!=4 or not (0<=box[0]<box[2]<=1 and 0<=box[1]<box[3]<=1):
                raise ValueError("请在图内画框")
        valid = {v for v, in db.execute("SELECT version FROM library WHERE status IN ('pending','confirmed')")}
        if not valid.issuperset(refs):
            raise ValueError("参考已不可用")
        if set(typed_ids(db,refs,data,"art")) != set(refs):
            raise ValueError("参考标签缺失或冲突，请检查类型映射")
        known = {source(db,v)["sha256"] for v in refs}
        for v in set(body["members"]+body["negative"]) & valid:
            try:
                known.add(source(db,v)["sha256"])
            except (ValueError,OSError):
                pass
        rows = []
        errors = 0
        for v in ids:
            if v not in valid:
                continue
            try:
                sha = source(db,v)["sha256"]
            except (ValueError,OSError):
                errors += 1
                continue
            if sha not in known:
                rows.append((v,sha,'art',True))
                known.add(sha)
        frozen = freeze(rows,ids,'art',body["members"]+body["negative"])
        token = uuid4().hex
        # 5 x 16 x 384 float32 patch descriptors per work. Limit resident detail data.
        state.subject = dict(marks=marks,detail=data.get("detail") is True and len(frozen)<=1500,extra={},album=key,old=old,body=body,token=token,revision=revision,refs=refs,items=frozen,
                             vectors={},errors=errors,offset=0)
        return dict(token=token,total=len(frozen),errors=errors)
    q = getattr(state,'subject',None)
    if not q or data["token"] != q["token"] or revision != q["revision"]:
        raise ValueError("范围已过期，请重新预览")
    if q.get("assisted"):
        return assisted.handle(db,state,q,data)
    if action == "cancel":
        state.subject = None
        return {}
    vectors = q["vectors"]
    refs = q["refs"]
    if action == "save":
        return q.get("saved") or save(db,state,q,data)
    if action == "step":
        if data["offset"] == q.get("lastOffset"):
            return q["lastResult"]
        if data["offset"] != q["offset"] or q["offset"]>=len(q["items"]):
            raise ValueError("批次已变化")
        if not q["items"]:
            raise ValueError("范围内没有其他作品")
        if "encoder" not in q:
            try:
                q["encoder"] = Encoder()
            except Exception:
                raise ValueError("无法加载本地 SigLIP，请检查权重与内存") from None
        if q["detail"] and "model" not in q:
            from ..subject_detail import Details
            try:
                q["model"] = Details(q["encoder"].device)
            except Exception:
                q["detail"] = False
        def encode(v, boxes):
            row = source(db,v)
            img = frames.decode(row,frames.snapshot(row),first_only=True,edge=896)[0]
            regions = [crop(img,b) for b in boxes]
            try:
                cached = cached_whole(db,v) if boxes[0]==WINDOWS[0] else None
                if cached is None:
                    vectors[v] = q["encoder"].encode(regions)
                else:
                    vectors[v] = [cached]
                    if len(regions)>1:
                        vectors[v].extend(q["encoder"].encode(regions[1:]))
            except (RuntimeError,MemoryError):
                state.subject = None
                raise ValueError("本地推理失败，请缩小范围或关闭增强后重新预览") from None
            if q["detail"]:
                try:
                    q["extra"][v] = q["model"].encode(regions)
                except (RuntimeError,ValueError,MemoryError):
                    q["detail"] = False
                    q["extra"].clear()
                    q.pop("model",None)
        for v,box in refs.items():
            if v not in vectors:
                encode(v,[box]+q["marks"].get(v,[]))
            else:
                frames.verify(source(db,v))
        for v,sha in q["items"][q["offset"]:q["offset"]+16]:
            try:
                encode(v,WINDOWS)
            except (ValueError,OSError):
                q["errors"] += 1
            q["offset"] += 1
        if q["offset"] == len(q["items"]):
            q.pop("model",None)
            q.pop("encoder").engine.release()
        q["lastOffset"] = data["offset"]
        q["lastResult"] = dict(offset=q["offset"],errors=q["errors"],detail=q["detail"])
        return q["lastResult"]
    if action != "rank" or q["offset"] != len(q["items"]):
        raise ValueError("请先分析")
    positive = [vectors[v][0] for v in refs]
    negative, denied, hidden = [], set(map(tuple,q["body"]["regions"])), set()
    for v,k,decision in data["votes"]:
        if decision == "region":
            denied.add((v,k))
        else:
            hidden.add(v)
        if decision == "yes":
            positive.append(vectors[v][k])
        elif decision == "no":
            negative.append(vectors[v][k])
    pool = ((v,sha,k,x) for v,sha in q["items"] if v not in hidden
            for k,x in enumerate(vectors.get(v,())))
    enhance = None
    if q["detail"]:
        from ..subject_detail import fusion, unit
        extra = q["extra"]
        points = [(v,0) for v in refs]+[(v,k) for v,k,d in data["votes"] if d=="yes"]
        anchors = [(unit(vectors[v][k]),extra[v][k]) for v,k in points]
        def enhance(v,k,vec):
            return agreement([fusion(float(vec@x),extra[v][k],b) for x,b in anchors])
    if any(q["marks"].values()):
        from ..search.vectors import unit
        import numpy as np
        parts = np.stack([unit(z) for v in refs for z in vectors[v][1:]])
        originals = np.stack([unit(z) for z in positive])
        base = enhance
        def marked(v,k,vec):
            score = base(v,k,vec) if base else float(agreement(originals@vec))
            return .85*score+.15*float((parts@vec).max())
        enhance = marked
    return dict(results=rank(pool,positive,negative,denied,enhance=enhance))


def albums(db):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='subject_albums'").fetchone():
        return {}
    return {i:dict(name=n,revision=r,body=json.loads(b),undo=bool(p))
            for i,n,r,b,p in db.execute("SELECT * FROM subject_albums")}


def save(db,state,q,data):
    from .review import backup
    name = data["name"].strip()
    if not 1 <= len(name) <= 60:
        raise ValueError("请填写 1–60 字角色名")
    current = albums(db)
    key = q["album"]
    if any(i != key and a["name"] == name for i,a in current.items()):
        raise ValueError("相册名称已存在")
    old = current.get(key)
    if old != q["old"]:
        raise ValueError("相册已变更，请重开")
    body = json.loads(json.dumps(q["body"]))
    body["refs"] = q["refs"]
    body["marks"] = q["marks"]
    body["members"] = sorted(set(body["members"]).union(q["refs"]))
    for v,k,decision in data["votes"]:
        if v in q["refs"] or v not in q["vectors"] or not 0 <= k < len(WINDOWS):
            raise ValueError("候选已变化")
        if decision in ("yes","no"):
            body["members" if decision=="yes" else "negative"].append(v)
        elif decision == "region":
            body["regions"].append([v,k])
    for v in set(q["refs"]).union(v for v,k,d in data["votes"] if d!="skip"):
        frames.verify(source(db,v))
    backup(db,state.folder)
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS subject_albums(
          id TEXT PRIMARY KEY,name TEXT UNIQUE NOT NULL,revision INTEGER NOT NULL,
          body TEXT NOT NULL,previous TEXT)""")
        if old:
            if not db.execute("""UPDATE subject_albums SET previous=body,body=?,revision=revision+1
                              WHERE id=? AND revision=?""",
                              (json.dumps(body),key,old["revision"])).rowcount:
                raise ValueError("相册已变更")
        else:
            db.execute("INSERT INTO subject_albums VALUES(?,?,1,?,NULL)",(key,name,json.dumps(body)))
    q["saved"] = dict(id=key)
    return q["saved"]
