from .ai.models import Models

WINDOWS = ((0,0,1,1), (0,0,.6,1), (.4,0,1,1), (.2,0,.8,.6), (.2,.4,.8,1))


def crop(image, box):
    x,y,r,b = box
    if not (0 <= x < r <= 1 and 0 <= y < b <= 1):
        raise ValueError("请在图内画框")
    region = image.crop((x*image.width,y*image.height,r*image.width,b*image.height))
    if min(region.size) < 8:
        raise ValueError("选框太小")
    return region


class Encoder:
    def __init__(self):
        self.engine = Models(4)
        self.device = "cuda" if self.engine.torch.cuda.is_available() else "cpu"
        self.engine.load(False,self.device)

    def encode(self, images):
        m = self.engine
        with m.torch.inference_mode():
            pixels = m.processor(images=images,return_tensors="pt").to(self.device)
            return m.model.vision_model(**pixels).pooler_output.float().cpu().numpy()
