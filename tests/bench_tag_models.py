"""Offline GPU smoke test with project-local HEIC fixtures and public samples."""
import argparse
from pathlib import Path
import tempfile
from time import perf_counter

from PIL import Image,ImageDraw

from organizer import scan,storage
from organizer.ai import engine,models,tagging
from organizer.web import review

ROOT=Path(__file__).resolve().parents[1]


def samples(root):
    with Image.open(ROOT/"dog.jpg") as dog, Image.open(ROOT/"astronaut.png") as astronaut:
        food=Image.new("RGB",(448,448),"#836146")
        pen=ImageDraw.Draw(food)
        for r,c in [(221,"white"),(194,"#ae572f"),(188,"#e4a464"),(165,"#bd412a"),(157,"#ffd866")]:
            pen.ellipse((224-r,224-r,224+r,224+r),fill=c)
        for x,y in [(160,120),(190,180),(280,140),(120,240),(175,284),(290,300),(322,205),(247,241),(222,345)]:
            pen.ellipse((x-23,y-23,x+23,y+23),fill="#bf3120",outline="#842416",width=3)
        for x,y in [(224,30),(30,224),(88,88),(88,360)]:
            pen.line((x,y,448-x,448-y),fill="#793621",width=3)
        for i,im in enumerate((dog,astronaut,food,food)):
            im.convert("RGB").save(root/f"{i}.HEIC","HEIF",quality=90+i)


def check(base,model_name,only_food):
    root=base/"images"
    root.mkdir()
    samples(root)
    folder=base/"index"
    with storage.database(folder) as db:
        review.upgrade(db,folder)
        review.views(db)
        task=scan.run(db,scan.plan([root],[],base/"out",folder),progress=lambda _:None)["task"]
        assert db.execute("SELECT count(*) FROM versions WHERE format='HEIF'").fetchone()[0]==4
        with db:
            review.manage(db,"create",dict(name="食物"),"test")
        model=models.Models(6656)
        for low in (True,False):
            model.torch.cuda.reset_peak_memory_stats()
            model.peak=0
            events=[]
            begin=perf_counter()
            report=engine.execute(db,task,model,tag_model=model_name,force=True,omit=tagging.BUILTINS if only_food else (),
                                  batch_size=2 if low else 16,low_usage=low,total=4,progress=events.append)
            print(model_name,"serial" if low else "batch",round(perf_counter()-begin,2),"s",
                  "peak MiB",round(model.peak/2**20),"devices",model.devices,flush=True)
            print([e for e in events if "并行" in e],flush=True)
            print(report["处理情况"],flush=True)
            print([(row["name"],[t["name"] for t in review.tags(db,row["version"])])
                   for row in db.execute("SELECT name,version FROM files ORDER BY name")],flush=True)
            assert not report["异常"],report["异常"]


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("model",choices=["siglip","qwen","qwen4"])
    parser.add_argument("--only-food",action="store_true")
    args=parser.parse_args()
    with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
        check(Path(tmp),args.model,args.only_food)
