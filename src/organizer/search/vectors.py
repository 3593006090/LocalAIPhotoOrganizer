"""Exact cosine retrieval over versioned SQLite features, bounded working batches."""
from functools import lru_cache
from itertools import batched
import threading

import numpy as np

from ..ai.models import ENCODER, Models


def unit(values):
    vector=np.asarray(values,dtype=np.float32)
    norm=np.linalg.norm(vector)
    if vector.ndim!=1 or not np.isfinite(norm) or not norm:
        raise ValueError("图片向量不可用，请重新分析")
    return vector/norm


class TextSearch:
    """Keep one encoder warm across consecutive queries, with a short idle timeout."""
    def __init__(self):
        self.lock=threading.Lock()
        self.model=None
        self.timer=None

    def release(self):
        with self.lock:
            self._clear()

    def _clear(self):
        if self.timer:
            self.timer.cancel()
            self.timer=None
        if self.model:
            self.model.release()
            self.model=None

    def _expire(self):
        with self.lock:
            if self.timer is threading.current_thread():
                self._clear()

    def __call__(self,query):
        with self.lock:
            if self.timer:
                self.timer.cancel()
            try:
                if self.model is None:
                    self.model=Models(2048)
                result=embed(self.model,query)
            except BaseException:
                self._clear()
                raise
            self.timer=threading.Timer(30,self._expire)
            self.timer.daemon=True
            self.timer.start()
            return result


def embed(model,query):
    cuda=model.torch.cuda
    if model.loaded:
        device=model.loaded[1]
    else:
        device="cuda" if cuda.is_available() and cuda.mem_get_info()[0]>2048*2**20 else "cpu"
    if device=="cuda":
        try:
            return encode(model,query,"cuda")
        except model.torch.cuda.OutOfMemoryError:
            pass
        model.release()
    return encode(model,query,"cpu")


_search=TextSearch()


@lru_cache(maxsize=32)
def text_vector(query):
    if not 0<len(query)<=120:
        raise ValueError("请使用 1 至 120 个字符的简短描述")
    return _search(query)


def release_search():
    _search.release()


def encode(model,query,device):
    model.load(False,device)
    tokens=model.processor(text=[query],padding="max_length",truncation=True,
                           max_length=64,return_tensors="pt").to(device)
    with model.torch.inference_mode():
        output=model.model.get_text_features(**tokens)
        values=getattr(output,"pooler_output",output)
        return unit(values[0].float().cpu().numpy())


def rank(db,where,args,query,source):
    # Reuse the same restricted set as the gallery, before ordering or pagination.
    candidates="SELECT version,vector,dimensions FROM features WHERE encoder=? AND version IN ("+(
        "SELECT version"+where+" AND status IN ('confirmed','pending'))")
    params=(ENCODER,*args)
    if source:
        record=db.execute("""SELECT f.vector FROM features f JOIN library l USING(version)
            WHERE f.encoder=? AND l.version=? AND l.status IN ('confirmed','pending')""",
            (ENCODER,source)).fetchone()
        if not record:
            raise ValueError("参考图还没有可用向量，请先运行“AI 打标签”")
        target=unit(np.frombuffer(record[0],dtype="<f4"))
    else:
        if not db.execute(candidates+" LIMIT 1",params).fetchone():
            return []
        target=text_vector(query)
    rows=db.execute(candidates+" AND dimensions=? AND version!=?",(*params,len(target),source))
    results=[]
    for batch in batched(rows,512):
        matrix=np.stack([np.frombuffer(r["vector"],dtype="<f4") for r in batch])
        norms=np.linalg.norm(matrix,axis=1)
        scores=(matrix@target)/np.maximum(norms,1e-12)
        results.extend((r["version"],float(np.clip(s,-1,1))) for r,s,n in zip(batch,scores,norms)
                       if n>0 and np.isfinite(s))
    return sorted(results,key=lambda pair:(-pair[1],pair[0]))
