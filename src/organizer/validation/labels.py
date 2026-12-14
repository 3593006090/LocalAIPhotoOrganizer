"""One independent human vote per unique file. Unknown answers never count as negatives."""
from contextlib import closing,contextmanager
import sqlite3

from ..organize.winfiles import safe
from ..web.review import CATEGORIES

APP_ID=0x53473831
FIELDS=("主类","Furry","表情贴图")


@contextmanager
def database(folder):
    safe(folder).mkdir(exist_ok=True)
    path=folder/"labels.sqlite3"
    for suffix in ("","-journal","-wal","-shm"):
        file=safe(folder/(path.name+suffix))
        if file.exists() and (not file.is_file() or file.stat().st_nlink!=1):
            raise ValueError("盲评数据库路径不安全")
    fresh=not path.exists()
    if fresh:
        path.touch(exist_ok=False)
    with closing(sqlite3.connect(path)) as db:
        if fresh:
            db.executescript(f"""BEGIN IMMEDIATE;
                CREATE TABLE votes(digest TEXT PRIMARY KEY, category TEXT, furry TEXT, sticker TEXT);
                PRAGMA application_id={APP_ID};
                PRAGMA user_version=1;
                COMMIT;""")
        if (db.execute("PRAGMA application_id").fetchone()[0]!=APP_ID or
                db.execute("PRAGMA user_version").fetchone()[0]!=1):
            raise ValueError("盲评数据库格式不匹配，已停止")
        yield db


def save(db,key,answers):
    main,furry,sticker=answers
    if main not in (*CATEGORIES,"U") or furry not in ("Y","N","U") or sticker not in ("Y","N","U"):
        raise ValueError("请为三项选择答案，不确定时可以选“不确定”")
    with db:
        db.execute("""INSERT INTO votes VALUES(?,?,?,?) ON CONFLICT(digest) DO UPDATE SET
                   category=excluded.category,furry=excluded.furry,sticker=excluded.sticker""",
                   (key,main,furry,sticker))


def records(db):
    return {key:tuple(values) for key,*values in db.execute("SELECT * FROM votes")}


def predictions(db):
    from ..ai.models import PIPELINE
    rows=db.execute("""SELECT f.version,f.sha256,p.candidate,t.name,a.decision FROM files f
        JOIN ai_predictions p ON p.version=f.version AND p.pipeline=?
        JOIN image_tags a ON a.version=p.version AND a.pipeline=p.pipeline
        JOIN tags t ON t.id=a.tag WHERE t.name IN ('Furry','表情贴图') ORDER BY f.version""",(PIPELINE,))
    items={}
    for version,key,main,tag,value in rows:
        v,answers=items.setdefault(key,(version,[main or "U","U","U"]))
        if v==version:
            answers[FIELDS.index(tag)]=value
    return items


def metrics(items,votes):
    results={}
    for field in FIELDS:
        i=FIELDS.index(field)
        pairs=[(votes[k][i],prediction[i]) for k,(_,prediction) in items.items()
               if k in votes and votes[k][i]!="U"]
        for code,name in (CATEGORIES.items() if i==0 else [("Y",field)]):
            actual=sum(a==code for a,b in pairs)
            suggested=sum(b==code for a,b in pairs)
            hits=sum(a==b==code for a,b in pairs)
            negatives=len(pairs)-actual
            results[name]=dict(n=len(pairs),actual=actual,suggested=suggested,hits=hits,
                precision=hits/suggested if suggested else None,
                recall=hits/actual if actual else None,
                f1=2*hits/(suggested+actual) if suggested+actual else None,
                false_positive=(suggested-hits)/negatives if negatives else None,
                uncertain=sum(b=="U" for a,b in pairs))
    return results


def summary(items,votes):
    def percent(x):
        return "—" if x is None else f"{x:.1%}"
    lines=["仅限已回答样本的 AI 建议。自动确认关闭，覆盖率 0%。",
           "每份相同内容只计一次。人工不确定项不计分。— 表示没有分母。"]
    for name,d in metrics(items,votes).items():
        lines.append(f"{name}　人工判为此类 {d['actual']}，建议 {d['suggested']}，命中 {d['hits']}\n"
                     f"精确率 {percent(d['precision'])}　召回率 {percent(d['recall'])}　"
                     f"F1 {percent(d['f1'])}　误报率 {percent(d['false_positive'])}")
    lines.append("少量自选样本只能用来排查问题，不能作为整库准确率。")
    return "\n".join(lines)

