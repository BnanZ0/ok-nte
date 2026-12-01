import re
import time

from ok import Box, TaskDisabledException, WaitFailedException

from src.Labels import Labels
from src.tasks.BaseNTETask import BaseNTETask
from src.tasks.NTEOneTimeTask import NTEOneTimeTask
from src.utils import game_filters as gf
from src.utils import image_utils as iu


class CinemaDateTask(NTEOneTimeTask, BaseNTETask):
    CINEMA_DATE_TARGET = "约会目标"
    CONF_TARGET_FALLBACK = "允许约会目标兜底"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "影院约会"
        self.group_name = "日常/周常"
        self.visible = False
        self.fallback_target = False

        self.default_config.update(
            {
                self.CINEMA_DATE_TARGET: "",
                self.CONF_TARGET_FALLBACK: False,
            }
        )
        self.config_description.update(
            {
                self.CINEMA_DATE_TARGET: "支持正则表达式匹配目标名称, 留空时选择顶部可选目标",
                self.CONF_TARGET_FALLBACK: "指定目标找不到或不可用时, 尝试选择顶部可选目标",
            }
        )

    def run(self):
        super().run()
        try:
            self.do_run()
        except TaskDisabledException:
            raise
        except Exception as e:
            self.log_error("CinemaDateTask error", e)
            raise

    def do_run(self) -> bool:
        target = self.config.get(self.CINEMA_DATE_TARGET, "")
        for retries_left in range(3, -1, -1):
            try:
                return self.run_cinema_date(target)
            except WaitFailedException as error:
                if retries_left == 0:
                    self.log_error("影院约会准备失败, 重试已用尽", error)
                    return False
                self.log_warning(f"影院约会准备失败, 剩余 {retries_left} 次重试")

    def run_cinema_date(self, target=""):
        self.ensure_main(esc=True, time_out=60)
        self._tp_to_cinema()
        self._go_to_front_desk()
        self._open_date_invite()
        if not self._select_date(target):
            return False
        self.sleep(2)

        def post():
            def merged_action():
                try:
                    self.send_key_down("lalt")
                    time.sleep(0.1)
                    self.click(0.029, 0.053, move=True)
                    time.sleep(0.1)
                finally:
                    self.send_key_up("lalt")

            self.run_with_interval(lambda: self.operate(merged_action, block=True), interval=2)

        ret = bool(self.wait_until(self.is_in_team, post_action=post, time_out=30))

        return not self.fallback_target and ret

    def _tp_to_cinema(self):
        def action():
            self.open_f1_domain()
            self.sleep(0.5)
            self.operate_click(0.90, 0.15)
            self.sleep(0.5)
            self.operate(
                lambda: self.scroll_relative(0.5, 0.5, -40),
                block=True,
            )
            self.sleep(0.5)
            self.operate_click(0.862, 0.780)
            self.sleep(0.5)
            return self.click_traval_button(raise_if_not_found=False)

        self.retry_on_action(action=action, reset_action=self.ensure_main, raise_if_failed=True)
        self.ensure_main(esc=False, time_out=300)

    def _go_to_front_desk(self):
        self.send_key_down("w")
        self.sleep(1.91)
        self.send_key_up("w")
        self.sleep(0.33)
        self.send_key_down("d")
        self.sleep(3.36)
        self.send_key_up("d")
        self.sleep(0.52)
        self.send_key_down("a")
        self.sleep(0.01)
        self.send_key_down("s")
        self.sleep(2.25)
        self.send_key_up("a")
        timer = self.clock.timer(timeout=3.5)
        while not timer.expired():
            self.send_key("a", down_time=0.15, interval=0.5)
            self.sleep(0.1)
        self.send_key_up("s")
        self.sleep(0.65)
        self.send_key_down("s")
        self.sleep(0.45)
        self.send_key_down("space")
        self.sleep(0.14)
        self.send_key_up("space")
        self.sleep(1.71)
        self.send_key_down("a")
        self.sleep(1.20)
        self.send_key_up("a")
        self.sleep(1.00)
        try:
            self.wait_until(self.find_interac, time_out=20, raise_if_not_found=True)
        finally:
            self.send_key_up("s")

    def _open_date_invite(self):
        box = self.box_of_screen(0.960, 0.031, 0.984, 0.073, hcenter=True)

        def in_panel():
            return self.find_one(Labels.close_button, box=box)

        def action():
            if self.is_in_team():
                self.send_interac(handle_claim=False)
            elif not in_panel():
                self.operate_click(0.715, 0.543, interval=1)

        self.wait_until(in_panel, pre_action=action, time_out=20, raise_if_not_found=True)
        self.wait_until(self._find_selectable_target, time_out=20, raise_if_not_found=True)
        self.sleep(0.5)

    def _select_date(self, target):
        target_box = None
        if target == "":
            self.log_info("默认使用顶部可选目标")
            target_box = self._top_selectable_target()
        else:
            pages = 20
            match = re.compile(target, re.IGNORECASE)
            scroll_at = (0.8391, 0.5333)
            snap_box = self.box_of_screen(0.7234, 0.5463, 0.7714, 0.8741)
            name_area = self.box_of_screen(0.772, 0.228, 0.914, 0.905)
            # The list clips rows inside the OCR and phone-icon search areas.
            visible_list = self.box_of_screen(0.772, 0.232, 0.914, 0.8945)
            edge_margin = round(visible_list.height * 0.075)
            scroll_count = 0
            at_end = False

            for page in range(pages + 1):
                for edge_retry in range(3):
                    target_boxes = self.ocr(
                        box=name_area,
                        frame_processor=gf.isolate_text_to_black,
                        match=match,
                        log=True,
                    )
                    if not target_boxes:
                        break
                    name_box = target_boxes[0]
                    name_bottom = name_box.y + name_box.height
                    if any(
                        phone.y < name_bottom < phone.y + phone.height
                        for phone in self._find_selectable_target()
                    ):
                        target_box = name_box
                        break
                    if edge_retry == 2:
                        break
                    if name_bottom >= visible_list.y + visible_list.height - edge_margin:
                        direction = -1
                    elif name_box.y <= visible_list.y + edge_margin:
                        direction = 1
                    else:
                        break
                    self.scroll_and_is_end(*scroll_at, direction, snap_box, after_sleep=0.5)
                    scroll_count += 1

                if target_box:
                    self.log_info(f"找到目标 {target_box}")
                    break
                if target_boxes:
                    self.log_warning(f"找到目标 {target_boxes[0]} 但不可用")
                    break
                if at_end:
                    self.log_info(f"已滚动 {page} 次, 判断达到末页")
                    break
                if page == pages:
                    self.log_info(f"已滚动 {page} 次, 达到滚动上限")
                    break
                at_end = self.scroll_and_is_end(*scroll_at, -19, snap_box)
                scroll_count += 1

            if not target_box and self.config.get(self.CONF_TARGET_FALLBACK, True):
                self.log_info("尝试使用顶部可选目标")
                target_box = self._top_selectable_target(mark_as_fallback=True)
                for _ in range(scroll_count):
                    if target_box:
                        break
                    at_top = self.scroll_and_is_end(*scroll_at, 19, snap_box)
                    target_box = self._top_selectable_target(mark_as_fallback=True)
                    if at_top:
                        break

        if not target_box:
            self.log_info("未找到任何可选目标，结束任务")
            return False

        self.fallback_target = "fallback" in target_box.name

        return self.wait_click_confirm(
            pre_action=lambda: self.operate_click(target_box, interval=1),
            range=(0.650, 0.608, 0.705, 0.707),
        )

    def _find_selectable_target(self) -> list[Box]:
        box = self.box_of_screen(0.907, 0.232, 0.947, 0.907, hcenter=True)
        boxes = iu.find_color_enriched_regions(selectable_green_color, box, self.frame)
        return boxes

    def _top_selectable_target(self, mark_as_fallback=False) -> Box | None:
        boxes = self._find_selectable_target()
        if not boxes:
            return
        top_target = min(boxes, key=lambda box: box.y)
        if mark_as_fallback:
            top_target.name = "fallback_target"
        return top_target


selectable_green_color = {
    "r": (55, 65),
    "g": (185, 195),
    "b": (160, 170),
}
