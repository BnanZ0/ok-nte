import re
import unicodedata
from collections.abc import Callable
from datetime import date, datetime, timedelta

from ok import (
    Box,
    CannotFindException,
    TaskDisabledException,
    WaitFailedException,
    og,
)

from src.combat.BaseCombatTask import BaseCombatTask, TeamSurvivalStatus
from src.tasks.BaseStaminaTask import BaseStaminaTask
from src.ui.icons import task_icon
from src.utils.game_templates import WEEKLYBOSS_ITEM


class AnomalyPilgrimage(BaseStaminaTask, BaseCombatTask):
    """Cycle weekly targets within the reward and stamina budgets."""

    TASK_NAME = "异象巡礼"
    CONF_OVERRIDE = "根据培养目标接管异象巡礼"
    CONF_TARGET = "目标"
    CONF_START_DATE = "轮换起始日期"
    CONF_DAILY_START_DAY = "每周开始运行日"
    WEEKDAYS = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")
    WEEKLY_REWARD_LIMIT = 3
    STAMINA_COST = 60
    MAX_ENTRY_ATTEMPTS = 4
    MAX_TARGET_RETRIES = 3
    MAX_LIST_SCROLLS = 20
    SCROLL_STEP = 12
    SCROLL_SETTLE_TIME = 0.3
    MATCH_THRESHOLD = 0.7
    REMAINING_ATTEMPTS_BOX = (0.409, 0.206, 0.700, 0.254)
    CHALLENGE_CONFIRM_BOX = (0.879, 0.860, 0.941, 0.953)
    TEAM_CONFIRM_BOX = (0.341, 0.883, 0.407, 0.973)
    REWARD_CLAIM_BOX = (0.438, 0.615, 0.595, 0.685)
    WIPE_RETRY_BOX = (0.591, 0.700, 0.685, 0.790)
    WIPE_EXIT_BOX = (0.415, 0.700, 0.503, 0.790)
    REWARD_RETRY_BOX = (0.620, 0.825, 0.750, 0.905)
    REWARD_EXIT_BOX = (0.380, 0.825, 0.499, 0.905)
    REMAINING_ATTEMPTS_RE = re.compile(r"(?<![\d.+-])([0-3])\s*/\s*3(?![\d.])")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = self.TASK_NAME
        self.description = "按目标清单顺序进行异象巡礼"
        self.icon = task_icon("anomaly_pil")
        self.group_name = "体力本"
        self.group_icon = task_icon("stam")
        self.setup_config(self)

    @classmethod
    def setup_config(cls, instance: "BaseCombatTask", daily=False):
        instance.default_config.update({cls.CONF_TARGET: []})
        instance.config_type.update(
            {
                cls.CONF_TARGET: {
                    "options_available": list(WEEKLYBOSS_ITEM.list_names()),
                    "allow_duplication": True,
                },
            }
        )
        instance.config_description.update(
            {cls.CONF_TARGET: "按清单顺序循环, 末项后回到首项; 重复选择表示重复挑战同一目标"}
        )
        if daily:
            instance.default_config.update(
                {cls.CONF_DAILY_START_DAY: "周五", cls.CONF_START_DATE: ""}
            )
            instance.config_type.update(
                {cls.CONF_DAILY_START_DAY: {"type": "drop_down", "options": cls.WEEKDAYS}}
            )
            instance.config_description.update(
                {
                    cls.CONF_DAILY_START_DAY: "仅在所选星期至周日运行, 本周更早的日期会跳过。",
                    cls.CONF_START_DATE: (
                        "可选, 格式 YYYY-MM-DD。起始日期所在周为第一周, 每逢周一按清单推进3项。"
                        "本周已领取次数也计入进度。"
                        "留空则每次从清单首项开始循环。"
                    ),
                }
            )

    def run(self):
        super().run()
        try:
            self.do_run()
        except TaskDisabledException:
            raise
        except Exception as error:
            self.log_error("异象巡礼任务失败", error)
            raise

    def do_run(self) -> bool | None:
        """Run the affordable queue and count only confirmed reward claims."""
        today = datetime.now().astimezone().date()
        start_day = self.config.get(self.CONF_DAILY_START_DAY)
        if start_day is not None and today.weekday() < self.WEEKDAYS.index(start_day):
            return None
        try:
            targets = self.resolve_targets()
            offset = self.rotation_offset(today)
            self.info_set("完成次数", 0)
            self.info_set("失败目标", [])
            completed_count = 0
            failed_targets: list[str] = []
            queue: list[str] | None = None
            remaining = 0
            routine = getattr(self.config, "routine_task", None)
            provider = None
            if routine is not None and getattr(self.config, "task_id", None) == "anomaly_pilgrimage":
                try:
                    provider = routine.pilgrimage_provider()
                except TaskDisabledException:
                    raise
                except Exception as error:
                    self.log_warning(f"获取巡礼目标提供者失败, 保留原轮换: {error}")
            slot_checked = False

            def enter_target_full() -> None:
                nonlocal queue, remaining, slot_checked
                self.open_target_list()
                if queue is None:
                    remaining, queue = self.plan_target_queue(targets, offset)
                if queue and provider is not None and not slot_checked:
                    # The provider may leave the list to inspect the guide. Entry retries
                    # must reuse this slot without scanning again or advancing rotation.
                    slot_checked = True
                    original = queue[0]
                    try:
                        choice = provider()
                        if choice is not None:
                            target, gap = choice
                            if (
                                not isinstance(target, str)
                                or target not in WEEKLYBOSS_ITEM.list_names()
                                or type(gap) is not int
                                or gap <= 0
                            ):
                                raise ValueError("无效的周本目标或缺口")
                            if target in failed_targets:
                                self.log_warning("培养目标已挑战失败, 保留原轮换")
                            else:
                                queue[0] = target
                                self.log_warning(
                                    f"异象巡礼接管: {original} → {target}, 缺 {gap}, "
                                    f"本周剩余 {remaining - completed_count} 次, 消耗共享领奖次数"
                                )
                    except TaskDisabledException:
                        raise
                    except Exception as error:
                        self.log_warning(f"培养材料读取失败, 保留原轮换 {original}: {error}")
                    self.open_target_list()
                if queue:
                    target = queue[0]
                    self.info_set(self.CONF_TARGET, target)
                    self.enter_target_from_list(target)

            while queue is None or queue:
                if not self.retry_full_entry(enter_target_full):
                    return False
                if not queue:
                    self.log_info("巡礼剩余次数或体力不足, 停止任务")
                    return None
                target = queue.pop(0)
                slot_checked = False
                if not self.run_target(target):
                    failed_targets.append(target)
                    self.info_set("失败目标", list(failed_targets))
                    queue = [pending for pending in queue if pending != target]
                    self.log_warning(f"巡礼目标重试耗尽, 本轮跳过该目标: {target}")
                else:
                    completed_count += 1
                    self.info_set("完成次数", completed_count)
                    self.info_set("本周剩余次数", remaining - completed_count)
                    self.info_set("消耗体力", completed_count * self.STAMINA_COST)
                if not self.exit_target():
                    return False
            if failed_targets:
                self.log_warning("异象巡礼目标清单已处理, 部分目标挑战失败")
            else:
                self.log_info("异象巡礼目标清单已完成")
            return not failed_targets
        finally:
            if og.my_app is not None:
                og.my_app.release_openvino_model("general")

    def open_target_list(self) -> None:
        self.ensure_main(check_exit=True)
        self.open_f1_domain()
        self.operate_click(*self.pos.panels.f1.domain.pilgrimage, after_sleep=1.5)

    def plan_target_queue(self, targets: list[str], offset: int | None) -> tuple[int, list[str]]:
        remaining = self.read_remaining_attempts()
        stamina = self.get_stamina()
        if stamina < 0:
            raise CannotFindException("无法识别巡礼可用体力")
        self.info_set("本周剩余次数", remaining)
        limit = min(remaining, stamina // self.STAMINA_COST)
        self.info_set("计划挑战次数", limit)
        self.info_set("消耗体力", 0)
        start = 0 if offset is None else offset + self.WEEKLY_REWARD_LIMIT - remaining
        return remaining, [targets[(start + index) % len(targets)] for index in range(limit)]

    def retry_full_entry(self, enter: Callable[[], None]) -> bool:
        for attempt in range(1, self.MAX_ENTRY_ATTEMPTS + 1):
            try:
                enter()
                return True
            except (CannotFindException, WaitFailedException) as error:
                self.log_warning(f"巡礼进入流程失败 ({attempt}/{self.MAX_ENTRY_ATTEMPTS}): {error}")
        self.log_warning("未能进入巡礼关卡, 停止任务")
        return False

    def enter_target_from_list(self, target: str) -> None:
        """Travel to the selected target and confirm entry into the arena."""
        match = self.find_pilgrimage_target(target)
        _, y = match.center()
        x, _ = self.pos.panels.f1.domain.goto
        self.operate_click(x, y / self.height, after_sleep=0.5)
        self.click_traval_button()
        self.wait_in_team(time_out=300)
        self.open_anomaly_entrance()
        self.wait_click_confirm(range=self.CHALLENGE_CONFIRM_BOX)
        self.wait_click_confirm(range=self.TEAM_CONFIRM_BOX)
        self.wait_in_team(time_out=300)

    def run_target(self, target: str) -> bool:
        """Use one retry budget for combat and reward confirmation."""
        combat_won = False
        for retry in range(self.MAX_TARGET_RETRIES + 1):
            self.info_set("重新挑战次数", retry)
            if not combat_won:
                if retry:
                    self.log_info(f"重新挑战巡礼目标 {retry}/{self.MAX_TARGET_RETRIES}: {target}")
                    self.retry_target()
                if self.fight_target_once() is TeamSurvivalStatus.WIPED:
                    continue
                combat_won = True
            if self.claim_target_reward():
                return True
            self.log_warning(f"未能确认巡礼领奖成功: {target}")
        return False

    def fight_target_once(self) -> TeamSurvivalStatus:
        """Walk to the encounter, verify combat began and let the combat helper take over."""
        self.walk_until_combat(direction="w", raise_if_not_found=True)
        return self.combat_once(wait_combat_time=60)

    def claim_target_reward(self) -> bool:
        """Verify the result screen before attempting another claim."""

        claim_box = self.box_of_screen(*self.REWARD_CLAIM_BOX, hcenter=True)
        exit_box = self.box_of_screen(*self.REWARD_EXIT_BOX, hcenter=True)
        retry_box = self.box_of_screen(*self.REWARD_RETRY_BOX, hcenter=True)

        def reward_confirmed():
            return self.find_confirm(box=exit_box) and self.find_confirm(box=retry_box)

        if reward_confirmed():
            return True
        if not self.find_confirm(box=claim_box):
            self.rotate_and_find(
                find=self.find_boss_claim, interrupt=self.find_interac, count=8, recenter_delay=0.05
            )
            self.walk_to_box(
                find_function=self.find_boss_claim, end_condition=self.find_interac, x_threshold=0.1
            )
            self.send_interac(handle_claim=False)
            if not self.wait_until(lambda: self.find_confirm(box=claim_box), time_out=5):
                return False
        self.wait_click_confirm(range=self.REWARD_CLAIM_BOX, raise_if_not_found=False)
        return bool(self.wait_until(reward_confirmed, time_out=20, settle_time=0.5))

    def retry_target(self) -> None:
        """Restart a wiped team in the same arena, without leaving the encounter."""
        self.wait_click_confirm(range=self.WIPE_RETRY_BOX, time_out=30)
        self.wait_in_team(time_out=300, settle_time=1)

    def exit_target(self) -> bool:
        """Exit the encounter and recover the team at the nearest map teleport."""
        wipe_box = self.box_of_screen(*self.WIPE_EXIT_BOX, hcenter=True)
        reward_box = self.box_of_screen(*self.REWARD_EXIT_BOX, hcenter=True)
        button = self.wait_until(
            lambda: self.find_confirm(box=wipe_box) or self.find_confirm(box=reward_box),
            time_out=30,
            settle_time=0.5,
        )
        if button:
            self.wait_click_confirm(range=button)
            self.wait_in_team(time_out=300, settle_time=1)
        elif not self.exit_anomaly():
            return False
        self.click_nearest_map_teleport()
        self.wait_in_team(time_out=300, settle_time=1)
        return True

    def read_remaining_attempts(self) -> int:
        """Wait for a readable counter in the current page."""
        box = self.box_of_screen(
            *self.REMAINING_ATTEMPTS_BOX, name="pilgrimage_remaining_attempts", hcenter=True
        )

        def find_counter():
            results = self.ocr(box=box, match=None) or []
            remaining = self.parse_remaining_attempts(" ".join(result.name for result in results))
            # A tuple keeps a valid zero truthy for wait_until.
            return (remaining,) if remaining is not None else None

        result = self.wait_until(find_counter, time_out=3, settle_time=0)
        if result is None:
            raise CannotFindException("无法识别巡礼剩余次数")
        return result[0]

    def find_pilgrimage_target(self, target: str) -> Box:
        """Match before scrolling and check the last view too."""
        return self.find_domain_target(WEEKLYBOSS_ITEM, target, label="巡礼")

    def find_boss_claim(self):
        return self.openvino_detect(
            model="general",
            label="boss_claim",
            sync=True,
            box=self.pos.screen.main_viewport.to_box(),
            threshold=0.5,
            mask_regions=[(0.020, 0.017, 0.145, 0.240)],
        )

    def get_target_list_box(self) -> Box:
        """Keep icon matching within the authored material search region."""
        return self.pos.panels.f1.domain.search_area.to_box()

    def scroll_target_list(self, box: Box, count: int) -> bool:
        """Return whether the list stopped moving, using the existing UI helper."""
        x, y = self.pos.panels.f1.domain.scroll_area.to_box().center()
        return self.scroll_and_is_end(
            x,
            y,
            count,
            snap_box=box,
            check_box=box,
            after_sleep=self.SCROLL_SETTLE_TIME,
        )

    def reset_target_list(self, box: Box) -> None:
        """Start each search at the top, even after returning from another boss."""
        for _ in range(self.MAX_LIST_SCROLLS):
            if self.scroll_target_list(box, self.SCROLL_STEP):
                return
        raise CannotFindException("无法将巡礼列表滚动到顶部")

    def resolve_targets(self) -> list[str]:
        """Validate the complete queue without discarding duplicates or entries."""
        names = WEEKLYBOSS_ITEM.list_names()
        if not names:
            raise ValueError("没有可用的巡礼素材, 请检查资源是否完整")
        targets = self.config.get(self.CONF_TARGET, [])
        if not isinstance(targets, list) or not targets:
            raise ValueError("请至少选择1项巡礼目标")
        if any(not isinstance(target, str) or target not in names for target in targets):
            raise ValueError("巡礼目标包含无效选项, 请重新选择")
        return list(targets)

    def rotation_offset(self, today: date) -> int | None:
        """Advance three queue positions at each Monday after the starting week."""
        value = self.config.get(self.CONF_START_DATE, "").strip()
        if not value:
            return None
        try:
            start = date.fromisoformat(value)
        except ValueError:
            raise ValueError("轮换起始日期格式错误, 请使用 YYYY-MM-DD") from None
        if start > today:
            raise ValueError("轮换起始日期不能晚于当前日期")
        start_monday = start - timedelta(days=start.weekday())
        return ((today - start_monday).days // 7) * self.WEEKLY_REWARD_LIMIT

    @staticmethod
    def parse_remaining_attempts(text: str) -> int | None:
        """Accept an unambiguous n/3 counter, including spacing and full-width text."""
        normalized = unicodedata.normalize("NFKC", text)
        counts = {
            int(match.group(1))
            for match in AnomalyPilgrimage.REMAINING_ATTEMPTS_RE.finditer(normalized)
        }
        return counts.pop() if len(counts) == 1 else None
