import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from ok import TaskDisabledException

from src.Labels import Labels
from src.tasks.daily.DailyNightsTask import DailyNightsTask
from src.tasks.daily.DailyRoutineTask import DAILY_ROUTINE_ENTRIES
from src.tasks.daily.store.nine_nights import NineNightsStoreFlow


class _FakeTimer:
    def __init__(self, remaining_values):
        self._values = list(remaining_values)
        self._index = 0

    def remaining(self):
        if self._index >= len(self._values):
            return 0.0
        return self._values[self._index]

    def expired(self):
        return self.remaining() <= 0.0

    def advance(self):
        self._index += 1


def _new_daily_nights_task():
    task = object.__new__(DailyNightsTask)
    task.config = {
        DailyNightsTask.MINUTES: 60,
        DailyNightsTask.CONF_USE_ULT: False,
        DailyNightsTask.CONF_DONT_SWITCH: True,
    }
    task._farm_timer = None
    task.fights = 0
    task.do_teleport_on_spot = False
    task.open_map = Mock()
    task.sleep = Mock()
    task.box_of_screen = Mock(return_value="bonfire_box")
    task.find_one = Mock(return_value=None)
    task.operate_click = Mock()
    task.find_traval_button = Mock(return_value=None)
    task.wait_until = Mock(side_effect=lambda check, **kwargs: check())
    task.travel = Mock()
    task.ensure_main = Mock()
    task.map_zoom = Mock()
    task.rest = Mock(return_value=True)
    task.require = Mock(side_effect=lambda check, timeout, msg: check())
    task.info_set = Mock()
    task.send_key = Mock()
    task.send_key_up = Mock()
    task.is_in_team = Mock(return_value=False)
    task.refresh_monster = Mock()
    task.screenshot = Mock()
    task.enter = Mock()
    task.castle = Mock()
    task.leave = Mock()
    return task


class TestDailyNightsRegistration(unittest.TestCase):
    def test_daily_999_registered_before_store_purchase_and_disabled_by_default(self):
        ids = [entry.task_id for entry in DAILY_ROUTINE_ENTRIES]
        self.assertIn("daily_999", ids)
        self.assertLess(ids.index("daily_999"), ids.index("store_purchase"))

        entry = next(e for e in DAILY_ROUTINE_ENTRIES if e.task_id == "daily_999")
        self.assertIs(entry.task_class, DailyNightsTask)
        self.assertFalse(entry.enabled_by_default)
        config_text = Path("src/config.py").read_text(encoding="utf-8")
        self.assertIn('["src.tasks.daily.DailyNightsTask", "DailyNightsTask"]', config_text)


class TestNineNightsStoreEntry(unittest.TestCase):
    def test_event_999nights_entry_uses_relaxed_vertical_variance(self):
        task = SimpleNamespace(
            find_one=Mock(return_value="entry_box"),
            wait_until=Mock(side_effect=lambda fn, **kwargs: fn()),
            operate_click=Mock(),
            log_error=Mock(),
        )
        flow = NineNightsStoreFlow(task)

        self.assertTrue(flow._click_entry(Labels.event_999nights, "九百九十九夜"))
        task.find_one.assert_called_once_with(
            Labels.event_999nights, vertical_variance=0.34, threshold=0.8
        )
        task.operate_click.assert_called_once_with("entry_box", after_sleep=1)

    def test_other_entries_use_default_find_one(self):
        task = SimpleNamespace(
            find_one=Mock(return_value="store_box"),
            wait_until=Mock(side_effect=lambda fn, **kwargs: fn()),
            operate_click=Mock(),
            log_error=Mock(),
        )
        flow = NineNightsStoreFlow(task)

        self.assertTrue(flow._click_entry(Labels.event_999nights_store, "九百九十九夜商店"))
        task.find_one.assert_called_once_with(Labels.event_999nights_store)


class TestDailyNightsCheckpoint(unittest.TestCase):
    def test_checkpoint_clicks_found_bonfire_icon(self):
        task = _new_daily_nights_task()
        task.label = Mock(return_value=(0.56375, 0.56444))
        task.find_one = Mock(return_value="bonfire_match")

        task.checkpoint()

        task.operate_click.assert_called_once_with("bonfire_match", after_sleep=0.7)
        task.travel.assert_called_once_with()
        task.map_zoom.assert_called_once_with("mid")

    def test_checkpoint_clicks_coordinates_when_player_arrow_occludes_bonfire(self):
        task = _new_daily_nights_task()
        task.label = Mock(return_value=(0.56375, 0.56444))
        task.find_one = Mock(return_value=None)
        task.find_traval_button = Mock(return_value="travel_btn")

        task.checkpoint()

        task.operate_click.assert_called_once()
        task.travel.assert_called_once_with()
        task.ensure_main.assert_not_called()
        task.map_zoom.assert_called_once_with("mid")

    def test_checkpoint_continues_when_already_standing_on_center_bonfire(self):
        task = _new_daily_nights_task()
        # Offset (51/800, 29/450) puts target bonfire right at (0.5, 0.5)
        task.label = Mock(return_value=(0.5 + 51 / 800, 0.5 + 29 / 450))
        task.find_one = Mock(return_value=None)
        task.find_traval_button = Mock(return_value=None)
        task.rest = Mock(return_value=True)

        task.checkpoint()

        task.travel.assert_not_called()
        task.ensure_main.assert_called_once_with()
        task.map_zoom.assert_called_once_with("mid")

    def test_checkpoint_raises_when_bonfire_missing_away_from_center(self):
        task = _new_daily_nights_task()
        task.label = Mock(return_value=(0.8, 0.8))
        task.find_one = Mock(return_value=None)
        task.find_traval_button = Mock(return_value=None)

        with self.assertRaisesRegex(RuntimeError, "残丝长巷室内篝火不可用"):
            task.checkpoint()


class TestDailyNightsLifecycle(unittest.TestCase):
    def test_do_run_rejects_non_positive_minutes(self):
        task = _new_daily_nights_task()
        task.config[DailyNightsTask.MINUTES] = 0

        with self.assertRaises(ValueError):
            task.do_run()

    def test_do_run_screenshots_and_leaves_on_error(self):
        task = _new_daily_nights_task()
        task.checkpoint = Mock(side_effect=RuntimeError("boom"))

        with self.assertRaisesRegex(RuntimeError, "boom"):
            task.do_run()

        task.screenshot.assert_called_once_with("daily_999_failed")
        task.leave.assert_called_once_with()

    def test_do_run_re_raises_task_disabled_without_leaving(self):
        task = _new_daily_nights_task()
        task.checkpoint = Mock(side_effect=TaskDisabledException())

        with self.assertRaises(TaskDisabledException):
            task.do_run()

        task.screenshot.assert_not_called()
        task.leave.assert_not_called()

    def test_farm_uses_clock_timer_and_completes_after_fight(self):
        task = _new_daily_nights_task()
        fake_timer = _FakeTimer([30.0, 0.0])
        task.clock = SimpleNamespace(timer=Mock(return_value=fake_timer))

        def fake_location_2():
            task.fights += 1
            fake_timer.advance()

        task.location_2 = Mock(side_effect=fake_location_2)

        task.farm(30)

        task.clock.timer.assert_called_once_with(timeout=30)
        self.assertEqual(task.fights, 1)
        self.assertEqual(task.send_key_up.call_count, 3)


if __name__ == "__main__":
    unittest.main()
