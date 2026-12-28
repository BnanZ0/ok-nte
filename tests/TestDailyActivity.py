import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from ok import WaitFailedException

from src.tasks.BaseStaminaTask import BaseStaminaTask, DailyActivity


class TestDailyActivity(unittest.TestCase):
    def _reader(self):
        task = object.__new__(BaseStaminaTask)
        task.open_f1_activity = Mock(return_value=True)
        task.box_of_screen = Mock(return_value="ocr box")
        task.ocr = Mock()
        task.sleep = Mock()
        task.log_info = Mock()
        task.scroll = Mock()
        task.operate = lambda action, **kwargs: action()
        task.info = {"used stamina": 120, "daily activity": 100}
        task.info_set = lambda key, value: task.info.__setitem__(key, value)
        return task

    def test_activity_only_updates_activity_on_current_panel(self):
        task = self._reader()
        task.ocr.return_value = [SimpleNamespace(name="0")]

        self.assertEqual(task.ocr_daily_activity(), 0)
        task.ocr.assert_called_once()
        task.open_f1_activity.assert_not_called()
        self.assertEqual(task.info, {"used stamina": 120, "daily activity": 0})

    def test_reader_scrolls_after_unmatched_text_and_returns_observed_progress(self):
        task = self._reader()
        task.ocr.side_effect = [
            [SimpleNamespace(name="40")],
            [SimpleNamespace(name="unmatched")],
            [SimpleNamespace(name="unmatched"), SimpleNamespace(name=" 60 / 180 ")],
        ]

        activity = task.read_daily_activity()

        self.assertEqual(activity, DailyActivity(60, 40))
        self.assertEqual(task.info, {"used stamina": 60, "daily activity": 40})
        task.scroll.assert_called_once()

    def test_missing_ocr_defaults_stamina_to_zero_and_clears_stale_activity(self):
        task = self._reader()
        task.ocr.return_value = None

        activity = task.read_daily_activity()

        self.assertEqual(activity, DailyActivity(0, None))
        self.assertEqual(task.info, {"used stamina": None, "daily activity": None})

    def test_panel_failure_stops_before_ocr(self):
        task = self._reader()
        task.open_f1_activity.side_effect = WaitFailedException()

        with self.assertRaises(WaitFailedException):
            task.read_daily_activity()

        task.ocr.assert_not_called()

    def test_restore_requires_observed_consumption(self):
        task = self._reader()
        task.daily_stamina_config = {task.CONF_AUTO_RESTORE: True}
        task.ocr.side_effect = [[SimpleNamespace(name="40")], [], []]
        self.assertEqual(task.read_daily_activity(), DailyActivity(0, 40))
        self.assertIsNone(task.info["used stamina"])
