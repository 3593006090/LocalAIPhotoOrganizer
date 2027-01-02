"""CPU scoring only, synthetic resident feature blocks."""
from time import perf_counter
import numpy as np
from organizer.subject_learning import score_blocks,aggregate_regions


if __name__=='__main__':
    rng=np.random.default_rng(17)
    features=rng.standard_normal((2048,768),dtype=np.float32)
    model=(np.zeros(768),rng.standard_normal(768))
    print('## 分块排序压测')
    print('\n单角色单窗，循环使用 2048 个合成 768 维特征。只计 CPU 归一化、打分和排序。每档预热一次后重复 10 次，线性插值 P95。未含真实图库解码、范围验证、传输与渲染，不能当作工作区首屏验收。')
    print('\n|作品数|中位毫秒|P95 毫秒|')
    print('|---:|---:|---:|')
    for n in (1000,10000,100000):
        elapsed=[]
        for _ in range(11):
            start=perf_counter()
            ranked=aggregate_regions(score_blocks(model,((i,0,features[i%2048]) for i in range(n))))
            elapsed.append(1000*(perf_counter()-start))
            assert len(ranked)==n
        print(f'|{n}|{np.median(elapsed[1:]):.1f}|{np.percentile(elapsed[1:],95):.1f}|')
