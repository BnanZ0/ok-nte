import re
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING

from ok import Box, CannotFindException, TaskDisabledException

from src.Labels import Labels
from src.tasks.BaseNTETask import BaseNTETask
from src.tasks.NTEOneTimeTask import NTEOneTimeTask
from src.utils import game_filters as gf

if TYPE_CHECKING:
    from src.utils.game_templates import GameTemplateSet


@dataclass(frozen=True)
class DailyActivity:
    used_stamina: int | None
    daily_activity: int | None


class BaseStaminaTask(NTEOneTimeTask, BaseNTETask):
    daily_stamina_config: dict | None = None
    CONF_STAMINA_TARGET = "目标消耗体力"
    CONF_AUTO_RESTORE = "自动恢复体力"
    DAILY_STAMINA_REQUIREMENT = 180
    DAILY_ACTIVITY_REQUIREMENT = 100
    STAMINA_PER_BOTTLE = 60

    def open_f1_activity(self):
        from src.utils import image_utils as iu

        def action():
            self.openF1panel()

            feature = self.get_feature_by_name(Labels.f1_activity).mat
            timer = self.clock.timer(timeout=5)
            invert = False
            while not timer.expired():
                template = iu.binarize_bgr_by_brightness(feature, threshold=20, invert=invert)
                if entry := self.find_one(
                    Labels.f1_activity,
                    template=template,
                    box=self.pos.panels.f1.entry_area.to_box(),
                ):
                    break
                invert = not invert
            else:
                return False

            self.operate_click(entry)
            return self.wait_panel(Labels.f1_activity_panel)

        return self.retry_on_action(
            action=action, reset_action=self.ensure_main, raise_if_failed=True
        )

    def ocr_daily_activity(self) -> int | None:
        activity_re = re.compile(r"(\d+)")
        activity_box = self.box_of_screen(0.184, 0.188, 0.256, 0.255, name="activity", hcenter=True)
        activity = self.ocr(
            box=activity_box, match=activity_re, frame_processor=gf.isolate_dialog_to_black
        )
        daily_activity = None
        if activity and (match := activity_re.search(activity[0].name)):
            daily_activity = int(match.group(1))
            self.log_info(f"ocr found daily activity {daily_activity}")
        else:
            self.log_info("ocr not found daily activity")
        self.info_set("daily activity", daily_activity)
        return daily_activity

    def read_daily_activity(self) -> DailyActivity:
        self.open_f1_activity()
        daily_activity = self.ocr_daily_activity()

        mission_re = re.compile(r"^(\d+)\s*/\s*180$")
        used_stamina = None
        mission_box = self.box_of_screen(0.184, 0.652, 0.781, 0.710, name="mission", hcenter=True)
        for attempt in range(2):
            mission = self.ocr(
                box=mission_box, match=mission_re, frame_processor=gf.isolate_dialog_to_black
            )
            match = next(
                (match for box in mission or () if (match := mission_re.search(box.name.strip()))),
                None,
            )
            if match:
                used_stamina = int(match.group(1))
                self.log_info(f"ocr found used stamina {used_stamina}")
                break
            if attempt == 0:
                self.operate(
                    lambda: self.scroll(0.2379, 0.7285, -42),
                    block=True,
                )
                self.sleep(0.25)

        self.info_set("used stamina", used_stamina)
        if used_stamina is None:
            self.log_info("未识别到今日已消耗体力, 按0计算并跳过恢复")
            used_stamina = 0
        return DailyActivity(used_stamina, daily_activity)

    def find_stamina_icon(self):
        return self.find_one(Labels.stamina_icon, horizontal_variance=0.1)

    def click_interac_with_alt(self, *, after_sleep: float = 1.0) -> bool:
        """Click the topmost visible interactable icon while holding left Alt."""
        interacs = self.find_interac()
        if not interacs:
            return False
        interac = min(interacs, key=lambda x: x.y)

        def merged_action():
            try:
                self.send_key_down("lalt")
                time.sleep(0.1)
                self.click(interac, move=True)
                time.sleep(0.1)
            finally:
                self.send_key_up("lalt")

        self.operate(merged_action, block=True)
        self.sleep(after_sleep)
        return True

    def open_anomaly_entrance(self, direction="w") -> None:
        """Open the nearby challenge panel, raising if it cannot be confirmed."""

        def click_interac():
            self.click_interac_with_alt(after_sleep=1)

        if self.find_stamina_icon():
            return

        self.walk_until_interac(direction=direction, raise_if_not_found=True)
        self.sleep(1)
        self.wait_until(
            lambda: not self.find_interac(),
            post_action=click_interac,
            time_out=10,
            settle_time=0.5,
            raise_if_not_found=True,
        )
        self.wait_until(
            self.find_stamina_icon,
            settle_time=0.5,
            time_out=10,
            raise_if_not_found=True,
        )

    @classmethod
    def daily_activity_complete(cls, activity: DailyActivity) -> bool:
        if (
            activity.used_stamina is not None
            and activity.used_stamina >= cls.DAILY_STAMINA_REQUIREMENT
        ) or (
            activity.daily_activity is not None
            and activity.daily_activity >= cls.DAILY_ACTIVITY_REQUIREMENT
        ):
            return True
        if activity.used_stamina is None or activity.daily_activity is None:
            raise ValueError("无法识别每日体力消耗或活跃度")
        return False

    @classmethod
    def calculate_remaining_stamina(cls, activity: DailyActivity, target: int) -> int:
        if target <= 0 or (activity.used_stamina is not None and activity.used_stamina >= target):
            return 0
        if cls.daily_activity_complete(activity):
            return 0
        assert activity.used_stamina is not None
        return max(0, target - activity.used_stamina)

    def resolve_stamina_target(self) -> int | None:
        """Return the remaining daily target, or None for reward-count mode."""
        if self.daily_stamina_config is None:
            return None
        target = self.daily_stamina_config[self.CONF_STAMINA_TARGET]
        must_use = 0
        if target > 0:
            for attempt in range(1, 4):
                activity = self.read_daily_activity()
                try:
                    must_use = self.calculate_remaining_stamina(activity, target)
                    break
                except ValueError:
                    if attempt == 3:
                        raise
        self.info_set("must use stamina", must_use)
        if must_use == 0:
            self.log_info("体力消耗目标或每日活跃度已达标, 跳过每日体力任务")
        return must_use

    def _bottle_selected(self, bottle: Box) -> bool:
        # Compare the card backgrounds just above the icons in the same frame.
        frame = self.frame
        h = bottle.height
        strip = Box(bottle.x, bottle.y - 0.08 * h, bottle.width, 0.06 * h)
        spacing = round(1.54 * h)
        neighbors = (
            strip.copy(x_offset=offset).crop_frame(frame)[:, :, :3].mean()
            for offset in (-spacing, spacing)
        )
        return strip.crop_frame(frame)[:, :, :3].mean() > max(neighbors) * 1.25

    def _use_stamina_bottles(self, batch: int) -> None:
        bottle = self.wait_until(
            lambda: self.find_one(Labels.stamina_recovery_item_2, threshold=0.85),
            post_action=lambda: self.operate_click(0.9094, 0.0514, after_sleep=2),
            raise_if_not_found=True,
        )
        self.wait_until(
            lambda: self._bottle_selected(bottle),
            post_action=lambda: self.operate_click(bottle, after_sleep=1),
            raise_if_not_found=True,
        )
        for _ in range(batch - 1):
            self.operate_click(0.777, 0.7236, hcenter=True, after_sleep=0.2)

        self.wait_click_confirm(range=(0.562, 0.800, 0.765, 0.905))

    def restore_stamina(self, current: int, required: int) -> int:
        """Stop topping up on failure and keep the last known balance for the reward plan."""

        def on_domain_page():
            return self.find_one(
                Labels.stamina_icon,
                threshold=0.85,
                horizontal_variance=0.1,
                vertical_variance=0.025,
            )

        try:
            while 0 <= current < required:
                missing = required - current
                needed = (missing + self.STAMINA_PER_BOTTLE - 1) // self.STAMINA_PER_BOTTLE
                self._use_stamina_bottles(needed)
                self.wait_until(
                    on_domain_page,
                    post_action=lambda: self.operate_click(0.5, 0.89, after_sleep=2),
                    raise_if_not_found=True,
                )
                balance = self.get_stamina()
                if balance - current < self.STAMINA_PER_BOTTLE:
                    raise CannotFindException("未确认体力恢复")
                current = balance
        except TaskDisabledException:
            raise
        except Exception as error:
            self.log_warning(f"恢复体力失败, 按已有体力继续: {error}")
            self.ensure_main(check_exit=True)
            self.open_f1_domain()
        return current

    def prepare_reward_count(self, target: int | None, cost: int) -> int:
        stamina = self.get_stamina()
        if stamina < 0:
            raise CannotFindException("无法识别当前体力")
        limit = self.config.get(self.CONF_CLAIM_REWARD_COUNT, 0)
        if target is None:
            affordable = stamina // cost
            return min(affordable, limit) if limit > 0 else affordable

        self.info_set("体力消耗目标", target)
        units = (target + cost - 1) // cost
        if limit > 0:
            units = min(units, limit)
        config = self.daily_stamina_config
        spent = self.info_get("used stamina")
        if config and config.get(self.CONF_AUTO_RESTORE, False) and spent is not None:
            daily_remaining = self.DAILY_STAMINA_REQUIREMENT - spent
            required = min(units * cost, daily_remaining)
            if stamina < required and not self.info_get("已尝试恢复体力"):
                # Reopening F1 can fail before the reward plan is saved.
                self.info_set("已尝试恢复体力", True)
                stamina = self.restore_stamina(stamina, required)
        return min(stamina // cost, units)

    def find_domain_target(
        self,
        templates: "GameTemplateSet",
        target: str,
        *,
        label: str = "目标",
    ) -> Box:
        """Match before scrolling and check the last view too using task-specific list settings."""
        prepared = templates.get_template(target, self.height)
        if prepared is None:
            raise ValueError(f"无法读取{label}素材: {target}")
        template, mask = prepared
        mask_function = (lambda _: mask) if mask is not None else None
        box = self.get_target_list_box()
        if template.shape[1] > box.width or template.shape[0] > box.height:
            raise ValueError(f"{label}素材大于列表搜索区域, 请检查尺寸适配: {target}")
        self.reset_target_list(box)
        end_reached = False
        for step in range(self.MAX_LIST_SCROLLS + 1):
            match = self.find_one(
                target,
                template=template,
                box=box,
                threshold=self.MATCH_THRESHOLD,
                mask_function=mask_function,
            )
            if match is not None:
                return match
            if end_reached or step == self.MAX_LIST_SCROLLS:
                break
            end_reached = self.scroll_target_list(box, -self.SCROLL_STEP)
        raise CannotFindException(f"{label}列表中未找到目标: {target}")
