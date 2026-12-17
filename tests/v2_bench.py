"""Repeatable offline throughput check, deliberately not an accuracy benchmark."""
import shutil
import tempfile
from pathlib import Path
from time import perf_counter

import offline_check
from bench_tag_models import ROOT, samples
from organizer import schemes, scan, storage
from organizer.web import review
from organizer.ai import engine, models, frames, repository


def measure(base):
    src, folder = base/"src", base/"index"
    src.mkdir()
    samples(src)
    from PIL import Image
    for i in range(4,100):
        shutil.copyfile(src/f"{i%4}.HEIC", src/f"{i}.HEIC")
    # Include low-detail inputs to exercise the second pass.
    for i in range(90,100):
        Image.new("RGB",(256,256),(i,128,42)).save(src/f"{i}.HEIC","HEIF")
    with storage.database(folder) as db:
        review.upgrade(db,folder)
        review.views(db)
        start=perf_counter()
        scan.run(db,scan.plan([src],[],base/"out",folder),progress=lambda _:None)
        print("scan s",round(perf_counter()-start,2))
        start=perf_counter()
        for row in repository.images(db,1):
            frames.read(row)
        print("decode s",round(perf_counter()-start,2))
        entry=schemes.change(db,dict(name="性能",model="siglip",labels=[
            dict(name="食物",hint="餐盘里的披萨",exclude="单独出现的动物"),
            dict(name="普通动物",hint="狗",exclude="食物",search=True)]))
        model=models.Models(6656)
        print("CUDA",model.torch.cuda.get_device_name(),model.torch.version.cuda)
        model.torch.cuda.reset_peak_memory_stats()
        start=perf_counter()
        with offline_check.Monitor(model):
            result=engine.execute(db,1,model,batch_size=16,scheme=schemes.freeze(db,entry["id"]),
                                  total=100,progress=lambda _:None)
        elapsed=perf_counter()-start
        print("total AI s",round(elapsed,2),"per min",round(6000/elapsed,1),
              "peak MiB",round(model.peak/2**20),"second",
              db.execute("SELECT count(*) FROM ai_predictions WHERE second IS NOT NULL").fetchone()[0])
        print(result["处理情况"])
        assert not result["异常"] and not offline_check.blocked
        assert db.execute("SELECT count(*) FROM suggestions").fetchone()[0]==100


if __name__=="__main__":
    with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
        measure(Path(tmp))
