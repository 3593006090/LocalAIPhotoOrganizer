import tempfile
import unittest
from types import SimpleNamespace
from pathlib import Path
from unittest.mock import patch
from organizer import storage
from organizer.web import review, subjects, queries
from test_oc import ROOT, seed


class Albums(unittest.TestCase):
    def test_reopen(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as d:
            state = SimpleNamespace(folder=seed(Path(d)))
            def call(action, **kw):
                return subjects.handle(db,state,dict(action=action,**kw))
            with storage.database(state.folder) as db:
                review.views(db)
                p = call('preview',filter={},refs={'1':[0,0,1,1]})
                with patch.object(review,'backup',side_effect=OSError):
                    with self.assertRaises(OSError):
                        call('save',token=p['token'],name='A',votes=[])
                self.assertFalse(subjects.albums(db))
                result = call('save',token=p['token'],name='A',votes=[])
                self.assertEqual(result,call('save',token=p['token'],name='A',votes=[]))
            with storage.database(state.folder) as db:
                review.views(db)
                key = result['id']
                p = call('preview',filter={},refs={'1':[0,0,1,1],'2':[0,0,1,1]},
                         album=key,albumRevision=1)
                self.assertEqual(p['total'],4)
                call('save',token=p['token'],name='A',votes=[])
                call('undo',album=key,revision=2)
                self.assertEqual(queries.library(db,dict(subjectIds=[key],reviewQueue=True))['ids'],[1])
                with self.assertRaises(ValueError):
                    call('undo',album=key,revision=2)
