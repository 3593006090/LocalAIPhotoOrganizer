"""Random, proportionally stratified surveys. No prediction or tag writes."""
from collections import Counter, defaultdict
from itertools import batched
import json
import ntpath
import random
import sqlite3
from uuid import uuid4

from .. import storage
from ..ai import frames, models, rules
from . import review, surveys


# The short description doubles as an editable hint in the resulting scheme.
TYPES = {
    "人物合影": "多人合照或集体照",
    "人像": "人物肖像、自拍或人物特写",
    "自然风光": "山川、湖海、森林等自然景色",
    "城市建筑": "楼宇、街道、桥梁或城市天际线",
    "夜景": "夜晚的灯光、街景或星空",
    "花草植物": "花朵或植物的近景照片",
    "动物": "猫狗、鸟类或野生动物照片",
    "美食": "菜肴、甜点、水果或饮品",
    "交通工具": "汽车、飞机、火车或船只",
    "运动": "体育比赛、健身或户外运动",
    "演出活动": "舞台表演、演唱会或大型活动",
    "室内空间": "房间、家具和室内装饰",
    "物品": "商品、设备或日用品特写",
    "聊天截图": "带有对话气泡的聊天界面",
    "游戏画面": "电子游戏界面或游戏截图",
    "截图": "手机或电脑软件界面截图",
    "票据凭证": "发票、收据、车票或订单凭证",
    "文档资料": "书页、文档、笔记或表格",
    "学习课件": "课堂投影、课件或教学板书",
    "图表": "技术图解、统计图或流程图",
    "海报": "图文排版的宣传海报或广告",
    "角色设定图": "角色多视图和配色设计资料",
    "插画": "手绘或数字绘画作品",
    "漫画": "带分镜或对话框的漫画",
    "表情贴图": "聊天表情贴纸或搞笑表情包",
}
SOURCE = """ FROM gallery_files f JOIN tasks t ON t.id=f.last_task
    WHERE f.status IN ('pending','confirmed') AND t.state IN ('done','partial','cancelled')"""


def scopes(db):
    rows = db.execute("SELECT t.id,t.plan,count(*)" + SOURCE + " GROUP BY t.id ORDER BY t.id DESC")
    return [dict(task=task, roots=json.loads(plan)["roots"], total=count) for task,plan,count in rows]


def stratified(groups, count, rng):
    # A random offset carries fractional quotas across strata. Each stratum of
    # size m gets floor or ceil(m*n/N) slots, each file has inclusion chance n/N.
    total = sum(map(len, groups.values()))
    if not total:
        raise ValueError("当前范围没有可抽样的在线图片，请检查索引")
    count = min(count, total)
    keys = list(groups)
    rng.shuffle(keys)
    carry = rng.randrange(total)
    chosen = []
    for key in keys:
        members = groups[key]
        slots, carry = divmod(len(members)*count + carry, total)
        chosen.extend(rng.sample(members, slots))
    rng.shuffle(chosen)
    return chosen


def draw(db, data):
    count, task = data.get("count"), data.get("task")
    if type(count) is not int or not 1 <= count <= 5000:
        raise ValueError("抽样数量请填写 1 至 5000 的整数")
    if type(task) is not int or task < 0:
        raise ValueError("请选择索引范围")
    groups = defaultdict(list)
    sql = "SELECT f.version,f.path,strftime('%Y-%m',f.mtime_ns/1000000000,'unixepoch')" + SOURCE
    if task:
        sql += " AND t.id=?"
    for version,path,month in db.execute(sql, (task,) if task else ()):
        groups[ntpath.dirname(path).casefold(),month].append(version)
    ids = stratified(groups,count,random.SystemRandom())
    items = []
    for v in ids:
        digest, = db.execute("SELECT sha256 FROM versions WHERE id=?", (v,)).fetchone()
        items.append(dict(version=v,sha256=digest))
    revision, = db.execute("SELECT revision FROM review_settings").fetchone()
    return dict(token=uuid4().hex, total=sum(map(len,groups.values())), items=items, revision=revision)


