import re
import unicodedata
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass
from enum import StrEnum
from itertools import islice
from threading import Lock

from ok import TaskDisabledException, og

from src.tasks.BaseNTETask import BaseNTETask
from src.tasks.BaseStaminaTask import BaseStaminaTask
from src.tasks.daily.CinemaDateTask import CinemaDateTask
from src.tasks.daily.CoffeeTask import CoffeeTask
from src.tasks.daily.configs import (
    DailyTaskConfig,
    DailyTaskConfigStore,
    DailyTaskSchema,
    RoutineConfig,
    load_daily_record,
)
from src.tasks.daily.DailyClaimTask import DailyClaimTask
from src.tasks.daily.DailyNightsTask import DailyNightsTask
from src.tasks.daily.EventClaimTask import EventClaimTask
from src.tasks.daily.FountainTask import FountainTask
from src.tasks.daily.FurnitureTask import FurnitureTask
from src.tasks.daily.GiftTask import GiftTask
from src.tasks.daily.StoreTask import StoreTask
from src.tasks.NTEOneTimeTask import NTEOneTimeTask
from src.tasks.onetime.AnomalyHunter import AnomalyHunter
from src.tasks.onetime.AnomalyPilgrimage import AnomalyPilgrimage
from src.tasks.onetime.AnomalyTask import AnomalyTask

__all__ = [
    "ALL_WEEKDAYS",
    "DEFAULT_WEEKLY_DAYS",
    "DailyRoutineEntry",
    "DailyRoutineTask",
    "SCHEDULE_MODE_DAILY",
    "SCHEDULE_MODE_WEEKLY",
    "format_failed_item",
    "normalize_schedule",
    "register_daily_task",
    "selection_is_complete",
]


SCHEDULE_MODE_DAILY = "daily"
SCHEDULE_MODE_WEEKLY = "weekly"
DEFAULT_WEEKLY_DAYS = (1,)
ALL_WEEKDAYS = (1, 2, 3, 4, 5, 6, 7)


def _normalize_weekdays(days):
    return sorted({day for day in days if type(day) is int and day in ALL_WEEKDAYS})


def normalize_schedule(raw) -> dict | None:
    if not isinstance(raw, dict):
        return None
    mode = raw.get("mode")
    if mode not in (SCHEDULE_MODE_DAILY, SCHEDULE_MODE_WEEKLY):
        return None
    days = raw.get("weekdays")
    if not isinstance(days, list):
        if mode == SCHEDULE_MODE_DAILY:
            return None
        days = DEFAULT_WEEKLY_DAYS
    return {"mode": mode, "weekdays": _normalize_weekdays(days)}


@dataclass(frozen=True)
class DailyRoutineEntry:
    task_id: str
    task_class: type
    enabled_by_default: bool = False
    exclusive_group: str | None = None
    daily_config: bool = False
    default_weekdays: tuple[int, ...] | None = None

    def __post_init__(self):
        if self.default_weekdays is None:
            return
        for day in self.default_weekdays:
            if type(day) is not int or day not in ALL_WEEKDAYS:
                raise ValueError(f"Invalid default weekday: {day!r}")
        object.__setattr__(self, "default_weekdays", tuple(sorted(set(self.default_weekdays))))

    @property
    def default_schedule(self) -> dict:
        if self.default_weekdays is None:
            return {"mode": SCHEDULE_MODE_DAILY, "weekdays": list(DEFAULT_WEEKLY_DAYS)}
        return {"mode": SCHEDULE_MODE_WEEKLY, "weekdays": list(self.default_weekdays)}

    def schedule_for(self, item: dict) -> dict:
        return item.get("schedule") or self.default_schedule

    def schedule_is_default(self, schedule: dict) -> bool:
        # In daily mode the remembered weekly selection does not affect execution.
        if self.default_weekdays is None:
            return schedule["mode"] == SCHEDULE_MODE_DAILY
        return schedule == self.default_schedule


