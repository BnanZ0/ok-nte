from pathlib import Path

import cv2
from ok import (
    Box,
    CannotFindException,
    TaskDisabledException,
    WaitFailedException,
)

from src.Labels import Labels
from src.tasks.BaseStaminaTask import BaseStaminaTask


class DailyClaimTask(BaseStaminaTask):
    CONF_CLAIM_MAIL = "邮件"
    CONF_CLAIM_ACTIVITY = "活跃度奖励"
    CONF_CLAIM_BATTLE_PASS = "环期任务奖励"
    ACTIVITY_TEMPLATE_DIR = (
        Path(__file__).resolve().parents[3] / "assets" / "templates" / "daily_activity"
    )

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
            return self.do_run()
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

    def find_activity_template(self, frame, name, bounds, threshold=0.85):
        template = cv2.imread(str(self.ACTIVITY_TEMPLATE_DIR / name), cv2.IMREAD_COLOR)
        if frame is None or template is None:
            self.log_info(f"活跃度识别: 模板或画面缺失, template={name}")
            return None
        height, width = frame.shape[:2]
        x1, y1, x2, y2 = (
            round(bounds[0] * width),
            round(bounds[1] * height),
            round(bounds[2] * width),
            round(bounds[3] * height),
        )
        roi = frame[y1:y2, x1:x2]
        scale = height / 1080.0
        template = cv2.resize(
            template,
            None,
            fx=scale,
            fy=scale,
            interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR,
        )
        th, tw = template.shape[:2]
        if th > roi.shape[0] or tw > roi.shape[1]:
            self.log_info(f"活跃度识别: 模板大于检测区域, template={name}")
            return None
        _, score, _, point = cv2.minMaxLoc(cv2.matchTemplate(roi, template, cv2.TM_CCOEFF_NORMED))
        self.log_info(
            f"活跃度识别: template={name}, confidence={score:.3f}, threshold={threshold:.2f}"
        )
        if score < threshold:
            return None
        return Box(x1 + point[0], y1 + point[1], tw, th, confidence=score, name=name)

    ACTIVITY_TIMEOUT = 12.0
    ACTIVITY_POLL_INTERVAL = 0.2

    def claim_activity_rewards(self):
        self.log_info("正在领取活跃度奖励")
        self.open_f1_activity()
        self.operate(lambda: self.scroll(0.2379, 0.7285, 200), block=True)
        timer = self.clock.timer(timeout=self.ACTIVITY_TIMEOUT)
        mission_point = None
        reward_clicked = False
        next_escape = 0.0
        last_frame = None
        status = "等待首帧"
        attempts = 0
        while not timer.expired():
            if attempts:
                self.sleep(min(self.ACTIVITY_POLL_INTERVAL, timer.remaining()))
                if timer.expired():
                    break
            attempts += 1
            frame = self.executor.next_frame(time_out=min(0.5, timer.remaining()))
            if frame is None:
                status = "未获取到新画面"
                continue
            last_frame = frame
            popup = self.find_activity_template(
                frame, "activity_reward_popup.png", (0.35, 0.30, 0.65, 0.60)
            )
            if popup:
                status = "等待获得物品弹窗关闭"
                if timer.elapsed() >= next_escape and not timer.expired():
                    self.log_info("检测到获得物品弹窗, 发送 Esc")
                    self.send_key("esc")
                    next_escape = timer.elapsed() + 1.0
                continue
            # 动画遮罩下仍可能匹配到面板图标, 必须用同一帧核实数字和五档标记。
            if not self.find_one(Labels.f1_activity_panel, frame=frame):
                status = "等待活跃度面板"
                continue
            if mission_point is None and not reward_clicked:
                button = self.find_activity_template(
                    frame, "activity_claim_text.png", (0.14, 0.70, 0.90, 0.84)
                )
                if button and not timer.expired():
                    mission_point = button.center()
                    self._click_activity_card(frame, button, mission_point)
                    status = "已点击任务卡, 等待活跃度更新"
                    continue
            if timer.expired():
                status = "面板识别超时"
                break
            activity = self.ocr_daily_activity(frame=frame)
            if timer.expired():
                status = f"活跃度识别超时, OCR={activity!r}"
                break
            if activity != self.DAILY_ACTIVITY_REQUIREMENT:
                status = f"活跃度未确认 100, OCR={activity!r}"
                continue
            if not reward_clicked:
                target = self.get_activity_reward_box(frame=frame)
                if target and not timer.expired():
                    result = self.operate_click(target, name="activity_reward_box")
                    reward_clicked = True
                    self.log_info(f"一次领取全部档位, 目标={target}, 点击调用返回={result!r}")
                    if mission_point is not None:
                        self.save_activity_diagnostic(
                            "activity_click_after", frame=frame, click_point=mission_point
                        )
                    status = "已点击宝箱, 等待领奖结果"
                    continue
            claimed = self._activity_claimed_markers(frame)
            status = f"活跃度 100, 五档已领取标记={claimed}"
            if all(claimed) and not timer.expired():
                self.log_info(f"{status}, 验收通过, 用时={timer.elapsed():.2f}s")
                return True

        self.log_error(
            f"活跃度领奖超时, 用时={timer.elapsed():.2f}s, 检查={attempts}次, "
            f"任务卡已点击={mission_point is not None}, 宝箱已点击={reward_clicked}, {status}"
        )
        if last_frame is not None:
            self.save_activity_diagnostic("activity_claim_timeout", frame=last_frame)
        return False

    def _click_activity_card(self, frame, button, point):
        self.log_info(f"任务卡领取: 一次领取, 实际点击像素坐标={point}")
        before = frame.copy()
        try:
            result = self.operate_click(*point, name="activity_mission_template")
            self.log_info(f"任务卡领取: 点击调用返回={result!r}, 等待画面变化")
        finally:
            self.save_activity_diagnostic(
                "activity_click_before", frame=before, click_point=point, target=button
            )

    def _activity_claimed_markers(self, frame):
        reward_box = self.get_box_by_name(Labels.box_f1_activity_reward)
        claimed = []
        for index in range(5):
            left = reward_box.x + round(reward_box.width * index / 5)
            right = reward_box.x + round(reward_box.width * (index + 1) / 5)
            slot = Box(left, reward_box.y, right - left, reward_box.height)
            marker = self.find_one(Labels.f1_activity_claimed, box=slot, frame=frame)
            claimed.append(bool(marker))
        return claimed

    def save_activity_diagnostic(self, name, frame=None, click_point=None, target=None):
        try:
            image = self.frame.copy() if frame is None else frame.copy()
            if target is not None:
                cv2.rectangle(
                    image,
                    (target.x, target.y),
                    (target.x + target.width, target.y + target.height),
                    (0, 255, 255),
                    2,
                )
            if click_point is not None:
                cv2.drawMarker(image, click_point, (0, 0, 255), cv2.MARKER_CROSS, 36, 3)
                cv2.circle(image, click_point, 14, (0, 0, 255), 2)
            height, width = image.shape[:2]
            panel = image[
                round(height * 0.15) : round(height * 0.85),
                round(width * 0.12) : round(width * 0.93),
            ].copy()
            self.screenshot(name, frame=panel)
            self.log_info(f"活跃度诊断已保存面板裁剪截图: {name}")
        except TaskDisabledException:
            raise
        except Exception as error:
            self.log_info(f"活跃度诊断截图保存失败: {error!r}")

    def get_activity_reward_box(self, *, frame=None):
        if frame is None:
            frame = self.frame
        if frame is None:
            self.log_info("活跃度宝箱诊断: 无可用画面")
            return None
        height, width = frame.shape[:2]
        hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
        positions = (646, 901, 1141, 1381, 1624)
        matches = []
        for index, base_x in enumerate(positions):
            x1, x2 = round(base_x * width / 1920), round((base_x + 48) * width / 1920)
            y1, y2 = round(244 * height / 1080), round(296 * height / 1080)
            roi = hsv[y1:y2, x1:x2]
            if roi.size == 0:
                self.log_info(f"活跃度宝箱诊断: {(index + 1) * 20} 档检测区域为空")
                continue
            mask = cv2.inRange(roi, (100, 120, 150), (125, 255, 255))
            ratio = cv2.countNonZero(mask) / (roi.shape[0] * roi.shape[1])
            self.log_info(f"活跃度宝箱诊断: {(index + 1) * 20} 档蓝色比例={ratio:.3f}")
            if ratio >= 0.10:
                matches.append(
                    Box(
                        x1,
                        y1,
                        x2 - x1,
                        y2 - y1,
                        confidence=ratio,
                        name=f"activity_reward_{(index + 1) * 20}",
                    )
                )
        if matches:
            self.draw_boxes(boxes=matches[0])
            return matches[0]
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
