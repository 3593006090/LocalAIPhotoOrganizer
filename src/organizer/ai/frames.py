"""Decode only a hash-verified local snapshot of the indexed version."""
import hashlib
import io
from collections import OrderedDict
from threading import Lock

import rawpy
from PIL import Image, ImageOps

from .. import dng, scan

# At most 64 RGB previews of 448 x 448 (under 37 MiB). Never store EXIF or full images.
_heif_previews=OrderedDict()
_cache_lock=Lock()


def clear_previews():
    with _cache_lock:
        _heif_previews.clear()


def _heif_frame(stream,digest,edge=448):
    with _cache_lock:
        saved=_heif_previews.get(digest) if edge==448 else None
        if saved is not None:
            _heif_previews.move_to_end(digest)
    if saved is None:
        with Image.open(stream,formats=["HEIF"]) as im:
            # Decode the primary pixels even when an embedded thumbnail exists.
            im.load()
            ImageOps.exif_transpose(im,in_place=True)
            frame=im if im.mode=="RGB" else im.convert("RGB")
            frame.thumbnail((edge,edge))
            if edge!=448:
                return frame.copy()
            saved=(frame.size,frame.tobytes())
        with _cache_lock:
            _heif_previews[digest]=saved
            if len(_heif_previews)>64:
                _heif_previews.popitem(last=False)
    return Image.frombytes("RGB",*saved)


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


def verify(row):
    """Verify a cached result without retaining the original file in RAM."""
    with check(row).open("rb") as stream:
        if hashlib.file_digest(stream,"sha256").hexdigest()!=row["sha256"]:
            raise ValueError("文件内容变化，请重新扫描")
    check(row)


def read(row):
    return decode(row,snapshot(row))


def decode(row,payload,*,first_only=False,edge=448):
    """Decode an already verified snapshot. Gallery previews need only the first frame."""
    stream=io.BytesIO(payload)
    if row["format"] in ("HEIF","HEIC"):
        try:
            return [_heif_frame(stream,row["sha256"],edge)]
        except (ValueError,OSError) as exc:
            raise OSError(f"HEIC / HEIF 主图解码失败，请检查文件完整性与编码支持。{exc}") from exc
    if row["format"]=="RAW":
        if row["preview"]=="dng-jpeg":
            return [dng.preview(stream,edge)]
        try:
            with rawpy.imread(stream) as raw:
                if row["preview"]=="embedded-jpeg":
                    with Image.open(io.BytesIO(raw.extract_thumb().data)) as thumb:
                        im=ImageOps.exif_transpose(thumb).convert("RGB")
                else:
                    im=Image.fromarray(raw.postprocess(half_size=True))
                im.thumbnail((edge,edge))
                return [im]
        except (rawpy.LibRawError,OSError,ValueError):
            if not row["path"].lower().endswith(".dng"):
                raise
            return [dng.preview(stream,edge)]
    with Image.open(stream) as im:
        if first_only and im.format=="JPEG":
            # Let Pillow request a scaled JPEG decode before loading or rotating pixels.
            # Keep full-resolution preprocessing unchanged for model inputs.
            im.thumbnail((edge,edge))
            return [ImageOps.exif_transpose(im).convert("RGB")]
        indices=[0] if first_only or im.format!="GIF" else [0,im.n_frames//2,im.n_frames-1]
        result=[]
        for i in indices:
            im.seek(i)
            frame=ImageOps.exif_transpose(im).convert("RGB")
            frame.thumbnail((edge,edge))
            result.append(frame)
        return result
