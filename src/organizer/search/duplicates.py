"""Read-only duplicate review. Scores are similarities to the first group member."""
from collections import defaultdict
from functools import lru_cache
import logging
from time import monotonic

import numpy as np
from PIL import Image

from ..ai import frames
from .vectors import ENCODER,unit


def fingerprint(images):
    # DCT low-frequency fingerprint plus a small colour sample rejects flat colour collisions.
    basis=np.cos(np.pi/32*np.outer(np.arange(8),np.arange(32)+0.5))
    pixels=np.mean([np.asarray(im.resize((32,32),Image.Resampling.LANCZOS),dtype=np.float32)
                    for im in images],axis=0)
    dct=basis@(pixels@np.array([.299,.587,.114]))@basis.T
    values=np.round(dct.ravel()[1:],4)
    bits=np.packbits(values>np.median(values))
    patch=pixels.reshape(8,4,8,4,3).mean(axis=(1,3))
    return int.from_bytes(bits.tobytes(),"big"),patch


def near_groups(db,unique,progress):
    @lru_cache(maxsize=512)
    def vector(version):
        row=db.execute("SELECT vector FROM features WHERE version=? AND encoder=?",(version,ENCODER)).fetchone()
        if not row:
            return None
        try:
            return unit(np.frombuffer(row[0],dtype="<f4"))
        except ValueError:
            return None

    hashes=np.array([r[1] for r in unique],dtype=np.uint64)
    claimed=np.zeros(len(unique),dtype=bool)
    groups=[]
    for i,(anchor,_,patch) in enumerate(unique):
        if i%100==0:
            progress(f"正在比对相似图片 {i+1}/{len(unique)} · {anchor['name']}")
        if claimed[i]:
            continue
        members=[dict(anchor,score=1.0,method="参照图")]
        distances=np.bitwise_count(hashes[i+1:]^hashes[i])
        for relative in np.flatnonzero((distances<=18)&~claimed[i+1:]):
            j=int(relative)+i+1
            other,_,sample=unique[j]
            diff=float(np.abs(patch-sample).mean())
            if diff>38:
                continue
            distance=int(distances[relative])
            score=1-distance/63
            method="感知哈希"
            if distance>9 or diff>23:
                a,b=vector(anchor["version"]),vector(other["version"])
                if a is None or b is None or a.shape!=b.shape:
                    continue
                cosine=float(a@b)
                if cosine<0.93:
                    continue
                score=min(1.,cosine)
                method="图像向量"
            claimed[j]=True
            members.append(dict(other,score=round(score,5),method=method))
        if len(members)>1:
            groups.append({"kind":"视觉近似","items":members})
    return groups


def detect(db,progress=lambda _:None):
    where=" FROM library WHERE status IN ('pending','confirmed')"
    total=db.execute("SELECT count(*)"+where).fetchone()[0]
    batches=defaultdict(list)
    failures=[]
    unique=[]
    last=None
    for i,row in enumerate(db.execute("SELECT *"+where+" ORDER BY version")):
        if i%10==0 or last is None or monotonic()-last>=0.6:
            last=monotonic()
            progress(f"正在核对文件内容和图片特征 {i+1}/{total} · {row['name']}")
        record={key:row[key] for key in ("version","name","original_path","path","width","height","size","sha256")}
        digest=row["sha256"]
        try:
            if digest in batches:
                frames.snapshot(row)
            else:
                bits,patch=fingerprint(frames.read(row))
                unique.append((record,bits,patch))
            batches[digest].append(dict(record,score=1.,method="SHA-256"))
        except Exception as exc:
            logging.warning("重复检查跳过 %s %s",row["version"],exc)
            failures.append(dict(path=row["path"],reason=str(exc)))
    exact=[{"kind":"完全重复","items":items} for items in batches.values() if len(items)>1]
    progress(f"已检查 {total} 张，找到 {len(exact)} 组完全重复图片 · 接下来比对相似图片")
    near=near_groups(db,unique,progress)
    return dict(groups=exact+near,exact=len(exact),near=len(near),total=total,errors=failures)
