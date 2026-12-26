import cv2
import numpy as np
from ok import Box, CannotFindException, TaskDisabledException
from ok.util.config import Config

from src.combat.BaseCombatTask import BaseCombatTask, TeamSurvivalStatus
from src.Labels import Labels
from src.tasks.BaseNTETask import BaseNTETask
from src.tasks.BaseStaminaTask import BaseStaminaTask
from src.ui.icons import task_icon
from src.utils.game_templates import WORLDBOSS_ITEM


class _KeepRewardDungeonError(RuntimeError):
    pass


class AnomalyHunter(BaseStaminaTask, BaseCombatTask):
    # --- 配置项键名 ---
    CONF_HUNTER_TARGET = "追猎目标"
    CONF_KEEP_DUNGEON = "领奖失败时留在副本"

    # --- 追猎目标选项 ---
    TARGET_CHARGING_KNIGHT_SPARK_PLUG = "Charging Knight Spark Plug"
    TARGET_COLORFUL_TICKET_STUB = "Colorful Ticket Stub"

    LEGACY_TARGET_MAP = {
        "音霸魔王": "Water Moon Pick",
        "无首铁驭": TARGET_CHARGING_KNIGHT_SPARK_PLUG,
        "塞润尼缇": "Confessional Flower Seed",
        "黑之书": "A Page from Delusion's Shore",
        "海囚": "Tear of the Sea",
        "围巢鸟": "Nest Guard Fragment",
        "斑蝶": TARGET_COLORFUL_TICKET_STUB,
    }

    WALK_METHOD = {
        TARGET_CHARGING_KNIGHT_SPARK_PLUG: [["w", 0.5], ["w", "d"]],
        TARGET_COLORFUL_TICKET_STUB: [["s"]],
    }

    DEFAULT_TREASURE_FEATURES = [
        Labels.boss_treasure,
    ]
    BOSS_TREASURE_THRESHOLD = 0.7
    BOSS_TREASURE_ONCE_SEARCH_TIME = 2
    BOSS_TREASURE_WALK_TIMEOUT = 15

    TASK_COST = 60
    MAX_CONSECUTIVE_FAILURES = 3
    MAX_LIST_SCROLLS = 20
    SCROLL_STEP = 20
    SCROLL_SETTLE_TIME = 0.3
    MATCH_THRESHOLD = 0.8

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "异象追猎"
        self.description = "自动进行异象追猎任务"
        self.icon = task_icon("anomaly_hunt")
        self.group_name = "体力本"
        self.group_icon = task_icon("stam")
        self.setup_config(self)

    @classmethod
    def setup_config(cls, instance: "BaseNTETask", daily=False):
        """初始化异象追猎配置。"""
        if daily:
            cls.setup_daily_stamina_config(instance, reward_cost=cls.TASK_COST)

        options = list(WORLDBOSS_ITEM.list_names())
        instance.default_config[cls.CONF_HUNTER_TARGET] = options[0] if options else ""
        instance.config_type[cls.CONF_HUNTER_TARGET] = {
            "type": "drop_down",
            "options": options,
        }
        if not daily:
            instance.add_claim_reward_count_config()
            instance.default_config[cls.CONF_KEEP_DUNGEON] = False
            instance.config_description[cls.CONF_KEEP_DUNGEON] = "领奖失败时停留在副本并通知"

    @classmethod
    def migrate_target(cls, target: str | None) -> str | None:
        replacement = cls.LEGACY_TARGET_MAP.get(target) if isinstance(target, str) else None
        if replacement is not None and replacement in WORLDBOSS_ITEM.list_names():
            return replacement
        return target

    def load_config(self):
        target_key = self.CONF_HUNTER_TARGET

        # Validate the mapped target during loading so Config keeps the old value until we save it.
        def validate_saved_value(key, value):
            if key == target_key:
                value = self.migrate_target(value)
            return self.validate(key, value)

        config = Config(
            self.__class__.__name__, self.default_config, validator=validate_saved_value
        )
        config.validator = self.validate
        config[target_key] = self.migrate_target(config[target_key])
        self.config = config

    def run(self):
        super().run()
        exit_anomaly = True
        try:
            self.do_run()
        except _KeepRewardDungeonError:
            exit_anomaly = False
            raise
        finally:
            if exit_anomaly:
                self.exit_anomaly()

    def do_run(self) -> bool | None:
        target = self.normalize_target(self.config.get(self.CONF_HUNTER_TARGET))
        self.info_set("追猎目标", target)
        self.log_info(f"开始异象追猎任务: {target}")

        self.ensure_main()
        stamina_target = self.resolve_stamina_target()
        if stamina_target == 0:
            return None

        self.open_hunter_page()

        self.sleep(0.5)

        stamina = self.get_stamina()

        if stamina < self.TASK_COST:
            self.log_warning("体力不足，退出异象追猎任务", notify=True)
            return False

        stamina_units = stamina // self.TASK_COST
        if stamina_target is not None:
            target_units = (stamina_target + self.TASK_COST - 1) // self.TASK_COST
            stamina_units = min(stamina_units, target_units)
            self.info_set("体力消耗目标", stamina_target)
        reward_count = self.config.get(self.CONF_CLAIM_REWARD_COUNT, 0)
        if reward_count > 0:
            stamina_units = min(stamina_units, reward_count)

        if stamina_units <= 0:
            self.log_warning("没有可执行的异象追猎目标，退出任务", notify=True)
            return False

        self.info_set("计划次数", stamina_units)
        success_count = 0
        failed_count = 0
        consecutive_failures = 0
        attempt_count = 0
        ret = True
        while success_count < stamina_units:
            attempt_count += 1
            self.info_set("当前目标", target)
            self.info_set("当前次数", f"{success_count + 1} / {stamina_units}")
            self.info_set("尝试次数", attempt_count)
            self.log_info(f"准备挑战异象追猎目标: {target}")

            self.start_hunter_attempt(target, reopen_page=attempt_count > 1)
            self.wait_in_team(settle_time=0.25)
            self.sleep(1)

            if self.do_combat_and_claim():
                success_count += 1
                consecutive_failures = 0
            else:
                failed_count += 1
                consecutive_failures += 1
                self.log_warning(
                    f"异象追猎连续失败 {consecutive_failures}/{self.MAX_CONSECUTIVE_FAILURES}"
                )

            self.exit_anomaly()

            if consecutive_failures >= self.MAX_CONSECUTIVE_FAILURES:
                self.log_warning("连续失败已达上限，将传送最近的电话亭传送点", notify=True)
                ret = False
                break

        self.log_info("异象追猎任务完成，尝试传送到最近的电话亭")
        self.sleep(0.5)
        self.click_nearest_map_teleport()
        self.sleep(0.5)
        self.ensure_main()
        self.log_warning(
            f"异象追猎执行结果: 成功次数: {success_count},"
            f"失败次数: {failed_count}，共计消耗体力: {success_count * self.TASK_COST}"
        )
        return ret

    def start_hunter_attempt(self, target: str, reopen_page=False):
        if reopen_page:
            self.open_hunter_page()
        self.travel_to_hunter_target(target)
        self.enter_hunter(target)

    def open_hunter_page(self):
        self.ensure_main(check_exit=True)
        self.log_info("打开F1面板并切换至异象追猎页签")
        self.open_f1_domain()
        self.operate_click(*self.pos.panels.f1.domain.hunter, after_sleep=1.5)

    def normalize_target(self, target: str | None) -> str:
        names = WORLDBOSS_ITEM.list_names()
        if not names:
            raise ValueError("没有可用的追猎素材, 请检查资源是否完整")
        if target is None:
            return names[0]
        if target not in names:
            self.log_warning(f"未知追猎目标: {target}, 默认执行: {names[0]}")
            return names[0]
        return target

    def get_target_list_box(self) -> Box:
        """Keep icon matching within the worldboss material search region."""
        return self.pos.panels.f1.hunter.search_area.to_box()

    def scroll_target_list(self, box: Box, count: int) -> bool:
        """Return whether the list stopped moving, using the existing UI helper."""
        x, y = self.pos.panels.f1.hunter.scroll_area.to_box().center()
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
        raise CannotFindException("无法将追猎列表滚动到顶部")

    def find_hunter_target(self, target: str) -> Box:
        """Match before scrolling and check the last view too."""
        return self.find_domain_target(WORLDBOSS_ITEM, target, label="追猎")

    def travel_to_hunter_target(self, target: str):
        self.log_info(f"正在选择异象追猎目标并前往传送: {target}")
        match = self.find_hunter_target(target)
        _, y = match.center()
        x, _ = self.pos.panels.f1.hunter.goto
        self.operate_click(x, y / self.height, after_sleep=0.5)
        self.click_traval_button()
        self.wait_in_team(time_out=300)

    def enter_hunter(self, target: str):
        self.sleep(3)
        self.walk_until_interac_or_combat(script=self.WALK_METHOD.get(target, ["w"]))
        if self.is_in_team() and self.find_interac():
            self.wait_until(
                lambda: not self.is_in_team(),
                pre_action=lambda: self.send_interac(handle_claim=False),
                time_out=5,
                raise_if_not_found=False,
            )

    def walk_until_interac_or_combat(
        self, script=[["w"]], time_out=10, run=False, raise_if_not_found=False
    ):
        def cond():
            return self.find_interac() or self.in_combat()

        if cond():
            return True
        direction = script[-1]
        ret = False
        try:
            self.middle_click(after_sleep=0.2)
            for step in script[:-1]:
                key = step[0]
                down_time = step[1]
                if isinstance(key, str) and isinstance(down_time, float):
                    self.send_key(key, down_time=down_time)
                    self.sleep(0.1)
            for key in direction:
                self.send_key_down(key)
            if run:
                self.sleep(0.1)
                self.send_key("lshift")
            ret = bool(
                self.wait_until(
                    cond,
                    time_out=time_out,
                    raise_if_not_found=raise_if_not_found,
                )
            )
        finally:
            for key in direction:
                self.send_key_up(key)
        return ret

    def find_boss_treasure(self):
        for feature_name in self.DEFAULT_TREASURE_FEATURES:
            mat = self.get_feature_by_name(feature_name).mat
            mat = cv2.cvtColor(mat, cv2.COLOR_BGR2GRAY)
            mat_h, mat_w = mat.shape[:2]
            start_scale = 1.0
            template = mat
            for scale in np.arange(start_scale, 0.8, -0.1):
                if scale < start_scale:
                    template = cv2.resize(
                        mat,
                        (int(mat_w * scale), int(mat_h * scale)),
                        interpolation=cv2.INTER_NEAREST,
                    )
                if result := self.find_one(
                    feature_name=feature_name,
                    template=template,
                    box=self.pos.screen.main_viewport.to_box(),
                    threshold=self.BOSS_TREASURE_THRESHOLD,
                    frame_processor=lambda frame: cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY),
                ):
                    return result

    def rotate_and_find_treasure(self):
        def find():
            interacs = self.find_interac()
            return interacs[0] if interacs else self.find_boss_treasure()

        return self.rotate_and_find(find, self.is_boss)

    def walk_to_boss_treasure(self):
        if self.rotate_and_find_treasure():
            self.log_warning("前往BOSS宝箱中")
            if self.walk_to_box(
                self.find_boss_treasure,
                time_out=self.BOSS_TREASURE_WALK_TIMEOUT,
                end_condition=self.find_interac,
                y_offset=0.1,
                x_threshold=0.15,
            ):
                return True
            self.log_warning("前往BOSS宝箱超时, 判定为失败")
        return False

    def is_claim_btn_ready(self):
        return self.find_confirm(
            box=self.pos.screen.main_viewport.to_box(),
            threshold=0.7,
        )

    def exit_reward_interaction(self):
        self.send_key("esc")
        self.sleep(1)
        self.operate_click(0.609, 0.659, after_sleep=2)

    def _restore_heading(self, initial_angle: float | None) -> None:
        if initial_angle is None:
            return
        for remaining in range(3, -1, -1):
            current_angle = self.world_angle()
            delta = (
                self._normalize_angle(initial_angle - current_angle)
                if current_angle is not None
                else None
            )
            if delta is not None and abs(delta) <= 45:
                return
            if not remaining:
                break
            if delta is None:
                self.sleep(0.2)
            else:
                key = "s" if abs(delta) > 135 else ("a" if delta > 0 else "d")
                self.send_key(key)
                self.sleep(0.3)
                self.middle_click()
                self.sleep(0.75)
            self.next_frame()
        self.log_warning("未能确认朝向恢复, 继续战斗流程")

    def do_combat_and_claim(self):
        self.log_info("战斗前检查是否有上次未领取的BOSS宝箱")
        initial_angle = self.world_angle()
        if self.rotate_and_find_treasure():
            self.log_info("发现BOSS宝箱, 跳过战斗")
        else:
            self.log_info("未发现BOSS宝箱, 调用战斗模块")
            self._restore_heading(initial_angle)
            if self.walk_until_combat(run=True, delay=1):
                if self.combat_once(retarget_turn=False) is TeamSurvivalStatus.WIPED:
                    self.log_warning("检测到团灭")
                    self.operate_click(0.5008, 0.7757)
                    self.wait_in_team(time_out=60)
                    return False
            else:
                return False

        self.log_info("调用领取BOSS宝箱模块")

        if not self.walk_to_boss_treasure():
            return self._handle_claim_failure()

        self.log_info("正在领取交互中")

        if self.wait_until(
            self.is_claim_btn_ready,
            pre_action=lambda: self.send_interac(handle_claim=False),
            raise_if_not_found=False,
            time_out=5,
        ):
            self.log_info("发现奖励领取页面，领取奖励")
            if self._claim_and_wait_for_team():
                return True
        return self._handle_claim_failure()

    def _claim_and_wait_for_team(self):
        def click_claim():
            self.operate_click(0.609, 0.659, after_sleep=2)

        if self.CONF_STAMINA_TARGET not in self.config:
            return self.wait_until(self.is_in_team, pre_action=click_claim)

        # wait_until runs pre_action every frame. A daily claim may already
        # have spent stamina while the team screen is still loading.
        self.executor.check_enabled()
        if self.exit_is_set():
            raise TaskDisabledException()
        click_claim()
        if not self.wait_until(self.is_in_team):
            self.executor.check_enabled()
            if self.exit_is_set():
                raise TaskDisabledException()
            raise RuntimeError("未确认日常追猎领奖结果, 停止本轮追猎")
        return True

    def _handle_claim_failure(self):
        if not self.config.get(self.CONF_KEEP_DUNGEON):
            return
        raise _KeepRewardDungeonError("领奖失败已留在当前副本, 请确认并手动领取")
