"""Frozen, independent multi-label decisions for versioned schemes."""
import json
from hashlib import sha256
from statistics import mean

from . import rules, download
from .models import ENCODER, VLM
from .. import schemes


def parts(text):
    # Even four-byte UTF-8 fallback tokens fit in SigLIP's context.
    return [text[i:i+14] for i in range(0,len(text),14)]


class Candidates:
    def __init__(self, scheme):
        self.model = scheme["model"]
        self.labels = sorted(scheme["labels"], key=lambda t: t["name"])
        self.names = [t["name"] for t in self.labels]
        self.custom = self.labels
        self.conditions = {t["name"]: [t.get("hint", ""), t.get("exclude", "")] for t in self.labels}
        self.pipeline = ENCODER+"+"+(download.LARGE if self.model=="qwen4" else VLM)+"/labels-3"
        self.key = sha256(schemes.dump([self.pipeline, self.model, self.conditions,
                                       [t["id"] for t in self.labels]]).encode()).hexdigest()

    def prompts(self):
        if self.model != "siglip":
            return []
        result = []
        for name, (hint, negative) in self.conditions.items():
            result.extend(parts(name)+parts(hint or f"一张{name}的图片"))
            if negative:
                result.extend(parts(negative))
        return result

    def suggest(self, scores, row, flat):
        start = len(rules.PROMPTS)
        ev = rules.suggest([s[:start] for s in scores], row, flat)
        # Keep sensor, animation and Furry evidence. Multiple compatible labels
        # do not in themselves justify a second opinion.
        ev["reasons"] = [r for r in ev["reasons"] if "主类" not in r]
        ev.update(tagKey=self.key, tagModel=self.model, votes={}, scheme=True)
        if self.model != "siglip":
            ev["needsTags"] = True
            return ev
        for name, (hint, negative) in self.conditions.items():
            end=start+len(parts(name))+len(parts(hint or f"一张{name}的图片"))
            positive = [mean(s[start:end]) for s in scores]
            if name == "照片" and ev["device"] and row["capture_time"]:
                positive = [x+.35 for x in positive]
            if name == "截图" and ev["aspect"] >= 1.75:
                positive = [x+.1 for x in positive]
            start=end+len(parts(negative))
            veto = [max(s[end:start]) for s in scores] if negative else []
            ok = min(positive) >= -8.5 and all(x > y for x,y in zip(positive, veto))
            if min(positive) < -8.5 <= max(positive):
                ev["reasons"].append(name+"帧间冲突")
            elif abs(min(positive)+8.5) < .35 or (veto and abs(mean(veto)-mean(positive)) < .35):
                ev["reasons"].append(name+"证据接近阈值")
            ev["votes"][name] = dict(yes=ok, score=mean(positive), exclude=mean(veto) if veto else None)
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
        evidence.pop("needsTags")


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
    return dict(matches=matches, extras=extras, low=bool(reasons or ev["disputed"]),
                conflict=bool(ev["disputed"] or any("冲突" in r for r in reasons)),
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
