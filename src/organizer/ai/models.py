"""Local-only model adapters. One resident model at a time."""
import gc
import logging
import os
from itertools import batched
from pathlib import Path

from .rules import PROMPTS, QUESTION, BOUNDARY, RETRY, parse, parse_codes
from . import tagging

ROOT = Path(__file__).resolve().parents[3]/"weights"
ENCODER="google/siglip2-base-patch16-224@75de2d55ec2d0b4efc50b3e9ad70dba96a7b2fa2"
VLM="Qwen/Qwen3-VL-2B-Instruct@89644892e4d85e24eaac8bacfd4f463576704203"
LEGACY_PIPELINE=ENCODER+"+"+VLM+"/rules-2"
PREVIOUS_PIPELINE=ENCODER+"+"+VLM+"/rules-3"
PIPELINE=ENCODER+"+"+VLM+"/rules-4"


class Models:
    def __init__(self, budget, *, cpu_threads=4):
        from .download import install
        install(offline=True,quiet=True)
        os.environ.update(HF_HUB_OFFLINE="1",HF_HUB_DISABLE_TELEMETRY="1")
        import torch
        self.torch = torch
        torch.set_num_threads(cpu_threads)
        self.budget = budget
        self.model = self.processor = self.loaded = self._labels = None
        self.devices = set()
        self.peak = 0
        self.format_retries=0
        self.group_disabled=False
        self.last_device=None
        self.extra_prompts=[]

    def release(self):
        self.model = self.processor = self.loaded = self._labels = None
        gc.collect()
        if self.torch.cuda.is_initialized():
            self.torch.cuda.empty_cache()

    def load(self, vl, device):
        from transformers import AutoModel, AutoModelForImageTextToText, AutoProcessor
        if self.loaded == (vl,device) and self.model is not None:
            return
        self.release()
        root=ROOT/("Qwen" if vl else "google")
        cls=AutoModelForImageTextToText if vl else AutoModel
        dtype=self.torch.float16 if device=="cuda" else self.torch.float32
        self.processor=AutoProcessor.from_pretrained(root,local_files_only=True)
        if vl:
            self.processor.tokenizer.padding_side="left"
        self.model=cls.from_pretrained(root,local_files_only=True,dtype=dtype).eval().to(device)
        self.loaded=(vl,device)

    def generate(self, samples, device, prompt,limit=16):
        conversations=[]
        for frames,boundary in samples:
            content=[{"type":"image","image":frame} for frame in frames]
            question=BOUNDARY+"\n"+prompt if boundary else prompt
            content.append({"type":"text","text":question})
            conversations.append([{"role":"user","content":content}])
        data=self.processor.apply_chat_template(conversations,padding=True,
            tokenize=True,add_generation_prompt=True,return_dict=True,return_tensors="pt").to(device)
        output=self.model.generate(**data,max_new_tokens=limit,do_sample=False)
        return self.processor.batch_decode(output[:,data.input_ids.shape[1]:],skip_special_tokens=True)

    def classify(self,frames,device,boundary):
        for attempt,question in enumerate((QUESTION,RETRY)):
            text,=self.generate([(frames,boundary)],device,question)
            try:
                return parse_codes(text) if attempt else parse(text)
            except ValueError:
                if attempt:
                    raise
                self.format_retries+=1
                logging.info("复判格式异常，使用简短提示重试一次")

    def _label_batch(self, frames, device):
        # The run's SigLIP prompts are identical for every batch. After encoding
        # them, only the vision tower and the small scoring tensors are needed.
        if self._labels is None:
            parts=[]
            for prompts in batched(PROMPTS+self.extra_prompts,64):
                tokens=self.processor(text=list(prompts),padding="max_length",truncation=True,
                                      return_tensors="pt").to(device)
                parts.append(self.model.get_text_features(**tokens).pooler_output)
            text=self.torch.cat(parts)
            text=text/text.norm(p=2,dim=-1,keepdim=True)
            self._labels=(self.model.vision_model,text,self.model.logit_scale.exp(),self.model.logit_bias)
            self.model=None
            if device=="cuda":
                self.torch.cuda.empty_cache()
        vision,text,scale,bias=self._labels
        pixels=self.processor(images=frames,return_tensors="pt").to(device)
        images=vision(**pixels).pooler_output
        images=images/images.norm(p=2,dim=-1,keepdim=True)
        scores=(self.torch.matmul(text,images.t())*scale+bias).t()
        if not self.torch.isfinite(images).all() or not self.torch.isfinite(scores).all():
            raise ValueError("无效向量或分数")
        return list(zip(scores.float().cpu().tolist(),images.float().cpu().numpy(),strict=True))

    def infer(self, frames, vl, device):
        if vl:
            self.load(True,device)
        elif self._labels is None or self.loaded!=(False,device):
            self.load(False,device)
        with self.torch.inference_mode():
            if isinstance(vl,tuple):
                prompt=tagging.question(vl)
                for attempt in range(2):
                    text,=self.generate([(frames,False)],device,prompt,limit=192)
                    try:
                        return tagging.parse_selection(text,vl)
                    except ValueError:
                        if attempt:
                            raise
                        prompt+="\n只返回列表中的原名组成的JSON数组，不能添加新名称。"
                        self.format_retries+=1
            if vl=="group":
                return [parse(text) for text in self.generate(frames,device,QUESTION)]
            if vl:
                return self.classify(frames,device,vl=="boundary")
            return self._label_batch(frames,device)

    def predict_group(self, samples):
        return self.predict(samples,vl="group")

    def predict_tags(self,frames,names):
        chosen=set()
        for group in batched(names,16):
            chosen.update(self.predict(frames,vl=group))
        return chosen

    def predict(self, frames, vl=False):
        cuda=self.torch.cuda
        if self.budget and cuda.is_available():
            free,total=cuda.mem_get_info()
            available=min(self.budget*2**20, free+cuda.memory_reserved()-768*2**20)
            required=5000 if vl=="group" else 4400 if vl else 950
            if available >= required*2**20:
                try:
                    cuda.set_per_process_memory_fraction(min(1.,available/total))
                    result=self.infer(frames,vl,"cuda")
                    self.peak=max(self.peak,cuda.max_memory_allocated())
                    self.devices.add("cuda")
                    self.last_device="GPU · "+cuda.get_device_name()
                    return result
                except self.torch.cuda.OutOfMemoryError:
                    logging.warning("显存不足，降低批次或分辨率")
                self.release()
                if vl=="group":
                    self.group_disabled=True
                    raise ValueError("显存不足，切换单张复判")
                if not vl and len(frames)>1:
                    n=len(frames)//2
                    return self.predict(frames[:n])+self.predict(frames[n:])
                if vl and max(max(im.size) for im in frames)>280:
                    reduced=[im.copy() for im in frames]
                    for im in reduced:
                        im.thumbnail((280,280))
                    return self.predict(reduced,vl)
        if vl=="group":
            raise ValueError("可用显存不足，使用单张复判")
        self.devices.add("cpu")
        self.last_device="CPU"
        return self.infer(frames,vl,"cpu")
