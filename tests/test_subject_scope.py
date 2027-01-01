import unittest
from organizer.subjects import freeze


class Scope(unittest.TestCase):
    def test_scope(self):
        rows = [(i, str(i), 'art' if i < 100 else 'photo' if i < 110 else None,
                 i not in (1, 2, 3)) for i in range(116)]
        ids = list(range(116))
        frozen = freeze(rows, ids, 'art')
        self.assertEqual(len(frozen), 97)
        self.assertEqual(len(frozen[80:]), 17)
        self.assertEqual(len(freeze(rows, ids, 'photo')), 10)
        ids.clear()
        self.assertFalse(freeze(rows, ids, 'art'))
        self.assertEqual(len(frozen), 97)
        self.assertEqual(freeze(rows, [4,5], 'art', {4}), ((5,'5'),))
