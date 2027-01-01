"""Frozen, independent multi-label decisions for versioned schemes."""
import json
import re
from hashlib import sha256
from statistics import mean

from . import rules, download
from .models import ENCODER, VLM
from .. import schemes


def parts(text):
    # Even four-byte UTF-8 fallback tokens fit in SigLIP's context.
    return [text[i:i+14] for i in range(0,len(text),14)]


def filename_hint(name):
    """Only fixed, local hints. Never insert arbitrary filename text into prompts."""
    text = (name or "").casefold()
    # Android trash keeps the old basename after the expiration timestamp.
    original = re.sub(r"^\.trashed-\d+-", "", text)
    hints = []
    if re.search(r"screen[ _-]?shot|屏幕截图|截屏|截图", text):
        hints.append("疑似屏幕截图")
    elif (re.match(r"^(?:mvimg|img|pxl|dsc)[_ -]?(?:19|20)\d{2}[-_]?(?:0[1-9]|1[0-2])[-_]?(?:0[1-9]|[12]\d|3[01])(?:\D|$)", original)
          or re.match(r"^(?:dsc_?\d{4,5}|img_\d{4}|pict\d{4})\.", original)):
        hints.append("疑似相机照片")
    elif re.match(r"^mmqrcode[_ -]?\d+", original):
        hints.append("疑似二维码")
    if re.search(r"(?:^|[._ -])(?:trash(?:ed)?|recycle(?:d)?)(?:[._ -]|$)|回收站", text):
        hints.append("疑似回收站来源")
    return "、".join(hints)


class Candidates:
    def __init__(self, scheme):
        self.mode = scheme.get("sourceMode","legacy")
        self.roles = {t["name"]:scheme.get("roles",{}).get(str(t["id"])) for t in scheme["labels"]}
        self.model = scheme["model"]
        self.labels = sorted(scheme["labels"], key=lambda t: t["name"])
        self.names = [t["name"] for t in self.labels]
        self.custom = self.labels
        self.conditions = {t["name"]: [t.get("hint", ""), t.get("exclude", "")] for t in self.labels}
        self.pipeline = ENCODER+"+"+(download.LARGE if self.model=="qwen4" else VLM)+"/labels-6"
        self.key = sha256(schemes.dump([self.pipeline, self.model, self.conditions,
                                       [t["id"] for t in self.labels], self.mode, scheme.get("sourceRules",1), sorted(self.roles.items())]).encode()).hexdigest()

    def prompts(self):
        if self.model != "siglip":
            return []
        result = []
        for name, (hint, negative) in self.conditions.items():
            result.extend(parts(name)+parts(hint or f"一张{name}的图片"))
            if negative:
                result.extend(parts(negative))
        return result

    def source_key(self,row):
        from ..sources import source_profile
        p = source_profile(row)
        return [p["capture_strength"],filename_hint(dict(row).get("name"))]

    def suggest(self, scores, row, flat):
        start = len(rules.PROMPTS)
        legacy = self.mode in ("legacy","display")
        ev = rules.suggest([s[:start] for s in scores], row, flat, legacy=legacy)
        strength, clue = self.source_key(row)
        ev.update(sourceKey=[strength,clue],roles=self.roles,mode=self.mode,
                  sourceConflicts=[],visualVotes={},adjustments={})
        if strength=="强" and "屏幕截图" in clue:
            ev["sourceConflicts"].append("screen_capture")
        # Keep sensor, animation and Furry evidence. Multiple compatible labels
        # do not in themselves justify a second opinion.
        ev["reasons"] = [r for r in ev["reasons"] if "主类" not in r]
        if not legacy:
            clue = ""
            if self.mode=="assist" and self.model!="siglip" and any(self.roles.values()):
                if ev["sourceConflicts"]:
                    clue="来源冲突，仅需复核"
                elif strength=="强":
                    clue="存在相机拍摄线索，仍以画面为准"
                elif "屏幕截图" in ev["sourceKey"][1]:
                    clue="存在截屏线索，仍以画面为准"
        if clue:
            ev["filenameHint"] = clue
        ev.update(tagKey=self.key, tagModel=self.model, votes={}, scheme=True)
        if self.model != "siglip":
            ev["needsTags"] = True
            return ev
        for name, (hint, negative) in self.conditions.items():
            end=start+len(parts(name))+len(parts(hint or f"一张{name}的图片"))
            positive = [mean(s[start:end]) for s in scores]
            raw = positive
            if legacy and name == "照片" and ev["device"] and row["capture_time"]:
                positive = [x+.35 for x in positive]
            if legacy and name == "截图" and ev["aspect"] >= 1.75:
                positive = [x+.1 for x in positive]
            if legacy and (("屏幕截图" in clue and name.casefold() in ("截图","屏幕截图","手机截图","截屏","screenshot"))
                    or ("相机照片" in clue and name.casefold() in ("照片","相机照片","手机摄影","摄影","photo"))):
                positive = [x+.25 for x in positive]
            start=end+len(parts(negative))
            veto = [max(s[end:start]) for s in scores] if negative else []
            ev["visualVotes"][name] = dict(score=mean(raw),minimum=min(raw),yes=min(raw)>=-8.5 and all(x>y for x,y in zip(raw,veto)),
                                           adjustable=max(raw)<-8.5 and min(raw)>=-8.85 and all(x>y for x,y in zip(raw,veto)))
            ok = min(positive) >= -8.5 and all(x > y for x,y in zip(positive, veto))
            if min(positive) < -8.5 <= max(positive):
                ev["reasons"].append(name+"帧间冲突")
            elif abs(min(positive)+8.5) < .35 or (veto and abs(mean(veto)-mean(positive)) < .35):
                ev["reasons"].append(name+"证据接近阈值")
            ev["votes"][name] = dict(yes=ok, score=mean(positive), exclude=mean(veto) if veto else None)
        assess(ev)
        # Furry-only ambiguity has its own independent review question.
        if any(reason not in {"兽人边界", "普通动物与兽人证据冲突", "人物与兽人需区分"}
               for reason in ev["reasons"]):
            ev["needsTags"] = True
        return ev

    def refine(self, evidence, chosen):
        if self.model == "siglip":
            for name, vote in evidence["votes"].items():
                vote.update(first=vote["yes"], second=name in chosen)
                if vote["first"] != vote["second"]:
                    vote["yes"] = False
                    evidence["reasons"].append(name + "两轮判断冲突")
        else:
            evidence["votes"] = {n: dict(yes=n in chosen, score=None) for n in self.names}
            if not evidence.get("visualVotes"):
                evidence["visualVotes"] = evidence["votes"].copy()
            elif any(v["yes"]!=(n in chosen) for n,v in evidence["visualVotes"].items()):
                evidence["sourceConflicts"].append("choice_changed")
                evidence["assistedVotes"] = evidence["votes"]
                evidence["votes"] = evidence["visualVotes"].copy()
            assess(evidence)
        evidence.pop("needsTags")


