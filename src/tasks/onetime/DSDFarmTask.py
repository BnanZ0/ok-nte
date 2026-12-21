from statistics import median

from ok import TaskDisabledException

from src.combat.BaseCombatTask import BaseCombatTask
from src.Labels import Labels
from src.tasks.BaseNTETask import Box
from src.tasks.NTEOneTimeTask import NTEOneTimeTask
from src.ui.icons import task_icon
from src.utils import html_format as html

INST = html.join(
    html.line(
        "手动传送到目标篝火后, "
        f"{html.inline('不要转动视角', '#FF5555', bold=True)}, 直接开始任务。",
    ),
    html.gap(),
    html.line("巧克力火山-底层最左边的篝火", bold=True),
    html.line("火山有两层, 请选择<b>底层</b>地图最左边的篝火。", indent=1),
    html.line("这个篝火只有二周目以后才能到达, 推荐在这里刷到 100 级。", indent=1),
    html.line('<a href="https://b23.tv/qsEVcDO">跟跑视频</a>', indent=1),
    html.gap(),
    html.line("赤龙古堡-龙之高塔室外篝火", bold=True),
    html.line("龙之高塔只有两个篝火, 目标是室外旁边有棵树的篝火。", indent=1),
    html.line("推荐三周目才来这里, 主要目的是刷纽扣。", indent=1),
    html.gap(),
    html.line("赤龙古堡-残丝长巷篝火", bold=True),
    html.line("残丝长巷附近只有三个篝火, 目标是唯一在室内的篝火。", indent=1),
    html.line("推荐三周目才来这里, 主要目的是刷纽扣。", indent=1),
)

EN_INST = html.join(
    html.line(
        "Manually teleport to the target checkpoint. "
        f"{html.inline('Do not rotate the camera', '#FF5555', bold=True)}. "
        "Start the task immediately.",
    ),
    html.gap(),
    html.line(
        "Chocolate Volcano — Leftmost checkpoint on the bottom layer",
        bold=True,
    ),
    html.line(
        "The volcano has two layers. Choose the leftmost checkpoint on the <b>bottom layer</b>.",
        indent=1,
    ),
    html.line(
        "This checkpoint is only accessible in New Game+ (NG+). "
        "Recommended for grinding to Lv.100.",
        indent=1,
    ),
    html.line('<a href="https://b23.tv/qsEVcDO">Video Guide</a>', indent=1),
    html.gap(),
    html.line("Red Dragon Castle — Dragon Tower outdoor checkpoint", bold=True),
    html.line(
        "There are only two checkpoints in the Dragon Tower. "
        "Choose the outdoor one next to a tree.",
        indent=1,
    ),
    html.line("Recommended for NG++ (3rd playthrough), mainly for farming Buttons.", indent=1),
    html.gap(),
    html.line("Red Dragon Castle — Silken Alley checkpoint", bold=True),
    html.line(
        "There are only three checkpoints near Silken Alley. Choose the only indoor one.",
        indent=1,
    ),
    html.line("Recommended for NG++ (3rd playthrough), mainly for farming Buttons.", indent=1),
)


