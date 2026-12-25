from statistics import median

from ok import Box

from src.Labels import Labels


class DSDUIOffsetMixin:
    """999 夜 HUD 右移的临时补丁, 官方修复后移除本类及 DSDFarmTask 和 AutoCombatTask 的继承。"""

    _HEALTH_SLASH_VARIANCE = 0.025
    _CHAR_TEXT_VARIANCE = 0.016
    _hud_offset_x = 0

    def run(self):
        self._hud_offset_x = 0
        return super().run()

    @property
    def interac_box(self):
        box = super().interac_box
        return box.copy(width_offset=round(box.width * 0.25))

    def _update_char_ui_offset(self):
        matches = super()._update_char_ui_offset()
        offsets = [
            match.x - self._get_char_text_box(i).x
            for i, match in enumerate(matches)
            if match is not None
        ]
        # 遮挡或编号不一致时保留上次校准, 确认恢复正常布局后清零。
        if len(offsets) >= 2:
            dx = round(median(offsets))
            agreeing = sum(abs(x - dx) <= self.width * 0.002 for x in offsets)
            if agreeing > len(offsets) / 2:
                self._hud_offset_x = dx if dx > self.width * 0.005 else 0
        return matches

    def _shift_char_ui_box(self, box: Box, expend=False):
        shifted = super()._shift_char_ui_box(box, expend=expend)
        if self._hud_offset_x:
            shifted.x = box.x + self._hud_offset_x
        return shifted

    def get_char_box(self, index: int):
        if self._hud_offset_x:
            return self._shift_char_ui_box(self.get_box_by_name(f"box_char_{index + 1}"))
        return super().get_char_box(index)

    def get_box_by_name(self, name):
        box = super().get_box_by_name(name)
        # 环合并未随队伍栏等量移动, 底部只修正 E/Q。
        if self._hud_offset_x and name in (Labels.box_skill, Labels.box_ultimate):
            return box.copy(x_offset=self._hud_offset_x)
        return box
