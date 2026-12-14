"""Two passes over the same scan, with a durable checkpoint per image."""
import json
import logging
import sqlite3
from contextlib import closing

import numpy as np

from . import frames, prefetch, repository as repo, rules
from .models import PIPELINE


def failure(db, run, row, exc, state="failed"):
    if isinstance(exc,sqlite3.Error):
        raise exc
    reason=str(exc).strip() or type(exc).__name__
    logging.warning("版本 %s: %s",row["version"],reason)
    with db:
        repo.mark(db,run,row["version"],state,reason[:300])


def encode(db,run,model,batch):
    try:
        results=model.predict([frame for _,images in batch for frame in images])
        if len(results)!=sum(len(images) for _,images in batch):
            raise ValueError("模型输出数量不匹配")
    except Exception as exc:
        if len(batch)>1:
            for item in batch:
                encode(db,run,model,[item])
        else:
            failure(db,run,batch[0][0],exc)
        return
    cursor=0
    for row,images in batch:
        subset=results[cursor:cursor+len(images)]
        cursor+=len(images)
        try:
            scores,vectors=zip(*subset)
            flat=any(max(hi-lo for lo,hi in im.getextrema())<4 for im in images)
            evidence=rules.suggest(scores,row,flat)
            vector=np.mean(vectors,axis=0)
            norm=np.linalg.norm(vector)
            if not np.isfinite(norm) or norm<=0:
                raise ValueError("无效特征向量")
            frames.check(row)
            with db:
                repo.save(db,run,row["version"],evidence,vector/norm)
        except Exception as exc:
            failure(db,run,row,exc)


def device_info(model):
    name=getattr(model,"last_device",None)
    return f" · {name}" if isinstance(name,str) else ""


def first_pass(db, task, retry, run, model, size, progress):
    items=((row,repo.previous(db,row["version"])) for row in repo.images(db,task,retry))
    count=0
    with closing(prefetch.batches(items,size)) as groups:
        for rows in groups:
            batch=[]
            for row,prev,future in rows:
                try:
                    images=future.result()
                    if prev:
                        frames.check(row)
                        waiting=json.loads(prev["evidence"])["reasons"] and not prev["second"]
                        with db:
                            repo.mark(db,run,row["version"],"second" if waiting else "cached")
                    else:
                        batch.append((row,images))
                except Exception as exc:
                    failure(db,run,row,exc)
            if batch:
                encode(db,run,model,batch)
            count+=len(rows)
            detail=device_info(model) if batch else " · 核验缓存或跳过"
            progress(f"第一轮已检查 {count} 张{detail}")


def review_batch(db,run,model,batch):
    grouped=None
    if (len(batch)>1 and all(len(images)==1 for _,images,_,_ in batch)
            and not getattr(model,"group_disabled",False)
            and callable(getattr(model,"predict_group",None))):
        try:
            results=model.predict_group([(images,boundary) for _,images,_,boundary in batch])
            if len(results)==len(batch):
                grouped=results
        except Exception as exc:
            logging.info("转为逐张复判 %s",exc)
    for i,(row,images,evidence,boundary) in enumerate(batch):
        try:
            second=grouped[i] if grouped else model.predict(images,vl="boundary" if boundary else True)
            frames.check(row)
            with db:
                repo.save(db,run,row["version"],evidence,second=second)
        except Exception as exc:
            failure(db,run,row,exc,"review" if isinstance(exc,ValueError) else "failed")
    return grouped is not None


def second_pass(db,task,retry,run,model,size,progress):
    items=((row,None) for row in repo.images(db,task,retry)
           if db.execute("SELECT 1 FROM ai_items WHERE run=? AND version=? AND state='second'",
                         (run,row["version"])).fetchone())
    count=0
    review_size=4 if size>=8 else min(size,2)
    with closing(prefetch.batches(items,review_size)) as groups:
        for rows in groups:
            batch=[]
            for row,_,future in rows:
                try:
                    evidence=json.loads(repo.previous(db,row["version"])["evidence"])
                    boundary="人物与兽人需区分" in evidence["reasons"]
                    batch.append((row,future.result(),evidence,boundary))
                except Exception as exc:
                    failure(db,run,row,exc,"review" if isinstance(exc,ValueError) else "failed")
            grouped=review_batch(db,run,model,batch)
            count+=len(rows)
            mode=f"{len(batch)} 张并行" if grouped else "单张"
            detail=mode+device_info(model) if batch else "读取失败"
            progress(f"复判已检查 {count} 张 · {detail}")


def execute(db, task, model, batch_size=4, progress=print, retry=None):
    repo.select_task(db,task)
    config=json.dumps(dict(pipeline=PIPELINE,batch=batch_size,budget=model.budget,retry=retry))
    with db:
        db.execute("UPDATE ai_runs SET state='interrupted' WHERE state='running'")
        run=db.execute("INSERT INTO ai_runs(task,config,state) VALUES(?,?,'running')",
                       (task,config)).lastrowid
    try:
        first_pass(db,task,retry,run,model,batch_size,progress)
        second_pass(db,task,retry,run,model,batch_size,progress)
        report=repo.results(db,run)
        state="partial" if report["异常"] else "done"
    except BaseException:
        with db:
            db.execute("UPDATE ai_runs SET state='interrupted' WHERE id=?",(run,))
        raise
    finally:
        model.release()
    with db:
        db.execute("UPDATE ai_runs SET state=?,finished=CURRENT_TIMESTAMP WHERE id=?",(state,run))
    return report
