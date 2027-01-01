"""Two passes over the same scan, with a durable checkpoint per image."""
import json
import logging
import sqlite3
from contextlib import closing
from time import monotonic

import numpy as np

from . import frames, prefetch, repository as repo, tagging
from .models import PIPELINE, BatchMemoryError


RAW_DECODER = "jpeg-flip-libraw-1"


def failure(db, run, row, exc, state="failed"):
    if isinstance(exc,sqlite3.Error):
        raise exc
    reason=str(exc).strip() or type(exc).__name__
    logging.warning("版本 %s: %s",row["version"],reason)
    with db:
        repo.mark(db,run,row["version"],state,reason[:300])


def encode(db,run,model,batch,selection):
    try:
        results=model.predict([frame for _,images in batch for frame in images])
        if len(results)!=sum(len(images) for _,images in batch):
            raise ValueError("模型输出数量不匹配")
    except Exception as exc:
        if len(batch)>1:
            for item in batch:
                encode(db,run,model,[item],selection)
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
            evidence=selection.suggest(scores,row,flat)
            if row["format"] == "RAW":
                evidence["rawDecoder"] = RAW_DECODER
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


def batch_status(stage,count,total,started):
    if total is None:
        return f"{stage}已检查 {count} 张"
    speed=count/max(monotonic()-started,0.001)
    left=max(0,total-count)
    eta=f" · 本轮预计还需 {left/speed:.0f} 秒" if left else ""
    return f"{stage}已检查 {count}/{total} 张 · {speed:.1f} 张/秒{eta}"


def first_pass(db, task, retry, run, model, size, progress, total, workers,selection,force):
    source=repo.images(db,task,retry,cached=not force,tag_key=selection.key,scope_run=getattr(selection,"run",None))
    from . import candidates
    def cached(row):
        if force:
            return None
        prev = row["cached_evidence"] or row["old_evidence"]
        if prev and row["format"] == "RAW" and json.loads(prev).get("rawDecoder") != RAW_DECODER:
            return None
        if prev and isinstance(selection,candidates.Candidates):
            if json.loads(prev).get("sourceKey") != selection.source_key(row):
                return None
        return prev
    items=((row,cached(row)) for row in source)
    count=0
    started=monotonic()
    with closing(prefetch.batches(items,size,workers)) as groups:
        for rows in groups:
            if total is not None:
                action="正在读取图片并强制重新识别" if force else "正在读取图片并核验缓存"
                progress(f"{action} · 本批第 {count+1}–{count+len(rows)} 张，共 {total} 张 · 首张 {rows[0][0]['name']}")
            batch=[]
            for row,prev,future in rows:
                try:
                    images=future.result()
                    if prev:
                        frames.check(row)
                        evidence=json.loads(prev)
                        waiting=evidence.get("needsTags") or (not (row["reviewed"] or row["old_second"]) and evidence["reasons"])
                        with db:
                            if row["old_evidence"]:
                                second=json.loads(row["old_second"]) if row["old_second"] else None
                                repo.save(db,run,row["version"],evidence,second=second)
                            repo.mark(db,run,row["version"],"second" if waiting else "cached")
                    else:
                        batch.append((row,images))
                except Exception as exc:
                    failure(db,run,row,exc)
            if batch:
                if total is not None:
                    progress(f"正在用本地模型分类并生成标签 · 本批 {len(batch)} 张 · 首张 {batch[0][0]['name']}")
                encode(db,run,model,batch,selection)
            count+=len(rows)
            detail=device_info(model) if batch else " · 核验缓存或跳过"
            progress(batch_status("第一轮",count,total,started)+detail)


