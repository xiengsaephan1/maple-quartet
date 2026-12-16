import unittest
from quartet.integrity import linux_tracer


class IntegrityTests(unittest.TestCase):
    def test_untraced(self):self.assertEqual(linux_tracer('Name:\tgame\nTracerPid:\t0\n'),0)
    def test_traced(self):self.assertEqual(linux_tracer('TracerPid:\t123\n'),123)
    def test_unknown_is_not_clean(self):
        for status in ('','TracerPid: unknown','TracerPid: 0\nTracerPid: 0'):
            with self.assertRaises(RuntimeError):linux_tracer(status)
