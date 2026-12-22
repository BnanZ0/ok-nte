import unittest
from unittest.mock import Mock

from ok import Box

from src.tasks.daily.CinemaDateTask import CinemaDateTask


class TestCinemaDateTask(unittest.TestCase):
    def make_task(self, names, phones, scroll_results):
        task = object.__new__(CinemaDateTask)
        task.config = {task.CONF_TARGET_FALLBACK: True}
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

    def make_invite_task(self, counter, phones):
        task = self.make_task([], [phones], [])
        task.box_of_screen = Mock()
        task.ensure_main = Mock()
        task._tp_to_cinema = Mock()
        task._go_to_front_desk = Mock()
        task.wait_until = Mock(side_effect=lambda condition, **kw: True if "pre_action" in kw else condition())
        task.sleep = Mock()
        task.ocr.side_effect = lambda match, **_: [Box(1778, 193, 36, 21, name=counter)] if match.search(counter) else []
        task._select_date = Mock(return_value=None)
        return task

    def test_completed_date_needs_no_phone_or_target(self):
        for counter in ("0/1", "0 / 1", "0／1"):
            with self.subTest(counter=counter):
                task = self.make_invite_task(counter, [])
                self.assertIs(task.run_cinema_date("浔"), True)
                task._select_date.assert_not_called()
                task._find_selectable_target.assert_not_called()

    def test_remaining_date_continues_to_target_selection(self):
        for counter in ("1/1", "10/10", ""):
            with self.subTest(counter=counter):
                task = self.make_invite_task(counter, [Box(1761, 277, 45, 62)])
                self.assertIsNone(task.run_cinema_date("浔"))
                task._select_date.assert_called_once_with("浔")

    def test_clipped_target_is_rechecked_and_clicked_at_the_new_position(self):
        clipped = Box(1506, 940, 31, 32, name="浔")
        visible = Box(1506, 792, 31, 32, name="浔")
        phone = Box(1761, 789, 45, 62)
        task = self.make_task([[clipped], [visible]], [[], [phone]], [False])

        self.assertTrue(task._select_date("浔"))
        task.scroll_and_is_end.assert_called_once()
        self.assertLess(task.scroll_and_is_end.call_args.args[2], 0)
        task.operate_click.assert_called_once_with(visible, interval=1)
        self.assertFalse(task.fallback_target)

    def test_only_unavailable_target_can_skip_before_fallback(self):
        locked = Box(1506, 420, 31, 32, name="浔")
        phone = Box(1761, 277, 45, 62)
        for found, skip, fallback, expected in (
            (True, True, True, None),
            (True, True, False, None),
            (True, False, False, False),
            (False, True, False, False),
        ):
            with self.subTest(found=found, skip=skip, fallback=fallback):
                task = self.make_task([[locked] if found else []], [[phone]], [True])
                task.config[task.CINEMA_DATE_TARGET] = "浔"
                task.config[task.CONF_SKIP_UNAVAILABLE] = skip
                task.config[task.CONF_TARGET_FALLBACK] = fallback
                task.ensure_main = Mock()
                task._tp_to_cinema = Mock()
                task._go_to_front_desk = Mock()
                task._open_date_invite = Mock(return_value=False)

                self.assertIs(task.do_run(), expected)
                task.operate_click.assert_not_called()

    def test_locked_target_on_first_page_falls_back_to_an_available_character(self):
        locked = Box(1506, 420, 31, 32, name="浔")
        for on_first_page in (True, False):
            with self.subTest(on_first_page=on_first_page):
                phone = Box(1761, 277, 45, 62)
                first_phones = [phone] if on_first_page else []
                scroll_results = [] if on_first_page else [False]
                task = self.make_task(
                    [[locked]], [first_phones, first_phones, [phone]], scroll_results
                )

                self.assertTrue(task._select_date("浔"))
                task.operate_click.assert_called_once_with(phone, interval=1)
                self.assertTrue(task.fallback_target)
                if on_first_page:
                    task.scroll_and_is_end.assert_not_called()
                else:
                    task.scroll_and_is_end.assert_called_once()
                    self.assertLess(task.scroll_and_is_end.call_args.args[2], 0)
