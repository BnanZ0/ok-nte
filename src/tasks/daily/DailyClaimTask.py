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
    ACTIVITY_TIMEOUT = 12.0
    ACTIVITY_POLL_INTERVAL = 0.2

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
        timer = self.clock.timer(timeout=self.ACTIVITY_TIMEOUT)
        popup_box = self.box_of_screen(0.42, 0.22, 0.58, 0.46, name="activity_reward_popup")
        mission_clicked = reward_clicked = False
        next_escape = 0.0
        last_frame = None
        status = "等待活跃度面板"
        for frame in self._activity_frames(timer):
            if frame is None:
                status = "未获取到画面"
                continue
            last_frame = frame
            if self.find_one(Labels.reward_popup, box=popup_box, frame=frame):
                status = "等待获得物品弹窗关闭"
                if timer.elapsed() >= next_escape and not timer.expired():
                    self.send_key("esc")
                    next_escape = timer.elapsed() + 1.0
                continue
            if not self.find_one(Labels.f1_activity_panel, frame=frame):
                status = "等待活跃度面板"
                continue

            # 任务卡和宝箱各点一次即可领取同类奖励, 动画期间只刷新画面。
            if not mission_clicked and not reward_clicked:
                claim = self.find_one(
                    Labels.f1_activity_mission, box=Labels.box_f1_activity_claim, frame=frame
                )
                if claim and not timer.expired():
                    self.operate_click(claim)
                    mission_clicked = True
                    status = "等待任务卡领取结果"
                    continue

            # 领奖动画下仍可能匹配到面板图标, 必须在同一帧确认活跃度和每一档。
            activity = self.ocr_daily_activity(frame=frame)
            status = f"活跃度 OCR={activity!r}"
            if activity != self.DAILY_ACTIVITY_REQUIREMENT or timer.expired():
                continue
            missing = self._unconfirmed_activity_rewards(frame)
            if not missing and not timer.expired():
                self.log_info(f"活跃度 100 且五档均已领取, 用时 {timer.elapsed():.2f}s")
                return True
            status = f"活跃度 100, 未确认档位={missing}"
            if not reward_clicked:
                target = self.get_activity_reward_box(frame=frame)
                if target and not timer.expired():
                    self.operate_click(target)
                    reward_clicked = True

        self.log_error(f"活跃度领奖超时 ({timer.elapsed():.2f}s), {status}")
        if last_frame is not None:
            height, width = last_frame.shape[:2]
            panel = last_frame[
                round(height * 0.15) : round(height * 0.85),
                round(width * 0.12) : round(width * 0.93),
            ]
            self.screenshot("activity_claim_timeout", frame=panel.copy())
        return False

    def _activity_frames(self, timer):
        while not timer.expired():
            frame = self.executor.next_frame(time_out=min(0.5, timer.remaining()))
            if timer.expired():
                break
            yield frame
            if not timer.expired():
                self.sleep(min(self.ACTIVITY_POLL_INTERVAL, timer.remaining()))

    def _unconfirmed_activity_rewards(self, frame) -> list[int]:
        box = self.get_box_by_name(Labels.box_f1_activity_reward)
        missing = []
        for index in range(5):
            left = box.x + round(box.width * index / 5)
            right = box.x + round(box.width * (index + 1) / 5)
            slot = Box(left, box.y, right - left, box.height)
            if not self.find_one(Labels.f1_activity_claimed, box=slot, frame=frame):
                missing.append((index + 1) * 20)
        return missing

    def get_activity_reward_box(self, *, frame=None):
        box = self.get_box_by_name(Labels.box_f1_activity_reward)
        if frame is None:
            frame = self.frame
        mask = iu.binarize_bgr_by_brightness(frame, threshold=245, to_bgr=False)
        mask = iu.morphology_mask(mask, kernel_size=7, to_bgr=True)
        reward_boxes = find_color_rectangles(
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
