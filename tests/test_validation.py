import tempfile
import unittest
from pathlib import Path

from organizer.validation import labels,sampling

ROOT=Path(__file__).resolve().parents[1]


class EvaluationTests(unittest.TestCase):
    def test_unknown_and_unanswered(self):
        items={"a":(1,["03","Y","N"]),"b":(2,["01","U","N"]),
               "c":(3,["03","Y","U"]),"d":(4,["03","Y","U"])}
        votes={"a":("03","Y","U"),"b":("U","Y","U"),"c":("01","N","U")}
        result=labels.metrics(items,votes)
        self.assertEqual(result["插画"]["n"],2)
        self.assertEqual(result["Furry"]["n"],3)
        self.assertEqual(result["Furry"]["uncertain"],1)
        self.assertEqual(result["Furry"]["precision"],.5)
        self.assertEqual(result["Furry"]["recall"],.5)
        self.assertEqual(result["Furry"]["false_positive"],1)
        self.assertIsNone(result["表情贴图"]["precision"])
        self.assertIn("—",labels.summary(items,{}))

    def test_answers_survive_and_correct(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
            folder=Path(tmp)/"votes"
            with labels.database(folder) as db:
                labels.save(db,"x",("01","N","U"))
                with self.assertRaises(ValueError):
                    labels.save(db,"x",("","U","U"))
            with labels.database(folder) as db:
                self.assertEqual(labels.records(db)["x"],("01","N","U"))
                labels.save(db,"x",("02","U","Y"))
                self.assertEqual(labels.records(db),{"x":("02","U","Y")})

    def test_quota_and_isolated_copies(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
            base=Path(tmp)
            src=base/"input"
            src.mkdir()
            for name in ("a.JPG","b.jpeg","c.png","d.txt"):
                (src/name).write_bytes(b"test")
            selection=sampling.sample(src,42,{"jpg":1,"png":1})
            self.assertEqual(len(selection),2)
            self.assertEqual(selection,sampling.sample(src,42,{"jpg":1,"png":1}))
            copies=sampling.copy_samples(src,selection,base/"output")
            self.assertTrue(all(sampling.digest(p)==sha for p,sha in copies.items()))
            self.assertEqual(len(list((base/"output").iterdir())),2)
            with self.assertRaises(ValueError):
                sampling.copy_samples(src,[base/"output"/"0.jpg"],base/"other")