def vocabulary(data):
    # Use the current editor, including not-yet-saved category names.
    names = data.get("names", [])
    if not isinstance(names,list):
        raise ValueError("分类列表无效")
    hints = {} if data.get("onlyCurrent") is True else TYPES.copy()
    for value in names:
        name = review.tag_name(value)
        hints[name] = TYPES.get(name, f"包含{name}的画面")
    if not hints:
        raise ValueError("当前方案没有分类，请先添加候选标签或取消限定")
    return hints


MODEL_NAMES = {"siglip": "SigLIP 2", "qwen": "Qwen3-VL 2B", "qwen4": "Qwen3-VL 4B"}


def selected_model(data):
    key = data.get("model", "siglip")
    if not isinstance(key, str) or key not in MODEL_NAMES:
        raise ValueError("请选择有效的抽样模型")
    return key


def classify_sample(model, key, images, hints):
    try:
        if key != "siglip":
            chosen = model.predict_tags(images, tuple(hints))
            return [[label for label in hints if label in chosen]]
        answers = []
        for scores, _ in model.predict(images):
            rank = dict(zip(hints, scores[len(rules.PROMPTS):], strict=True))
            best = max(rank, key=rank.get)
            answers.append([best] if rank[best] >= -11 else [])
        if len(answers) != len(images):
            raise ValueError("抽样模型输出数量异常")
        return answers
    except Exception as exc:
        if (isinstance(exc, (MemoryError, models.SurveyDeviceError)) or getattr(model, "loading_weights", False) is True
                or str(exc).startswith("4B 模型可用显存不足") or "out of memory" in str(exc).lower()):
            raise
        if len(images) > 1:
            return [classify_sample(model, key, [image], hints)[0] for image in images]
        return [None]


def read_frame(db, item):
    row = review.item(db,item["version"])
    if row["status"] not in ("pending","confirmed") or row["sha256"] != item["sha256"]:
        raise ValueError("样本已变化")
    image, = frames.decode(row,frames.snapshot(row),first_only=True)
    return image


def device_label(model):
    device = getattr(model,"last_device",None)
    return device if isinstance(device,str) else "正在准备设备"


def discover(db, sample, model, items, progress):
    from ..schemes import directory
    features, valid, hints = [], [], {}
    matches = {item["version"]:None for item in items}
    name = MODEL_NAMES[sample["model"]]
    devices = set()
    for i,item in enumerate(items):
        progress(f"{name} · {device_label(model)} · 正在提取画面特征 · {i} / {len(items)}")
        try:
            image = read_frame(db,item)
            vector = model.predict([image],vl="survey-vector")
            devices.add(device_label(model))
        except (MemoryError, sqlite3.Error, models.SurveyDeviceError):
            raise
        except Exception:
            if getattr(model,"loading_weights",False) is True:
                raise
            continue
        valid.append(item)
        features.append(vector)
    if not valid:
        raise ValueError("可用样本不足，请检查图片")
    feature_device = " / ".join(sorted(devices))
    progress(f"{name} · {feature_device} · 已提取 {len(valid)} 张 · 正在用 CPU 分组")
    clusters = list(surveys.groups(features,sample["low"],sample["high"]))
    for i,group in enumerate(clusters,1):
        progress(f"{name} · {device_label(model)} · 正在为相似图片命名 · {i} / {len(clusters)}")
        model.survey_prompt = ("请概括这些图片共同的主题。只返回一个简短中文分类名称，不要解释。"
                               "分类方向："+sample["direction"]+"。避免重复："+ "、".join(hints))
        title = ""
        for idx in group[:3]:
            try:
                image = read_frame(db,valid[idx])
                raw = model.predict([image],vl="survey-title")
                title = directory(review.tag_name(raw.strip().strip('「」“”"')))
                if title.casefold() not in {k.casefold() for k in hints}:
                    break
                title = ""
            except (MemoryError,sqlite3.Error,models.SurveyDeviceError):
                raise
            except Exception as exc:
                if getattr(model,"loading_weights",False) is True or "显存" in str(exc):
                    raise
        if not title:
            title = f"相似图片组 {i}"
            while title in hints:
                title += "组"
        hints[title] = (title+" "+sample["direction"]).strip()[:240]
        for idx in group:
            matches[valid[idx]["version"]] = [title]
    return dict(summary(sample, matches, hints),featureDevice=feature_device,device=device_label(model))


