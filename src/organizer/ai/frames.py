"""Decode only a hash-verified local snapshot of the indexed version."""
import hashlib
import io

import rawpy
from PIL import Image, ImageOps

from .. import scan


def check(row):
    path=scan.local(row["path"])
    if not scan.index.matches(row,path,scan.signature(path)):
        raise ValueError("文件属性变化，请重新扫描")
    return path


def snapshot(row):
    path=check(row)
    payload=path.read_bytes()
    if hashlib.sha256(payload).hexdigest()!=row["sha256"]:
        raise ValueError("文件内容变化，请重新扫描")
    check(row)
    return payload


def read(row):
    stream=io.BytesIO(snapshot(row))
    if row["format"]=="RAW":
        with rawpy.imread(stream) as raw:
            if row["preview"]=="embedded-jpeg":
                stream=io.BytesIO(raw.extract_thumb().data)
            else:
                im=Image.fromarray(raw.postprocess(half_size=True))
                im.thumbnail((448,448))
                return [im]
    with Image.open(stream) as im:
        indices=[0] if im.format!="GIF" else [0,im.n_frames//2,im.n_frames-1]
        result=[]
        for i in indices:
            im.seek(i)
            frame=ImageOps.exif_transpose(im).convert("RGB")
            frame.thumbnail((448,448))
            result.append(frame)
        return result
