"""Exact cosine retrieval over versioned SQLite features, bounded working batches."""
from functools import lru_cache
from itertools import batched
import threading

import numpy as np

from ..ai.models import ENCODER, Models


def unit(values,*,dtype=np.float32):
    vector=np.asarray(values,dtype=dtype)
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
        return unit(values[0].float().cpu().numpy(),dtype=np.float64)


MAX_FEATURE_BYTES=160*1024*1024


def feature_blocks(db,where,args,cache):
    """Keep one filtered set of exact float32 features, only if the whole set fits."""
    key=(ENCODER,where,tuple(args))
    if cache is not None:
        if key in cache:
            yield from cache[key]
            return
        cache.clear()
    sql="SELECT version,vector,dimensions FROM features WHERE encoder=? AND version IN (SELECT version"+where+")"
    saved=[]
    size=0
    for batch in batched(db.execute(sql,(ENCODER,*args)),512):
        groups={}
        for version,blob,dim in batch:
            if isinstance(blob,bytes) and blob and type(dim)==int and len(blob)==dim*4:
                groups.setdefault(dim,[]).append((version,blob))
        for dim,group in groups.items():
            ids,blobs=zip(*group)
            matrix=np.frombuffer(b"".join(blobs),dtype="<f4").reshape(-1,dim)
            with np.errstate(invalid="ignore",over="ignore"):
                # Accumulate in double precision so a near duplicate cannot
                # collapse to a tie with an exact match before sorting.
                norms=np.sqrt(np.einsum("ij,ij->i",matrix,matrix,dtype=np.float64))
            block=(np.asarray(ids,dtype=np.int64),matrix,norms)
            if cache is not None:
                size+=sum(a.nbytes for a in block)
                if size<=MAX_FEATURE_BYTES:
                    saved.append(block)
                else:
                    saved.clear()
                    cache=None
            yield block
    if cache is not None:
        cache[key]=saved


def rank(db,where,args,query,source,cache=None,*,minimum=None):
    target=None
    if source:
        record=db.execute("""SELECT f.vector,f.dimensions FROM features f JOIN gallery_files l USING(version)
            WHERE f.encoder=?1 AND l.version=?2 AND l.image=(SELECT image FROM versions WHERE id=?2)
            AND l.status IN ('confirmed','pending')""",
            (ENCODER,source)).fetchone()
        if (not record or not isinstance(record[0],bytes) or not record[0]
                or type(record[1])!=int or len(record[0])!=4*record[1]):
            raise ValueError("参考图还没有可用向量，请先运行“AI 打标签”")
        target=unit(np.frombuffer(record[0],dtype="<f4"),dtype=np.float64)
    results=[]
    for ids,matrix,norms in feature_blocks(db,where,args,cache):
        if target is None:
            target=text_vector(query)
        if matrix.shape[1]!=len(target):
            continue
        # Keep reductions inside NumPy, without a threaded BLAS launch per small batch.
        with np.errstate(invalid="ignore",over="ignore",divide="ignore"):
            scores=np.einsum("ij,j->i",matrix,target,dtype=np.float64)/norms
        keep=(ids!=source)&np.isfinite(scores)&np.isfinite(norms)&(norms>0)
        if minimum is not None:
            keep &= scores>=minimum
        clipped=np.clip(scores[keep],-1,1)
        results.extend(zip(ids[keep].tolist(),clipped.tolist()))
    return sorted(results,key=lambda pair:(-pair[1],pair[0]))