class DSDFarmTask(NTEOneTimeTask, BaseCombatTask):
    # 2560x1440 下五位数血量的分隔符相对模板右移约 31px。
    _HEALTH_SLASH_VARIANCE = 0.025
    # 不同场景的队员编号相对模板右移约 21~36px (2560x1440)。
    _CHAR_TEXT_VARIANCE = 0.016

    CONF_LOCATION = "位置"
    CONF_USE_ULT = "使用终结技"
    CONF_DONT_SWITCH = "战斗时不切人"
    CONF_MAX_COMBAT_TIME = "战斗时长上限"
    CONF_WAIT_FULL_DURATION = "战斗后等待至时长上限"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.group_name = "活动"
        self.group_icon = task_icon("activity")
        self.name = "九百九十九夜"
        self.icon = task_icon("999_night")
        self.description = "挂机刷经验"
        self.instructions = (INST, EN_INST)
        self.locations = [
            "巧克力火山-底层最左边的篝火",
            "赤龙古堡-龙之高塔室外篝火",
            "赤龙古堡-残丝长巷篝火",
        ]
        self.add_rounds_config()
        self.default_config.update(
            {
                self.CONF_LOCATION: self.locations[0],
                self.CONF_USE_ULT: True,
                self.CONF_DONT_SWITCH: False,
                self.CONF_MAX_COMBAT_TIME: 1200,
                self.CONF_WAIT_FULL_DURATION: False,
            }
        )

        self.config_type.update(
            {
                self.CONF_LOCATION: {
                    "type": "drop_down",
                    "options": self.locations,
                },
            }
        )
        self.combat_detect_policy.miss_required = 3
        self.combat_detect_policy.uncertain_seconds = 2
        self.do_teleport_on_spot = False
        self.team_dead = False

    @property
    def interac_box(self):
        # 1440p 下篝火交互图标右缘为 1630, 默认搜索框只到 1618。
        box = super().interac_box
        return box.copy(width_offset=round(box.width * 0.25))

    def _resolve_char_ui_offset(self, offsets):
        # 至少两个编号一致才跟随右移, 其余场景沿用默认布局。
        if len(offsets) >= 2:
            dx = round(median(offsets))
            agreeing = sum(abs(x - dx) <= self.width * 0.002 for x in offsets)
            if dx > self.width * 0.005 and agreeing > len(offsets) / 2:
                return dx
        return super()._resolve_char_ui_offset(offsets)

    def get_box_by_name(self, name):
        box = super().get_box_by_name(name)
        # 999 的 E/Q 与队伍栏一起向右移动。高亮和冷却数字必须使用相同的区域。
        if name in (Labels.box_skill, Labels.box_ultimate) and self._char_ui_offset > 0:
            return box.copy(x_offset=self._char_ui_offset)
        return box

    def run(self):
        self.sleep_check_skip.all = True
        super().run()
        try:
            self.do_run()
        except TaskDisabledException:
            pass
        except Exception as e:
            self.log_error("DSDFarmTask Error", e)
        finally:
            self.sleep_check_skip.all = True

    def do_run(self):
        self.do_teleport_on_spot = False
        self.deside_map_zoom()
        self.start_rounds()
        while self.begin_round():
            self.wait_until(
                self.find_interac,
                time_out=10,
                raise_if_not_found=True,
            )
            self.wait_until(
                lambda: not self.is_in_team(),
                pre_action=lambda: self.send_interac(handle_claim=False),
                time_out=10,
                raise_if_not_found=True,
            )
            self.sleep(2)
            self.refresh_monster()
            self.ensure_main()
            if self.do_teleport_on_spot:
                self.sleep(0.5)
                self.teleport_on_spot(zoom=None)
                self.ensure_main()
            self.deside_action()
            self.next_frame()
            self.add_success()
        self.finish_rounds()

    def sleep_check(self):
        super().sleep_check()
        if self.check_monthly_card():
            self.handle_monthly_card()

    def refresh_monster(self):
        box = self.box_of_screen(0.470, 0.869, 0.534, 0.928)
        if not self.run_and_check_changed(
            lambda: self.operate_click(0.057, 0.218),
            snap_box=box,
            check_box=box.scale(1.1, 1.1),
            after_sleep=0.5,
        ):
            return

        def click_no_remind():
            box = self.wait_until(
                lambda: self.find_one(Labels.no_remind_today, horizontal_variance=0.1), time_out=3
            )
            self.operate_click(box, after_sleep=0.5)

        self.wait_click_confirm(
            range=(0.650, 0.611, 0.707, 0.708),
            on_found=click_no_remind,
            time_out=3,
        )

    def deside_map_zoom(self):
        location = self.config.get(self.CONF_LOCATION, None)
        if location == self.locations[0]:
            self.map_zoom(zoom="max")
        elif location == self.locations[1]:
            self.map_zoom(zoom="mid")
        elif location == self.locations[2]:
            self.map_zoom(zoom="mid")

    def deside_action(self):
        self.do_teleport_on_spot = False
        location = self.config.get(self.CONF_LOCATION, None)

        if location == self.locations[0]:
            self.location_0()
        elif location == self.locations[1]:
            self.location_1()
        elif location == self.locations[2]:
            self.location_2()

    def location_0(self):
        if self.walk_until_combat(run=True, delay=1):
            self.deside_combat_action()
        self.sleep(0.5)
        self.ensure_teleport(lambda: self.teleport_to_nearest_bonfire())

    def location_1(self):
        self.send_key_down("w")
        self.sleep(0.37)
        self.send_key_down("lshift")
        self.sleep(0.12)
        self.send_key_up("lshift")
        self.sleep(4.11)
        self.send_key_up("w")
        self.sleep(0.51)
        self.send_key_down("s")
        self.sleep(0.40)
        self.send_key_up("s")
        self.sleep(0.18)
        self.send_key_down("d")
        self.sleep(0.36)
        self.send_key_down("w")
        self.sleep(0.5)
        for _ in range(5):
            self.send_key_down("d")
            self.sleep(0.5)
            self.send_key_up("d")
            self.sleep(0.8)
        self.sleep(2)
        self.send_key_up("w")
        if self.wait_until(self.in_combat, time_out=10):
            self.deside_combat_action()
        self.sleep(0.5)
        box = self.box_of_screen(0.498, 0.102, 0.931, 0.827)
        self.ensure_teleport(lambda: self.teleport_to_top_bonfire(box))

    def location_2(self):
        self.send_key_down("w")
        self.sleep(0.20)
        self.send_key("lshift")
        self.sleep(2.80)
        self.send_key_down("a")
        self.sleep(0.10)
        self.send_key_up("w")
        self.sleep(2.10)
        self.send_key_up("a")
        if self.wait_until(self.in_combat, time_out=10):
            self.deside_combat_action()
        self.sleep(0.5)
        box = self.box_of_screen(0.410, 0.234, 0.560, 0.556)
        self.do_teleport_on_spot = True
        self.ensure_teleport(lambda: self.teleport_to_top_bonfire(box))

    def ensure_teleport(self, fun):
        origin_fun = None
        if self.team_dead:
            origin_fun = fun

            def teleport_on_spot_without_zoom():
                return self.teleport_on_spot(zoom=None)

            fun = teleport_on_spot_without_zoom
        switch = False
        while True:
            if fun():
                return True
            self.ensure_main()
            self.sleep(0.5)
            key = "w" if switch else "s"
            self.send_key(key, down_time=3)
            switch = not switch
            if origin_fun:
                fun = origin_fun

    def deside_combat_action(self):
        max_combat_time = self.config.get(self.CONF_MAX_COMBAT_TIME, 1200)

        session = self.combat_session
        session.switch_enabled = not self.config.get(self.CONF_DONT_SWITCH, False)
        session.use_ultimate = self.config.get(self.CONF_USE_ULT, True)
        start_combat = self.clock.now()
        self.combat_once(max_combat_time=max_combat_time)
        self.team_dead = False
        while not self.is_in_team():
            self.team_dead = True
            self.operate_click(0.501, 0.777, after_sleep=0.5)
            self.send_key("esc", after_sleep=2)
            self.next_frame()
        if self.team_dead:
            return
        if self.config.get(self.CONF_WAIT_FULL_DURATION):
            remaining_time = max_combat_time - (self.clock.now() - start_combat)
            if remaining_time > 0:
                self.log_info(f"战斗提前结束, 原地等待 {remaining_time:.1f} 秒以补齐时长上限。")
                self.sleep(remaining_time)

    def map_zoom(self, zoom="max"):
        self.ensure_main()
        self.open_map(zoom=None)
        if zoom == "max":
            self.operate_click(0.050, 0.378)
        elif zoom == "mid":
            self.operate_click(0.050, 0.527)
        self.sleep(1)
        self.ensure_main()

    def teleport_to_nearest_bonfire(self, threshold=0.7, time_out=10):
        self.ensure_main()
        self.open_map(zoom=None)
        to_find = [Labels.bonfire_teleport]
        template_boxes = [self.get_box_by_name(label) for label in to_find]
        max_template_size = max(
            max(template_box.width, template_box.height) for template_box in template_boxes
        )
        step = max(max_template_size, self.width_of_screen(0.02), 1)
        center_x = self.width_of_screen(0.5)
        center_y = self.height_of_screen(0.5)
        max_radius = max(self.width, self.height)

        def find_teleport():
            radius = step
            while radius <= max_radius:
                x = max(0, center_x - radius)
                y = max(0, center_y - radius)
                to_x = min(self.width, center_x + radius)
                to_y = min(self.height, center_y + radius)
                box = Box(x=x, y=y, to_x=to_x, to_y=to_y, name="nearest_map_teleport")
                teleport = self.find_best_match_in_box(box, to_find, threshold=threshold)
                if teleport:
                    return teleport
                radius += step

        teleport = self.wait_until(find_teleport, time_out=time_out, raise_if_not_found=True)
        self.log_info(f"found nearest map teleport {teleport}")
        self.operate_click(teleport, action_name="click_nearest_map_teleport")
        self.sleep(0.5)
        return self.click_traval_button(raise_if_not_found=False)

    def teleport_to_bonfire(self, box: Box = None, threshold=0.7, order=1):
        self.ensure_main()
        self.open_map(zoom=None)
        if not box:
            box = self.pos.screen.main_viewport.to_box()

        teleports = self.find_feature(Labels.bonfire_teleport, box=box, threshold=threshold)
        if not teleports:
            return False

        self.log_info(f"found map teleports {teleports}")

        center_box = self.pos.screen.center.to_box()
        teleports.sort(key=lambda tp: tp.center_distance(center_box))

        if len(teleports) >= order:
            teleport = teleports[order - 1]
        else:
            teleport = teleports[-1]

        self.operate_click(teleport, action_name="click_map_teleport")
        self.sleep(0.5)
        return self.click_traval_button(raise_if_not_found=False)

    def teleport_to_top_bonfire(self, box: Box, threshold=0.7):
        self.ensure_main()
        self.open_map(zoom=None)

        teleports = self.find_feature(Labels.bonfire_teleport, box=box, threshold=threshold)
        if not teleports:
            return False

        self.log_info(f"found map teleports {teleports}")

        teleport = min(teleports, key=lambda teleport: teleport.y)
        self.operate_click(teleport, action_name="click_map_teleport")
        self.sleep(0.5)
        return self.click_traval_button(raise_if_not_found=False)
