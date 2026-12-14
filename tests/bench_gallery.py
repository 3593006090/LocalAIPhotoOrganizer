"""Time the loopback HTTP routes with a synthetic catalog and six small PNGs."""
from http.client import HTTPConnection
import json
from pathlib import Path
from statistics import median
import tempfile
import threading
from time import perf_counter

from organizer import storage
from organizer.ai.models import PIPELINE
from organizer.web.server import Server
from test_oc import seed, ROOT


def populate(folder,count):
    with storage.database(folder) as db,db:
        db.executemany("INSERT INTO images(id,original_name) VALUES(?,?)",
                       ((i,f"样本{i}.png") for i in range(7,count+1)))
        db.execute("INSERT INTO versions(id,image,task) SELECT id,id,1 FROM images WHERE id>6")
        db.execute("""INSERT INTO files(image,version,key,name,state,last_task)
                   SELECT id,id,original_name,original_name,'online',1 FROM images WHERE id>6""")
        db.execute("INSERT INTO ai_runs(task,config,state) VALUES(1,'{}','done')")
        db.execute("""INSERT INTO ai_predictions(version,pipeline,run,candidate,status,evidence)
                   SELECT id,?,1,'01','pending','{}' FROM versions""",(PIPELINE,))
        db.execute("""INSERT INTO image_tags(version,pipeline,tag,decision,status)
                   SELECT id,?,1,'Y','pending' FROM versions""",(PIPELINE,))


def measure(server):
    def call(route,data):
        start=perf_counter()
        client=HTTPConnection(server.host,timeout=30)
        try:
            client.request("POST","/"+route,json.dumps(data),
                           {"Origin":server.origin,"X-Review":server.token})
            result=client.getresponse()
            body=result.read()
            assert result.status==200,body[:120]
            if route=="list":
                assert json.loads(body)["items"]
        finally:
            client.close()
        return (perf_counter()-start)*1000

    def run():
        print("first page ms",round(call("list",{}),1),flush=True)
        for name,route,values in [
            ("paging","list",[{"page":i} for i in range(1,5)]),
            ("filename","list",[{"q":"样本"+str(i)} for i in range(2,6)]),
            ("detail","detail",[{"version":i} for i in range(1,5)]),
            ("thumb","thumb",[{"version":i} for i in range(1,5)])]:
            print(name,"median ms",round(median(call(route,d) for d in values),1),flush=True)

    run()
    with server.jobs.gate,storage.database(server.jobs.folder) as writer:
        writer.execute("UPDATE review_settings SET revision=revision+1")
        server.jobs.activity.publish("测试",kind="AI 打标签")
        print("writer transaction open")
        run()


if __name__=="__main__":
    with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
        folder=seed(Path(tmp))
        populate(folder,50000)
        with Server(folder) as server:
            threading.Thread(target=server.serve_forever,daemon=True).start()
            try:
                measure(server)
            finally:
                server.shutdown()
