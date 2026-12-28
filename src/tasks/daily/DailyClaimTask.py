from ok import (
    Box,
    CannotFindException,
    TaskDisabledException,
    WaitFailedException,
    find_color_rectangles,
)

from src import text_white_color
from src.Labels import Labels
from src.tasks.BaseStaminaTask import BaseStaminaTask
from src.utils import image_utils as iu


class DailyClaimTask(BaseStaminaTask):
    CONF_CLAIM_MAIL = "邮件"
    CONF_CLAIM_ACTIVITY = "活跃度奖励"
    CONF_CLAIM_BATTLE_PASS = "环期任务奖励"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "日常领取"
        self.description = "领取每日邮件和奖励"
        self.visible = False
        self.default_config.update(
            {
                self.CONF_CLAIM_MAIL: True,
                self.CONF_CLAIM_ACTIVITY: True,
                self.CONF_CLAIM_BATTLE_PASS: True,
            }
        )

    def run(self):
        super().run()
        try:
            self.do_run()
        except TaskDisabledException:
            raise
        except Exception as e:
            self.log_error("DailyClaimTask error", e)
            raise

    def do_run(self) -> bool:
        results = []
        tasks = {
            self.CONF_CLAIM_MAIL: self.claim_mail,
            self.CONF_CLAIM_ACTIVITY: self.claim_activity_rewards,
            self.CONF_CLAIM_BATTLE_PASS: self.claim_battle_pass_rewards,
        }
        for key, task in tasks.items():
            if not self.config.get(key, True):
                continue
            self.ensure_main(check_exit=True)
            try:
                results.append(task())
            except (CannotFindException, WaitFailedException) as error:
                self.log_error(f"领取失败: {key}", error)
                results.append(False)

        return all(result is not False for result in results)

    def open_mail_panel(self):
        def action():
            self.openESCpanel()
            self.operate_click(*self.pos.panels.esc.mail)
            self.sleep(0.5)
            return self.wait_panel(Labels.mail_panel)

        self.log_info("正在打开邮件面板")
        result = self.retry_on_action(action, self.ensure_main)
        if not result:
            self.log_error("无法找到邮件面板", notify=True)
            raise CannotFindException("can't find mail panel")
        return result

    def claim_mail(self):
        self.log_info("正在领取邮件奖励")
        self.open_mail_panel()
        self.operate_click(0.1289, 0.9299)
        self.sleep(1)
        return True

    def claim_activity_rewards(self):
        self.log_info("正在领取活跃度奖励")
        self.open_f1_activity()
        self.operate(
            lambda: self.scroll(0.2379, 0.7285, 200),
            block=True,
        )
        self.sleep(1)

        if claim := self.find_one(Labels.f1_activity_mission, box=Labels.box_f1_activity_claim):
            self.operate_click(claim)
            self.sleep(2)

        self.ocr_daily_activity()

        if target := self.get_activity_reward_box():
            self.wait_until(
                lambda: not self.find_one(Labels.f1_activity_panel, threshold=0.85),
                pre_action=lambda: self.operate_click(target, interval=2),
            )
            self.sleep(0.5)
            self.wait_until(
                lambda: self.find_one(Labels.f1_activity_panel, threshold=0.85),
                pre_action=lambda: self.operate_click(target, interval=2),
                raise_if_not_found=True,
            )
            self.sleep(0.5)

        if self.find_one(Labels.f1_activity_claimed, box=Labels.box_f1_activity_100):
            return True
        else:
            self.set_daily_failure_reason(
                ("100活跃度奖励未确认领取", "100 activity reward not confirmed")
            )

        return False

    def get_activity_reward_box(self):
        box = self.get_box_by_name(Labels.box_f1_activity_reward)
        mask = iu.binarize_bgr_by_brightness(self.frame, threshold=245, to_bgr=False)
        mask = iu.morphology_mask(mask, kernel_size=7, to_bgr=True)
        reward_boxes: list[Box] = find_color_rectangles(
            mask, color_range=text_white_color, min_width=10, min_height=10, box=box, threshold=0.6
        )
        if reward_boxes:
            target = max(reward_boxes, key=lambda candidate: candidate.x)
            self.draw_boxes(boxes=target)
            return target
        return None

    def claim_battle_pass_rewards(self):
        def action():
            self.openF2panel()
            self.operate_click(*self.pos.panels.f2.mission)
            self.sleep(0.5)
            return self.wait_panel(Labels.f2_mission_panel)

        self.log_info("正在领取环期任务奖励")
        result = self.retry_on_action(action, self.ensure_main)
        if not result:
            self.log_error("无法找到环期任务面板")
            return False
        self.operate_click(0.8777, 0.8187)
        self.sleep(1)
        self.operate_click(0.0570, 0.2333)
        self.sleep(1)
        self.operate_click(0.6934, 0.8229)
        self.sleep(1)
        return True
