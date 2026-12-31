import ctypes
import os
import unittest
from types import SimpleNamespace
from unittest.mock import call, patch


@unittest.skipUnless(os.name == "nt", "Windows keyboard layouts")
class TestKeyboardLayout(unittest.TestCase):
    def setUp(self):
        from src.interaction.NTEInteraction import NTEInteraction

        user32 = ctypes.windll.user32
        for name in ("LoadKeyboardLayoutW", "ActivateKeyboardLayout"):
            api = self.enterContext(patch.object(user32, name))
            self.addCleanup(api.assert_not_called)

        module = "src.interaction.NTEInteraction"
        self.enterContext(patch(f"{module}.CursorSync"))
        runtime = self.enterContext(patch(f"{module}.og"))
        self.config = {"Use QWERTY Physical Keys": False}
        runtime.global_config.get_config.return_value = self.config
        self.post = self.enterContext(patch(f"{module}.win32gui.PostMessage"))
        window = SimpleNamespace(hwnd=123, top_hwnd=0, visible_monitors=[])
        self.interaction = NTEInteraction(None, window)
        self.enterContext(patch.object(self.interaction, "try_activate"))

    def assert_key_pair(self, vk, scan):
        import win32con

        down = (scan << 16) | 1
        self.assertEqual(
            self.post.call_args_list,
            [
                call(123, win32con.WM_KEYDOWN, vk, down),
                call(123, win32con.WM_KEYUP, vk, down | 0xC0000000),
            ],
        )
        self.post.reset_mock()

    def test_toggle_azerty_without_loading_a_layout(self):
        # French AZERTY places A at Q and Q at A. The top row still uses VK_1.
        mapping = {0x10: ord("A"), 0x1E: ord("Q"), 0x02: ord("1")}
        reverse = {vk: scan for scan, vk in mapping.items()}
        with (
            patch(
                "win32api.MapVirtualKey",
                side_effect=lambda code, mode: {3: mapping, 0: reverse}[mode][code],
            ),
            patch("win32api.VkKeyScan", return_value=ord("Q")),
        ):
            self.interaction.send_key("q", down_time=0)
            self.assert_key_pair(ord("Q"), 0x1E)

            self.config["Use QWERTY Physical Keys"] = True
            self.interaction.send_key("Q", down_time=0)
            self.assert_key_pair(ord("A"), 0x10)
            for key, vk, scan in (("q", ord("A"), 0x10), ("1", ord("1"), 0x02)):
                self.interaction.send_key_down(key)
                self.interaction.send_key_up(key)
                self.assert_key_pair(vk, scan)

    def test_mouse_side_buttons_bypass_keyboard_mapping(self):
        self.config["Use QWERTY Physical Keys"] = True
        self.interaction.mouse_pos = (31, 47)
        position = (47 << 16) | 31
        for key, alias, button, mask in (
            ("XBUTTON1", "mouse4", 1, 0x20),
            ("XBUTTON2", "mouse5", 2, 0x40),
        ):
            with self.subTest(key=key):
                pair = [
                    call(123, 0x020B, (button << 16) | mask, position),
                    call(123, 0x020C, button << 16, position),
                ]
                self.interaction.send_key(key, down_time=0)
                self.assertTrue(self.interaction.send_key_down(alias, activate=False))
                self.assertTrue(self.interaction.send_key_up(alias))
                self.assertEqual(self.post.call_args_list, pair * 2)
                self.post.reset_mock()

    def test_mouse_side_button_reports_post_failure(self):
        self.post.side_effect = OSError("Simulated PostMessage failure")
        with patch("src.interaction.NTEInteraction.logger.error"):
            self.assertIs(self.interaction.send_key_down("mouse4"), False)
            self.assertIs(self.interaction.send_key_up("mouse4"), False)

    def test_failed_activation_does_not_affect_next_key(self):
        with patch.object(self.interaction, "try_activate", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                self.interaction.send_key("F1", down_time=0)
        with patch("win32api.MapVirtualKey", return_value=0x3C):
            self.interaction.send_key_down("F2")
            self.interaction.send_key_up("F2")
            self.assert_key_pair(0x71, 0x3C)

    def test_unmapped_and_special_keys_use_normal_resolution(self):
        self.config["Use QWERTY Physical Keys"] = True
        with (
            patch(
                "win32api.MapVirtualKey",
                side_effect=lambda code, mode: {
                    (0x2C, 3): 0,
                    (ord("Z"), 0): 0x15,
                    (0x70, 0): 0x3B,
                }[code, mode],
            ),
            patch("win32api.VkKeyScan", return_value=ord("Z")),
        ):
            self.interaction.send_key("z", down_time=0)
            self.assert_key_pair(ord("Z"), 0x15)
            self.interaction.send_key("F1", down_time=0)
            self.assert_key_pair(0x70, 0x3B)

    def test_exit_releases_long_key_before_window_restore(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event

        import win32con

        pressed = Event()
        order = []

        def record(_hwnd, message, vk, _lparam):
            order.append((message, vk))
            if message == win32con.WM_KEYDOWN:
                pressed.set()

        self.post.side_effect = record
        with (
            patch.object(self.interaction._hidden, "close", side_effect=lambda: order.append("restore")),
            ThreadPoolExecutor(max_workers=2) as pool,
        ):
            hold = pool.submit(self.interaction.send_key, "w", down_time=12.86)
            self.assertTrue(pressed.wait(2))
            self.assertTrue(self.interaction._window_lock.acquire(timeout=1))
            self.interaction._window_lock.release()
            pool.submit(self.interaction.stop).result(timeout=1)
            hold.result(timeout=1)
        self.assertEqual(order, [
            (win32con.WM_KEYDOWN, ord("W")),
            (win32con.WM_KEYUP, ord("W")),
            "restore",
        ])
        self.assertIsNone(self.interaction._send_key_vk)

    def test_wait_error_still_releases_original_key(self):
        with (
            patch.object(self.interaction, "_resolve_vk", side_effect=[ord("W"), ord("Z")]) as resolve,
            patch.object(self.interaction._stopping, "wait", side_effect=RuntimeError("interrupted")),
            patch("win32api.MapVirtualKey", return_value=0x11),
        ):
            with self.assertRaisesRegex(RuntimeError, "interrupted"):
                self.interaction.send_key("w", down_time=0.01)
            resolve.assert_called_once_with("w")
            self.assert_key_pair(ord("W"), 0x11)
        self.assertIsNone(self.interaction._send_key_vk)

    def test_rejected_press_does_not_wait_or_release(self):
        with (
            patch.object(self.interaction._stopping, "wait") as wait,
            patch.object(self.interaction, "send_key_down", return_value=False),
            patch.object(self.interaction, "send_key_up") as release,
        ):
            self.assertIs(self.interaction.send_key("F1", down_time=0.01), False)
            wait.assert_not_called()
            release.assert_not_called()
        self.assertIsNone(self.interaction._send_key_vk)

    def test_requested_duration_and_stopped_input(self):
        with patch.object(self.interaction._stopping, "wait", return_value=False) as wait:
            self.interaction.send_key("F1", down_time=0.125)
            wait.assert_called_once_with(0.125)
            self.assertEqual(self.post.call_count, 2)
            self.interaction.stop()
            self.assertIs(self.interaction.send_key("F1"), False)
            self.assertEqual(self.post.call_count, 2)
