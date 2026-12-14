"""Compare warm SigLIP tagging against its original joint forward pass, offline."""
from pathlib import Path
from statistics import median
from time import perf_counter

import numpy as np
from PIL import Image

from organizer.ai.models import Models, PROMPTS


def benchmark():
    root=Path(__file__).resolve().parents[1]
    frames=[]
    for name in ("dog.jpg","astronaut.png"):
        with Image.open(root/name) as im:
            im.thumbnail((448,448))
            frames.append(im.convert("RGB"))
    model=Models(5300)
    torch=model.torch
    cuda=torch.cuda
    device="cuda" if cuda.is_available() and cuda.mem_get_info()[0]>1800*2**20 else "cpu"

    def joint(batch):
        with torch.inference_mode():
            data=model.processor(images=batch,text=PROMPTS,padding="max_length",return_tensors="pt").to(device)
            out=model.model(**data)
            return out.logits_per_image.float().cpu().numpy(),out.image_embeds.float().cpu().numpy()

    def optimized(batch):
        scores,features=zip(*model.infer(batch,False,device))
        return np.asarray(scores),np.asarray(features)

    def measure(method):
        batch=frames*4
        method(batch)
        if device=="cuda":
            cuda.synchronize()
            cuda.reset_peak_memory_stats()
        timings=[]
        for _ in range(12):
            start=perf_counter()
            method(batch)
            timings.append(1000*(perf_counter()-start))
        print(device,method.__name__,"median ms / 8",round(median(timings),2),
              "peak allocated MiB (warm)",round(cuda.max_memory_allocated()/2**20,1) if device=="cuda" else "-")

    try:
        model.load(False,device)
        samples=[frames[:1],frames*2,frames*4]
        previous=[joint(batch) for batch in samples]
        measure(joint)
        for batch,expected in zip(samples,previous):
            for observed,reference in zip(optimized(batch),expected):
                np.testing.assert_array_equal(observed,reference)
        print("identical logits and features, batches 1/4/8")
        measure(optimized)
    finally:
        model.release()


if __name__=="__main__":
    benchmark()
