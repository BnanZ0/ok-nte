import unittest
from unittest.mock import Mock

from ok import Box

from src.tasks.daily.CinemaDateTask import CinemaDateTask


class TestCinemaDateTask(unittest.TestCase):
    def make_task(self, names, phones, scroll_results=(), *, fallback=True):
        task = object.__new__(CinemaDateTask)
        task.config = {task.CONF_TARGET_FALLBACK: fallback}
        task.box_of_screen = lambda x1, y1, x2, y2: Box(
            round(x1 * 1920), round(y1 * 1080), round((x2 - x1) * 1920), round((y2 - y1) * 1080)
        )
        task.ocr = Mock(side_effect=names)
        task._find_selectable_target = Mock(side_effect=phones)
        task.scroll_and_is_end = Mock(side_effect=scroll_results)
        task.log_info = Mock()
        task.log_warning = Mock()
        task.operate_click = Mock(return_value=None)
        task.wait_click_confirm = lambda pre_action, **_: pre_action() or True
        return task

    def test_clipped_target_is_rechecked_and_clicked_at_the_new_position(self):
        for clipped_y, visible_y, direction in ((940, 856, -1), (250, 334, 1)):
            with self.subTest(clipped_y=clipped_y):
                clipped = Box(1506, clipped_y, 31, 32, name="浔")
                visible = Box(1506, visible_y, 31, 32, name="浔")
                phone = Box(1761, visible_y - 3, 45, 62)
                task = self.make_task([[clipped], [visible]], [[], [phone]], [False])

                self.assertTrue(task._select_date("浔"))
                self.assertEqual(task.scroll_and_is_end.call_args.args[2], direction)
                task.operate_click.assert_called_once_with(visible, interval=1)
                self.assertFalse(task.fallback_target)

    def test_locked_target_on_first_page_can_fall_back_without_scrolling(self):
        locked = Box(1506, 420, 31, 32, name="浔")
        other_phone = Box(1761, 277, 45, 62)
        task = self.make_task([[locked]], [[other_phone], [other_phone]])

        self.assertTrue(task._select_date("浔"))
        task.scroll_and_is_end.assert_not_called()
        task.operate_click.assert_called_once_with(other_phone, interval=1)
        self.assertTrue(task.fallback_target)

    def test_locked_target_does_not_invite_someone_else_when_fallback_is_disabled(self):
        locked = Box(1506, 420, 31, 32, name="浔")
        other_phone = Box(1761, 277, 45, 62)
        task = self.make_task([[locked]], [[other_phone]], fallback=False)

        self.assertFalse(task._select_date("浔"))
        task.scroll_and_is_end.assert_not_called()
        task.operate_click.assert_not_called()

    def test_fallback_checks_the_frame_after_scrolling_back_to_the_top(self):
        locked = Box(1506, 420, 31, 32, name="浔")
        top_phone = Box(1761, 277, 45, 62)
        task = self.make_task([[], [locked]], [[], [], [top_phone]], [False, True])

        self.assertTrue(task._select_date("浔"))
        self.assertEqual(
            [call.args[2] for call in task.scroll_and_is_end.call_args_list], [-19, 19]
        )
        task.operate_click.assert_called_once_with(top_phone, interval=1)
        self.assertTrue(task.fallback_target)
