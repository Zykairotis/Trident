import unittest

from modules.notifications import (
    LIVE_NOTIFICATION_MAX_MS,
    get_default_notification_action,
    should_dismiss_swipe,
)


class SwipeDismissTest(unittest.TestCase):
    def test_live_notification_ceiling_is_seven_seconds(self):
        self.assertEqual(LIVE_NOTIFICATION_MAX_MS, 7000)

    def test_requires_rightward_threshold(self):
        self.assertFalse(should_dismiss_swipe(-200, 300))
        self.assertFalse(should_dismiss_swipe(47, 300))
        self.assertTrue(should_dismiss_swipe(48, 300))
        self.assertTrue(should_dismiss_swipe(48, 600))

    def test_finds_only_default_action(self):
        class Action:
            def __init__(self, identifier):
                self.identifier = identifier

        class Notification:
            actions = [Action("open"), Action("default"), Action("reply")]

        self.assertEqual(
            get_default_notification_action(Notification()).identifier, "default"
        )


if __name__ == "__main__":
    unittest.main()
