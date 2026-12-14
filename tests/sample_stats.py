"""Anonymous diagnostics only. Model agreement is not ground truth."""
from collections import Counter
import json



def analyze(db):
    from organizer.validation import labels
    from organizer.web import queries
    items=labels.predictions(db)
    print("blind items",len(items),"library",queries.library(db,{})["total"])
    reasons,conflict,flags,labels=Counter(),Counter(),Counter(),Counter()
    for row in db.execute("SELECT evidence,second,candidate,description FROM ai_predictions"):
        ev=json.loads(row["evidence"])
        reasons.update(ev["reasons"])
        furry=ev["tags"]["Furry"][0]
        if row["second"]:
            category,tag=json.loads(row["second"])
            flags[(furry,tag)]+=1
            if category!=ev["primary"]:
                conflict[(ev["primary"],category)]+=1
        labels["missing_description"]+=int(not row["description"])
        labels["furry_only"]+=int(bool(ev["reasons"]) and set(ev["reasons"])<={"兽人边界","普通动物与兽人证据冲突"})
        labels["person_furry"]+=int(furry=="Y" and ev["tags"]["人物"][0]=="Y")
        labels["photo_furry"]+=int(furry=="Y" and ev["primary"]=="01")
        labels["study_without_chart"]+=int(ev["primary"]=="04" and ev["tags"]["技术图表"][0]!="Y")
        labels["other_sticker"]+=int(ev["primary"]=="05" and ev["tags"]["表情贴图"][0]=="Y")
    print("reasons",dict(reasons),"cross",dict(conflict),"tags",dict(flags),"checks",dict(labels))
    print("positive",dict(db.execute("""SELECT t.name,count(*) FROM image_tags a JOIN tags t ON t.id=a.tag
          WHERE a.decision='Y' GROUP BY t.name""")))
    print("unique",db.execute("SELECT count(DISTINCT sha256) FROM files").fetchone()[0],flush=True)
    print("sticker by class",dict(db.execute("""SELECT coalesce(p.candidate,'U'),count(*) FROM ai_predictions p
        JOIN image_tags a USING(version,pipeline) JOIN tags t ON t.id=a.tag
        WHERE a.decision='Y' AND t.name='表情贴图' GROUP BY p.candidate""")))
    print("duplicate disagreements",db.execute("""SELECT count(*) FROM (
        SELECT f.sha256 FROM files f JOIN ai_predictions p USING(version)
        JOIN image_tags a USING(version,pipeline) JOIN tags t ON t.id=a.tag
        WHERE t.name='Furry' GROUP BY f.sha256
        HAVING count(distinct coalesce(p.candidate,'U')||a.decision)>1)""").fetchone()[0])

