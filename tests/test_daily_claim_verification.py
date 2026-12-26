import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

import cv2
import numpy as np
from ok import Box, TaskDisabledException
from ok.feature.FeatureSet import FeatureSet

from src.Labels import Labels
from src.process_feature import process_feature
from src.tasks.daily.DailyClaimTask import DailyClaimTask


class TestDailyClaimVerification(unittest.TestCase):
    def test_claim_and_popup_templates_match_in_expected_regions(self):
        task = SimpleNamespace(
            ACTIVITY_TEMPLATE_DIR=DailyClaimTask.ACTIVITY_TEMPLATE_DIR, log_info=Mock()
        )
        frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
        claim = cv2.imread(str(task.ACTIVITY_TEMPLATE_DIR / "activity_claim_text.png"))
        popup = cv2.imread(str(task.ACTIVITY_TEMPLATE_DIR / "activity_reward_popup.png"))
        self.assertIsNotNone(claim)
        self.assertIsNotNone(popup)
        frame[810 : 810 + claim.shape[0], 500 : 500 + claim.shape[1]] = claim
        frame[450 : 450 + popup.shape[0], 900 : 900 + popup.shape[1]] = popup

        def find(name, bounds):
            return DailyClaimTask.find_activity_template(task, frame, name, bounds)

        self.assertEqual(
            find("activity_claim_text.png", (0.14, 0.70, 0.90, 0.84)).center(), (524, 822)
        )
        self.assertIsNotNone(find("activity_reward_popup.png", (0.35, 0.30, 0.65, 0.60)))
        self.assertIsNone(find("activity_claim_text.png", (0.35, 0.30, 0.65, 0.60)))

    def test_claimed_strip_matches_all_five_real_markers(self):
        # 运行报告缩略图为 1280x720, 只保留活跃度条, 放回原坐标验证模板匹配。
        path = Path(__file__).parent / "images" / "daily_activity_claimed.png"
        frame = np.zeros((720, 1280, 3), dtype=np.uint8)
        frame[116:214, 161:1192] = cv2.imread(str(path))
        features = FeatureSet(
            debug=False,
            coco_json=None,
            default_horizontal_variance=0.002,
            default_vertical_variance=0.002,
            default_threshold=0.7,
            feature_processor=process_feature,
            template_folder="assets/templates",
        )
        task = object.__new__(DailyClaimTask)
        task._executor = SimpleNamespace(frame=frame, feature_set=features)
        task.log_info = Mock()
        task.draw_boxes = Mock()
        self.assertIsNone(task.get_activity_reward_box(frame=frame))
        self.assertEqual(task._activity_claimed_markers(frame), [True] * 5)
        for index, center in enumerate((455, 617, 777, 936, 1097)):
            with self.subTest(milestone=(index + 1) * 20):
                partial = frame.copy()
                partial[140:180, center - 20 : center + 20] = 0
                expected = [True] * 5
                expected[index] = False
                self.assertEqual(task._activity_claimed_markers(partial), expected)

    def test_blue_gift_detection_checks_each_milestone(self):
        frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
        blue = cv2.cvtColor(np.uint8([[[110, 255, 255]]]), cv2.COLOR_HSV2BGR)[0, 0]
        frame[244:296, 901:949] = blue
        frame[244:296, 1624:1672] = blue
        task = SimpleNamespace(frame=frame, log_info=Mock(), draw_boxes=Mock())
        self.assertEqual(DailyClaimTask.get_activity_reward_box(task).x, 901)
        frame[244:296, 901:949] = 0
        self.assertEqual(DailyClaimTask.get_activity_reward_box(task).x, 1624)
        frame[244:296, 1624:1672] = 0
        self.assertIsNone(DailyClaimTask.get_activity_reward_box(task))

    def setUp(self):
        self.now = 0.0
        clock = patch("src.utils.clock._read_monotonic", new=lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)

    def advance(self, duration):
        self.now += duration

    def make_task(self, frames):
        task = object.__new__(DailyClaimTask)
        task.ACTIVITY_TIMEOUT = 1.75
        queue = iter(frames)
        task._executor = SimpleNamespace(
            next_frame=Mock(side_effect=lambda **kw: next(queue, frames[-1])),
            frame=np.zeros((1080, 1920, 3), dtype=np.uint8),
        )
        task.open_f1_activity = Mock()
        task.operate = Mock()
        task.sleep = Mock(side_effect=self.advance)
        task.log_info = Mock()
        task.log_error = Mock()
        task.operate_click = Mock(return_value=True)
        task.send_key = Mock()
        task.save_activity_diagnostic = Mock()
        task.ocr_daily_activity = Mock(side_effect=lambda *, frame: frame.get("activity", 100))
        task.get_activity_reward_box = Mock(side_effect=lambda *, frame: frame.get("gift"))
        task.get_box_by_name = Mock(return_value=Box(658, 217, 1015, 53))
        task.find_activity_template = Mock(side_effect=lambda frame, name, bounds: frame.get(name))

        def find(label, *, frame, box=None):
            if label == Labels.f1_activity_panel:
                return frame.get("panel", True)
            self.assertEqual(label, Labels.f1_activity_claimed)
            index = round((box.x - 658) / 203)
            return index not in frame.get("missing", ())

        task.find_one = Mock(side_effect=find)
        return task

    def test_already_claimed_passes_first_frame_without_sleep(self):
        task = self.make_task([{}])
        self.assertTrue(task.claim_activity_rewards())
        task.sleep.assert_not_called()
        task.operate_click.assert_not_called()
        slots = [c.kwargs["box"] for c in task.find_one.call_args_list if "box" in c.kwargs]
        self.assertEqual(len({slot.x for slot in slots}), 5)

    def test_animation_before_popup_does_not_end_wait_or_repeat_clicks(self):
        gift = Box(646, 244, 48, 52)
        button = Box(525, 810, 48, 22)
        popup = {"activity_reward_popup.png": True}
        animation = {"panel": True, "activity": None}
        task = self.make_task(
            [
                {"activity_claim_text.png": button},
                {"activity_claim_text.png": button, "activity": 0},
                {"gift": gift},
                animation,
                popup,
                popup,
                {"panel": False},
                {"missing": [4]},
                {},
            ]
        )
        self.assertTrue(task.claim_activity_rewards())
        self.assertEqual(task.executor.next_frame.call_count, 9)
        self.assertEqual(
            task.operate_click.call_args_list,
            [
                call(549, 821, name="activity_mission_template"),
                call(gift, name="activity_reward_box"),
            ],
        )
        self.assertEqual(
            task.save_activity_diagnostic.call_args_list[0].kwargs["click_point"], (549, 821)
        )
        task.send_key.assert_called_once_with("esc")
        task.log_error.assert_not_called()

    def test_missing_frames_and_late_gift_then_success_without_popup(self):
        gift = Box(1626, 224, 38, 35)
        task = self.make_task([None, {"missing": [0]}, {"gift": gift}, {"activity": None}, {}])
        self.assertTrue(task.claim_activity_rewards())
        task.operate_click.assert_called_once_with(gift, name="activity_reward_box")
        task.send_key.assert_not_called()
        self.assertAlmostEqual(self.now, 0.8)

    def test_below_100_and_unknown_time_out(self):
        for value in (0, 70, 80, None):
            with self.subTest(value=value):
                start = self.now
                task = self.make_task([{"activity": value}])
                self.assertFalse(task.claim_activity_rewards())
                self.assertAlmostEqual(self.now - start, task.ACTIVITY_TIMEOUT)
                task.get_activity_reward_box.assert_not_called()
                task.log_error.assert_called_once()
                task.save_activity_diagnostic.assert_called_once()

    def test_one_gift_click_then_missing_marker_or_unreadable_ocr_fails(self):
        gift = Box(600, 220, 38, 35)
        for last in ({"missing": [4]}, {"activity": None}, {"activity": 80}, {"panel": False}):
            with self.subTest(last=last):
                task = self.make_task([{"gift": gift}, last])
                self.assertFalse(task.claim_activity_rewards())
                task.operate_click.assert_called_once_with(gift, name="activity_reward_box")
                task.save_activity_diagnostic.assert_called_once_with(
                    "activity_claim_timeout", frame=last
                )

    def test_partial_markers_do_not_accumulate_across_frames(self):
        task = self.make_task([{"missing": [4]}, {"missing": [0]}])
        self.assertFalse(task.claim_activity_rewards())
        task.operate_click.assert_not_called()

    def test_popup_cannot_close_is_failure_and_esc_is_rate_limited(self):
        task = self.make_task([{"activity_reward_popup.png": True}])
        self.assertFalse(task.claim_activity_rewards())
        self.assertEqual(task.send_key.call_args_list, [call("esc"), call("esc")])
        task.ocr_daily_activity.assert_not_called()
        self.assertAlmostEqual(self.now, task.ACTIVITY_TIMEOUT)

    def test_stuck_card_is_not_clicked_again(self):
        button = Box(525, 810, 48, 22)
        task = self.make_task([{"activity_claim_text.png": button, "activity": 0}])
        self.assertFalse(task.claim_activity_rewards())
        task.operate_click.assert_called_once_with(549, 821, name="activity_mission_template")
        task.get_activity_reward_box.assert_not_called()

    def test_cancel_during_wait_propagates_immediately(self):
        task = self.make_task([{"panel": False}])
        task.sleep.side_effect = TaskDisabledException
        with self.assertRaises(TaskDisabledException):
            task.claim_activity_rewards()
        task.executor.next_frame.assert_called_once()
        task.log_error.assert_not_called()

    def test_no_capture_respects_remaining_budget(self):
        task = self.make_task([None])

        def capture(*, time_out):
            self.assertGreater(time_out, 0)
            self.assertLessEqual(time_out, 0.5)
            self.advance(time_out)
            return None

        task.executor.next_frame.side_effect = capture
        self.assertFalse(task.claim_activity_rewards())
        self.assertAlmostEqual(self.now, task.ACTIVITY_TIMEOUT)
        task.log_error.assert_called_once()
        task.operate_click.assert_not_called()

    def test_slow_ocr_cannot_trigger_click_after_deadline(self):
        task = self.make_task([{"gift": Box(646, 244, 48, 52)}])

        def slow_read(*, frame):
            self.advance(task.ACTIVITY_TIMEOUT)
            return 100

        task.ocr_daily_activity.side_effect = slow_read
        self.assertFalse(task.claim_activity_rewards())
        task.operate_click.assert_not_called()

    def test_diagnostic_screenshot_excludes_screen_edges_and_marks_click(self):
        task = self.make_task([])
        task.screenshot = Mock()
        task.frame[-1, 0] = (255, 255, 255)
        DailyClaimTask.save_activity_diagnostic(
            task, "click", frame=task.frame, click_point=(450, 826)
        )
        panel = task.screenshot.call_args.kwargs["frame"]
        self.assertEqual(panel.shape, (756, 1556, 3))
        self.assertTrue(np.array_equal(panel[826 - 162, 450 - 230], [0, 0, 255]))
        self.assertFalse(np.array_equal(panel[-1, 0], [255, 255, 255]))


if __name__ == "__main__":
    unittest.main()
