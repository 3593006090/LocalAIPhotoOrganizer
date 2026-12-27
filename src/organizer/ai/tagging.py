"""Snapshot the visible custom vocabulary for a single local tagging run."""
from dataclasses import dataclass
from functools import cached_property
from hashlib import sha256
import json
import re
from statistics import mean

from . import rules

BUILTINS=(*rules.TAGS,"截图","Furry")


@dataclass(frozen=True)
class Tagging:
    model: str
    custom: tuple
    omitted: tuple=()

    @cached_property
    def names(self):
        return [n for n in rules.TAGS if n not in self.omitted]+[n for _,n in self.custom]

    @cached_property
    def key(self):
        if self.model=="siglip" and not self.custom and not self.omitted:
            return ""  # compatible with the original rules-4 evidence
        payload=(self.custom,self.omitted) if self.omitted else self.custom
        return self.model+"-1-"+sha256(json.dumps(payload).encode()).hexdigest()

    def prompts(self):
        if self.model!="siglip":
            return []
        return [p for _,name in self.custom for p in (f"一张{name}的图片",name)]

    def suggest(self,scores,row,flat):
        offset=len(rules.PROMPTS)
        evidence=rules.suggest([s[:offset] for s in scores],row,flat)
        evidence.update(tagKey=self.key,tagModel=self.model,custom=[],omitted=self.omitted)
        if self.model!="siglip":
            evidence["needsTags"]=bool(self.names)
            return evidence
        for i,(tag,name) in enumerate(self.custom):
            start=offset+2*i
            # Average two raw logits per frame. Require support in every
            # sampled frame. This heuristic is not a calibrated probability.
            values=[(s[start]+s[start+1])/2 for s in scores]
            if min(values)>=-8.5:
                evidence["custom"].append([tag,name,mean(values)])
        return evidence

    def refine(self,evidence,chosen):
        for name in rules.TAGS:
            if name in self.omitted:
                continue
            evidence["tags"][name]=["U" if name in evidence["disputed"] else
                                    "Y" if name in chosen else "N",None]
        evidence["custom"]=[[tag,name,None] for tag,name in self.custom if name in chosen]
        evidence.pop("needsTags")


def snapshot(db,model="siglip",use_custom=True,omit=()):
    if model not in ("siglip","qwen","qwen4") or type(use_custom)!=bool:
        raise ValueError("请选择有效的标签模型和自定义标签设置")
    if not isinstance(omit,(tuple,list)) or not all(isinstance(k,str) for k in omit):
        raise ValueError("标签选择无效")
    omit=set(omit)
    omitted=tuple(n for n in BUILTINS if n in omit)
    version=db.execute("PRAGMA user_version").fetchone()[0]
    if not use_custom or version<3:
        return Tagging(model,(),omitted)
    sql="""SELECT t.id,n.name,t.name FROM tags t JOIN tag_names n ON n.tag=t.id
           WHERE NOT EXISTS(SELECT 1 FROM tag_routes r WHERE r.source=t.id)"""
    if version>=5:
        sql+=" AND NOT EXISTS(SELECT 1 FROM oc_groups g WHERE g.tag=t.id)"
    custom=tuple((tag,name) for tag,name,key in db.execute(sql+" ORDER BY t.id")
                 if key not in rules.BUILTIN_TAGS and name not in rules.BUILTIN_TAGS and str(tag) not in omit)
    return Tagging(model,custom,omitted)


def options(db):
    """Group merged model keys under the one visible tag the user can select."""
    aliases={key:name for key,name in db.execute("""
        SELECT t.name,coalesce(n.name,d.name) FROM tags t LEFT JOIN tag_routes r ON r.source=t.id
        LEFT JOIN tags d ON d.id=CASE WHEN r.source IS NULL THEN t.id ELSE r.target END
        LEFT JOIN tag_names n ON n.tag=d.id""")}
    groups={}
    for key in BUILTINS:
        name=aliases.get(key,key)
        if name:
            groups.setdefault(name,[]).append(key)
    for tag,name in snapshot(db).custom:
        groups.setdefault(name,[]).append(str(tag))
    return groups


def use_tag_names(names,conditions):
    return bool(conditions and set(names).intersection(("截图","屏幕截图","手机截图","截屏","照片","相机照片")))


