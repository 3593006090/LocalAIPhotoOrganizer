"""Run real local encoders on procedural illustrations only."""
from time import perf_counter
from random import Random
from PIL import Image, ImageDraw
import numpy as np
from organizer.subject_encoder import Encoder, crop, WINDOWS
from organizer.subject_detail import Details, fusion
from organizer.subject_learning import GRID, fit_binary, score_blocks, aggregate_regions
from organizer.subjects import rank, agreement
from organizer.search.vectors import unit
from subject_benchmark import stratify


def artwork(v,label):
    rng=Random(v+17)
    im=Image.new('RGB',(320,192),tuple(rng.randrange(170,256) for _ in range(3)))
    d=ImageDraw.Draw(im)
    for _ in range(6):
        x,y=rng.randrange(320),rng.randrange(192)
        d.ellipse((x,y,x+24,y+24),fill='#ffefd0')
    for i,k in enumerate(label):
        x=(80+160*i if len(label)==2 else 160)+rng.randrange(-20,21)
        y=rng.randrange(75,110)
        r=rng.randrange(31,54)
        ink=rng.choice(['#304778','#53304d','#305547'])
        if k=='A':
            d.polygon([(x-r,y),(x-r,y-r-24),(x,y),(x+r,y-r-24),(x+r,y)],fill=ink)
        elif k=='B':
            for dx in (-r,r):
                d.ellipse((x+dx-19,y-r-18,x+dx+19,y-r+20),fill=ink)
        d.ellipse((x-r,y-r,x+r,y+r),fill=ink)
        for dx in (-15,15):
            d.ellipse((x+dx-6,y-8,x+dx+6,y+6),fill='white')
        d.arc((x-10,y+4,x+10,y+18),0,180,fill='white',width=3)
        d.rectangle((x-30,y+r-3,x+30,y+r+7),fill=rng.choice(['gold','salmon','teal']))
    return im


def main():
    labels={i:s for i,s in enumerate(['A','B','AB','C','']*16)}
    split=stratify({s:[v for v in labels if labels[v]==s] for s in set(labels.values())})
    blind=split['blind']
    train=split['train']
    images={v:artwork(v,labels[v]) for v in train+blind}
    start=perf_counter()
    enc=Encoder()
    model=Details(enc.device)
    feats,extras={},{}
    for v,img in images.items():
        boxes=WINDOWS+GRID if v in blind else WINDOWS[:3]
        crops=[crop(img,b) for b in boxes]
        feats[v]=list(map(unit,enc.encode(crops)))
        extras[v]=model.encode(crops[:5])
    del model
    enc.engine.release()
    print('## 本地模型与程序绘图探测')
    print(f'\n设备 {enc.device}，SigLIP 2 与 DINOv2 编码含加载 {perf_counter()-start:.1f} 秒。')
    hints=set()
    try:
        enc.engine.load(True,enc.device)
        for v in blind:
            answer,=enc.engine.generate([([images[v]],False)],enc.device,
                '图中是否有至少两个独立的卡通角色？仅回答 Y 或 N。',limit=5)
            if answer.strip().upper().startswith('Y'):
                hints.add(v)
        print(f'Qwen 提示多主体 {len(hints)} 张，仅作附加核对提示。')
    except (RuntimeError,ValueError,OSError,MemoryError):
        print('Qwen 本地权重或资源不可用，跳过提示。')
        hints=None
    finally:
        enc.engine.release()
    if enc.device=='cuda':
        print(f'全程 PyTorch 峰值显存 {enc.engine.torch.cuda.max_memory_allocated()/2**20:.1f} MiB。')
    print('每层 16 个独立绘制种子，训练、预留和测试为 8、4、4。五层为甲、乙、双角色、其他、空场景。每角色训练 16 正 24 负，测试 8 正 12 负。角色造型模板跨集共享，不能证明跨画师泛化。')
    print('\n|方法|角色|P@10|R@10|AP|同框双命中|无目标误报|核对量|排序毫秒|')
    print('|---|---|---:|---:|---:|---:|---:|---:|---:|')
    for method,n,parts in [('多参考',5,0),('整图岭',1,0),('五窗岭',5,0),('补查岭',14,0),
                           ('DINO',5,1),('加颜色',5,2),('加边缘',5,3),('加多主体提示',5,4)]:
        if parts==4 and hints is None:
            continue
        start=perf_counter()
        stats,top=[],[]
        for c,k in enumerate('AB'):
            points=[(v,c+1 if labels[v]=='AB' else 0) for v in train if k in labels[v]]
            rows=[(v,v,1,feats[v][r]) for v,r in points]
            neg=[(v,v,-1,feats[v][0]) for v in train if k not in labels[v]]
            pool=[(v,r,x) for v in blind for r,x in enumerate(feats[v][:n])]
            if '岭' in method:
                ridge,_=fit_binary(rows+neg)
                hits=aggregate_regions(score_blocks(ridge,pool))
            else:
                def detail(v,r):
                    p,a,b=extras[v][r]
                    return p,a if parts>=2 else None,b if parts>=3 else None
                def enhance(v,r,x):
                    return float(agreement([fusion(float(x@feats[u][j]),detail(v,r),detail(u,j))
                                            for u,j in points[:12]]))
                hits=rank(((v,v,r,x) for v,r,x in pool),[x for *_,x in rows[:12]],
                          [x for *_,x in neg],enhance=enhance if parts else None)
                if parts==4:
                    hits=sorted(hits,key=lambda h:-(h[2]+.02*(h[0] in hints)))
            flags=np.array([k in labels[v] for v,_,_ in hits])
            top.append({v for v,_,_ in hits[:10]})
            stats.append((k,sum(flags[:10]),sum(flags*np.cumsum(flags)/np.arange(1,len(flags)+1))/8))
        union=set.union(*top)
        elapsed=perf_counter()-start
        for k,t,ap in stats:
            print(f'|{method}|{k}|{t/10:.3f}|{t/8:.3f}|{ap:.3f}|'
                  f'{sum(labels[v]=="AB" for v in set.intersection(*top))}/4|'
                  f'{sum(labels[v] in ("","C") for v in union)}/8|{len(union)}|{1000*elapsed:.1f}|')


if __name__=='__main__':
    main()
