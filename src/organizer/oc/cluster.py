"""Bounded-memory visual grouping. Only humans assign character identities."""
import numpy as np

from ..search.vectors import unit

THRESHOLDS={"strict":0.91,"normal":0.83,"wide":0.76}


def representative(ids,vectors):
    center=np.mean([vectors[i] for i in ids],axis=0)
    return max(ids,key=lambda i:float(vectors[i]@center))


def discover(vectors,remaining,reference,mode="normal"):
    threshold=THRESHOLDS[mode]
    if not remaining:
        return [],{}
    ids=sorted(remaining)
    matrix=np.stack([vectors[i] for i in ids])
    suggestions={}
    # Reference matches stay outside confirmed groups until explicitly accepted.
    best=np.full(len(ids),-2.,dtype=np.float32)
    owner=np.zeros(len(ids),dtype=np.int64)
    for group,versions in reference.items():
        if not versions:
            continue
        for i in versions:
            scores=matrix@vectors[i]
            mask=scores>best
            best[mask]=scores[mask]
            owner[mask]=group
    for pos in np.flatnonzero(best>=threshold):
        suggestions[ids[pos]]=(int(owner[pos]),round(float(best[pos]),4))
    # Every member must be close to the seed. Avoid linking long chains by transitivity.
    groups=[]
    free=np.ones(len(ids),dtype=bool)
    for pos in range(len(ids)):
        if not free[pos]:
            continue
        scores=matrix@matrix[pos]
        members=np.flatnonzero(free & (scores>=threshold))
        if len(members)<2:
            continue
        center=unit(matrix[members].mean(axis=0))
        rep=int(members[np.argmax(matrix[members]@center)])
        ranked=matrix[members]@matrix[rep]
        chosen=members[ranked>=threshold]
        if len(chosen)<2:
            continue
        free[chosen]=False
        groups.append([ids[i] for i in chosen])
    return sorted(groups,key=len,reverse=True),suggestions
