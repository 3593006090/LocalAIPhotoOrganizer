from datetime import date,datetime
from functools import lru_cache


@lru_cache(maxsize=8192)
def date_info(capture,created,modified):
    if capture:
        try:
            return date.fromisoformat(capture[:10].replace(":","-")).isoformat(),"拍摄时间"
        except ValueError:
            pass
    for ns,label in ((created,"文件创建"),(modified,"文件修改")):
        if ns:
            try:
                return datetime.fromtimestamp(ns/1e9).date().isoformat(),label
            except (OSError,OverflowError,ValueError):
                pass
    return "","日期未知"


def conditions(db,data,clauses,args):
    start,end=data.get("fromDate"),data.get("toDate")
    if start and end and start>end:
        raise ValueError("开始日期不能晚于结束日期")
    if start or end:
        db.create_function("photo_day",3,lambda *args:date_info(*args)[0],deterministic=True)
        clauses.append("photo_day(capture_time,ctime_ns,mtime_ns) BETWEEN ? AND ?")
        args.extend([date.fromisoformat(start).isoformat() if start else "0001-01-01",
                     date.fromisoformat(end).isoformat() if end else "9999-12-31"])
