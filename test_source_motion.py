import unittest

from loop import contains_source_motion


class SourceMotionTests(unittest.TestCase):
    def setUp(self):
        self.clip = [bytes([80 + i * 4, 170 - i * 4]) * 96 for i in range(24)]

    def test_trim_and_small_encoding_difference(self):
        rendered = [bytes(value + 1 for value in frame) for frame in self.clip[5:]]
        self.assertTrue(contains_source_motion(self.clip, rendered))

    def test_repeated_still_is_rejected(self):
        self.assertFalse(contains_source_motion(self.clip, [self.clip[3]] * 16))

    def test_wrong_temporal_order_is_rejected(self):
        self.assertFalse(contains_source_motion(self.clip, self.clip[::-1]))

    def test_insufficient_duration_is_rejected(self):
        self.assertFalse(contains_source_motion(self.clip, self.clip[:12]))
