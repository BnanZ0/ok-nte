import unittest
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

from ok import TaskDisabledException

from src.config import config
from src.tasks.daily.DailyRoutineTask import DailyRoutineTask
from src.tasks.daily.ElymsIdleTask import ElymsIdleTask
from src.tasks.NTEOneTimeTask import NTEOneTimeTask


class TestElymsIdleTask(unittest.TestCase):
    def setUp(self):
        task = self.task = object.__new__(ElymsIdleTask)
        task.name = "曳尔沐待机"
        task.config = {}
        task.default_config = {}
        task.config_description = {}
        task.config_type = {}
        task.sleep_check_interval = 0.1
        task._enabled = task.running = False
        task.pos = Mock()
        task.pos.panels.esc.gift = (0.1, 0.2)
        for name in (
            "ensure_main",
            "openESCpanel",
            "operate_click",
            "sleep",
            "box_of_screen",
            "ocr",
            "log_info",
            "set_daily_failure_reason",
            "info_clear",
            "scroll_relative",
        ):
            setattr(task, name, Mock())
        task.wait_panel = Mock(return_value=True)
        task.wait_ocr = Mock(return_value=[SimpleNamespace(name="羁遇奖励")])
        task.operate = lambda action, **kwargs: action()
        task.scroll_and_is_end = Mock(return_value=True)
        self.routine = routine = object.__new__(DailyRoutineTask)
        routine._executor = SimpleNamespace(onetime_tasks=[task])
        routine.config = {routine.CONF_ITEMS: routine.default_items()}
        routine.routine_task_configs = {}
        routine.get_task_by_class = lambda cls: task if cls is ElymsIdleTask else None
        routine._active_routine_task = None
        routine.sleep_check_interval = 0.2
        routine.task_status = {}
        routine._plugin_configs_checked = True
        routine.info_set = routine.log_info = routine.screenshot = routine.ensure_main = Mock()

    def test_registration_and_separate_switches(self):
        entry = [ElymsIdleTask.__module__, ElymsIdleTask.__name__]
        self.assertEqual(config["onetime_tasks"].count(entry), 1)
        routine = self.routine
        self.assertIs(routine.task_for_id("elyms_idle"), self.task)
        self.assertNotIn("elyms_idle", routine.queue_batch_status())
        routine.set_item_enabled("elyms_idle", True)
        self.assertIn("elyms_idle", routine.queue_batch_status())
        self.assertNotIn("gift", routine.queue_batch_status())
        routine.set_item_enabled("gift", True)
        routine.set_item_enabled("elyms_idle", False)
        self.assertIn("gift", routine.queue_batch_status())
        self.assertNotIn("elyms_idle", routine.queue_batch_status())

    def test_single_daily_run_without_any_gift_profile(self):
        task = self.task
        task.ocr.side_effect = [
            [SimpleNamespace(name="曳"), SimpleNamespace(name="尔 沐")],
            [SimpleNamespace(name="1510/3500")],
            [SimpleNamespace(name="0 / 3")],
        ]
        self.routine.request_single_task("elyms_idle")
        with patch.object(NTEOneTimeTask, "run"):
            self.routine.run()
        self.assertEqual(self.routine.task_status, {"elyms_idle": "success"})
        self.assertEqual(task.sleep.call_args_list.count(call(18)), 1)
        self.assertEqual(task.operate_click.call_args_list.count(call(*task.DETAIL_TAB)), 1)
        self.assertEqual(task.operate_click.call_args_list.count(call(*task.POPUP_CLOSE)), 2)
        self.assertEqual(task.ensure_main.call_count, 2)
        task.set_daily_failure_reason.assert_not_called()

    def test_detail_click_not_effective_fails_before_wait_or_popup(self):
        task = self.task
        task.ocr.return_value = [SimpleNamespace(name="曳尔沐")]
        task.wait_ocr.return_value = []
        self.routine._execute_routine_item("elyms_idle", task)
        self.assertEqual(self.routine.task_status, {"elyms_idle": "failed"})
        task.wait_ocr.assert_called_once_with(
            *task.DETAIL_REWARD_BOX,
            match=task.DETAIL_REWARD_RE,
            time_out=8,
            raise_if_not_found=False,
        )
        self.assertNotIn(call(18), task.sleep.call_args_list)
        self.assertNotIn(call(*task.POPUP_CLOSE), task.operate_click.call_args_list)
        task.set_daily_failure_reason.assert_called_once()
        self.assertEqual(task.ensure_main.call_count, 2)

    def test_detail_reward_text_does_not_match_gift_counter(self):
        self.assertIsNotNone(self.task.DETAIL_REWARD_RE.search("羁 遇 奖 励"))
        self.assertIsNone(self.task.DETAIL_REWARD_RE.search("赠送1/3"))

    def test_missing_character_ends_at_list_bottom(self):
        task = self.task
        task.ocr.return_value = [SimpleNamespace(name="其他角色")]
        self.assertFalse(task.do_run())
        task.set_daily_failure_reason.assert_called_once()
        self.assertNotIn(call(18), task.sleep.call_args_list)
        self.assertEqual(task.ensure_main.call_count, 2)

    def test_missing_confirmation_is_an_independent_failure(self):
        task = self.task
        task.ocr.side_effect = [[SimpleNamespace(name="尔沐")], [], []]
        self.routine._execute_routine_item("elyms_idle", task)
        self.assertEqual(self.routine.task_status, {"elyms_idle": "failed"})
        task.set_daily_failure_reason.assert_called_once()
        self.assertEqual(task.ensure_main.call_count, 2)

    def test_cancel_interrupts_without_more_clicks(self):
        task = self.task
        task.ocr.side_effect = TaskDisabledException()
        with self.assertRaises(TaskDisabledException):
            task.do_run()
        task.ensure_main.assert_called_once()
        self.assertNotIn(call(*task.POPUP_CLOSE), task.operate_click.call_args_list)

    def test_match_after_scrolling_only_visits_last_slot(self):
        task = self.task
        task.ocr.side_effect = [[], [], [], [], [], [SimpleNamespace(name="曳尔沐")]]
        task.scroll_and_is_end.return_value = False
        self.assertTrue(task._find_elyms())
        expected = [call(task.SLOT_X, y) for y in (*task.SLOT_YS, task.SLOT_YS[-1])]
        self.assertEqual(task.operate_click.call_args_list, expected)

    def test_missing_panel_stops_before_visiting_characters(self):
        task = self.task
        task.wait_panel.return_value = False
        self.assertFalse(task.do_run())
        task.ocr.assert_not_called()
        task.operate_click.assert_called_once_with(*task.pos.panels.esc.gift)
        task.set_daily_failure_reason.assert_called_once()
