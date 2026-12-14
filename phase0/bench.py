"""Offline smoke benchmark. Run once per model from workspace root."""
import os
os.environ.update(HF_HUB_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1")
import sys
import time
import psutil
import torch
from PIL import Image
from transformers import AutoModel, AutoModelForImageTextToText, AutoProcessor

torch.set_num_threads(4)
torch.set_grad_enabled(False)
vl = sys.argv[1] == "Qwen"
root = "weights/" + sys.argv[1]
photos = [Image.open(p).convert("RGB").resize((280,280)) for p in ("dog.jpg","astronaut.png")]
labels = ["一只白色的狗","一名宇航员"]
proc = AutoProcessor.from_pretrained(root, local_files_only=True)
if vl:
    proc.tokenizer.padding_side = "left"
cls = AutoModelForImageTextToText if vl else AutoModel
model = cls.from_pretrained(root, local_files_only=True,dtype=torch.float16).eval().cuda()
print("loaded MiB",torch.cuda.memory_allocated()/2**20)

def infer(images,device="cuda"):
    if vl:
        chats = [[{"role":"user","content":[{"type":"image","image":im},
                  {"type":"text","text":"用简体中文简短说出图片主体。"}]}] for im in images]
        data = proc.apply_chat_template(chats,tokenize=True,add_generation_prompt=True,
                    return_dict=True,return_tensors="pt",padding=True).to(device)
        output = model.generate(**data,max_new_tokens=20,do_sample=False)
        return proc.batch_decode(output[:,data.input_ids.shape[1]:],skip_special_tokens=True)
    data = proc(images=images,text=labels,padding="max_length",return_tensors="pt").to(device)
    out = model(**data)
    assert torch.isfinite(out.image_embeds).all()
    return list(out.image_embeds.shape),out.logits_per_image.float().cpu().tolist()

print("warm",infer(photos[:1]))
for batch in [1,2] if vl else [1,2,8]:
    torch.cuda.synchronize()
    torch.cuda.reset_peak_memory_stats()
    process=psutil.Process()
    process.cpu_percent()
    start=time.perf_counter()
    count=3 if vl else 15
    for i in range(count):
        result=infer((photos*4)[:batch])
    torch.cuda.synchronize()
    dt=time.perf_counter()-start
    print(batch, "ms/batch",round(1000*dt/count,2),"img/s",round(count*batch/dt,2),
          "CPU%",round(process.cpu_percent()/psutil.cpu_count(),2),"peak MiB",
          round(torch.cuda.max_memory_allocated()/2**20,2),round(torch.cuda.max_memory_reserved()/2**20,2),result)
if not vl:
    # Isolated allocator ceiling prevents a whole-card OOM.
    torch.cuda.empty_cache()
    limit=(torch.cuda.memory_reserved()+32*2**20)/torch.cuda.get_device_properties(0).total_memory
    torch.cuda.set_per_process_memory_fraction(limit)
    batch=8
    while batch:
        try:
            scratch=torch.empty(batch*16*2**20,dtype=torch.uint8,device="cuda")
            del scratch
            print("retry",batch,infer((photos*4)[:batch]))
            break
        except torch.cuda.OutOfMemoryError:
            print("OOM",batch)
            batch//=2
            torch.cuda.empty_cache()
    torch.cuda.set_per_process_memory_fraction(1.0)
    # Force the final batch of one above the process ceiling.
    torch.cuda.empty_cache()
    torch.cuda.set_per_process_memory_fraction(limit)
    try:
        torch.empty(128*2**20,device="cuda",dtype=torch.uint8)
    except torch.cuda.OutOfMemoryError:
        torch.cuda.set_per_process_memory_fraction(1.0)
        model=model.cpu().float()
    else:
        raise AssertionError("expected allocator limit")
    import json
    import tempfile
    from pathlib import Path
    with tempfile.TemporaryDirectory() as tmp:
        checkpoint=Path(tmp)/"position.json"
        def resume(stop):
            done=json.loads(checkpoint.read_text()) if checkpoint.exists() else []
            for i in range(len(done),stop):
                shape,scores=infer([photos[i]],"cpu")
                assert scores[0].index(max(scores[0]))==i
                done.append(i)
                checkpoint.write_text(json.dumps(done))
                print("CPU",i,shape,scores)
            return done
        assert resume(1)==[0]
        print("paused")
        time.sleep(0.5)
        assert json.loads(checkpoint.read_text())==[0]
        assert resume(2)==[0,1]
        print("resumed OK")

