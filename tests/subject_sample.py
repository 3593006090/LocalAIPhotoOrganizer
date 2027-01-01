"""Offline probe. Only anonymous overlap and timing leave memory."""
from pathlib import Path
import random, sys, time, hashlib
from PIL import Image, ImageOps
from organizer.subject_encoder import Encoder, WINDOWS, crop
from organizer.subjects import rank


def main(root):
    paths = sorted(p for p in root.iterdir() if p.suffix.lower() in ('.png','.jpg','.jpeg','.webp'))
    random.Random(42).shuffle(paths)
    encoder = Encoder()
    seen, images = set(), []
    for p in paths:
        digest = hashlib.sha256(p.read_bytes()).digest()
        if digest in seen:
            continue
        try:
            with Image.open(p) as im:
                im.thumbnail((896,896))
                images.append(ImageOps.exif_transpose(im).convert('RGB'))
        except OSError:
            continue
        seen.add(digest)
        if len(images)==48:
            break
    rows = []
    for indices in ([0],range(1,5)):
        start = time.perf_counter()
        for i,image in enumerate(images):
            vectors = encoder.encode([crop(image,WINDOWS[k]) for k in indices])
            rows.extend((i,i,k,v) for k,v in zip(indices,vectors))
        print('encode',len(images),len(indices),time.perf_counter()-start)
    base = rows[:len(images)]
    first = set()
    for pool, refs in [(base,base[:1]),(base,base[:3]),(rows,base[:3]),(rows,base[:3]+rows[48:52])]:
        start = time.perf_counter()
        result = rank((row for row in pool if row[0]>=3),[r[-1] for r in refs])[:10]
        ids = {v for v,k,s in result}
        first = first or ids
        print('ms',1000*(time.perf_counter()-start),'overlap',len(first & ids),'local',sum(k>0 for v,k,s in result))


if __name__ == '__main__':
    main(Path(sys.argv[1]))
