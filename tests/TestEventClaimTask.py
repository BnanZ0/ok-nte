import unittest
from unittest.mock import Mock

from ok import Box, TaskDisabledException

from src.tasks.daily import event_text as words
from src.tasks.daily.EventClaimTask import EventClaimTask


def label(text, x, y):
    return Box(x - 30, y - 15, 60, 30, name=text)


class _Task(EventClaimTask):
    width = 2560
    height = 1440

    def __init__(self):
        self.operate_click = Mock()
        self.next_frame = Mock()
        self.find_one = Mock(return_value=None)
        self.send_key = Mock()
        self.wait_until = Mock(side_effect=lambda condition, **kwargs: condition())
        self.sleep = Mock()
        self.box_of_screen = Mock()
        self.operate = Mock()
        self.scroll_and_is_end = Mock(return_value=True)
        self.ocr = Mock()

    def poll_frames(self, count):
        self.wait_until.side_effect = lambda condition, **kwargs: any(
            condition() for _ in range(count)
        )


class TestEventClaimTask(unittest.TestCase):
    def test_normalization(self):
        for text in (
            "可领取",
            " 可 領 取 ",
            "Ａvailable",
            "受取可能",
            "Disponible",
            "Verfügbar",
        ):
            self.assertIn(words.normalize(text), words.AVAILABLE)
        for text in ("수령 가능", "Доступно"):
            self.assertNotIn(words.normalize(text), words.AVAILABLE)
        self.assertNotIn(words.normalize("已领取"), words.CLAIM)

    def test_skip_unknown_and_inactive(self):
        for boxes in (
            [],
            [label("领取", 1769, 1169), label("10/50", 803, 1056)],
            [label("购买", 2190, 810), label("可领取", 2000, 850)],
            [label("选择角色", 1750, 840), label("奖励预览", 570, 1228)],
            [label("签到领取奖励", 2358, 450), label("已领取", 1530, 853)],
            [label("签到领取奖励", 2358, 450), label("未解锁", 1530, 853)],
        ):
            task = _Task()
            task.clock = Mock()
            task.clock.timer.return_value.expired.side_effect = [False, False, True]
            task.ocr.return_value = boxes
            self.assertTrue(task._visit())
            task.operate_click.assert_not_called()

    def test_sign_in_rechecks_and_verifies(self):
        button = label("可领取", 1530, 853)
        page = [label("签到领取奖励", 2358, 450), button]
        done = label("已领取", 1530, 853)
        for check, after, clicks, success in (
            ([done], [], 0, True),
            ([button], [done], 1, True),
            ([button], [button], 1, False),
        ):
            task = _Task()
            task.ocr.side_effect = [page, check, after]
            self.assertEqual(task._visit(), success)
            self.assertEqual(task.operate_click.call_count, clicks)

    def test_only_matching_completed_row_can_claim(self):
        for status, progress, y in (
            ("前往", "1/1", 365),
            ("已完成", "1/1", 365),
            ("进行中", "56/100", 365),
            ("购买领取", "1/1", 365),
            ("领取", "0/1", 365),
            ("领取", "0/0", 365),
            ("领取", "1/1", 564),
            ("领取", "10/50", 365),
        ):
            task = _Task()
            task.ocr.return_value = [label(status, 2254, 326), label(progress, 1417, y)]
            self.assertTrue(task._scan_tasks())
            task.operate_click.assert_not_called()

    def test_reward_popup_retries_only_while_visible(self):
        for closes_after, success, presses in ((0, False, 0), (2, True, 2), (4, False, 3)):
            with self.subTest(closes_after=closes_after):
                task = _Task()
                task.has_reward_popup = lambda: task.send_key.call_count < closes_after
                self.assertEqual(task.close_reward_popup(), success)
                self.assertEqual(
                    [c.args[0] for c in task.send_key.call_args_list], ["esc"] * presses
                )

    def test_reward_popup_disappears_between_timeout_and_retry(self):
        task = _Task()
        task.has_reward_popup = Mock(return_value=True)

        def refresh():
            if task.wait_until.called:
                task.has_reward_popup.return_value = False

        task.next_frame.side_effect = refresh
        self.assertTrue(task.close_reward_popup())
        self.assertEqual(task.send_key.call_count, 1)

    def test_scroll_claim_and_dismiss_verified_popup(self):
        task = _Task()
        task.scroll_and_is_end.side_effect = [False, True]
        button = label("领取", 2254, 326)
        done = label("已完成", 2254, 326)
        task.ocr.side_effect = [
            [label("前往", 2254, 326)],
            [button, label("１ ／ １", 1417, 365)],
            [button],
            [label("每日登录1次", 1500, 298), label("1/1", 1417, 365)],
            [done],
            [done],
        ]
        task.has_reward_popup = lambda: task.operate_click.called and not task.send_key.called
        self.assertTrue(task._scan_tasks())
        self.assertEqual(task.operate_click.call_count, 1)
        self.assertIs(task.operate_click.call_args.args[0], button)
        self.assertEqual(task.send_key.call_args.args[0], "esc")

    def test_dismissed_popup_does_not_confirm_unchanged_sign_in(self):
        task = _Task()
        button = label("可领取", 1530, 853)
        page = [label("签到领取奖励", 2358, 450), button]
        task.ocr.side_effect = lambda left, *args, **kwargs: page if left < 0.5 else [button]
        task.has_reward_popup = lambda: task.operate_click.called and not task.send_key.called
        self.assertFalse(task._visit())
        self.assertEqual(task.operate_click.call_count, 1)

    def test_skip_incomplete_row_and_refresh_after_claim(self):
        task = _Task()
        button = label("Claim", 2254, 524)
        page = [
            label("Claim", 2254, 326),
            label("1/10", 1417, 365),
            button,
            label("10/10", 1417, 564),
        ]
        done = [label("Complete", 2254, 524)]
        row = [label("Complete ten quests", 1500, 498), page[-1]]
        task.ocr.side_effect = [page, [button], row, done, done]
        self.assertTrue(task._scan_tasks())
        self.assertEqual(task.operate_click.call_count, 1)
        self.assertIs(task.operate_click.call_args.args[0], button)

    def test_claims_follow_reordered_tasks_without_popup(self):
        task = _Task()
        task.poll_frames(2)
        claim = label("领取", 2253, 328)
        go = label("前往", 2253, 328)
        first = [label("每日登录1次", 1500, 299), label("1/1", 1417, 365)]
        second = [label("领取1次营业收益", 1560, 299), label("1/1", 1417, 365)]
        third = [label("完成1次兔子洞", 1560, 299), label("0/1", 1417, 365)]
        task.ocr.side_effect = [
            [claim, *first],
            [claim],
            first,
            [claim],
            second,
            [claim],
            second,
            [claim, *second],
            [claim],
            second,
            [go],
            third,
            [go],
            third,
            [go, *third],
        ]
        self.assertTrue(task._scan_tasks())
        self.assertEqual(
            [call.args[0] for call in task.operate_click.call_args_list], [claim, claim]
        )
        task.send_key.assert_not_called()

    def test_fresh_row_must_still_be_complete_before_click(self):
        claim = label("领取", 2253, 328)
        title = label("每日登录", 1500, 299)
        progress = label("1/1", 1417, 365)
        for row in ([title], [progress], [title, label("0/1", 1417, 365)]):
            task = _Task()
            task.ocr.side_effect = [[claim, title, progress], [claim], row]
            self.assertTrue(task._scan_tasks())
            task.operate_click.assert_not_called()

    def test_same_title_next_stage_can_be_claimed(self):
        task = _Task()
        task.poll_frames(2)
        claim = label("领取", 2253, 328)
        title = label("每日登录", 1500, 299)
        first = [title, label("1/1", 1417, 365)]
        second = [title, label("2/2", 1417, 365)]
        done = [label("已完成", 2253, 328)]
        task.ocr.side_effect = [
            [claim, *first],
            [claim],
            first,
            [claim],
            second,
            [claim],
            second[::-1],
            [claim, *second],
            [claim],
            second,
            done,
            done,
        ]
        self.assertTrue(task._scan_tasks())
        self.assertEqual(task.operate_click.call_count, 2)

    def test_only_consecutive_matching_replacements_confirm_claim(self):
        claim = label("领取", 2253, 328)
        progress = label("1/1", 1417, 365)
        original = [label("每日登录", 1500, 299), progress]
        other = [label("每日登灵", 1500, 299), progress]
        split = [label("登录", 1560, 299), progress, label("每日", 1440, 299)]
        partial = [other[0], label("0/1", 1417, 365)]
        for readings in (
            [original[::-1], split, split],
            [partial, partial],
            [other, [label("每日登绿", 1500, 299), progress], other],
            [other, original, other],
            [other, [progress], other],
            [other, [other[0]], other],
        ):
            with self.subTest(readings=readings):
                task = _Task()
                task.poll_frames(len(readings))
                task.ocr.side_effect = [[claim], original] + [
                    boxes for row in readings for boxes in ([claim], row)
                ]
                self.assertFalse(task._claim(claim, task_row=True))
                self.assertEqual(task.operate_click.call_count, 1)

    def test_unchanged_claim_does_not_retry(self):
        task = _Task()
        claim = label("领取", 2253, 328)
        row = [label("每日登录1次", 1500, 299), label("1/1", 1417, 365)]
        task.ocr.side_effect = [[claim, *row], [claim], row, [claim], row]
        self.assertFalse(task._scan_tasks())
        self.assertEqual(task.operate_click.call_count, 1)

    def test_target_reward_requires_single_claim_and_verified_popup(self):
        target = label("目标奖励", 576, 1228)
        rewards = label("同行奖励", 1644, 87)
        quests = label("同行任务", 1944, 87)
        claim = label("领取", 2294, 1346)
        priced = [claim, label("100", 2170, 1346)]
        for buttons, fresh, popup, remaining, clicked, success in (
            ([], [], False, [], False, True),
            ([label("购买领取", 2294, 1346)], [], False, [], False, True),
            (priced, priced, False, [], False, True),
            ([claim], priced, False, [], False, True),
            ([claim], [claim], False, [], True, False),
            ([claim], [claim], True, [claim], True, False),
            ([claim], [claim], True, [label("K", 2287, 1342)], True, True),
        ):
            with self.subTest(buttons=buttons, fresh=fresh, popup=popup, remaining=remaining):
                task = _Task()
                task._limited_panel = Mock(side_effect=[False, True])
                task.ocr.side_effect = [[rewards, quests], [], [], buttons, fresh, remaining]
                task.has_reward_popup = lambda: popup and not task.send_key.called
                self.assertEqual(task._visit_target(target), success)
                clicks = [c.args[0] for c in task.operate_click.call_args_list]
                self.assertIn(rewards, clicks)
                self.assertEqual(clicks.count(claim), int(clicked))

    def test_waits_for_late_reward_shortcut_and_skips_unknown_target_screen(self):
        task = _Task()
        task._limited_panel = Mock(side_effect=[False, True])
        target = label("目标奖励", 576, 1228)
        title = label("25天13小时", 2344, 364)
        task.ocr.side_effect = [
            [],
            [],
            [title],
            [title],
            [title, label("奖励预览", 2402, 998)],
            [title, label("奖励预览", 2306, 998)],
            [target],
            [label("选择角色", 1945, 86)],
        ]
        self.assertTrue(task._visit())
        self.assertEqual(task.operate_click.call_count, 1)
        self.assertIs(task.operate_click.call_args.args[0], target)
        self.assertEqual(task.send_key.call_args.args[0], "esc")

    def test_settled_labels_end_wait_despite_changing_background(self):
        task = _Task()
        task.ocr.side_effect = [
            [label("当前进度", 2402, 885), label("NEW", 650, 760)],
            [label("当前进度", 2403, 884), label("OFFLINE", 900, 940)],
        ]
        self.assertTrue(task._visit())
        task.operate_click.assert_not_called()

    def test_sign_in_description_alone_does_not_end_wait(self):
        task = _Task()
        title = label("签到领取奖励", 2358, 450)
        button = label("可领取", 1530, 853)
        task.ocr.side_effect = [[title], [title, button], [button], [label("已领取", 1530, 853)]]
        self.assertTrue(task._visit())
        self.assertEqual(task.operate_click.call_count, 1)
        self.assertIs(task.operate_click.call_args.args[0], button)

    def test_stop_propagates(self):
        task = _Task()
        task.ocr.side_effect = TaskDisabledException()
        with self.assertRaises(TaskDisabledException):
            task._scan_tasks()
        task.operate_click.assert_not_called()
