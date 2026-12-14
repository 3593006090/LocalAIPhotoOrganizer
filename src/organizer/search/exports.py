"""No disk writes. The user chooses when to download a local report."""
import csv
from html import escape
from io import StringIO

HEAD=["组号","类型","文件名","字节数","分辨率","原始路径","当前路径","SHA-256","相似度","依据"]


def lines(result):
    for number,group in enumerate(result["groups"],1):
        for obj in group["items"]:
            yield [number,group["kind"],obj["name"],obj["size"],f'{obj["width"]}×{obj["height"]}',
                   obj["original_path"],obj["path"],obj["sha256"],obj["score"],obj["method"]]


def cell(value):
    if isinstance(value,str) and value.lstrip().startswith(("=","+","-","@")):
        return "'"+value
    return value


def report(result,kind):
    out=StringIO()
    if kind=="csv":
        writer=csv.writer(out)
        writer.writerow(HEAD)
        for row in lines(result):
            writer.writerow(list(map(cell,row)))
        return "\ufeff"+out.getvalue()
    if kind!="html":
        raise ValueError("无效报告类型")
    out.write("""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>重复图片清单</title><style>body{font:14px/1.6 sans-serif;color:#163832;margin:3%}
table{border-collapse:collapse;width:100%}td,th{border:1px solid #c4dbd3;overflow-wrap:anywhere;
max-width:22em;padding:8px}th{background:#e4f5ee}</style><h1>重复图片清单</h1>""")
    out.write(f'<p>检查 {result["total"]} 张，完全重复 {result["exact"]} 组，视觉近似 {result["near"]} 组。'
              '相似度相对每组首图，近似项需人工核对。未删除文件。</p>')
    out.write("<table><tr>"+"".join("<th>"+v+"</th>" for v in HEAD)+"</tr>")
    for row in lines(result):
        out.write("<tr>"+"".join("<td>"+escape(str(v))+"</td>" for v in row)+"</tr>")
    out.write("</table>")
    for error in result["errors"]:
        out.write("<p>未检查："+escape(error["path"])+" · "+escape(error["reason"])+"</p>")
    return out.getvalue()+"</html>"
