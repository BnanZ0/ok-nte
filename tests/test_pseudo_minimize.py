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
