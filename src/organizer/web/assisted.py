"""Opt-in multi-album sessions. No face features or inferred labels."""
import hashlib
import json
from copy import deepcopy
from uuid import uuid4

from . import subjects as old, queries, review
from ..ai import frames
from ..ai.models import ENCODER
from ..subject_encoder import WINDOWS, crop
from .. import subject_learning as learn
from ..search.vectors import unit
from ..subjects import rank


def digest(data):
    return hashlib.sha256(json.dumps(data,sort_keys=True).encode()).hexdigest()


def batches(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE name='subject_batches'").fetchone()


def replay(db,data):
    if batches(db):
        row = db.execute("SELECT hash,revisions FROM subject_batches WHERE request=?",
                         (data['requestId'],)).fetchone()
        if row:
            if row[0]!=digest(data):
                raise ValueError('请求编号已使用')
            return dict(revisions=json.loads(row[1]))


def undo(db,data):
    if not batches(db):
        return False
    for request,raw in db.execute("SELECT request,revisions FROM subject_batches WHERE undone=0"):
        revisions = json.loads(raw)
        if revisions.get(data['album'])!=data['revision']:
            continue
        for key,r in revisions.items():
            if not db.execute("""UPDATE subject_albums SET body=previous,previous=NULL,revision=revision+1
                    WHERE id=? AND revision=? AND previous IS NOT NULL""",(key,r)).rowcount:
                raise ValueError('批次内相册已变化，无法部分撤销')
        db.execute("UPDATE subject_batches SET undone=1 WHERE request=?",(request,))
        return True
    return False


def scope(db,data,groups):
    f = data['filter']
    if f.get('semantic') or f.get('similar') or not (data.get('types') or data.get('art') is True):
        raise ValueError('请明确指定插画范围并退出语义或相似搜索')
    ids = queries.library(db,dict(f,reviewQueue=True,formatCounts=False))['ids']
    wanted = set(ids)
    for b in groups.values():
        wanted.update(b['members']+b['negative'])
        wanted.update(map(int,b['refs']))
    online = [v for v, in db.execute("SELECT version FROM library WHERE status IN ('pending','confirmed')")
              if v in wanted]
    valid = {}
    for v in old.typed_ids(db,online,data,'art'):
        try:
            valid[v] = old.source(db,v)['sha256']
        except (ValueError,OSError):
            continue
    return ids,valid


def preview(db,state,data,revision):
    albums = old.albums(db)
    keys = data['albumIds']
    if not keys or len(set(keys))!=len(keys) or not set(keys)<=albums.keys():
        raise ValueError('请选择当前工程的插画相册')
    revisions = {k:albums[k]['revision'] for k in keys}
    if revisions!=data['revisions']:
        raise ValueError('请重开相册')
    groups = {k:a['body'] for k,a in albums.items()}
    ids,valid = scope(db,data,groups)
    samples = learn.build_samples(groups,valid,ids)
    pool = set()
    train = set()
    for k in keys:
        s = samples[k]
        pool.update(s['pool'])
        train.update(s['positive'])
        train.update(s['negative'])
    windows = WINDOWS + (learn.GRID if data.get('grid') else ())
    contract = (ENCODER,'896-v1')
    cache = vars(state).setdefault('art_features',{})
    items = sorted(pool|train)
    todo = sum(any((contract,valid[v],b) not in cache for b in windows) for v in items)
    token = uuid4().hex
    state.subject = dict(assisted=True,token=token,revision=revision,keys=keys,groups=groups,
        albums=albums,revisions=revisions,items=items,offset=0,data=data,ids=ids,valid=valid,
        samples=samples,windows=windows,contract=contract,cache=cache,features={},errors=0,family={})
    return dict(token=token,total=len(items),usable=len(pool),todo=todo,
        duplicates=len(valid.keys() & set(ids))-len({valid[v] for v in ids if v in valid}),
        errors=len(set(ids)-valid.keys()),needs=sum(len(samples[k]['needs']) for k in keys),
        conflicts=sum(len(samples[k]['conflicts']) for k in keys))


def encode(db,q,v,boxes):
    row = old.source(db,v)
    if row['sha256']!=q['valid'][v]:
        raise ValueError('内容已变更')
    boxes = list(dict.fromkeys(boxes))
    def key(b):
        return q['contract'],row['sha256'],b
    cache = q['cache']
    missing = [b for b in boxes if key(b) not in cache]
    if missing or v not in q['family']:
        img = frames.decode(row,frames.snapshot(row),first_only=True,edge=896)[0]
        gray = img.convert('L').resize((9,8)).tobytes()
        h = sum((gray[i]>gray[i+1])<<i for i in range(72) if i%9!=8)
        q['family'][v] = h
        if learn.WHOLE in missing:
            x = old.cached_whole(db,v)
            if x is not None:
                cache[key(learn.WHOLE)] = x
                missing.remove(learn.WHOLE)
        if missing:
            if 'encoder' not in q:
                try:
                    q['encoder'] = old.Encoder()
                except Exception:
                    raise ValueError('无法加载本地 SigLIP，请检查模型和内存') from None
            vectors = q['encoder'].encode([crop(img,b) for b in missing])
            for b,x in zip(missing,vectors,strict=True):
                cache[key(b)] = unit(x)
    q['features'].setdefault(v,{}).update({b:cache[key(b)] for b in boxes})
    while len(cache)>12000:
        cache.pop(next(iter(cache)))


def release(q):
    if 'encoder' in q:
        q.pop('encoder').engine.release()


def step(db,q,data):
    start = data['offset']
    if start==q.get('last'):
        return q['response']
    if start!=q['offset'] or start>=len(q['items']):
        raise ValueError('批次已变化')
    for v in q['items'][start:start+16]:
        boxes = list(q['windows'])
        for k in q['keys']:
            if v in q['samples'][k]['positive']:
                boxes.append(q['samples'][k]['positive'][v])
                boxes.extend(map(tuple,q['groups'][k].get('marks',{}).get(str(v),[])))
        try:
            encode(db,q,v,boxes)
        except (OSError,ValueError):
            if 'encoder' not in q and v in q['family']:
                raise
            q['errors']+=1
        q['offset']+=1
    if q['offset']==len(q['items']):
        release(q)
    q['last']=start
    q['response']=dict(offset=q['offset'],errors=q['errors'])
    return q['response']


def decisions(q,votes):
    groups = deepcopy(q['groups'])
    hidden = set()
    for vote in votes:
        k,v,d = vote['album'],vote['version'],vote['decision']
        box = vote.get('box')
        if (k not in q['keys'] or type(v)!=int or v not in q['samples'][k]['pool']
                or v not in q['features'] or (k,v) in hidden
                or d not in ('yes','no','skip','unsure','region')):
            raise ValueError('无效决定或版本')
        if box is not None or d in ('yes','region'):
            if not (isinstance(box,list) and len(box)==4 and all(type(x) in (int,float) for x in box)
                    and 0<=box[0]<box[2]<=1 and 0<=box[1]<box[3]<=1):
                raise ValueError('请在图内画框')
        b = groups[k]
        if d=='region':
            b.setdefault('excluded',[]).append([v,box])
            continue
        hidden.add((k,v))
        if d=='skip':
            continue
        b['unsure'] = sorted(set(b.get('unsure',[]))-{v})
        b[dict(yes='members',no='negative',unsure='unsure')[d]].append(v)
        if d=='yes':
            b.setdefault('boxes',{})[str(v)] = box
    return groups,hidden


def save(db,state,q,data,groups):
    request = data.get('requestId')
    if not isinstance(request,str) or not request or data.get('expected')!=q['revisions']:
        raise ValueError('请求编号或修订不符')
    if 'votes' in q and q['votes']!=data['votes']:
        raise ValueError('请提交完整决定')
    changed = {k:r+1 for k,r in q['revisions'].items() if groups[k]!=q['groups'][k]}
    if not changed:
        raise ValueError('没有待保存的决定')
    review.backup(db,state.folder)
    with db:
        db.execute('BEGIN IMMEDIATE')
        if old.albums(db)!=q['albums'] or scope(db,q['data'],groups)!=(q['ids'],q['valid']):
            raise ValueError('相册或范围已变化')
        for v in {vote['version'] for vote in data['votes']} | {
                int(v) for k in q['keys'] for v in groups[k]['refs'] if int(v) in q['valid']}:
            frames.verify(old.source(db,v))
        db.execute("""CREATE TABLE IF NOT EXISTS subject_batches(
            request TEXT PRIMARY KEY,hash TEXT,votes TEXT,revisions TEXT,undone INTEGER DEFAULT 0)""")
        for k in changed:
            db.execute("UPDATE subject_albums SET previous=body,body=?,revision=revision+1 WHERE id=?",
                       (json.dumps(groups[k]),k))
        db.execute("INSERT INTO subject_batches VALUES(?,?,?,?,0)",
                   (request,digest(data),json.dumps(data['votes']),json.dumps(changed)))
    return dict(revisions=changed)


def rerank(db,q,groups,hidden):
    samples = learn.build_samples(groups,q['valid'],q['ids'])
    cards,notes = {},{}
    for k in q['keys']:
        body = groups[k]
        s = samples[k]
        rows,anchors,negatives = [],[],[]
        representatives = []
        for v in sorted(set(s['positive'])|s['negative']):
            if v not in q['features']:
                continue
            sign = -1 if v in s['negative'] else 1
            boxes = [s['positive'].get(v,learn.WHOLE)]
            if sign==1:
                boxes.extend(map(tuple,body.get('marks',{}).get(str(v),[])))
            if any(b not in q['features'][v] for b in boxes):
                encode(db,q,v,boxes)
            h = q['family'][v]
            family = next((r for r in representatives if (r^h).bit_count()<=4),h)
            if family==h:
                representatives.append(h)
            for box in dict.fromkeys(boxes):
                x = q['features'][v][box]
                rows.append((family,v,sign,x))
                (anchors if sign==1 else negatives).append(x)
        # The immutable preview owns the project, encoder and feature contract.
        signature = (k,q['revisions'][k],q['contract'],digest([body,s['positive'],sorted(s['negative'])]))
        models = q.setdefault('models',{})
        if k not in models or models[k][0]!=signature:
            models[k] = signature,learn.fit_binary(rows)
        model,note = models[k][1]
        notes[k] = note if anchors else '缺少可用正例，请补框或检查参考'
        excluded = [(v,WINDOWS[i]) for v,i in body['regions']] + body.get('excluded',[])
        pool = ((v,b,q['features'][v][b]) for v in s['pool']
                if (k,v) not in hidden and v in q['features'] for b in q['windows']
                if not any(v==u and learn.overlap(b,r)>.55 for u,r in excluded))
        if model:
            hits = learn.aggregate_regions(learn.score_blocks(model,pool))
        else:
            hits = rank(((v,q['valid'][v],b,x) for v,b,x in pool),anchors,negatives)
        for i,(v,b,_) in enumerate(hits):
            cards.setdefault(v,[]).append(dict(album=k,box=b,position=i+1,
                reason='待复核' if v in body.get('unsure',[]) else '多参考相似' if note else '独立岭排序'))
    results = []
    for v,hits in cards.items():
        priority = [h for h in hits if h['position']<=10]
        label = '优先核对' if priority else '证据不足'
        if len(priority)>1:
            label = ('可能同框' if any(learn.overlap(a['box'],b['box'])<.25
                     for a in priority for b in priority) else '证据不足 · 区域重叠')
        results.append(dict(version=v,hits=hits,label=label))
    results.sort(key=lambda c:min(h['position'] for h in c['hits']))
    return dict(results=results,notes=notes)


def handle(db,state,q,data):
    action = data['action']
    if action=='cancel':
        release(q)
        state.subject=None
        return {}
    if old.albums(db)!=q['albums'] or q['contract'][0]!=ENCODER:
        raise ValueError('相册或模型已变化')
    try:
        if action=='step':
            return step(db,q,data)
        if action not in ('rank','save') or q['offset']!=len(q['items']):
            raise ValueError('请先完成分析')
        if scope(db,q['data'],q['groups'])!=(q['ids'],q['valid']):
            raise ValueError('范围已变化')
        for k in q['keys']:
            for v in q['samples'][k]['positive']:
                frames.verify(old.source(db,v))
        groups,hidden = decisions(q,data['votes'])
        if action=='save':
            return save(db,state,q,data,groups)
        try:
            result = rerank(db,q,groups,hidden)
            q['votes']=data['votes']
            return result
        finally:
            release(q)
    except (RuntimeError,MemoryError):
        release(q)
        state.subject=None
        raise ValueError('本地资源不足，请缩小范围或关闭补查') from None