def register_daily_task(
    task_id: str,
    *,
    enabled_by_default: bool = False,
    exclusive_group: str | None = None,
    daily_config: bool = False,
    default_weekdays: tuple[int, ...] | list[int] | None = None,
):
    """Declare a loaded one-time task as a daily routine option."""
    if not task_id.strip():
        raise ValueError("Daily task ID cannot be empty")

    def decorate(cls):
        cls.daily_routine_entry = DailyRoutineEntry(
            task_id, cls, enabled_by_default, exclusive_group, daily_config, default_weekdays
        )
        return cls

    return decorate


_ANOMALY_HUNTER_ID = "daily_anomaly_hunter"

DAILY_ROUTINE_ENTRIES = (
    DailyRoutineEntry(
        "anomaly_pilgrimage",
        AnomalyPilgrimage,
        daily_config=True,
        default_weekdays=(5, 6, 7),
    ),
    DailyRoutineEntry("daily_anomaly", AnomalyTask, True, "daily_anomaly", daily_config=True),
    DailyRoutineEntry(_ANOMALY_HUNTER_ID, AnomalyHunter, False, "daily_anomaly", daily_config=True),
    DailyRoutineEntry("coffee", CoffeeTask, True),
    DailyRoutineEntry("daily_claim", DailyClaimTask, True),
    DailyRoutineEntry("cinema_date", CinemaDateTask),
    DailyRoutineEntry("fountain", FountainTask),
    DailyRoutineEntry("event_claim", EventClaimTask, True),
    DailyRoutineEntry("furniture", FurnitureTask),
    DailyRoutineEntry("gift", GiftTask),
    DailyRoutineEntry("daily_999", DailyNightsTask),
    DailyRoutineEntry("store_purchase", StoreTask),
)
_BUILTIN_ENTRIES = {entry.task_id: entry for entry in DAILY_ROUTINE_ENTRIES}


DAILY_RESULT_TEMPLATE_ZH = """【ok-nte · 日常任务报告】

状态: {state}
成功 {success_count} 项 | 失败 {failed_count} 项 | 跳过 {skipped_count} 项

❌ 失败
{failed}

✅ 成功
{success}

⏭️ 跳过
{skipped}"""

DAILY_RESULT_TEMPLATE_EN = """[ok-nte · Daily Routine Report]

Status: {state}
Succeeded: {success_count} | Failed: {failed_count} | Skipped: {skipped_count}

❌ Failed
{failed}

✅ Succeeded
{success}

⏭️ Skipped
{skipped}"""

FAILED_REASON_MAX_WIDTH = 34
FAILED_REASON_MAX_LINES = 6

REPORT_STATES_ZH = {
    "completed": "✅ 执行完成",
    "completed_with_failures": "⚠️ 执行结束, 存在失败",
    "interrupted": "❌ 异常中断",
    "already_done": "今日已成功",
    "already_skipped": "今日已跳过",
    "no_retry": "今日已失败, 无需重试",
    "not_scheduled_today": "非今日执行计划",
    "empty": "无",
}

REPORT_STATES_EN = {
    "completed": "✅ Completed",
    "completed_with_failures": "⚠️ Finished with failures",
    "interrupted": "❌ Interrupted",
    "already_done": "already completed today",
    "already_skipped": "already skipped today",
    "no_retry": "failed today, no retry needed",
    "not_scheduled_today": "not scheduled today",
    "empty": "None",
}


def _char_display_width(char: str) -> int:
    if unicodedata.category(char) in ("Mn", "Me", "Cf"):
        return 0
    return 2 if unicodedata.east_asian_width(char) in ("W", "F") else 1


def _display_width(text: str) -> int:
    return sum(_char_display_width(ch) for ch in text)


def _wrap_reason(text: str, max_width: int):
    # Keep ASCII words together, splitting only words longer than a full line.
    tokens = re.compile(rf"[!-~]{{1,{max_width}}}|.")
    for paragraph in text.splitlines():
        line = ""
        width = 0
        for match in tokens.finditer(" ".join(paragraph.split())):
            token = match.group()
            size = _display_width(token)
            if line and width + size > max_width:
                yield line.rstrip()
                line = ""
                width = 0
            if line or token != " ":
                line += token
                width += size
        if line:
            yield line.rstrip()


