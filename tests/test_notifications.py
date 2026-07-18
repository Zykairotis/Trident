import unittest

from modules.notifications import should_dismiss_swipe


class SwipeDismissTest(unittest.TestCase):
    def test_requires_rightward_threshold(self):
        self.assertFalse(should_dismiss_swipe(-200, 300))
        self.assertFalse(should_dismiss_swipe(47, 300))
        self.assertTrue(should_dismiss_swipe(48, 300))
        self.assertTrue(should_dismiss_swipe(48, 600))


if __name__ == "__main__":
    unittest.main()
