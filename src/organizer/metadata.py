"""Decoder worker. Never writes a preview or returns GPS."""
import io
import warnings

import exifread
import pillow_heif
import rawpy
from PIL import Image, ImageOps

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
        try:
            orientation = int(fields[labels[3]].values[0])
            values[3] = orientation if 1 <= orientation <= 8 else None
        except (IndexError, TypeError, ValueError, AttributeError):
            values[3] = None
    return values


def image_exif(im):
    fields = im.getexif()
    sub = fields.get_ifd(34665) if 34665 in fields else {}
    return [fields.get(271), fields.get(272), sub.get(42036, fields.get(42036)),
            im.info.get("original_orientation") or fields.get(274),
            sub.get(36867, fields.get(36867)), sub.get(36881, fields.get(36881))]


def check_size(width, height):
    if width <= 0 or height <= 0:
        raise ValueError("RAW 尺寸无效")
    if Image.MAX_IMAGE_PIXELS and width * height > Image.MAX_IMAGE_PIXELS:
        raise Image.DecompressionBombError("RAW 像素超过安全上限")


def raw_preview(raw):
    try:
        thumb = raw.extract_thumb()
        if thumb.format == rawpy.ThumbFormat.JPEG:
            with Image.open(io.BytesIO(thumb.data), formats=["JPEG"]) as im:
                check_size(*im.size)
                im.load()
                orientation = im.getexif().get(274)
                ImageOps.exif_transpose(im, in_place=True)
                # LibRaw uses 3, 5, 6 for 180, CCW and CW. Portrait previews
                # may already be physically rotated by the camera.
                flip = raw.sizes.flip
                turn = {3: Image.Transpose.ROTATE_180, 5: Image.Transpose.ROTATE_90,
                        6: Image.Transpose.ROTATE_270}.get(flip)
                if not orientation and turn is not None and (
                        flip == 3 or (im.width > im.height) == (raw.sizes.width > raw.sizes.height)):
                    return im.transpose(turn).convert("RGB"), "embedded-jpeg"
                return im.convert("RGB"), "embedded-jpeg"
    except PermissionError:
        raise
    except (rawpy.LibRawError, OSError, ValueError, SyntaxError):
        pass
    pixels = raw.postprocess(half_size=True)
    if pixels.ndim != 3 or pixels.shape[2] != 3 or pixels.dtype.name != "uint8":
        raise ValueError("LibRaw RGB 输出无效")
    check_size(pixels.shape[1], pixels.shape[0])
    return Image.fromarray(pixels), "libraw"


def decode_raw(source, is_dng):
    try:
        with rawpy.imread(source) as raw:
            size = raw.sizes.width, raw.sizes.height
            check_size(*size)
            image, method = raw_preview(raw)
            return image, method, size
    except PermissionError:
        raise
    except (rawpy.LibRawError, OSError, ValueError) as exc:
        if not is_dng:
            raise ValueError("RAW 无法解码，可能损坏或当前版本不支持") from exc
    if isinstance(source, str):
        with open(source, "rb") as stream:
            image = dng.preview(stream)
    else:
        source.seek(0)
        image = dng.preview(source)
    return image, "dng-jpeg", image.size


def read(path,full_heif=True):
    frames, preview, warning = [], None, None
    if path.suffix.lower() in RAW:
        fmt = "RAW"
        image, preview, (width, height) = decode_raw(str(path), path.suffix.lower() == ".dng")
        image.close()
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
