import re

from ok import Box, CannotFindException

from src.Labels import Labels
from src.tasks.BaseNTETask import BaseNTETask
from src.tasks.daily import event_text as words
from src.tasks.NTEOneTimeTask import NTEOneTimeTask


class EventClaimTask(NTEOneTimeTask, BaseNTETask):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "活动奖励领取"
        self.description = "领取限时活动中的签到及已完成任务奖励。"
        self.visible = False

    def run(self):
        super().run()
        return self.do_run()

    def do_run(self):
        self.openF4panel()
        result = self._scan_events()
        self.ensure_main()
        return result

    def _scan_events(self):
        if not self._limited_panel():
            return None
        self.operate(lambda: self.scroll(0.10, 0.65, 60), block=True)
        self.sleep(0.6)
        seen = []
        sidebar = self.box_of_screen(0.06, 0.23, 0.15, 0.84)
        for _ in range(10):
            if not self._limited_panel():
                raise CannotFindException("Lost limited events panel")
            rows = self.ocr(0.055, 0.22, 0.155, 0.858)
            if not rows:
                return None
            for row in sorted(rows, key=self._hint, reverse=True):
                y = row.center()[1] / self.height
                if not 0.235 < y < 0.84:
                    continue
                # OCR can change at the faded edges of the list. Match the label pixels.
                search = self.box_of_screen(0.06, y - 0.03, 0.15, y + 0.03)
                if any(
                    self.find_one("snapshot", template=t, box=search, threshold=0.82) for t in seen
                ):
                    continue
                label = self.box_of_screen(0.065, y - 0.015, 0.14, y + 0.015)
                seen.append(label.crop_frame(self.frame).copy())
                self.operate_click(row, after_sleep=0.6)
                if not self._limited_panel():
                    raise CannotFindException("Lost event list")
                if not self._visit():
                    self.set_daily_failure_reason(
                        ("未能确认活动领奖结果", "Could not verify the event reward claim"),
                        retryable=False,
                    )
                    return False
            if self.scroll_and_is_end(0.10, 0.65, -10, sidebar, after_sleep=0.55):
                break
        return True

    def _hint(self, row):
        # A badge can change priority only. Never infer eligibility from its color.
        y = row.center()[1] / self.height
        corner = self.box_of_screen(0.133, y - 0.042, 0.155, y - 0.012)
        return (
            self.calculate_color_percentage({"r": (220, 255), "g": (0, 95), "b": (0, 95)}, corner)
            > 0.04
        )

    def _limited_panel(self):
        return self.find_one(Labels.f4_panel, threshold=0.7) and any(
            words.normalize(b.name) in words.LIMITED for b in self.ocr(0.02, 0.15, 0.16, 0.22)
        )

    def _matches(self, boxes, labels, area):
        left, top, right, bottom = area
        for box in boxes:
            x, y = box.center()
            if left <= x / self.width <= right and top <= y / self.height <= bottom:
                if words.normalize(box.name) in labels:
                    yield box

    def _reward_controls(self, boxes: list[Box]) -> list[Box]:
        if any(self._matches(boxes, words.SIGN_IN, (0.65, 0.25, 0.98, 0.36))):
            return list(self._matches(boxes, words.AVAILABLE, (0.55, 0.54, 0.97, 0.88)))
        return list(self._matches(boxes, words.TARGET, (0.18, 0.78, 0.33, 0.89)))

    def _wait_reward_controls(self) -> list[Box]:
        previous = []
        timer = self.clock.timer(timeout=6)
        while not timer.expired():
            boxes = self.ocr(0.17, 0.22, 0.99, 0.91)
            if controls := self._reward_controls(boxes):
                return controls

            # Lower-right labels settle after the title, even on animated backgrounds.
            labels = [
                b
                for b in boxes
                if b.center()[0] > self.width * 0.68
                and b.center()[1] > self.height * 0.5
                and len(b.name) >= 3
                and any(c.isalpha() for c in b.name)
            ]
            if any(
                a.name == b.name and a.center_distance(b) < self.width * 0.005
                for a in previous
                for b in labels
            ):
                break
            previous = labels
            self.sleep(0.2)
        return []

    def _visit(self):
        for button in self._wait_reward_controls():
            if words.normalize(button.name) in words.TARGET:
                return self._visit_target(button)
            if self._claim(button, task_row=False) is False:
                return False
        return True

    def _visit_target(self, target: Box):
        self.operate_click(target, after_sleep=0.8)
        if self._limited_panel():
            return True
        tabs = self.ocr(0.55, 0.02, 0.84, 0.11)
        quest = next(self._matches(tabs, words.QUESTS, (0.70, 0.03, 0.83, 0.10)), None)
        rewards = next(self._matches(tabs, words.REWARDS, (0.56, 0.03, 0.70, 0.10)), None)
        if quest and rewards:
            self.operate_click(quest, after_sleep=0.55)
            for label in (words.DAILY, words.TIMED):
                categories = self.ocr(0.265, 0.15, 0.43, 0.49)
                category = next((b for b in categories if words.normalize(b.name) in label), None)
                if category:
                    self.operate_click(category, after_sleep=0.55)
                    if not self._scan_tasks():
                        return False
            self.operate_click(rewards, after_sleep=0.55)
            area = (0.815, 0.89, 0.975, 0.975)
            buttons = self.ocr(*area)
            if len(buttons) == 1 and words.normalize(buttons[0].name) in words.CLAIM:
                if self._claim(buttons[0], task_row=False, popup_region=area) is False:
                    return False
        self.send_key("esc", after_sleep=0.7)
        if not self._limited_panel():
            raise CannotFindException("Could not return to events")
        return True

    def _row_progress(self, boxes, button, *, require_full: bool) -> str | None:
        for box in boxes:
            x, y = box.center()
            offset = (y - button.center()[1]) / self.height
            if 0.52 < x / self.width < 0.61 and 0 < offset < 0.055:
                progress = words.normalize(box.name)
                match = re.fullmatch(r"([0-9]+)/([1-9][0-9]*)", progress)
                if match and (not require_full or match[1] == match[2]):
                    return progress
        return None

    def _scan_tasks(self):
        listing = self.box_of_screen(0.52, 0.17, 0.93, 0.83)
        self.operate(lambda: self.scroll(0.70, 0.55, 60), block=True)
        self.sleep(0.55)
        for _ in range(12):
            boxes = self.ocr(0.51, 0.155, 0.95, 0.85)
            buttons = self._matches(
                boxes, words.CLAIM | words.CLAIM_REWARDS, (0.83, 0.20, 0.93, 0.81)
            )
            for button in buttons:
                if not self._row_progress(boxes, button, require_full=True):
                    continue
                result = self._claim(button, task_row=True)
                if result is False:
                    return False
                if result:
                    break  # A claim can reorder the list. Read it again before clicking.
            else:
                if self.scroll_and_is_end(0.70, 0.55, -10, listing, after_sleep=0.55):
                    break
        return True

    def _claim(self, button: Box, *, task_row: bool, popup_region=None) -> bool | None:
        x, y = button.center()
        x, y = x / self.width, y / self.height
        region = popup_region or (x - 0.065, y - 0.033, min(x + 0.065, 1), y + 0.033)

        def status():
            return {words.normalize(b.name) for b in self.ocr(*region)}

        def read_row(*, require_full: bool):
            boxes = self.ocr(0.515, y - 0.05, 0.78, y + 0.055)
            progress = self._row_progress(boxes, button, require_full=require_full)
            # OCR order can flip when the title and progress boxes touch.
            parts = sorted(
                (b for b in boxes if b.center()[1] < button.center()[1]), key=lambda b: b.x
            )
            text = words.normalize("".join(b.name for b in parts))
            title = "".join(c for c in text if c.isalnum())
            return (title, progress) if title and progress else None

        candidate = None

        def changed():
            nonlocal candidate
            current = status()
            if popup_region:
                return not current & words.CLAIM
            if current & words.CLAIMED or (task_row and current & words.COMPLETE):
                return True
            # A new quest can replace the old one without a popup. wait_until
            # refreshes the frame before each check.
            claimable = bool(current & (words.CLAIM | words.CLAIM_REWARDS))
            new = read_row(require_full=claimable) if previous and current else None
            if not new or new == previous:
                candidate = None
                return False
            if new == candidate:
                return True
            candidate = new
            return False

        self.next_frame()
        pending = words.normalize(button.name)
        if status() != {pending}:
            return None
        previous = read_row(require_full=True) if task_row else None
        if task_row and not previous:
            return None
        self.operate_click(button, after_sleep=0.5)
        if not self.wait_until(
            lambda: self.has_reward_popup() or (not popup_region and changed()),
            time_out=3,
            raise_if_not_found=False,
        ):
            return False
        if popup_region or self.has_reward_popup():
            candidate = None
            return self.close_reward_popup() and bool(self.wait_until(changed, time_out=2))
        return True
