import unittest
from unittest.mock import Mock, patch

from ok import Box, FinishedException, TaskDisabledException
from ok.feature.Box import find_boxes_by_name

from src import LAUNCHER_EXE
from src.Labels import Labels
from src.tasks.onetime.LauncherTask import LauncherTask


class TestLauncherTask(unittest.TestCase):
    def test_update_wait_extends_timeout_by_elapsed_seconds(self):
        task = object.__new__(LauncherTask)
        with patch("src.utils.clock._read_monotonic", return_value=100) as read_clock:
            started = task.clock.now()
            timer = task.clock.timer(timeout=10)
            read_clock.return_value = 103
            task._extend_timeout_for_update(timer, started)
            read_clock.return_value = 110
            self.assertFalse(timer.expired())
            read_clock.return_value = 113
            self.assertTrue(timer.expired())

    def _make_task(self):
        task = object.__new__(LauncherTask)
        task.log_info = Mock()
        task.log_warning = Mock()
        task.log_info_gated = Mock()
        task.sleep = Mock()
        task.capture_config = Mock()
        task.capture_config.GAME_CAPTURE_CONFIG = {"windows": {"hwnd_class": "UnrealWindow"}}
        task.capture_config.LAUNCHER_CAPTURE_CONFIG = {
            "windows": {"hwnd_class": "Qt51517QWindowOwnDC"}
        }
        return task

    def _make_popup_task(self):
        task = self._make_task()
        task._find_process = Mock(return_value=None)
        task._ensure_launcher_visible = Mock(return_value=True)
        task._launcher_button_state = Mock(return_value=(False, None))
        task.box_of_screen = Mock()
        task.find_one = Mock(return_value=Box(1010, 315, 32, 32, name=Labels.launcher_popup_close))
        retry = Box(880, 510, 40, 20, name="重试")
        task.ocr = Mock(side_effect=lambda *args, match: find_boxes_by_name([retry], match))
        task.click = Mock()
        return task, retry

    def test_launcher_stops_after_three_popup_retries(self):
        task, retry = self._make_popup_task()
        with self.assertRaises(TaskDisabledException):
            task._click_start_game()
        self.assertEqual([c.args[0] for c in task.click.call_args_list], [retry] * 3)

    def test_game_can_start_after_last_popup_retry(self):
        task, retry = self._make_popup_task()
        task._find_process.side_effect = [None, None, None, {"pid": 1}]
        self.assertTrue(task._click_start_game())
        self.assertEqual([c.args[0] for c in task.click.call_args_list], [retry] * 3)

    def test_popup_retry_matches_only_standalone_button_text(self):
        for text in ("重试", "Retry", "retry", " RETRY ", "Please retry", "请重试", "Cancel"):
            with self.subTest(text=text):
                task, button = self._make_popup_task()
                button.name = text
                task._find_process.side_effect = [None, {"pid": 1}]
                self.assertTrue(task._click_start_game())
                is_retry = text.strip().lower() in ("重试", "retry")
                expected = button if is_retry else task.find_one.return_value
                task.click.assert_called_once_with(expected, after_sleep=2)

    def test_start_without_popup_skips_ocr(self):
        task, _ = self._make_popup_task()
        task._find_process.side_effect = [None, {"pid": 1}]
        task.find_one.return_value = None
        start = Box(1493, 931, 100, 40, name=Labels.launcher_start)
        task._launcher_button_state.return_value = (True, start)
        self.assertTrue(task._click_start_game())
        task.ocr.assert_not_called()
        task.click.assert_called_once_with(start, after_sleep=1)

    def test_hidden_launcher_is_shown_before_capture(self):
        task = self._make_task()

        with (
            patch("src.tasks.onetime.LauncherTask.win32gui.IsIconic", side_effect=[False, False]),
            patch(
                "src.tasks.onetime.LauncherTask.win32gui.IsWindowVisible", side_effect=[False, True]
            ),
            patch("src.tasks.onetime.LauncherTask.win32gui.ShowWindow") as show_window,
        ):
            self.assertTrue(task._restore_window_if_minimized(123, "NTEGame.exe"))

        show_window.assert_called_once_with(123, 5)

    def test_capture_stops_when_launcher_cannot_be_shown(self):
        task = self._make_task()
        task.capture_config = Mock()
        task._ensure_launcher_visible = Mock(return_value=False)

        with self.assertRaisesRegex(TaskDisabledException, "Launcher window is not visible"):
            task._capture_launcher()

    def test_find_process_window_uses_launcher_capture_window_class(self):
        task = self._make_task()
        proc = {"pid": 1, "name": LAUNCHER_EXE[0]}
        task._find_window_for_process = Mock(return_value=123)

        with (
            patch(
                "src.tasks.onetime.LauncherTask.psutil.process_iter", return_value=[Mock(info=proc)]
            ),
            patch("src.tasks.onetime.LauncherTask.win32ts.ProcessIdToSessionId", return_value=2),
        ):
            self.assertEqual(task._find_process_window(LAUNCHER_EXE), (proc, 123))

        task._find_window_for_process.assert_called_once_with(
            proc,
            hwnd_class="Qt51517QWindowOwnDC",
            require_title=False,
        )

    def test_find_process_window_only_detects_processes_in_current_session(self):
        task = self._make_task()
        other_process = {"pid": 101, "name": LAUNCHER_EXE[0]}
        local_process = {"pid": 102, "name": LAUNCHER_EXE[0]}
        task._find_window_for_process = Mock(return_value=0)
        sessions = {100: 2, 101: 1, 102: 2}

        with (
            patch("src.tasks.onetime.LauncherTask.os.getpid", return_value=100),
            patch(
                "src.tasks.onetime.LauncherTask.win32ts.ProcessIdToSessionId",
                side_effect=sessions.__getitem__,
            ),
            patch("src.tasks.onetime.LauncherTask.psutil.process_iter") as process_iter,
        ):
            process_iter.return_value = [Mock(info=other_process)]
            self.assertEqual(task._find_process_window(LAUNCHER_EXE), (None, 0))

            process_iter.return_value.append(Mock(info=local_process))
            self.assertEqual(task._find_process_window(LAUNCHER_EXE), (local_process, 0))

    def test_find_window_callback_continues_after_visible_match(self):
        task = self._make_task()

        def enum_windows(callback, _):
            self.assertTrue(callback(101, None))
            self.assertTrue(callback(102, None))

        with (
            patch("src.tasks.onetime.LauncherTask.win32gui.EnumWindows", side_effect=enum_windows),
            patch("src.tasks.onetime.LauncherTask.win32gui.IsWindow", return_value=True),
            patch("src.tasks.onetime.LauncherTask.win32gui.IsWindowEnabled", return_value=True),
            patch(
                "src.tasks.onetime.LauncherTask.win32process.GetWindowThreadProcessId",
                return_value=(0, 1),
            ),
            patch(
                "src.tasks.onetime.LauncherTask.win32gui.IsWindowVisible", side_effect=[True, False]
            ),
        ):
            self.assertEqual(task._find_window_for_process({"pid": 1}), 101)

    def test_run_exits_app_on_error_when_exit_after_task_is_enabled(self):
        task = self._make_task()
        task.log_error = Mock()
        task._executor = Mock(onetime_tasks=[Mock(exit_after_task=True)])
        task.do_run = Mock(side_effect=TaskDisabledException("Timed out"))

        with (
            patch("src.tasks.onetime.LauncherTask.BaseNTETask.run", return_value=None),
            patch("src.tasks.onetime.LauncherTask.communicate.quit.emit") as quit_emit,
        ):
            with self.assertRaises(FinishedException):
                task.run()

        quit_emit.assert_called_once()
        task.executor.pause.assert_not_called()

    def test_run_pauses_executor_on_error_without_exit_after_task(self):
        task = self._make_task()
        task.log_error = Mock()
        task._executor = Mock(onetime_tasks=[Mock(exit_after_task=False)])
        task.do_run = Mock(side_effect=TaskDisabledException("Timed out"))

        with (
            patch("src.tasks.onetime.LauncherTask.BaseNTETask.run", return_value=None),
            patch("src.tasks.onetime.LauncherTask.communicate.quit.emit") as quit_emit,
        ):
            with self.assertRaisesRegex(TaskDisabledException, "Timed out"):
                task.run()

        quit_emit.assert_not_called()
        task.executor.pause.assert_called_once()

    def test_format_launcher_diagnostics_and_timeout_screenshot(self):
        task = self._make_task()
        frame = Mock(shape=(720, 1280, 3))
        capture_method = type("BitBltCaptureMethod", (), {})()
        hwnd_window = Mock(hwnd=263218, width=1280, height=720)
        task._executor = Mock(
            _frame=frame,
            _last_frame=None,
            device_manager=Mock(capture_method=capture_method, hwnd_window=hwnd_window),
        )
        task.find_one = Mock(side_effect=[Mock(confidence=0.612), None])
        task.screenshot = Mock()

        summary = task._format_launcher_diagnostics()
        self.assertIn("capture=BitBltCaptureMethod", summary)
        self.assertIn("hwnd=263218 win=1280x720", summary)
        self.assertIn("frame=(720, 1280, 3)", summary)
        self.assertIn("0.612", summary)
        self.assertIn("=none", summary)

        task._save_launcher_timeout_screenshot()
        task.screenshot.assert_called_once_with(
            "launcher_click_start_game_timeout",
            frame=frame,
            show_box=True,
        )
