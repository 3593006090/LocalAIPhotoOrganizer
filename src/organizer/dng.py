"""Read embedded previews when LibRaw cannot decode a DNG sensor stream."""
import io

from PIL import Image, ImageOps
from PIL.TiffImagePlugin import ImageFileDirectory_v2


def values(value):
    if isinstance(value,int):
        return (value,)
    return value if isinstance(value,tuple) else ()


def preview(stream,edge=None):
    stream.seek(0,2)
    length=stream.tell()
    stream.seek(0)
    header=stream.read(8)
    if len(header)!=8 or header[:4] not in (b"II*\0",b"MM\0*"):
        raise ValueError("DNG 文件头无效")
    pending=[ImageFileDirectory_v2(header).next]
    seen=set()
    candidates=set()
    rgb_preview=False
    while pending and len(seen)<32:
        offset=pending.pop()
        if not isinstance(offset,int) or not 8<=offset<length or offset in seen:
            continue
        stream.seek(offset)
        tags=ImageFileDirectory_v2(header)
        tags.load(stream)
        if not seen and 50706 not in tags:
            raise ValueError("缺少 DNG 版本标记")
        if not seen:
            # Some cameras store an uncompressed reduced RGB image in IFD0.
            rgb_preview=(tags.get(254)==1 and tags.get(259,1)==1 and
                         tags.get(262)==2 and tags.get(258)==(8,8,8))
        seen.add(offset)
        pending.append(tags.next)
        pending.extend(values(tags.get(330))[:32])  # SubIFDs
        # JPEGInterchangeFormat, or a complete JPEG in a single strip/tile.
        pairs=[(513,514)]
        if tags.get(259) in (6,7):
            pairs.extend(((273,279),(324,325)))
        for a,b in pairs:
            starts,sizes=values(tags.get(a)),values(tags.get(b))
            if len(starts)==len(sizes)==1:
                start,size=starts[0],sizes[0]
                if (isinstance(start,int) and isinstance(size,int) and
                        8<=start<=length-size and 4<=size<=64*1024*1024):
                    candidates.add((size,start))
    for size,start in sorted(candidates,reverse=True):
        stream.seek(start)
        try:
            with Image.open(io.BytesIO(stream.read(size)),formats=["JPEG"]) as im:
                if edge:
                    im.thumbnail((edge,edge))
                ImageOps.exif_transpose(im,in_place=True)
                return im.convert("RGB")
        except (OSError,ValueError,Image.DecompressionBombError,Image.DecompressionBombWarning):
            continue
    if rgb_preview:
        stream.seek(0)
        with Image.open(stream,formats=["TIFF"]) as im:
            if edge:
                im.thumbnail((edge,edge))
            ImageOps.exif_transpose(im,in_place=True)
            return im.convert("RGB")
    raise ValueError("DNG 无法解码，未找到可读取的内嵌 JPEG 或 RGB 预览")
