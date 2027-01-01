"""Optional window handling for one-time tasks using Windows Graphics Capture."""
import time

import win32api
import win32con as wc
import win32gui as gui
from ok import og
from ok.util.logger import Logger

import pseudo_minimize as pm
from src import BACKGROUND_INPUT
from src.utils import clock

GROUP = "后台运行 (实验性)"
INPUT = "后台输入 (不占用鼠标)"
HIDE = "伪最小化"
logger = Logger.get_logger(__name__)


def enabled(key):
    config = getattr(og, "global_config", None)
    if config is None:
        return False
    try:
        return bool(config.get_config(GROUP).get(key, False))
    except RuntimeError:
        return False


def background_input():
    return BACKGROUND_INPUT or enabled(INPUT)


class HiddenWindow:
    """Called under the window lock. Only move a window we hid ourselves."""

    def __init__(self, window):
        self.window = window
        self.hwnd = None
        self._pending_restore = None
        self.origin = None
        self.bounds = None
        self.failed = None
        self.activated = False

    def retry_restore(self):
        if self._pending_restore is not None:
            # pm.restore retains the saved coordinates on failure. Never treat
            # that marker as proof that the window is still transparent.
            pm.restore(self._pending_restore)
            self._pending_restore = None

    def sync(self):
        self.retry_restore()
        executor = getattr(og, "executor", None)
        task = getattr(executor, "current_task", None)
        hwnd = getattr(self.window, "hwnd", None)
        wanted = (
            executor is not None and getattr(executor, "interaction", None) is not None
            and getattr(executor.interaction, "_hidden", None) is self
            and task is not None and not executor.paused
            and task in executor.onetime_tasks and enabled(HIDE)
            and hwnd and getattr(self.window, "top_hwnd", None) in (None, 0, hwnd)
        )
        if self.hwnd and (
            not wanted or hwnd != self.hwnd or not pm.user.GetPropW(self.hwnd, pm.MARK)
            or gui.GetForegroundWindow() == self.hwnd or gui.IsIconic(self.hwnd)
        ):
            self.close()
            self.failed = task
        if not wanted:
            self.failed = None
            return
        if self.hwnd or self.failed is task:
            return
        if gui.GetForegroundWindow() == hwnd or gui.IsIconic(hwnd):
            return
        try:
            from ok.device.capture_methods.windows_graphics import WindowsGraphicsCaptureMethod

            if not isinstance(executor.method, WindowsGraphicsCaptureMethod):
                raise RuntimeError("伪最小化需要 WGC 截图")
            if hwnd not in pm.game_windows(False) or pm.user.IsZoomed(hwnd):
                raise RuntimeError("请使用窗口化的异环游戏窗口")
            self.origin = gui.GetWindowRect(hwnd)[:2]
            self.bounds = self.window.monitors_bounds
            pm.hide(hwnd)
            self.hwnd = hwnd
            self.activated = False
        except Exception as exc:
            self.failed = task
            logger.warning(f"伪最小化未启用: {exc}")

    def close(self):
        if self.hwnd is not None:
            self._pending_restore = self.hwnd
            self.hwnd = None
            self.activated = False
            self.window.monitors_bounds = self.bounds
        self.retry_restore()

    def _place(self, x, y):
        gui.SetWindowPos(
            self.hwnd, 0, x, y, 0, 0,
            wc.SWP_NOACTIVATE | wc.SWP_NOSIZE | wc.SWP_NOZORDER | wc.SWP_NOOWNERZORDER,
        )

    def align(self, point=None):
        self.retry_restore()
        hwnd = self.hwnd
        if not hwnd:
            return
        _, _, width, height = gui.GetClientRect(hwnd)
        x, y = point if point is not None else (width // 2, height // 2)
        deadline = clock.timer(timeout=2)
        while not deadline.expired():
            if (
                self.window.hwnd != hwnd or not pm.user.GetPropW(hwnd, pm.MARK)
                or gui.GetForegroundWindow() == hwnd or gui.IsIconic(hwnd)
            ):
                raise RuntimeError("游戏窗口状态发生变化, 已取消操作")
            left, top = gui.GetWindowRect(hwnd)[:2]
            px, py = win32api.GetCursorPos()
            ax, ay = gui.ClientToScreen(hwnd, (x, y))
            # WGC still captures the complete client when part of it is off-screen.
            # Limit the extra allowed bounds to this capture instance and destination.
            rect = (px - x, py - y, px - x + width, py - y + height)
            previous = self.window.monitors_bounds[len(self.bounds):]
            self.window.monitors_bounds = [*self.bounds, *previous[-1:], rect]
            self._place(left + px - ax, top + py - ay)
            time.sleep(0.06)
            cx, cy = gui.ScreenToClient(hwnd, win32api.GetCursorPos())
            if max(abs(cx - x), abs(cy - y)) < 4:
                return
        raise RuntimeError("等待鼠标稳定超时, 已取消操作")

    def finish_click(self):
        if self.hwnd and pm.user.GetPropW(self.hwnd, pm.MARK):
            time.sleep(0.28)
            self._place(*self.origin)
