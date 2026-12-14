"""Offline assessment of manually labelled decisions, partitioned by source group."""
from collections import defaultdict
from math import floor, isfinite, sqrt


def fit(samples, minimum=30):
    """Samples are (source group, field, raw score, true/false ground truth).
    Fields are class-specific e.g. main:01 or tag:Furry. One vote per group per bin.
    """
    bins=defaultdict(dict)
    groups=set()
    for group,field,score,truth in samples:
        if not group or type(truth) is not bool or not isfinite(score):
            raise ValueError("需要明确人工标注和有效分数")
        groups.add(group)
        values=bins[(field,floor(score))]
        if group in values and values[group]!=truth:
            raise ValueError("同组标注冲突")
        values[group]=truth
    table={}
    for key,values in bins.items():
        n=len(values)
        if n>=minimum:
            p=sum(values.values())/n
            z=1.96
            lower=(p+z*z/(2*n)-z*sqrt(p*(1-p)/n+z*z/(4*n*n)))/(1+z*z/n)
            table[key]=(p,lower,n)
    return groups,table


def evaluate(calibration, samples):
    groups,table=calibration
    counts=defaultdict(lambda:dict(tp=0,fp=0,fn=0,tn=0,review=0))
    for group,field,score,truth in samples:
        if not group or group in groups or type(truth) is not bool:
            raise ValueError("评测集需独立且有人工标注")
        stats=counts[field]
        entry=table.get((field,floor(score)))
        positive=bool(entry and entry[1]>=0.95)
        negative=bool(entry and entry[0]<=0.05 and entry[2]>=100)
        stats["review"]+=int(not (positive or negative))
        stats["tp" if positive and truth else "fp" if positive else "fn" if truth else "tn"]+=1
    for stats in counts.values():
        tp,fp,fn,tn=(stats[k] for k in ("tp","fp","fn","tn"))
        def ratio(a,b):
            return a/b if b else None
        stats.update(precision=ratio(tp,tp+fp),recall=ratio(tp,tp+fn),
                     f1=ratio(2*tp,2*tp+fp+fn),false_positive=ratio(fp,fp+tn),
                     coverage=1-stats["review"]/(tp+fp+tn+fn))
    return dict(counts)
