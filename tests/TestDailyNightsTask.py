import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, PropertyMock, patch

from ok import TaskDisabledException, WaitFailedException

from src.Labels import Labels
from src.tasks.daily.DailyNightsTask import DailyNightsTask
from src.tasks.daily.DailyRoutineTask import DAILY_ROUTINE_ENTRIES
from src.tasks.daily.store.nine_nights import (
    EVENT_ENTRY_THRESHOLD,
    PERMANENT_EVENT_LIST_BOX,
    NineNightsStoreFlow,
    open_nine_nights_event,
)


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
    task._in_event = False
    task.team_dead = False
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
    task.is_in_team = Mock(return_value=True)
    task.next_frame = Mock()
    task.refresh_monster = Mock()
    task.screenshot = Mock()
    task.set_daily_failure_reason = Mock()
    task.log_error = Mock()
    task.enter = Mock(side_effect=lambda: setattr(task, "_in_event", True))
    task.castle = Mock()
    task.leave = Mock(side_effect=lambda: setattr(task, "_in_event", False))
    task.teleport_on_spot = Mock(return_value=True)
    task.wait_loaded = Mock()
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

    def test_daily_nights_declares_zh_cn_and_inherits_shared_hud_variance(self):
        self.assertNotIn("_CHAR_TEXT_VARIANCE", DailyNightsTask.__dict__)
        executor = SimpleNamespace(
            feature_set=None,
            scene=None,
            global_config=SimpleNamespace(get_config=lambda *args, **kwargs: {}),
            text_fix={},
            debug=False,
        )
        task = DailyNightsTask(executor, None)
        self.assertEqual(task.supported_languages, ["zh_CN"])


