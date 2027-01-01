"""Offline evaluation only. Inputs must be validated instances from one encoder."""
import numpy as np
from .search.vectors import unit


def propose(instances, threshold, conflicts=()):
    """Rows contain instance ID, reviewed work family ID and embedding."""
    if not 0 < threshold <= 1:
        raise ValueError("需要独立校准的阈值")
    if len(instances)>2048:
        raise ValueError("仅支持小规模评估")
    rows = {}
    for key,family,x in sorted(instances,key=lambda r:r[0]):
        if family is not None:
            rows.setdefault(family,(key,unit(x)))
    if len(rows)<2:
        return []
    ids,features = zip(*rows.values())
    if len(set(ids))!=len(ids):
        raise ValueError("实例编号重复")
    matrix = np.stack(features)
    scores = matrix@matrix.T
    np.fill_diagonal(scores,-np.inf)
    denied = {frozenset(pair) for pair in conflicts}
    neighbors = [{int(j) for j in np.argsort(-row,kind="stable")[:10]
                  if row[j]>=threshold and frozenset((ids[i],ids[j])) not in denied}
                 for i,row in enumerate(scores)]
    graph = [{j for j in links if i in neighbors[j]} for i,links in enumerate(neighbors)]
    groups, used = [],set()
    for center in sorted(range(len(ids)),key=lambda i:(-len(graph[i]),ids[i])):
        if center in used:
            continue
        group = [center]
        for j in sorted(graph[center]-used,key=lambda j:(-scores[center,j],ids[j])):
            if all(j in graph[i] for i in group):
                group.append(j)
        if len(group)>1:
            groups.append([ids[i] for i in group])
            used.update(group)
    return groups


def revise(groups, selected, conflicts=()):
    """Move explicitly selected instances to a new draft, leaving singletons visible."""
    chosen = set(selected)
    if not chosen or not chosen.issubset({i for group in groups for i in group}):
        raise ValueError("请选择候选实例")
    if any({a,b}<=chosen for a,b in conflicts):
        raise ValueError("存在否定关系")
    rest = [[i for i in group if i not in chosen] for group in groups]
    return [group for group in rest if group]+[sorted(chosen)]