class ReviewWindow:
    """Back off on CUDA pressure, then probe one larger size after stable batches."""
    def __init__(self, maximum):
        self.maximum=self.limit=maximum
        self.cooldown=0
        self.peak=0

    def advance(self,model):
        self.peak=0
        if self.cooldown:
            self.cooldown-=1
            if not self.cooldown:
                self.limit=min(self.limit+1,self.maximum)
                model.group_disabled=False
                if self.limit<self.maximum:
                    self.cooldown=8

    def collect(self,indices,predict,reasons):
        result={}
        while len(indices)>1 and self.limit>1:
            part=indices[:self.limit]
            try:
                values=predict(part)
                if len(values)!=len(part):
                    raise ValueError("模型输出数量不匹配")
            except BatchMemoryError:
                self.limit=max(1,len(part)//2)
                self.cooldown=8
                reasons.add(f"显存不足，降至 {self.limit} 张")
                continue
            except Exception as exc:
                reasons.add("批推理异常，逐张重试")
                logging.info("并行复判失败 %s",type(exc).__name__)
            else:
                self.peak=max(self.peak,len(part))
                for i,value in zip(part,values):
                    if value is None:
                        reasons.add("仅重试格式异常项")
                    else:
                        result[i]=value
            indices=indices[len(part):]
        return result


def review_batch(db,run,model,batch,selection,window):
    window.advance(model)
    choices,grouped,reasons={},{},set()
    still=[i for i,(_,images,_,_) in enumerate(batch) if len(images)==1]
    if len(still)<len(batch):
        reasons.add("动图独立处理")
    if window.limit>1 and (window.cooldown or not getattr(model,"group_disabled",False)):
        tags=[i for i in still if batch[i][2].get("needsTags") and not batch[i][2].get("filenameHint")]
        choices=window.collect(tags,lambda part:model.predict_tag_batch(
            [batch[i][1] for i in part],selection.names),reasons)
        if callable(getattr(model,"predict_group",None)):
            checks=[i for i in still if batch[i][2]["reasons"]]
            grouped=window.collect(checks,lambda part:model.predict_group(
                [(batch[i][1],batch[i][3]) for i in part]),reasons)
    for i,(row,images,evidence,boundary) in enumerate(batch):
        try:
            second=None
            if evidence["reasons"]:
                second=grouped[i] if i in grouped else model.predict(images,vl="boundary" if boundary else True)
            if evidence.get("needsTags"):
                if evidence.get("filenameHint"):
                    if evidence.get("mode")=="assist" and selection.model!="siglip":
                        raw = model.predict_tags(images,selection.names)
                        evidence["visualVotes"] = {n:dict(yes=n in raw,score=None) for n in selection.names}
                    model.filename_hint = evidence["filenameHint"]
                    try:
                        chosen=model.predict_tags(images,selection.names)
                    finally:
                        model.filename_hint = ""
                else:
                    chosen=choices[i] if i in choices else model.predict_tags(images,selection.names)
                selection.refine(evidence,chosen)
        except Exception as exc:
            failure(db,run,row,exc,"review" if isinstance(exc,ValueError) and not evidence.get("scheme") else "failed")
            continue
        try:
            frames.check(row)
            with db:
                repo.save(db,run,row["version"],evidence,second=second)
        except Exception as exc:
            failure(db,run,row,exc)
    mode=f"{window.peak} 张并行" if choices or grouped else "单张"
    if window.cooldown:
        reasons.add(f"并行上限 {window.limit} 张")
    return mode,sorted(reasons)


def second_pass(db,task,retry,run,model,size,progress,show_steps,workers,selection):
    total=None
    if show_steps:
        total=db.execute("SELECT count(*) FROM ai_items WHERE run=? AND state='second'",(run,)).fetchone()[0]
        if not total:
            progress("第一轮结束，没有需要复判的图片")
            return
        progress(f"第一轮结束 · 有 {total} 张图片需要进一步判断，准备复判")
    started=monotonic()
    items=((row,None) for row in repo.images(db,task,retry,cached=True,second_run=run))
    count=0
    large=selection.model=="qwen4"
    review_size=1 if workers==1 else min(size,4)
    window=ReviewWindow(review_size)
    with closing(prefetch.batches(items,review_size,workers,edge=672 if large else 448)) as groups:
        for rows in groups:
            if show_steps:
                action="Qwen 正在看图选标签 · " if selection.model!="siglip" else "正在复判"
                position=str(count+1) if len(rows)==1 else f"{count+1}–{count+len(rows)}"
                progress(f"{action}第 {position} 张，共 {total} 张 · 首张 {rows[0][0]['name']}")
            batch=[]
            for row,_,future in rows:
                try:
                    evidence=json.loads(row["cached_evidence"])
                    boundary="人物与兽人需区分" in evidence["reasons"]
                    batch.append((row,future.result(),evidence,boundary))
                except Exception as exc:
                    failure(db,run,row,exc)
            mode,reasons=review_batch(db,run,model,batch,selection,window)
            count+=len(rows)
            detail=" · ".join([mode+device_info(model),*reasons]) if batch else "读取失败"
            progress(batch_status("复判",count,total,started)+" · "+detail)


def execute(db, task, model, batch_size=4, progress=print, retry=None, total=None, low_usage=False,
            *,tag_model="siglip",use_custom=True,force=False,omit=(),scheme=None,resume=None,scope_ids=None):
    repo.select_task(db,task)
    from . import candidates
    if resume:
        original=candidates.original(db,task,resume)
        scheme,force,retry=original["scheme"],original["force"],original["retry"]
        low_usage,batch_size=original["low_usage"],original["batch"]
    if scheme:
        tag_model=scheme["model"]
        selection=candidates.Candidates(scheme)
        model.conditions=selection.conditions
        versions=candidates.scope(db,task,retry,resume)
        if scope_ids is not None:
            allowed=set(scope_ids)
            versions=[v for v in versions if v in allowed]
            if versions!=scope_ids:
                raise ValueError("筛选范围变化，请重新预览")
        if not versions:
            raise ValueError("没有待识别的图片")
    else:
        model.conditions=None
        selection=tagging.snapshot(db,tag_model,use_custom,omit)
    if tag_model=="qwen4":
        model.enable_large()
    model.extra_prompts=selection.prompts()
    config=json.dumps(dict(pipeline=PIPELINE,batch=batch_size,budget=model.budget,retry=retry,low_usage=low_usage,
                           tagModel=tag_model,omitTags=omit,customCount=len(selection.custom),useCustom=use_custom,force=force))
    with db:
        db.execute("UPDATE ai_runs SET state='interrupted' WHERE state='running'")
        if scheme:
            config=json.dumps(dict(json.loads(config),scheme=scheme,modelVersion=selection.pipeline))
        if resume:
            run=resume
            db.execute("UPDATE ai_runs SET state='running' WHERE id=?", (run,))
        else:
            run=db.execute("INSERT INTO ai_runs(task,config,state) VALUES(?,?,'running')",
                           (task,config)).lastrowid
            if scheme:
                db.executemany("INSERT INTO ai_items VALUES(?,?,'queued',NULL)", ((run,v) for v in versions))
        if scheme:
            if resume:
                # Never allow a stale interrupted second pass to inspect a different run's cache.
                db.execute("UPDATE ai_items SET state='queued' WHERE run=? AND state='second'",(run,))
            selection.run=run
            db.execute("UPDATE review_settings SET revision=revision+1")
    try:
        workers=1 if low_usage else 4
        first_pass(db,task,retry,run,model,batch_size,progress,total,workers,selection,force)
        second_pass(db,task,retry,run,model,batch_size,progress,total is not None,workers,selection)
        if scheme:
            with db:
                db.execute("""UPDATE ai_items SET state='skipped',reason='版本或可见范围已变化'
                    WHERE run=? AND state IN ('second','queued')""",(run,))
        report=repo.results(db,run)
        state="partial" if report["异常"] else "done"
    except BaseException:
        with db:
            db.execute("UPDATE ai_runs SET state='interrupted' WHERE id=?",(run,))
        raise
    finally:
        model.release()
        if tag_model=="qwen4":
            model.large=False
    with db:
        db.execute("UPDATE ai_runs SET state=?,finished=CURRENT_TIMESTAMP WHERE id=?",(state,run))
    return report
