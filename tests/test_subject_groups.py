import unittest
from organizer.subject_groups import propose,revise


class Groups(unittest.TestCase):
    def test_chain(self):
        rows = [(1,'A',[1,0]),(2,'B',[.8,.6]),(3,'C',[.28,.96]),(4,'A',[1,0])]
        self.assertEqual(propose(rows,.75),[[2,1]])
        self.assertEqual(propose(rows,.75,[(1,2)]),[[2,3]])
        self.assertFalse(propose([rows[0]]*6,.75))
        self.assertFalse(propose([rows[0],rows[-1]],.75))

    def test_review(self):
        rows = [(1,1,[1,0]),(2,2,[1,0]),(3,3,[0,1]),(4,4,[0,1]),(5,5,[-1,0])]
        groups = propose(rows,.95)
        self.assertEqual(groups,[[1,2],[3,4]])
        split = revise(groups,[1])
        self.assertEqual(revise(split,[1,2]),[[3,4],[1,2]])
        with self.assertRaises(ValueError):
            revise(groups,[1,3],[(1,3)])
