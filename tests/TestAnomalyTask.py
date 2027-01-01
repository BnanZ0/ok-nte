import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from ok import CannotFindException, TaskDisabledException, WaitFailedException

from src.tasks.onetime.AnomalyTask import AnomalyTask


class FakeDailyTask(AnomalyTask):
    def __init__(self, config):
        self.config = config
        self.sync_config = Mock()
        self.log_info = Mock()
        self.log_warning = Mock()


class TestAnomalyTask(unittest.TestCase):
    def _entry_task(self, *, stamina=200, target=180):
        task = FakeDailyTask(
            {
                AnomalyTask.CONF_TASK_TYPE: AnomalyTask.TASK_EXP_COIN,
                AnomalyTask.CONF_EXP_TARGET: AnomalyTask.EXP_CHAR,
            }
        )
        task.info = {}
        task.info_set = task.info.__setitem__
        task.ensure_main = Mock()
        task.open_f1_domain = Mock()
        task.pos = SimpleNamespace(
            panels=SimpleNamespace(f1=SimpleNamespace(domain=SimpleNamespace(exp=(0.1, 0.2))))
        )
        task.operate_click = Mock()
        task.sleep = Mock()

        def read_target():
            task.info_set("must use stamina", target)
            return target

        def read_stamina():
            if stamina >= 0:
                task.info_set("当前体力", stamina)
            return stamina

        task.resolve_stamina_target = Mock(side_effect=read_target)
        task.get_stamina = Mock(side_effect=read_stamina)
        task.wait_until = Mock(return_value=[SimpleNamespace(y=1)])
        task.click_traval_button = Mock()
        task.wait_in_team = Mock()
        task.enter_anomaly_from_interac = Mock()
        return task

    def test_full_entry_restarts_after_failures_at_each_navigation_stage(self):
        for stage in (
            "ensure_main",
            "open_f1_domain",
            "wait_until",
            "click_traval_button",
            "wait_in_team",
            "enter_anomaly_from_interac",
        ):
            with self.subTest(stage=stage):
                task = self._entry_task()
                operation = getattr(task, stage)
                operation.side_effect = [
                    CannotFindException(),
                    WaitFailedException(),
                    CannotFindException(),
                    operation.return_value,
                ]

                self.assertTrue(task.enter_anomaly(0))

                self.assertEqual(task.ensure_main.call_count, 4)
                self.assertEqual(operation.call_count, 4)
                task.get_stamina.assert_called_once_with()
                task.resolve_stamina_target.assert_called_once_with()
                self.assertEqual(task.info_get("双倍次数"), 2)
                self.assertEqual(task.info_get("单倍次数"), 1)

    def test_restore_once_before_navigation_retries_and_use_observed_balance(self):
        task = self._entry_task(stamina=30, target=90)
        task.info_set("used stamina", 0)
        task.daily_stamina_config = {task.CONF_AUTO_RESTORE: True}
        task.restore_stamina = Mock(return_value=90)
        task.click_traval_button.side_effect = [CannotFindException(), None]

        self.assertTrue(task.enter_anomaly(0))
        task.restore_stamina.assert_called_once_with(30, 120)
        self.assertEqual((task.info_get("双倍次数"), task.info_get("单倍次数")), (1, 0))

    def test_failed_f1_reopen_retries_navigation_without_another_restore(self):
        task = self._entry_task(stamina=80, target=180)
        task.daily_stamina_config = {task.CONF_AUTO_RESTORE: True}
        task.info_set("used stamina", 0)
        task._use_stamina_bottles = Mock(side_effect=WaitFailedException())
        task.open_f1_domain.side_effect = [None, CannotFindException(), None]

        self.assertTrue(task.enter_anomaly(0))
        task._use_stamina_bottles.assert_called_once_with(2)
        self.assertEqual(task.open_f1_domain.call_count, 3)
        self.assertEqual(task.operate_click.call_args_list[0].args, task.pos.panels.f1.domain.exp)
        self.assertEqual(task.info_get("双倍次数"), 1)

        task.info_clear()
        task.info_set("used stamina", 0)
        task.open_f1_domain.side_effect = None
        self.assertTrue(task.enter_anomaly(0))
        self.assertEqual(task._use_stamina_bottles.call_count, 2)

    def test_full_entry_stops_after_four_attempts(self):
        task = self._entry_task()
        task.enter_anomaly_from_interac.side_effect = CannotFindException()

        self.assertFalse(task.enter_anomaly(0))

        self.assertEqual(task.open_f1_domain.call_count, 4)
        self.assertEqual(task.enter_anomaly_from_interac.call_count, 4)
        task.get_stamina.assert_called_once_with()

    def test_nearby_reentry_success_does_not_open_full_navigation(self):
        task = self._entry_task()

        self.assertTrue(task.enter_anomaly(2, retry=True))

        task.enter_anomaly_from_interac.assert_called_once_with(2, retry=True)
        task.open_f1_domain.assert_not_called()

    def test_reentry_fallback_preserves_reward_plan_and_completed_progress(self):
        task = self._entry_task()
        task.enter_anomaly_from_interac.side_effect = [None, CannotFindException(), None]
        task.do_combat_and_claim = Mock(side_effect=[True, False, True, True])
        task.exit_anomaly = Mock()
        task.wait_click_confirm = Mock()

        self.assertTrue(task.do_run())

        self.assertEqual(task.open_f1_domain.call_count, 2)
        task.get_stamina.assert_called_once_with()
        task.resolve_stamina_target.assert_called_once_with()
        self.assertEqual(
            [call.args[0] for call in task.do_combat_and_claim.call_args_list],
            [True, True, True, False],
        )
        self.assertEqual(task.enter_anomaly_from_interac.call_args_list[1].kwargs, {"retry": True})

    def test_claim_stops_after_three_consecutive_failures(self):
        task = self._entry_task()
        task.do_combat_and_claim = Mock(side_effect=[False, False, False, True, True, True])
        task.exit_anomaly = Mock()
        task.wait_click_confirm = Mock()

        self.assertFalse(task.do_run())

        self.assertEqual(task.do_combat_and_claim.call_count, 3)
        self.assertEqual(task.enter_anomaly_from_interac.call_count, 3)
        self.assertEqual(task.exit_anomaly.call_count, 3)
        task.wait_click_confirm.assert_not_called()

    def test_successful_claim_resets_failure_count(self):
        task = self._entry_task()
        task.do_combat_and_claim = Mock(side_effect=[False, False, True, False, False, True, True])
        task.exit_anomaly = Mock()
        task.wait_click_confirm = Mock()

        self.assertTrue(task.do_run())

        self.assertEqual(
            [call.args[0] for call in task.do_combat_and_claim.call_args_list],
            [True, True, True, True, True, True, False],
        )
        self.assertEqual(task.enter_anomaly_from_interac.call_count, 5)

    def test_failed_reentry_stops_combat(self):
        task = self._entry_task()
        task.enter_anomaly_from_interac.side_effect = [None] + [WaitFailedException()] * 5
        task.do_combat_and_claim = Mock(return_value=False)
        task.exit_anomaly = Mock()
        task.wait_click_confirm = Mock()

        self.assertFalse(task.do_run())

        self.assertEqual(task.open_f1_domain.call_count, 5)
        task.do_combat_and_claim.assert_called_once_with(True)
        task.wait_click_confirm.assert_not_called()

    def test_skip_and_insufficient_stamina_do_not_retry(self):
        for target, stamina, expected in ((0, 200, None), (180, 0, False)):
            with self.subTest(target=target, stamina=stamina):
                task = self._entry_task(target=target, stamina=stamina)

                self.assertIs(task.do_run(), expected)

                task.ensure_main.assert_called_once()
                task.enter_anomaly_from_interac.assert_not_called()

    def test_failed_stamina_read_is_retried(self):
        task = self._entry_task(stamina=-1)

        self.assertFalse(task.enter_anomaly(0))

        self.assertEqual(task.get_stamina.call_count, 4)
        self.assertNotIn("当前体力", task.info)
        task.enter_anomaly_from_interac.assert_not_called()

    def test_reward_plan_respects_stamina_target_and_reward_limit(self):
        for stamina, target, limit, expected in (
            (200, None, 0, (2, 1)),
            (80, 180, 0, (1, 0)),
            (200, 41, 0, (1, 0)),
            (200, 180, 1, (0, 1)),
        ):
            with self.subTest(stamina=stamina, target=target, limit=limit):
                task = self._entry_task(stamina=stamina, target=target)
                task.config[task.CONF_CLAIM_REWARD_COUNT] = limit

                self.assertTrue(task.enter_anomaly(0))

                self.assertEqual((task.info_get("双倍次数"), task.info_get("单倍次数")), expected)

    def test_new_run_reads_stamina_again_after_framework_clears_info(self):
        task = self._entry_task()
        self.assertTrue(task.enter_anomaly(0))

        task.info_clear()

        self.assertTrue(task.enter_anomaly(0))
        self.assertEqual(task.get_stamina.call_count, 2)
        self.assertEqual(task.resolve_stamina_target.call_count, 2)

    def test_cancellation_and_unexpected_errors_propagate_without_retry(self):
        for retry in (False, True):
            for error in (TaskDisabledException(), RuntimeError("unexpected")):
                with self.subTest(retry=retry, error=type(error)):
                    task = self._entry_task()
                    task.enter_anomaly_from_interac.side_effect = error

                    with self.assertRaises(type(error)):
                        task.enter_anomaly(0, retry=retry)

                    task.enter_anomaly_from_interac.assert_called_once()

    def test_interaction_wait_failures_fall_back_to_full_entry(self):
        for failed_wait in range(4):
            with self.subTest(failed_wait=failed_wait):
                task = self._entry_task()
                task.enter_anomaly_from_interac = AnomalyTask.enter_anomaly_from_interac.__get__(
                    task
                )
                task.enter_anomaly_full = Mock(return_value=True)
                task.walk_until_interac = Mock()
                task.find_one = Mock(return_value=None)
                task.click_sub_idx = Mock()
                task.wait_until.side_effect = [True] * failed_wait + [WaitFailedException()]

                self.assertTrue(task.enter_anomaly(0, retry=True))

                task.enter_anomaly_full.assert_called_once_with(0)
                task.wait_in_team.assert_not_called()
                for call in task.wait_until.call_args_list:
                    self.assertTrue(call.kwargs["raise_if_not_found"])

    def _claim_task(self):
        task = FakeDailyTask({})
        task.walk_until_combat = Mock()
        task.combat_once = Mock()
        task.rotate_and_find_treasure = Mock()
        task.walk_to_treasure = Mock()
        task.send_interac = Mock()
        task.find_all_claim = Mock(return_value=[])
        task.find_interac = Mock(return_value=[SimpleNamespace(y=10)])
        task.click_interac_with_alt = Mock(return_value=True)
        task.operate_click = Mock()
        task.sleep = Mock()
        task.is_in_team = Mock(return_value=True)
        task.screenshot = Mock()
        task.wait_until = Mock(return_value=None)
        task._executor = SimpleNamespace(interaction=SimpleNamespace(try_activate=Mock()))
        return task

    def _make_claim_box(self, x, width=10):
        box = SimpleNamespace(x=x, width=width)
        box.copy = Mock(return_value=SimpleNamespace(x=x + width * 3))
        return box

    def test_claim_keeps_fast_path_when_f_succeeds(self):
        task = self._claim_task()
        single = self._make_claim_box(100)
        double = self._make_claim_box(300)
        task.wait_until.return_value = [single, double]

        self.assertTrue(task.do_combat_and_claim(True))

        task.send_interac.assert_called_once_with(handle_claim=False)
        task.click_interac_with_alt.assert_not_called()
        task.executor.interaction.try_activate.assert_not_called()
        double.copy.assert_called_once_with(x_offset=30)
        task.operate_click.assert_called_once_with(double.copy.return_value)

    def test_claim_falls_back_to_alt_click_when_f_times_out(self):
        task = self._claim_task()
        single = self._make_claim_box(100)
        double = self._make_claim_box(300)
        task.wait_until.side_effect = [None, [single, double]]

        self.assertTrue(task.do_combat_and_claim(True))

        task.send_interac.assert_called_once_with(handle_claim=False)
        task.executor.interaction.try_activate.assert_called_once_with(force=True)
        task.click_interac_with_alt.assert_called_once_with(after_sleep=0.5)
        double.copy.assert_called_once_with(x_offset=30)
        task.operate_click.assert_called_once_with(double.copy.return_value)

    def test_claim_retry_skips_close_click_while_in_team_and_saves_screenshot_on_failure(self):
        task = self._claim_task()
        task.is_in_team.return_value = True

        self.assertFalse(task.do_combat_and_claim(True))

        task.operate_click.assert_not_called()
        task.screenshot.assert_called_once_with("anomaly_claim_fail")

    def test_claim_retry_clicks_close_when_not_in_team(self):
        task = self._claim_task()
        single = self._make_claim_box(100)
        double = self._make_claim_box(300)
        task.is_in_team.return_value = False
        task.wait_until.side_effect = [None, None, [single, double]]

        self.assertTrue(task.do_combat_and_claim(False))

        task.operate_click.assert_any_call(0.839, 0.347, after_sleep=2)
        single.copy.assert_called_once_with(x_offset=30)

    def test_shift_id_custom_cycle_keeps_friendly_experience_labels_and_sets_next_task(self):
        self.assertIn(AnomalyTask.EXP_CHAR, AnomalyTask.CYCLE_CUSTOM_OPTIONS)
        self.assertNotIn(
            AnomalyTask.CYCLE_CUSTOM_OPTION_FMT.format(task=AnomalyTask.TASK_EXP_COIN, id=1),
            AnomalyTask.CYCLE_CUSTOM_OPTIONS,
        )
        daily = FakeDailyTask(
            {
                AnomalyTask.CONF_CYCLEB_TASK_MODE: AnomalyTask.CYCLE_CUSTOM,
                AnomalyTask.CONF_TASK_TYPE: AnomalyTask.TASK_EXP_COIN,
                AnomalyTask.CONF_EXP_TARGET: AnomalyTask.EXP_ARC,
                AnomalyTask.CONF_CUSTOM_CYCLE: [
                    AnomalyTask.EXP_ARC,
                    AnomalyTask.CYCLE_CUSTOM_OPTION_FMT.format(task=AnomalyTask.TASK_ABILITY, id=5),
                ],
            }
        )

        daily.on_daily_end(True)

        self.assertEqual(daily.config[AnomalyTask.CONF_TASK_TYPE], AnomalyTask.TASK_ABILITY)
        self.assertEqual(daily.config[AnomalyTask.CONF_ABILITY_ID], 5)
        daily.sync_config.assert_called_once_with()

    def test_custom_cycle_uses_first_option_when_current_task_is_not_in_cycle(self):
        daily = FakeDailyTask(
            {
                AnomalyTask.CONF_TASK_TYPE: AnomalyTask.TASK_EXP_COIN,
                AnomalyTask.CONF_EXP_TARGET: AnomalyTask.EXP_CHAR,
                AnomalyTask.CONF_CUSTOM_CYCLE: [
                    AnomalyTask.CYCLE_CUSTOM_OPTION_FMT.format(task=AnomalyTask.TASK_ARC, id=3),
                ],
            }
        )

        daily.shift_custom_cycle()

        self.assertEqual(daily.config[AnomalyTask.CONF_TASK_TYPE], AnomalyTask.TASK_ARC)
        self.assertEqual(daily.config[AnomalyTask.CONF_ARC_ID], 3)
        daily.sync_config.assert_called_once_with()

    def test_custom_cycle_ignores_empty_or_invalid_cycle_entries(self):
        for cycle in ([], ["无效循环项"]):
            with self.subTest(cycle=cycle):
                daily = FakeDailyTask(
                    {
                        AnomalyTask.CONF_TASK_TYPE: AnomalyTask.TASK_EXP_COIN,
                        AnomalyTask.CONF_EXP_TARGET: AnomalyTask.EXP_CHAR,
                        AnomalyTask.CONF_CUSTOM_CYCLE: cycle,
                    }
                )

                daily.shift_custom_cycle()

                self.assertEqual(
                    daily.config[AnomalyTask.CONF_TASK_TYPE], AnomalyTask.TASK_EXP_COIN
                )
                daily.sync_config.assert_not_called()

    def test_shift_id_dispatches_sub_task_cycle(self):
        daily = FakeDailyTask(
            {
                AnomalyTask.CONF_CYCLEB_TASK_MODE: AnomalyTask.CYCLE_SUB_TASK,
                AnomalyTask.CONF_TASK_TYPE: AnomalyTask.TASK_ABILITY,
                AnomalyTask.CONF_ABILITY_ID: 5,
            }
        )

        daily.on_daily_end(True)

        self.assertEqual(daily.config[AnomalyTask.CONF_ABILITY_ID], 1)
        daily.sync_config.assert_called_once_with()
