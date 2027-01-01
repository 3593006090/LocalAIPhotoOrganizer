"""Candidate generation. Margins are raw evidence, never probabilities."""
from statistics import mean
import re

CLASSES = {
    "04": ("学习资料", "数学公式、学习笔记、工程光路图或教程技术示意图"),
    "01": ("照片", "a real photograph taken with a camera"),
    "02": ("截图", "a screenshot of a phone or computer interface with menus and windows"),
    "03": ("插画", "digital art, a drawing, cartoon illustration or comic"),
    "05": ("其他", "a simple abstract pattern, solid color or texture sample"),
}
FURRY = ["anthropomorphic furry animal character with a muzzle, fur and animal body",
         "kemono chibi furry character reference sheet, sticker or comic",
         "stylized feral furry original character with distinctive markings"]
NEGATIVE = ["a real animal photograph", "a generic cartoon pet",
            "human with only animal ears or a tail", "person wearing animal clothing",
            "a scene without furry characters"]
TAGS = {
    "人物": ("a human person", "a scene without people"),
    "风景": ("landscape scenery", "no landscape"),
    "普通动物": ("a real ordinary animal", "no real animals"),
    "技术图表": ("technical diagram or scientific chart", "not a technical diagram"),
    "漫画": ("a comic panel", "not a comic panel"),
    "设定图": ("illustrated character design reference sheet", "not a character sheet"),
    "表情贴图": ("a cute reaction sticker", "not a sticker"),
}
BUILTIN_TAGS = frozenset(TAGS) | {"截图","Furry"}
PROMPTS = [v[1] for v in CLASSES.values()] + FURRY + NEGATIVE + [
    p for pair in TAGS.values() for p in pair]
QUESTION = """看图分类，禁止抄写图片中的文字。只返回两个词，用空格分隔，不要解释。
第一个词从 学习资料 照片 截图 插画 其他 未知 中选择。技术图表优先算学习资料。
第二个词从 兽人 非兽人 不确定 中选择。真实动物、普通卡通宠物、只有兽耳的人都属于非兽人。
输出格式示例：照片 非兽人"""
BOUNDARY = """请同时核对人物是否有明显的拟人动物身体、兽吻或独特兽形角色特征。
只有兽耳、尾巴或动物服饰的人类属于非兽人。普通真实动物和普通卡通宠物属于非兽人。
明确的兽人、兽人设定图、兽人贴图和有独特设计的四足兽角色属于兽人。看不清时选不确定。"""
RETRY = """请用两个大写英文字母分类，禁止解释、转录文字或描述画面。
第一个字母：A 照片，B 截图，C 插画，D 学习资料（含技术图表），E 其他，U 不确定。
第二个字母：Y 明确的拟人动物或兽形原创角色，N 非兽人（含普通动物、仅有兽耳的人），U 不确定。
不能判断时输出 UU。"""


def parse_codes(text):
    pair=re.fullmatch(r"([ABCDEU])\s*([YNU])",text.strip())
    if pair is None:
        raise ValueError("复判结果未通过格式检查")
    return [dict(zip("ABCDEU",("01","02","03","04","05","00")))[pair[1]],pair[2]]


def parse(text):
    parts = re.split(r"[\s，,、；;]+",text.strip().rstrip("。."))
    labels = {label:code for code,(label,_) in CLASSES.items()} | {"未知":"00"}
    furry = {"兽人":"Y","非兽人":"N","不确定":"U"}
    if len(parts)!=2 or parts[0] not in labels or parts[1] not in furry:
        raise ValueError("复判结果未通过格式检查")
    return [labels[parts[0]],furry[parts[1]]]


