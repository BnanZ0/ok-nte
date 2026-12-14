import unittest
from unittest.mock import Mock, call

from src.Labels import Labels
from src.tasks.daily.FurnitureTask import FurnitureTask


class TestFurnitureTask(unittest.TestCase):
    def setUp(self):
        task = self.task = Mock(spec=FurnitureTask)
        task.CONF_MAMMON = FurnitureTask.CONF_MAMMON
        task.config = {task.CONF_MAMMON: True}
        for name in ("claim_furniture", "retry_on_action", "after_claim_action", "claim_mammon"):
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

    def test_missing_confirm_stops_after_three_retries(self):
        task = self.task
        task.wait_click_confirm.return_value = False
        self.assertFalse(FurnitureTask.claim_anomaly_furniture(task))
        self.assertEqual(task.wait_click_confirm.call_count, 4)
        task.operate_click.assert_called_once()
        task.teleport_to_furniture.assert_called_once()
        task.walk_until_combat.assert_not_called()
