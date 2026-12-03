import unittest
from scripts.directional_deceleration_e05 import is_decelerating_run

class DirectionalDecelerationTests(unittest.TestCase):
    def test_strictly_shrinking_positive_run(self):
        self.assertTrue(is_decelerating_run([.05,.03,.01],2,3))
    def test_strictly_shrinking_negative_run(self):
        self.assertTrue(is_decelerating_run([-.05,-.03,-.01],2,3))
    def test_same_direction_but_not_shrinking(self):
        self.assertFalse(is_decelerating_run([.01,.03,.02],2,3))
    def test_mixed_direction_rejected(self):
        self.assertFalse(is_decelerating_run([.05,-.03,.01],2,3))
    def test_zero_return_rejected(self):
        self.assertFalse(is_decelerating_run([.05,0,.01],2,3))
    def test_insufficient_history(self):
        self.assertFalse(is_decelerating_run([.05,.03],1,3))

if __name__ == "__main__":
    unittest.main()
