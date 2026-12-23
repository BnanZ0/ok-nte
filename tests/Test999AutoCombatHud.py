import unittest

from ok import Box

from src.tasks.mixin.CharUIMixin import CharUIMixin
from src.tasks.onetime.DSDUIOffsetMixin import DSDUIOffsetMixin
from src.tasks.trigger.AutoCombatTask import AutoCombatTask


class _OffsetProbe(DSDUIOffsetMixin, CharUIMixin):
    """Exercise the shared offset logic without starting OK-NTE."""

    width = 2560

    def _get_char_text_box(self, index):
        return Box((2501, 2497, 2498, 2499)[index], 300 + index * 176, 16, 20)

    def _multi_stage_char_match(self):
        return [Box(x, 300 + index * 176, 16, 20) for index, x in enumerate(self.matched_x)]


class Test999AutoCombatHud(unittest.TestCase):
    def test_generic_auto_combat_uses_the_999_hud_offset_mixin(self):
        self.assertTrue(issubclass(AutoCombatTask, DSDUIOffsetMixin))
        self.assertIs(AutoCombatTask.get_box_by_name, DSDUIOffsetMixin.get_box_by_name)
        self.assertIs(
            AutoCombatTask._update_char_ui_offset, DSDUIOffsetMixin._update_char_ui_offset
        )
        self.assertIs(
            AutoCombatTask._shift_char_ui_box, DSDUIOffsetMixin._shift_char_ui_box
        )

    def test_mixin_calibrates_and_resets_on_live_999_layout(self):
        probe = object.__new__(_OffsetProbe)
        probe._hud_offset_x = 0
        probe._char_ui_offset = False

        # 2560x1440 screenshot from 999 Nights measured a 32 px right shift.
        probe.matched_x = (2534, 2529, 2530, 2531)
        probe._update_char_ui_offset()
        self.assertEqual(probe._hud_offset_x, 32)
        source = Box(2374, 279, 60, 77)
        shifted = probe._shift_char_ui_box(source)
        self.assertEqual((shifted.x, shifted.width), (2406, 60))

        # The original layout clears the temporary correction.
        probe.matched_x = (2501, 2497, 2498, 2499)
        probe._update_char_ui_offset()
        self.assertEqual(probe._hud_offset_x, 0)


if __name__ == "__main__":
    unittest.main()
