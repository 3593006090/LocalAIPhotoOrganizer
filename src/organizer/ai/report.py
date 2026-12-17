"""Static local report for reviewing suggestions. No scripts or external resources."""
import html
import json
from uuid import uuid4

from .repository import results,run_pipeline
from .models import VLM
from .download import LARGE


def write(db, run, folder):
    pipeline=run_pipeline(db,run)
    stats=results(db,run)
    config=json.loads(db.execute("SELECT config FROM ai_runs WHERE id=?",(run,)).fetchone()[0])
    if config.get("scheme"):
        from . import exports
        return exports.write(db,run,folder,config)
    model=config.get("tagModel","siglip")
    label={"siglip":"SigLIP 2","qwen":"Qwen3-VL 2B","qwen4":"Qwen3-VL 4B NF4"}.get(model,"未知")
    # The pipeline identifier is the shared storage slot for rules-4.
    display=pipeline.replace(VLM,LARGE) if model=="qwen4" else pipeline
    total=sum(stats["处理情况"].values())
    classes="，".join(f"{name} {n} 张" for name,n in stats["主类建议"].items())
    path=folder/f"AI分析-{run}-{uuid4().hex[:8]}.html"
    rows=db.execute("""SELECT i.version,i.state,i.reason,m.original_name AS name,c.label,p.description,
                      p.evidence,t.decision,f.version AS current_version,f.state AS file_state
        FROM ai_items i JOIN versions v ON v.id=i.version
        JOIN images m ON m.id=v.image
        LEFT JOIN files f ON f.image=v.image
        LEFT JOIN ai_predictions p ON p.version=i.version AND p.pipeline=? AND p.run<=i.run
        LEFT JOIN categories c ON c.code=p.candidate
        LEFT JOIN image_tags t ON t.version=i.version AND t.pipeline=p.pipeline
          AND t.tag=(SELECT id FROM tags WHERE name='Furry')
        WHERE i.run=? ORDER BY i.version""",(pipeline,run))
    with path.open("x",encoding="utf8") as out:
        out.write("""<!doctype html><html lang=zh-CN><meta charset=utf-8>
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>本地图片分析</title><style>
body{font:16px/1.65 'Microsoft YaHei',sans-serif;max-width:1100px;margin:5vh auto;padding:20px;color:#163649}
table{border-collapse:collapse;width:100%}td,th{padding:12px;text-align:left;border-bottom:1px solid #cedde4}
th{background:#eff6f8}td{overflow-wrap:anywhere}small{color:#50626b}
</style><h1>本地图片分析</h1>
<p>所有建议均待人工审核。尚未校准置信度，没有移动或修改原图。</p>""")
        out.write(f'<p>标签模型 · {label}</p>')
        out.write(f'<p>任务 #{run} · 共 {total} 张 · 异常 {len(stats["异常"])} 张</p>')
        out.write("<p>主类建议（不含失败项） · "+html.escape(classes or "无")+"</p>")
        out.write("""<table><thead><tr><th>原始文件名</th><th>版本与索引状态</th><th>主类建议</th><th>兽人建议</th><th>内容摘要</th><th>复判原因或异常</th></tr></thead><tbody>""")
        for row in rows:
            failed=row["state"]=="failed"
            reason=row["reason"]
            if failed or row["state"]=="review":
                reason=reason or "未记录异常详情"
            elif not row["evidence"]:
                reason=reason or "原任务建议不可用"
            elif not reason and row["evidence"]:
                reason="、".join(json.loads(row["evidence"])["reasons"])
            status="当前版本"
            if row["current_version"]!=row["version"]:
                status="旧版本，预览不可用"
            elif row["file_state"]!="online":
                status="文件不可用"
            values=[row["name"],f'#{row["version"]} · {status}',"处理失败" if failed else row["label"] or "待确认",
                    "—" if failed else {"Y":"是","N":"否"}.get(row["decision"],"待确认"),
                    "—" if failed else row["description"] or "—",reason or "无需复判"]
            out.write("<tr>"+"".join("<td>"+html.escape(value)+"</td>" for value in values)+"</tr>")
        out.write("</tbody></table><p><small>"+html.escape(display)+"</small></p></html>")
    return path
