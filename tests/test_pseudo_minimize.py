import unittest
from unittest.mock import patch

import win32con as wc
import win32gui as gui

import pseudo_minimize as pm


class WindowTest(unittest.TestCase):
    def setUp(self):
        self.hwnd = gui.CreateWindowEx(
            wc.WS_EX_TOOLWINDOW, "STATIC", "test", wc.WS_POPUP,
            -3000, -3000, 160, 90, 0, 0, 0, None,
        )
        self.addCleanup(gui.DestroyWindow, self.hwnd)
        gui.ShowWindow(self.hwnd, wc.SW_SHOWNOACTIVATE)
        self.original = self.style()

    def style(self):
        return gui.GetWindowLong(self.hwnd, wc.GWL_EXSTYLE)

    def test_round_trip(self):
        pm.hide(self.hwnd)
        self.assertTrue(gui.IsWindowVisible(self.hwnd))
        self.assertFalse(gui.IsIconic(self.hwnd))
        self.assertEqual(gui.GetLayeredWindowAttributes(self.hwnd)[1], 0)
        self.assertEqual(self.style() & pm.FLAGS, pm.FLAGS)
        with self.assertRaises(RuntimeError):
            pm.hide(self.hwnd)
        pm.restore(self.hwnd)
        pm.restore(self.hwnd)
        self.assertEqual(self.style(), self.original)
        self.assertFalse(pm.user.GetPropW(self.hwnd, pm.MARK))

    def test_rollback(self):
        with patch.object(gui, "SetLayeredWindowAttributes", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                pm.hide(self.hwnd)
        self.assertEqual(self.style(), self.original)
        self.assertFalse(pm.user.GetPropW(self.hwnd, pm.MARK))

    def test_preserve_layered(self):
        gui.SetWindowLong(self.hwnd, wc.GWL_EXSTYLE, self.original | wc.WS_EX_LAYERED)
        with self.assertRaises(RuntimeError):
            pm.hide(self.hwnd)
        self.assertEqual(self.style(), self.original | wc.WS_EX_LAYERED)

    def test_hidden_session_tracks_task_and_restores_on_pause(self):
        from types import SimpleNamespace
        from unittest.mock import Mock

        from ok import og
        from ok.device.capture_methods.windows_graphics import WindowsGraphicsCaptureMethod

        from src.interaction.background import HiddenWindow

        bounds = [(0, 0, 1920, 1080)]
        window = SimpleNamespace(hwnd=self.hwnd, monitors_bounds=bounds)
        session = HiddenWindow(window)
        self.addCleanup(session.close)
        task = object()
        executor = SimpleNamespace(
            interaction=SimpleNamespace(_hidden=session), current_task=task,
            paused=False, onetime_tasks=[task], method=Mock(spec=WindowsGraphicsCaptureMethod),
        )
        with (
            patch.object(og, "executor", executor, create=True),
            patch("src.interaction.background.enabled", return_value=True) as enabled,
            patch.object(pm, "game_windows", return_value=[self.hwnd]),
        ):
            for reason in ("pause", "toggle", "finished"):
                session.sync()
                self.assertEqual(session.hwnd, self.hwnd)
                session.sync()
                self.assertEqual(gui.GetLayeredWindowAttributes(self.hwnd)[1], 0)
                if reason == "pause":
                    origin = gui.GetWindowRect(self.hwnd)
                    with patch("win32api.GetCursorPos", return_value=(-2850, -2940)):
                        session.align((25, 30))
                    self.assertEqual(gui.ClientToScreen(self.hwnd, (25, 30)), (-2850, -2940))
                executor.paused = reason == "pause"
                enabled.return_value = reason != "toggle"
                if reason == "finished":
                    executor.current_task = None
                session.sync()
                self.assertIsNone(session.hwnd)
                self.assertEqual(self.style(), self.original)
                self.assertIs(window.monitors_bounds, bounds)
                self.assertEqual(gui.GetWindowRect(self.hwnd), origin)
                executor.paused = False
                enabled.return_value = True

    def test_restore_after_losing_session_restores_negative_and_zero_coordinates(self):
        from importlib import reload

        gui.SetWindowPos(self.hwnd, 0, -3000, 0, 0, 0, wc.SWP_NOSIZE | wc.SWP_NOACTIVATE)
        origin = gui.GetWindowRect(self.hwnd)
        pm.hide(self.hwnd)
        gui.SetWindowPos(self.hwnd, 0, -3100, -3000, 0, 0, wc.SWP_NOSIZE | wc.SWP_NOACTIVATE)
        # The recovery process cannot rely on the original HiddenWindow instance.
        reload(pm).restore(self.hwnd)
        self.assertEqual(gui.GetWindowRect(self.hwnd), origin)
        self.assertEqual(self.style(), self.original)
        pm.restore(self.hwnd)

    def test_legacy_style_only_marker(self):
        self.assertTrue(pm.user.SetPropW(self.hwnd, pm.MARK, pm.FLAGS))
        gui.SetWindowLong(self.hwnd, wc.GWL_EXSTYLE, self.original | pm.FLAGS)
        origin = gui.GetWindowRect(self.hwnd)
        pm.restore(self.hwnd)
        self.assertEqual(gui.GetWindowRect(self.hwnd), origin)
        self.assertEqual(self.style(), self.original)

    def test_position_failure_restores_visibility_and_allows_retry(self):
        origin = gui.GetWindowRect(self.hwnd)
        pm.hide(self.hwnd)
        gui.SetWindowPos(self.hwnd, 0, -3100, -2900, 0, 0, wc.SWP_NOSIZE | wc.SWP_NOACTIVATE)
        with patch.object(gui, "SetWindowPos", side_effect=RuntimeError("position rejected")):
            with self.assertRaisesRegex(RuntimeError, "position rejected"):
                pm.restore(self.hwnd)
        self.assertEqual(self.style(), self.original)
        self.assertTrue(pm.user.GetPropW(self.hwnd, pm.MARK))
        pm.restore(self.hwnd)
        self.assertEqual(gui.GetWindowRect(self.hwnd), origin)
        for key in (*pm.ORIGIN_KEYS, pm.MARK):
            self.assertFalse(pm.user.GetPropW(self.hwnd, key))

    def _start_hidden_task(self):
        from types import SimpleNamespace
        from unittest.mock import Mock

        from ok import og
        from ok.device.capture_methods.windows_graphics import WindowsGraphicsCaptureMethod
        from ok.util.handler import ExitEvent

        from src.interaction.NTEInteraction import NTEInteraction

        window = SimpleNamespace(
            hwnd=self.hwnd, top_hwnd=self.hwnd, monitors_bounds=[(0, 0, 1920, 1080)],
            visible_monitors=[], app_exit_event=ExitEvent(), device_manager=None,
        )
        with patch("src.interaction.NTEInteraction.CursorSync"):
            method = NTEInteraction(Mock(), window)
        self.addCleanup(method.on_destroy)
        task = object()
        executor = SimpleNamespace(
            current_task=task, paused=False, onetime_tasks=[task], interaction=method,
            method=Mock(spec=WindowsGraphicsCaptureMethod),
        )
        self.enterContext(patch.object(og, "executor", executor, create=True))
        self.enterContext(patch("src.interaction.background.enabled", return_value=True))
        self.enterContext(patch.object(pm, "game_windows", return_value=[self.hwnd]))
        method.on_run()
        self.assertEqual(method._hidden.hwnd, self.hwnd)
        gui.SetWindowPos(self.hwnd, 0, -3200, -2900, 0, 0, wc.SWP_NOSIZE | wc.SWP_NOACTIVATE)
        return method, executor

    def test_exit_restores_window_while_executor_is_blocked(self):
        from threading import Event, Thread

        origin = gui.GetWindowRect(self.hwnd)
        method, _ = self._start_hidden_task()
        started, release = Event(), Event()

        def blocked_request():
            started.set()
            release.wait(5)

        worker = Thread(target=method.operate, args=(blocked_request,))
        worker.start()
        self.addCleanup(worker.join, 6)
        self.addCleanup(release.set)
        self.assertTrue(started.wait(2))
        method.hwnd_window.app_exit_event.set()
        self.assertTrue(worker.is_alive())
        self.assertEqual(self.style(), self.original)
        self.assertEqual(gui.GetWindowRect(self.hwnd), origin)
        method._update_window()
        self.assertFalse(pm.user.GetPropW(self.hwnd, pm.MARK))
        method.on_destroy()
        self.assertNotIn(method, method.hwnd_window.app_exit_event.to_stops)

    def test_resume_retries_before_hiding_and_preserves_original_position(self):
        origin = gui.GetWindowRect(self.hwnd)
        method, executor = self._start_hidden_task()
        session = method._hidden
        executor.paused = True
        with patch.object(gui, "SetWindowPos", side_effect=RuntimeError("position rejected")):
            with self.assertRaisesRegex(RuntimeError, "position rejected"):
                session.sync()
            self.assertEqual(self.style(), self.original)
            executor.paused = False
            with self.assertRaisesRegex(RuntimeError, "position rejected"):
                session.sync()
            self.assertIsNone(session.hwnd)
            for key in pm.ORIGIN_KEYS:
                self.assertTrue(pm.user.GetPropW(self.hwnd, key))
        session.sync()
        self.assertEqual(session.hwnd, self.hwnd)
        self.assertEqual(gui.GetWindowRect(self.hwnd), origin)
        self.assertEqual(gui.GetLayeredWindowAttributes(self.hwnd)[1], 0)
        session.close()
        self.assertEqual(gui.GetWindowRect(self.hwnd), origin)

    def test_partial_restore_never_aligns_a_visible_window(self):
        origin = gui.GetWindowRect(self.hwnd)
        method, _ = self._start_hidden_task()
        session = method._hidden
        with patch.object(gui, "SetWindowPos", side_effect=RuntimeError("position rejected")):
            with self.assertRaises(RuntimeError):
                session.close()
            with (
                patch.object(method, "_resolve_vk", return_value=wc.VK_F1),
                patch.object(gui, "PostMessage") as post,
                patch.object(session, "_place", side_effect=AssertionError("moved")) as move,
            ):
                with self.assertRaises(RuntimeError):
                    method.send_key_down("f1")
                post.assert_not_called()
                self.assertTrue(method.send_key_up("f1"))
                self.assertEqual(post.call_args.args[:3], (self.hwnd, wc.WM_KEYUP, wc.VK_F1))
                session.finish_click()
                move.assert_not_called()
        with patch.object(session, "_place") as move:
            session.align((1, 1))
            move.assert_not_called()
        self.assertEqual(gui.GetWindowRect(self.hwnd), origin)
        self.assertFalse(pm.user.GetPropW(self.hwnd, pm.MARK))

    def test_scroll_uses_screen_coordinates_after_recovery(self):
        import win32api

        expected = gui.ClientToScreen(self.hwnd, (60, 40))
        method, _ = self._start_hidden_task()
        method.hwnd_window.get_top_window_cords = lambda x, y: (x, y)
        with patch.object(gui, "SetWindowPos", side_effect=RuntimeError("position rejected")):
            with self.assertRaises(RuntimeError):
                method._hidden.close()
        self.assertNotEqual(gui.ClientToScreen(self.hwnd, (60, 40)), expected)
        with patch.object(gui, "PostMessage") as post:
            method.scroll(60, 40, 1)
        self.assertEqual(post.call_args.args[1], wc.WM_MOUSEWHEEL)
        self.assertEqual(post.call_args.args[3], win32api.MAKELONG(*expected))

    def test_closed_scroll_skips_coordinate_conversion(self):
        method, _ = self._start_hidden_task()
        method.stop()
        with patch.object(method, "update_mouse_pos") as convert:
            method.scroll(60, 40, 1)
            convert.assert_not_called()
