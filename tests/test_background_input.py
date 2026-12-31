import unittest
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

import win32con

from src.interaction.NTEInteraction import NTEInteraction


@patch("src.interaction.NTEInteraction.background_input", return_value=True)
class BackgroundInputTest(unittest.TestCase):
    def test_nested_click_uses_messages_without_cursor_or_activation(self, _enabled):
        window = SimpleNamespace(visible_monitors=[], device_manager=None)
        with (
            patch("src.interaction.NTEInteraction.CursorSync") as sync,
            patch("src.interaction.NTEInteraction.MouseInputBlocker") as blocker,
            patch("src.interaction.NTEInteraction.GetCursorPos") as read,
            patch("src.interaction.NTEInteraction.SendInput") as send,
        ):
            method = NTEInteraction(Mock(), window)
            method.post = Mock(return_value=True)
            method.update_mouse_pos = Mock(return_value=42)
            method.activate()
            method.block_input()
            method.operate(
                lambda: method.operate(lambda: method.click(4, 5, move_back=True), block=True),
                block=True,
            )
            self.assertFalse(method.move_mouse_relative(2, 3))
            self.assertEqual(method.post.call_args_list, [
                call(win32con.WM_MOUSEMOVE, 0, 42),
                call(win32con.WM_LBUTTONDOWN, win32con.MK_LBUTTON, 42),
                call(win32con.WM_LBUTTONUP, 0, 42),
            ])
            sync.return_value.start.assert_called_once()
            sync.return_value.set_cursor_pos.assert_not_called()
            blocker.return_value.start.assert_not_called()
            send.assert_not_called()
            read.assert_not_called()

    def test_failed_move_does_not_click(self, _enabled):
        method = NTEInteraction(Mock(), SimpleNamespace(visible_monitors=[]))
        self.addCleanup(method.on_destroy)
        method.post = Mock(return_value=False)
        method.update_mouse_pos = Mock(return_value=10)
        self.assertFalse(method.click(10, 0))
        method.post.assert_called_once_with(win32con.WM_MOUSEMOVE, 0, 10)

    def test_left_alt_aligns_before_press(self, _enabled):
        with patch("src.interaction.NTEInteraction.CursorSync"):
            method = NTEInteraction(Mock(), SimpleNamespace(visible_monitors=[]))
        method._hidden = Mock(hwnd=123, activated=True)
        method._resolve_vk = Mock(return_value=win32con.VK_LMENU)
        method.post = method._hidden.post
        method.send_key_down("lalt")
        self.assertEqual(method._hidden.mock_calls[0], call.align())
        self.assertEqual(method.post.call_args.args[:2], (win32con.WM_KEYDOWN, win32con.VK_LMENU))


class SettingsTest(unittest.TestCase):
    def test_independent_opt_in(self):
        from ok import og

        from src.config import background_config_option
        from src.interaction import background

        options = background_config_option.default_config.copy()
        self.assertEqual(options, {background.INPUT: False, background.HIDE: False})
        config = Mock()
        config.get_config.return_value = options
        with patch.object(og, "global_config", config, create=True), patch.object(
            background, "BACKGROUND_INPUT", False
        ):
            for mouse in (True, False):
                for hide in (True, False):
                    options.update({background.INPUT: mouse, background.HIDE: hide})
                    self.assertEqual(background.background_input(), mouse)
                    self.assertEqual(background.enabled(background.HIDE), hide)

