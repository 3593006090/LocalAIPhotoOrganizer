"""Run from project root. Only in-memory writes."""
import io
import hashlib
from pathlib import Path
from PIL import Image
import pillow_heif
import rawpy

pillow_heif.register_heif_opener()
with Image.open("dog.jpg") as dog, Image.open("astronaut.png") as astronaut:
    for im in (dog, astronaut):
        im.load()
        print(im.format, im.size)
    for fmt in ("JPEG", "WEBP", "HEIF", "PNG"):
        stream = io.BytesIO()
        exif = Image.Exif()
        exif[271] = "Phase0"
        exif[274] = 6
        dog.resize((320, 240)).save(stream, fmt, exif=exif)
        with Image.open(stream) as check:
            check.load()
            assert check.size == (320, 240)
            print(dict(check.getexif()), check.info.get("original_orientation"))
            assert check.getexif()[271] == "Phase0" and check.getexif()[274] == (1 if fmt == "HEIF" else 6)
            print(fmt, "EXIF OK", stream.getvalue()[4:12])
frames = [Image.new("RGB", (64, 64), (n, 0, 0)) for n in range(0, 250, 50)]
buf = io.BytesIO()
frames[0].save(buf, "GIF", save_all=True, append_images=frames[1:])
with Image.open(buf) as gif:
    for i in (0, gif.n_frames // 2, gif.n_frames - 1):
        gif.seek(i)
        assert gif.convert("RGB").getpixel((0, 0))[0] == i * 50
        print("GIF", i)
source = Path("rawpy-main/test/RAW_CANON_5DMARK2_PREPROD.CR2")
before = hashlib.sha256(source.read_bytes()).digest()
with rawpy.imread(str(source)) as raw:
    thumb = raw.extract_thumb()
    assert thumb.format == rawpy.ThumbFormat.JPEG
    with Image.open(io.BytesIO(thumb.data)) as preview:
        preview.load()
        print("embedded", preview.size)
    print("LibRaw", rawpy.libraw_version, raw.postprocess(half_size=True).shape)
assert before == hashlib.sha256(source.read_bytes()).digest()
print("unchanged", before.hex())

