"""Local, version-specific source evidence. Never read image files here."""
from datetime import datetime
import json
import re
import unicodedata

RULES = 1
DEVICES = {"apple · iphone 14": "手机", "apple · iphone 15 pro": "手机",
           "sony · ilce-7m4": "独立相机", "sony · xq-ct72": "手机",
           "canon · canon eos r5": "独立相机", "google · pixel 8": "手机"}
VISUAL = ("实拍", "截图", "插画", "聊天界面", "应用界面", "混合", "未确定")
ROLES = VISUAL[:5] + ("活动线索",)


def clean(value):
    text = " ".join(unicodedata.normalize("NFKC", str(value or "")).strip("\x00 ").split()).casefold()
    return "" if text in {"unknown", "n/a", "na", "none", "null", "-", "未知", "0", "undefined"} else text


def model_key(make, model):
    return clean(make)+" · "+clean(model) if clean(model) else ""


def source_profile(row, device_map=None, rules_version=RULES):
    from .ai.candidates import filename_hint
    r = dict(row)
    status = r.get("exif_status", r.get("status"))
    make, model, lens = [clean(r.get(k)) for k in ("make", "model", "lens")]
    key = model_key(make, model)
    stamp = clean(r.get("capture_time"))
    try:
        clock = datetime.fromisoformat(stamp[:10].replace(":", "-")+stamp[10:]) if len(stamp)>=16 else None
    except ValueError:
        clock = None
    offset = clean(r.get("offset"))
    if not re.fullmatch(r"[+-](?:0[0-9]|1[0-3]):[0-5][0-9]|[+-]14:00", offset):
        offset = ""
    strength = "无"
    if clock and clock.tzinfo:
        offset = clock.isoformat()[-6:]
    if not status or status == "error" or r.get("damaged"):
        meta = "读取异常" if status else "未读取"
        clock = None
    elif status == "absent":
        meta = "未读到支持字段"
        clock = None
    elif model and (clock or lens):
        meta, strength = "有拍摄依据", "强"
    elif model or (make and clock):
        meta, strength = "有拍摄依据", "弱"
    else:
        meta = "仅部分字段"
    screen = "屏幕截图" in filename_hint(r.get("name"))
    reasons = [code for code, value in (("model", model), ("time", clock), ("lens", lens),
               ("make", make), ("screen", screen)) if value]
    return dict(meta=meta, capture_strength=strength, model=key or "未知",
                device=(device_map or {}).get(key, DEVICES.get(key, "未知")),
                lens="有镜头" if lens else "无镜头", screen=screen,
                time_source="拍摄时间" if clock else "无有效拍摄时间",
                clock=clock.replace(tzinfo=None).isoformat() if clock else "", offset=offset,
                reason_codes=reasons, conflicts=["screen_capture"] if screen and strength=="强" else [],
                rules=rules_version)


def preferences(db):
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='source_preferences'").fetchone():
        row = db.execute("SELECT body FROM source_preferences").fetchone()
        if row:
            return json.loads(row[0])
    return {}


def profiles(db, ids, prefs):
    events = {}
    if prefs.get("eventTags"):
        for v,n in db.execute("""SELECT version,name FROM manual_tags JOIN names ON names.id=tag
                WHERE present=1 AND tag IN (SELECT value FROM json_each(?))
                AND version IN (SELECT value FROM json_each(?))""",(json.dumps(prefs["eventTags"]),json.dumps(ids))):
            events.setdefault(v,[]).append(n)
    for row in db.execute("""SELECT f.version,f.name,e.status,e.make,e.model,e.lens,e.capture_time,e.offset,
            s.evidence,d.state phase FROM gallery_files f LEFT JOIN exif e USING(version)
            LEFT JOIN decisions d USING(version) LEFT JOIN suggestions s ON s.version=f.version AND s.run=d.run
            WHERE f.version IN (SELECT value FROM json_each(?))""", (json.dumps(ids),)):
        v = row["version"]
        p = source_profile(row, prefs.get("devices"))
        ev = json.loads(row["evidence"] or "{}")
        manual = prefs.get("manual", {}).get(str(v), {})
        p.update(manual=manual, visual=manual.get("visual", ev.get("visual",
                 "未确定" if ev and not ev.get("error") else "未分析")))
        p["device"] = manual.get("device", p["device"])
        p["conflicts"] = sorted(set(p["conflicts"] + ev.get("sourceConflicts", [])))
        if p["capture_strength"]=="强" and p["visual"] in ("插画","截图","应用界面","聊天界面"):
            if "capture_visual" not in p["conflicts"]:
                p["conflicts"].append("capture_visual")
        if p["screen"] and p["visual"]=="实拍" and "screen_photo" not in p["conflicts"]:
            p["conflicts"].append("screen_photo")
        p["review"] = (["来源冲突"] if p["conflicts"] else []) + (
            [p["meta"]] if p["meta"] in ("读取异常", "未读取") else []) + (
            ["模型不确定"] if ev.get("low") or p["visual"]=="未确定" else [])
        p["quick"] = []
        if p["screen"]:
            p["quick"].append("截屏命名")
        if p["capture_strength"]!="无" and p["model"] in prefs.get("favorites", []):
            p["quick"].append("常用设备候选")
        if not p["conflicts"] and p["device"] in ("手机","独立相机"):
            p["quick"].append(p["device"]+"（无冲突）")
        if p["visual"]=="实拍" and p["capture_strength"]=="无":
            p["quick"].append("可能转存的实拍")
        p["scene"] = "活动候选" if ev.get("eventHint") else "未定"
        p["event"] = events.get(v,[])
        yield v, p


def explanation(p):
    codes = dict(model="型号", time="拍摄时间", lens="镜头", make="厂商", screen="截屏命名")
    return " · ".join(filter(None, [p["meta"], "依据"+p["capture_strength"], p["device"],
        "、".join(codes[c] for c in p["reason_codes"]), p["visual"],
        p["clock"]+(p["offset"] or "（设备本地时间）") if p["clock"] else p["time_source"],
        "、".join(p["review"]), "、".join(p["event"])]))
