import unittest
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

import numpy as np
from ok import Box, TaskDisabledException

from src.Labels import Labels
from src.tasks.daily.DailyClaimTask import DailyClaimTask


class TestDailyClaimVerification(unittest.TestCase):
    def setUp(self):
        self.now = 0.0
        clock = patch("src.utils.clock._read_monotonic", new=lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)
        self.card = Box(360, 800, 67, 61)
        self.gift = Box(1380, 224, 40, 40)

    def advance(self, duration):
        self.now += duration

    def make_task(self, *states):
        # 每个画面携带独立的 OCR 和匹配结果, 序列结束后保持最后一帧。
        frames = [np.full((100, 160, 3), i, dtype=np.uint8) for i in range(len(states))]
        queue = iter(frames)

        def state(frame):
            return states[int(frame[0, 0, 0])]

        def find(label, *, frame, box=None):
            current = state(frame)
            if label == Labels.reward_popup:
                return current.get("popup", False)
            if label == Labels.f1_activity_panel:
                return current.get("panel", True)
            if label == Labels.f1_activity_mission:
                self.assertEqual(box, Labels.box_f1_activity_claim)
                return current.get("card")
            self.assertEqual(label, Labels.f1_activity_claimed)
            centers = (683, 925, 1165, 1405, 1645)
            return any(
                box.x <= x < box.x + box.width and i * 20 in current.get("claimed", ())
                for i, x in enumerate(centers, 1)
            )

        task = object.__new__(DailyClaimTask)
        task.ACTIVITY_TIMEOUT = 1.75
        task._executor = SimpleNamespace(
            next_frame=Mock(side_effect=lambda **kwargs: next(queue, frames[-1]))
        )
        task.open_f1_activity = Mock()
        task.operate = Mock()
        task.operate_click = Mock()
        task.send_key = Mock()
        task.sleep = Mock(side_effect=self.advance)
        task.box_of_screen = Mock(return_value=Box(806, 238, 307, 259))
        task.get_box_by_name = Mock(return_value=Box(658, 217, 1015, 53))
        task.find_one = Mock(side_effect=find)
        task.ocr_daily_activity = Mock(side_effect=lambda *, frame: state(frame).get("activity"))
        task.get_activity_reward_box = Mock(side_effect=lambda *, frame: state(frame).get("gift"))
        task.log_info = Mock()
        task.log_error = Mock()
        task.screenshot = Mock()
        return task

    def test_already_claimed_returns_immediately(self):
        task = self.make_task({"activity": 100, "claimed": (20, 40, 60, 80, 100)})
        self.assertTrue(task.claim_activity_rewards())
        task.operate_click.assert_not_called()
        task.sleep.assert_not_called()

    def test_animation_then_popup_and_late_markers(self):
        task = self.make_task(
            {"card": self.card},
            {"card": self.card, "activity": 0},
            {"activity": 100, "gift": self.gift},
            {"panel": True, "activity": None},
            {"popup": True},
            {"popup": True},
            {"panel": False},
            {"activity": 100, "claimed": (20, 40, 60, 80)},
            {"activity": 100, "claimed": (20, 40, 60, 80, 100)},
        )
        self.assertTrue(task.claim_activity_rewards())
        self.assertEqual(task.executor.next_frame.call_count, 9)
        self.assertEqual(task.operate_click.call_args_list, [call(self.card), call(self.gift)])
        task.send_key.assert_called_once_with("esc")
        task.log_error.assert_not_called()

    def test_delayed_gift_and_no_popup(self):
        task = self.make_task(
            {"activity": 100},
            {"activity": 100, "gift": self.gift},
            {"activity": None},
            {"activity": 100, "claimed": (20, 40, 60, 80, 100)},
        )
        self.assertTrue(task.claim_activity_rewards())
        task.operate_click.assert_called_once_with(self.gift)
        task.send_key.assert_not_called()

    def test_ocr_finishing_after_timeout_cannot_trigger_a_click(self):
        task = self.make_task({"gift": self.gift})

        def slow_read(*, frame):
            self.advance(task.ACTIVITY_TIMEOUT)
            return 100

        task.ocr_daily_activity.side_effect = slow_read
        self.assertFalse(task.claim_activity_rewards())
        task.operate_click.assert_not_called()

    def test_partial_or_unknown_activity_does_not_pass_with_claimed_markers(self):
        for value in (0, 80, None):
            with self.subTest(activity=value):
                task = self.make_task({"activity": value, "claimed": (20, 40, 60, 80, 100)})
                self.assertFalse(task.claim_activity_rewards())
                task.log_error.assert_called_once()
                task.screenshot.assert_called_once()
                task.operate_click.assert_not_called()

    def test_missing_marks_cannot_be_combined_across_frames(self):
        task = self.make_task(
            {"activity": 100, "claimed": (20, 40, 60, 80)},
            {"activity": 100, "claimed": (100,)},
        )
        self.assertFalse(task.claim_activity_rewards())

    def test_gift_disappearing_or_staying_visible_is_not_confirmation(self):
        for last in ({"activity": 100}, {"activity": 100, "gift": self.gift}, {"popup": True}):
            with self.subTest(last=last):
                start = self.now
                task = self.make_task({"activity": 100, "gift": self.gift}, last)
                self.assertFalse(task.claim_activity_rewards())
                task.operate_click.assert_called_once_with(self.gift)
                self.assertAlmostEqual(self.now - start, task.ACTIVITY_TIMEOUT)

    def test_no_capture_respects_remaining_budget(self):
        task = self.make_task({})

        def capture(*, time_out):
            self.assertGreater(time_out, 0)
            self.advance(time_out)
            return None

        task.executor.next_frame.side_effect = capture
        self.assertFalse(task.claim_activity_rewards())
        self.assertAlmostEqual(self.now, task.ACTIVITY_TIMEOUT)
        task.operate_click.assert_not_called()

    def test_cancel_during_wait_propagates(self):
        task = self.make_task({"panel": False})
        task.sleep.side_effect = TaskDisabledException
        with self.assertRaises(TaskDisabledException):
            task.claim_activity_rewards()
        task.log_error.assert_not_called()
