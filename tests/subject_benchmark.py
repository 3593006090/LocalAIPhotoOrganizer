"""Offline controlled experiment. Never resolves paths from a review manifest."""
import hashlib
import json
import random
import time
import tracemalloc
import numpy as np
from organizer.subject_learning import fit_binary, score_blocks, aggregate_regions
from organizer.subjects import rank
from organizer.subject_detail import fusion
from organizer.search.vectors import unit


def checked_labels(manifest, expected, mapping, verified, reviews):
    """Map only a separately verified, explicit two-subject human review."""
    encoded = json.dumps(manifest,sort_keys=True,separators=(',',':')).encode()
    if hashlib.sha256(encoded).hexdigest()!=expected:
        raise ValueError('清单身份不符')
    if len(manifest['albums'])!=2 or len(set(manifest['albums']))!=2:
        raise ValueError('需要明确指定两个角色')
    items = manifest['items']
    if set(mapping)!=set(items) or len(set(mapping.values()))!=len(items):
        raise ValueError('映射不完整或重复')
    for key,sha in items.items():
        if (not isinstance(sha,str) or len(sha)!=64 or any(c not in '0123456789abcdef' for c in sha)
                or type(mapping[key])!=int or verified.get(mapping[key])!=sha):
            raise ValueError('作品摘要不符')
    labels = {}
    for row in reviews:
        key = row['id']
        if (row.get('source')!='human' or row.get('manifest')!=expected or key not in items
                or mapping[key] in labels or row.get('albums')!=manifest['albums']):
            raise ValueError('非本次人工核对或重复记录')
        signs = {'onlyA':(1,-1),'onlyB':(-1,1),'both':(1,1),'neither':(-1,-1),'unsure':()}
        if row['decision'] not in signs:
            raise ValueError('决定不明确')
        labels[mapping[key]] = dict(zip(manifest['albums'],signs[row['decision']]))
    return {v:y for v,y in labels.items() if y}


def stratify(strata,seed=17):
    rng = random.Random(seed)
    result = {}
    seen = set()
    for label,ids in sorted(strata.items()):
        if seen.intersection(ids) or len(set(ids))!=len(ids):
            raise ValueError('作品族跨层重复')
        seen.update(ids)
        shuffled = rng.sample(ids,len(ids))
        n = len(ids)//4
        if n<1:
            raise ValueError('分层样本不足')
        for part,values in [('train',shuffled[:2*n]),('dev',shuffled[2*n:3*n]),('blind',shuffled[3*n:])]:
            result.setdefault(part,[]).extend(values)
    return result


def fixture():
    rng = np.random.default_rng(17)
    truth,features,strata = {},{},{}
    for j,label in enumerate(('A','B','AB','other','empty','style')):
        for i in range(32):
            v = 32*j+i
            strata.setdefault(label,[]).append(v)
            truth[v] = {k for k in 'AB' if k in label}
            regions = []
            style = rng.normal(size=16)*.16
            for r in range(14):
                x = rng.normal(size=16)*.22+style
                x[2+i%4] += .8
                if label=='style':
                    x[i%2]+=.45
                for c,k in enumerate('AB'):
                    if k in truth[v]:
                        x[c] += (1.2 if r in (c+1,5+c*2) else .46 if r==0 else .05)
                regions.append(unit(x))
            features[v]=regions
    return truth,features,stratify(strata)


def report():
    truth,features,split = fixture()
    blind = split['blind']
    both = {v for v in blind if len(truth[v])==2}
    empty = {v for v in blind if not truth[v]}
    print('''# OC 合成对照 · 2027-01-02

仅验证受控向量和排序流程。种子 17，每层 32 个独立作品族，甲、乙、合绘、第三角色、空场景、近似画风各按 16 / 8 / 8 分入训练、预留调参、盲测。全部裁剪随族隔离，预留集未用于选参。每角色训练 32 正 64 负，盲测 16 正 32 负。每个角色取前 10 项核对，双命中指两个列表都含该合绘，误报为无目标进入任一列表。AP 分母包含漏检。耗时及 tracemalloc 峰值只覆盖 CPU 排序及拟合，不含编码、显存或解释器基线。

|分支|角色|P@10|R@10|AP|双命中|无目标误报|合并核对|毫秒|峰值 KiB|
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|''')
    for method,n in [('旧多参考',5),('整图岭',1),('五窗岭',5),('补查岭',14),
                     ('局部对应模拟',5),('加配色模拟',5),('加边缘模拟',5)]:
        tracemalloc.start()
        start=time.perf_counter()
        metrics,sets=[],[]
        for c,k in enumerate('AB'):
            train = [(v,v,1 if k in truth[v] else -1,
                      features[v][c+1 if k in truth[v] else 0]) for v in split['train']]
            rows = [(v,r,x) for v in blind for r,x in enumerate(features[v][:n])]
            if '岭' in method:
                model,_ = fit_binary(train)
                hits = aggregate_regions(score_blocks(model,rows))
            else:
                refs = [x for _,_,y,x in train if y==1][:12]
                neg = [x for _,_,y,x in train if y==-1]
                def detail(x):
                    return (x.reshape(1,-1),x if method!='局部对应模拟' else None,
                            unit(x[2:]) if method=='加边缘模拟' else None)
                def enhance(v,r,x):
                    return max(fusion(float(x@a),detail(x),detail(a)) for a in refs)
                hits = rank(((v,v,r,x) for v,r,x in rows),refs,neg,
                            enhance=enhance if '模拟' in method else None)
            flags = np.array([int(k in truth[v]) for v,_,_ in hits])
            total=sum(k in truth[v] for v in blind)
            ap = sum(flags*np.cumsum(flags)/np.arange(1,len(flags)+1))/total
            sets.append({v for v,_,_ in hits[:10]})
            metrics.append((k,sum(flags[:10])/10,sum(flags[:10])/total,ap))
        ms = (time.perf_counter()-start)*1000
        peak = tracemalloc.get_traced_memory()[1]/1024
        tracemalloc.stop()
        union = set.union(*sets)
        for k,p,r,ap in metrics:
            print(f'|{method}|{k}|{p:.3f}|{r:.3f}|{ap:.3f}|{len(both.intersection(*sets))}/8|'
                  f'{len(empty & union)}/24|{len(union)}|{ms:.1f}|{peak:.1f}|')
    print("""
模拟增强使用受控向量代理局部、配色和边缘输入，不能评价 DINOv2 或真实图像效果。本表未使用 Qwen，多主体消融见独立模型探测。固定核对预算仅用于对照，产品不以此自动认领。未取得真实盲测授权与完整身份标注，原设计第 7 节门槛保持不变。跨画师、定位、小目标、真实误报和资源验收待完成，默认仍为原检索。

复现时按任务书设置 PYTHONPATH 后运行 .venv/Scripts/python tests/subject_benchmark.py。独立评测可调用 checked_labels，传入含 albums 和 items 的清单、可信规范 JSON 摘要、本次编号映射、逐版本已复核 SHA-256 和人工记录。函数只返回评测标签，不写主库。""")


if __name__=='__main__':
    report()
