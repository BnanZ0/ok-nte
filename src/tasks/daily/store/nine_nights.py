from __future__ import annotations

from src.Labels import Labels
from src.tasks.daily.store.contracts import StoreFlow

# F4 常驻活动左侧导航栏区域, 避免活动条目增减导致模板固定 y 坐标漂移
PERMANENT_EVENT_LIST_BOX = (0.01, 0.20, 0.17, 0.85)
EVENT_ENTRY_THRESHOLD = 0.8


def click_panel_entry(task, label, name: str, *, time_out: float = 5, **find_kwargs) -> bool:
    """在当前面板中等待并点击指定入口模板, 额外匹配参数原样透传给 find_one."""
    entry = task.wait_until(
        lambda: task.find_one(label, **find_kwargs),
        time_out=time_out,
        raise_if_not_found=False,
    )
    if not entry:
        task.log_error(f"无法找到{name}入口")
        return False
    task.operate_click(entry, after_sleep=1)
    return True


def open_nine_nights_event(task, *, time_out: float = 5) -> bool:
    """打开 F4 面板 -> 常驻活动 -> 九百九十九夜活动页."""
    task.openF4panel()
    if not click_panel_entry(task, Labels.f4_permanent_events_button, "常驻活动", time_out=time_out):
        return False
    event_list_box = task.box_of_screen(*PERMANENT_EVENT_LIST_BOX, name="permanent_event_list")
    return click_panel_entry(
        task,
        Labels.event_999nights,
        "九百九十九夜",
        time_out=time_out,
        box=event_list_box,
        threshold=EVENT_ENTRY_THRESHOLD,
    )


class NineNightsStoreFlow(StoreFlow):
    """九百九十九夜商店: F4 面板 -> 常驻活动 -> 九百九十九夜 -> 商店."""

    shop_id = "nine_nights"
    display_name = "九百九十九夜"

    # 商品只出现在这个区域, 区域内找不到即视为售罄
    ITEM_LIST_BOX = (0.1750, 0.1287, 0.3286, 0.4583)
    ITEM_LABELS: tuple[str, ...] = (Labels.event_999nights_item_heterogeneous_unit,)

    def open(self) -> bool:
        def action():
            if not open_nine_nights_event(self.task, time_out=self.PANEL_TIMEOUT):
                return False
            return click_panel_entry(
                self.task,
                Labels.event_999nights_store,
                "九百九十九夜商店",
                time_out=self.PANEL_TIMEOUT,
            )

        return bool(self.retry_on_action(action, self.ensure_main))