def question(names, conditions=None, *, large=False, filename_hint=""):
    labels=json.dumps(names,ensure_ascii=False).replace("<",r"\u003c")
    if use_tag_names(names,conditions):
        def quote(value):
            return json.dumps(value,ensure_ascii=False).replace("<",r"\u003c")
        lines=[]
        for name in names:
            hint,exclude=conditions[name]
            line=quote(name)
            if hint:
                line+=" 识别说明 "+quote(hint)
            if exclude:
                line+=" 排除 "+quote(exclude)
            lines.append(line)
        # Small models sometimes echo whole numbered rows. Use names for these schemes.
        language="in Chinese" if all(any("\u4e00"<=c<="\u9fff" for c in n) for n in names) else "exactly as listed"
        if "兽装照片" in names and "兽人插画" in names:
            instruction=(
                "先判断画面载体，再找主体。实拍有真实光影、透视和材质。拍到电脑、纸张仍是实拍。"
                "仅完整的软件界面算截图，按支付凭证、游戏等具体用途同时标注。绘画软件中的作品不算独立插画。"
                "根据毛绒质感和环境区分真人穿戴的兽装与绘制角色。忽略背景路人和次要物件。"
                if large else
                "请识别图中最主要的事物。区分实拍、绘画和软件界面。不要选择背景中的物品。")
            clue="仅画面有歧义时参考："+filename_hint+"。 " if filename_hint else ""
            return (instruction+"按下列标签说明与排除条件分类。禁止转录图片文字。\n"
                    +"\n".join(lines)+"\n"+clue+"从以下名称中选择所有明确匹配的标签："+labels+
                    "。只输出标签原名的 JSON 数组，无匹配输出 []。")
        # Keep the concise 4B binary prompt. Expanding it caused out-of-list
        # answers on drawings when no illustration label was available.
        if large and len(names)<=2:
            prefix=("文件名弱线索："+filename_hint+"。仅在画面不明确时参考，以可见内容为准。\n") if filename_hint else ""
            guide=prefix+"Classify the whole image. A screenshot has visible UI such as toolbars, settings or buttons. A plain photograph has no UI. Do not transcribe. "
        elif large:
            guide=("Classify the whole image by its outer frame. First determine how it was captured. "
                   "Real-world perspective, a laptop keyboard, a paper edge or a desk around a document indicate a camera photo, even if the subject shows software or text. "
                   "A flat app interface with toolbars, status bar, navigation or drawing controls is a screenshot. "
                   "Photos and drawings inside that UI are embedded content, not the medium of the whole image. "
                   "Standalone cartoons, sketches and graphics are not camera photos. "
                   "Apply user criteria and exclusions independently. Other content tags may coexist. Do not transcribe. ")
        else:
            guide=("Classify the whole image. Visible app controls at the edges = screenshot, even with art or photos inside. "
                   "A physical laptop or paper on a desk = photo. Standalone cartoons, drawings and graphics are neither photos nor screenshots. "
                   "Follow each tag's rules. Do not transcribe. ")
        if filename_hint and not (large and len(names)<=2):
            guide+="Only break visual ties with this weak hint: "+filename_hint+". "
        return (guide+"Candidate tags:\n"
                +"\n".join(lines)
                +f"\nReturn only a JSON array of matching tag names {language}. If none match, return [].")
    prefix=("文件名弱线索："+filename_hint+"。仅在画面不明确时参考，以可见内容为准。\n") if filename_hint else ""
    if conditions:
        rows = [[i,n,*conditions[n]] for i,n in enumerate(names,1)]
        return prefix+("请看图，禁止转录文字。逐项判断候选标签，排除条件符合则不选。"
                "每行格式为[编号,标签,识别说明,排除条件]。只输出选中编号组成的JSON数组，"
                "例如[1]，无匹配输出[]。候选列表："+json.dumps(rows,ensure_ascii=False).replace("<",r"\u003c"))
    return prefix+("请看图，从给定的候选标签中选择与图片内容直接相关的所有标签。"
            "只能使用候选标签中的原词，不要自行添加。只输出JSON数组，无匹配则输出[]。候选标签："+labels)


def parse_selection(text,names,numbered=False):
    text=text.strip()
    block=re.fullmatch(r"```(?:json)?\s*(.*?)\s*```",text,re.S|re.I)
    try:
        values=json.loads(block[1] if block else text)
    except ValueError:
        raise ValueError("标签列表未通过格式检查") from None
    if numbered and isinstance(values,list) and values and all(
            type(v) is int and 1<=v<=len(names) for v in values):
        return {names[v-1] for v in values}
    if not isinstance(values,list) or not all(isinstance(v,str) for v in values):
        raise ValueError("标签列表未通过格式检查")
    matched=set(names).intersection(values)
    if values and not matched:
        raise ValueError("模型未按候选标签列表返回结果")
    return matched
