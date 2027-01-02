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
