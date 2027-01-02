from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import tempfile
import unittest
import numpy as np
from PIL import Image
from organizer import storage
from organizer.web import people,review
from test_oc import ROOT,seed


class People(unittest.TestCase):
    def test_isolated(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as d:
            folder = seed(Path(d))
            state = SimpleNamespace()
            with storage.database(folder) as db, patch.object(people,'Faces') as model:
                review.views(db)
                a = ([0,0,.4,1],np.array([1.,0]))
                b = ([.5,0,.4,1],np.array([0.,1]))
                model.return_value.detect.side_effect = [[a,b],[a],[b],[],[],[]]
                def call(**kw):
                    return people.handle(db,state,kw)
                result = call(action="enable",version=1,filter={})
                request = dict(action="match",token=result["token"],offset=0)
                with self.assertRaises(ValueError):
                    call(**request)
                hits = call(**request,face=1)["hits"]
                self.assertEqual(len(hits),1)
                self.assertEqual(hits[0][1],b[0])
                call(action="clear",token=result["token"])
                with self.assertRaises(ValueError):
                    call(**request,face=1)
                self.assertFalse(state.people)

    def test_local_models(self):
        try:
            import cv2
        except ImportError:
            self.skipTest('optional OpenCV')
        if not all((people.ROOT/'faces'/x).exists() for x in people.FILES):
            self.skipTest('optional weights')
        model = people.Faces()
        self.assertEqual(model.detect(Image.new("RGB",(320,320))),[])
        self.assertEqual(model.encoder.feature(np.zeros((112,112,3),np.uint8)).size,128)

    def test_mirror_after_alignment(self):
        try:
            import cv2
        except ImportError:
            self.skipTest('optional OpenCV')
        from unittest.mock import Mock
        model = people.Faces.__new__(people.Faces)
        model.detector = Mock()
        model.detector.detect.return_value = (None,[[20,20,85,85]])
        model.encoder = Mock()
        aligned = np.random.default_rng(2).integers(0,256,(112,112,3),dtype=np.uint8)
        model.encoder.alignCrop.return_value = aligned
        model.encoder.feature.side_effect = [np.array([1,0]),np.array([0,1])]
        hits = model.detect(Image.new('RGB',(128,128)))
        np.testing.assert_array_equal(model.encoder.feature.call_args.args[0],aligned[:,::-1])
        np.testing.assert_allclose(hits[0][1],[2**-.5]*2,rtol=1e-6)
