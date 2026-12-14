"""Opt-in local HEIC benchmark. Only anonymized copies enter the index."""
import argparse
from pathlib import Path
import tempfile
from time import perf_counter

from PIL import Image,ImageOps

from organizer import metadata,scan,storage
from organizer.validation.sampling import sample,copy_samples,digest
from organizer.ai import frames


def compare(db):
    rows=db.execute("SELECT f.*,v.format,v.width,v.height FROM files f JOIN versions v ON v.id=f.version").fetchall()
    times=[0.0,0.0,0.0]
    equal=0
    for row in rows:
        path=Path(row["path"])
        start=perf_counter()
        with Image.open(path) as im:
            header=metadata.image_exif(im)
            im.load()
            old=ImageOps.exif_transpose(im).convert("RGB")
            old.thumbnail((448,448))
            reference=old.tobytes()
            metadata_equal=header==metadata.image_exif(im) and im.size==(row["width"],row["height"])
        times[0]+=perf_counter()-start
        matches=metadata_equal
        for i in (1,2):
            start=perf_counter()
            frame=frames.read(row)[0]
            times[i]+=perf_counter()-start
            matches=matches and frame.size==old.size and frame.tobytes()==reference
        equal+=matches
    print("metadata and pixels identical",equal,len(rows),"reference/first/repeated seconds",
          [round(t,3) for t in times],flush=True)
    if equal!=len(rows):
        raise ValueError("预览或元数据不一致")


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("source",type=Path)
    args=parser.parse_args()
    root=scan.local(args.source)
    chosen=sample(root,38147,{"heic":24})
    if not chosen:
        raise ValueError("没有 HEIC 样本")
    with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]) as tmp:
        base=Path(tmp)
        src=base/"sample"
        refs=copy_samples(root,chosen,src)
        with storage.database(base/"db") as db:
            for mode,deep in (("fast",False),("incremental",False),("deep",True)):
                cfg=scan.plan([src],[],base/"out",base/"db",deep=deep)
                start=perf_counter()
                result=scan.run(db,cfg,progress=lambda _:None)
                print(mode,round(perf_counter()-start,3),result["counts"],len(result["errors"]),flush=True)
                if result["errors"] or result["total"]!=len(refs):
                    raise ValueError("样本读取异常")
            compare(db)
        matched=sum(digest(p)==sha for p,sha in refs.items())
        print("source match",matched,flush=True)
        if matched!=len(refs):
            raise ValueError("源文件发生变化")


if __name__=="__main__":
    main()
