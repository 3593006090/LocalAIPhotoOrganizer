"""Optional local DINO branch. Scores are for reranking, never classification."""
import numpy as np
from PIL import ImageFilter, ImageOps
from .ai.models import ROOT
from .search.vectors import unit


class Details:
    def __init__(self, device):
        import torch
        from transformers import AutoImageProcessor, AutoModel
        path = ROOT / "dinov2-small"
        self.processor = AutoImageProcessor.from_pretrained(path,local_files_only=True)
        self.model = AutoModel.from_pretrained(path,local_files_only=True).eval().to(device)
        self.device = device

    def encode(self, images):
        import torch
        import torch.nn.functional as F
        with torch.inference_mode():
            pixels = self.processor(images=images,return_tensors="pt").to(self.device)
            output = self.model(**pixels).last_hidden_state
            # Pool to a 4 x 4 grid to bound memory per region.
            tokens = output[:,1:]
            n = int(tokens.shape[1]**.5)
            grid = tokens.transpose(1,2).reshape(len(images),-1,n,n)
            patches = F.adaptive_avg_pool2d(grid,4).flatten(2).transpose(1,2)
            patches = F.normalize(patches,dim=-1).cpu().numpy()
            return [(p,*layout(im)) for p,im in zip(patches,images)]


def layout(image):
    rgb = np.asarray(image.convert('RGB').resize((6,6)),dtype=float)
    chroma = rgb-rgb.mean(axis=2,keepdims=True)
    color = unit(chroma.flatten()) if np.abs(chroma).mean()>5 else None
    gray = ImageOps.grayscale(image.resize((96,96)))
    edges = gray.filter(ImageFilter.FIND_EDGES).crop((1,1,95,95)).resize((8,8))
    shape = np.asarray(edges,dtype=float).flatten()
    return color,unit(shape) if shape.any() else None


def correspondence(a,b):
    scores = a[0] @ b[0].T
    return float((scores.max(0).mean()+scores.max(1).mean())/2)


def fusion(score, a, b):
    total = .65*score + .25*correspondence(a,b)
    weight = .9
    for x,y in zip(a[1:],b[1:]):
        if x is not None and y is not None:
            total += .05*float(x@y)
            weight += .05
    return total/weight
