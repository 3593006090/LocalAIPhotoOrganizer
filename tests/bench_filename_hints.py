"""Offline paired test of the production label prompt on public and synthetic images."""
from pathlib import Path
from time import perf_counter
from PIL import Image, ImageDraw, ImageOps
from organizer.ai import models, candidates

ROOT=Path(__file__).resolve().parents[1]
LABELS={"截图":("手机或电脑屏幕、软件界面截图","纯照片"),
        "照片":("相机拍摄的真实场景、动物或人物","屏幕截图")}


def samples():
    for i,file in enumerate(("dog.jpg","astronaut.png")):
        with Image.open(ROOT/file) as im:
            photo=ImageOps.fit(im.convert("RGB"),(448,448))
        yield "photo"+str(i),photo,"照片"
        yield "portrait"+str(i),ImageOps.fit(photo,(252,448)),"照片"
        for mode in ("gallery","settings"):
            frame=Image.new("RGB",(320,560),"#eef3ff" if not i else "#222935")
            ink="#162035" if not i else "#ffffff"
            draw=ImageDraw.Draw(frame)
            draw.text((12,6),"12:30                              5G   98%",fill=ink)
            draw.text((12,36),"<   "+mode.title(),fill=ink,font_size=22)
            if mode=="gallery":
                frame.paste(photo.resize((320,320)),(0,90))
                draw.text((20,460),"Share     Edit     Delete     More",fill=ink,font_size=16)
            else:
                for j,text in enumerate(("Wi-Fi","Bluetooth","Display","Camera","Storage","Privacy")):
                    y=94+j*68
                    draw.text((20,y),text,fill=ink,font_size=18)
                    draw.rounded_rectangle((245,y,295,y+24),12,fill="#2977ea")
                    draw.ellipse((272,y+2,292,y+22),fill="white")
            yield mode+str(i),frame,"截图"


def run(large):
    model=models.Models(6656,require_encoder=False)
    model.gpu_only=True
    if large:
        model.enable_large()
    model.conditions=LABELS
    counts=[0,0,0]
    start=perf_counter()
    for n,(key,image,expected) in enumerate(samples(),1):
        names=["MVIMG_20260101_120000.jpg","Screenshot_2026-01-01-12-00-00-001_app.png"]
        if expected=="截图":
            names.reverse()
        results=[]
        for i,name in enumerate(["neutral.png",*names]):
            model.filename_hint=candidates.filename_hint(name)
            try:
                selected=model.predict_tags([image],list(LABELS))
            except ValueError:
                selected={"invalid"}
            counts[i]+=selected=={expected}
            results.append("+".join(sorted(selected)) or "-")
        print("4B" if large else "2B",key,expected,*results,flush=True)
    print("correct neutral/matched/conflict",counts,"of",n,model.devices,round(perf_counter()-start,1),"s",flush=True)
    model.release()


if __name__=="__main__":
    for large in (False,True):
        run(large)
