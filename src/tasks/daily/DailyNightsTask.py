from ok import TaskDisabledException, WaitFailedException

from src.Labels import Labels
from src.tasks.daily.store.nine_nights import open_nine_nights_event
from src.tasks.onetime.DSDFarmTask import DSDFarmTask


class DailyNightsTask(DSDFarmTask):
    """Daily routine task for timed 999 Nights farming at Silken Alley indoor bonfire."""

    MINUTES = "挂机时长(分钟)"
    _MAX_REVIVE_ATTEMPTS = 15
    _EXIT_WORLD_TEXT = "离开沃伦大陆"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "九百九十九夜 · 日常挂机"
        self.group_name = "日常/周常"
        self.visible = False
        self.supported_languages = ["zh_CN"]
        self.description = "自动从活动前往残丝长巷室内篝火, 计时刷怪后退出(需已解锁三周目残丝长巷)"
        self.instructions = self.description
        self.default_config.clear()
        self.config_type.clear()
        self.config_description.clear()
        self.default_config.update(
            {
                self.MINUTES: 60,
                self.CONF_USE_ULT: False,
                self.CONF_DONT_SWITCH: True,
            }
        )
        self.config_description[self.MINUTES] = "抵达篝火开始计时, 包含每轮刷新、跑图和回传。"
        self._farm_timer = None
        self._in_event = False
        self.fights = 0

    def find_text_at(self, area, word):
        for box in self.ocr(*area):
            if word in box.name.replace(" ", ""):
                return box
        return None

    def text_at(self, area, word):
        return self.find_text_at(area, word) is not None

    def require(self, check, timeout, message):
        result = self.wait_until(check, time_out=timeout, raise_if_not_found=False)
        if not result:
            raise RuntimeError(message)
        return result

    def at_table(self):
        return self.find_interac() and self.text_at((0.59, 0.49, 0.79, 0.60), "九百九十九夜")

    def approach(self):
        if not open_nine_nights_event(self):
            raise RuntimeError("未找到九百九十九夜活动入口")
        self.require(
            lambda: self.find_one(Labels.event_999nights_store)
            and self.text_at((0.73, 0.89, 0.97, 0.98), "前往参与"),
            6,
            "未找到前往参与",
        )
        self.operate_click(0.84, 0.938, after_sleep=2)
        self.require(
            lambda: self.find_traval_button()
            and self.text_at((0.76, 0.05, 0.97, 0.14), "九百九十九夜"),
            10,
            "未定位活动公寓",
        )
        self.click_traval_button()
        self.sleep(2)
        self.require(self.is_in_team, 60, "传送公寓超时")
        self.sleep(0.8)
        self.middle_click(after_sleep=0.65)
        self.send_key("w", down_time=1.55)
        self.sleep(0.2)
        try:
            self.send_key_down("d")
            self.wait_until(self.find_interac, time_out=2.4, raise_if_not_found=False)
        finally:
            self.send_key_up("d")
        self.sleep(0.35)
        return self.at_table()

    def wait_loaded(self):
        self.sleep(3)
        self.require(self.is_in_team, 100, "等待场景载入超时")
        self.sleep(1.2)

    def travel(self):
        self.click_traval_button()
        self.wait_loaded()

    def enter(self):
        if not self.at_table() and not self.approach():
            self.ensure_main()
            if not self.approach():
                raise RuntimeError("未到达九百九十九夜桌游桌")
        self.send_key("f", down_time=0.2, after_sleep=1)
        self.require(
            lambda: self.text_at((0.78, 0.78, 0.95, 0.89), "进入沃伦大陆"),
            8,
            "活动入口未打开",
        )
        self.operate_click(0.86, 0.835)
        self._in_event = True
        self.wait_loaded()

    def label(self, word):
        for box in self.ocr(0.01, 0.01, 0.99, 0.99):
            if word in box.name.replace(" ", "") and box.x > self.width * 0.16:
                return (box.x + box.width / 2) / self.width, (box.y + box.height / 2) / self.height
        raise RuntimeError(f"未找到地图标注 {word}")

    def _drag_map(self, from_x, from_y, to_x, to_y, duration=0.35, steps=16):
        inter = self.executor.interaction
        if not hasattr(inter, "_cursor_sync"):
            self.swipe_relative(from_x, from_y, to_x, to_y, duration=duration)
            return

        import time

        import win32con

        x1, y1 = int(self.width * from_x), int(self.height * from_y)
        x2, y2 = int(self.width * to_x), int(self.height * to_y)

        def _do():
            inter.try_activate()
            ax1, ay1 = inter.capture.get_abs_cords(x1, y1)
            inter._cursor_sync.set_cursor_pos((ax1, ay1))
            time.sleep(0.035)
            pos1 = inter.update_mouse_pos(x1, y1, activate=False)
            inter.post(win32con.WM_LBUTTONDOWN, win32con.MK_LBUTTON, pos1)
            dt = duration / max(steps, 1)
            try:
                for i in range(1, steps + 1):
                    cx = int(x1 + (x2 - x1) * i / steps)
                    cy = int(y1 + (y2 - y1) * i / steps)
                    acx, acy = inter.capture.get_abs_cords(cx, cy)
                    inter._cursor_sync.set_cursor_pos((acx, acy))
                    lp = inter.update_mouse_pos(cx, cy, activate=False)
                    inter.post(win32con.WM_MOUSEMOVE, win32con.MK_LBUTTON, lp)
                    time.sleep(dt)
            finally:
                lp_end = inter.update_mouse_pos(x2, y2, activate=False)
                inter.post(win32con.WM_LBUTTONUP, 0, lp_end)

        inter.operate(_do, block=True, restore_cursor=True)

    def _detect_castle_portal(self):
        try:
            x, y = self.label("赤龙古堡")
        except RuntimeError:
            return None
        return x - 26 / 800, y + 68 / 450

    def _center_castle_portal(self, point):
        tx, ty = point
        for attempt in range(4):
            if 0.12 <= tx <= 0.88 and 0.12 <= ty <= 0.88:
                return tx, ty
            if attempt == 3:
                break
            shift_x = max(-0.35, min(0.35, 0.5 - tx))
            shift_y = max(-0.35, min(0.35, 0.5 - ty))
            self._drag_map(
                0.5 - shift_x / 2,
                0.5 - shift_y / 2,
                0.5 + shift_x / 2,
                0.5 + shift_y / 2,
            )
            self.sleep(0.45)
            self.next_frame()
            updated = self._detect_castle_portal()
            if updated is None:
                return None
            tx, ty = updated
        return None

    def _find_castle_portal(self):
        # Initial check, then blind search: 5 NW drags followed by 7 SE drags
        drags = [None] + [(0.28, 0.28, 0.76, 0.76)] * 5 + [(0.76, 0.76, 0.28, 0.28)] * 7
        for coords in drags:
            if coords is not None:
                self._drag_map(*coords)
                self.sleep(0.45)
                self.next_frame()
            point = self._detect_castle_portal()
            if point is None:
                continue
            centered = self._center_castle_portal(point)
            if centered is not None:
                return centered
        raise RuntimeError("未找到地图标注 赤龙古堡")

    def castle(self):
        self.open_map(zoom="min")
        self.sleep(0.7)
        if self.text_at((0.02, 0.03, 0.17, 0.14), "赤龙古堡"):
            self.ensure_main()
            return
        tx, ty = self._find_castle_portal()
        self.operate_click(tx, ty, after_sleep=0.8)
        self.require(
            lambda: self.text_at((0.79, 0.05, 0.96, 0.14), "赤龙古堡"),
            5,
            "未找到赤龙古堡法阵",
        )
        self.travel()
        if not self.text_at((0.59, 0.49, 0.79, 0.60), "赤龙古堡"):
            self.middle_click(after_sleep=0.6)
            try:
                self.send_key_down("w")
                self.wait_until(
                    lambda: self.text_at((0.59, 0.49, 0.79, 0.60), "赤龙古堡"),
                    time_out=5,
                    raise_if_not_found=False,
                )
            finally:
                self.send_key_up("w")
        self.require(
            lambda: self.text_at((0.59, 0.49, 0.79, 0.60), "赤龙古堡"),
            5,
            "未到达赤龙古堡入口",
        )
        self.send_key("f", down_time=0.2)
        self.wait_loaded()

    def rest(self):
        return self.text_at((0.59, 0.49, 0.79, 0.60), "稍作休息")

    def checkpoint(self):
        self.open_map(zoom="min")
        self.sleep(0.8)
        x, y = self.label("残丝长巷")
        x -= 51 / 800
        y -= 29 / 450
        box = self.box_of_screen(x - 0.023, y - 0.038, x + 0.023, y + 0.038)
        fire = self.find_one(Labels.bonfire_teleport, box=box, threshold=0.7)
        if fire:
            self.operate_click(fire, after_sleep=0.7)
            self.travel()
        else:
            # 角色图标可能正好盖住室内篝火, 先直接点坐标尝试原地传送
            self.operate_click(x, y, after_sleep=0.7)
            if self.wait_until(self.find_traval_button, time_out=2, raise_if_not_found=False):
                self.travel()
            elif abs(x - 0.5) < 0.08 and abs(y - 0.5) < 0.08:
                self.ensure_main()
                if not self.rest():
                    raise RuntimeError("残丝长巷室内篝火不可用")
            else:
                raise RuntimeError("残丝长巷室内篝火不可用")
        self.require(self.rest, 8, "未抵达篝火")
        self.map_zoom("mid")

    def leave(self):
        for _ in range(2):
            self.ensure_main()
            self.send_key("esc", after_sleep=1.3)
            self.require(
                lambda: self.find_text_at((0.01, 0.12, 0.17, 0.22), self._EXIT_WORLD_TEXT),
                6,
                "未找到活动退出菜单",
            )
            # 可点击的菱形退出图标位于「离开沃伦大陆」文字上方, 点击文字本身不会弹出确认框
            self.operate_click(0.085, 0.116, after_sleep=0.8)

            def find_confirmation():
                lines = "".join(box.name for box in self.ocr(0.32, 0.44, 0.68, 0.56))
                return lines if self._EXIT_WORLD_TEXT in lines or "返回沃伦大陆" in lines else None

            lines = self.require(find_confirmation, 5, "未识别退出确认框")
            final = self._EXIT_WORLD_TEXT in lines
            self.operate_click(0.604, 0.66)
            self.wait_loaded()
            if final:
                self.require(self.in_team_and_world, 15, "未回到海特洛市")
                self._in_event = False
                return
        raise RuntimeError("退出活动失败")

    def ensure_teleport(self, fun):
        if self._farm_timer is not None and self._farm_timer.expired():
            return False
        revived = self.team_dead
        self.team_dead = False
        for attempt in range(2):
            # The revived player may already be on a bonfire. Try that once,
            # then restore the requested destination on retry.
            started = (
                self.teleport_on_spot(zoom=None) if revived and attempt == 0 else fun()
            )
            if started and not self.find_traval_button():
                self.wait_loaded()
                return True
            self.ensure_main()
        self.checkpoint()
        return True

    def deside_combat_action(self):
        remaining = self._farm_timer.remaining() if self._farm_timer is not None else 0.0
        if remaining < 1:
            return
        session = self.combat_session
        session.switch_enabled = not self.config[self.CONF_DONT_SWITCH]
        session.use_ultimate = self.config[self.CONF_USE_ULT]
        try:
            self.combat_once(
                wait_combat_time=min(5, remaining),
                max_combat_time=min(1200, remaining),
            )
        except WaitFailedException:
            if remaining <= 5 and self._farm_timer.expired():
                return
            raise
        self.team_dead = False
        revive_attempts = 0
        while not self.is_in_team():
            self.team_dead = True
            revive_attempts += 1
            if revive_attempts > self._MAX_REVIVE_ATTEMPTS:
                raise RuntimeError("队伍全灭后复活超时")
            self.operate_click(0.501, 0.777, after_sleep=0.5)
            self.send_key("esc", after_sleep=2)
            self.next_frame()
        self.fights += 1
        self.info_set("战斗次数", self.fights)

    def _prepare_farm_round(self):
        self.info_set("剩余秒数", round(self._farm_timer.remaining()))
        self.require(self.rest, 10, "找不到篝火交互")
        self.send_key("f", down_time=0.2, after_sleep=1)
        self.require(lambda: not self.is_in_team(), 6, "未打开篝火")
        self.sleep(1)
        self.refresh_monster()
        self.ensure_main()
        if self.do_teleport_on_spot:
            self.ensure_teleport(lambda: self.teleport_on_spot(zoom=None))
        if self.fights and self._farm_timer.remaining() < 8:
            return False
        return not self._farm_timer.expired()

    def farm(self, seconds):
        self._farm_timer = self.clock.timer(timeout=seconds)
        self.fights = 0
        self.team_dead = False
        misses = 0
        self.do_teleport_on_spot = False
        while not self._farm_timer.expired():
            if self.fights and self._farm_timer.remaining() < 8:
                break
            if not self._prepare_farm_round():
                break
            before = self.fights
            try:
                self.location_2()
            finally:
                for key in ("w", "a", "lshift"):
                    self.send_key_up(key)
            if self._farm_timer.expired():
                break
            misses = misses + 1 if self.fights == before else 0
            if misses >= 2:
                raise RuntimeError("连续两轮未进入战斗")
        if not self.fights:
            raise RuntimeError("未检测到战斗")

    def do_run(self):
        self._hud_offset_x = 0
        self._in_event = False
        self.team_dead = False
        leaving = False
        try:
            seconds = int(self.config[self.MINUTES]) * 60
            if seconds <= 0:
                raise ValueError("挂机时长必须大于零")
            self.enter()
            self.castle()
            self.checkpoint()
            self.farm(seconds)
            leaving = True
            self.leave()
        except TaskDisabledException:
            raise
        except Exception as err:
            self.set_daily_failure_reason(str(err))
            self.screenshot("daily_999_failed")
            if self._in_event and not leaving:
                try:
                    self.leave()
                except TaskDisabledException:
                    raise
                except Exception as leave_err:
                    self.log_error(f"异常退出九百九十九夜失败: {leave_err}")
            raise
        return True
