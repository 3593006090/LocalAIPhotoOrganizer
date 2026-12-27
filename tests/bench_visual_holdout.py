"""Independent visual check. Read only public sample data, never personal albums."""
from pathlib import Path
from io import BytesIO
import random
from zipfile import ZipFile
from PIL import Image, ImageDraw, ImageOps
from bench_filename_hints import models,candidates,LABELS,ROOT

WORK=ROOT/"tmp-brand"/"validation"
def samples():
    data=[]
    with ZipFile(next(WORK.glob("scikit_image-0.26.0-*.whl"))) as archive:
        for name in ("brick.png","camera.png","chelsea.png","clock_motion.png","coffee.png",
                     "coins.png","grass.png","gravel.png","hubble_deep_field.jpg","moon.png",
                     "rocket.jpg","motorcycle_left.png","chessboard_RGB.png","horse.png","logo.png",
                     "phantom.png","color.png","text.png","page.png","cell.png"):
            data.append(Image.open(BytesIO(archive.read("skimage/data/"+name))).convert("RGB"))
    for p in [*sorted((ROOT/"docs/tutorial").glob("*.png")),
              *(ROOT/"docs"/(n+".png") for n in ("目录设置示例","索引与打标签","任务日志示例","确认工作台示例"))]:
        with Image.open(p) as im:
            data.append(im.convert("RGB"))
    for i in range(10):
        frame=Image.new("RGB",(336,544),"#eff4ff" if i%2==0 else "#21222b")
        pen=ImageDraw.Draw(frame)
        ink="#223344" if i%2==0 else "#fafaff"
        pen.text((12,5),"10:42                                         4G     86%",fill=ink)
        pen.text((12,30),"<   "+("Travel notes","Chat","Explore","Daily news","Library")[i//2],fill=ink,font_size=21)
        if i//2==1:
            for j,msg in enumerate(("Hello!","Have you seen this?","Nice photo!","See you later.")):
                x=14 if j%2==0 else 141
                y=(72,116,391,441)[j]
                pen.rounded_rectangle((x,y,x+175,y+37),12,fill="#3366bb")
                pen.text((x+8,y+9),msg,font_size=15)
            frame.paste(ImageOps.fit(data[i],(192,192)),(120,175))
        elif i//2==4:
            for j in range(12):
                frame.paste(ImageOps.fit(data[(j+i)%12],(106,98)),(6+109*(j%3),75+102*(j//3)))
        else:
            frame.paste(ImageOps.fit(data[i],(336,320)),(0,76))
            pen.text((14,421),"Recent posts          Share   ...",fill=ink,font_size=18)
        pen.line((0,498,336,498),fill="gray")
        pen.text((18,511),"Home       Browse       Search       Profile",fill=ink,font_size=15)
        data.append(frame)
    random.Random(2300).shuffle(data)
    return [ImageOps.contain(im,(672,672)) if max(im.size)>672 else im for im in data]


def sheet(images):
    for j in range(2):
        page=Image.new("RGB",(1200,1250),"#cccccc")
        draw=ImageDraw.Draw(page)
        for k,im in enumerate(images[20*j:20*j+20]):
            x,y=300*(k%4),250*(k//4)
            thumb=ImageOps.contain(im,(294,218))
            page.paste(thumb,(x+(300-thumb.width)//2,y+27))
            draw.text((x+10,y+2),str(1+k+j*20),fill="black",font_size=19)
        page.save(WORK/f"sheet{j}.jpg",quality=92)


# Fixed by visual review of the two anonymous sheets before model inference.
SCREENS={2,3,5,6,9,13,14,16,17,18,19,24,25,27,29,30,32,37,39,40}
PHOTOS={1,4,7,10,11,15,21,23,26,28,31,33,34,36,38}
NEITHER={8,12,20,22,35}


def evaluate(images,large):
    assert len(images)==40 and SCREENS|PHOTOS|NEITHER==set(range(1,41))
    model=models.Models(6656,require_encoder=False)
    model.gpu_only=True
    if large:
        model.enable_large()
    model.conditions=LABELS
    errors=[{}, {}, {}]
    try:
        for n,image in enumerate(images,1):
            expected={"截图"} if n in SCREENS else {"照片"} if n in PHOTOS else set()
            names=["Screenshot_2026-01-01-12-00-00-001_app.png","MVIMG_20260101_120000.jpg"]
            if n in PHOTOS:
                names.reverse()
            for i,name in enumerate(["neutral.png",*names]):
                model.filename_hint=candidates.filename_hint(name)
                try:
                    selected=model.predict_tags([image],list(LABELS))
                except ValueError:
                    selected={"invalid"}
                if selected!=expected:
                    errors[i][n]="+".join(sorted(selected)) or "-"
            if n%10==0:
                print("4B" if large else "2B",n,model.devices,errors,flush=True)
        return errors
    finally:
        model.release()


def report(images,results):
    import base64
    from html import escape
    html=["""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>LPO · 40 张独立验证</title><style>
body{background:#f2f6fc;color:#22334d;font:15px/1.6 system-ui;margin:24px auto;padding:0 16px;max-width:1260px}
main{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(350px,100%),1fr));gap:16px}
article{padding:16px;border-radius:18px;background:white}img{display:block;width:100%;height:220px;object-fit:contain}
table{width:100%;text-align:center;font-size:14px}th{color:#546782;font-weight:500}td{border-radius:6px;background:#e7f5ec}td.err{background:#fce8e6;color:#982322}
h2{font-size:16px}label{display:block;margin:18px 0;color:#165bb9}p{max-width:850px}
</style><h1>40 张独立验证</h1>
<p>先隐藏文件名，逐张目视判断，再用 2B 和 4B 各跑三轮。绿色表示标签集合完全一致，红色表示多选、漏选或选错。点击图片可放大。</p>
<p>35 张照片或界面分别使用中性、一致和误导命名。5 张图形的预期是无标签，后两列分别故意使用截图和相机文件名。结果仅反映本组测试。</p>
<label><input type="checkbox" onchange="for(const a of document.querySelectorAll('article'))a.hidden=this.checked&&!a.querySelector('.err')"> 只看有分歧的图片</label><main>"""]
    for n,image in enumerate(images,1):
        expected="截图" if n in SCREENS else "照片" if n in PHOTOS else "-"
        buf=BytesIO()
        image.save(buf,"JPEG",quality=92)
        src=base64.b64encode(buf.getvalue()).decode()
        html.append(f"""<article><img alt="样本 {n}" src="data:image/jpeg;base64,{src}" onclick="this.style.height=this.style.height?'':'auto'">
<h2>#{n:02d}　目视判断　{expected if expected!="-" else "均不选"}</h2>
<table><tr><th>模型</th><th>中性</th>""")
        html.append("<th>截图名</th><th>相机名</th></tr>" if n in NEITHER else "<th>相符</th><th>误导</th></tr>")
        for model,columns in results.items():
            html.append(f"<tr><th>{model}</th>")
            for column in columns:
                value=column.get(n,expected)
                css="err" if n in column else "ok"
                html.append(f'<td class="{css}">{escape(value) if value!="-" else "均不选"}</td>')
            html.append("</tr>")
        html.append("</table></article>")
    (WORK/"review.html").write_text("".join(html)+"</main></html>",encoding="utf8")


if __name__=="__main__":
    import sys
    images=samples()
    if "--run" in sys.argv:
        report(images,{"2B":evaluate(images,False),"4B":evaluate(images,True)})
    else:
        sheet(images)
