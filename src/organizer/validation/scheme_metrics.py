"""Offline evaluation against a separately collected, exhaustive multi-label key."""
import argparse
import json
from pathlib import Path

from .. import storage
from ..ai.rules import BUILTIN_TAGS, CLASSES


def evaluate(db,run,truth):
    config=json.loads(db.execute("SELECT config FROM ai_runs WHERE id=?",(run,)).fetchone()[0])
    scheme=config["scheme"]
    names={t["name"] for t in scheme["labels"]}
    builtins=BUILTIN_TAGS|{v[0] for v in CLASSES.values()}
    samples={}
    failed=0
    for digest,raw in db.execute("""SELECT v.sha256,s.evidence FROM suggestions s
                JOIN versions v ON v.id=s.version WHERE s.run=? ORDER BY v.id""",(run,)):
        if digest not in truth or digest in samples:
            continue
        ev=json.loads(raw)
        if ev.get("history"):
            raise ValueError("历史导入不能用于评估 AI")
        if ev.get("error"):
            failed+=1
            continue
        answer=truth[digest]
        if not isinstance(answer,list) or not all(isinstance(n,str) for n in answer):
            raise ValueError("每个文件摘要必须对应完整的人工真值标签列表")
        samples[digest]=(set(answer),set(ev["matches"]),set(ev["extras"]))
    metrics={}
    for name in sorted(names|{"Furry"}):
        n=len(samples)
        pairs=[(name in a,name in (m if name in names else e)) for a,m,e in samples.values()]
        actual=sum(a for a,_ in pairs)
        suggested=sum(b for _,b in pairs)
        hits=sum(a and b for a,b in pairs)
        metrics[name]=dict(kind="内置" if name in builtins else "自定义",
            source="方案" if name in names else "额外",n=n,actual=actual,suggested=suggested,
            precision=hits/suggested if suggested else None,recall=hits/actual if actual else None,
            f1=2*hits/(actual+suggested) if actual+suggested else None,
            miss=(actual-hits)/actual if actual else None,
            false_positive=(suggested-hits)/(n-actual) if n>actual else None,
            coverage=suggested/n if n else None)
    coverage=sum(bool(m) for _,m,_ in samples.values())/len(samples) if samples else None
    return dict(scheme=scheme["name"],revision=scheme["revision"],model=scheme["model"],
                pipeline=config.get("modelVersion"),count=len(samples),failures=failed,
                coverage=coverage,no_match=1-coverage if samples else None,labels=metrics)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description="独立人工真值对照，未回答样本不计分")
    parser.add_argument("folder",type=Path)
    parser.add_argument("run",type=int)
    parser.add_argument("truth",type=Path)
    args=parser.parse_args()
    with storage.reader(args.folder.resolve()) as db:
        print(json.dumps(evaluate(db,args.run,json.loads(args.truth.read_text(encoding="utf-8-sig"))),
                         ensure_ascii=False,indent=2))
