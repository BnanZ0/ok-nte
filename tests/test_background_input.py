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
