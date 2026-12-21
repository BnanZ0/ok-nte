import unittest
from contextlib import nullcontext
from types import MethodType, SimpleNamespace
from unittest.mock import Mock

from ok import Box

from src.combat.BaseCombatTask import BaseCombatTask, NotInCombatException
from src.Labels import Labels
from src.tasks.mixin.CharUIMixin import CharUIMixin
from src.tasks.onetime.DSDFarmTask import DSDFarmTask


class Test999HudPatch(unittest.TestCase):
    def _char_task(self, width=2560):
        task = SimpleNamespace(width=width)
        task._MAX_HUD_OFFSET_REF = CharUIMixin._MAX_HUD_OFFSET_REF
        task._DEFAULT_CHAR_UI_OFFSET_REF = CharUIMixin._DEFAULT_CHAR_UI_OFFSET_REF
        task._RIGHT_SHIFTED_HUD_MIN_OFFSET_REF = (
            CharUIMixin._RIGHT_SHIFTED_HUD_MIN_OFFSET_REF
        )
        task._shift_char_ui_box = MethodType(CharUIMixin._shift_char_ui_box, task)
        return task

    def test_right_shifted_char_ui_boxes_follow_measured_offset(self):
        task = self._char_task(2560)
        task._char_ui_offset_ref = 21.0
        box = Box(2374, 279, 60, 77, name=Labels.box_char_1)

        self.assertEqual(task._shift_char_ui_box(box).x, 2395)
        expanded = task._shift_char_ui_box(box, expend=True)
        self.assertEqual((expanded.x, expanded.width), (2374, 81))

        task._char_ui_offset_ref = 21.0
        task.width = 1920
        box = Box(1780, 210, 45, 58)
        self.assertEqual(task._shift_char_ui_box(box).x, 1796)

    def test_normal_left_offset_keeps_previous_box_behavior(self):
        task = self._char_task(2560)
        task._char_ui_offset_ref = -9.0
        box = Box(2374, 279, 60, 77)

        self.assertEqual(task._shift_char_ui_box(box).x, 2365)
        expanded = task._shift_char_ui_box(box, expend=True)
        self.assertEqual((expanded.x, expanded.width), (2365, 69))

    def test_measured_char_digit_offset_handles_right_and_left_layouts(self):
        task = self._char_task(2560)
        task._char_ui_offset = False
        task._char_ui_offset_ref = -9.0
        task._hud_right_shift = False
        expected_x = (2501, 2497, 2498, 2499)

        def boxes_for(delta):
            return [Box(x + delta, 300 + i * 176, 16, 20) for i, x in enumerate(expected_x)]

        task._multi_stage_char_match = lambda: boxes_for(21)
        task._get_char_text_box = lambda i: Box(expected_x[i], 300 + i * 176, 16, 20)
        task._update_char_ui_offset = MethodType(CharUIMixin._update_char_ui_offset, task)

        task._update_char_ui_offset()
        self.assertEqual(task._char_ui_offset_ref, 21)
        self.assertTrue(task._char_ui_offset)
        self.assertTrue(task._hud_right_shift)

        task._multi_stage_char_match = lambda: boxes_for(-9)
        task._update_char_ui_offset()
        self.assertEqual(task._char_ui_offset_ref, -9)
        self.assertTrue(task._char_ui_offset)
        self.assertFalse(task._hud_right_shift)

        # Normal screenshots can also sit exactly on the template or a couple
        # of pixels right.  Those layouts must keep the original behavior.
        for delta in (0, 2):
            with self.subTest(normal_delta=delta):
                task._multi_stage_char_match = lambda delta=delta: boxes_for(delta)
        task._update_char_ui_offset()
        self.assertEqual(task._char_ui_offset_ref, -9.0)
        self.assertFalse(task._char_ui_offset)
        self.assertFalse(task._hud_right_shift)

        # A single right-shifted hit is not enough evidence to switch layouts.
        task._multi_stage_char_match = lambda: [boxes_for(21)[0], None, None, None]
        task._update_char_ui_offset()
        self.assertEqual(task._char_ui_offset_ref, -9.0)
        self.assertFalse(task._char_ui_offset)
        self.assertFalse(task._hud_right_shift)

        task._multi_stage_char_match = lambda: [None, None, None, None]
        task._update_char_ui_offset()
        self.assertEqual(task._char_ui_offset_ref, -9.0)
        self.assertFalse(task._char_ui_offset)
        self.assertFalse(task._hud_right_shift)

    def test_only_skill_widgets_use_the_larger_right_hud_shift(self):
        task = SimpleNamespace(width=2560, _char_ui_offset_ref=21.0)
        boxes = {
            Labels.box_skill: Box(2199, 1276, 71, 38),
            Labels.box_ultimate: Box(2381, 1276, 71, 38),
            Labels.box_char_1: Box(2374, 279, 60, 77),
        }
        task.get_box_by_name = lambda name: boxes[name]

        skill = BaseCombatTask.get_combat_ui_box(task, Labels.box_skill, scale=1.5)
        self.assertEqual(skill.x, boxes[Labels.box_skill].scale(1.5).x + 31)
        self.assertEqual(skill.width, round(71 * 1.5))
        ultimate = BaseCombatTask.get_combat_ui_box(task, Labels.box_ultimate)
        self.assertEqual(ultimate.x, 2381 + 31)
        portrait = BaseCombatTask.get_combat_ui_box(task, Labels.box_char_1)
        self.assertEqual(portrait.x, 2374)

        task._char_ui_offset_ref = -9.0
        normal = BaseCombatTask.get_combat_ui_box(task, Labels.box_skill)
        self.assertEqual(normal.x, 2199)

    def _combat_task(self, in_combat_side_effect, wait_in_team=True):
        task = BaseCombatTask.__new__(BaseCombatTask)
        task.last_combat_completed = True
        task.chars = []
        task.info = {}
        task.clock = SimpleNamespace(timer=lambda timeout: SimpleNamespace(expired=lambda: False))
        task.wait_until = Mock(return_value=True)
        task.in_combat = Mock(side_effect=in_combat_side_effect)
        task.begin_combat_session = Mock(return_value=SimpleNamespace())
        task.retarget_turn_policy = lambda enable=True: nullcontext()
        task.get_current_char = Mock(return_value=SimpleNamespace(perform=Mock()))
        task.raise_not_in_combat = Mock(
            side_effect=lambda message: (_ for _ in ()).throw(NotInCombatException(message))
        )
        task.combat_end = Mock()
        task.wait_in_team = Mock(return_value=wait_in_team)
        return task

    def test_combat_once_marks_normal_empty_loop_as_completed(self):
        task = self._combat_task([True, False])
        BaseCombatTask.combat_once(task)
        self.assertTrue(task.last_combat_completed)

    def test_combat_once_accepts_normal_check_combat_exit(self):
        task = self._combat_task([True, NotInCombatException("combat check not in combat")])
        BaseCombatTask.combat_once(task)
        self.assertTrue(task.last_combat_completed)

    def test_combat_once_rejects_aborted_or_unfinished_combat(self):
        for reason in ("too long clicking a ultimate", "Combat maximum duration of 5s reached."):
            with self.subTest(reason=reason):
                task = self._combat_task([True, NotInCombatException(reason)])
                BaseCombatTask.combat_once(task)
                self.assertFalse(task.last_combat_completed)

        task = self._combat_task([True, False], wait_in_team=False)
        BaseCombatTask.combat_once(task)
        self.assertFalse(task.last_combat_completed)

    def test_999_action_returns_false_when_battle_was_not_completed(self):
        task = DSDFarmTask.__new__(DSDFarmTask)
        task.config = {
            task.CONF_USE_ULT: True,
            task.CONF_DONT_SWITCH: False,
            task.CONF_MAX_COMBAT_TIME: 1200,
            task.CONF_WAIT_FULL_DURATION: False,
        }
        task._combat_session = SimpleNamespace(switch_enabled=True, use_ultimate=True)
        task.clock = SimpleNamespace(now=lambda: 0.0)
        task.combat_once = Mock()
        task.last_combat_completed = False
        task.is_in_team = Mock(return_value=True)
        task.team_dead = False
        self.assertFalse(task.deside_combat_action())
        task.last_combat_completed = True
        self.assertTrue(task.deside_combat_action())

    def test_999_round_only_counts_success_after_completed_action(self):
        task = DSDFarmTask.__new__(DSDFarmTask)
        task.do_teleport_on_spot = False
        task.deside_map_zoom = Mock()
        task.start_rounds = Mock()
        task.begin_round = Mock(side_effect=[True, False])
        task.find_interac = Mock(return_value=True)
        task.is_in_team = Mock(return_value=False)
        task.wait_until = Mock(return_value=True)
        task.sleep = Mock()
        task.refresh_monster = Mock()
        task.ensure_main = Mock()
        task.deside_action = Mock(return_value=False)
        task.next_frame = Mock()
        task.add_success = Mock()
        task.add_failed = Mock()
        task.finish_rounds = Mock()

        task.do_run()
        task.add_success.assert_not_called()
        task.add_failed.assert_called_once()

        task.begin_round = Mock(side_effect=[True, False])
        task.deside_action = Mock(return_value=True)
        task.add_success.reset_mock()
        task.add_failed.reset_mock()
        task.do_run()
        task.add_success.assert_called_once()
        task.add_failed.assert_not_called()


if __name__ == "__main__":
    unittest.main()
