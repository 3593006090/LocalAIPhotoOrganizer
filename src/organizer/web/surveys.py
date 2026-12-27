"""Project-local, explicitly saved survey snapshots and visual grouping."""
import json
from datetime import datetime
from uuid import uuid4

from .. import projects, storage
from . import review


def configure(sample, data, key, hints):
    mode = data.get("mode", "preset")
    low, high = data.get("min", 0), data.get("max", 0)
    direction = data.get("direction", "")
    subset = data.get("subset")
    if subset is not None:
        if not isinstance(subset, list) or not subset or not all(type(v) is int for v in subset):
            raise ValueError("请选择要重新分析的图片")
        ids = set(subset)
        if not ids.issubset({item["version"] for item in sample["items"]}):
            raise ValueError("抽样范围已变化")
    if mode not in ("preset", "discover") or not isinstance(direction, str) or len(direction)>240:
        raise ValueError("请检查分类模式与方向说明")
    if mode == "discover" and key == "siglip":
        raise ValueError("自主发现请选用 2B 或 4B")
    if type(low) is not int or type(high) is not int or not (low == high == 0 or 1 <= low <= high <= 100):
        raise ValueError("分类数量请填写 1 至 100 的整数，最小值不能超过最大值")
    if low > len(subset or sample["items"]) or mode == "preset" and low > len(hints):
        raise ValueError("目标类别数超过样本数或候选分类数，请调小数量")
    sample.update(gpuOnly=data.get("gpuOnly") is True,mode=mode, low=low, high=high, direction=direction.strip(),
                  model=key, hints=hints, subset=subset)


def groups(features, low, high):
    """Cosine clustering with distinct anchors, including duplicate images."""
    import numpy as np
    x = np.asarray(features, dtype=np.float32)
    n = len(x)
    if low > n:
        raise ValueError("可用样本不足，请减少分类数量")
    ceiling = min(n, high or 20)
    anchors = [int((x @ x.mean(axis=0)).argmax())]
    similarity = x @ x[anchors[0]]
    while len(anchors) < ceiling:
        similarity[anchors] = 2
        i = int(similarity.argmin())
        if len(anchors) >= max(1, low) and similarity[i] >= .72:
            break
        anchors.append(i)
        similarity = np.maximum(similarity, x @ x[i])
    centers = x[anchors]
    for _ in range(6):
        assignment = (x @ centers.T).argmax(axis=1)
        assignment[anchors] = np.arange(len(anchors))
        centers = np.stack([x[assignment == i].mean(axis=0) for i in range(len(anchors))])
        centers /= np.maximum(np.linalg.norm(centers, axis=1, keepdims=True), 1e-8)
    for i, center in enumerate(centers):
        members = np.flatnonzero(assignment == i)
        yield members[np.argsort(-(x[members] @ center))].tolist()


def history(state, action, data):
    path = storage.internal_file(state.folder, "lpo-surveys-v1.json")
    records = json.loads(path.read_text(encoding="utf8"))["surveys"] if path.exists() else {}
    uid = data.get("id")
    if action == "save":
        sample = state.sample
        if not sample or sample["token"] != data.get("token") or not sample.get("result") or "error" in sample["result"]:
            raise ValueError("请先完成抽样分析")
        edit = data.get("edit")
        if not isinstance(edit,dict) or not isinstance(edit.get("tags"),list):
            raise ValueError("请检查抽样分类")
        tags, picks = edit["tags"], edit.get("picks")
        for tag in tags:
            if not isinstance(tag,dict) or not isinstance(tag.get("hint",""),str):
                raise ValueError("抽样分类格式错误")
            review.tag_name(tag.get("name"))
        if (not isinstance(picks,list) or len(picks) != len(sample["items"]) or
                any(ids is not None and (not isinstance(ids,list) or
                    any(type(i) is not int or not 0 <= i < len(tags) for i in ids)) for ids in picks)):
            raise ValueError("抽样编辑数据不完整")
        title = review.tag_name(data.get("title"))
        uid = uuid4().hex
        records[uid] = dict(title=title, saved=datetime.now().isoformat(timespec="seconds"),
                            sample=dict(sample,result={k:v for k,v in sample["result"].items() if k in ("model","device","featureDevice")}),
                            edit=dict(scope=edit.get("scope","0"),tags=tags,picks=picks))
        projects.write_state(path, {"surveys":records})
    elif action in ("load", "delete"):
        if uid not in records:
            raise ValueError("未找到该抽样记录")
        if action == "delete":
            del records[uid]
            projects.write_state(path, {"surveys":records})
        else:
            record = records[uid]
            state.sample = dict(record["sample"], token=uuid4().hex)
            return dict(sample=state.sample, edit=record["edit"])
    elif action != "list":
        raise ValueError("未知抽样操作")
    return dict(rows=[dict(id=k, title=v["title"], saved=v["saved"], count=len(v["sample"]["items"]))
                      for k,v in reversed(records.items())])
