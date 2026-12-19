import unittest
from unittest.mock import Mock, call, patch

from ok import TaskDisabledException

from src.Labels import Labels
from src.tasks.daily.FurnitureTask import FurnitureTask, _FurnitureItem


class TestFurnitureTask(unittest.TestCase):
    def setUp(self):
        task = self.task = Mock(spec=FurnitureTask)
        task.CONF_MAMMON = FurnitureTask.CONF_MAMMON
        task.INFO_DAILY_FAILURE_REASON = FurnitureTask.INFO_DAILY_FAILURE_REASON
        task.config = {task.CONF_MAMMON: True}
        task.info = {}
        task.info_set = task.info.__setitem__
        task.is_chinese = Mock(return_value=True)
        for name in (
            "claim_common_reward",
            "claim_furniture",
            "retry_on_action",
            "after_claim_action",
            "claim_mammon",
            "set_daily_failure_reason",
        ):
            setattr(task, name, getattr(FurnitureTask, name).__get__(task))
        task.teleport_to_furniture.return_value = True
        task.operate_click.return_value = True
        task.click_furniture.side_effect = task.after_claim_action

    def test_common_reward_uses_first_unlocked_house_without_matching_furniture(self):
        task = self.task
        task.config[task.CONF_MAMMON] = False
        task.teleport_to_furniture.side_effect = FurnitureTask.teleport_to_furniture.__get__(task)
        task.check_house_lock.return_value = None
        task.wait_in_team.return_value = True

        self.assertTrue(FurnitureTask.claim_anomaly_furniture(task))
        task.find_sift_feature.assert_not_called()
        task.scroll_and_is_end.assert_not_called()
        task.click_traval_button.assert_called_once()
        task.open_claim_page.assert_called_once()
        task.operate_click.assert_any_call(0.079, 0.308, after_sleep=0.5)
        task.operate_click.assert_called_with(task.open_claim_page.return_value, after_sleep=0.5)
        task.ensure_main.assert_called_once()
        task.click_furniture.assert_not_called()
        self.assertNotIn(FurnitureTask.INFO_DAILY_FAILURE_REASON, task.info)

    def test_missing_confirm_reopens_page_until_existing_record_is_found(self):
        task = self.task
        task.parse_ocr_number.return_value = 1

        def confirm(**kwargs):
            if task.wait_click_confirm.call_count == 1:
                return False
            kwargs["on_found"]()

        task.wait_click_confirm.side_effect = confirm
        self.assertTrue(FurnitureTask.claim_anomaly_furniture(task))
        task.teleport_to_furniture.assert_called_once_with(Labels.anomaly_mammon)
        task.operate_click.assert_called_once()
        self.assertEqual(task.click_furniture.call_args_list, [call(Labels.anomaly_mammon)] * 2)
        self.assertEqual(task.open_claim_page.call_count, 3)
        self.assertEqual(task.ensure_main.call_count, 3)
        task.walk_until_combat.assert_not_called()
        self.assertNotIn(FurnitureTask.INFO_DAILY_FAILURE_REASON, task.info)

    def test_missing_confirm_stops_after_three_retries(self):
        task = self.task
        task.wait_click_confirm.return_value = False
        self.assertFalse(FurnitureTask.claim_anomaly_furniture(task))
        self.assertEqual(task.wait_click_confirm.call_count, 4)
        task.operate_click.assert_called_once()
        task.teleport_to_furniture.assert_called_once()
        task.walk_until_combat.assert_not_called()
        self.assertEqual(task.info[FurnitureTask.INFO_DAILY_FAILURE_REASON], "玛门")

    def test_mammon_failure_records_bilingual_reason(self):
        task = self.task
        cases = (
            ("return_false", True, "玛门"),
            ("return_false", False, "Mammon"),
            ("raise", True, "玛门"),
            ("raise", False, "Mammon"),
        )
        for mode, chinese, expected in cases:
            with self.subTest(mode=mode, chinese=chinese):
                task.info.clear()
                task.is_chinese.return_value = chinese
                if mode == "return_false":
                    task.click_furniture.side_effect = None
                    task.click_furniture.return_value = False
                else:
                    task.click_furniture.side_effect = RuntimeError("boom")
                self.assertFalse(FurnitureTask.claim_anomaly_furniture(task))
                self.assertEqual(task.info[FurnitureTask.INFO_DAILY_FAILURE_REASON], expected)

    def test_common_furniture_failure_records_bilingual_reason(self):
        task = self.task
        cases = (
            (False, "teleport_false", True, "通用家具"),
            (False, "teleport_false", False, "Common Furniture"),
            (False, "open_raises", True, "通用家具"),
            (False, "open_raises", False, "Common Furniture"),
            (True, "teleport_false", True, "通用家具, 玛门"),
            (True, "teleport_false", False, "Common Furniture, Mammon"),
            (True, "click_false", True, "通用家具"),
            (True, "click_false", False, "Common Furniture"),
        )
        for mammon_enabled, mode, chinese, expected in cases:
            with self.subTest(mammon_enabled=mammon_enabled, mode=mode, chinese=chinese):
                task.info.clear()
                task.config[task.CONF_MAMMON] = mammon_enabled
                task.is_chinese.return_value = chinese
                task.teleport_to_furniture.return_value = mode != "teleport_false"
                task.open_claim_page.side_effect = (
                    RuntimeError("open failed") if mode == "open_raises" else None
                )
                task.operate_click.return_value = mode != "click_false"
                task.click_furniture.side_effect = None
                task.click_furniture.return_value = True
                self.assertFalse(FurnitureTask.claim_anomaly_furniture(task))
                if mode == "click_false":
                    task.click_furniture.assert_called_with(Labels.anomaly_mammon)
                self.assertEqual(task.info[FurnitureTask.INFO_DAILY_FAILURE_REASON], expected)

    def test_task_disabled_clears_stale_failure_reason_and_reraises(self):
        task = self.task
        task.info[FurnitureTask.INFO_DAILY_FAILURE_REASON] = "stale error"
        task.open_claim_page.side_effect = TaskDisabledException()
        with self.assertRaises(TaskDisabledException):
            FurnitureTask.claim_anomaly_furniture(task)
        self.assertNotIn(FurnitureTask.INFO_DAILY_FAILURE_REASON, task.info)

    def test_mammon_teleport_failure_falls_back_to_common_reward(self):
        task = self.task
        for chinese, expected in ((True, "玛门"), (False, "Mammon")):
            with self.subTest(chinese=chinese):
                task.reset_mock()
                task.info.clear()
                task.config[task.CONF_MAMMON] = True
                task.is_chinese.return_value = chinese
                task.teleport_to_furniture.side_effect = lambda target: target is None
                task.operate_click.return_value = True
                task.click_furniture.side_effect = task.after_claim_action

                self.assertFalse(FurnitureTask.claim_anomaly_furniture(task))
                self.assertEqual(
                    task.teleport_to_furniture.call_args_list,
                    [call(Labels.anomaly_mammon), call(None)],
                )
                task.open_claim_page.assert_called_once()
                task.operate_click.assert_called_once()
                task.click_furniture.assert_not_called()
                self.assertEqual(task.info[FurnitureTask.INFO_DAILY_FAILURE_REASON], expected)

    def test_multiple_furniture_items_claim_common_once_and_report_only_failed(self):
        task = self.task
        items = (
            _FurnitureItem(Labels.anomaly_mammon, "玛门", "Mammon", task.CONF_MAMMON),
            _FurnitureItem(Labels.anomaly_fluff, "测试家具", "Test Furniture"),
        )
        with patch.object(FurnitureTask, "FURNITURE_ITEMS", items):
            for chinese, expected in ((True, "玛门"), (False, "Mammon")):
                with self.subTest(chinese=chinese):
                    task.reset_mock()
                    task.info.clear()
                    task.config[task.CONF_MAMMON] = True
                    task.is_chinese.return_value = chinese
                    task.teleport_to_furniture.return_value = True
                    task.operate_click.return_value = True
                    task.click_furniture.side_effect = lambda target: target != Labels.anomaly_mammon

                    self.assertFalse(FurnitureTask.claim_anomaly_furniture(task))
                    task.operate_click.assert_called_once()
                    self.assertEqual(
                        task.teleport_to_furniture.call_args_list,
                        [call(Labels.anomaly_mammon), call(Labels.anomaly_fluff)],
                    )
                    self.assertEqual(
                        task.click_furniture.call_args_list,
                        [call(Labels.anomaly_mammon)] * 4 + [call(Labels.anomaly_fluff)],
                    )
                    self.assertEqual(task.info[FurnitureTask.INFO_DAILY_FAILURE_REASON], expected)
