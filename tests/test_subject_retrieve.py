import unittest
from organizer.subjects import rank


class Retrieval(unittest.TestCase):
    def test_regions(self):
        rows = [(1,'a',0,[1,0]), (1,'a',1,[0,1]), (2,'a',0,[1,0]),
                (3,'b',0,[.8,.6]), (4,'c',0,[0,0]), (5,'d',0,[float('nan'),1])]
        refs = [[1,0],[0,1]]
        result = rank(rows, refs, block=1)
        self.assertEqual([v for v,r,s in result], [1,3])
        self.assertEqual(rank(rows, refs, denied={(1,0)})[0][:2], (1,1))
        self.assertEqual(rank(rows, refs, negative=[[1,0]])[0][:2], (1,1))
        self.assertEqual(result, rank(rows, refs))
        self.assertFalse(rank([], refs))
        self.assertFalse(rank(rows, []))

    def test_two_styles_beat_single_reference_distractor(self):
        from math import cos,sin
        def angle(t):
            return [cos(t),sin(t)]
        refs = [angle(-.32),angle(.32)]
        rows = [(1,'shared style',0,angle(-.52)),(2,'both views',0,angle(0))]
        self.assertEqual(rank(rows,refs[:1])[0][0],1)
        self.assertEqual(rank(rows,refs)[0][0],2)
        self.assertEqual(rank(rows,refs[::-1],block=1)[0][0],2)
