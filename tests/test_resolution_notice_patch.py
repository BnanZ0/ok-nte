import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import ok.core.start_controller as controller_module

from src.patches.resolution_notice_patch import install_resolution_notice_patch


class TestResolutionNoticePatch(unittest.TestCase):
    def test_advisories_do_not_pop_up_and_resize_is_preserved(self):
        window = Mock()
        window.try_resize_to.return_value = False
        executor = Mock()
        global_config = Mock()
        runtime = SimpleNamespace(
            device_manager=SimpleNamespace(capture_method=SimpleNamespace(hwnd_window=window)),
            executor=executor,
            global_config=global_config,
        )
        resolution = {'ratio': '16:9', 'min_size': (1920, 1080), 'resize_to': [(1920, 1080)]}
        controller = SimpleNamespace(config={'supported_resolution': resolution}, tr=lambda s: s)
        frame = object()
        info, error = Mock(), Mock()
        with (
            patch.object(
                controller_module.StartController,
                'check_resolution',
                controller_module.StartController.check_resolution,
            ),
            patch.multiple(
                controller_module,
                og=runtime,
                BaseWindowsCaptureMethod=SimpleNamespace,
                alert_info=info,
                alert_error=error,
            ),
        ):
            install_resolution_notice_patch()
            check = controller_module.StartController.check_resolution
            install_resolution_notice_patch()
            self.assertIs(check, controller_module.StartController.check_resolution)
            for size, auto_resize in [('1600x900', False), ('1280x720', True)]:
                with self.subTest(size=size):
                    executor.check_frame_and_resolution.return_value = False, size
                    global_config.get_config.return_value = {'Auto Resize Game Window': auto_resize}
                    self.assertIsNone(check(controller, frame=frame))
                    executor.check_frame_and_resolution.assert_called_with(
                        '16:9', (1920, 1080), frame=frame
                    )
            window.try_resize_to.assert_called_once_with([(1920, 1080)])
            info.assert_not_called()
            error.assert_not_called()
            self.assertIs(controller_module.alert_info, info)
            self.assertIs(controller_module.alert_error, error)
            resolution['force_ratio'] = True
            self.assertTrue(check(controller, frame=frame))
