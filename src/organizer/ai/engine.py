"""Two passes over the same scan, with a durable checkpoint per image."""
import json
import logging
import sqlite3
from itertools import batched

import numpy as np

from . import frames, repository as repo, rules
from .models import PIPELINE


def failure(db, run, row, exc, state="failed"):
    if isinstance(exc,sqlite3.Error):
        raise exc
    logging.warning("版本 %s: %s",row["version"],exc)
    with db:
        repo.mark(db,run,row["version"],state,str(exc)[:300])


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


def execute(db, task, model, batch_size=4, progress=print, retry=None):
    repo.select_task(db,task)
    config=json.dumps(dict(pipeline=PIPELINE,batch=batch_size,budget=model.budget,retry=retry))
    with db:
        db.execute("UPDATE ai_runs SET state='interrupted' WHERE state='running'")
        run=db.execute("INSERT INTO ai_runs(task,config,state) VALUES(?,?,'running')",
                       (task,config)).lastrowid
    try:
        count=0
        for rows in batched(repo.images(db,task,retry),batch_size):
            batch=[]
            for row in rows:
                try:
                    prev=repo.previous(db,row["version"])
                    if prev:
                        frames.snapshot(row)
                        waiting=json.loads(prev["evidence"])["reasons"] and not prev["second"]
                        with db:
                            repo.mark(db,run,row["version"],"second" if waiting else "cached")
                    else:
                        batch.append((row,frames.read(row)))
                except Exception as exc:
                    failure(db,run,row,exc)
            if batch:
                encode(db,run,model,batch)
            count+=len(rows)
            progress(f"第一轮已检查 {count} 张")
        for row in repo.images(db,task,retry):
            version=row["version"]
            if not db.execute("SELECT 1 FROM ai_items WHERE run=? AND version=? AND state='second'",
                              (run,version)).fetchone():
                continue
            progress(f"复判图片版本 {version}")
            try:
                evidence=json.loads(repo.previous(db,version)["evidence"])
                boundary="人物与兽人需区分" in evidence["reasons"]
                second=model.predict(frames.read(row),vl="boundary" if boundary else True)
                frames.check(row)
                with db:
                    repo.save(db,run,version,evidence,second=second)
            except Exception as exc:
                failure(db,run,row,exc,"review" if isinstance(exc,ValueError) else "failed")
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
