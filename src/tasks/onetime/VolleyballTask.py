from ok import TaskDisabledException

from src.Labels import Labels
from src.tasks.NTEOneTimeTask import NTEOneTimeTask
from src.tasks.RecordTask import RecordTask
from src.tasks.trigger.SkipDialogTask import SkipDialogTask
from src.ui.icons import task_icon
from src.utils import html_format as html

INST = html.join(
    html.line(f"使用前请在游戏内{html.inline('关闭自动扣球', '#FF5555', bold=True)}。"),
    html.gap(),
    html.line(f"<b>自动追球</b> {html.inline('— 默认开启', '#9AA0A6')}"),
    html.line(
        "开启: <b>每局开始会将游戏切到前台</b>调整视角, 全模式自动追球并接传球",
        indent=1,
    ),
    html.line(
        "关闭: 不切前台; 刷经验、自动闯关仍自动接传球, 自动周赛仅自动发球与扣球",
        indent=1,
    ),
    html.gap(),
    html.line(f"<b>刷经验</b> {html.inline('— 进入比赛后开始', '#9AA0A6')}"),
    html.line(
        "局内自动接传球与扣球, 结束后自动点击「重新开始」循环刷经验",
        indent=1,
    ),
    html.gap(),
    html.line(f"<b>自动闯关</b> {html.inline('— 进入比赛后开始', '#9AA0A6')}"),
    html.line(
        "局内自动操作, 结算满 3 星自动点击「下一关」, 未满 3 星则「重新开始」重试",
        indent=1,
    ),
    html.gap(),
    html.line(f"<b>自动周赛</b> {html.inline('— 在选择球员界面开始', '#9AA0A6')}"),
    html.ol(
        f"{html.inline('首次使用请勿事先选择球员', '#FF5555', bold=True)} "
        "(需保留空位以触发录制), 开始后等待弹窗提示, "
        "按指引依次点击球员 1、球员 2 (<b>请勿点击「开始比赛」</b>)",
        "录制完成后将自动开始并推进周赛; 如需更换球员, 可点击配置中的「重置记录」",
    ),
)

EN_INST = html.join(
    html.line(
        f"Please {html.inline('turn off Auto Spike', '#FF5555', bold=True)} "
        "in game before starting."
    ),
    html.gap(),
    html.line(f"<b>Auto Chase</b> {html.inline('— Enabled by default', '#9AA0A6')}"),
    html.line(
        "On: <b>Brings the game to the foreground at the start of each match</b> "
        "to adjust the camera; all modes automatically chase, receive, and pass.",
        indent=1,
    ),
    html.line(
        "Off: Does not switch to foreground; Farm EXP and Auto Challenge still "
        "auto receive/pass, while Auto Weekly Contest only automates serving and spiking.",
        indent=1,
    ),
    html.gap(),
    html.line(f"<b>Farm EXP</b> {html.inline('— Start after entering a match', '#9AA0A6')}"),
    html.line(
        "Automatically receives, passes, and spikes, then clicks [Restart] "
        "after each match to repeat.",
        indent=1,
    ),
    html.gap(),
    html.line(f"<b>Auto Challenge</b> {html.inline('— Start after entering a match', '#9AA0A6')}"),
    html.line(
        "Plays automatically. Clicks [Next] after earning 3 stars or [Restart] to retry.",
        indent=1,
    ),
    html.gap(),
    html.line(
        "<b>Auto Weekly Contest</b> "
        f"{html.inline('— Start on the player selection screen', '#9AA0A6')}"
    ),
    html.ol(
        f"{html.inline('Do not pre-select players on first use', '#FF5555', bold=True)} "
        "(leave slots empty to trigger recording). After starting, wait for the prompt, "
        "then follow the instructions to click Player 1 and Player 2 in order "
        "(<b>do not click [Start Match]</b>)",
        "After recording, the task automatically starts and advances matches. "
        "Use [Reset Record] in settings if you need to re-select players",
    ),
)

RECORD_INS = (
    "记录点击球员的操作，分为两个步骤：\n1. 点击球员1\n2. 点击球员2\n\n※ 请勿点击[开始比赛]"
)

EN_RECORD_INS = (
    "The player click operation is recorded in two steps:\n"
    "1. Click on player 1\n"
    "2. Click on player 2\n\n"
    "※ Do not click [Start Match]"
)

RECORD_NOTIFICATION = (
    "未找到已录制的操作。在可以选择球员时将会出现录制提示\n请按照指引, 仔细完成操作录制。"
)

