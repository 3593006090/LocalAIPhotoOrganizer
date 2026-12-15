"""Snapshot the visible custom vocabulary for a single local tagging run."""
from dataclasses import dataclass
from functools import cached_property
from hashlib import sha256
import json
import re
from statistics import mean

from . import rules


@dataclass(frozen=True)
class Tagging:
    model: str
    custom: tuple

    @cached_property
    def key(self):
        if self.model=="siglip" and not self.custom:
            return ""  # compatible with the original rules-4 evidence
        return self.model+"-1-"+sha256(json.dumps(self.custom).encode()).hexdigest()

    def prompts(self):
        if self.model=="qwen":
            return []
        return [p for _,name in self.custom for p in (f"一张{name}的图片",name)]

    def suggest(self,scores,row,flat):
        offset=len(rules.PROMPTS)
        evidence=rules.suggest([s[:offset] for s in scores],row,flat)
        evidence.update(tagKey=self.key,tagModel=self.model,custom=[])
        if self.model=="qwen":
            evidence["needsTags"]=True
            return evidence
        for i,(tag,name) in enumerate(self.custom):
            start=offset+2*i
            # Average two raw logits per frame. Require support in every
            # sampled frame. This heuristic is not a calibrated probability.
            values=[(s[start]+s[start+1])/2 for s in scores]
            if min(values)>=-8.5:
                evidence["custom"].append([tag,name,mean(values)])
        return evidence

    def refine(self,model,images,evidence):
        names=list(rules.TAGS)+[name for _,name in self.custom]
        chosen=model.predict_tags(images,names)
        for name in rules.TAGS:
            evidence["tags"][name]=["U" if name in evidence["disputed"] else
                                    "Y" if name in chosen else "N",None]
        evidence["custom"]=[[tag,name,None] for tag,name in self.custom if name in chosen]
        evidence.pop("needsTags")


def snapshot(db,model="siglip",use_custom=True):
    if model not in ("siglip","qwen") or type(use_custom)!=bool:
        raise ValueError("请选择有效的标签模型和自定义标签设置")
    version=db.execute("PRAGMA user_version").fetchone()[0]
    if not use_custom or version<3:
        return Tagging(model,())
    sql="""SELECT t.id,n.name,t.name FROM tags t JOIN tag_names n ON n.tag=t.id
           WHERE NOT EXISTS(SELECT 1 FROM tag_routes r WHERE r.source=t.id)"""
    if version>=5:
        sql+=" AND NOT EXISTS(SELECT 1 FROM oc_groups g WHERE g.tag=t.id)"
    custom=tuple((tag,name) for tag,name,key in db.execute(sql+" ORDER BY t.id")
                 if key not in rules.BUILTIN_TAGS and name not in rules.BUILTIN_TAGS)
    return Tagging(model,custom)


def question(names):
    labels=json.dumps(names,ensure_ascii=False).replace("<",r"\u003c")
    return ("请看图，从给定的候选标签中选择与图片内容直接相关的所有标签。"
            "只能使用候选标签中的原词，不要自行添加。只输出JSON数组，无匹配则输出[]。候选标签："+labels)


def parse_selection(text,names):
    text=text.strip()
    block=re.fullmatch(r"```(?:json)?\s*(.*?)\s*```",text,re.S|re.I)
    try:
        values=json.loads(block[1] if block else text)
    except ValueError:
        raise ValueError("标签列表未通过格式检查") from None
    if not isinstance(values,list) or not all(isinstance(v,str) for v in values):
        raise ValueError("标签列表未通过格式检查")
    matched=set(names).intersection(values)
    if values and not matched:
        raise ValueError("模型未按候选标签列表返回结果")
    return matched