def format_failed_item(
    name: str,
    reason: str | None = None,
    *,
    max_width: int = FAILED_REASON_MAX_WIDTH,
    max_lines: int = FAILED_REASON_MAX_LINES,
) -> str:
    title = f"• {name}"
    if not reason or max_width <= 0 or max_lines <= 0:
        return title

    wrapped = _wrap_reason(reason, max_width)
    lines = list(islice(wrapped, max_lines))
    if not lines:
        return title
    if next(wrapped, None) is not None:
        last = lines[-1]
        while last and _display_width(last) + 3 > max_width:
            last = last[:-1]
        lines[-1] = last.rstrip() + "..."[:max_width]
    return title + "\n  └ " + "\n    ".join(lines)


def selection_is_complete(items, entries) -> bool:
    if not items:
        return False
    enabled_groups = set()
    for item in items:
        entry = entries[item["id"]]
        if entry.exclusive_group:
            if item["enabled"]:
                enabled_groups.add(entry.exclusive_group)
        elif not item["enabled"]:
            return False
    return all(
        entry.exclusive_group is None or entry.exclusive_group in enabled_groups
        for entry in entries.values()
    )


class _RoutineStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCESS = "success"
    FAILED = "failed"
    FAILED_NO_RETRY = "failed_no_retry"
    SKIPPED = "skipped"


@dataclass
class _SingleTaskRequest:
    task_id: str
    started: bool = False
    cancelled: bool = False


def _task_is_busy(task):
    return task is not None and (task.enabled or task.running)


def _skip_reason(schedule, day, previous):
    if schedule["mode"] == SCHEDULE_MODE_WEEKLY and day.isoweekday() not in schedule["weekdays"]:
        return "not_scheduled_today"
    if previous == _RoutineStatus.SUCCESS:
        return "already_done"
    if previous == _RoutineStatus.SKIPPED:
        return "already_skipped"
    if previous == _RoutineStatus.FAILED_NO_RETRY:
        return "no_retry"
    return None


