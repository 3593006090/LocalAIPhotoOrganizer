"""Local-only model adapters. One resident model at a time."""
import gc
import logging
import os
from dataclasses import dataclass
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


class SurveyDeviceError(RuntimeError):
    """The requested inference device cannot be used."""


class BatchMemoryError(ValueError):
    """Retry a smaller group without treating the images as failures."""


def parse_batch(texts, parser):
    # None is a retry marker. An empty set is a valid no-match result.
    results = []
    for text in texts:
        try:
            results.append(parser(text))
        except ValueError:
            results.append(None)
    return results


@dataclass(frozen=True)
class TagBatch:
    names: tuple


def quantize_language(model,torch):
    """Keep the visual encoder, embedding and output head in half precision."""
    import bitsandbytes as bnb
    layers=model.model.language_model.layers
    for block in layers:
        for name,linear in list(block.named_modules()):
            if not isinstance(linear,torch.nn.Linear):
                continue
            if linear.bias is not None:
                raise ValueError("4B 模型结构与清单不匹配")
            quant=bnb.nn.Linear4bit(linear.in_features,linear.out_features,bias=False,
                                    compute_dtype=torch.float16,quant_type="nf4",device="meta")
            quant.weight=bnb.nn.Params4bit(linear.weight.detach(),requires_grad=False,
                                           quant_type="nf4",compress_statistics=True,module=quant)
            block.set_submodule(name,quant)
    return model