EN_RECORD_NOTIFICATION = (
    "No recorded action found. A recording prompt will appear when you can select a player.\n"
    "Please follow the instructions carefully to complete the action recording."
)


class VolleyballTask(NTEOneTimeTask, RecordTask):
    CONF_MODE = "模式"
    CONF_AUTO_CHASE = "自动追球"
    MODE_EXP = "刷经验"
    MODE_AUTO = "自动闯关"
    MODE_SUP = "辅助扣发球"
    MODE_WC = "自动周赛"
    MODES = [MODE_EXP, MODE_AUTO, MODE_WC]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "排球之星"
        self.icon = task_icon("vball")
        self.group_name = "都市闲趣"
        self.group_icon = task_icon("city_fun")
        self.default_config.update(
            {
                self.CONF_MODE: self.MODE_EXP,
                self.CONF_AUTO_CHASE: True,
            }
        )
        self.config_description[self.CONF_AUTO_CHASE] = (
            "自动调整视角并移动到落点。关闭后, 刷经验和闯关仍会复读接球/传球, 周赛仅发球和扣球。"
        )
        self.config_type.update(
            {
                self.CONF_MODE: {
                    "type": "drop_down",
                    "options": self.MODES,
                    "sub_configs": {self.MODE_WC: [self.CONF_RESET_RECORD]},
                }
            }
        )
        self.instructions = (INST, EN_INST)
        self.sleep_check_interval = 0.2
        self._wc_next = False
        self.RECORD_NOTIFICATION = (
            RECORD_NOTIFICATION if self.is_chinese() else EN_RECORD_NOTIFICATION
        )

    def show_notification(self):
        if self.config.get(self.CONF_MODE) == self.MODE_WC:
            super().show_notification()

    def run(self):
        super().run()
        try:
            self.do_run()
        except TaskDisabledException:
            raise
        except Exception as e:
            self.log_error("VolleyballTask error", e)
            raise

    def do_run(self):
        return self.auto_play()

    def sleep_check(self):
        super().sleep_check()
        if self.check_monthly_card():
            self.handle_monthly_card()

    def auto_play(self):
        skip_task = self.get_task_by_class(SkipDialogTask)
        self._receive_key = "j"
        in_game = True
        self._player_view_selected = False
        new_match = True
        while True:
            if self.find_exit():
                if new_match and self.auto_chase_enabled():
                    self.sleep(0.5)
                    if not self.prepare_overhead_view():
                        self.log_warning(
                            "Volleyball camera setup failed, continuing landing search"
                        )
                    new_match = False
                    if not self.find_exit():
                        continue

                if not in_game:
                    self._wc_next = False
                    self.log_info("round begin")
                    in_game = True
                    self.wait_until(self.find_exit, settle_time=1, time_out=1.5)
                    if self.is_service():
                        self.log_info("is service")
                        self.send_key("j")
                        self.sleep(2.5)
                        self.send_key("k")
                    else:
                        self.log_info("not service")

                if self.is_spike():
                    self.log_info("in spike")
                    self.wait_until(lambda: not self.is_spike(), time_out=1)
                    self.sleep(0.6)
                    self.send_key("k")

                self.play_once()
            else:
                if in_game:
                    self.log_info("round end")
                in_game = False
                if self.handle_match_end():
                    new_match = True
                skip_task.check_skip()
            self.sleep(0.03 if in_game and self.auto_chase_enabled() else 0.1)

    def auto_chase_enabled(self):
        return self.config.get(self.CONF_MODE) in self.MODES and self.config.get(
            self.CONF_AUTO_CHASE, True
        )

    def play_once(self):
        if self.auto_chase_enabled():
            if self.track_landing():
                return
        elif self.config.get(self.CONF_MODE) not in (self.MODE_EXP, self.MODE_AUTO):
            return
        self.repeat_receive_pass(interval=0.5)

    def repeat_receive_pass(self, interval):
        if self.send_key(self._receive_key, interval=interval, action_name="volleyball_hit"):
            self._receive_key = "k" if self._receive_key == "j" else "j"

    def prepare_overhead_view(self):
        if not self._player_view_selected:
            self._player_view_selected = self.select_player_view()
            if not self._player_view_selected:
                return False
        if not self.move_mouse_relative(0, 4800):
            return False
        self.sleep(0.25)
        return True

    def select_player_view(self):
        # 主控和主控远都有鼠标图标, 先切一次再找无图标的排球视角并切到主控。
        in_ball_view = False
        max_checks = 6
        for step in range(max_checks + 1):
            self.next_frame()
            if not self.find_exit():
                self.log_info("select_player_view not found exit")
                return False
            if step > 0:
                ball_view = not self.find_one(Labels.volleyball_mouse_icon)
                if in_ball_view and not ball_view:
                    return True
                if step == max_checks and not ball_view:
                    return False
                in_ball_view = ball_view
            self.send_key("z", after_sleep=0.5)
        return bool(
            self.wait_until(
                lambda: self.find_exit() and self.find_one(Labels.volleyball_mouse_icon),
                time_out=1,
                settle_time=0,
            )
        )

    def find_landing(self):
        return self.find_one(
            Labels.volleyball_land_mark,
            target_height=360,
            box=self.box_of_screen(0.2, 0, 0.8, 1, hcenter=True),
            threshold=0.78,
        )

    def landing_directions(self, mark):
        # 俯视时角色脚下的绿圈位于屏幕中心, 按落点大小留出停步范围。
        x, y = mark.center()
        dx, dy = x - self.width / 2, y - self.height / 2
        directions = set()
        if abs(dx) > mark.width:
            directions.add("d" if dx > 0 else "a")
        if abs(dy) > mark.height:
            directions.add("s" if dy > 0 else "w")
        return directions

    def track_landing(self):
        mark = self.find_landing()
        if not mark:
            return False

        held = set()
        try:
            while mark:
                directions = self.landing_directions(mark)
                for key in held - directions:
                    self.send_key_up(key)
                    held.remove(key)
                if not directions:
                    self.repeat_receive_pass(interval=0.15)
                    break
                for key in directions - held:
                    self.send_key_down(key)
                    held.add(key)

                # 持续按住仍需移动的方向, 画面中断时及时松键。
                if self.executor.next_frame(time_out=0.15) is None:
                    break
                if not self.find_exit() or self.is_spike():
                    break
                mark = self.find_landing()
        finally:
            # 任务停止后 send_key_up 可能被 executor 的取消检查拦截。
            for key in held:
                self.executor.interaction.send_key_up(key)
        return True

    def handle_match_end(self):
        # 回合切换也会暂时隐藏退出图标, 只有结算或开赛操作才标记下一场。
        match self.config.get(self.CONF_MODE):
            case self.MODE_EXP:
                if box := self.find_one(Labels.volleyball_restart):
                    self.operate_click(box, after_sleep=0.5)
                    return True
            case self.MODE_AUTO:
                if box := self.find_one(Labels.volleyball_restart):
                    self.sleep(1)
                    boxes = self.find_feature(
                        Labels.volleyball_star,
                        box=self.get_box_by_name(Labels.box_volleyball_stars),
                    )
                    if len(boxes) == 3:
                        box = self.find_one(Labels.volleyball_next) or self.find_one(
                            Labels.volleyball_restart
                        )
                if box:
                    self.operate_click(box, after_sleep=0.5)
                    return True
            case self.MODE_WC:
                if box := self.find_one(Labels.volleyball_wc_next):
                    self._wc_next = True
                    self.operate_click(box, after_sleep=0.5)
                    return True
                elif wc_start := self.find_one(
                    Labels.volleyball_wc_start, horizontal_variance=0.05, vertical_variance=0.05
                ):
                    if empty_player := self.find_one(Labels.volleyball_empty_player):
                        self.operate_click(empty_player, after_sleep=1)
                        record_instruction = RECORD_INS if self.is_chinese() else EN_RECORD_INS
                        self.record_or_replay_operations(
                            2, instruction_text=record_instruction, include_scroll=False
                        )
                        self.sleep(1)
                    self.operate_click(wc_start, after_sleep=0.5)
                    return True
                elif self._wc_next:
                    self.click(0.9859, 0.9764, interval=1)
        return False

    def is_service(self):
        from src import text_white_color

        upper = self.box_of_screen(0.947, 0.405, 0.965, 0.419)
        lower = self.box_of_screen(0.947, 0.514, 0.965, 0.530)
        upper_white = self.calculate_color_percentage(text_white_color, upper)
        lower_white = self.calculate_color_percentage(text_white_color, lower)
        return upper_white > lower_white

    def is_spike(self):
        box = self.box_of_screen(0.8562, 0.8500, 0.9137, 0.9243, hcenter=True)
        return self.calculate_color_percentage(spike_bule_color, box) > 0.06


spike_bule_color = {
    "r": (71, 100),
    "g": (155, 175),
    "b": (167, 187),
}
