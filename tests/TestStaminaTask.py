import unittest
from unittest.mock import Mock, call

import numpy as np
from ok import Box, TaskDisabledException, WaitFailedException

from src.combat.BaseCombatTask import SleepCheckSkip
from src.Labels import Labels
from src.tasks.BaseStaminaTask import BaseStaminaTask, DailyActivity
from src.tasks.onetime.AnomalyTask import AnomalyTask


class TestStaminaTask(unittest.TestCase):
    def test_remaining_stamina_uses_daily_consumption_and_clamps_at_zero(self):
        for used, target, expected in ((0, 180, 180), (60, 120, 60), (120, 120, 0), (120, 60, 0)):
            with self.subTest(used=used, target=target):
                self.assertEqual(
                    BaseStaminaTask.calculate_remaining_stamina(DailyActivity(used, 40), target),
                    expected,
                )

    def test_daily_completion_skips_even_when_the_other_observation_is_missing(self):
        for activity in (DailyActivity(180, None), DailyActivity(None, 100)):
            with self.subTest(activity=activity):
                self.assertTrue(BaseStaminaTask.daily_activity_complete(activity))
                self.assertEqual(BaseStaminaTask.calculate_remaining_stamina(activity, 240), 0)

    def test_satisfied_user_target_needs_no_additional_observations(self):
        self.assertEqual(
            BaseStaminaTask.calculate_remaining_stamina(DailyActivity(120, None), 120), 0
        )
        self.assertEqual(
            BaseStaminaTask.calculate_remaining_stamina(DailyActivity(None, None), 0), 0
        )

    def test_unknown_progress_cannot_be_treated_as_zero(self):
        for activity in (
            DailyActivity(None, 40),
            DailyActivity(60, None),
            DailyActivity(None, None),
        ):
            with self.subTest(activity=activity):
                with self.assertRaises(ValueError):
                    BaseStaminaTask.calculate_remaining_stamina(activity, 180)

    def _task(self):
        task = object.__new__(AnomalyTask)
        task.config = {}
        task.daily_stamina_config = {BaseStaminaTask.CONF_STAMINA_TARGET: 120}
        task.sleep_check_skip = SleepCheckSkip()
        task.check_combat = Mock()
        task.info = {"used stamina": 0}
        task.info_set = task.info.__setitem__
        task.log_info = Mock()
        task.read_daily_activity = Mock(return_value=DailyActivity(60, 40))
        return task

    def test_target_resolution_distinguishes_daily_and_reward_count_modes(self):
        task = self._task()
        self.assertEqual(task.resolve_stamina_target(), 60)
        self.assertEqual(task.daily_stamina_config[task.CONF_STAMINA_TARGET], 120)
        self.assertTrue(task.sleep_check_skip.all)
        task.daily_stamina_config[task.CONF_STAMINA_TARGET] = 0
        task.read_daily_activity.reset_mock()
        self.assertEqual(task.resolve_stamina_target(), 0)
        task.read_daily_activity.assert_not_called()
        task.daily_stamina_config = None
        self.assertIsNone(task.resolve_stamina_target())
        task.read_daily_activity.assert_not_called()

    def test_restore_only_for_daily_shortage_when_enabled(self):
        task = self._task()
        task.get_stamina = Mock(return_value=80)
        task.restore_stamina = Mock(return_value=80)
        self.assertEqual(task.prepare_reward_count(180, 40), 2)
        task.daily_stamina_config[task.CONF_AUTO_RESTORE] = True
        self.assertEqual(task.prepare_reward_count(None, 40), 2)
        self.assertEqual(task.prepare_reward_count(80, 40), 2)
        task.restore_stamina.assert_not_called()

        self.assertEqual(task.prepare_reward_count(180, 40), 2)
        task.restore_stamina.assert_called_once_with(80, 180)

    def test_restore_budget_excludes_spending_above_daily_requirement(self):
        for spent, balance, expected in ((0, 180, 4), (60, 120, 3), (0, 240, 6)):
            with self.subTest(spent=spent, balance=balance):
                task = self._task()
                task.daily_stamina_config.update(
                    {task.CONF_AUTO_RESTORE: True, task.CONF_STAMINA_TARGET: 240}
                )
                task.info_set("used stamina", spent)
                task.read_daily_activity.return_value = DailyActivity(spent, 40)
                task.get_stamina = Mock(return_value=balance)
                task.restore_stamina = Mock()
                self.assertEqual(
                    task.prepare_reward_count(task.resolve_stamina_target(), 40), expected
                )
                task.restore_stamina.assert_not_called()

    def test_weekly_spending_reduces_only_the_remaining_daily_shortage(self):
        task = self._task()
        task.daily_stamina_config.update(
            {task.CONF_AUTO_RESTORE: True, task.CONF_STAMINA_TARGET: 240}
        )
        task.info_set("used stamina", 60)
        task.get_stamina = Mock(return_value=100)
        task.restore_stamina = Mock(return_value=160)
        self.assertEqual(task.prepare_reward_count(180, 40), 4)
        task.restore_stamina.assert_called_once_with(100, 120)

    def test_no_stamina_match_is_distinct_from_zero(self):
        task = self._task()
        task.wait_ocr = Mock()
        for text, expected in (
            ("...", -1),
            ("0/360", 0),
            ("207/360", 207),
            ("207l360", 207),
            ("85/240", 85),
        ):
            with self.subTest(text=text):
                task.wait_ocr.return_value = [Box(0, 0, 10, 10, name=text)]
                self.assertEqual(task.get_stamina(), expected)

    def _recovery_task(self):
        task = self._task()
        task.daily_stamina_config[task.CONF_AUTO_RESTORE] = True
        task.log_warning = Mock()
        task.operate_click = Mock()
        task.click = Mock(return_value=True)
        task._check_action_interval = Mock(return_value=True)
        task.operate = Mock(side_effect=lambda action, **kwargs: action())
        task.sleep = Mock()
        task.ensure_main = Mock()
        task.open_f1_domain = Mock()
        task.bottle = Box(1255, 514, 81, 153)
        task.confirm = Box(1833, 1182, 95, 95)
        task.icon = Box(2018, 57, 50, 50)

        def find_one(label, **kwargs):
            return task.icon if label == Labels.stamina_icon else task.bottle

        task.find_one = Mock(side_effect=find_one)
        task.find_confirm = Mock(side_effect=[task.confirm, task.confirm, None] * 3)
        task.box_of_screen = Mock(return_value=Box(0, 0, 100, 50))
        task._bottle_selected = Mock(return_value=True)
        task.get_stamina = Mock(return_value=150)

        def wait(condition, pre_action=None, post_action=None, raise_if_not_found=False, **kwargs):
            for _ in range(3):
                if pre_action:
                    pre_action()
                if result := condition():
                    return result
                if post_action:
                    post_action()
            if raise_if_not_found:
                raise WaitFailedException()
            return None

        task.wait_until = wait
        return task

    def test_selected_card_uses_relative_brightness_without_color_or_quantity_ocr(self):
        task = self._task()
        task._executor = Mock()
        bottle = Box(1255, 514, 81, 153)
        for background, highlight in ((18, 40), (90, 140)):
            for offset in (-236, 0, 236):
                with self.subTest(background=background, offset=offset):
                    frame = np.full((720, 1600, 3), background, dtype=np.uint8)
                    frame[500:515, 1240 + offset : 1350 + offset] = highlight
                    task._executor.frame = frame
                    self.assertEqual(task._bottle_selected(bottle), offset == 0)

    def test_restore_batches_bottles_then_recalculates_the_shortage(self):
        for current, required, balances, plus_clicks in (
            (0, 180, [180], 2),
            (30, 180, [210], 2),
            (30, 180, [90, 210], 3),
            (30, 91, [91], 1),
            (30, 90, [90], 0),
        ):
            with self.subTest(current=current, required=required, balances=balances):
                task = self._recovery_task()
                task.get_stamina.side_effect = balances
                self.assertEqual(task.restore_stamina(current, required), balances[-1])
                clicks = task.operate_click.call_args_list
                self.assertEqual(sum(c.args[:2] == (0.777, 0.7236) for c in clicks), plus_clicks)
                self.assertEqual(task.click.call_count, len(balances))
                self.assertNotIn(call(0.5, 0.89, after_sleep=2), clicks)
                self.assertEqual(task.get_stamina.call_count, len(balances))

    def test_restore_disabled_while_waiting_for_input_keeps_affordable_rewards(self):
        task = self._recovery_task()
        task.get_stamina.return_value = 80

        def revoke(action, **kwargs):
            task.daily_stamina_config[task.CONF_AUTO_RESTORE] = False
            action()

        task.operate.side_effect = revoke
        self.assertEqual(task.prepare_reward_count(180, 40), 2)
        task.click.assert_not_called()
        task.get_stamina.assert_called_once()
        task.open_f1_domain.assert_called_once()

    def test_restore_disabled_after_click_reads_balance_without_retry_or_next_batch(self):
        task = self._recovery_task()
        task.find_confirm.side_effect = [task.confirm] * 3 + [None]
        task.get_stamina.side_effect = [30, 90]

        def disable_after_click(*args, **kwargs):
            task.daily_stamina_config[task.CONF_AUTO_RESTORE] = False
            return True

        task.click.side_effect = disable_after_click
        self.assertEqual(task.prepare_reward_count(180, 60), 1)
        task.click.assert_called_once_with(task.confirm, move=True)
        self.assertEqual(task.get_stamina.call_count, 2)
        task.open_f1_domain.assert_not_called()

    def test_restore_disabled_during_balance_read_skips_next_batch(self):
        task = self._recovery_task()

        def disable_at_readback():
            task.daily_stamina_config[task.CONF_AUTO_RESTORE] = False
            return 90

        task.get_stamina.side_effect = disable_at_readback
        self.assertEqual(task.restore_stamina(30, 180), 90)
        task.click.assert_called_once_with(task.confirm, move=True)
        task.open_f1_domain.assert_not_called()

    def test_restore_retries_only_after_input_at_the_current_button_position(self):
        for next_frame, retry in ((2.05, False), (4.0, True)):
            with self.subTest(next_frame=next_frame):
                task = self._recovery_task()
                moved = Box(1870, 1160, 95, 95)
                task.clock = Mock(UNSET=-1)
                task.clock.now.return_value = 0
                frames = iter([task.confirm, task.confirm, moved, None])

                def wait_for_input(action, **kwargs):
                    if not task.click.called:
                        task.clock.now.return_value = 1.9
                    action()

                def find(**kwargs):
                    if task.click.called:
                        task.clock.now.return_value = next_frame
                    return next(frames)

                task.operate.side_effect = wait_for_input
                task.find_confirm.side_effect = find
                self.assertEqual(task.restore_stamina(90, 150), 150)
                expected = [call(task.confirm, move=True)]
                if retry:
                    expected.append(call(moved, move=True))
                self.assertEqual(task.click.call_args_list, expected)
                task._check_action_interval.assert_called_with("operate_click", 2)

    def test_restore_button_lost_before_input_does_not_assume_success(self):
        task = self._recovery_task()
        task.find_confirm.side_effect = [task.confirm, None]
        self.assertEqual(task.restore_stamina(90, 150), 90)
        task.click.assert_not_called()
        task.get_stamina.assert_not_called()
        task.open_f1_domain.assert_called_once()

    def test_restore_rejected_input_does_not_assume_success(self):
        task = self._recovery_task()
        task.click.return_value = False
        self.assertEqual(task.restore_stamina(90, 150), 90)
        task.click.assert_called_once_with(task.confirm, move=True)
        task.get_stamina.assert_not_called()
        task.open_f1_domain.assert_called_once()

    def test_restore_observes_after_submission_crosses_wait_deadline(self):
        task = self._recovery_task()
        task.find_confirm.side_effect = [task.confirm] * 3 + [None]
        wait = task.wait_until

        def wait_with_late_click(condition, post_action=None, **kwargs):
            if post_action and task.find_confirm.called and not task.click.called:
                self.assertFalse(condition())
                post_action()
                # wait_condition checks the deadline before capturing another frame.
                if kwargs.get("raise_if_not_found"):
                    raise WaitFailedException()
                return None
            return wait(condition, post_action=post_action, **kwargs)

        task.wait_until = wait_with_late_click
        self.assertEqual(task.restore_stamina(90, 150), 150)
        task.click.assert_called_once_with(task.confirm, move=True)
        task.get_stamina.assert_called_once()
        task.open_f1_domain.assert_not_called()

    def test_recovery_failure_preserves_affordable_rewards_and_closes_panel(self):
        for failure in ("missing", "unselected", "no_confirm"):
            with self.subTest(failure=failure):
                task = self._recovery_task()
                task.daily_stamina_config[task.CONF_AUTO_RESTORE] = True
                task.get_stamina.return_value = 85
                task.icon = None
                if failure == "missing":
                    task.bottle = None
                elif failure == "unselected":
                    task._bottle_selected.return_value = False
                else:
                    task.find_confirm = Mock(return_value=None)
                self.assertEqual(task.prepare_reward_count(180, 40), 2)
                task.ensure_main.assert_called_once_with(check_exit=True)
                task.open_f1_domain.assert_called_once_with()
                task.click.assert_not_called()

    def test_second_panel_failure_keeps_first_batch_balance(self):
        task = self._recovery_task()

        def after_first_batch():
            task.bottle = None
            return 90

        task.get_stamina.side_effect = after_first_batch
        self.assertEqual(task.restore_stamina(30, 150), 90)
        task.click.assert_called_once_with(task.confirm, move=True)

    def test_uncertain_result_stops_topping_up_but_keeps_existing_balance(self):
        for outcome in (-1, 80, 81, WaitFailedException(), RuntimeError("OCR unavailable")):
            with self.subTest(outcome=outcome):
                task = self._recovery_task()
                task.get_stamina.side_effect = [outcome]
                self.assertEqual(task.restore_stamina(80, 180), 80)
                task.click.assert_called_once_with(task.confirm, move=True)
                task.open_f1_domain.assert_called_once_with()

    def test_recovery_does_not_swallow_cancellation(self):
        task = self._recovery_task()
        task.operate_click.side_effect = TaskDisabledException()
        with self.assertRaises(TaskDisabledException):
            task.restore_stamina(80, 180)
        task.open_f1_domain.assert_not_called()

    def test_bottle_selection_precedes_quantity_and_retries_missed_clicks(self):
        for misses in (0, 2):
            with self.subTest(misses=misses):
                task = self._recovery_task()
                task._bottle_selected.side_effect = [False] * misses + [True]
                self.assertEqual(task.restore_stamina(30, 150), 150)
                clicks = task.operate_click.call_args_list
                plus = call(0.777, 0.7236, hcenter=True, after_sleep=0.2)
                self.assertEqual(
                    clicks[: clicks.index(plus)], [call(task.bottle, after_sleep=1)] * misses
                )

    def test_unselected_bottle_never_adjusts_quantity_or_confirms(self):
        task = self._recovery_task()
        task._bottle_selected.return_value = False
        self.assertEqual(task.restore_stamina(30, 150), 30)
        self.assertFalse(
            any(c.args[:2] == (0.777, 0.7236) for c in task.operate_click.call_args_list)
        )
        task.find_confirm.assert_not_called()

    def test_open_recovery_retries_plus_only_while_bottle_is_missing(self):
        for misses in (0, 2):
            with self.subTest(misses=misses):
                task = self._recovery_task()
                bottles = iter([None] * misses)
                task.find_one.side_effect = lambda label, **kw: (
                    next(bottles, task.bottle)
                    if label == Labels.stamina_recovery_item_2
                    else task.icon
                )
                self.assertEqual(task.restore_stamina(90, 150), 150)
                clicks = task.operate_click.call_args_list
                self.assertEqual(clicks.count(call(0.9094, 0.0514, after_sleep=2)), misses)
                task.click.assert_called_once_with(task.confirm, move=True)

    def test_persistent_use_button_recovers_without_assuming_success(self):
        task = self._recovery_task()
        task.find_confirm = Mock(return_value=task.confirm)

        self.assertEqual(task.restore_stamina(90, 150), 90)
        task.click.assert_any_call(task.confirm, move=True)
        task.get_stamina.assert_not_called()
        task.ensure_main.assert_called_once_with(check_exit=True)
        task.open_f1_domain.assert_called_once_with()

    def test_missed_popup_click_retries_only_dismissal_until_stamina_icon_returns(self):
        from src.config import config

        task = self._recovery_task()
        dismiss = call(0.5, 0.89, after_sleep=2)

        def find_one(label, threshold=0, **kwargs):
            if label == Labels.stamina_recovery_item_2:
                return task.bottle
            if label != Labels.stamina_icon:
                return None
            # Observed icon scores behind the reward popup and on the clear F1 page.
            score = 0.78 if task.operate_click.call_args_list.count(dismiss) < 2 else 0.92
            minimum = threshold or config["template_matching"]["default_threshold"]
            return task.icon if score >= minimum else None

        task.find_one.side_effect = find_one
        self.assertEqual(task.restore_stamina(90, 150), 150)
        clicks = task.operate_click.call_args_list
        self.assertEqual(clicks.count(dismiss), 2)
        task.click.assert_called_once_with(task.confirm, move=True)
        task.open_f1_domain.assert_not_called()

    def test_stuck_popup_is_dismissed_without_repeating_submission(self):
        task = self._recovery_task()
        task.icon = None
        self.assertEqual(task.restore_stamina(80, 180), 80)
        task.ensure_main.assert_called_once_with(check_exit=True)
        task.open_f1_domain.assert_called_once_with()
        task.click.assert_called_once_with(task.confirm, move=True)

    def test_unreadable_daily_spending_disables_only_recovery(self):
        task = self._recovery_task()
        task.daily_stamina_config[task.CONF_AUTO_RESTORE] = True
        task.info_set("used stamina", None)
        task.get_stamina.return_value = 80
        self.assertEqual(task.prepare_reward_count(180, 40), 2)
        task.operate_click.assert_not_called()
        task.click.assert_not_called()

    def test_panel_failure_keeps_sleep_checks_disabled(self):
        task = self._task()

        def fail_read():
            self.assertTrue(task.sleep_check_skip.all)
            task.sleep_check()
            raise ValueError("activity panel unavailable")

        task.read_daily_activity.side_effect = fail_read

        with self.assertRaises(ValueError):
            task.resolve_stamina_target()

        task.read_daily_activity.assert_called_once_with()
        self.assertTrue(task.sleep_check_skip.all)
        task.check_combat.assert_not_called()
