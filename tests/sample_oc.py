"""Opt-in local smoke test. No filenames or thumbnails in the printed results."""
import argparse
from collections import Counter
import logging
from pathlib import Path
from organizer.validation.sampling import sample,digest,copy_samples,QUOTA
import tempfile
import time

from offline_check import Monitor
from organizer import storage,scan
from organizer.ai import engine,models
from organizer.web import review
from organizer.oc import cluster,service

ROOT=Path(__file__).resolve().parents[1]


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("source",type=Path)
    parser.add_argument("--seed",type=int,default=12142026)
    parser.add_argument("--stage8",action="store_true")
    args=parser.parse_args()
    logging.disable(logging.WARNING)
    root=scan.local(args.source)
    if args.stage8:
        from sample_stats import analyze
        chosen=sample(root,args.seed,QUOTA)
    else:
        chosen=sample(root,args.seed)
    if not chosen:
        raise ValueError("No supported images in selected directory")
    with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
        base=Path(tmp)
        src=base/"test"
        fingerprints=copy_samples(root,chosen,src)
        print("sample",len(chosen),dict(Counter(p.suffix.lower() for p in chosen)),
              "empty",sum(p.stat().st_size==0 for p in src.iterdir()),flush=True)
        with storage.database(base/"db") as db:
            review.upgrade(db,base/"db")
            review.views(db)
            start=time.monotonic()
            result=scan.run(db,scan.plan([src],[],base/"target",base/"db"),progress=lambda _:None)
            print("scan",result["counts"],"errors",len(result["errors"]),round(time.monotonic()-start,2),flush=True)
            start=time.monotonic()
            model=models.Models(5300)
            with Monitor(model):
                report=engine.execute(db,1,model,batch_size=4,progress=lambda _:None)
            print("AI",report["处理情况"],report["主类建议"],"errors",len(report["异常"]),
                  round(time.monotonic()-start,2),model.devices,round(model.peak/2**20),flush=True)
            print("second",db.execute("SELECT count(second) FROM ai_predictions").fetchone()[0],
                  "format retries",model.format_retries)
            if args.stage8:
                analyze(db)
            print("Furry",dict(db.execute("SELECT decision,count(*) FROM image_tags a JOIN tags t ON a.tag=t.id WHERE t.name='Furry' GROUP BY decision")))
            for mode in cluster.THRESHOLDS:
                panel=service.panel(db,mode)
                groups=panel["candidates"]
                print(mode,"eligible",panel["total"],"groups",len(groups),
                      "sizes",[(len(g["ids"]),g["distinct"]) for g in groups],
                      "loose",len(panel["loose"]),"confirmed",len(panel["groups"]),flush=True)
        matched=sum(digest(p)==sha for p,sha in fingerprints.items())
        print("source match",matched,flush=True)
        if matched!=len(chosen):
            raise ValueError("源文件校验不一致")


if __name__=="__main__":
    main()
