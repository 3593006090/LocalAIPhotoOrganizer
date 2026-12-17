"""Run local-only inference on project test fixtures. No album configuration."""
import json
import sys
import tempfile
from pathlib import Path
from time import perf_counter

from bench_tag_models import ROOT, samples
from organizer import scan, schemes, storage
from organizer.ai import engine, models
from organizer.web import review


def offline(event, args):
    if event == "socket.connect":
        raise RuntimeError("外部连接被测试阻止")


def benchmark(base):
    src = base/"images"
    src.mkdir()
    samples(src)
    folder = base/"index"
    with storage.database(folder) as db:
        review.upgrade(db, folder)
        review.views(db)
        scan.run(db, scan.plan([src], [], base/"out", folder), progress=lambda _: None)
        for name in schemes.MODELS:
            entry = schemes.change(db, dict(name=name, model=name, labels=[
                dict(name="食物", hint="餐盘里的披萨", exclude="单独出现的动物"),
                dict(name="普通动物", hint="狗", exclude="食物", search=True)]))
            model = models.Models(6656)
            model.torch.cuda.reset_peak_memory_stats()
            start = perf_counter()
            report = engine.execute(db, 1, model, scheme=schemes.freeze(db,entry["id"]), total=4)
            print(name, report["处理情况"], round(perf_counter()-start,2), model.devices,
                  round(model.peak/2**20), [json.loads(r[0])["matches"] for r in db.execute(
                    "SELECT evidence FROM suggestions WHERE run=? ORDER BY version", (report["任务"],))],flush=True)
            assert not report["异常"], report["异常"]
            assert db.execute("SELECT count(*) FROM suggestions WHERE run=?",(report["任务"],)).fetchone()[0]==4


if __name__ == "__main__":
    sys.addaudithook(offline)
    with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
        benchmark(Path(tmp))
