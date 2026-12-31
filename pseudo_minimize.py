"""Run python pseudo_minimize.py [--restore] beside the Windows game."""
import argparse
import ctypes
from contextlib import contextmanager
from ctypes import wintypes

import psutil
import win32con as wc
import win32gui as gui
import win32process

from src import GAME_EXE

MARK = "ok-nte.PseudoMinimize.v1"
ORIGIN_KEYS = (MARK + ".x", MARK + ".y")
# Map signed screen coordinates (including zero) to non-null property values.
COORD_OFFSET = 1 << 31
FLAGS = wc.WS_EX_LAYERED | wc.WS_EX_TRANSPARENT | wc.WS_EX_NOACTIVATE
user = ctypes.WinDLL("user32", use_last_error=True)
for func in (user.GetPropW, user.RemovePropW):
    func.argtypes = [wintypes.HWND, wintypes.LPCWSTR]
    func.restype = wintypes.HANDLE
user.IsZoomed.argtypes = [wintypes.HWND]
user.IsZoomed.restype = wintypes.BOOL
user.SetPropW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.HANDLE]
user.SetPropW.restype = wintypes.BOOL


@contextmanager
def _physical_pixels():
    # A standalone recovery process may have a different DPI awareness than Qt.
    set_context = getattr(user, "SetThreadDpiAwarenessContext", None)
    if set_context is None:
        yield
        return
    set_context.argtypes = [wintypes.HANDLE]
    set_context.restype = wintypes.HANDLE
    previous = set_context(-4)  # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
    try:
        yield
    finally:
        if previous:
            set_context(previous)


def _save_origin(hwnd):
    with _physical_pixels():
        origin = gui.GetWindowRect(hwnd)[:2]
    for key, coordinate in zip(ORIGIN_KEYS, origin):
        if not user.SetPropW(hwnd, key, coordinate + COORD_OFFSET):
            raise ctypes.WinError(ctypes.get_last_error())


def _restore_origin(hwnd):
    values = [user.GetPropW(hwnd, key) for key in ORIGIN_KEYS]
    if not all(values):  # Earlier versions only stored the style marker.
        return
    x, y = (value - COORD_OFFSET for value in values)
    with _physical_pixels():
        if gui.GetWindowRect(hwnd)[:2] != (x, y):
            gui.SetWindowPos(
                hwnd, 0, x, y, 0, 0,
                wc.SWP_NOACTIVATE | wc.SWP_NOSIZE | wc.SWP_NOZORDER | wc.SWP_NOOWNERZORDER,
            )


def game_windows(restore_only):
    matches = []

    def visit(hwnd, _):
        try:
            if gui.GetClassName(hwnd) != "UnrealWindow":
                return
            if restore_only:
                if user.GetPropW(hwnd, MARK):
                    matches.append(hwnd)
                return
            pid = win32process.GetWindowThreadProcessId(hwnd)[1]
            if gui.IsWindowVisible(hwnd) and psutil.Process(pid).name().lower() == GAME_EXE.lower():
                matches.append(hwnd)
        except (psutil.Error, gui.error):
            return

    gui.EnumWindows(visit, None)
    return matches


def restore(hwnd):
    added = user.GetPropW(hwnd, MARK)
    if not added:
        return
    try:
        _restore_origin(hwnd)
    finally:
        # Make the window visible even if repositioning fails. Keep the properties
        # until both operations succeed so that --restore can retry.
        style = gui.GetWindowLong(hwnd, wc.GWL_EXSTYLE)
        gui.SetWindowLong(hwnd, wc.GWL_EXSTYLE, style & ~added)
        if gui.GetWindowLong(hwnd, wc.GWL_EXSTYLE) & added:
            raise RuntimeError("窗口恢复失败, 请用相同权限运行 --restore")
    for key in ORIGIN_KEYS:
        user.RemovePropW(hwnd, key)
    user.RemovePropW(hwnd, MARK)


def hide(hwnd):
    if user.GetPropW(hwnd, MARK):
        raise RuntimeError("游戏已经隐藏, 请先恢复")
    if gui.IsIconic(hwnd) or not gui.IsWindowVisible(hwnd) or gui.GetForegroundWindow() == hwnd:
        raise RuntimeError("请让游戏在后台保持窗口化显示, 请勿最小化")
    style = gui.GetWindowLong(hwnd, wc.GWL_EXSTYLE)
    if style & wc.WS_EX_LAYERED:
        raise RuntimeError("窗口已使用透明效果, 未修改")
    try:
        _save_origin(hwnd)
        if not user.SetPropW(hwnd, MARK, FLAGS & ~style):
            raise ctypes.WinError(ctypes.get_last_error())
    except BaseException:
        for key in ORIGIN_KEYS:
            user.RemovePropW(hwnd, key)
        raise
    try:
        gui.SetWindowLong(hwnd, wc.GWL_EXSTYLE, style | FLAGS)
        gui.SetLayeredWindowAttributes(hwnd, 0, 0, wc.LWA_ALPHA)
        if gui.GetLayeredWindowAttributes(hwnd)[1] != 0:
            raise RuntimeError("无法隐藏窗口")
    except BaseException:
        restore(hwnd)
        raise


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--restore", action="store_true")
    args = parser.parse_args()
    title = "ok-nte | 伪最小化"
    try:
        windows = game_windows(args.restore)
        if args.restore:
            for hwnd in windows:
                restore(hwnd)
            return
        if len(windows) != 1:
            raise RuntimeError("需要一个已打开的异环游戏窗口, 请检查游戏和权限")
        hwnd = windows[0]
        hide(hwnd)
        try:
            gui.MessageBox(0, "异环已隐藏。点击确定或关闭此提示即可恢复游戏。", title, wc.MB_OK)
        finally:
            restore(hwnd)
    except Exception as exc:
        gui.MessageBox(0, str(exc), title, wc.MB_ICONERROR)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
