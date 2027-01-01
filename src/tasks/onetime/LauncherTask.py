import os
import re
import time

import psutil
import pywintypes
import win32con
import win32gui
import win32process
import win32ts
from ok import FinishedException, TaskDisabledException, og
from ok.util.process import execute, is_admin

from src import GAME_EXE, LAUNCHER_EXE
from src.events import communicate
from src.interaction.NTEInteraction import NTEInteraction
from src.Labels import Labels
from src.tasks import launcher_network
from src.tasks.BaseNTETask import BaseNTETask
from src.utils.screensaver import dismiss_screensaver


def _exe_name_list(exe_names):
    if isinstance(exe_names, (list, tuple, set)):
        return [str(exe_name) for exe_name in exe_names if exe_name]
    if exe_names:
        return [str(exe_names)]
    return []


def _format_exe_names(exe_names):
    names = _exe_name_list(exe_names)
    return ", ".join(names) if names else "<empty>"


class DynamicConfig(dict):
    @property
    def GAME_CAPTURE_CONFIG(self):
        return {
            "windows": {
                "exe": GAME_EXE,
                "hwnd_class": "UnrealWindow",
                "interaction": NTEInteraction,
                "capture_method": og.device_manager.config.get("capture", "WGC"),
            },
        }

    @property
    def LAUNCHER_CAPTURE_CONFIG(self):
        return {
            "windows": {
                "exe": LAUNCHER_EXE,
                "hwnd_class": "Qt51517QWindowOwnDC",
                "top_hwnd_class": ["Qt51517QWindowToolSaveBitsOwnDC"],
                "interaction": "PostMessage",
                "capture_method": og.device_manager.config.get("capture", "WGC"),
            },
        }


