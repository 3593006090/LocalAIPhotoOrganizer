"""Local V2 exports read frozen suggestions and per-run review history."""
import base64
import csv
from collections import Counter, defaultdict
from html import escape
import json
from pathlib import Path
from uuid import uuid4

from ..web import queries, review
from .. import schemes

FIELDS = ("image_id filename original_path current_path scheme_version suggested_destination "
          "confirmed_destination suggested_tags extra_suggestions tags tag_confidences review_status "
          "file_hash capture_time model_version").split()


def cell(value):
    value=str(value or "")
    return "'"+value if value.lstrip().startswith(("=","+","-","@")) else value


def rows(db, run, config):
    scheme=config["scheme"]
    previous={}
    for version,data in db.execute("""SELECT version,after_json FROM reviews
        WHERE json_extract(after_json,'$.board.run')=? ORDER BY id""",(run,)):
        previous[version]=json.loads(data)["board"]
    for row in db.execute("""SELECT i.version,i.state,i.reason,v.image,v.sha256,m.original_name,m.original_path,
        f.path,e.capture_time,s.evidence,s.recommended,d.state phase,d.selected,d.destination
        FROM ai_items i JOIN versions v ON i.version=v.id JOIN images m ON m.id=v.image
        LEFT JOIN exif e ON e.version=v.id LEFT JOIN files f ON f.version=v.id
        LEFT JOIN suggestions s ON s.run=i.run AND s.version=i.version
        LEFT JOIN decisions d ON d.run=i.run AND d.version=i.version
        WHERE i.run=? ORDER BY s.recommended,i.version""",(run,)):
        version=row["version"]
        ev=json.loads(row["evidence"] or "{}")
        history=previous.get(version,{})
        match=ev.get("matches",[])
        extra=ev.get("extras",[])
        phase=row["phase"] or history.get("state","pending")
        if row["state"]=="failed":
            status="识别失败"
        elif phase=="confirmed":
            status="已确认"
        elif phase=="skipped" or row["state"]=="skipped":
            status="已跳过"
        else:
            status="待复核" if row["recommended"] else "待补选"
        chosen=history.get("selected",[]) if phase=="confirmed" else []
        if row["phase"]:
            chosen=[t["name"] for t in review.tags(db,version) if t["manual"]]
        destination=row["destination"] if row["phase"] else history.get("destination")
        values=[row["image"],row["original_name"],row["original_path"],row["path"],
                f'{scheme["name"]} v{scheme["revision"]}',row["recommended"],destination,
                match,extra,chosen,{n:"未校准" for n in match+extra},status,row["sha256"],row["capture_time"],
                config.get("modelVersion","历史导入")]
        yield version,dict(zip(FIELDS,values,strict=True)),row["reason"] or "、".join(ev.get("reasons",[]))


def write(db,run,folder,config):
    review.views(db)
    base=folder/f"AI分析-{run}-{uuid4().hex[:8]}"
    path=base.with_suffix(".html")
    task,started,finished,seconds=db.execute("""SELECT task,started,finished,
        unixepoch(finished)-unixepoch(started) FROM ai_runs WHERE id=?""",(run,)).fetchone()
    roots=json.loads(db.execute("SELECT plan FROM tasks WHERE id=?",(task,)).fetchone()[0])["roots"]
    keys={"推荐目录":"suggested_destination","确认目录":"confirmed_destination","审核状态":"review_status",
          "方案内建议":"suggested_tags","额外建议":"extra_suggestions","人工标签":"tags"}
    counts=defaultdict(Counter)
    total=changed=confirmed=0
    with base.with_suffix(".csv").open("x",encoding="utf-8-sig",newline="") as csv_file,path.open("x",encoding="utf8") as out:
        writer=csv.writer(csv_file)
        writer.writerow(FIELDS)
        scheme=config["scheme"]
        out.write("""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';img-src data:;style-src 'unsafe-inline'">
<title>LPO · 方案报告</title><style>body{font:15px/1.6 Microsoft YaHei,sans-serif;color:#173934;margin:3vw}
table{border-collapse:collapse;width:100%}td,th{padding:10px;border-bottom:1px solid #ddd;text-align:left;overflow-wrap:anywhere}
th{background:#ecf6ef}a{color:#157260}</style>""")
        out.write(f'<h1>{escape(scheme["name"])} v{scheme["revision"]} · 任务 #{run}</h1>')
        out.write(f'<p>索引 #{task} · {escape("、".join(roots))} · {started} — {finished} UTC · 耗时 {seconds} 秒（含暂停）</p>')
        out.write('<p>'+escape(config.get("modelVersion","旧分类导入"))+' · 各标签未校准 · <a href="#counts">跳到统计与异常清单</a></p>')
        columns=["filename","suggested_destination","confirmed_destination","suggested_tags","extra_suggestions","tags","tag_confidences","review_status"]
        out.write("<table><tr><th>预览</th><th>原文件名</th><th>推荐</th><th>确认</th><th>方案内</th><th>额外</th><th>人工</th><th>置信度</th><th>状态</th><th>原因</th></tr>")
        for version,data,reason in rows(db,run,config):
            total+=1
            for key,field in keys.items():
                value=data[field]
                if value:
                    counts[key].update(value if isinstance(value,list) else [value])
            if data["confirmed_destination"] and data["suggested_destination"]:
                confirmed+=1
                changed+=data["confirmed_destination"]!=data["suggested_destination"]
            display={k:schemes.dump(v) if isinstance(v,(dict,list)) else cell(v) for k,v in data.items()}
            writer.writerow([display[k] for k in FIELDS])
            try:
                source=queries.preview_source(db,version)
                thumb=queries.render_preview(source,queries.frames.snapshot(source),112)
                preview='<img loading="lazy" alt="缩略图" src="data:image/jpeg;base64,'+base64.b64encode(thumb).decode()+'">'
            except Exception as exc:
                preview="无预览 · "+escape(type(exc).__name__)
            out.write('<tr><td>'+preview+'</td>'+''.join('<td>'+escape(display[c])+'</td>' for c in columns)+'<td>'+escape(reason)+'</td></tr>')
        out.write(f'</table><h2 id="counts">共 {total} 张 · 目录改选 {changed} / {confirmed}（有推荐且已确认）</h2>')
        for key in keys:
            out.write('<p>'+key+' · '+escape("，".join(f"{k} {n}" for k,n in counts[key].items()) or "无")+'</p>')
        issues=defaultdict(list)
        for file,stage,reason in db.execute("SELECT path,stage,reason FROM errors WHERE task=?",(task,)):
            category="元数据读取失败" if stage=="exif" else "RAW 解码失败" if Path(file).suffix.lower() in {
                ".cr2",".cr3",".nef",".dng",".arw",".raf",".orf",".rw2",".raw"} else "损坏或不支持及其他扫描异常"
            issues[category].append(f"{file} · {reason}")
        for version,data,reason in rows(db,run,config):
            if data["review_status"]!="已确认":
                issues[data["review_status"]].append(f'{data["original_path"]} · {reason}')
        for key in ("待补选","待复核","已跳过","识别失败","元数据读取失败","RAW 解码失败","损坏或不支持及其他扫描异常"):
            out.write(f"<details><summary>{key} · {len(issues[key])}</summary><pre>"+escape("\n".join(issues[key]))+"</pre></details>")
        out.write("</html>")
    return path
