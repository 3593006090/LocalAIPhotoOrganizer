"""Random, proportionally stratified surveys. No prediction or tag writes."""
from collections import Counter, defaultdict
from itertools import batched
import json
import ntpath
import random
from uuid import uuid4

from .. import storage
from ..ai import frames, models, rules
from . import review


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
    if type(count) is not int or not 1 <= count <= 1000:
        raise ValueError("抽样数量请填写 1 至 1000 的整数")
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


def analyze(db, sample, progress):
    if sample["revision"] != db.execute("SELECT revision FROM review_settings").fetchone()[0]:
        raise ValueError("图库已更新，请重新抽样")
    progress("正在校验本地模型 · SigLIP 2")
    model = models.Models(2048, cpu_threads=2)
    try:
        hints = sample.get("hints",TYPES)
        model.extra_prompts = list(hints.values())
        items = sample["items"]
        labels = {}
        for batch in batched(items, 8):
            progress(f"正在分析样本 · {len(labels)} / {len(items)}")
            images, versions = [], []
            for item in batch:
                v = item["version"]
                try:
                    row = review.item(db,v)
                    if row["status"] not in ("pending","confirmed") or row["sha256"] != item["sha256"]:
                        raise ValueError("样本已变化")
                    image, = frames.decode(row,frames.snapshot(row),first_only=True)
                except (ValueError, OSError, RuntimeError, SyntaxError, EOFError):
                    labels[v] = None
                    continue
                images.append(image)
                versions.append(v)
            if images:
                for v,(scores,_) in zip(versions,model.predict(images),strict=True):
                    rank = dict(zip(hints,scores[len(rules.PROMPTS):],strict=True))
                    best = max(rank,key=rank.get)
                    labels[v] = best if rank[best] >= -11 else ""
        progress(f"已分析样本 · {len(labels)} / {len(items)}")
        counts = Counter(labels.values())
        recommendations = [dict(name=name,hint=hints[name],count=n)
                           for name,n in counts.most_common() if name in hints]
        return dict(labels=labels,recommendations=recommendations,failed=counts[None],
                    uncertain=counts[""])
    finally:
        model.release()


def run(state, sample):
    try:
        with state.gate, storage.reader(state.folder) as db:
            review.views(db)
            db.execute("PRAGMA query_only=ON")
            result = analyze(db,sample,state.progress)
        message = "抽样分析已完成"
    except KeyboardInterrupt:
        message = "抽样分析已停止，可重新分析"
        result = dict(error=message)
    except Exception:
        message = "抽样分析失败，请核对本地模型和索引后重试"
        result = dict(error=message)
    state.activity.publish(message,False)
    sample["result"] = result
