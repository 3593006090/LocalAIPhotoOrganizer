"""Local, version-scoped retrieval. No inferred membership."""
from itertools import batched
import numpy as np
from .search.vectors import unit


def freeze(rows, selected, kind, excluded=()):
    allowed = set(selected).difference(excluded)
    return tuple(dict.fromkeys((v, sha) for v, sha, media, online in rows
                               if online and media == kind and kind and v in allowed))


def agreement(scores):
    """Keep a strong single view competitive, reward support from another view."""
    scores = np.asarray(scores)
    if scores.shape[-1] == 1:
        return scores[...,0]
    top = np.partition(scores,-2,axis=-1)[...,-2:]
    # Cap the adjustment when a deliberate side/back view looks very different.
    return top[...,1] - .16*np.minimum(.45,top[...,1]-top[...,0])


def rank(rows, refs, negative=(), denied=(), block=512, enhance=None):
    """Multi-view cosine per work, penalized by nearest explicit counterexample."""
    positives = [unit(x) for x in refs]
    if not positives:
        return []
    anchors = np.stack(positives)
    negatives = [unit(x) for x in negative]
    best = {}
    for batch in batched(rows, block):
        valid = []
        for v, sha, region, x in batch:
            if (v, region) in denied:
                continue
            try:
                z = unit(x)
            except (ValueError, TypeError):
                continue
            if z.shape == positives[0].shape:
                valid.append((v, sha, region, z))
        if not valid:
            continue
        matrix = np.stack([row[-1] for row in valid])
        scores = agreement(matrix @ anchors.T)
        if enhance:
            scores = np.array([enhance(v,k,vec) for v,_,k,vec in valid])
        if negatives:
            scores -= .25 * np.maximum(0, (matrix @ np.stack(negatives).T).max(axis=1))
        for (v, sha, region, _), score in zip(valid, scores):
            if score > 0 and (sha not in best or score > best[sha][2]):
                best[sha] = (v, region, float(score))
    return sorted(best.values(), key=lambda item: (-item[2], item[0]))