def assess(ev):
    roles, raw = ev["roles"],ev["visualVotes"]
    strength, clue = ev["sourceKey"]
    active = {roles[n] for n,v in raw.items() if v["yes"] and roles.get(n)}
    ev["eventHint"] = "活动线索" in active
    active.discard("活动线索")
    screens = {"截图","应用界面","聊天界面"}
    if active & screens:
        ev["visual"] = next(x for x in ("聊天界面","应用界面","截图") if x in active)
    else:
        ev["visual"] = next(iter(active)) if len(active)==1 else "混合" if active else "未确定"
    conflicts = ev["sourceConflicts"]
    if strength=="强" and active & (screens|{"插画"}):
        conflicts.append("capture_visual")
    if "屏幕截图" in clue and "实拍" in active:
        conflicts.append("screen_photo")
    if ev["mode"]!="assist":
        return
    if (not conflicts and ev["tagModel"]=="siglip" and not ev["disputed"]
            and not any("冲突" in r for r in ev["reasons"]) and not any(v["yes"] for v in raw.values())):
        for name,v in raw.items():
            if not v["adjustable"]:
                continue
            if roles[name]=="实拍" and strength=="强":
                delta = .35
            elif roles[name]=="截图" and "屏幕截图" in clue:
                delta = .25
            else:
                continue
            vote = ev["votes"][name]
            vote["score"] += delta
            vote["yes"] = v["minimum"]+delta>=-8.5
            ev["adjustments"][name] = delta
            if vote["yes"]:
                conflicts.append("choice_changed")
            break
    if conflicts:
        ev["reasons"].append("来源冲突，需人工复核")


def result(ev, second):
    # Furry always requires independent positive visual evidence.
    _, builtin, _ = rules.combine(ev, second)
    if second and "兽人边界" in ev["reasons"] and "存在无细节画面" not in ev["reasons"]:
        if second[1]=="N":
            builtin["Furry"][0]="N"
    votes = {n: dict(v) for n, v in ev["votes"].items()}
    if "Furry" in votes and builtin["Furry"][0] != "Y":
        votes["Furry"]["yes"] = False
    reasons = ev["reasons"]
    if second and second[1] != ev["tags"]["Furry"][0]:
        reasons = reasons + ["兽人判断冲突"]
    matches = [n for n,v in votes.items() if v["yes"]]
    extras = [n for n,v in builtin.items() if v[0]=="Y" and n not in votes]
    conflicts = ev.get("sourceConflicts",[])
    return dict(sourceMode=ev.get("mode","legacy"),assistedVotes=ev.get("assistedVotes",{}),sourceConflicts=conflicts,visual=ev.get("visual","未确定"),eventHint=ev.get("eventHint",False),
                visualVotes=ev.get("visualVotes",{}),adjustments=ev.get("adjustments",{}),filenameHint=ev.get("filenameHint",""),matches=matches, extras=extras, low=bool(reasons or ev["disputed"]),
                conflict=bool(conflicts or ev["disputed"] or any("冲突" in r for r in reasons)),
                votes=votes, reasons=reasons, builtin=builtin, second=second,
                model=ev["tagModel"], description="可能包含"+"、".join(matches+extras)
                if matches or extras else "未匹配到候选标签")


def checkpoint(db, run, version, state, reason):
    config = json.loads(db.execute("SELECT config FROM ai_runs WHERE id=?", (run,)).fetchone()[0])
    if "scheme" not in config or state == "second":
        return
    if state in ("review", "failed"):
        item = dict(matches=[], extras=[], error=reason or "识别失败")
    else:
        from .models import PIPELINE
        raw, second = db.execute("SELECT evidence,second FROM ai_predictions WHERE version=? AND pipeline=?",
                                 (version, PIPELINE)).fetchone()
        item = result(json.loads(raw), json.loads(second) if second else None)
    schemes.publish(db, run, version, config["scheme"], item)


def scope(db, task, retry=None, resume=None):
    from . import repository as repo
    where, args = repo._selection(db, task, retry)
    if resume:
        where += " AND f.version IN (SELECT version FROM ai_items WHERE run=? AND state IN ('queued','second'))"
        args.append(resume)
    return [r[0] for r in db.execute("SELECT f.version"+repo._SOURCES+where+" ORDER BY f.version", args)]


def original(db, task, key):
    row = db.execute("SELECT config FROM ai_runs WHERE id=? AND task=?", (key,task)).fetchone()
    if not row or "scheme" not in (config := json.loads(row[0])):
        raise ValueError("请选择具有方案快照的识别任务")
    return config
