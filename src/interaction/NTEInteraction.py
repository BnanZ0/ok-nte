import ctypes
import threading
import time
from typing import Any

import win32api
import win32con
import win32gui
from ok import og
from ok.device.interaction_methods import BaseInteraction, keys
from ok.device.intercation import (
    INPUT,
    MOUSEINPUT,
    PostMessageInteraction,
    SendInput,
)
from ok.util.logger import Logger
from win32api import GetCursorPos

from src.interaction.background import HiddenWindow, background_input
from src.interaction.cursor_sync import CursorSync
from src.interaction.keyboard_layout import qwerty_physical_vk
from src.interaction.mouse_blocker import MouseInputBlocker

logger = Logger.get_logger(__name__)

_BUTTON_MESSAGES = {
    "left": (win32con.WM_LBUTTONDOWN, win32con.MK_LBUTTON, win32con.WM_LBUTTONUP),
    "middle": (win32con.WM_MBUTTONDOWN, win32con.MK_MBUTTON, win32con.WM_MBUTTONUP),
    "right": (win32con.WM_RBUTTONDOWN, win32con.MK_RBUTTON, win32con.WM_RBUTTONUP),
}


class NTEInteraction(PostMessageInteraction):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.cursor_position = None
        self._operating = False
        self._input_lock = threading.RLock()
        # operate() may wait indefinitely while paused. Only hold this second
        # lock for individual inputs and window changes, never across callbacks.
        self._window_lock = threading.RLock()
        # Shutdown must wait for key-up, but not for an entire operate() callback.
        # A held key must also leave the window lock available during pause.
        self._key_hold_lock = threading.RLock()
        self._mouse_blocker = MouseInputBlocker()
        self._mouse_block_depth = 0
        self._send_key_vk = None
        self._hidden = HiddenWindow(self.hwnd_window)
        self._stopping = threading.Event()
        self._cursor_sync = CursorSync(self._update_window)
        self._cursor_sync.start()
        # The app signals exit before requesting executor destruction. A task
        # blocked in a network call may outlive the Qt event loop.
        self._exit_event = getattr(self.hwnd_window, "app_exit_event", None)
        if self._exit_event is not None:
            self._exit_event.bind_stop(self)

    def on_run(self):
        super().on_run()
        self._update_window()

    def _update_window(self):
        if self._window_lock.acquire(blocking=False):
            try:
                if not self._stopping.is_set():
                    self._hidden.sync()
            except Exception as exc:
                logger.error(f"Background window update failed: {exc}")
            finally:
                self._window_lock.release()
        # Lock contention must not discard ordinary cursor-sync samples.
        return self._stopping.is_set() or background_input()

    def stop(self):
        # Never wait for operate() to finish. Closing is idempotent and can
        # retry a partial restore when the executor later calls on_destroy().
        # Signal before taking the lock so an in-flight hold can send button-up.
        self._stopping.set()
        self._cursor_sync.stop()
        with self._key_hold_lock, self._window_lock:
            self._hidden.close()

    def on_destroy(self):
        try:
            self.stop()
            if self._exit_event is not None:
                self._exit_event.unbind_stop(self)
        finally:
            try:
                self._mouse_blocker.close()
            finally:
                super().on_destroy()

    def send_key(self, key, down_time=0.01):
        with self._input_lock, self._key_hold_lock:
            if self._stopping.is_set():
                return False
            # Keep the base log without PostMessageInteraction's uninterruptible sleep.
            BaseInteraction.send_key(self, key, down_time)
            self._send_key_vk = None if keys.is_mouse_button(key) else self._resolve_vk(key)
            try:
                if not self.send_key_down(key):
                    return False
                try:
                    self._stopping.wait(down_time)
                finally:
                    released = self.send_key_up(key)
                return released
            finally:
                self._send_key_vk = None

    def send_key_down(self, key, activate=True) -> Any:
        with self._input_lock, self._window_lock:
            if activate:
                self.try_activate()
            if button := keys.get_mouse_button(key):
                mask = keys.MK_XBUTTON1 if button == keys.XBUTTON1 else keys.MK_XBUTTON2
                return self.post(
                    keys.WM_XBUTTONDOWN, win32api.MAKELONG(mask, button), self._mouse_lparam()
                )
            vk_code = self._send_key_vk or self._resolve_vk(key)
            if background_input() and self._hidden.hwnd:
                if vk_code in (win32con.VK_ESCAPE, win32con.VK_LMENU, win32con.VK_MENU) or (
                    win32con.VK_F1 <= vk_code <= win32con.VK_F12
                ):
                    self._hidden.align()
                self._activate_hidden()
            lparam = self.make_lparam(vk_code, is_up=False)
            return self.post(win32con.WM_KEYDOWN, vk_code, lparam)

    def send_key_up(self, key) -> Any:
        with self._input_lock, self._window_lock:
            if button := keys.get_mouse_button(key):
                return self.post(
                    keys.WM_XBUTTONUP, win32api.MAKELONG(0, button), self._mouse_lparam()
                )
            vk_code = self._send_key_vk or self._resolve_vk(key)
            lparam = self.make_lparam(vk_code, is_up=True)
            return self.post(win32con.WM_KEYUP, vk_code, lparam)

    def _mouse_lparam(self):
        x, y = self.mouse_pos
        return win32api.MAKELONG(int(x), int(y))

    def post(self, message, wParam=0, lParam=0, hwnd=None) -> Any:
        # Let pending releases through so a failed restore cannot leave a key held.
        if message not in (
            win32con.WM_KEYUP, win32con.WM_LBUTTONUP, win32con.WM_RBUTTONUP,
            win32con.WM_MBUTTONUP, keys.WM_XBUTTONUP,
        ):
            with self._window_lock:
                if self._stopping.is_set():
                    return False
                self._hidden.retry_restore()
        try:
            if hwnd is None:
                hwnd = self.hwnd
            win32gui.PostMessage(hwnd, message, wParam, lParam)
        except Exception as exc:
            logger.error(f"PostMessage failed for message {message:#x}: {exc}")
            return False
        return True

    def scroll(self, x, y, scroll_amount):
        with self._input_lock, self._window_lock:
            if self._stopping.is_set():
                return False
            # WM_MOUSEWHEEL uses screen coordinates computed by the parent.
            self._hidden.retry_restore()
            return super().scroll(x=x, y=y, scroll_amount=scroll_amount)

    def _target_hwnd_at(self, abs_x, abs_y, fallback_hwnd):
        for hwnd_info in getattr(self.hwnd_window, "hwnds", []):
            candidate = hwnd_info[0]
            if not win32gui.IsWindow(candidate):
                continue
            try:
                left = hwnd_info[4]
                top = hwnd_info[5]
                right = left + hwnd_info[2]
                bottom = top + hwnd_info[3]
                if left <= abs_x < right and top <= abs_y < bottom:
                    return candidate
            except Exception:
                continue
        return fallback_hwnd

    def _resolve_vk(self, key):
        config = og.global_config.get_config("Game Hotkey Config")
        if config.get("Use QWERTY Physical Keys", False):
            if vk := qwerty_physical_vk(key):
                return vk
        return self.get_key_by_str(key)

    def _press_button(self, key, click_pos, down_time):
        # Called under _window_lock. Never restore the window between down and up.
        down, mask, up = _BUTTON_MESSAGES.get(key, _BUTTON_MESSAGES["right"])
        if not self.post(down, mask, click_pos):
            return False
        try:
            self._stopping.wait(down_time)
        finally:
            self.post(up, 0, click_pos)

    def _background_click(self, key, click_pos, down_time):
        if click_pos is None:
            return False
        self._activate_hidden()
        try:
            if self._stopping.is_set():
                return False
            self._hidden.align(self.mouse_pos)
            if not self.post(win32con.WM_MOUSEMOVE, 0, click_pos):
                return False
            if self._stopping.wait(0.035):
                return False
            if self._hidden.hwnd:
                self._hidden.align(self.mouse_pos)
                down_time = max(0.08, down_time)
            return self._press_button(key, click_pos, down_time)
        finally:
            if not self._stopping.is_set():
                self._hidden.finish_click()

    def click(self, x=-1, y=-1, move_back=False, name=None, down_time=0.01, move=True, key="left"):
        with self._input_lock, self._window_lock:
            if self._stopping.is_set():
                return False
            self._hidden.retry_restore()
            self.try_activate()
            if x < 0:
                x, y = round(self.capture.width * 0.5), round(self.capture.height * 0.5)

            if move and background_input():
                click_pos = self.update_mouse_pos(x, y, activate=False)
                return self._background_click(key, click_pos, down_time)

            should_restore = move and move_back and not self._operating
            if should_restore:
                self.cursor_position = GetCursorPos()
            try:
                if move:
                    abs_x, abs_y = self.capture.get_abs_cords(x, y)
                    self._cursor_sync.set_cursor_pos((abs_x, abs_y))
                    if self._stopping.wait(0.035):
                        return False
                click_pos = self.update_mouse_pos(x, y, activate=False)
                return self._press_button(key, click_pos, down_time)
            finally:
                if should_restore:
                    self._restore_cursor()

    def operate(self, fun, block=False, restore_cursor=True):
        with self._input_lock:
            result = None
            reset_scene_executor = None
            is_outer_operate = not self._operating
            cursor_saved = False
            input_blocked = False
            try:
                if block and not background_input():
                    self.block_input()
                    input_blocked = True
                if is_outer_operate:
                    self.cursor_position = None if background_input() else GetCursorPos()
                    self._operating = True
                    cursor_saved = True
                reset_scene_executor = self._enter_reset_scene_without_check()
                result = fun()
            except Exception as e:
                logger.error("operate exception", e)
                raise
            finally:
                try:
                    try:
                        self._exit_reset_scene_without_check(reset_scene_executor)
                    finally:
                        if cursor_saved:
                            self._operating = False
                            if (
                                restore_cursor and self.cursor_position is not None
                                and not background_input()
                            ):
                                self._restore_cursor()
                finally:
                    if input_blocked:
                        self.unblock_input()
            return result

    def _enter_reset_scene_without_check(self):
        device_manager = getattr(self.hwnd_window, "device_manager", None)
        executor = getattr(device_manager, "executor", None)
        if executor is None:
            return None

        if not hasattr(executor, "_nte_operate_reset_scene_depth"):
            executor._nte_operate_reset_scene_depth = 0

        if not hasattr(executor, "_nte_original_reset_scene"):
            executor._nte_original_reset_scene = executor.reset_scene

            def reset_scene(check_enabled=True):
                if executor._nte_operate_reset_scene_depth > 0:
                    check_enabled = False
                return executor._nte_original_reset_scene(check_enabled=check_enabled)

            executor.reset_scene = reset_scene

        executor._nte_operate_reset_scene_depth += 1
        return executor

    def _exit_reset_scene_without_check(self, executor):
        if executor is None:
            return
        executor._nte_operate_reset_scene_depth = max(
            0, executor._nte_operate_reset_scene_depth - 1
        )

    def _restore_cursor(self):
        time.sleep(0.035)
        try:
            self._cursor_sync.set_cursor_pos(self.cursor_position)
        except Exception as e:
            logger.error("restore cursor exception", e)

    def block_input(self):
        """Block physical mouse input only; keyboard input remains available."""
        with self._input_lock:
            if background_input():
                return
            if self._mouse_block_depth == 0:
                self._mouse_blocker.start()
            self._mouse_block_depth += 1

    def unblock_input(self):
        with self._input_lock:
            if self._mouse_block_depth == 0:
                return
            self._mouse_block_depth -= 1
            if self._mouse_block_depth == 0:
                self._mouse_blocker.stop()

    def move_mouse_relative(self, dx, dy):
        """
        Moves the mouse cursor relative to its current position using user32.SendInput.

        Args:
            dx: The number of pixels to move the mouse horizontally.
                (positive for right, negative for left).
            dy: The number of pixels to move the mouse vertically.
                (positive for down, negative for up).
        """

        if background_input():
            logger.warning("Relative mouse movement unavailable in background input mode")
            return False
        self._cursor_sync.mark_internal_move()
        mi = MOUSEINPUT(dx, dy, 0, 1, 0, None)
        i = INPUT(0, mi)  # type=0 indicates a mouse event
        return SendInput(1, ctypes.pointer(i), ctypes.sizeof(INPUT))

    def _activate_hidden(self):
        if self._hidden.hwnd and not self._hidden.activated:
            self._hidden.align()
            if not self.post(win32con.WM_ACTIVATE, win32con.WA_ACTIVE, 0):
                raise RuntimeError("后台窗口激活消息发送失败")
            self._hidden.activated = True
            time.sleep(0.15)

    def activate(self, hwnd=None):
        if not background_input():
            return super().activate(hwnd=hwnd)

    def try_activate(self, force=False):
        if background_input():
            return
        if force or not self.hwnd_window.is_foreground():
            super().try_activate(force=force)
