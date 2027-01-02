"""Independent illustration evidence. All IDs belong to one project."""
from collections import Counter

WHOLE = (0, 0, 1, 1)


def build_samples(groups, valid, selected):
    """valid maps verified, typed versions to content digests."""
    owners = Counter()
    for body in groups.values():
        owners.update({valid[v] for v in set(body.get('members', ())) |
                       set(map(int, body.get('refs', {}))) if v in valid})
    result = {}
    for key, body in groups.items():
        boxes = {int(v):tuple(b) for v,b in
                 {**body.get('refs', {}), **body.get('boxes', {})}.items()}
        pos = (set(body.get('members', ())) | set(map(int, body.get('refs', {})))) & valid.keys()
        neg = set(body.get('negative', ())) & valid.keys()
        conflicts = {valid[v] for v in pos} & {valid[v] for v in neg}
        seen = {valid[v] for v in pos | neg}
        pool = []
        for v in selected:
            if v in valid and valid[v] not in seen:
                seen.add(valid[v])
                pool.append(v)
        needs, positive = set(), {}
        used = set()
        for v in sorted(pos, key=lambda v:(boxes.get(v, WHOLE)==WHOLE,v)):
            sha = valid[v]
            if sha in conflicts or sha in used:
                continue
            box = boxes.get(v, WHOLE)
            if owners[sha] > 1 and box == WHOLE:
                needs.add(v)
                continue
            positive[v] = box
            used.add(sha)
        negative = {valid[v]:v for v in sorted(neg) if valid[v] not in conflicts}
        result[key] = dict(positive=positive, negative=set(negative.values()),
                           needs=needs, pool=pool, conflicts=conflicts)
    return result


from itertools import batched
import numpy as np
from .search.vectors import unit

GRID = tuple((x,y,x+.46,y+.46) for x in (0,.27,.54) for y in (0,.27,.54))


def fit_binary(rows, dual=None):
    """Rows are (family, work, sign, feature) from one encoder contract."""
    families = {s:{f for f,_,y,_ in rows if y==s} for s in (-1,1)}
    if len({np.shape(x) for _,_,_,x in rows}) > 1:
        return None, "特征维度不一致，沿用多参考排序"
    if min(map(len,families.values())) < 3:
        return None, '正负作品族各需至少三组，沿用多参考排序'
    works = Counter((s,f) for s,f,v in {(s,f,v) for f,v,s,_ in rows})
    count = Counter((s,f,v) for f,v,s,_ in rows)
    n = len(rows)
    try:
        w = np.array([n/(2*len(families[s])*works[s,f]*count[s,f,v]) for f,v,s,_ in rows])
        y = np.array([s for _,_,s,_ in rows])
        mu = sum(weight*unit(row[-1],dtype=float) for weight,row in zip(w,rows))/n
        def centered(batch):
            return np.stack([unit(row[-1],dtype=float) for row in batch])-mu
        if dual if dual is not None else n <= len(mu):
            z = centered(rows)
            beta = z.T @ np.linalg.solve(z @ z.T + np.diag(1/w), y)
        else:
            lhs, rhs = np.eye(len(mu)), np.zeros_like(mu)
            for i in range(0,n,256):
                z = centered(rows[i:i+256])
                zw = z.T*w[i:i+256]
                lhs += zw @ z
                rhs += zw @ y[i:i+256]
            beta = np.linalg.solve(lhs,rhs)
        if np.isfinite(beta).all() and np.linalg.norm(beta)>1e-12:
            return (mu,beta), ''
    except (ValueError, MemoryError, np.linalg.LinAlgError, FloatingPointError):
        pass
    return None, '特征或求解异常，沿用多参考排序'


def score_blocks(model, rows):
    mu,beta = model
    for batch in batched(rows,512):
        valid = []
        for v,k,x in batch:
            try:
                z = unit(x,dtype=float)
            except ValueError:
                continue
            if z.shape == mu.shape:
                valid.append((v,k,z))
        if valid:
            scores = (np.stack([z for _,_,z in valid])-mu) @ beta
            for (v,k,_),score in zip(valid,scores):
                yield v,k,float(score)


def aggregate_regions(scores):
    best = {}
    for v,k,s in scores:
        if np.isfinite(s) and (v not in best or best[v][2]<s):
            best[v] = (v,k,s)
    return sorted(best.values(),key=lambda r:(-r[2],r[0]))


def overlap(a,b):
    def area(box):
        x,y,r,t = box
        return max(0,r-x)*max(0,t-y)
    common = area((max(a[0],b[0]),max(a[1],b[1]),min(a[2],b[2]),min(a[3],b[3])))
    return common / (area(a)+area(b)-common)
