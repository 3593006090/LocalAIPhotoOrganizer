"""Static local report for reviewing suggestions. No scripts or external resources."""
import html
import json
from uuid import uuid4

from .repository import run_pipeline


def write(db, run, folder):
    pipeline=run_pipeline(db,run)
    path=folder/f"AI分析-{run}-{uuid4().hex[:8]}.html"
    rows=db.execute("""SELECT i.version,i.state,i.reason,f.name,c.label,p.description,
                      p.evidence,p.second,t.decision
        FROM ai_items i JOIN files f ON f.version=i.version
        LEFT JOIN ai_predictions p ON p.version=i.version AND p.pipeline=?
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
<p>所有建议均待人工审核。尚未校准置信度，没有移动或修改原图。</p>
<table><thead><tr><th>文件名</th><th>主类建议</th><th>兽人建议</th><th>内容摘要</th><th>复判原因或异常</th></tr></thead><tbody>""")
        for row in rows:
            failed=row["state"]=="failed"
            reason=row["reason"] or "、".join(json.loads(row["evidence"])["reasons"])
            values=[row["name"],"处理失败" if failed else row["label"] or "待确认",
                    "—" if failed else {"Y":"是","N":"否"}.get(row["decision"],"待确认"),
                    "—" if failed else row["description"],reason or "无需复判"]
            out.write("<tr>"+"".join("<td>"+html.escape(value)+"</td>" for value in values)+"</tr>")
        out.write("</tbody></table><p><small>"+html.escape(pipeline)+"</small></p></html>")
    return path