class LauncherTask(BaseNTETask):
    CONF_PATH = "Launcher Path"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "Start Game"
        self.default_config.update({self.CONF_PATH: ""})
        self.enable_after_start = True  # auto run after start
        self.visible = False  # False to hide from the UI
        self.capture_config = DynamicConfig()
        self.network_config = self.get_global_config(launcher_network.CONFIG_NAME)
        self._mainland_launcher_pid = None

    def run(self):
        super().run()
        try:
            self.do_run()
        except FinishedException:
            raise
        except Exception as e:
            self.log_error("LauncherTask Error", e, notify=True)
            if self._has_exit_after_task():
                self.log_info(
                    "Exiting app after LauncherTask failure because exit_after_task is enabled"
                )
                communicate.quit.emit()
                raise FinishedException() from e
            self.executor.pause()
            raise

    def _has_exit_after_task(self):
        if getattr(self, "exit_after_task", False):
            return True
        executor = getattr(self, "executor", None)
        for task in getattr(executor, "onetime_tasks", ()) or ():
            if getattr(task, "enabled", False) and getattr(task, "exit_after_task", False):
                return True
        return False

    def do_run(self):
        self.scene.set_game_capture_ready(False)
        if self.is_browser():
            self.scene.set_logged_in(False)
            self.browser_start()
            self.scene.set_game_capture_ready(True)
            return
        self.log_info("Launcher task started")
        dismiss_screensaver()

        if not self._check_admin():
            return

        game_proc = self._find_process(GAME_EXE)
        self.log_info(f"Game process check: {self._format_process(game_proc)}")
        if game_proc:
            self.log_info("Game is already running; preparing game capture")
            self._update_launcher_path_from_game(game_proc.get("exe"))
            self._wait_for_game_and_capture(time_out=120, settle_window=False)
            return

        self.scene.set_logged_in(False)
        self._prepare_launcher()
        self._capture_launcher()
        if not self._click_start_game():
            raise TaskDisabledException("Timed out waiting for launcher to minimize")
        self._wait_for_game_and_capture()

    def _prepare_launcher(self):
        launcher_proc = self._find_process(LAUNCHER_EXE)
        self.log_info(f"Launcher process check: {self._format_process(launcher_proc)}")
        if launcher_proc:
            self.log_info("Launcher is already running")
        else:
            launcher_path = self._get_launcher_path()
            if not launcher_path:
                self.log_error(
                    self.tr("未在配置或注册表中找到启动器路径, 请手动启动异环启动器"), notify=True
                )
                raise TaskDisabledException(
                    "Launcher path not found. Please set Launcher Path to a launcher executable"
                )

            self.log_info(f"Starting launcher from configured path: {launcher_path}")
            if (
                os.path.basename(launcher_path).lower() == launcher_network.MAINLAND_EXE
                and self.network_config.get(launcher_network.DIRECT, False)
            ):
                try:
                    launcher_network.start_direct(launcher_path)
                except OSError as exc:
                    raise TaskDisabledException("Failed to start the mainland launcher") from exc
                self.log_info("Started mainland launcher with NO_PROXY=*")
            elif not execute(launcher_path):
                self.log_error(
                    self.tr("无法从路径启动异环启动器: {launcher_path}").format(
                        launcher_path=launcher_path
                    ),
                    notify=True,
                )
                raise TaskDisabledException(f"Invalid launcher path: {launcher_path}")

        launcher_proc = self._wait_for_process(
            LAUNCHER_EXE,
            settle_window=launcher_proc is None,
        )
        if not launcher_proc:
            self.log_error("Timed out waiting for launcher window")
            raise TaskDisabledException("Timed out waiting for launcher window")

        self.log_info(f"Launcher process ready: {self._format_process(launcher_proc)}")
        self._update_launcher_path(launcher_proc.get("exe"))
        self._mainland_launcher_pid = (
            launcher_proc.get("pid")
            if (launcher_proc.get("name") or "").lower() == launcher_network.MAINLAND_EXE
            else None
        )

    def _capture_game(self):
        self.log_info(
            f"Switching capture to game window: {self.capture_config.GAME_CAPTURE_CONFIG}"
        )
        self.executor.device_manager.ensure_capture(self.capture_config.GAME_CAPTURE_CONFIG)
        self.log_info("Game capture is ready; activating game window")

    def _capture_launcher(self):
        self.log_info(
            f"Switching capture to launcher window: {self.capture_config.LAUNCHER_CAPTURE_CONFIG}"
        )
        if not self._ensure_launcher_visible():
            raise TaskDisabledException("Launcher window is not visible")
        self._log_task_state("before launcher ensure_capture")
        self.executor.device_manager.ensure_capture(self.capture_config.LAUNCHER_CAPTURE_CONFIG)
        self._log_task_state("after launcher ensure_capture")
        self.log_info("Launcher capture is ready; activating launcher window")

    def _log_task_state(self, point):
        current_task = getattr(self.executor, "current_task", None)
        self.log_info(
            f"Launcher task state at {point}: "
            f"enabled={self._enabled}, "
            f"running={self.running}, "
            f"paused={self.paused}, "
            f"executor_paused={getattr(self.executor, 'paused', None)}, "
            f"is_current_task={current_task is self}, "
            f"current_task={current_task}"
        )

    def _retry_window(self, frame):
        window = self.executor.device_manager.hwnd_window
        proc, hwnd = self._find_process_window(LAUNCHER_EXE, require_title=True)
        if (
            not proc or proc.get("pid") != self._mainland_launcher_pid
            or not hwnd or not window or hwnd != window.hwnd
            or frame.shape[:2] != (window.height, window.width)
            or not win32gui.IsWindowVisible(hwnd) or win32gui.IsIconic(hwnd)
            or self._find_process(GAME_EXE)
        ):
            return None
        return hwnd

    def _click_start_game(self, time_out=120):
        self.log_info(f"Looking for launcher Start Game button for up to {time_out}s")
        timer = self.clock.timer(timeout=time_out)
        start_click_pending = False
        retries = 0
        retry_after = self.clock.UNSET
        last_dialog = None
        while not timer.expired():
            previous, last_dialog = last_dialog, None
            loop_start = self.clock.now()
            if self._find_process(GAME_EXE):
                self.log_info(
                    "Game process appeared while checking launcher; treating launch as successful"
                )
                return True

            if not start_click_pending:
                if not self._ensure_launcher_visible():
                    self.log_warning(
                        "Launcher window is not visible; waiting for it to be restored"
                    )
                    self.sleep(1)
                    continue
            elif self._is_launcher_hidden_or_minimized():
                self.log_info("Launcher minimized after Start Game click")
                return True

            try:
                frame = self.next_frame()
                point = None
                if self._mainland_launcher_pid and self.network_config.get(launcher_network.RETRY):
                    point = launcher_network.retry_point(frame)
                if point is None:
                    button_ready, button = self._launcher_button_state()
            except AttributeError as e:
                self.log_warning(
                    f"Launcher frame was unavailable while checking launcher button {e}"
                )
                self.sleep(1)
                continue

            # Never act on underlying buttons while the dialog is visible.
            if point is not None:
                hwnd = self._retry_window(frame)
                last_dialog = (hwnd, point) if hwnd else None
                if (
                    hwnd and last_dialog == previous and self.clock.now() >= retry_after
                    and not timer.expired() and self.network_config.get(launcher_network.RETRY)
                ):
                    if retries >= 2:
                        self._save_launcher_timeout_screenshot()
                        raise TaskDisabledException("Launcher error -314 after two retries")
                    retries += 1
                    self.log_warning(f"Launcher error -314, retry {retries}/2")
                    self.click(*point, name="launcher_retry_314")
                    # A new version check can take ~82s. Extend only after a retry.
                    timer.extend(max(0, 100 - timer.remaining()))
                    retry_after = self.clock.now() + 8
                    last_dialog = None
                    start_click_pending = False
                self.sleep(1)
                continue

            box = self.box_of_screen(0.644, 0.214, 0.784, 0.378)
            if btn := self.find_one(Labels.launcher_popup_close, box=box):
                self.click(btn, after_sleep=2)
                continue

            if not button:
                if self._log_gate.allow("launcher_button_not_found", interval=10):
                    self.log_info(
                        f"launcher button not found ({self._format_launcher_diagnostics()})"
                    )
                self.sleep(1)
                continue

            if button_ready:
                if button.name == Labels.launcher_start:
                    self.log_info(f"Found launcher start button: {button}")
                    self.click(button, after_sleep=1)
                    start_click_pending = True
                elif button.name == Labels.launcher_update:
                    self.log_info(f"Found launcher update button: {button}")
                    self.click(button, after_sleep=1)
            else:
                if button.name == Labels.launcher_start:
                    self.log_info_gated(
                        "Found launcher start button; waiting for ready", interval=10
                    )
                    self.sleep(1)
                elif button.name == Labels.launcher_update:
                    self.log_info_gated(
                        "Game update is in progress",
                        interval=10,
                    )
                    self.sleep(1)
                    self._extend_timeout_for_update(timer, loop_start)
                    continue

            self.sleep(1)
        self.log_warning(f"click start game timeout ({self._format_launcher_diagnostics()})")
        self._save_launcher_timeout_screenshot()
        return False

    def _format_launcher_diagnostics(self):
        parts = []
        executor = getattr(self, "executor", None)
        device_manager = getattr(executor, "device_manager", None)
        capture_method = getattr(device_manager, "capture_method", None)
        if capture_method is not None:
            parts.append(f"capture={type(capture_method).__name__}")
        hwnd_window = getattr(device_manager, "hwnd_window", None)
        if hwnd_window is not None:
            parts.append(
                f"hwnd={getattr(hwnd_window, 'hwnd', 0)} "
                f"win={getattr(hwnd_window, 'width', 0)}x{getattr(hwnd_window, 'height', 0)}"
            )
        frame = self._current_launcher_frame()
        if frame is not None and hasattr(frame, "shape"):
            parts.append(f"frame={tuple(frame.shape)}")
        else:
            parts.append("frame=None")

        scores = []
        for feature_name in (Labels.launcher_start, Labels.launcher_update):
            try:
                match = self.find_one(
                    feature_name,
                    horizontal_variance=0.1,
                    vertical_variance=0.1,
                    threshold=0.01,
                )
            except Exception as e:
                scores.append(f"{feature_name}=err({e})")
                continue
            if match is not None and hasattr(match, "confidence"):
                scores.append(f"{feature_name}={match.confidence:.3f}")
            else:
                scores.append(f"{feature_name}=none")
        parts.append("scores=[" + ", ".join(scores) + "]")
        return ", ".join(parts)

    def _current_launcher_frame(self):
        executor = getattr(self, "executor", None)
        if executor is not None:
            frame = getattr(executor, "_frame", None)
            if frame is not None:
                return frame
            return getattr(executor, "_last_frame", None)
        return None

    def _save_launcher_timeout_screenshot(self):
        frame = self._current_launcher_frame()
        if frame is None:
            return
        try:
            self.screenshot("launcher_click_start_game_timeout", frame=frame, show_box=True)
        except Exception as e:
            self.log_warning(f"Failed to save launcher timeout screenshot: {e}")

    def _launcher_button_state(self):
        button = self._find_launcher_button()
        is_ready = self._launcher_button_ready()
        return is_ready, button

    def _extend_timeout_for_update(self, timer, start_time):
        timer.extend(self.clock.now() - start_time)

    def _find_launcher_button(self):
        to_find = [Labels.launcher_start, Labels.launcher_update]
        for feature_name in to_find:
            if box := self.find_one(
                feature_name,
                horizontal_variance=0.1,
                vertical_variance=0.1,
                threshold=0.85,
            ):
                return box

    def _launcher_button_ready(self):
        box = self.box_of_screen(0.8137, 0.8678, 0.8387, 0.9022, name="launcher_button")
        per = self.calculate_color_percentage(launcher_btn_ready_color, box)
        self.log_info_gated(f"launcher_button color {per}", interval=10, changed=True)
        return per > 0.8

    def _sleep_for_window_poll(self, seconds):
        remaining = seconds
        while remaining > 0:
            self.executor.check_enabled(check_pause=False)
            if self.executor.exit_event.is_set():
                raise FinishedException()
            if self.paused or self.executor.paused:
                time.sleep(0.1)
                continue

            started = self.clock.now()
            time.sleep(min(remaining, 0.1))
            if not (self.paused or self.executor.paused):
                remaining -= self.clock.now() - started

    def _ensure_launcher_visible(self):
        _, launcher_hwnd = self._find_process_window(LAUNCHER_EXE, require_title=True)
        if not launcher_hwnd:
            return False
        return self._restore_window_if_minimized(launcher_hwnd, LAUNCHER_EXE)

    def _is_launcher_hidden_or_minimized(self):
        _, launcher_hwnd = self._find_process_window(LAUNCHER_EXE, require_title=True)
        if not launcher_hwnd:
            return False
        return bool(win32gui.IsIconic(launcher_hwnd) or not win32gui.IsWindowVisible(launcher_hwnd))

    def _wait_for_game_and_capture(self, time_out=600, settle_window=True):
        attempts = 3
        for attempt in range(attempts):
            self.log_info(f"Waiting for game process for up to {time_out}s")
            if not self._wait_for_process(GAME_EXE, time_out=time_out, settle_window=settle_window):
                self.log_error("Timed out waiting for game process")
                raise TaskDisabledException("Timed out waiting for game process")
            self.log_info("Game process found; switching capture to game")
            try:
                self._capture_game()
                break
            except Exception as e:
                if str(e) != "Cannot find window" or attempt == attempts - 1:
                    raise
                self.log_warning(
                    f"Cannot find game window, retrying capture ({attempt + 1}/{attempts})"
                )
        time_out = 10
        timer = self.clock.timer(timeout=time_out)
        while not timer.expired():
            if not self.executor.connected():
                self.log_info("executor not connected try refresh")
                self.executor.device_manager.refresh()
                self.sleep(1.5)
            else:
                break
        else:
            self.log_warning(
                f"try refresh timeout {time_out}s, executor connect {self.executor.connected()}"
            )
            raise TaskDisabledException("Timed out waiting for game capture connection")

        resolution_error = og.app.start_controller.check_resolution()
        if resolution_error:
            self.log_error(f"resolution_error: {resolution_error}")
            raise TaskDisabledException(f"Resolution Error: {resolution_error}")

        self.scene.set_game_capture_ready(True)

    def _wait_for_process(self, exe_name, time_out=120, settle_window=False):
        exe_label = _format_exe_names(exe_name)
        self.log_info(
            f"Waiting for process and window {exe_label} for up to {time_out}s "
            f"(settle_window={settle_window})"
        )
        start = self.clock.now()
        while self.clock.now() - start < time_out:
            proc, hwnd = self._find_process_window(
                exe_name,
                require_title=exe_name == LAUNCHER_EXE,
            )
            if proc and hwnd:
                self._restore_window_if_minimized(hwnd, exe_name)
                size = self._get_window_size(hwnd)
                if not self._is_usable_window_size(size):
                    elapsed = int(self.clock.now() - start)
                    self.log_info(
                        f"Window for {exe_label} exists but is too small; "
                        f"hwnd={hwnd}, size={size[0]}x{size[1]}, elapsed={elapsed}s",
                    )
                    self._sleep_for_window_poll(1)
                    continue

                if settle_window:
                    if not self._wait_for_window_size_to_settle(hwnd, exe_label, start, time_out):
                        self._sleep_for_window_poll(1)
                        continue
                    size = self._get_window_size(hwnd)

                self.log_info(
                    f"Found process and window {exe_label}: "
                    f"{self._format_process(proc)}, hwnd={hwnd}, size={size[0]}x{size[1]}",
                )
                return proc

            elapsed = int(self.clock.now() - start)
            if proc:
                self.log_info(
                    f"Process {exe_label} exists, waiting for window; elapsed={elapsed}s",
                )
            else:
                self.log_info(
                    f"Still waiting for {exe_label}; elapsed={elapsed}s",
                )
            self._sleep_for_window_poll(1)
        self.log_warning(f"Process/window {exe_label} was not found within {time_out}s")
        return None

    def _find_process(self, exe_name):
        proc, _ = self._find_process_window(exe_name)
        return proc

    def _find_process_window(self, exe_name, require_title=False):
        exe_names = {name.lower() for name in _exe_name_list(exe_name)}
        if not exe_names:
            return None, 0
        capture_config = (
            self.capture_config.GAME_CAPTURE_CONFIG
            if GAME_EXE.lower() in exe_names
            else self.capture_config.LAUNCHER_CAPTURE_CONFIG
        )["windows"]

        session_id = win32ts.ProcessIdToSessionId(os.getpid())
        first_process = None
        for process in psutil.process_iter(["pid", "name", "exe"]):
            try:
                proc = process.info
                name = (proc.get("name") or "").lower()
                if name not in exe_names:
                    continue
                if win32ts.ProcessIdToSessionId(proc["pid"]) != session_id:
                    continue
            except (psutil.NoSuchProcess, psutil.AccessDenied, pywintypes.error):
                continue

            if first_process is None:
                first_process = proc
            hwnd = self._find_window_for_process(
                proc,
                hwnd_class=capture_config["hwnd_class"],
                require_title=require_title,
            )
            if hwnd:
                return proc, hwnd

        # Keep detecting a starting process while its main window is not ready yet.
        return first_process, 0

    def _find_window_for_process(self, proc_info, hwnd_class=None, require_title=False):
        pid = proc_info.get("pid")
        if not pid:
            return 0

        matches = []

        def callback(hwnd, _):
            if not win32gui.IsWindow(hwnd) or not win32gui.IsWindowEnabled(hwnd):
                return True
            try:
                _, window_pid = win32process.GetWindowThreadProcessId(hwnd)
            except Exception:
                return True
            if window_pid != pid:
                return True
            if hwnd_class and win32gui.GetClassName(hwnd) != hwnd_class:
                return True
            if require_title and not win32gui.GetWindowText(hwnd):
                return True

            matches.append(hwnd)
            # EnumWindows treats False as an aborted enumeration and pywin32 raises an error.
            return True

        win32gui.EnumWindows(callback, None)
        if not matches:
            return 0

        visible = [hwnd for hwnd in matches if win32gui.IsWindowVisible(hwnd)]
        return visible[0] if visible else matches[0]

    def _get_window_size(self, hwnd):
        try:
            left, top, right, bottom = win32gui.GetWindowRect(hwnd)
            return max(0, right - left), max(0, bottom - top)
        except Exception as e:
            self.log_debug_gated(
                f"Failed to get window size for hwnd={hwnd}: {e}", interval=10, changed=True
            )
            return 0, 0

    def _is_usable_window_size(self, size):
        width, height = size
        return width > 200 and height > 200

    def _wait_for_window_size_to_settle(self, hwnd, exe_name, wait_start, time_out, settle_time=8):
        self.log_info(f"Waiting for {exe_name} window size to settle for {settle_time}s")
        stable_start = self.clock.now()
        last_size = self._get_window_size(hwnd)

        while self.clock.now() - wait_start < time_out:
            if not win32gui.IsWindow(hwnd):
                self.log_warning(f"Window for {exe_name} disappeared while settling; hwnd={hwnd}")
                return False

            self._restore_window_if_minimized(hwnd, exe_name)
            size = self._get_window_size(hwnd)
            if not self._is_usable_window_size(size):
                stable_start = self.clock.now()
            elif size != last_size:
                self.log_info(
                    f"Window size for {exe_name} changed while settling: "
                    f"{last_size[0]}x{last_size[1]} -> {size[0]}x{size[1]}"
                )
                stable_start = self.clock.now()
                last_size = size
            elif self.clock.now() - stable_start >= settle_time:
                self.log_info(f"Window size for {exe_name} settled at {size[0]}x{size[1]}")
                return True

            stable_for = max(0, self.clock.now() - stable_start)
            self.log_info_gated(
                f"Waiting for {exe_name} window to settle; "
                f"size={size[0]}x{size[1]}, stable_for={stable_for:.1f}s/{settle_time}s",
                interval=2,
            )
            self._sleep_for_window_poll(0.5)

        self.log_warning(f"Timed out while waiting for {exe_name} window size to settle")
        return False

    def _restore_window_if_minimized(self, hwnd, exe_name):
        is_minimized = bool(win32gui.IsIconic(hwnd))
        is_visible = bool(win32gui.IsWindowVisible(hwnd))
        if not is_minimized and is_visible:
            return True

        state = "minimized" if is_minimized else "hidden"
        self.log_info(f"Window for {_format_exe_names(exe_name)} is {state}; restoring hwnd={hwnd}")
        if is_minimized:
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        else:
            win32gui.ShowWindow(hwnd, win32con.SW_SHOW)

        restored = not win32gui.IsIconic(hwnd) and win32gui.IsWindowVisible(hwnd)
        if not restored:
            self.log_info(
                f"Window for {_format_exe_names(exe_name)} is still not visible after restore; "
                f"hwnd={hwnd}"
            )
        return restored

    def _get_launcher_path(self):
        configured_path = self.config.get(self.CONF_PATH, "").strip()
        self.log_info(f"Configured Launcher Path: {configured_path or '<empty>'}")
        launcher_path = configured_path
        launcher_path = self._extract_launcher_path(launcher_path)
        if launcher_path:
            self.log_info(f"Using Launcher Path from config: {launcher_path}")
            self._update_launcher_path(launcher_path)
            return launcher_path

        if configured_path:
            self.log_warning(
                f"Configured Launcher Path does not exist; clearing it: {configured_path}"
            )
            self.config[self.CONF_PATH] = ""  # type: ignore

        self.log_info("Launcher Path config is empty or invalid; checking Windows registry")
        launcher_path = self._find_launcher_path_from_registry()
        if launcher_path:
            self.log_info(f"Using Launcher Path from registry: {launcher_path}")
            self._update_launcher_path(launcher_path)
            return launcher_path

        self.log_warning("Launcher Path could not be resolved")
        return ""

    def _update_launcher_path(self, path):
        if path and self._is_launcher_exe_path(path):
            old_path = self.config.get(self.CONF_PATH, "")
            if old_path != path:
                self.log_info(f"Updating Launcher Path config: {path}")
                self.config[self.CONF_PATH] = path  # type: ignore
            else:
                self.log_info(f"Launcher Path config is already current: {path}")
        elif path:
            self.log_warning(f"Skip updating Launcher Path; path is not valid: {path}")

    def _update_launcher_path_from_game(self, game_path):
        if not game_path:
            self.log_warning("Game process path is unavailable; cannot derive launcher path")
            return

        path = os.path.abspath(game_path)
        self.log_info(f"Trying to derive launcher path from game path: {path}")
        parts = path.split(os.sep)
        lowered = [part.lower() for part in parts]
        if "client" in lowered:
            client_index = lowered.index("client")
            root = os.sep.join(parts[:client_index])
            launcher_path = self._launcher_path_from_install_root(root)
            if launcher_path:
                self.log_info(f"Derived launcher path candidate: {launcher_path}")
                self._update_launcher_path(launcher_path)
            else:
                self.log_warning(f"Could not derive launcher path from game path: {path}")
        else:
            self.log_warning(f"Could not derive launcher path from game path: {path}")

    def _find_launcher_path_from_registry(self):
        try:
            import winreg
        except ImportError:
            self.log_warning("winreg is unavailable; registry lookup skipped")
            return ""

        self.log_info("Scanning Windows uninstall registry keys for NTE launcher")
        roots = [winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE]
        uninstall_keys = [
            r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall",
            r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall",
        ]
        views = [0, winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY]

        for root in roots:
            for key_path in uninstall_keys:
                for view in views:
                    launcher_path = self._scan_uninstall_registry(root, key_path, view, winreg)
                    if launcher_path:
                        self.log_info(f"Found launcher path in registry: {launcher_path}")
                        return launcher_path
        self.log_warning("No launcher path found in registry")
        return ""

    def _scan_uninstall_registry(self, root, key_path, view, winreg):
        try:
            with winreg.OpenKey(root, key_path, 0, winreg.KEY_READ | view) as key:
                subkey_count = winreg.QueryInfoKey(key)[0]
                for index in range(subkey_count):
                    try:
                        subkey_name = winreg.EnumKey(key, index)
                        with winreg.OpenKey(key, subkey_name) as subkey:
                            launcher_path = self._launcher_path_from_registry_values(subkey, winreg)
                            if launcher_path:
                                return launcher_path
                    except OSError:
                        continue
        except OSError:
            self.log_debug(f"Registry key unavailable: root={root}, key={key_path}, view={view}")
            return ""
        return ""

    def _launcher_path_from_registry_values(self, subkey, winreg):
        values = {}
        for name in ("DisplayName", "InstallLocation", "DisplayIcon", "UninstallString"):
            try:
                values[name] = str(winreg.QueryValueEx(subkey, name)[0])
            except OSError:
                values[name] = ""

        combined = " ".join(values.values()).lower()
        if not any(token in combined for token in ("neverness", "ntegame", "ntelauncher")):
            return ""

        self.log_info(f"Potential NTE registry entry found: {values.get('DisplayName')}")
        for value in values.values():
            launcher_path = self._extract_launcher_path(value)
            if launcher_path:
                return launcher_path

        install_location = values.get("InstallLocation", "").strip().strip('"')
        for base in (install_location, os.path.dirname(install_location)):
            launcher_path = self._launcher_path_from_install_root(base)
            if launcher_path:
                return launcher_path
        return ""

    def _extract_launcher_path(self, value):
        if not value:
            return ""

        launcher_pattern = "|".join(re.escape(name) for name in _exe_name_list(LAUNCHER_EXE))
        match = re.search(rf'"?([a-zA-Z]:\\[^"]*?(?:{launcher_pattern}))"?', value)
        if match and os.path.exists(match.group(1)):
            return match.group(1)

        path = value.strip().strip('"')
        if self._is_launcher_exe_path(path):
            return path

        return self._launcher_path_from_install_root(path)

    def _launcher_path_from_install_root(self, path):
        if not path:
            return ""
        candidates = []
        for exe_name in _exe_name_list(LAUNCHER_EXE):
            candidates.extend(
                [
                    os.path.join(path, "NTELauncher", exe_name),
                    os.path.join(path, exe_name),
                ]
            )
        for candidate in candidates:
            if os.path.exists(candidate):
                return candidate
        return ""

    def _is_launcher_exe_path(self, path):
        launcher_names = {name.lower() for name in _exe_name_list(LAUNCHER_EXE)}
        return os.path.basename(path).lower() in launcher_names and os.path.exists(path)

    def _format_process(self, proc_info):
        if not proc_info:
            return "not found"
        name = proc_info.get("name") or "<unknown>"
        exe = proc_info.get("exe") or "<path unavailable>"
        return f"name={name}, exe={exe}"

    def _check_admin(self):
        if not is_admin():
            communicate.starting_emulator.emit(
                True,
                "PC version requires admin privileges, Please restart this app with admin privileges!",  # noqa: E501
                0,
            )
            communicate.restart_admin.emit()
            return False
        return True

    def browser_start(self):
        timer = self.clock.timer(timeout=120)
        settle_time = None
        while not timer.expired():
            confirm_start_box = self.box_of_screen(0.4980, 0.5271, 0.6008, 0.6313)
            if self.find_one(Labels.browser_node, horizontal_variance=0.1, vertical_variance=0.1):
                settle_time = None
                if not self.wait_click_feature(
                    Labels.browser_node_rec,
                    vertical_variance=0.2,
                    raise_if_not_found=False,
                    time_out=5,
                ):
                    continue
                if not self.wait_click_feature(
                    Labels.browser_node_confirm,
                    horizontal_variance=0.1,
                    vertical_variance=0.1,
                    raise_if_not_found=False,
                    time_out=5,
                ):
                    continue
                self.wait_until(
                    lambda: (
                        not self.find_one(
                            Labels.browser_node, horizontal_variance=0.1, vertical_variance=0.1
                        )
                    ),
                    time_out=10,
                )
            elif confirm_start := self.find_one(
                Labels.browser_node_confirm, box=confirm_start_box, vertical_variance=0.1
            ):
                settle_time = None
                self.click(confirm_start, after_sleep=2)
            elif start_game := self.find_one(Labels.browser_start_game, horizontal_variance=0.1):
                settle_time = None
                self.click(start_game, after_sleep=2)
            else:
                if settle_time is None:
                    settle_time = self.clock.now()
                if self.clock.now() - settle_time > 2:
                    break
        else:
            raise TaskDisabledException("Timed out for browser start game")


launcher_btn_ready_color = {
    "r": (215, 225),
    "g": (215, 225),
    "b": (215, 225),
}
