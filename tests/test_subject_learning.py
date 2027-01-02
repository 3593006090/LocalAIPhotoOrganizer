import unittest
from organizer.subject_learning import build_samples


class Learning(unittest.TestCase):
    def test_scope(self):
        valid = {i:str(i) for i in range(97)}
        valid[117] = '0'
        a,b = build_samples(dict(A={},B=dict(members=[2])),valid,range(118)).values()
        self.assertEqual((len(a['pool']),len(a['pool'][80:])),(97,17))
        self.assertIn(2,a['pool'])
        self.assertNotIn(2,b['pool'])
        self.assertFalse(build_samples(dict(A={}),valid,[])['A']['pool'])

    def test_shared(self):
        groups = dict(A=dict(members=[1,2,3],negative=[3,4],boxes={'1':[0,0,.4,1]}),
                      B=dict(members=[1,2,5],regions=[[6,1]]))
        a,b = build_samples(groups,{i:str(i) for i in range(1,8)},range(8)).values()
        self.assertEqual(set(a['positive']),{1})
        self.assertEqual(a['negative'],{4})
        self.assertEqual(b['needs'],{1,2})
        self.assertEqual(b['pool'],[3,4,6,7])

    def test_ridge(self):
        import numpy as np
        from organizer.subject_learning import fit_binary, score_blocks, aggregate_regions
        rows = [(i,i,1 if i<3 else -1,[1,i,1]) for i in range(6)]
        self.assertIsNone(fit_binary(rows[:5])[0])
        a,_ = fit_binary(rows, dual=True)
        b,_ = fit_binary(rows, dual=False)
        np.testing.assert_allclose(a,b,atol=1e-7)
        self.assertIsNone(fit_binary(rows+[(7,7,1,[np.nan,1,1])])[0])
        scored = aggregate_regions(score_blocks(a,[(1,0,[1,4,1]),(1,1,[1,0,1]),(2,0,[0]*3)]))
        self.assertEqual(scored[0][:2],(1,1))
        self.assertEqual(len(scored),1)

    def test_batch(self):
        from test_oc import ROOT, seed
        from organizer.web import subjects, review
        from organizer import storage
        from pathlib import Path
        from types import SimpleNamespace
        from unittest.mock import patch
        import sqlite3, tempfile
        from contextlib import closing
        import numpy as np
        with tempfile.TemporaryDirectory(dir=ROOT) as d:
            state = SimpleNamespace(folder=seed(Path(d)))
            def call(action, **kw):
                return subjects.handle(db,state,dict(action=action,**kw))
            with storage.database(state.folder) as db, patch('organizer.web.subjects.Encoder') as enc:
                enc.return_value.encode.side_effect=lambda imgs:np.ones((len(imgs),3))
                review.views(db)
                for i in (1,2):
                    t=call('preview',filter={},refs={str(i):[0,0,1,1]})['token']
                    call('save',token=t,name=str(i),votes=[])
                def protected():
                    return [line for line in db.iterdump() if 'subject_' not in line]
                baseline=protected()
                ids=list(subjects.albums(db))
                rev=dict.fromkeys(ids,1)
                args=dict(filter={},mode='assisted',albumIds=ids,revisions=rev)
                with self.assertRaises(ValueError):
                    call('preview',**args)
                t=call('preview',**args,art=True)['token']
                call('step',token=t,offset=0)
                votes=[dict(album=k,version=3,decision='yes',box=[i/2,0,(i+1)/2,1])
                       for i,k in enumerate(ids)]
                for invalid in [dict(version=99),dict(album='other'),dict(decision='maybe'),
                                dict(box=[.7,0,.3,1]),dict(box=[0,0,1,2])]:
                    with self.assertRaises(ValueError):
                        call('rank',token=t,votes=[dict(votes[0],**invalid)])
                call('rank',token=t,votes=votes)
                with self.assertRaises(ValueError):
                    call('save',token=t,votes=votes[:1],expected=rev,requestId='partial')
                save=dict(token=t,votes=votes,requestId='batch',expected=rev)
                db.execute(f"""CREATE TEMP TRIGGER fail BEFORE UPDATE ON subject_albums
                    WHEN OLD.id='{ids[1]}' BEGIN SELECT RAISE(ABORT,'rollback'); END""")
                with self.assertRaises(sqlite3.IntegrityError):
                    call('save',**save)
                self.assertEqual(subjects.albums(db)[ids[0]]['revision'],1)
                db.execute('DROP TRIGGER fail')
                result=call('save',**save)
                self.assertEqual(result,call('save',**save))
                with self.assertRaises(ValueError):
                    call('save',**dict(save,votes=[]))
                snap=review.backup(db,state.folder)
                with closing(sqlite3.connect(snap)) as restored:
                    self.assertTrue(all(3 in a['body']['members'] for a in subjects.albums(restored).values()))
                    self.assertEqual(restored.execute('SELECT count(*) FROM subject_batches').fetchone()[0],1)
                self.assertEqual(protected(),baseline)
                call('undo',album=ids[0],revision=2)
                self.assertEqual(protected(),baseline)
                args['revisions']=dict.fromkeys(ids,3)
                again=call('preview',**args,art=True)
                self.assertEqual(again['todo'],0)
                with self.assertRaises(ValueError):
                    call('rank',token=t,votes=[])
                call('cancel',token=again['token'])
                with self.assertRaises(ValueError):
                    call('step',token=again['token'],offset=0)
                self.assertTrue(all(3 not in a['body']['members'] for a in subjects.albums(db).values()))

    def test_review_import(self):
        from subject_benchmark import checked_labels, fixture
        from organizer.web.assisted import digest
        import hashlib,json
        manifest=dict(albums=['A','B'],items={'17':'a'*64})
        expected=hashlib.sha256(json.dumps(manifest,sort_keys=True,separators=(',',':')).encode()).hexdigest()
        row=dict(id='17',source='human',albums=['A','B'],manifest=expected,decision='onlyA')
        def check(mapping={'17':9},sha='a'*64,**kw):
            return checked_labels(manifest,expected,mapping,{9:sha},[dict(row,**kw)])
        self.assertEqual(check(),{9:{'A':1,'B':-1}})
        self.assertEqual(check(decision='both'),{9:{'A':1,'B':1}})
        self.assertEqual(check(decision='neither'),{9:{'A':-1,'B':-1}})
        self.assertFalse(check(decision='unsure'))
        for bad in [dict(mapping={}),dict(sha='b'*64),dict(source='model'),
                    dict(albums=['A']),dict(manifest=digest(manifest))]:
            with self.assertRaises(ValueError):
                check(**bad)
        _,_,split=fixture()
        self.assertEqual(len(set().union(*split.values())),sum(map(len,split.values())))
