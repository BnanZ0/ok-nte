import re

from ok import CannotFindException, WaitFailedException

from src.gifts.layout import GIFT_LAYOUT
from src.Labels import Labels
from src.tasks.BaseNTETask import BaseNTETask
from src.tasks.daily.DailyRoutineTask import register_daily_task
from src.tasks.NTEOneTimeTask import NTEOneTimeTask


@register_daily_task("elyms_idle")
class ElymsIdleTask(NTEOneTimeTask, BaseNTETask):
    """Visit Elyms without loading any gift profiles or interacting with inventory."""

    IDLE_SECONDS = 18
    DETAIL_TAB = (0.702, 0.103)
    DETAIL_REWARD_BOX = (0.60, 0.74, 0.78, 0.84)
    DETAIL_REWARD_RE = re.compile(r"羁\s*遇\s*奖\s*励")
    GIFT_TAB = (0.802, 0.124)
    POPUP_CLOSE = (0.500, 0.790)
    NAME_BOX = GIFT_LAYOUT.name_ratio
    COUNTER_BOX = GIFT_LAYOUT.counter_box
    SIDEBAR_BOX = GIFT_LAYOUT.sidebar_box
    SLOT_X = GIFT_LAYOUT.character_slot_x
    SLOT_YS = GIFT_LAYOUT.character_slot_ys
    SCROLL_POINT = (GIFT_LAYOUT.sidebar_scroll_x, GIFT_LAYOUT.sidebar_scroll_y)
    MAX_SCROLLS = 75
    # Match a gift counter, never a prefix of a friendship value like 1510/3500.
    COUNTER_RE = re.compile(r"(?<!\d)[0-3]\s*/\s*3(?!\d)")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "曳尔沐待机"
        self.visible = False
        self.supported_languages = ["zh_CN"]  # The character name is matched using Chinese OCR.
        self.instructions = (
            "在羁遇中打开曳尔沐的详细页, 待机 18 秒后处理弹窗并返回主界面。"
            "无需配置礼物, 不赠送道具。",
            "Visit Elyms in Bonds for 18 seconds, dismiss the popup and return to the main screen. "
            "No gifts are sent.",
        )

    def run(self):
        super().run()
        return self.do_run()

    def do_run(self) -> bool:
        self.ensure_main()
        try:
            result = self._visit_elyms()
        except (CannotFindException, WaitFailedException) as exc:
            self.log_warning(f"曳尔沐待机中断: {exc}")
            self.set_daily_failure_reason("未能完成曳尔沐待机, 请检查羁遇面板")
            result = False
        # A single-item run has no subsequent task to restore the main screen.
        self.ensure_main()
        return result

    def _visit_elyms(self) -> bool:
        self.openESCpanel()
        self.operate_click(*self.pos.panels.esc.gift)
        if not self.wait_panel(Labels.bond_panel, time_out=8):
            self.set_daily_failure_reason("未找到羁遇面板")
            return False
        self.sleep(1)
        self.operate_click(*self.GIFT_TAB)
        self.sleep(1)
        if not self._find_elyms():
            self.set_daily_failure_reason("未在羁遇列表中识别到曳尔沐")
            return False

        self.operate_click(*self.DETAIL_TAB)
        if not self.wait_ocr(
            *self.DETAIL_REWARD_BOX,
            match=self.DETAIL_REWARD_RE,
            time_out=8,
            raise_if_not_found=False,
        ):
            self.set_daily_failure_reason("未能确认进入曳尔沐详细页")
            return False
        self.log_info(f"找到曳尔沐, 详细页待机 {self.IDLE_SECONDS} 秒等待弹窗")
        self.sleep(self.IDLE_SECONDS)
        if not self._dismiss_and_confirm():
            self.set_daily_failure_reason("待机后未能确认返回羁遇赠礼页")
            return False
        self.log_info("曳尔沐待机结束, 已确认返回羁遇赠礼页")
        return True

    def _select_slot(self, y: float) -> bool:
        self.operate_click(self.SLOT_X, y)
        self.sleep(1)
        box = self.box_of_screen(*self.NAME_BOX, name="elyms_idle_name")
        text = "".join(str(item.name) for item in self.ocr(box=box) or [])
        # OCR sometimes omits 曳 or splits the name across boxes.
        return "尔沐" in re.sub(r"\s+", "", text)

    def _find_elyms(self) -> bool:
        for _ in range(3):
            self.operate(
                lambda: self.scroll_relative(*self.SCROLL_POINT, GIFT_LAYOUT.sidebar_reset_step),
                block=True,
            )
            self.sleep(0.25)
        if any(self._select_slot(y) for y in self.SLOT_YS):
            return True
        sidebar = self.box_of_screen(*self.SIDEBAR_BOX, name="elyms_idle_sidebar")
        for _ in range(self.MAX_SCROLLS):
            if self.scroll_and_is_end(
                *self.SCROLL_POINT, GIFT_LAYOUT.sidebar_scroll_step, sidebar, after_sleep=0.4
            ):
                break
            if self._select_slot(self.SLOT_YS[-1]):
                return True
        return False

    def _dismiss_and_confirm(self) -> bool:
        for delay in (0.8, 0.6):
            self.sleep(delay)
            self.operate_click(*self.POPUP_CLOSE)
            self.sleep(0.5)
            self.operate_click(*self.GIFT_TAB)
            self.sleep(0.6)
            box = self.box_of_screen(*self.COUNTER_BOX, name="elyms_idle_counter")
            results = self.ocr(box=box, match=self.COUNTER_RE)
            if any(self.COUNTER_RE.search(str(item.name)) for item in results or []):
                return True
        return False
