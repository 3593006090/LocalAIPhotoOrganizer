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
