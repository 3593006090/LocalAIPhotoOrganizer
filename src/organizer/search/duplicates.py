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
    from ..organize.rejections import marked_ids
    skip=marked_ids(db)
    if skip:
        where+=" AND version NOT IN ("+",".join(map(str,skip))+")"
    total=db.execute("SELECT count(*)"+where).fetchone()[0]
    batches=defaultdict(list)
    failures=[]
    unique=[]
    last=None
    for i,row in enumerate(db.execute("SELECT *"+where+" ORDER BY version")):
        if i%10==0 or last is None or monotonic()-last>=0.6:
            last=monotonic()
            progress(f"正在核对文件内容和图片特征 {i+1}/{total} · {row['name']}")
        record={key:row[key] for key in ("version","name","original_path","path","width","height","size","sha256","capture_time","ctime_ns","mtime_ns","identity")}
        from datetime import datetime
        from .dates import date_info
        day,source=date_info(row["capture_time"],row["ctime_ns"],row["mtime_ns"])
        record["when"]=(day+" "+row["capture_time"][11:19] if source=="拍摄时间" else
                        datetime.fromtimestamp((row["ctime_ns"] or row["mtime_ns"] or 0)/1e9).isoformat(" "))
        record["source"]=source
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
    import secrets
    return dict(token=secrets.token_hex(16),groups=exact+near,exact=len(exact),near=len(near),total=total,errors=failures)


def best(items,rule):
    def quality(i):
        return (i["width"] or 0)*(i["height"] or 0),i["size"]
    if rule in ("old","new"):
        return (min if rule=="old" else max)(items,key=lambda i:i["when"])
    if rule=="size":
        return max(items,key=lambda i:(i["size"],quality(i)))
    if rule!="pixels":
        raise ValueError("未知保留规则")
    return max(items,key=quality)


def choose(db,folder,result,data):
    from pathlib import Path
    from .. import projects,storage
    from ..organize import rejections as reject,winfiles
    from ..web import review
    if not result or result["token"]!=data.get("token"):
        raise ValueError("检测结果已更新，请重新打开")
    state=reject.queue(folder)
    records=state["marks"]
    links=state.setdefault("keepers",{})
    protected={v["version"] for v in links.values()}
    groups=result["groups"]
    batch=data.get("allExact") is True
    if not batch:
        n=data.get("group")
        if type(n)!=int or not 0<=n<len(groups):
            raise ValueError("无效分组")
        groups=[groups[n]]
    count=0
    for group in groups:
        items=group["items"]
        if batch and group["kind"]!="完全重复":
            continue
        if any(str(i["version"]) in records for i in items):
            if batch:
                continue
            raise ValueError("本组已有待删除图片，请重新检查")
        keep=best(items,data["rule"])["version"] if batch else data.get("keep")
        if keep not in [i["version"] for i in items]:
            raise ValueError("请选择本组的一张保留图")
        if any(i["version"] in protected and i["version"]!=keep for i in items):
            raise ValueError("本组包含其他组的保留图，请先清理待删除副本")
        for i in items:
            row=review.item(db,i["version"])
            if row["status"] not in ("pending","confirmed") or reject.entry(row)!=reject.entry(i):
                raise ValueError("文件信息已变化，请重新检测")
            with winfiles.locked(Path(row["path"]),reject.entry(row)["signature"],row["sha256"]):
                pass
            if i["version"]==keep:
                keeper=reject.entry(row)
        for i in items:
            if i["version"]!=keep:
                key=str(i["version"])
                records[key]=reject.entry(i)
                links[key]=keeper
                count+=1
    if not count:
        raise ValueError("没有尚未处理的完全重复组")
    projects.write_state(storage.internal_file(folder,"lpo-rejections.json"),state)
    return dict(count=count)
