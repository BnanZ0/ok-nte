import unittest
from unittest.mock import Mock, call

from ok import Box, TaskDisabledException

from src.Labels import Labels
from src.scene.PositionMap import PositionMap
from src.tasks.onetime.VolleyballTask import VolleyballTask


class TestVolleyballTask(unittest.TestCase):
    def setUp(self):
        task = self.task = object.__new__(VolleyballTask)
        task.config = {task.CONF_MODE: task.MODE_EXP}
        task._receive_key = "j"
        task._player_view_selected = False
        task._executor = Mock()
        task._executor.method.width = 2560
        task._executor.method.height = 1440
        task.wait_until = Mock(side_effect=lambda condition, **kwargs: condition())
        task.find_exit = Mock(return_value=True)
        task.find_one = Mock()
        task._executor.device_manager.supported_ratio = 16 / 9
        task.pos = PositionMap(task)
        task.is_spike = Mock(return_value=False)
        task.bring_to_front = Mock(return_value=True)
        task.move_mouse_relative = Mock(return_value=1)
        task.send_key = Mock(return_value=True)
        task.send_key_down = Mock()
        task.sleep = Mock()
        task.next_frame = Mock()
        task.log_info = Mock()
        task.log_warning = Mock()

    def test_all_starting_views_reach_player_view(self):
        task = self.task
        for initial in range(3):
            with self.subTest(initial=initial):
                task._player_view_selected = False
                task.send_key.reset_mock()
                task.move_mouse_relative.reset_mock()
                task.find_one.side_effect = lambda label: (
                    (initial + task.send_key.call_count) % 3 != 0
                )
                self.assertTrue(task.prepare_overhead_view())
                self.assertEqual(task.send_key.call_count, (4, 3, 2)[initial])
                self.assertEqual((initial + task.send_key.call_count) % 3, 1)
                self.assertTrue(all(c.args == ("z",) for c in task.send_key.call_args_list))
                dx, dy = task.move_mouse_relative.call_args.args
                self.assertEqual(dx, 0)
                self.assertGreater(dy, 0)

    def test_camera_requires_match_and_confirmed_icon(self):
        task = self.task
        task.find_exit.return_value = False
        self.assertFalse(task.prepare_overhead_view())
        task.send_key.assert_not_called()
        task.find_exit.return_value = True
        for visible in (True, False):
            task.find_one.return_value = visible
            self.assertFalse(task.prepare_overhead_view())
        task.move_mouse_relative.assert_not_called()

    def test_retries_z_while_ball_view_persists_until_icon_confirms(self):
        task = self.task
        task.find_one.side_effect = [None, None, Box(2501, 582, 28, 24)]
        self.assertTrue(task.prepare_overhead_view())
        self.assertEqual([c.args for c in task.send_key.call_args_list], [("z",)] * 3)
        task.move_mouse_relative.assert_called_once()

    def test_final_step_delayed_icon_does_not_require_another_z(self):
        task = self.task
        icon = Box(2501, 582, 28, 24)
        task.find_one.side_effect = [icon] * 5 + [None, None, icon]
        task.wait_until.side_effect = lambda condition, **kwargs: condition() or condition()
        self.assertTrue(task.prepare_overhead_view())
        self.assertEqual([c.args for c in task.send_key.call_args_list], [("z",)] * 7)
        task.move_mouse_relative.assert_called_once()

    def test_camera_timeout_still_tracks_landing(self):
        task = self.task
        task.get_task_by_class = Mock()
        task.wait_until.return_value = None
        task.wait_until.side_effect = None

        def find(label, **kwargs):
            if label == Labels.volleyball_land_mark:
                return Box(1800, 676, 90, 88)
            return None

        task.find_one.side_effect = find
        task.executor.next_frame.side_effect = TaskDisabledException("stop")
        with self.assertRaises(TaskDisabledException):
            task.auto_play()
        task.log_warning.assert_called_once()
        task.move_mouse_relative.assert_not_called()
        self.assertEqual(task.find_one.call_args.args, (Labels.volleyball_land_mark,))
        task.send_key_down.assert_called_once_with("d")
        task.executor.interaction.send_key_up.assert_called_once_with("d")

    def test_one_view_selection_per_run_and_one_tilt_per_match(self):
        task = self.task
        task.get_task_by_class = Mock()
        task.is_service = Mock(return_value=False)
        tilts_at_round_start = []

        def wait(condition, **kwargs):
            if condition is task.find_exit:
                tilts_at_round_start.append(task.move_mouse_relative.call_count)
            return condition()

        task.wait_until.side_effect = wait
        task.operate_click = Mock()
        task.play_once = Mock()
        # 第一场中途退出图标短暂消失, 再出现后才进入真正的结算界面。
        frames = iter(["play", "transition", "play", "restart", "loading", "play", "play"])
        scene = next(frames)

        def advance(seconds):
            nonlocal scene
            if seconds <= 0.1:
                scene = next(frames, None)
                if scene is None:
                    raise TaskDisabledException("stop")

        def find(label):
            if label == Labels.volleyball_mouse_icon:
                return (2 + task.send_key.call_count) % 3 != 0
            if label == Labels.volleyball_restart and scene == "restart":
                return Box(0, 0, 10, 10)

        task.sleep.side_effect = advance
        task.find_exit.side_effect = lambda: scene == "play"
        task.find_one.side_effect = find
        with self.assertRaises(TaskDisabledException):
            task.auto_play()
        self.assertEqual([c.args for c in task.send_key.call_args_list], [("z",), ("z",)])
        task.log_warning.assert_not_called()
        self.assertEqual(task.move_mouse_relative.call_count, 2)
        self.assertEqual(tilts_at_round_start, [1, 2])
        task.operate_click.assert_called_once()

    def test_chase_then_hit_then_fall_back(self):
        task = self.task
        diagonal = Box(981, 1054, 90, 88)
        task.find_one.side_effect = [
            diagonal,
            diagonal,
            Box(981, 676, 90, 88),
            Box(1235, 676, 90, 88),
            None,
        ]
        task.play_once()
        self.assertCountEqual(task.send_key_down.call_args_list, [call("a"), call("s")])
        releases = task.executor.interaction.send_key_up.call_args_list
        self.assertEqual(releases, [call("s"), call("a")])
        self.assertEqual(task.send_key.call_args.args, ("j",))
        task.play_once()
        self.assertEqual(task.send_key.call_args.args, ("k",))
        self.assertEqual(task.send_key.call_args.kwargs["interval"], 0.5)

    def test_at_landing_alternates_only_after_successful_press(self):
        task = self.task
        task.find_one.return_value = Box(1235, 676, 90, 88)
        task.send_key.side_effect = [True, False, True, True]
        for _ in range(4):
            task.play_once()
        attempts = task.send_key.call_args_list
        self.assertEqual([c.args[0] for c in attempts], ["j", "k", "k", "j"])
        self.assertTrue(all(c.kwargs["interval"] == 0.15 for c in attempts))

    def test_lost_marker_or_capture_timeout_stops_movement(self):
        task = self.task
        for frame in (object(), None):
            with self.subTest(timeout=frame is None):
                task.executor.next_frame.return_value = frame
                task.find_one.side_effect = [Box(1800, 676, 90, 88), None]
                task.executor.interaction.send_key_up.reset_mock()
                task.track_landing()
                task.executor.interaction.send_key_up.assert_called_once_with("d")
                task.send_key.assert_not_called()

    def test_missing_landing_only_repeats_j_and_k(self):
        task = self.task
        task.find_one.return_value = None
        for _ in range(8):
            task.play_once()
        self.assertEqual([c.args[0] for c in task.send_key.call_args_list], ["j", "k"] * 4)
        task.send_key_down.assert_not_called()

    def test_stop_releases_both_directions(self):
        task = self.task
        task.find_one.return_value = Box(1800, 300, 90, 88)
        task.executor.next_frame.side_effect = TaskDisabledException("stop")
        with self.assertRaises(TaskDisabledException):
            task.track_landing()
        releases = task.executor.interaction.send_key_up.call_args_list
        self.assertCountEqual(releases, [call("d"), call("w")])

    def test_chase_defaults_on_and_can_be_disabled_without_stopping_receive(self):
        task = self.task
        for mode in (task.MODE_EXP, task.MODE_AUTO):
            with self.subTest(mode=mode):
                task.config = {task.CONF_MODE: mode}
                self.assertTrue(task.auto_chase_enabled())
                task.config[task.CONF_AUTO_CHASE] = False
                task.get_task_by_class = Mock()
                task.sleep.side_effect = TaskDisabledException("stop")
                task.send_key.reset_mock()
                with self.assertRaises(TaskDisabledException):
                    task.auto_play()
                task.bring_to_front.assert_not_called()
                task.find_one.assert_not_called()
                self.assertEqual(task.send_key.call_args.args, ("j",))

    def test_weekly_chase_defaults_on(self):
        task = self.task
        task.config[task.CONF_MODE] = task.MODE_WC
        task.find_one.return_value = Box(1235, 676, 90, 88)
        task.play_once()
        self.assertEqual(task.find_one.call_args.args, (Labels.volleyball_land_mark,))
        self.assertEqual(task.send_key.call_args.kwargs["interval"], 0.15)

    def test_weekly_opt_out_skips_camera_and_receive(self):
        task = self.task
        task.config[task.CONF_MODE] = task.MODE_WC
        task.config[task.CONF_AUTO_CHASE] = False
        task.play_once()
        task.bring_to_front.assert_not_called()
        task.find_one.assert_not_called()
        task.send_key.assert_not_called()