class ReleaseAndConcurrencyTest(unittest.TestCase):
    def test_release_includes_recovery_module(self):
        from pathlib import Path

        root = Path(__file__).resolve().parents[1]
        entries = (root / "deploy.txt").read_text(encoding="utf-8").splitlines()
        self.assertIn("pseudo_minimize.py", entries)
        self.assertTrue((root / "pseudo_minimize.py").is_file())

    def setUp(self):
        self.enterContext(patch("src.interaction.NTEInteraction.CursorSync"))
        self.method = NTEInteraction(Mock(), SimpleNamespace(visible_monitors=[]))
        self.addCleanup(self.method.on_destroy)

    def hold_operation(self):
        from threading import Event, Thread

        started, release = Event(), Event()

        def wait():
            started.set()
            release.wait(5)

        worker = Thread(target=self.method.operate, args=(wait,), kwargs={"restore_cursor": False})
        worker.start()
        self.addCleanup(worker.join, 6)
        self.addCleanup(release.set)
        self.assertTrue(started.wait(2))

    @patch("src.interaction.NTEInteraction.background_input", return_value=False)
    def test_cursor_samples_during_operation(self, _background):
        from src.interaction.cursor_sync import CursorSync

        sync = CursorSync(self.method._update_window)
        sync._has_game_window = lambda: True
        sync._is_game_foreground = lambda: False
        sync._is_enabled = lambda: True
        sync._get_geometry = lambda: ((100, 100), (10, 10))
        # Establish the previous sample before the long operation starts.
        sync._refresh_geometry_if_needed()
        sync._sync_cursor_position((20, 20))
        self.hold_operation()
        sync._wait = sync._stop_event.set
        with (
            patch("src.interaction.cursor_sync.GetCursorPos", return_value=(100, 100)),
            patch("src.interaction.cursor_sync.SetCursorPos") as restore,
        ):
            sync._worker()
        restore.assert_called_once_with((20, 20))

    @patch("src.interaction.NTEInteraction.background_input", return_value=True)
    def test_window_restores_while_operation_is_paused(self, _background):
        from ok import og

        task = object()
        executor = SimpleNamespace(
            current_task=task, paused=True, onetime_tasks=[task], interaction=self.method,
        )
        hidden = self.method._hidden
        hidden.hwnd = 123
        self.hold_operation()
        try:
            with patch.object(og, "executor", executor, create=True), patch.object(
                hidden, "close"
            ) as close:
                self.assertTrue(self.method._update_window())
                close.assert_called_once()
        finally:
            hidden.hwnd = None

    def test_busy_window_lock_only_suppresses_samples_in_background_mode(self):
        from threading import Event, Thread

        entered, release = Event(), Event()

        def hold_window():
            with self.method._window_lock:
                entered.set()
                release.wait(5)

        worker = Thread(target=hold_window)
        worker.start()
        self.addCleanup(worker.join, 6)
        self.addCleanup(release.set)
        self.assertTrue(entered.wait(2))
        with (
            patch.object(self.method._hidden, "sync") as sync,
            patch("src.interaction.NTEInteraction.background_input") as background,
        ):
            for state in (False, True):
                background.return_value = state
                self.assertEqual(self.method._update_window(), state)
            sync.assert_not_called()


class ClickShutdownTest(unittest.TestCase):
    def test_exit_releases_long_press_before_restoring_window(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event

        from ok.util.handler import ExitEvent

        for background in (False, True):
            with (
                self.subTest(background=background),
                patch("src.interaction.NTEInteraction.background_input", return_value=background),
                patch("src.interaction.NTEInteraction.CursorSync"),
            ):
                window = SimpleNamespace(
                    visible_monitors=[], app_exit_event=ExitEvent(), is_foreground=lambda: True,
                )
                method = NTEInteraction(Mock(), window)
                self.addCleanup(method.on_destroy)
                method.capture.get_abs_cords.return_value = (30, 40)
                method.update_mouse_pos = Mock(return_value=42)
                method._hidden = Mock(hwnd=123 if background else None, activated=True)
                pressed = Event()
                order = []

                def send(message, *_args):
                    order.append(message)
                    if message == win32con.WM_LBUTTONDOWN:
                        pressed.set()
                    return True

                method.post = send
                method._hidden.close.side_effect = lambda: order.append("restore")
                with ThreadPoolExecutor(max_workers=2) as pool:
                    click = pool.submit(method.click, 30, 40, down_time=10)
                    self.assertTrue(pressed.wait(1))
                    pool.submit(window.app_exit_event.set).result(timeout=1)
                    click.result(timeout=1)
                self.assertEqual(order[-3:], [
                    win32con.WM_LBUTTONDOWN, win32con.WM_LBUTTONUP, "restore",
                ])

    def test_nonmoving_click_sends_matching_button_pair(self):
        with patch("src.interaction.NTEInteraction.CursorSync"):
            method = NTEInteraction(Mock(), SimpleNamespace(visible_monitors=[]))
        self.addCleanup(method.on_destroy)
        method.try_activate = Mock()
        method.update_mouse_pos = Mock(return_value=42)
        for key, down, mask, up in (
            ("left", win32con.WM_LBUTTONDOWN, win32con.MK_LBUTTON, win32con.WM_LBUTTONUP),
            ("middle", win32con.WM_MBUTTONDOWN, win32con.MK_MBUTTON, win32con.WM_MBUTTONUP),
            ("right", win32con.WM_RBUTTONDOWN, win32con.MK_RBUTTON, win32con.WM_RBUTTONUP),
        ):
            with self.subTest(key=key):
                method.post = Mock(return_value=True)
                method.click(10, 10, move=False, key=key, down_time=0)
                self.assertEqual(method.post.call_args_list, [call(down, mask, 42), call(up, 0, 42)])
        method._cursor_sync.set_cursor_pos.assert_not_called()
