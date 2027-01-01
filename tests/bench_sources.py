"""Synthetic rule regression only. No real files or model weights."""
from collections import Counter
from time import perf_counter

from organizer import schemes
from organizer.ai import candidates
from test_ai import scores


def compare():
    roles = ["实拍","插画","截图"]
    labels = [dict(id=i,name=n,path=n) for i,n in enumerate(["照片","插画","截图"])]
    modes = {mode:candidates.Candidates(dict(model="siglip",labels=labels,sourceMode=mode,
             roles={str(i):r for i,r in enumerate(roles)})) for mode in ("visual","legacy","assist")}
    for meta,fields in (("missing",{}),("absent",dict(status="absent")),("error",dict(status="error")),
                        ("partial",dict(status="ok",orientation=1)),("weak",dict(status="ok",model="M")),
                        ("strong",dict(status="ok",model="M",capture_time="2025:01:01 10:00:00"))):
        for truth in labels:
            totals = {mode:Counter() for mode in modes}
            for margin in (-9.2,-8.7,-8.4,-6):
                row = dict(dict(width=28,height=48,name="Screenshot.png" if truth["id"]==2 else "",
                                model=None,make=None,capture_time=None),**fields)
                for mode,sel in modes.items():
                    values = scores()+[x for n in sel.names for x in
                             [margin if n==truth["name"] else -12]*2]
                    start=perf_counter()
                    ev=sel.suggest([values],row,False)
                    if ev.get("needsTags"):
                        sel.refine(ev,{truth["name"]})
                    result=candidates.result(ev,None)
                    best=schemes.recommend(labels,result["matches"])
                    hit=bool(best and best["id"]==truth["id"])
                    if mode=="visual":
                        baseline=hit
                    totals[mode].update(samples=1,errors=int(not hit),hits=int(hit),
                        corrected=int(hit and not baseline),regressed=int(not hit and baseline),
                        review=int(result["low"] or result["conflict"]),
                        micros=round((perf_counter()-start)*1e6))
            for mode,metrics in totals.items():
                yield meta,roles[truth["id"]],mode,metrics


if __name__=="__main__":
    print("模拟分层 / 画面 / 模式 / 样本、错误、首选命中、纠正、改错、复核、微秒")
    for meta,role,mode,metrics in compare():
        print(meta,role,mode,*metrics.values())