def suggest(frame_scores, row, low_detail=False, *, legacy=True):
    scores = list(map(mean, zip(*frame_scores, strict=True)))
    classes = dict(zip(CLASSES,scores))
    ranked = sorted(classes,key=classes.get,reverse=True)
    reasons = []
    if low_detail:
        reasons.append("存在无细节画面")
    device = bool(row["model"] or row["make"])
    aspect = max(row["width"],row["height"])/max(1,min(row["width"],row["height"]))
    if legacy and device and row["capture_time"]:
        classes["01"] += 0.35
        if ranked[0] != "01":
            reasons.append("设备与视觉证据冲突")
    if legacy and aspect >= 1.75:
        classes["02"] += 0.1
    peak = max(classes.values())
    close = [k for k in CLASSES if peak-classes[k] <= 0.5]
    candidate = close[0]
    if len(close)>1 or peak-sorted(classes.values())[-2]<1.0:
        reasons.append("多个主类接近")
    if peak < -12 or candidate=="05":
        reasons.append("主类证据不足或需要核对其他类")
    if len({max(CLASSES,key=dict(zip(CLASSES,s)).get) for s in frame_scores})>1:
        reasons.append("动画帧冲突")
    start = len(CLASSES)
    middle = start+len(FURRY)
    end = middle+len(NEGATIVE)
    def margin(s):
        return max(s[start:middle])-max(s[middle:end])
    furry = margin(scores)
    decision = "Y" if furry>=2.5 else "N" if furry<=-1 else "U"
    if decision=="U" or any(margin(s)*furry<0 for s in frame_scores):
        reasons.append("兽人边界")
        decision = "U"
    tags = {"Furry":[decision,furry]}
    disputed = []
    for i,name in enumerate(TAGS):
        a,b = scores[end+i*2:end+i*2+2]
        threshold = 3 if name=="人物" else 1
        tags[name] = ["Y" if a-b>=threshold else "N" if a-b<=-1 else "U",a-b]
        if len(frame_scores)>1:
            margins=[frame[end+i*2]-frame[end+i*2+1] for frame in frame_scores]
            if min(margins)<=-1 and max(margins)>=threshold:
                tags[name][0]="U"
                disputed.append(name)
    if candidate=="04" and classes["02"]>=peak-1:
        tags["截图"]=["Y",classes["02"]]
    if tags["普通动物"][0]=="Y" and decision=="Y":
        tags["Furry"][0]="U"
        reasons.append("普通动物与兽人证据冲突")
    elif tags["人物"][0]=="Y" and decision=="Y":
        reasons.append("人物与兽人需区分")
    return dict(primary=candidate, scores=classes, tags=tags, reasons=reasons,
                device=device, aspect=round(aspect,3), raw=scores, disputed=disputed)


def custom_matches(evidence):
    if "存在无细节画面" in evidence["reasons"] or "动画帧冲突" in evidence["reasons"]:
        return []
    return evidence.get("custom",[])


def combine(evidence, second=None):
    main = evidence["primary"]
    tags = {k:list(v) for k,v in evidence["tags"].items()}
    if evidence["reasons"]:
        if second is None:
            main = None
            tags["Furry"][0]="U"
        else:
            code, furry = second
            if code=="00":
                main = None
            elif {code,main}=={"04","02"} and tags["技术图表"][0]=="Y":
                main="04"
                tags["截图"]=["Y",evidence["scores"]["02"]]
            elif code!=main:
                # Priority may have selected the runner-up. Only resolve this
                # tie when both models independently support the same leader.
                scores=evidence["scores"]
                winner=max(scores,key=scores.get)
                lead=scores[winner]-max(v for k,v in scores.items() if k!=winner)
                main=code if (code==winner and 0<lead<=0.5 and scores[winner]>=-12
                              and code!="05" and "多个主类接近" in evidence["reasons"]) else None
            if furry!=tags["Furry"][0]:
                tags["Furry"][0]="U"
    if "存在无细节画面" in evidence["reasons"] or "动画帧冲突" in evidence["reasons"]:
        main=None
        for tag in tags.values():
            tag[0]="U"
    for name in evidence.get("omitted",()):
        tags.pop(name,None)
    names = [k for k,(v,_) in tags.items() if v=="Y"]
    names.extend(name for _,name,_ in custom_matches(evidence))
    label = CLASSES[main][0] if main else "类别待确认"
    description = label + ("，可能包含" + "、".join(names) if names else "")
    return main,tags,description
