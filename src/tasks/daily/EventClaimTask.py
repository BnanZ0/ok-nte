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
        if quest and any(words.normalize(b.name) in words.REWARDS for b in tabs):
            self.operate_click(quest, after_sleep=0.55)
            for label in (words.DAILY, words.TIMED):
                categories = self.ocr(0.265, 0.15, 0.43, 0.49)
                category = next((b for b in categories if words.normalize(b.name) in label), None)
                if category:
                    self.operate_click(category, after_sleep=0.55)
                    if not self._scan_tasks():
                        return False
        self.send_key("esc", after_sleep=0.7)
        if not self._limited_panel():
            raise CannotFindException("Could not return to events")
        return True

    def _completed_row(self, boxes, button):
        for box in boxes:
            x, y = box.center()
            offset = (y - button.center()[1]) / self.height
            if 0.52 < x / self.width < 0.61 and 0 < offset < 0.055:
                if re.fullmatch(r"([1-9][0-9]*)/\1", words.normalize(box.name)):
                    return True
        return False

    def _scan_tasks(self):
        listing = self.box_of_screen(0.52, 0.17, 0.93, 0.83)
        self.operate(lambda: self.scroll(0.70, 0.55, 60), block=True)
        self.sleep(0.55)
        pending_rows = []
        for _ in range(12):
            boxes = self.ocr(0.51, 0.155, 0.95, 0.85)
            buttons = self._matches(
                boxes, words.CLAIM | words.CLAIM_REWARDS, (0.83, 0.20, 0.93, 0.81)
            )
            for button in buttons:
                if not self._completed_row(boxes, button):
                    continue
                result = self._claim(button, task_row=True, pending_rows=pending_rows)
                if result is False:
                    return False
                if result:
                    break  # A claim can reorder the list. Read it again before clicking.
            else:
                pending_rows.clear()
                if self.scroll_and_is_end(0.70, 0.55, -10, listing, after_sleep=0.55):
                    break
        return True

    def _read_task_row(self, button: Box, y: float):
        def alnum(text):
            return "".join(c for c in words.normalize(text) if c.isalnum())

        # The next quest can move under the same button without a reward popup.
        boxes = self.ocr(0.515, y - 0.05, 0.78, y + 0.055)
        text = alnum("".join(b.name for b in boxes))
        if not text:
            return None
        parts = frozenset(alnum(b.name) for b in boxes) - {""}
        return text, parts, self._completed_row(boxes, button)

    @staticmethod
    def _row_replaced(old, new, *, claimable: bool) -> bool:
        if not new:
            return False
        old_text, old_parts, _ = old
        text, parts, complete = new
        # OCR can reorder, split or miss boxes while the same claim is still pending.
        if claimable and not complete:
            return False
        return text != old_text and bool(parts - old_parts and old_parts - parts)

    def _claim_confirmed(
        self, button: Box, current, *, row_y: float | None, previous, pending_rows: list | None
    ) -> bool:
        if current & words.CLAIMED or (row_y is not None and current & words.COMPLETE):
            if pending_rows:
                pending_rows.clear()
            return True
        if row_y is None or not previous or not current:
            return False
        claimable = bool(current & (words.CLAIM | words.CLAIM_REWARDS))
        if not self._row_replaced(previous, self._read_task_row(button, row_y), claimable=claimable):
            return False
        if claimable and pending_rows is not None:
            pending_rows.append((button, previous))
        elif pending_rows:
            pending_rows.clear()
        return True

    def _claim(
        self, button: Box, *, task_row: bool, pending_rows: list | None = None
    ) -> bool | None:
        x, y = button.center()
        x, y = x / self.width, y / self.height
        region = (x - 0.065, y - 0.033, min(x + 0.065, 1), y + 0.033)

        def status():
            return {words.normalize(b.name) for b in self.ocr(*region)}

        def changed():
            return self._claim_confirmed(
                button,
                status(),
                row_y=y if task_row else None,
                previous=previous,
                pending_rows=pending_rows,
            )

        self.next_frame()
        pending = words.normalize(button.name)
        if status() != {pending}:
            return None
        previous = self._read_task_row(button, y) if task_row else None
        if pending_rows:
            # A transient OCR change can disappear on the next read or cycle back.
            target, old = pending_rows[-1]
            if target.center_distance(button) >= self.width * 0.005:
                pending_rows.clear()
            elif not self._row_replaced(old, previous, claimable=True):
                return False
            elif any(row[1] == previous[1] for _, row in pending_rows):
                return False
        self.operate_click(button, after_sleep=0.5)
        if not self.wait_until(
            lambda: self.has_reward_popup() or changed(),
            time_out=3,
            raise_if_not_found=False,
        ):
            return False
        if self.has_reward_popup():
            return self.close_reward_popup() and bool(self.wait_until(changed, time_out=2))
        return True