class Models:
    def __init__(self, budget, *, cpu_threads=4, require_encoder=True):
        from .download import install
        if require_encoder:
            install(offline=True,quiet=True,models=(ENCODER,))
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
        self.large=False

    def enable_large(self):
        from .download import install_large
        if not self.budget or not self.torch.cuda.is_available():
            raise ValueError("4B 量化模式需要可用的 NVIDIA 显卡")
        install_large()
        import bitsandbytes
        if self.torch.cuda.mem_get_info()[0]<(4100+768)*2**20:
            raise ValueError("4B 模型需要约 4.8 GiB 可用显存，请先关闭其他占用显存的程序")
        self.large=True

    def release(self):
        self.model = self.processor = self.loaded = self._labels = None
        gc.collect()
        if self.torch.cuda.is_initialized():
            self.torch.cuda.empty_cache()

    def load(self, vl, device):
        self.loading_weights = True
        self._load_weights(vl, device)
        self.loading_weights = False

    def _load_weights(self, vl, device):
        from transformers import AutoModel, AutoModelForImageTextToText, AutoProcessor
        if self.loaded == (vl,device) and self.model is not None:
            return
        if vl and not self.large:
            from .download import install
            install(offline=True,quiet=True,models=(VLM,))
        self.release()
        root=ROOT/(("Qwen4" if self.large else "Qwen") if vl else "google")
        cls=AutoModelForImageTextToText if vl else AutoModel
        dtype=self.torch.float16 if device=="cuda" else self.torch.float32
        self.processor=AutoProcessor.from_pretrained(root,local_files_only=True)
        if vl:
            self.processor.tokenizer.padding_side="left"
        model=cls.from_pretrained(root,local_files_only=True,dtype=dtype)
        if vl and self.large:
            model=quantize_language(model,self.torch)
        self.model=model.eval().to(device)
        self.loaded=(vl,device)

    def generate(self, samples, device, prompt,limit=16):
        conversations=[]
        for frames,boundary in samples:
            content=[{"type":"image","image":frame} for frame in frames]
            question=BOUNDARY+"\n"+prompt if boundary else prompt
            content.append({"type":"text","text":question})
            conversations.append([{"role":"user","content":content}])
        data=self.processor.apply_chat_template(conversations,processor_kwargs={"padding":True},
            tokenize=True,add_generation_prompt=True,return_dict=True,return_tensors="pt").to(device)
        output=self.model.generate(**data,max_new_tokens=limit,do_sample=False)
        return self.processor.batch_decode(output[:,data.input_ids.shape[1]:],skip_special_tokens=True)

    def furry_review(self,samples,device):
        # Scheme mode has no mutually exclusive class question.
        prompt=BOUNDARY+" 只回答一个字母，Y 明确兽人，N 非兽人，U 不确定。禁止转录图片文字。"
        replies=self.generate([(images,False) for images,_ in samples],device,prompt,limit=8)
        results=[]
        for reply in replies:
            code=reply.strip().upper().rstrip("。.")
            if code not in ("Y","N","U"):
                if len(samples)==1:
                    raise ValueError("兽人复判结果未通过格式检查")
                results.append(None)
            else:
                results.append(["00",code])
        return results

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
            if vl == "survey-vector":
                inputs = self.processor.image_processor(images=frames, return_tensors="pt").to(device)
                output = self.model.get_image_features(
                    pixel_values=inputs.pixel_values, image_grid_thw=inputs.image_grid_thw,
                    return_dict=True)
                # Pool the selected Qwen visual tower's merged patch tokens per image.
                tokens, = output.pooler_output
                vector = tokens.float().mean(dim=0)
                if not self.torch.isfinite(vector).all() or vector.norm() == 0:
                    raise ValueError("视觉特征无效")
                return self.torch.nn.functional.normalize(vector,dim=0).cpu().numpy()
            if vl == "survey-title":
                return self.generate([(frames,False)],device,self.survey_prompt,limit=48)[0]
            if isinstance(vl,TagBatch):
                names=vl.names
                texts=self.generate([(images,False) for images in frames],device,tagging.question(names,getattr(self,"conditions",None)),limit=192)
                conditions=getattr(self,"conditions",None)
                numbered=bool(conditions) and not tagging.use_tag_names(names,conditions)
                return parse_batch(texts,lambda text:tagging.parse_selection(text,names,numbered))
            if isinstance(vl,tuple):
                conditions=getattr(self,"conditions",None)
                numbered=bool(conditions) and not tagging.use_tag_names(vl,conditions)
                prompt=tagging.question(vl,conditions)
                if getattr(self,"filename_hint",""):
                    prompt="文件名弱线索："+self.filename_hint+"。仅在画面不明确时参考，以可见内容为准。\n"+prompt
                for attempt in range(2):
                    text,=self.generate([(frames,False)],device,prompt,limit=192)
                    try:
                        return tagging.parse_selection(text,vl,numbered)
                    except ValueError:
                        if attempt:
                            raise
                        prompt+=("\n仅返回整数编号数组。" if numbered
                                 else "\n只返回列表中的原名组成的JSON数组，不能添加新名称。")
                        self.format_retries+=1
            if vl and getattr(self,"conditions",None):
                if vl=="group":
                    return self.furry_review(frames,device)
                return self.furry_review([(frames,False)],device)[0]
            if vl=="group":
                return parse_batch(self.generate(frames,device,QUESTION),parse)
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

    def predict_tag_batch(self,samples,names):
        choices=[set() for _ in samples]
        for group in batched(names,16):
            results=self.predict(samples,vl=TagBatch(group))
            if len(results)!=len(samples):
                raise ValueError("模型输出数量不匹配")
            for i,result in enumerate(results):
                if result is None:
                    choices[i]=None
                elif choices[i] is not None:
                    choices[i].update(result)
        return choices

    def predict(self, frames, vl=False):
        cuda=self.torch.cuda
        grouped=vl=="group" or isinstance(vl,TagBatch)
        large=vl and getattr(self,"large",False)
        if self.budget and cuda.is_available():
            free,total=cuda.mem_get_info()
            available=min(self.budget*2**20, free+cuda.memory_reserved()-768*2**20)
            required=950
            if vl:
                required=(4700 if grouped else 4100) if large else (5000 if grouped else 4400)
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
                if grouped:
                    # Keep a loaded 4B model resident when only generation ran
                    # out of scratch space. Loading the weights again is costly.
                    if getattr(self,"model",None) is not None:
                        cuda.empty_cache()
                    else:
                        self.release()
                    self.group_disabled=True
                    raise BatchMemoryError("显存不足，切换单张或小批复判")
                self.release()
                if not vl and len(frames)>1:
                    n=len(frames)//2
                    return self.predict(frames[:n])+self.predict(frames[n:])
                if vl and max(max(im.size) for im in frames)>280:
                    reduced=[im.copy() for im in frames]
                    for im in reduced:
                        im.thumbnail((280,280))
                    return self.predict(reduced,vl)
        if grouped:
            raise BatchMemoryError("可用显存不足，使用单张复判")
        if large:
            raise SurveyDeviceError("4B 模型可用显存不足，请关闭占用显存的程序或使用 2B")
        if getattr(self,"gpu_only",False):
            raise SurveyDeviceError("仅使用 GPU 已开启，但 CUDA 不可用或显存不足。请释放显存后重试。")
        self.devices.add("cpu")
        self.last_device="CPU"
        return self.infer(frames,vl,"cpu")
