import os
import unittest
from pathlib import Path
from unittest.mock import Mock, call, patch

import cv2
import numpy as np
from ok import TaskDisabledException

from src.config import config, launcher_network_option
from src.Labels import Labels
from src.tasks import launcher_network as network
from src.tasks.onetime.LauncherTask import LauncherTask

MODULE = "src.tasks.onetime.LauncherTask"


def dialog():
    frame = np.zeros((720, 1280, 3), np.uint8)
    code, retry = network._templates()
    frame[341:363, 464:564] = code[:, :, None]
    frame[403:425, 735:775] = retry[:, :, None]
    return frame


class TestLauncherNetwork(unittest.TestCase):
    def setUp(self):
        task = self.task = object.__new__(LauncherTask)
        task.network_config = launcher_network_option.default_config.copy()
        task.log_info = Mock()
        task.log_warning = Mock()
        task._find_process = Mock(return_value=None)
        task._update_launcher_path = Mock()
        task._wait_for_process = Mock()
        self.spawn = self.enterContext(patch("src.tasks.launcher_network.subprocess.Popen"))
        self.execute = self.enterContext(patch(MODULE + ".execute", return_value=True))

    def prepare(self, name="NTEGame.exe", running=False):
        path = str(Path.cwd() / "test launcher" / name)
        proc = {"name": name, "pid": 301, "exe": path}
        self.task._get_launcher_path = Mock(return_value=path)
        self.task._find_process.return_value = proc if running else None
        self.task._wait_for_process.return_value = proc
        self.task._prepare_launcher()
        return path

    def test_registered_and_off_by_default(self):
        self.assertIn(launcher_network_option, config["global_configs"])
        self.assertEqual(self.task.network_config, {network.DIRECT: False, network.RETRY: False})
        path = self.prepare()
        self.execute.assert_called_once_with(path)
        self.spawn.assert_not_called()

    def test_direct_changes_only_the_child_environment(self):
        self.task.network_config[network.DIRECT] = True
        with patch.dict(os.environ, {"HTTPS_PROXY": "proxy", "NO_PROXY": "local"}):
            parent = os.environ.copy()
            path = self.prepare()
            self.assertEqual(os.environ.copy(), parent)
        self.execute.assert_not_called()
        args, kwargs = self.spawn.call_args
        self.assertEqual(args, ([path],))
        self.assertEqual(kwargs["cwd"], str(Path(path).parent))
        self.assertEqual(kwargs["env"]["NO_PROXY"], "*")
        self.assertNotIn("HTTPS_PROXY", kwargs["env"])
        self.assertEqual(kwargs["env"]["PATH"], parent["PATH"])

    def test_reuse_and_other_regions(self):
        self.task.network_config.update({network.DIRECT: True, network.RETRY: True})
        self.prepare(running=True)
        self.execute.assert_not_called()
        for name in ("NTEGlobalGame.exe", "NTETWGame.exe"):
            path = self.prepare(name)
            self.execute.assert_called_with(path)
            self.assertIsNone(self.task._mainland_launcher_pid)
        self.spawn.assert_not_called()

    def test_both_labels_required(self):
        frame = dialog()
        self.assertEqual(network.retry_point(frame), (755, 414))
        self.assertEqual(network.retry_point(cv2.resize(frame, (2560, 1440))), (1510, 828))
        for section in (slice(341, 363), slice(403, 425)):
            masked = frame.copy()
            masked[section] = 0
            self.assertIsNone(network.retry_point(masked))
        frame[341:363, 549:564] = 0
        self.assertIsNone(network.retry_point(frame))
        self.assertIsNone(network.retry_point(None))

    def simulate(self, enabled=True):
        self.now = 0
        self.enterContext(patch("src.utils.clock._read_monotonic", side_effect=lambda: self.now))
        self.enterContext(patch(MODULE + ".win32gui.IsWindowVisible", return_value=True))
        self.enterContext(patch(MODULE + ".win32gui.IsIconic", return_value=False))
        task = self.task
        task.network_config[network.RETRY] = enabled
        path = self.prepare()
        self.execute.assert_called_once_with(path)
        task._executor = Mock()
        task.executor.device_manager.hwnd_window = Mock(hwnd=20, width=1280, height=720)
        task._find_process_window = Mock(return_value=({"pid": 301}, 20))
        task._ensure_launcher_visible = Mock(return_value=True)
        task._launcher_button_state = Mock(return_value=(False, None))
        task.next_frame = Mock(return_value=dialog())
        task.sleep = lambda seconds: setattr(self, "now", self.now + seconds)
        task.click = Mock()
        task.box_of_screen = Mock()
        task.find_one = Mock(return_value=None)
        task._save_launcher_timeout_screenshot = Mock()
        task._format_launcher_diagnostics = Mock(return_value="test")
        task._log_gate = Mock()
        return task

    def test_disabled_does_not_probe_or_click(self):
        task = self.simulate(enabled=False)
        with patch.object(network, "retry_point") as find:
            self.assertFalse(task._click_start_game(time_out=3))
            find.assert_not_called()
        task.click.assert_not_called()

    def test_stale_window_and_interrupted_frames(self):
        task = self.simulate()
        task._find_process_window.return_value = ({"pid": 301}, 42)
        self.assertFalse(task._click_start_game(time_out=3))
        task._find_process_window.return_value = ({"pid": 301}, 20)
        task.next_frame.side_effect = [dialog(), None, dialog()]
        self.assertFalse(task._click_start_game(time_out=3))
        task.click.assert_not_called()

    def test_persistent_dialog_fails_after_two_spaced_retries(self):
        task = self.simulate()
        clicks = []
        task.click.side_effect = lambda *args, **kwargs: clicks.append(self.now)
        with self.assertRaisesRegex(TaskDisabledException, "-314"):
            task._click_start_game()
        self.assertEqual(len(clicks), 2)
        self.assertGreaterEqual(clicks[1] - clicks[0], 8)
        task._launcher_button_state.assert_not_called()

    def test_late_retry_leaves_time_for_normal_start(self):
        task = self.simulate()
        frames = iter([dialog(), dialog(), np.zeros_like(dialog())])
        start = Mock()
        start.name = Labels.launcher_start
        task._launcher_button_state.return_value = (True, start)

        def capture():
            self.now = max(self.now, 110)
            return next(frames)

        def click(*args, **kwargs):
            if args == (start,):
                task._find_process.return_value = {"pid": 402}
            else:
                self.now += 82

        task.next_frame.side_effect = capture
        task.click.side_effect = click
        self.assertTrue(task._click_start_game())
        self.assertEqual(task.click.call_args_list, [
            call(755, 414, name="launcher_retry_314"), call(start, after_sleep=1),
        ])