class TestNineNightsNavigation(unittest.TestCase):
    def _mock_nav_task(self):
        task = SimpleNamespace(
            openF4panel=Mock(),
            box_of_screen=Mock(return_value="event_list_box"),
            find_one=Mock(side_effect=["perm_btn", "event_btn", "store_btn"]),
            wait_until=Mock(side_effect=lambda fn, **kwargs: fn()),
            operate_click=Mock(),
            log_error=Mock(),
            ensure_main=Mock(),
            retry_on_action=Mock(side_effect=lambda action, fallback: action()),
        )
        return task

    def test_open_nine_nights_event_uses_explicit_event_list_box(self):
        task = self._mock_nav_task()

        self.assertTrue(open_nine_nights_event(task, time_out=5))

        task.openF4panel.assert_called_once_with()
        task.box_of_screen.assert_called_once_with(
            *PERMANENT_EVENT_LIST_BOX, name="permanent_event_list"
        )
        self.assertEqual(task.find_one.call_count, 2)
        self.assertEqual(
            task.find_one.call_args_list[0].args, (Labels.f4_permanent_events_button,)
        )
        self.assertEqual(task.find_one.call_args_list[0].kwargs, {})
        self.assertEqual(task.find_one.call_args_list[1].args, (Labels.event_999nights,))
        self.assertEqual(
            task.find_one.call_args_list[1].kwargs,
            {"box": "event_list_box", "threshold": EVENT_ENTRY_THRESHOLD},
        )

    def test_store_flow_open_reuses_shared_event_navigation(self):
        task = self._mock_nav_task()
        flow = NineNightsStoreFlow(task)

        self.assertTrue(flow.open())

        self.assertEqual(task.find_one.call_count, 3)
        self.assertEqual(task.find_one.call_args_list[2].args, (Labels.event_999nights_store,))
        self.assertEqual(task.find_one.call_args_list[2].kwargs, {})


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
    def test_enter_calls_ensure_main_before_second_approach(self):
        task = _new_daily_nights_task()
        task.enter = DailyNightsTask.enter.__get__(task, DailyNightsTask)
        task.at_table = Mock(return_value=False)
        task.approach = Mock(side_effect=[False, True])
        task.text_at = Mock(return_value=True)

        task.enter()

        self.assertEqual(task.approach.call_count, 2)
        task.ensure_main.assert_called_once_with()
        self.assertTrue(task._in_event)

    def test_leave_clicks_exit_icon_above_ocr_label(self):
        task = _new_daily_nights_task()
        task.leave = DailyNightsTask.leave.__get__(task, DailyNightsTask)
        exit_box = SimpleNamespace(name="离开沃伦大陆")
        confirm_box = SimpleNamespace(name="是否离开沃伦大陆")
        task.ocr = Mock(side_effect=[[exit_box], [confirm_box]])
        task.in_team_and_world = Mock(return_value=True)
        task._in_event = True

        task.leave()

        self.assertEqual(task.operate_click.call_args_list[0].args, (0.085, 0.116))
        self.assertFalse(task._in_event)

    def test_leave_waits_for_delayed_confirmation_ocr(self):
        task = _new_daily_nights_task()
        task.leave = DailyNightsTask.leave.__get__(task, DailyNightsTask)
        exit_box = SimpleNamespace(name="离开沃伦大陆")
        confirmation = SimpleNamespace(name="是否离开沃伦大陆")
        task.ocr = Mock(side_effect=[[exit_box], [], [confirmation]])
        task.in_team_and_world = Mock(return_value=True)
        task._in_event = True

        def require(check, timeout, msg):
            result = check()
            return result or check()

        task.require = Mock(side_effect=require)
        task.leave()

        self.assertEqual(task.ocr.call_count, 3)
        self.assertFalse(task._in_event)

    def test_do_run_rejects_non_positive_minutes(self):
        task = _new_daily_nights_task()
        task.config[DailyNightsTask.MINUTES] = 0

        with self.assertRaises(ValueError):
            task.do_run()

        task.set_daily_failure_reason.assert_called_once_with("挂机时长必须大于零")
        task.enter.assert_not_called()

    def test_do_run_records_normal_leave_error_without_retry(self):
        task = _new_daily_nights_task()
        task.checkpoint = Mock()
        task.farm = Mock()
        task.leave = Mock(side_effect=RuntimeError("exit_failed"))

        with self.assertRaisesRegex(RuntimeError, "exit_failed"):
            task.do_run()

        task.set_daily_failure_reason.assert_called_once_with("exit_failed")
        task.screenshot.assert_called_once_with("daily_999_failed")
        task.leave.assert_called_once_with()

    def test_do_run_preserves_original_error_when_leave_also_fails(self):
        task = _new_daily_nights_task()
        task.checkpoint = Mock(side_effect=RuntimeError("original_boom"))
        task.leave = Mock(side_effect=RuntimeError("leave_boom"))

        with self.assertRaisesRegex(RuntimeError, "original_boom"):
            task.do_run()

        task.set_daily_failure_reason.assert_called_once_with("original_boom")
        task.screenshot.assert_called_once_with("daily_999_failed")
        task.leave.assert_called_once_with()
        task.log_error.assert_called_once()

    def test_do_run_skips_leave_when_enter_fails_before_entering_event(self):
        task = _new_daily_nights_task()
        task.enter = Mock(side_effect=RuntimeError("未找到九百九十九夜活动入口"))

        with self.assertRaisesRegex(RuntimeError, "未找到九百九十九夜活动入口"):
            task.do_run()

        task.set_daily_failure_reason.assert_called_once_with("未找到九百九十九夜活动入口")
        task.screenshot.assert_called_once_with("daily_999_failed")
        task.leave.assert_not_called()

    def test_do_run_re_raises_task_disabled_without_leaving(self):
        task = _new_daily_nights_task()
        task.checkpoint = Mock(side_effect=TaskDisabledException())

        with self.assertRaises(TaskDisabledException):
            task.do_run()

        task.screenshot.assert_not_called()
        task.leave.assert_not_called()

    def test_deside_combat_action_revives_wiped_team_and_ensure_teleport_recovers(self):
        task = _new_daily_nights_task()
        task._farm_timer = _FakeTimer([30.0])
        task.combat_session = SimpleNamespace(switch_enabled=True, use_ultimate=True)
        task.combat_once = Mock()
        task.is_in_team = Mock(side_effect=[False, True])

        task.deside_combat_action()

        self.assertTrue(task.team_dead)
        self.assertEqual(task.fights, 1)
        task.info_set.assert_called_once_with("战斗次数", 1)
        task.operate_click.assert_called_once_with(0.501, 0.777, after_sleep=0.5)

        fallback_fun = Mock(return_value=True)
        self.assertTrue(task.ensure_teleport(fallback_fun))
        self.assertFalse(task.team_dead)
        task.teleport_on_spot.assert_called_once_with(zoom=None)
        fallback_fun.assert_not_called()

    def test_expired_timer_skips_teleport_and_reports_not_started(self):
        task = _new_daily_nights_task()
        task._farm_timer = _FakeTimer([0.0])
        task.team_dead = True
        task.checkpoint = Mock()
        fallback = Mock(return_value=True)

        self.assertFalse(task.ensure_teleport(fallback))

        fallback.assert_not_called()
        task.teleport_on_spot.assert_not_called()
        task.checkpoint.assert_not_called()
        task.wait_loaded.assert_not_called()
        task.ensure_main.assert_not_called()

    def test_revive_teleport_false_success_retries_original_destination(self):
        task = _new_daily_nights_task()
        task.team_dead = True
        task.find_traval_button = Mock(side_effect=["travel_btn", None])
        fallback = Mock(return_value=True)

        self.assertTrue(task.ensure_teleport(fallback))

        task.teleport_on_spot.assert_called_once_with(zoom=None)
        task.ensure_main.assert_called_once_with()
        fallback.assert_called_once_with()
        task.wait_loaded.assert_called_once_with()

    def test_both_teleports_false_success_fall_back_to_checkpoint(self):
        task = _new_daily_nights_task()
        task.find_traval_button = Mock(return_value="travel_btn")
        task.checkpoint = Mock()
        fallback = Mock(return_value=True)

        self.assertTrue(task.ensure_teleport(fallback))

        self.assertEqual(fallback.call_count, 2)
        task.wait_loaded.assert_not_called()
        task.checkpoint.assert_called_once_with()

    def test_two_wiped_and_revived_fights_are_counted(self):
        task = _new_daily_nights_task()
        timer = _FakeTimer([30.0, 15.0, 0.0])
        task.clock = SimpleNamespace(timer=Mock(return_value=timer))
        task.combat_session = SimpleNamespace(switch_enabled=True, use_ultimate=True)
        task.combat_once = Mock()
        task.is_in_team = Mock(side_effect=[False, False, True, False, False, True])

        def location():
            task.deside_combat_action()
            timer.advance()

        task.location_2 = Mock(side_effect=location)
        task.farm(30)

        self.assertEqual(task.fights, 2)
        self.assertEqual(task.location_2.call_count, 2)

    def test_tail_combat_wait_timeout_is_graceful_when_timer_expires(self):
        task = _new_daily_nights_task()
        timer = _FakeTimer([2.0, 0.0])
        task._farm_timer = timer
        task.combat_session = SimpleNamespace(switch_enabled=True, use_ultimate=True)

        def expire(**kwargs):
            timer.advance()
            raise WaitFailedException()

        task.combat_once = Mock(side_effect=expire)
        task.deside_combat_action()
        self.assertEqual(task.fights, 0)

    def test_non_tail_combat_wait_timeout_is_not_suppressed(self):
        task = _new_daily_nights_task()
        task._farm_timer = _FakeTimer([20.0])
        task.combat_session = SimpleNamespace(switch_enabled=True, use_ultimate=True)
        task.combat_once = Mock(side_effect=WaitFailedException())

        with self.assertRaises(WaitFailedException):
            task.deside_combat_action()

    def test_farm_skips_refresh_in_last_eight_seconds_after_fight(self):
        task = _new_daily_nights_task()
        timer = _FakeTimer([30.0, 7.0])
        task.clock = SimpleNamespace(timer=Mock(return_value=timer))
        task.is_in_team = Mock(return_value=False)

        def location():
            task.fights += 1
            timer.advance()

        task.location_2 = Mock(side_effect=location)
        task.farm(30)

        task.refresh_monster.assert_called_once_with()
        task.location_2.assert_called_once_with()

    def test_farm_uses_clock_timer_and_completes_after_fight(self):
        task = _new_daily_nights_task()
        fake_timer = _FakeTimer([30.0, 0.0])
        task.clock = SimpleNamespace(timer=Mock(return_value=fake_timer))
        task.is_in_team = Mock(return_value=False)

        def fake_location_2():
            task.fights += 1
            fake_timer.advance()

        task.location_2 = Mock(side_effect=fake_location_2)

        task.farm(30)

        task.clock.timer.assert_called_once_with(timeout=30)
        self.assertEqual(task.fights, 1)
        self.assertEqual(task.send_key_up.call_count, 3)


