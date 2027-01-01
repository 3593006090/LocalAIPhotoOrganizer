import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from organizer import storage,scan
from organizer.organize import executor,plans,snapshots
from organizer.web import review,board


class Safety(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1])
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.folder=self.root/"db"
        self.db=self.enterContext(storage.database(self.folder))
        self.src=self.root/"来源"
        self.dst=self.root/"输出"
        self.src.mkdir()
        self.dst.mkdir()
        self.pic=self.src/"测试.png"
        Image.new("RGB",(40,40),"green").save(self.pic)
        self.payload=self.pic.read_bytes()
        self.config=scan.plan([self.src],[],self.dst,self.folder)
        scan.run(self.db,self.config,progress=lambda _:None)
        review.upgrade(self.db,self.folder)
        review.views(self.db)
        with self.db:
            self.db.execute("UPDATE review_settings SET config=?",(json.dumps(self.config),))
        self.auth=plans.Authorizations()
        self.choose()
        self.out=self.dst/"01_照片"/self.pic.name

    def choose(self,action="class"):
        revision=self.db.execute("SELECT revision FROM review_settings").fetchone()[0]
        review.apply(self.db,self.folder,dict(action=action,ids=[1],revision=revision,category="01"))
        if action=="class":
            self.accept([1],"照片","01_照片")
        elif action=="pending":
            self.reopen(1)

    def reopen(self,v):
        self.save([dict(version=v,sha256=review.item(self.db,v)["sha256"],stamp=board.info(self.db,v)["stamp"],action="reopen")])

    def save(self,entries):
        rev=self.db.execute("SELECT revision FROM review_settings").fetchone()[0]
        board.save(self.db,self.folder,dict(entries=entries,revision=rev))

    def accept(self,ids,name,path=None):
        entries=[]
        for v in ids:
            b=board.info(self.db,v)
            if b["state"]=="confirmed":
                self.reopen(v)
                b=board.info(self.db,v)
            add=[] if name in {t["name"] for t in b["labels"]} else [dict(name=name,path=path)]
            entries.append(dict(version=v,sha256=review.item(self.db,v)["sha256"],stamp=b["stamp"],
                                selected=[name],target=name,add=add))
        self.save(entries)

    def preview(self,action,**data):
        return self.auth.preview(self.db,self.folder,dict(action=action,**data))["token"]

    def commit(self,token):
        plan=self.auth.consume(self.db,self.folder,token)
        return executor.execute(self.db,self.folder,plan)

    def act(self,action,**data):
        result=self.commit(self.preview(action,**data))
        self.assertFalse(result.get("errors"),result)
        return result

    def operation(self):
        return self.db.execute("SELECT * FROM operations WHERE kind IN ('copy','move') ORDER BY rowid DESC").fetchone()

    def route(self,*names):
        revision=self.db.execute("SELECT revision FROM review_settings").fetchone()[0]
        review.apply(self.db,self.folder,dict(action="custom",ids=[1],names=list(names),revision=revision))
        ids={name:tag for tag,name in review.catalog(self.db).items()}
        return dict(tags=[dict(id=ids[name]) for name in names])

    def test_tag_copy_multiple_and_undo_batch(self):
        rules=self.route("旅行","海边","收藏")
        external=self.root/"独立目录"
        external.mkdir()
        rules["tags"][1]["path"]=str(external)
        rules["tags"][2]["path"]="旅行"
        with self.assertRaises(ValueError):
            self.preview("copy",routing=rules,ids=[1])
        self.accept([1],"旅行")
        preview=self.auth.preview(self.db,self.folder,dict(action="copy",ids=[1]))
        self.assertEqual(len(preview["plan"]["items"]),1)
        self.assertFalse(list(external.iterdir()))
        self.assertFalse(list(self.dst.iterdir()))
        batch=self.commit(preview["token"])["batch"]
        copies=[self.dst/"旅行"/self.pic.name]
        self.assertFalse(list(external.iterdir()))
        self.assertTrue(all(p.read_bytes()==self.payload for p in copies))
        self.act("undo",batch=batch)
        self.assertFalse(any(p.exists() for p in copies))
        self.assertEqual(self.pic.read_bytes(),self.payload)

    def test_tag_move_priority_without_confirmed_category(self):
        self.choose("pending")
        rules=self.route("海边","旅行")
        rules["tags"][0]["path"]="假期/海边"
        output=self.dst/"假期"/"海边"/self.pic.name
        self.accept([1],"海边","假期/海边")
        batch=self.act("move",filter={"tag":rules["tags"][1]["id"]},total=1)["batch"]
        self.assertEqual(output.read_bytes(),self.pic.read_bytes())
        self.assertFalse((self.dst/"旅行").exists())
        self.act("finish",batch=batch)
        self.assertFalse(self.pic.exists())
        self.assertEqual(review.item(self.db,1)["path"],str(output))
        self.act("undo",batch=batch)
        self.assertFalse(output.exists())
        self.assertEqual(self.pic.read_bytes(),self.payload)

    def test_tag_recheck_before_remove(self):
        rules=self.route("食物")
        self.accept([1],review.catalog(self.db)[rules["tags"][0]["id"]])
        batch=self.act("move",ids=[1])["batch"]
        with self.db:
            self.db.execute("UPDATE manual_tags SET present=0")
        with self.assertRaisesRegex(ValueError,"标签"):
            self.preview("finish",batch=batch)
        self.assertTrue(self.pic.exists())
        self.act("undo",batch=batch)

    def test_ai_tag_requires_opt_in_and_confirmed_class(self):
        from organizer.ai import repository
        with self.db:
            self.db.execute("INSERT INTO ai_runs VALUES(1,1,'{}','done',NULL,NULL)")
            repository.save(self.db,1,1,dict(primary="01",scores={"01":2},reasons=[],
                                          tags={"食物":["Y",2]}))
        tag=review.tags(self.db,1)[0]["id"]
        rules=dict(tags=[dict(id=tag)])
        with self.assertRaisesRegex(ValueError,"旧版规则"):
            self.preview("move",routing=rules,ids=[1])
        rules["includeAI"]=True
        with self.assertRaisesRegex(ValueError,"旧版规则"):
            self.preview("move",routing=rules,ids=[1])
        self.choose("pending")
        with self.assertRaisesRegex(ValueError,"旧版规则"):
            self.preview("move",routing=rules,ids=[1])
        self.assertFalse(list(self.dst.iterdir()))

    def test_tag_batch_keeps_originals_after_stale_confirmation(self):
        rules=self.route("旅行")
        self.accept([1],review.catalog(self.db)[rules["tags"][0]["id"]])
        batch=self.act("move",ids=[1])["batch"]
        token=self.preview("finish",batch=batch)
        (self.dst/"旅行"/self.pic.name).write_bytes(b"changed")
        with self.assertRaises(ValueError):
            self.commit(token)
        self.assertEqual(self.pic.read_bytes(),self.payload)

    def test_tag_invalid_destination_and_stale_filter(self):
        rules=self.route("食物")
        for path in ("../坏","待删除/子目录","CON","C:relative",str(self.src),str(self.folder)):
            rules["tags"][0]["path"]=path
            with self.subTest(path=path),self.assertRaises(ValueError):
                self.preview("move",ids=[1],routing=rules)
        with self.assertRaisesRegex(ValueError,"筛选结果"):
            self.preview("copy",filter={"q":"不存在"},total=1)
        self.assertFalse(list(self.dst.iterdir()))

    def test_tag_untagged_and_mixed_undo(self):
        pic2=self.src/"另一张.png"
        pic2.write_bytes(self.payload)
        scan.run(self.db,self.config,progress=lambda _:None)
        with self.db:
            self.db.execute("INSERT INTO review_state(version,category,confirmed) VALUES(2,'01',1)")
        rules=dict(tags=[],untagged=True)
        with self.assertRaises(ValueError):
            self.preview("move",routing=rules,filter={},total=2)
        self.accept([1,2],"手动指定")
        batch=self.act("move",filter={},total=2)["batch"]
        self.act("finish",id=self.operation()["id"])
        self.assertEqual(len(list(self.src.iterdir())),1)
        self.act("undo",batch=batch)
        self.assertFalse((self.dst/"未分类").exists())
        self.assertFalse(list((self.dst/"手动指定").iterdir()))
        self.assertEqual(self.pic.read_bytes(),pic2.read_bytes())

    def test_tag_filter_more_than_one_page(self):
        rules=self.route("旅行")
        for n in range(100):
            (self.src/f"photo{n}.png").write_bytes(self.payload)
        scan.run(self.db,self.config,progress=lambda _:None)
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO manual_tags SELECT id,?,1 FROM versions",(rules["tags"][0]["id"],))
        self.accept([1],"旅行")
        self.accept(list(range(2,102)),"旅行")
        args=dict(filter={"tag":rules["tags"][0]["id"],"pageSize":10},total=101)
        batch=self.act("move",**args)["batch"]
        self.assertEqual(len(list(self.src.iterdir())),101)
        self.act("finish",batch=batch)
        self.assertFalse(list(self.src.iterdir()))
        self.act("undo",batch=batch)
        self.assertEqual(len(list(self.src.iterdir())),101)

    def test_immersive_marks_and_purge(self):
        from organizer.organize import rejections
        self.reopen(1)
        mark=dict(action="mark",version=1,sha256=review.item(self.db,1)["sha256"])
        rejections.marks(self.db,self.folder,mark)
        self.assertTrue(rejections.marks(self.db,self.folder,{})["rows"][0]["valid"])
        self.assertEqual(self.pic.read_bytes(),self.payload)
        with self.assertRaises(ValueError):
            self.preview("purge",operations=["invalid"])
        self.act("trash",ids=[1],fromRejects=True)
        item,=rejections.staged(self.db)
        path=Path(item["path"])
        token=self.preview("purge",operations=[item["id"]])
        path.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            self.commit(token)
        self.assertEqual(path.read_bytes(),b"changed")

    def test_direct_delete_checks_mark_and_identity(self):
        from organizer.organize import rejections
        with self.assertRaises(ValueError):
            self.preview("delete_marked",ids=[1])
        data=dict(action="batch",ids=[1],revision=self.db.execute("SELECT revision FROM review_settings").fetchone()[0])
        def mark():
            preview=rejections.marks(self.db,self.folder,dict(data,preview=True))
            rejections.marks(self.db,self.folder,dict(data,digest=preview["digest"]))
        mark()
        token=self.preview("delete_marked",ids=[1])
        rejections.marks(self.db,self.folder,dict(action="remove",items=rejections.marks(self.db,self.folder,{})["rows"]))
        with self.assertRaises(ValueError):
            self.commit(token)
        self.assertEqual(self.pic.read_bytes(),self.payload)
        mark()
        token=self.preview("delete_marked",ids=[1])
        self.pic.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            self.commit(token)
        self.assertEqual(self.pic.read_bytes(),b"changed")

    def test_direct_delete_index_and_rescan(self):
        from organizer.organize import rejections
        from organizer.web import queries
        self.reopen(1)
        rejections.marks(self.db,self.folder,dict(action="mark",version=1,sha256=review.item(self.db,1)["sha256"]))
        with patch.object(rejections.winfiles,"dispose",side_effect=OSError("busy")):
            self.assertTrue(self.commit(self.preview("delete_marked",ids=[1]))["errors"])
        self.assertEqual(self.pic.read_bytes(),self.payload)
        self.assertTrue(rejections.marks(self.db,self.folder,{})["rows"][0]["valid"])
        self.act("delete_marked",ids=[1])
        self.assertFalse(self.pic.exists())
        self.assertEqual(rejections.marks(self.db,self.folder,{})["rows"],[])
        with self.assertRaises(ValueError):
            review.item(self.db,1)
        self.assertEqual(queries.library(self.db,dict(q=self.pic.name))["total"],0)
        self.assertEqual(self.db.execute("SELECT state FROM operations ORDER BY rowid DESC").fetchone()[0],"purged")
        scan.run(self.db,self.config,progress=lambda _:None)
        self.assertEqual(queries.library(self.db,{})["total"],0)
        self.assertFalse(self.db.execute("PRAGMA foreign_key_check").fetchall())

    def test_purge_only_staged(self):
        from organizer.organize import rejections
        self.act("trash",ids=[1])
        item,=rejections.staged(self.db)
        path=Path(item["path"])
        other=path.with_name("other.png")
        other.write_bytes(self.payload)
        self.act("purge",operations=[item["id"]])
        self.assertFalse(path.exists())
        self.assertEqual(other.read_bytes(),self.payload)
        self.assertFalse(rejections.staged(self.db))
        with self.assertRaises(ValueError):
            self.preview("undo",id=item["id"])

    def test_trash_pending_collision_and_undo(self):
        from organizer.web import queries
        from organizer.ai import repository
        self.choose("pending")
        directory=self.dst/"待删除"
        directory.mkdir()
        taken=directory/self.pic.name
        taken.write_bytes(b"existing")
        token=self.preview("trash",ids=[1])
        self.assertTrue(self.pic.exists())
        self.assertEqual(len(list(directory.iterdir())),1)
        self.assertFalse(self.commit(token)["errors"])
        moved=directory/"测试_2.png"
        self.assertEqual(moved.read_bytes(),self.payload)
        self.assertEqual(taken.read_bytes(),b"existing")
        self.assertFalse(self.pic.exists())
        self.assertEqual(queries.library(self.db,{})["total"],0)
        self.assertEqual(queries.library(self.db,{"status":"hidden"})["total"],0)
        self.assertEqual(repository.indexed_tasks(self.db),[])
        op=self.db.execute("SELECT * FROM operations WHERE kind='trash'").fetchone()
        self.assertEqual(op["state"],"done")
        self.assertTrue(op["backup"])
        self.pic.write_bytes(b"occupied")
        with self.assertRaises(ValueError):
            self.preview("undo",id=op["id"])
        self.pic.unlink()
        self.act("undo",id=op["id"])
        self.assertFalse(moved.exists())
        self.assertEqual(self.pic.read_bytes(),self.payload)
        self.assertEqual(queries.library(self.db,{})["items"][0]["status"],"pending")

    def test_trash_stale_preview_and_changed_target(self):
        token=self.preview("trash",ids=[1])
        self.choose("pending")
        with self.assertRaises(ValueError):
            self.commit(token)
        self.assertFalse((self.dst/"待删除").exists())
        self.act("trash",ids=[1])
        moved=self.dst/"待删除"/self.pic.name
        moved.write_bytes(b"changed")
        op=self.db.execute("SELECT id FROM operations WHERE kind='trash'").fetchone()
        with self.assertRaises((ValueError,OSError)):
            self.preview("undo",id=op[0])
        self.assertEqual(moved.read_bytes(),b"changed")

    def test_trash_blocks_stale_gallery_tab_until_undo(self):
        from organizer.web import queries
        from organizer.web.previews import Previews
        cache=Previews(self.folder)
        previous=cache.get(1)
        self.act("trash",ids=[1])
        for read in (lambda:cache.get(1),lambda:queries.detail(self.db,1),lambda:self.choose("pending")):
            with self.subTest(read=read):
                with self.assertRaisesRegex(ValueError,"待删除"):
                    read()
        scan.run(self.db,self.config,progress=lambda _:None)
        op=self.db.execute("SELECT id FROM operations WHERE kind='trash'").fetchone()
        self.act("undo",id=op[0])
        self.assertEqual(cache.get(1),previous)
        self.assertEqual(queries.detail(self.db,1)["status"],"confirmed")

    def test_page_sizes_and_bulk_limit(self):
        from organizer.web import queries
        for i in range(100):
            (self.src/f"{i}.png").write_bytes(self.payload)
        scan.run(self.db,self.config,progress=lambda _:None)
        for size in (10,20,40,100):
            page=queries.library(self.db,dict(pageSize=size))
            self.assertEqual(len(page["items"]),size)
            last=queries.library(self.db,dict(pageSize=size,page=999))
            self.assertEqual(last["page"],100//size)
            self.assertEqual(len(last["items"]),100%size+1)
        for size in (0,24,101,"10"):
            with self.assertRaises(ValueError):
                queries.library(self.db,dict(pageSize=size))
        ids=[x["version"] for x in page["items"]]
        review.apply(self.db,self.folder,dict(action="class",ids=ids,category="03",revision=page["revision"]))
        self.accept(ids,"插画")
        self.preview("move",ids=ids)
        with self.assertRaises(ValueError):
            self.preview("trash",ids=ids+[1])
        self.act("trash",ids=ids)
        self.assertEqual(len(list((self.dst/"待删除").iterdir())),100)
        self.assertEqual(queries.library(self.db,{})["total"],1)

    def test_no_confirmation_or_unreviewed(self):
        with self.assertRaises(ValueError):
            self.commit("no")
        token=self.preview("copy",ids=[1])
        self.choose("pending")
        with self.assertRaises(ValueError):
            self.commit(token)
        with self.assertRaises(ValueError):
            self.preview("copy",ids=[1])
        self.assertEqual(list(self.dst.iterdir()),[])

    def test_raw_original_and_independent_jpeg(self):
        fixture=Path(__file__).resolve().parents[1]/"rawpy-main/test/RAW_CANON_5DMARK2_PREPROD.CR2"
        original=fixture.read_bytes()
        raw=self.src/"相机.01.Cr2"
        raw.write_bytes(original)
        jpg=raw.with_suffix(".jpg")
        Image.new("RGB",(30,40),"orange").save(jpg)
        companion=jpg.read_bytes()
        scan.run(self.db,self.config,progress=lambda _:None)
        version=self.db.execute("SELECT version FROM files WHERE name=?",(raw.name,)).fetchone()[0]
        self.accept([version],"照片","01_照片")
        dest=self.out.parent/raw.name
        for action in ("copy","move"):
            batch=self.act(action,ids=[version])["batch"]
            if action=="move":
                self.assertEqual(raw.read_bytes(),original)
                self.act("finish",batch=batch)
            self.assertEqual(dest.read_bytes(),original)
            self.assertEqual(raw.exists(),action=="copy")
            self.assertEqual(jpg.read_bytes(),companion)
            self.act("undo",id=self.operation()["id"])
            self.assertFalse(dest.exists())
            self.assertEqual(raw.read_bytes(),original)
            self.assertEqual(jpg.read_bytes(),companion)

    def test_copy_collision_and_undo(self):
        self.out.parent.mkdir()
        self.out.write_bytes(b"existing")
        token=self.preview("copy",ids=[1])
        self.assertFalse(self.commit(token)["errors"])
        with self.assertRaises(ValueError):
            self.commit(token)
        saved=self.out.with_name("测试_2.png")
        self.assertEqual(saved.read_bytes(),self.payload)
        self.assertEqual(len(list(self.dst.iterdir())),1)
        self.act("undo",id=self.operation()["id"])
        self.assertFalse(saved.exists())
        self.assertEqual(self.out.read_bytes(),b"existing")
        self.assertEqual(self.pic.read_bytes(),self.payload)

    def test_new_conflict(self):
        token=self.preview("copy",ids=[1])
        self.out.parent.mkdir()
        self.out.write_bytes(b"other")
        with self.assertRaises(ValueError):
            self.commit(token)
        self.assertEqual(self.out.read_bytes(),b"other")

    def test_move_reverse_conflict(self):
        self.act("move",ids=[1])
        op=self.operation()["id"]
        self.assertEqual(self.pic.read_bytes(),self.out.read_bytes())
        self.act("finish",id=op)
        self.assertFalse(self.pic.exists())
        self.assertEqual(review.item(self.db,1)["path"],str(self.out))
        self.pic.write_bytes(b"occupied")
        with self.assertRaises(ValueError):
            self.preview("undo",id=op)
        self.pic.rename(self.src/"occupied")
        self.act("undo",id=op)
        self.assertEqual(self.pic.read_bytes(),self.payload)
        self.assertFalse(self.out.exists())
        self.assertEqual(review.item(self.db,1)["path"],str(self.pic))
        self.assertEqual(self.operation()["state"],"undone")

    def test_external_modification(self):
        self.act("move",ids=[1])
        op=self.operation()["id"]
        self.out.write_bytes(b"edited")
        for action in ("finish","undo"):
            with self.assertRaises(ValueError):
                self.preview(action,id=op)
        self.assertEqual(self.pic.read_bytes(),self.payload)
        self.assertEqual(self.out.read_bytes(),b"edited")

    def test_failure_keeps_source(self):
        with patch("organizer.organize.executor.publish",side_effect=OSError("disk full")):
            failure=self.commit(self.preview("move",ids=[1]))
        self.assertTrue(failure["errors"])
        self.assertEqual(self.operation()["state"],"error")
        self.assertEqual(self.pic.read_bytes(),self.payload)
        self.assertFalse(self.out.exists())

    def test_registered_failure_recovery(self):
        self.act("move",ids=[1])
        op=self.operation()["id"]
        with patch("organizer.organize.executor.dispose",side_effect=PermissionError("busy")):
            result=self.commit(self.preview("finish",id=op))
        self.assertTrue(result["errors"])
        self.assertEqual(self.operation()["state"],"registered")
        self.act("recheck",id=op)
        self.assertEqual(self.operation()["state"],"ready")
        self.assertEqual(self.pic.read_bytes(),self.out.read_bytes())
        self.act("undo",id=op)
        self.assertFalse(self.out.exists())

    def test_restore_preserves_disk_and_journal(self):
        path=snapshots.save(self.db,self.folder,"manual")
        self.act("move",ids=[1])
        self.act("finish",id=self.operation()["id"])
        self.choose("pending")
        self.act("restore",name=path.name)
        self.assertEqual(review.item(self.db,1)["status"],"confirmed")
        self.assertEqual(review.item(self.db,1)["path"],str(self.out))
        self.assertFalse(self.pic.exists())
        self.assertEqual(self.out.read_bytes(),self.payload)
        self.assertEqual(self.operation()["state"],"done")
        self.assertEqual(self.db.execute("PRAGMA integrity_check").fetchone()[0],"ok")
        self.assertFalse(self.db.execute("PRAGMA foreign_key_check").fetchall())

    def test_restore_after_names_swapped(self):
        other=self.src/"另一张.png"
        Image.new("RGB",(30,20),"orange").save(other)
        scan.run(self.db,self.config,progress=lambda _:None)
        backup=snapshots.save(self.db,self.folder,"before-swap")
        created=[p.stat().st_birthtime_ns for p in (self.pic,other)]
        holding=self.pic.rename(self.root/"temp.png")
        other.rename(self.pic)
        holding.rename(other)
        # NTFS filename tunneling can give both renamed files their destination's
        # birth time. This test requires two moves with unchanged file identities.
        import ctypes, msvcrt
        for path,born in zip((other,self.pic),created):
            if path.stat().st_birthtime_ns!=born:
                with path.open("r+b") as f:
                    handle=ctypes.c_void_p(msvcrt.get_osfhandle(f.fileno()))
                    timestamp=ctypes.c_ulonglong(born//100+116444736000000000)
                    if not ctypes.windll.kernel32.SetFileTime(handle,ctypes.byref(timestamp),None,None):
                        raise ctypes.WinError()
        scan.run(self.db,self.config,progress=lambda _:None)
        self.choose("pending")
        self.act("restore",name=backup.name)
        self.assertEqual(review.item(self.db,1)["status"],"confirmed")
        self.assertEqual(review.item(self.db,1)["path"],str(other))
        self.assertEqual(review.item(self.db,2)["path"],str(self.pic))
        self.assertEqual(other.read_bytes(),self.payload)
        self.assertFalse(self.db.execute("PRAGMA foreign_key_check").fetchall())

    def test_restore_reused_ids_and_identical_bytes_do_not_reassign_review(self):
        backup=snapshots.save(self.db,self.folder,"original")
        with storage.database(self.root/"empty") as empty:
            review.upgrade(empty,self.root/"empty")
            blank=snapshots.save(empty,self.folder,"empty")
        self.act("restore",name=blank.name)
        copy=self.src/"copy.png"
        copy.write_bytes(self.payload)
        original=self.pic.rename(self.root/"offline.png")
        scan.run(self.db,self.config,progress=lambda _:None)
        self.assertEqual(review.item(self.db,1)["path"],str(copy))
        self.act("restore",name=backup.name)
        self.assertEqual(self.db.execute("SELECT state FROM files").fetchone()[0],"missing")
        original.rename(self.pic)
        scan.run(self.db,self.config,progress=lambda _:None)
        self.assertEqual(review.item(self.db,1)["path"],str(self.pic))
        self.assertEqual(review.item(self.db,2)["status"],"pending")

    def test_restore_after_move_and_undo(self):
        backup=snapshots.save(self.db,self.folder,"original")
        self.act("move",ids=[1])
        op=self.operation()["id"]
        self.act("finish",id=op)
        self.act("undo",id=op)
        self.act("restore",name=backup.name)
        self.assertEqual(review.item(self.db,1)["status"],"confirmed")
        self.assertEqual(review.item(self.db,1)["path"],str(self.pic))

    def test_unfinished_operation_does_not_block_reused_ids(self):
        with storage.database(self.root/"empty") as empty:
            review.upgrade(empty,self.root/"empty")
            with empty:
                empty.execute("UPDATE review_settings SET config=?",(json.dumps(self.config),))
            blank=snapshots.save(empty,self.folder,"empty")
        self.act("move",ids=[1])
        self.act("restore",name=blank.name)
        self.pic.rename(self.root/"away.png")
        copy=self.src/"copy.png"
        copy.write_bytes(self.payload)
        scan.run(self.db,self.config,progress=lambda _:None)
        self.choose()
        self.act("copy",ids=[1])
        self.assertEqual((self.out.parent/copy.name).read_bytes(),self.payload)
        self.assertEqual(self.out.read_bytes(),self.payload)

    def test_delete_only_selected_backups_and_restore_remaining(self):
        paths=[snapshots.save(self.db,self.folder,"manual") for _ in range(3)]
        names=[paths[i].name for i in (0,2)]
        token=self.preview("delete_backups",names=names)
        self.assertTrue(all(path.exists() for path in paths))
        self.assertFalse(self.commit(token)["errors"])
        with self.assertRaises(ValueError):
            self.commit(token)
        for path in paths:
            self.assertEqual(path.exists(),path==paths[1])
            self.assertEqual(path.with_suffix(".json").exists(),path==paths[1])
        self.act("restore",name=paths[1].name)
        self.assertEqual(self.pic.read_bytes(),self.payload)

    def test_delete_all_bound_to_current_list(self):
        path=snapshots.save(self.db,self.folder,"one")
        names=[s["name"] for s in snapshots.listing(self.folder)]
        token=self.preview("delete_backups",names=names,all=True)
        other=snapshots.save(self.db,self.folder,"two")
        with self.assertRaises(ValueError):
            self.commit(token)
        self.assertTrue(path.exists() and other.exists())
        unknown=self.folder/"review-unrelated.sqlite3"
        unknown.write_bytes(b"keep")
        self.act("delete_backups",names=names+[other.name],all=True)
        self.assertFalse(snapshots.listing(self.folder))
        self.assertEqual(unknown.read_bytes(),b"keep")
        self.assertEqual(self.pic.read_bytes(),self.payload)
        self.assertEqual(self.db.execute("PRAGMA integrity_check").fetchone()[0],"ok")

    def test_delete_rejects_invalid_and_changed_entries(self):
        p=snapshots.save(self.db,self.folder,"one")
        for names in ([],[p.name,p.name],["../"+p.name],["index.sqlite3"],[None],p.name):
            with self.assertRaises(ValueError):
                self.preview("delete_backups",names=names)
        token=self.preview("delete_backups",names=[p.name])
        with p.with_suffix(".json").open("a") as f:
            f.write(" ")
        with self.assertRaises(ValueError):
            self.commit(token)
        self.assertTrue(p.exists())
        (self.root/"linked").hardlink_to(p.with_suffix(".json"))
        with self.assertRaises(ValueError):
            self.preview("delete_backups",names=[p.name])

    def test_delete_keeps_corrupt_and_locked_pair(self):
        bad,held,ok=[snapshots.save(self.db,self.folder,"manual") for _ in range(3)]
        bad.write_bytes(b"changed")
        token=self.preview("delete_backups",names=[bad.name,held.name,ok.name])
        with held.with_suffix(".json").open("rb"):
            result=self.commit(token)
        self.assertEqual(len(result["errors"]),2,result)
        self.assertFalse(ok.exists())
        for path in (bad,held):
            self.assertTrue(path.exists() and path.with_suffix(".json").exists())

    def test_broken_manifest_does_not_block_history(self):
        good=snapshots.save(self.db,self.folder,"good")
        bad=snapshots.save(self.db,self.folder,"broken")
        bad.with_suffix(".json").write_text(json.dumps({"name":bad.name}),encoding="utf8")
        names=[x["name"] for x in executor.history(self.db,self.folder)["backups"]]
        self.assertIn(good.name,names)
        self.assertNotIn(bad.name,names)
        with self.assertRaises(ValueError):
            self.preview("restore",name=bad.name)

    def test_rescan_during_interrupted_trash_and_undo(self):
        from organizer.web import queries
        moved=self.dst/"待删除"/self.pic.name
        def interrupt(action,**data):
            with self.assertLogs(level="ERROR"),patch("organizer.organize.executor.dispose",side_effect=PermissionError("busy")):
                result=self.commit(self.preview(action,**data))
            self.assertTrue(result["errors"])
            return self.db.execute("SELECT id FROM operations WHERE state='registered'").fetchone()[0]
        def rescan(visible):
            scan.run(self.db,self.config,progress=lambda _:None)
            self.assertEqual(queries.library(self.db,{})["total"],visible)
            self.assertEqual(self.db.execute("SELECT count(*) FROM files").fetchone()[0],1)
            self.assertEqual(self.pic.read_bytes(),moved.read_bytes())
        op=interrupt("trash",ids=[1])
        rescan(0)
        self.act("recheck",id=op)
        rescan(1)
        self.act("finish",id=op)
        reverse=interrupt("undo",id=op)
        rescan(1)
        self.act("recheck",id=reverse)
        rescan(0)
        self.act("finish",id=reverse)
        self.assertFalse(moved.exists())
        self.assertEqual(self.pic.read_bytes(),self.payload)
        self.assertEqual(review.item(self.db,1)["status"],"confirmed")

    def test_corrupt_backup(self):
        path=snapshots.save(self.db,self.folder,"manual")
        token=self.preview("restore",name=path.name)
        path.write_bytes(b"damaged")
        with self.assertRaises(ValueError):
            self.commit(token)
        self.assertEqual(review.item(self.db,1)["status"],"confirmed")

    def test_undo_interrupted_before_cleanup(self):
        self.act("move",ids=[1])
        parent=self.operation()["id"]
        self.act("finish",id=parent)
        with patch("organizer.organize.executor.dispose",side_effect=PermissionError("busy")):
            result=self.commit(self.preview("undo",id=parent))
        self.assertTrue(result["errors"])
        reverse=self.db.execute("SELECT id FROM operations WHERE kind='undo_move'").fetchone()[0]
        self.act("recheck",id=reverse)
        self.assertEqual(self.pic.read_bytes(),self.out.read_bytes())
        self.act("finish",id=reverse)
        self.assertEqual(self.pic.read_bytes(),self.payload)
        self.assertFalse(self.out.exists())
        self.assertEqual(self.operation()["state"],"undone")

    def test_source_replaced_before_final_confirmation(self):
        self.act("move",ids=[1])
        token=self.preview("finish",id=self.operation()["id"])
        self.pic.rename(self.src/"original.png")
        self.pic.write_bytes(self.payload)
        with self.assertRaises(ValueError):
            self.commit(token)
        self.assertTrue(self.pic.exists() and self.out.exists())

    def test_abort_before_backup(self):
        token=self.preview("move",ids=[1])
        with patch("organizer.organize.snapshots.save",side_effect=OSError("full")):
            with self.assertRaises(OSError):
                self.commit(token)
        self.assertFalse(self.out.exists())
        self.assertEqual(self.pic.read_bytes(),self.payload)
        self.assertIsNone(self.operation())

    def test_batch_name_reservations(self):
        nested=self.src/"sub"
        nested.mkdir()
        (nested/self.pic.name).write_bytes(self.payload)
        scan.run(self.db,self.config,progress=lambda _:None)
        review.apply(self.db,self.folder,dict(action="class",category="01",ids=[2],revision=2))
        self.accept([2],"照片","01_照片")
        self.act("copy",ids=[1,2])
        self.assertEqual(self.out.read_bytes(),self.payload)
        self.assertEqual(self.out.with_name("测试_2.png").read_bytes(),self.payload)
        self.assertEqual(self.db.execute("SELECT count(DISTINCT batch) FROM operations").fetchone()[0],1)
