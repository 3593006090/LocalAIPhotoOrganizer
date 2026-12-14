"""Opt-in offline benchmark. Temporary index, anonymized copies, aggregate output."""
import argparse
import hashlib
import logging
from pathlib import Path
import subprocess
import tempfile
import threading
from time import perf_counter
from unittest.mock import patch

from offline_check import Monitor
from organizer import scan, storage
from organizer.ai import engine, frames, models, repository
from organizer.validation.sampling import sample, digest, copy_samples
from organizer.web import review


def measure(db, batch, low_usage=False):
    start = perf_counter()
    model = models.Models(4608, cpu_threads=2) if low_usage else models.Models(5300)
    print("init seconds", round(perf_counter()-start, 2), flush=True)
    gpu = []
    proc = subprocess.Popen(["nvidia-smi", "--query-gpu=utilization.gpu,memory.used",
                             "--format=csv,noheader,nounits", "-lms", "500"],
                            stdout=subprocess.PIPE, text=True, creationflags=subprocess.CREATE_NO_WINDOW)

    def poll():
        for line in proc.stdout:
            gpu.append(tuple(map(int, line.split(","))))

    reader = threading.Thread(target=poll)
    reader.start()
    times = []

    def timed(fn):
        def wrapper(*args, **kwargs):
            before = perf_counter()
            try:
                return fn(*args, **kwargs)
            finally:
                times.append((fn.__name__, perf_counter()-before))
        return wrapper

    start = perf_counter()
    events = []
    try:
        with Monitor(model), patch.object(frames,"read",timed(frames.read)), \
                patch.object(repository,"save",timed(repository.save)), \
                patch.object(model,"load",timed(model.load)):
            report = engine.execute(db,1,model,batch_size=batch,progress=events.append,
                                    total=repository.image_count(db,1),low_usage=low_usage)
    finally:
        elapsed = perf_counter()-start
        proc.terminate()
        proc.wait()
        reader.join()
        proc.stdout.close()
    print("group batches",sum("张并行" in line for line in events))
    print("wall",round(elapsed,2), "cumulative seconds",
          {key:round(sum(t for name,t in times if name==key),2) for key in ("read","save","load")})
    if gpu:
        print("GPU avg %, board peak MiB",round(sum(v for v,_ in gpu)/len(gpu),1),max(m for _,m in gpu))
    rows = list(map(tuple,db.execute("""SELECT f.path,p.candidate,p.second,t.name,a.decision
        FROM ai_predictions p JOIN files f USING(version)
        LEFT JOIN image_tags a USING(version,pipeline) LEFT JOIN tags t ON t.id=a.tag""")))
    decisions = sorted((Path(path).name,*rest) for path,*rest in rows)
    print("decision digest",hashlib.sha256(repr(decisions).encode()).hexdigest()[:16])
    print(report["处理情况"],report["主类建议"],"errors",len(report["异常"]),
          model.devices,"torch peak MiB",round(model.peak/2**20), "retries",model.format_retries)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("source",type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--batch",type=int,default=4,choices=range(1,17))
    mode.add_argument("--low-usage",action="store_true",help="Use the web low-usage preset")
    args = parser.parse_args()
    logging.disable(logging.WARNING)
    root = scan.local(args.source)
    chosen = sample(root,81214,{"jpg":40,"png":34,"gif":6,"webp":10,"heic":10})
    with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]) as tmp:
        base = Path(tmp)
        src = base/"test"
        fingerprints = copy_samples(root,chosen,src)
        with storage.database(base/"db") as db:
            review.upgrade(db,base/"db")
            review.views(db)
            result = scan.run(db,scan.plan([src],[],base/"target",base/"db"),progress=lambda _:None)
            print("scan",result["counts"],flush=True)
            measure(db,2 if args.low_usage else args.batch,args.low_usage)
        print("source match",sum(digest(p)==sha for p,sha in fingerprints.items()),len(chosen))


if __name__=="__main__":
    main()