class TestDailyNightsCastle(unittest.TestCase):
    def _castle_task(self):
        task = _new_daily_nights_task()
        task.castle = DailyNightsTask.castle.__get__(task, DailyNightsTask)
        task._drag_map = Mock()
        task.send_key_down = Mock()
        task.middle_click = Mock()
        task.swipe_relative = Mock()
        return task

    def test_castle_returns_early_when_already_inside(self):
        task = self._castle_task()
        task.text_at = Mock(return_value=True)

        task.castle()

        task.open_map.assert_called_once_with(zoom="min")
        task.ensure_main.assert_called_once_with()
        task._drag_map.assert_not_called()
        task.travel.assert_not_called()

    def test_castle_uses_min_zoom_offset_and_aligns_camera_then_walks_forward(self):
        task = self._castle_task()
        task.label = Mock(return_value=(0.2352, 0.2792))
        task.text_at = Mock(side_effect=[False, True, False, True, True])

        task.castle()

        task.open_map.assert_called_once_with(zoom="min")
        task._drag_map.assert_not_called()
        tx, ty = task.operate_click.call_args.args
        self.assertAlmostEqual(tx, 0.2352 - 26 / 800, places=5)
        self.assertAlmostEqual(ty, 0.2792 + 68 / 450, places=5)
        self.assertEqual(task.operate_click.call_args.kwargs, {"after_sleep": 0.8})
        task.travel.assert_called_once_with()
        task.middle_click.assert_called_once_with(after_sleep=0.6)
        task.send_key_down.assert_called_once_with("w")
        task.send_key_up.assert_called_once_with("w")
        task.send_key.assert_called_once_with("f", down_time=0.2)
        task.wait_loaded.assert_called_once_with()

    def test_castle_drags_northwest_when_label_missing(self):
        task = self._castle_task()
        task.label = Mock(
            side_effect=[
                RuntimeError("未找到地图标注 赤龙古堡"),
                (0.2932, 0.4819),
            ]
        )
        task.text_at = Mock(side_effect=[False, True, False, True, True])

        task.castle()

        task._drag_map.assert_called_once_with(0.28, 0.28, 0.76, 0.76)
        tx, ty = task.operate_click.call_args.args
        self.assertAlmostEqual(tx, 0.2932 - 26 / 800, places=5)
        self.assertAlmostEqual(ty, 0.4819 + 68 / 450, places=5)

    def test_castle_drags_down_when_portal_clipped_by_top_edge(self):
        task = self._castle_task()
        task.label = Mock(
            side_effect=[
                (0.50, 0.08 - 68 / 450),  # portal ty = 0.08 < 0.12
                (0.50, 0.50 - 68 / 450),
            ]
        )
        task.text_at = Mock(side_effect=[False, True, False, True, True])

        task.castle()

        self.assertEqual(task._drag_map.call_count, 1)
        fx, fy, tx, ty = task._drag_map.call_args.args
        self.assertGreater(ty, fy)

    def test_castle_drags_up_when_portal_clipped_by_bottom_edge(self):
        task = self._castle_task()
        task.label = Mock(
            side_effect=[
                (0.50, 0.94 - 68 / 450),  # portal ty = 0.94 > 0.88
                (0.50, 0.50 - 68 / 450),
            ]
        )
        task.text_at = Mock(side_effect=[False, True, False, True, True])

        task.castle()

        self.assertEqual(task._drag_map.call_count, 1)
        fx, fy, tx, ty = task._drag_map.call_args.args
        self.assertLess(ty, fy)

    def test_castle_drags_left_when_portal_clipped_by_right_edge(self):
        task = self._castle_task()
        task.label = Mock(
            side_effect=[
                (0.95 + 26 / 800, 0.50 - 68 / 450),  # portal tx = 0.95 > 0.88
                (0.50 + 26 / 800, 0.50 - 68 / 450),
            ]
        )
        task.text_at = Mock(side_effect=[False, True, False, True, True])

        task.castle()

        self.assertEqual(task._drag_map.call_count, 1)
        fx, fy, tx, ty = task._drag_map.call_args.args
        self.assertLess(tx, fx)

    def test_castle_raises_when_label_never_found_after_dragging(self):
        task = self._castle_task()
        task.label = Mock(side_effect=RuntimeError("未找到地图标注 赤龙古堡"))
        task.text_at = Mock(return_value=False)

        with self.assertRaisesRegex(RuntimeError, "未找到地图标注 赤龙古堡"):
            task.castle()

        self.assertEqual(task._drag_map.call_count, 12)
        nw_calls = task._drag_map.call_args_list[:5]
        se_calls = task._drag_map.call_args_list[5:]
        self.assertTrue(all(c.args == (0.28, 0.28, 0.76, 0.76) for c in nw_calls))
        self.assertTrue(all(c.args == (0.76, 0.76, 0.28, 0.28) for c in se_calls))

    def test_castle_skips_movement_when_prompt_already_visible_after_travel(self):
        task = self._castle_task()
        task.label = Mock(return_value=(0.2352, 0.2792))
        task.text_at = Mock(side_effect=[False, True, True, True])

        task.castle()

        task.middle_click.assert_not_called()
        task.send_key_down.assert_not_called()
        task.send_key_up.assert_not_called()
        task.send_key.assert_called_once_with("f", down_time=0.2)
        task.wait_loaded.assert_called_once_with()

    def test_castle_releases_w_when_wait_until_raises_disabled(self):
        task = self._castle_task()
        task.label = Mock(return_value=(0.2352, 0.2792))
        task.text_at = Mock(side_effect=[False, True, False])
        task.wait_until = Mock(side_effect=TaskDisabledException())

        with self.assertRaises(TaskDisabledException):
            task.castle()

        task.send_key_down.assert_called_once_with("w")
        task.send_key_up.assert_called_once_with("w")

    def test_drag_map_falls_back_to_swipe_relative_without_cursor_sync(self):
        task = _new_daily_nights_task()
        task._executor = SimpleNamespace(interaction=SimpleNamespace())
        task.swipe_relative = Mock()
        task._drag_map = DailyNightsTask._drag_map.__get__(task, DailyNightsTask)

        task._drag_map(0.28, 0.28, 0.76, 0.76, duration=0.4)

        task.swipe_relative.assert_called_once_with(0.28, 0.28, 0.76, 0.76, duration=0.4)

    def test_drag_map_uses_update_mouse_pos_for_down_move_and_up(self):
        import win32con

        task = _new_daily_nights_task()
        posted = []
        updated = []

        def fake_update(x, y, activate=True):
            self.assertFalse(activate)
            token = ("lp", x, y)
            updated.append((x, y))
            return token

        inter = SimpleNamespace(
            try_activate=Mock(),
            capture=SimpleNamespace(get_abs_cords=lambda x, y: (x + 10, y + 20)),
            _cursor_sync=SimpleNamespace(set_cursor_pos=Mock()),
            update_mouse_pos=fake_update,
            post=lambda msg, wp, lp: posted.append((msg, wp, lp)),
            operate=lambda fn, block=True, restore_cursor=True: fn(),
        )
        task._executor = SimpleNamespace(interaction=inter)
        task._drag_map = DailyNightsTask._drag_map.__get__(task, DailyNightsTask)

        with (
            patch.object(DailyNightsTask, "width", new_callable=PropertyMock, return_value=1000),
            patch.object(DailyNightsTask, "height", new_callable=PropertyMock, return_value=500),
        ):
            task._drag_map(0.2, 0.3, 0.6, 0.7, duration=0.0, steps=2)

        self.assertEqual(updated, [(200, 150), (400, 250), (600, 350), (600, 350)])
        self.assertEqual(
            posted,
            [
                (win32con.WM_LBUTTONDOWN, win32con.MK_LBUTTON, ("lp", 200, 150)),
                (win32con.WM_MOUSEMOVE, win32con.MK_LBUTTON, ("lp", 400, 250)),
                (win32con.WM_MOUSEMOVE, win32con.MK_LBUTTON, ("lp", 600, 350)),
                (win32con.WM_LBUTTONUP, 0, ("lp", 600, 350)),
            ],
        )


if __name__ == "__main__":
    unittest.main()
