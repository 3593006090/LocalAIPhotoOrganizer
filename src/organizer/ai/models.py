"""Local-only model adapters. One resident model at a time."""
import gc
import logging
import os
from pathlib import Path

from .rules import PROMPTS, QUESTION, BOUNDARY, RETRY, parse, parse_codes

ROOT = Path(__file__).resolve().parents[3]/"weights"
ENCODER="google/siglip2-base-patch16-224@75de2d55ec2d0b4efc50b3e9ad70dba96a7b2fa2"
VLM="Qwen/Qwen3-VL-2B-Instruct@89644892e4d85e24eaac8bacfd4f463576704203"
PREVIOUS_PIPELINE=ENCODER+"+"+VLM+"/rules-2"
PIPELINE=ENCODER+"+"+VLM+"/rules-3"


class Models:
    def __init__(self, budget):
        from .download import install
        install(offline=True,quiet=True)
        os.environ.update(HF_HUB_OFFLINE="1",HF_HUB_DISABLE_TELEMETRY="1")
        import torch
        self.torch = torch
        torch.set_num_threads(4)
        self.budget = budget
        self.model = self.processor = self.loaded = None
        self.devices = set()
        self.peak = 0
        self.format_retries=0

    def release(self):
        self.model = self.processor = self.loaded = None
        gc.collect()
        if self.torch.cuda.is_initialized():
            self.torch.cuda.empty_cache()

    def load(self, vl, device):
        from transformers import AutoModel, AutoModelForImageTextToText, AutoProcessor
        if self.loaded == (vl,device):
            return
        self.release()
        root=ROOT/("Qwen" if vl else "google")
        cls=AutoModelForImageTextToText if vl else AutoModel
        dtype=self.torch.float16 if device=="cuda" else self.torch.float32
        self.processor=AutoProcessor.from_pretrained(root,local_files_only=True)
        self.model=cls.from_pretrained(root,local_files_only=True,dtype=dtype).eval().to(device)
        self.loaded=(vl,device)

    def classify(self,frames,device,boundary):
        for attempt,question in enumerate((QUESTION,RETRY)):
            content=[{"type":"image","image":frame} for frame in frames]
            if boundary:
                question=BOUNDARY+"\n"+question
            content.append({"type":"text","text":question})
            data=self.processor.apply_chat_template([{"role":"user","content":content}],
                tokenize=True,add_generation_prompt=True,return_dict=True,return_tensors="pt").to(device)
            output=self.model.generate(**data,max_new_tokens=16,do_sample=False)
            text=self.processor.batch_decode(output[:,data.input_ids.shape[1]:],
                                             skip_special_tokens=True)[0]
            try:
                return parse_codes(text) if attempt else parse(text)
            except ValueError:
                if attempt:
                    raise
                self.format_retries+=1
                logging.info("复判格式异常，使用简短提示重试一次")

    def infer(self, frames, vl, device):
        self.load(bool(vl),device)
        with self.torch.inference_mode():
            if vl:
                return self.classify(frames,device,vl=="boundary")
            data=self.processor(images=frames,text=PROMPTS,padding="max_length",return_tensors="pt").to(device)
            out=self.model(**data)
            if not self.torch.isfinite(out.image_embeds).all() or not self.torch.isfinite(out.logits_per_image).all():
                raise ValueError("无效向量或分数")
            return list(zip(out.logits_per_image.float().cpu().tolist(),
                            out.image_embeds.float().cpu().numpy(),strict=True))

    def predict(self, frames, vl=False):
        cuda=self.torch.cuda
        if self.budget and cuda.is_available():
            free,total=cuda.mem_get_info()
            available=min(self.budget*2**20, free+cuda.memory_reserved()-768*2**20)
            if available >= (4400 if vl else 950)*2**20:
                try:
                    cuda.set_per_process_memory_fraction(min(1.,available/total))
                    result=self.infer(frames,vl,"cuda")
                    self.peak=max(self.peak,cuda.max_memory_allocated())
                    self.devices.add("cuda")
                    return result
                except self.torch.cuda.OutOfMemoryError:
                    logging.warning("显存不足，降低批次或分辨率")
                self.release()
                if not vl and len(frames)>1:
                    n=len(frames)//2
                    return self.predict(frames[:n])+self.predict(frames[n:])
                if vl and max(max(im.size) for im in frames)>280:
                    reduced=[im.copy() for im in frames]
                    for im in reduced:
                        im.thumbnail((280,280))
                    return self.predict(reduced,vl)
        self.devices.add("cpu")
        return self.infer(frames,vl,"cpu")
