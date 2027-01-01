"""Decoder worker. Never writes a preview or returns GPS."""
import io
import warnings

import exifread
import pillow_heif
import rawpy
from PIL import Image

from . import dng

pillow_heif.register_heif_opener()
RAW = {".cr2", ".cr3", ".nef", ".arw", ".dng", ".raf", ".orf", ".rw2", ".pef", ".srw"}
warnings.simplefilter("error", Image.DecompressionBombWarning)


def raw_exif(path):
    with path.open("rb") as stream:
        fields = exifread.process_file(stream, details=False, extract_thumbnail=False)
    labels = ["Image Make", "Image Model", "EXIF LensModel", "Image Orientation",
              "EXIF DateTimeOriginal", "EXIF OffsetTimeOriginal"]
    values = [str(fields[k]) if k in fields else None for k in labels]
    if values[3]:
        values[3] = int(fields[labels[3]].values[0])
    return values


def image_exif(im):
    fields = im.getexif()
    sub = fields.get_ifd(34665) if 34665 in fields else {}
    return [fields.get(271), fields.get(272), sub.get(42036, fields.get(42036)),
            im.info.get("original_orientation") or fields.get(274),
            sub.get(36867, fields.get(36867)), sub.get(36881, fields.get(36881))]


def raw_preview(raw):
    try:
        thumb = raw.extract_thumb()
        if thumb.format == rawpy.ThumbFormat.JPEG:
            with Image.open(io.BytesIO(thumb.data)) as im:
                im.load()
            return "embedded-jpeg"
    except (rawpy.LibRawError, OSError, ValueError):
        pass
    raw.postprocess(half_size=True)
    return "libraw"


def read(path,full_heif=True):
    frames, preview, warning = [], None, None
    if path.suffix.lower() in RAW:
        fmt = "RAW"
        try:
            with rawpy.imread(str(path)) as raw:
                width, height = raw.sizes.width, raw.sizes.height
                preview = raw_preview(raw)
        except (rawpy.LibRawError, OSError, ValueError):
            if path.suffix.lower() != ".dng":
                raise
            with path.open("rb") as stream, dng.preview(stream) as im:
                width, height = im.size
                preview = "dng-jpeg"
        try:
            fields = raw_exif(path)
        except Exception as exc:
            warning = str(exc)
    else:
        with Image.open(path) as im:
            fmt, (width, height) = im.format, im.size
            if fmt not in ("JPEG", "MPO", "BMP", "PNG", "WEBP", "GIF", "HEIF"):
                raise ValueError(f"不支持的格式 {fmt}")
            # HEIF exposes dimensions and EXIF without decompressing the primary image.
            # Pillow-Heif's verify() is a no-op, so full checks explicitly load pixels.
            if fmt!="HEIF" or full_heif:
                im.load()
            try:
                with warnings.catch_warnings(record=True) as notices:
                    warnings.simplefilter("always", UserWarning)
                    fields = image_exif(im)
                if any("corrupt" in str(w.message).lower() or "truncated" in str(w.message).lower()
                       for w in notices):
                    warning = "EXIF 字段损坏"
            except Exception as exc:
                warning = str(exc)
            if fmt == "GIF":
                frames = [0, im.n_frames // 2, im.n_frames - 1]
                for index in frames:
                    im.seek(index)
                    im.convert("RGB").load()
    if warning is not None:
        fields = [None] * 6
    fields = [str(v)[:512] if v is not None else None for v in fields]
    status = "error" if warning is not None else ("ok" if any(fields) else "absent")
    return (fmt, width, height, frames, preview), fields + [status], warning