def summary(sample, matches, hints):
    counts = Counter(label for names in matches.values() if names for label in names)
    selected = [name for name,_ in counts.most_common(sample.get("high") or None)]
    for name in hints:
        if len(selected) >= sample.get("low",0):
            break
        if name not in selected:
            selected.append(name)
    keep = set(selected)
    tags = [dict(name=n,hint=hints[n],count=counts[n]) for n in selected]
    filtered = {v:None if names is None else [n for n in names if n in keep] for v,names in matches.items()}
    labels = {v:None if names is None else "、".join(names) for v,names in filtered.items()}
    return dict(model=selected_model(sample),labels=labels,matches=filtered,recommendations=tags,
                failed=sum(x is None for x in filtered.values()),uncertain=sum(x==[] for x in filtered.values()))


def analyze(db, sample, progress):
    if sample["revision"] != db.execute("SELECT revision FROM review_settings").fetchone()[0]:
        raise ValueError("图库已更新，请重新抽样")
    key = selected_model(sample)
    name = MODEL_NAMES[key]
    progress(f"正在校验本地模型 · {name}")
    model = models.Models(2048 if key == "siglip" else 6144, cpu_threads=2, require_encoder=key=="siglip")
    model.gpu_only = sample.get("gpuOnly", False)
    try:
        if key == "qwen4":
            model.enable_large()
        hints = sample.get("hints",TYPES)
        direction = sample.get("direction","")
        model.extra_prompts = [(text+" "+direction).strip() for text in hints.values()]
        if direction:
            model.conditions = {n:[text+" "+direction,""] for n,text in hints.items()}
        items = sample["items"]
        if sample.get("subset"):
            subset = set(sample["subset"])
            items = [item for item in items if item["version"] in subset]
        if sample.get("mode") == "discover":
            return discover(db,sample,model,items,progress)
        labels = {}
        for batch in batched(items, 8 if key == "siglip" else 1):
            progress(f"{name} · {device_label(model)} · 正在分析样本 · {len(labels)} / {len(items)}")
            images, versions = [], []
            for item in batch:
                v = item["version"]
                try:
                    image = read_frame(db,item)
                except (MemoryError, sqlite3.Error, models.SurveyDeviceError):
                    raise
                except Exception:
                    labels[v] = None
                    continue
                images.append(image)
                versions.append(v)
            if images:
                answers = classify_sample(model, key, images, hints)
                for v, matches in zip(versions, answers, strict=True):
                    labels[v] = matches
        progress(f"已分析样本 · {len(labels)} / {len(items)}")
        return dict(summary(sample,labels,hints),device=device_label(model))
    finally:
        model.release()


def run(state, sample):
    try:
        with state.gate, storage.reader(state.folder) as db:
            review.views(db)
            db.execute("PRAGMA query_only=ON")
            result = analyze(db,sample,state.progress)
        message = f"抽样分析已完成，跳过 {result['failed']} 张"
    except KeyboardInterrupt:
        message = "抽样分析已停止，可重新分析"
        result = dict(error=message)
    except Exception as exc:
        message = "抽样分析失败，请检查模型管理中的文件、显存和图片索引后重试"
        if isinstance(exc, (RuntimeError, ValueError)) and str(exc).startswith(("4B ", "仅使用 GPU", "图库已更新", "可用样本不足")):
            message = str(exc)
        result = dict(error=message)
    state.activity.publish(message,False)
    sample["result"] = result
