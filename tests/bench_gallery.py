"""Time loopback HTTP routes. --vectors adds 50k simulated features, not model inference."""
import argparse
from http.client import HTTPConnection
from io import BytesIO
import json
from pathlib import Path
from statistics import median
import tempfile
import threading
from time import perf_counter
from unittest.mock import patch

import numpy as np
from PIL import Image

from organizer import storage
from organizer.ai.models import ENCODER,PIPELINE
from organizer.search import vectors
from organizer.web.server import Server
from organizer.web.queries import render_preview
from test_oc import seed, ROOT


def populate(folder,count):
    with storage.database(folder) as db,db:
        db.executemany("INSERT INTO images(id,original_name) VALUES(?,?)",
                       ((i,f"样本{i}.png") for i in range(7,count+1)))
        db.execute("INSERT INTO versions(id,image,task) SELECT id,id,1 FROM images WHERE id>6")
        db.execute("""INSERT INTO files(image,version,key,name,state,last_task,ctime_ns)
                   SELECT id,id,original_name,original_name,'online',1,1700000000000000000+id*1000000000
                   FROM images WHERE id>6""")
        db.execute("INSERT INTO ai_runs(task,config,state) VALUES(1,'{}','done')")
        db.execute("""INSERT INTO ai_predictions(version,pipeline,run,candidate,status,evidence)
                   SELECT id,?,1,'01','pending','{}' FROM versions""",(PIPELINE,))
        db.execute("""INSERT INTO image_tags(version,pipeline,tag,decision,status)
                   SELECT id,?,1,'Y','pending' FROM versions""",(PIPELINE,))


def populate_vectors(folder,count):
    rng=np.random.default_rng(42)
    with storage.database(folder) as db,db:
        db.execute("DELETE FROM features")
        db.executemany("INSERT INTO features VALUES(?,?,?,?)",
            ((i,ENCODER,768,rng.standard_normal(768,dtype=np.float32).tobytes())
             for i in range(1,count+1)))


def measure(server,with_vectors):
    def call(route,data):
        start=perf_counter()
        if route=="list":
            data=dict(data,board=True,grouped=True)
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
            ("paging 100","list",[{"page":i,"pageSize":100} for i in range(1,5)]),
            ("deep paging","list",[{"page":i,"pageSize":100} for i in range(490,494)]),
            ("filename","list",[{"q":"样本"+str(i)} for i in range(2,6)]),
            ("detail","detail",[{"version":i} for i in range(1,5)]),
            ("thumb","thumb",[{"version":i} for i in range(1,5)])]:
            print(name,"median ms",round(median(call(route,d) for d in values),1),flush=True)
        for name,data in [("filtered",{"q":"样本"}),("tag",{"tag":1}),("date",{"fromDate":"2020-01-01"})]:
            pages(name,data)

    def pages(name,data):
        times=[call("list",dict(data,page=i,pageSize=100)) for i in range(6)]
        print(name,"first ms",round(times[0],1),"paging median ms",round(median(times[1:]),1),flush=True)

    run()
    if with_vectors:
        target=vectors.unit(np.random.default_rng(7).standard_normal(768,dtype=np.float32))
        with patch.object(vectors,"text_vector",return_value=target):
            pages("semantic",{"semantic":"测试向量"})
            pages("similar",{"similar":1})
            print("new reference median ms",round(median(
                call("list",{"similar":i,"pageSize":100}) for i in range(2,5)),1),flush=True)
    with server.jobs.gate,storage.database(server.jobs.folder) as writer:
        writer.execute("UPDATE review_settings SET revision=revision+1")
        server.jobs.activity.publish("测试",kind="AI 打标签")
        print("writer transaction open")
        run()


def jpeg_benchmark():
    buf=BytesIO()
    image=Image.effect_noise((4000,3000),40).convert("RGB")
    image.save(buf,"JPEG",quality=85)
    data=buf.getvalue()
    times=[]
    for _ in range(6):
        start=perf_counter()
        result=render_preview({"format":"JPEG"},data)
        times.append((perf_counter()-start)*1000)
        assert Image.open(BytesIO(result)).size==(448,336)
    print("12 MP JPEG render median ms",round(median(times[1:]),1),flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--vectors",action="store_true")
    args=parser.parse_args()
    jpeg_benchmark()
    with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
        folder=seed(Path(tmp))
        populate(folder,50000)
        if args.vectors:
            populate_vectors(folder,50000)
        with Server(folder) as server:
            threading.Thread(target=server.serve_forever,daemon=True).start()
            try:
                measure(server,args.vectors)
            finally:
                server.shutdown()
