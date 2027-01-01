"""One disposable illustration query per project context."""
from uuid import uuid4
from . import queries
from ..ai import frames
from ..subject_encoder import Encoder, WINDOWS, crop
from ..subjects import rank, freeze


def source(db, v):
    row = queries.preview_source(db,v)
    frames.check(row)
    return row


def handle(db, state, data):
    action = data["action"]
    revision = db.execute("SELECT revision FROM review_settings").fetchone()[0]
    if action == "preview":
        scope = data["filter"]
        if scope.get("semantic") or scope.get("similar"):
            raise ValueError("请先退出语义或相似搜索")
        ids = queries.library(db,dict(scope,reviewQueue=True,formatCounts=False))["ids"]
        refs = {int(k):tuple(box) for k,box in data["refs"].items()}
        if not 1 <= len(refs) <= 12:
            raise ValueError("请勾选 1 至 12 张插画参考")
        valid = {v for v, in db.execute("SELECT version FROM library WHERE status IN ('pending','confirmed')")}
        if not valid.issuperset(refs):
            raise ValueError("参考已不可用")
        known = {source(db,v)["sha256"] for v in refs}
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
        frozen = freeze(rows,ids,'art')
        token = uuid4().hex
        state.subject = dict(token=token,revision=revision,refs=refs,items=frozen,
                             vectors={},errors=errors,offset=0)
        return dict(token=token,total=len(frozen),errors=errors)
    q = getattr(state,'subject',None)
    if not q or data["token"] != q["token"] or revision != q["revision"]:
        raise ValueError("范围已过期，请重新预览")
    vectors = q["vectors"]
    refs = q["refs"]
    if action == "step":
        if data["offset"] != q["offset"]:
            raise ValueError("批次已变化")
        if not q["items"]:
            raise ValueError("范围内没有其他作品")
        if "encoder" not in q:
            try:
                q["encoder"] = Encoder()
            except Exception:
                raise ValueError("无法加载本地 SigLIP，请检查权重与内存") from None
        def encode(v, boxes):
            row = source(db,v)
            img = frames.decode(row,frames.snapshot(row),first_only=True,edge=896)[0]
            vectors[v] = q["encoder"].encode([crop(img,b) for b in boxes])
        for v,box in refs.items():
            if v not in vectors:
                encode(v,[box])
            else:
                frames.verify(source(db,v))
        for v,sha in q["items"][q["offset"]:q["offset"]+16]:
            try:
                encode(v,WINDOWS)
            except (ValueError,OSError):
                q["errors"] += 1
            q["offset"] += 1
        if q["offset"] == len(q["items"]):
            q.pop("encoder").engine.release()
        return dict(offset=q["offset"],errors=q["errors"])
    if action == 'cancel':
        state.subject = None
        return {}
    if action != "rank" or q["offset"] != len(q["items"]):
        raise ValueError("请先分析")
    positive = [vectors[v][0] for v in refs]
    negative, denied, hidden = [], set(), set()
    for v,k,decision in data["votes"]:
        if decision == "region":
            denied.add((v,k))
        else:
            hidden.add(v)
        if decision == "yes":
            positive.append(vectors[v][k])
        elif decision in ("no","region"):
            negative.append(vectors[v][k])
    pool = ((v,sha,k,x) for v,sha in q["items"] if v not in hidden
            for k,x in enumerate(vectors.get(v,())))
    return dict(results=rank(pool,positive,negative,denied))