class DailyRoutineTask(NTEOneTimeTask, BaseNTETask):
    CONF_RESET_TODAY = "重置今日日常记录"
    CONF_ITEMS = "Routine Items"
    CONF_BOT_ON_FAILURE = "存在失败时发送 BOT 通知"
    TASK_CONFIGS_FILE_NAME = "DailyRoutineTaskConfigs"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "日常任务"
        self.support_schedule_task = True
        self.show_in_task_tab = False
        self.visible = False
        self.task_status: dict[str, _RoutineStatus] = {}
        self.single_task_request: _SingleTaskRequest | None = None
        self._active_routine_task = None
        self.routine_task_configs = None
        self.default_config.update(
            {
                self.CONF_ITEMS: self.default_items(),
                BaseStaminaTask.CONF_STAMINA_TARGET: BaseStaminaTask.DAILY_STAMINA_REQUIREMENT,
                BaseStaminaTask.CONF_AUTO_RESTORE: False,
                self.CONF_BOT_ON_FAILURE: True,
            }
        )
        self.config_description.update(
            {
                BaseStaminaTask.CONF_STAMINA_TARGET: (
                    "扣除今日已消耗的体力后, 按剩余目标向上取整计算领奖次数。\n"
                    "今日已消耗180体力或活跃度达到100时, 跳过异象界域和异象追猎。"
                ),
                BaseStaminaTask.CONF_AUTO_RESTORE: (
                    "仅在今日已消耗体力与当前体力合计不足180时使用体力药, 最多按补足180计算用量。"
                ),
                self.CONF_BOT_ON_FAILURE: "开启仅失败或中断时通知, 关闭每次都通知。\n需在通知设置中启用接收渠道。",  # noqa: E501
            }
        )
        self.config_type.update(
            {
                self.CONF_ITEMS: {"hidden": True},
                self.CONF_RESET_TODAY: {
                    "type": "button",
                    "text": "Reset",
                    "callback": self._request_reset_today,
                },
            }
        )
        self.add_exit_after_config()

    @staticmethod
    def default_items():
        return [
            {"id": entry.task_id, "enabled": entry.enabled_by_default}
            for entry in DAILY_ROUTINE_ENTRIES
        ]

    @staticmethod
    def default_task_configs():
        return {key: {} for key in _BUILTIN_ENTRIES}

    def entries_by_id(self):
        entries = _BUILTIN_ENTRIES.copy()
        for task in self.executor.onetime_tasks:
            entry = vars(type(task)).get("daily_routine_entry")
            if not isinstance(entry, DailyRoutineEntry):
                continue
            if entry.task_id in entries:
                self.log_error_gated(
                    f"Duplicate daily task ID {entry.task_id!r}, ignoring {type(task)}"
                )
                continue
            entries[entry.task_id] = entry
        return entries

    @property
    def current_task_key(self):
        return next(
            (key for key, status in self.task_status.items() if status == _RoutineStatus.RUNNING),
            None,
        )

    @property
    def has_pending_items(self):
        return _RoutineStatus.PENDING in self.task_status.values()

    def queue_batch_status(self, items=None):
        if items is None:
            items = self.normalize_items()
        task_ids = [item["id"] for item in items if item["enabled"]]
        self.task_status = dict.fromkeys(task_ids, _RoutineStatus.PENDING)
        return task_ids

    def request_single_task(self, task_id):
        request = _SingleTaskRequest(task_id)
        self.single_task_request = request
        self.task_status = {task_id: _RoutineStatus.PENDING}
        return request

    def clear_unfinished_statuses(self):
        if self.has_pending_items or self.current_task_key is not None:
            self.task_status = {
                key: status
                for key, status in self.task_status.items()
                if status not in (_RoutineStatus.PENDING, _RoutineStatus.RUNNING)
            }

    def load_config(self):
        self.config = RoutineConfig(
            type(self).__name__, self.default_config, validator=self.validate
        )

    def on_destroy(self):
        RoutineConfig.flush()
        super().on_destroy()

    def on_create(self):
        self._plugin_configs_checked = False
        self._record_lock = Lock()
        self.routine_task_configs = DailyTaskConfigStore(
            self.TASK_CONFIGS_FILE_NAME,
            self.default_task_configs(),
        )
        self._record = load_daily_record()
        hunter_config = self.routine_task_configs[_ANOMALY_HUNTER_ID]
        target_key = AnomalyHunter.CONF_HUNTER_TARGET
        target = hunter_config.get(target_key)
        migrated = AnomalyHunter.migrate_target(target)
        if migrated != target:
            self.routine_task_configs[_ANOMALY_HUNTER_ID] = {**hunter_config, target_key: migrated}

    def _current_progress(self):
        with self._record_lock:
            day = self.game_day()
            return day, self._results_for_day(day)

    def _results_for_day(self, day):
        if self._record.get("date") == day.isoformat():
            return self._record["results"]
        return {}

    def _request_reset_today(self):
        if self._check_reset_today():
            self.handler.post(self.reset_today)

    def _check_reset_today(self):
        controller = getattr(getattr(og, "app", None), "start_controller", None)
        pending = getattr(controller, "is_task_pending", None)
        if (
            self.enabled
            or self.running
            or self.single_task_request is not None
            or self.has_pending_items
            or self.current_task_key is not None
            or (callable(pending) and pending(self) is True)
            or getattr(controller, "starting", False) is True
        ):
            self.log_warning(
                self.tr("任务正在启动、排队或运行中, 暂时无法重置今日日常记录"), notify=True
            )
            return False
        if not self._results_for_day(self.game_day()):
            self.log_warning(self.tr("今日暂无可重置的日常记录"), notify=True)
            return False
        return True

    def reset_today(self):
        with self._record_lock:
            if not self._check_reset_today():
                return False
            self._record["results"] = {}
            return True

    def _prune_missing_tasks(self):
        self.routine_task_configs.reconcile(self.entries_by_id())
        self.normalize_items(prune_missing=True)

    def normalize_items(self, *, prune_missing=False):
        entries = self.entries_by_id()
        raw_items = self.config.get(self.CONF_ITEMS, [])
        by_id = {}
        enabled_groups = set()

        def make_item(entry, enabled):
            group = entry.exclusive_group
            enabled = bool(enabled) and group not in enabled_groups
            if enabled and group:
                enabled_groups.add(group)
            return {"id": entry.task_id, "enabled": enabled}

        # Saved choices take precedence over defaults, including exclusive groups.
        for item in raw_items if isinstance(raw_items, list) else ():
            if not isinstance(item, dict):
                continue
            task_id = item.get("id")
            if not isinstance(task_id, str) or not task_id or task_id in by_id:
                continue
            if task_id not in entries:
                if not prune_missing:
                    by_id[task_id] = item
                continue
            saved = make_item(entries[task_id], item.get("enabled"))
            schedule = normalize_schedule(item.get("schedule"))
            if schedule is not None:
                saved["schedule"] = schedule
            by_id[task_id] = saved

        # Only missing tasks need a position lookup. Keep saved tasks in their original order.
        order = list(by_id)
        previous = None
        for task_id, entry in entries.items():
            if task_id not in by_id:
                position = order.index(previous) + 1 if previous is not None else 0
                order.insert(position, task_id)
                by_id[task_id] = make_item(entry, entry.enabled_by_default)
            previous = task_id

        normalized = [by_id[key] for key in order]
        if raw_items != normalized:
            self.config[self.CONF_ITEMS] = deepcopy(normalized)  # pyright: ignore[reportOptionalSubscript]
        return [item for item in normalized if item["id"] in entries]

    def set_items(self, items):
        # Preserve unloaded plugins in their saved slots across edits and reordering.
        entries = self.entries_by_id()
        merged = deepcopy(items)
        for index, item in enumerate(self.config[self.CONF_ITEMS]):  # pyright: ignore[reportOptionalSubscript]
            if item["id"] not in entries:
                merged.insert(index, item)
        self.config[self.CONF_ITEMS] = merged  # pyright: ignore[reportOptionalSubscript]
        return self.normalize_items()

    def set_item_enabled(self, task_id, enabled):
        items = self.normalize_items()
        entries = self.entries_by_id()
        if task_id not in entries:
            return items
        group = entries[task_id].exclusive_group
        for item in items:
            if item["id"] == task_id:
                item["enabled"] = enabled
            elif enabled and group and entries[item["id"]].exclusive_group == group:
                item["enabled"] = False
        return self.set_items(items)

    def _available_items(self, items):
        return {item["id"]: item for item in items if self.task_for_id(item["id"]) is not None}

    def set_all_available_items_selected(self, selected):
        items = self.normalize_items()
        available = self._available_items(items)
        entries = self.entries_by_id()
        # Prefer the current visible choice. An unavailable peer must not win by list order.
        choices = {}
        for key, item in available.items():
            group = entries[key].exclusive_group
            if selected and group and (item["enabled"] or group not in choices):
                choices[group] = key

        for item in items:
            key = item["id"]
            group = entries[key].exclusive_group
            if group in choices:
                item["enabled"] = choices[group] == key
            elif key in available:
                item["enabled"] = selected
        return self.set_items(items)

    def set_available_item_order(self, ordered_task_ids):
        items = self.normalize_items()
        available = self._available_items(items)
        if len(ordered_task_ids) != len(available) or set(ordered_task_ids) != available.keys():
            return items

        # Replace only visible slots so unavailable tasks keep their positions.
        ordered = iter(ordered_task_ids)
        return self.set_items(
            [available[next(ordered)] if item["id"] in available else item for item in items]
        )

    def set_item_schedule(
        self,
        task_id: str,
        *,
        mode: str | None = None,
        weekdays: list[int] | tuple[int, ...] | None = None,
    ):
        items = self.normalize_items()
        item = next((item for item in items if item["id"] == task_id), None)
        if item is None:
            return items
        if mode is not None and mode not in (SCHEDULE_MODE_DAILY, SCHEDULE_MODE_WEEKLY):
            raise ValueError(f"Unsupported schedule mode: {mode!r}")
        entry = self.entries_by_id()[task_id]
        current = entry.schedule_for(item)
        updated = {
            "mode": current["mode"] if mode is None else mode,
            "weekdays": current["weekdays"] if weekdays is None else _normalize_weekdays(weekdays),
        }
        if updated == current:
            return items
        if updated == entry.default_schedule:
            item.pop("schedule", None)
        else:
            item["schedule"] = updated
        return self.set_items(items)

    def reset_item_schedule(self, task_id: str):
        items = self.normalize_items()
        item = next((entry for entry in items if entry["id"] == task_id), None)
        if item is None or "schedule" not in item:
            return items
        del item["schedule"]
        return self.set_items(items)

    def task_for_id(self, task_id):
        # Built-in task classes are fixed. Only plugin lookups need the live registry.
        entry = _BUILTIN_ENTRIES.get(task_id) or self.entries_by_id().get(task_id)
        return self.get_task_by_class(entry.task_class) if entry is not None else None

    def daily_task_schema(self, task_id, task) -> DailyTaskSchema:
        return DailyTaskSchema.from_task(self.entries_by_id()[task_id], task)

    def daily_task_config(self, task_id, task, schema=None) -> DailyTaskConfig:
        if schema is None:
            schema = self.daily_task_schema(task_id, task)
        return DailyTaskConfig(self.routine_task_configs, task_id, task, schema.default_config)

    def run(self):
        request, self.single_task_request = self.single_task_request, None
        try:
            if request is not None and request.cancelled:
                raise TaskDisabledException()
            if not self._plugin_configs_checked:
                self._prune_missing_tasks()
                self._plugin_configs_checked = True
            if request is not None:
                task_id = request.task_id
                task = self.task_for_id(task_id)
                if task is None or _task_is_busy(task):
                    self.task_status[task_id] = _RoutineStatus.SKIPPED
                else:
                    self._run_routine_task(task_id, task, single_request=request)
                return
            super().run()
            return self.do_run()
        finally:
            self.clear_unfinished_statuses()

    def do_run(self) -> bool:
        skip_reasons = {}
        try:
            self.scene.set_logged_in(False)
            entries = self.entries_by_id()
            items = self.normalize_items()
            task_ids = self.queue_batch_status(items)
            if not task_ids:
                self.log_info("日常任务没有已选任务, 跳过执行")
                return True
            batch = {
                item["id"]: (self.task_for_id(item["id"]), entries[item["id"]].schedule_for(item))
                for item in items
                if item["enabled"]
            }
            # Reject a known conflict before starting any child. Eligibility can
            # still change as a long batch crosses the daily refresh.
            day, results = self._current_progress()
            if any(
                _task_is_busy(task) and not _skip_reason(schedule, day, results.get(key))
                for key, (task, schedule) in batch.items()
            ):
                self.log_warning("日常任务中的任务已在运行或排队, 跳过重复入队")
                return False

            self.log_info("开始执行日常任务")
            for task_id, (task, schedule) in batch.items():
                day, results = self._current_progress()
                reason = _skip_reason(schedule, day, results.get(task_id))
                if reason:
                    skip_reasons[task_id] = reason
                    self.task_status[task_id] = _RoutineStatus.SKIPPED
                    continue
                if _task_is_busy(task):
                    self.log_warning("日常任务中的任务已在运行或排队, 跳过重复入队")
                    return False
                self._execute_routine_item(task_id, task)
                status = self.task_status[task_id]
                if task is None or status == _RoutineStatus.FAILED:
                    continue
                self._record.update(date=day.isoformat(), results={**results, task_id: status})
                self._record.save_file()
            if len(skip_reasons) != len(task_ids):
                self.ensure_main(check_exit=True)
            self._print_result(skip_reasons=skip_reasons)
            self.log_info("结束执行日常任务")
            return _RoutineStatus.FAILED not in self.task_status.values()
        except TaskDisabledException:
            raise
        except Exception as error:
            self.screenshot("daily_routine_unexpected_exception")
            self._print_result(interrupted=True, skip_reasons=skip_reasons)
            self.log_error("DailyRoutineTask error", error)
            raise
        finally:
            self.clear_unfinished_statuses()

    def _execute_routine_item(self, task_id, task):
        if task is None:
            self.task_status[task_id] = _RoutineStatus.SKIPPED
            self.log_info(f"任务不支持当前语言, 跳过: {task_id}")
            return
        try:
            self._run_routine_task(task_id, task)
        except TaskDisabledException:
            raise
        except Exception as error:
            self.log_error(f"任务运行失败: {task.name}", error)
        result = self.task_status[task_id]
        if result in (_RoutineStatus.FAILED, _RoutineStatus.FAILED_NO_RETRY):
            self.screenshot(f"daily_routine_fail_{task_id}")
        if result != _RoutineStatus.SKIPPED:
            message = "任务完成" if result == _RoutineStatus.SUCCESS else "任务失败"
            self.log_info(f"{message}: {task.name}")

    def _run_routine_task(self, task_id, task, *, single_request: _SingleTaskRequest | None = None):
        self.task_status[task_id] = _RoutineStatus.RUNNING
        try:
            task.info_clear()
            task.daily_failure_retryable = True
            self.info_set("当前任务", task.name)
            if single_request is None:
                self.log_info(f"开始任务: {task.name}")
            else:
                single_request.started = True
                super().run()
            self.ensure_main(check_exit=True)
            with self._active_task_context(task_id, task):
                result = task.do_run()
                if single_request is None and hasattr(task, "on_daily_end"):
                    task.on_daily_end(result)
        except TaskDisabledException:
            raise
        except Exception as error:
            self.task_status[task_id] = _RoutineStatus.FAILED
            task.info_set("Error", str(error))
            raise
        if result is None:
            self.task_status[task_id] = _RoutineStatus.SKIPPED
        elif not result and not task.daily_failure_retryable:
            self.task_status[task_id] = _RoutineStatus.FAILED_NO_RETRY
        else:
            self.task_status[task_id] = _RoutineStatus.SUCCESS if result else _RoutineStatus.FAILED

    def _print_result(self, interrupted=False, skip_reasons=None):
        chinese = self.is_chinese()
        state_texts = REPORT_STATES_ZH if chinese else REPORT_STATES_EN
        results = {"success": [], "failed": [], "skipped": []}
        items = {status: [] for status in results}
        for task_id, status in self.task_status.items():
            if status == _RoutineStatus.FAILED_NO_RETRY:
                status = _RoutineStatus.FAILED
            if status not in results:
                continue
            task = self.task_for_id(task_id)
            name = task.name if task is not None else task_id
            if task is not None and getattr(self, "_app", None) is not None:
                name = self.tr(name)
            if skip_reasons and task_id in skip_reasons:
                name += f" ({state_texts[skip_reasons[task_id]]})"
            results[status].append(name)
            if status == _RoutineStatus.FAILED and task is not None:
                reason = task.info.get(self.INFO_DAILY_FAILURE_REASON)
                items[status].append(format_failed_item(name, reason))
            else:
                items[status].append(f"• {name}")

        for status, names in results.items():
            self.info_set(status, str(names))
        template = DAILY_RESULT_TEMPLATE_ZH if chinese else DAILY_RESULT_TEMPLATE_EN
        if interrupted:
            status = "interrupted"
        elif results["failed"]:
            status = "completed_with_failures"
        else:
            status = "completed"
        sections = {key: "\n".join(lines) or state_texts["empty"] for key, lines in items.items()}
        report = template.format(
            state=state_texts[status],
            success_count=len(results["success"]),
            failed_count=len(results["failed"]),
            skipped_count=len(results["skipped"]),
            **sections,
        )

        if not self.config.get(self.CONF_BOT_ON_FAILURE, True) or status != "completed":
            self.log_bot_info(report)
        else:
            self.log_info(report)

    @contextmanager
    def _active_task_context(self, task_id, task):
        task_config = self.daily_task_config(task_id, task)
        previous_task = self._active_routine_task
        previous_interval = self.sleep_check_interval
        original_config = task.config
        self._active_routine_task = task
        self.sleep_check_interval = task.sleep_check_interval
        task.config = task_config
        uses_daily_stamina = task_id in ("daily_anomaly", _ANOMALY_HUNTER_ID)
        if uses_daily_stamina:
            task.daily_stamina_config = self.config
        try:
            yield task
        finally:
            if uses_daily_stamina:
                task.daily_stamina_config = None
            task.config = original_config
            self._active_routine_task = previous_task
            self.sleep_check_interval = previous_interval

    def sleep_check(self):
        if self._active_routine_task is not None:
            return self._active_routine_task.sleep_check()
        return super().sleep_check()
