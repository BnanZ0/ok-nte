import re
import unicodedata
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from itertools import islice
from threading import Lock

from ok import TaskDisabledException, og
from ok.util.config import Config

from src.tasks.BaseNTETask import BaseNTETask
from src.tasks.BaseStaminaTask import BaseStaminaTask
from src.tasks.daily.CinemaDateTask import CinemaDateTask
from src.tasks.daily.CoffeeTask import CoffeeTask
from src.tasks.daily.DailyClaimTask import DailyClaimTask
from src.tasks.daily.DailyNightsTask import DailyNightsTask
from src.tasks.daily.FountainTask import FountainTask
from src.tasks.daily.FurnitureTask import FurnitureTask
from src.tasks.daily.GiftTask import GiftTask
from src.tasks.daily.StoreTask import StoreTask
from src.tasks.NTEOneTimeTask import NTEOneTimeTask
from src.tasks.onetime.AnomalyHunter import AnomalyHunter
from src.tasks.onetime.AnomalyPilgrimage import AnomalyPilgrimage
from src.tasks.onetime.AnomalyTask import AnomalyTask

__all__ = [
    "DailyRoutineEntry",
    "DailyRoutineTask",
    "format_failed_item",
    "register_daily_task",
    "selection_is_complete",
]


@dataclass(frozen=True)
class DailyRoutineEntry:
    task_id: str
    task_class: type
    enabled_by_default: bool = False
    exclusive_group: str | None = None
    daily_config: bool = False


def register_daily_task(
    task_id: str,
    *,
    enabled_by_default: bool = False,
    exclusive_group: str | None = None,
    daily_config: bool = False,
):
    """Declare a loaded one-time task as a daily routine option."""
    if not task_id.strip():
        raise ValueError("Daily task ID cannot be empty")

    def decorate(cls):
        cls.daily_routine_entry = DailyRoutineEntry(
            task_id, cls, enabled_by_default, exclusive_group, daily_config
        )
        return cls

    return decorate


_ANOMALY_HUNTER_ID = "daily_anomaly_hunter"

DAILY_ROUTINE_ENTRIES = (
    DailyRoutineEntry("anomaly_pilgrimage", AnomalyPilgrimage, daily_config=True),
    DailyRoutineEntry("daily_anomaly", AnomalyTask, True, "daily_anomaly", daily_config=True),
    DailyRoutineEntry(_ANOMALY_HUNTER_ID, AnomalyHunter, False, "daily_anomaly", daily_config=True),
    DailyRoutineEntry("coffee", CoffeeTask),
    DailyRoutineEntry("daily_claim", DailyClaimTask, True),
    DailyRoutineEntry("cinema_date", CinemaDateTask),
    DailyRoutineEntry("fountain", FountainTask),
    DailyRoutineEntry("furniture", FurnitureTask),
    DailyRoutineEntry("gift", GiftTask),
    DailyRoutineEntry("daily_999", DailyNightsTask),
    DailyRoutineEntry("store_purchase", StoreTask),
)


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
    "empty": "无",
}

REPORT_STATES_EN = {
    "completed": "✅ Completed",
    "completed_with_failures": "⚠️ Finished with failures",
    "interrupted": "❌ Interrupted",
    "already_done": "already completed today",
    "already_skipped": "already skipped today",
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


def selected_routine_tasks(routine_task):
    tasks = []
    for item in routine_task.normalize_items():
        if not item["enabled"]:
            continue
        if task := routine_task.task_for_id(item["id"]):
            tasks.append(task)
    return tasks


def routine_has_active_tasks(tasks):
    return any(task.enabled or task.running for task in tasks)


def start_routine_tasks(start_controller, routine_task):
    return start_controller.do_start(routine_task)


@dataclass
class _DailyTaskSchema:
    default_config: dict
    config_description: dict
    config_type: dict


class _RoutineStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCESS = "success"
    FAILED = "failed"
    SKIPPED = "skipped"


@dataclass
class _SingleTaskRequest:
    task_id: str
    started: bool = False
    cancelled: bool = False


class _DailyConfigStore(Config):
    def verify_config(self, current, default_config):
        # Plugin IDs may be absent at startup. Each task validates its own values on access.
        defaults = {task_id: {} for task_id in current}
        defaults.update(default_config)
        return super().verify_config(current, defaults)

    def reconcile(self, entries):
        defaults = {task_id: {} for task_id in entries}
        if super().verify_config(self, defaults):
            self.save_file()


class _DailyTaskConfig(Config):
    """A task config view persisted in the daily routine task-config store."""

    def __init__(self, routine_task, task_id, task, default_config):
        self.routine_task = routine_task
        self.task_id = task_id
        self.task = task
        self.default = deepcopy(default_config)
        self.validator = getattr(task, "validate", None)
        dict.__init__(self)
        stored_values = deepcopy(routine_task.routine_task_configs.get(task_id, {}))
        if self.verify_config(stored_values, self.default):
            self.save_file()

    def save_file(self):
        self.routine_task.routine_task_configs[self.task_id] = deepcopy(dict(self))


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
        return {entry.task_id: {} for entry in DAILY_ROUTINE_ENTRIES}

    def entries_by_id(self):
        entries = {entry.task_id: entry for entry in DAILY_ROUTINE_ENTRIES}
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

    def queue_batch_status(self):
        task_ids = [item["id"] for item in self.normalize_items() if item["enabled"]]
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

    def on_create(self):
        self._plugin_configs_checked = False
        self._record_lock = Lock()
        self.routine_task_configs = _DailyConfigStore(
            self.TASK_CONFIGS_FILE_NAME,
            self.default_task_configs(),
        )
        self._record = Config("DailyRoutineSuccess", {"date": "", "results": {}})
        hunter_config = self.routine_task_configs[_ANOMALY_HUNTER_ID]
        target_key = AnomalyHunter.CONF_HUNTER_TARGET
        target = hunter_config.get(target_key)
        migrated = AnomalyHunter.migrate_target(target)
        if migrated != target:
            self.routine_task_configs[_ANOMALY_HUNTER_ID] = {**hunter_config, target_key: migrated}

    def _game_day(self):
        now = datetime.now().astimezone()
        hour = self.monthly_card_config["Monthly Card Time"] % 24
        return (now - timedelta(hours=hour)).date().isoformat()

    def _results_for_day(self, day):
        if self._record.get("date") == day:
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
        if not self._results_for_day(self._game_day()):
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
        raw_item_list = raw_items if isinstance(raw_items, list) else []
        normalized = []
        seen = set()
        enabled_groups = set()
        for item in raw_item_list:
            if not isinstance(item, dict):
                continue
            task_id = item.get("id")
            if not isinstance(task_id, str) or not task_id or task_id in seen:
                continue
            seen.add(task_id)
            if task_id not in entries:
                if not prune_missing:
                    normalized.append(item)
                continue
            group = entries[task_id].exclusive_group
            enabled = bool(item.get("enabled", False)) and group not in enabled_groups
            if enabled and group:
                enabled_groups.add(group)
            normalized.append({"id": task_id, "enabled": enabled})

        # Insert missing tasks after their default predecessor without moving saved tasks.
        insert_at = 0
        for task_id, entry in entries.items():
            if task_id in seen:
                insert_at = next(
                    index + 1 for index, item in enumerate(normalized) if item["id"] == task_id
                )
                continue
            group = entry.exclusive_group
            enabled = entry.enabled_by_default and group not in enabled_groups
            if enabled and group:
                enabled_groups.add(group)
            normalized.insert(insert_at, {"id": task_id, "enabled": enabled})
            insert_at += 1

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
        entries = self.entries_by_id()
        if task_id not in entries:
            return self.normalize_items()

        items = self.normalize_items()
        for item in items:
            if item["id"] == task_id:
                item["enabled"] = enabled
            elif enabled and entries[task_id].exclusive_group:
                other = entries[item["id"]]
                if other.exclusive_group == entries[task_id].exclusive_group:
                    item["enabled"] = False
        return self.set_items(items)

    def set_all_available_items_selected(self, selected):
        items = self.normalize_items()
        available_ids = {item["id"] for item in items if self.task_for_id(item["id"]) is not None}
        if not selected:
            return self.set_items(
                [
                    {
                        "id": item["id"],
                        "enabled": False if item["id"] in available_ids else item["enabled"],
                    }
                    for item in items
                ]
            )

        entries = self.entries_by_id()
        selected_groups = {
            entries[item["id"]].exclusive_group: item["id"]
            for item in items
            if item["id"] in available_ids
            and item["enabled"]
            and entries[item["id"]].exclusive_group
        }
        assigned_groups = set()
        for item in items:
            if item["id"] not in available_ids:
                continue
            group = entries[item["id"]].exclusive_group
            if not group:
                item["enabled"] = True
            elif group not in assigned_groups:
                item["enabled"] = selected_groups.get(group, item["id"]) == item["id"]
                if item["enabled"]:
                    assigned_groups.add(group)
            else:
                item["enabled"] = False
        return self.set_items(items)

    def set_available_item_order(self, ordered_task_ids):
        items = self.normalize_items()
        available_ids = {item["id"] for item in items if self.task_for_id(item["id"]) is not None}
        if set(ordered_task_ids) != available_ids or len(ordered_task_ids) != len(available_ids):
            return items

        items_by_id = {item["id"]: item for item in items}
        hidden_by_position = [[] for _ in range(len(ordered_task_ids) + 1)]
        visible_position = 0
        for item in items:
            if item["id"] in available_ids:
                visible_position += 1
            else:
                hidden_by_position[visible_position].append(item)

        reordered = []
        for index, task_id in enumerate(ordered_task_ids):
            reordered.extend(hidden_by_position[index])
            reordered.append(items_by_id[task_id])
        reordered.extend(hidden_by_position[-1])
        return self.set_items(reordered)

    def reset_items(self):
        return self.set_items(self.default_items())

    def task_for_id(self, task_id):
        entry = self.entries_by_id().get(task_id)
        return self.get_task_by_class(entry.task_class) if entry is not None else None

    def daily_task_schema(self, task_id, task):
        entry = self.entries_by_id()[task_id]
        setup_config = getattr(entry.task_class, "setup_config", None)
        if callable(setup_config):
            schema = _DailyTaskSchema({}, {}, {})
            setup_config(schema, daily=entry.daily_config)
            return schema
        return _DailyTaskSchema(
            deepcopy(task.default_config),
            deepcopy(task.config_description),
            deepcopy(task.config_type),
        )

    def daily_task_config(self, task_id, task, schema=None):
        if schema is None:
            schema = self.daily_task_schema(task_id, task)
        return _DailyTaskConfig(self, task_id, task, schema.default_config)

    @contextmanager
    def daily_task_card_context(self, task_id, task):
        schema = self.daily_task_schema(task_id, task)
        original_config = task.config
        original_default = task.default_config
        original_description = task.config_description
        original_type = task.config_type
        task.config = self.daily_task_config(task_id, task, schema)
        task.default_config = schema.default_config
        task.config_description = schema.config_description
        task.config_type = schema.config_type
        try:
            yield task
        finally:
            task.config = original_config
            task.default_config = original_default
            task.config_description = original_description
            task.config_type = original_type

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
                if task is None or task.enabled or task.running:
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
            task_ids = self.queue_batch_status()
            if not task_ids:
                self.log_info("日常任务没有已选任务，跳过执行")
                return True
            tasks = {task_id: self.task_for_id(task_id) for task_id in task_ids}
            if routine_has_active_tasks(task for task in tasks.values() if task is not None):
                self.log_warning("日常任务中的任务已在运行或排队，跳过重复入队")
                return False
            self.log_info("开始执行日常任务")
            for task_id, task in tasks.items():
                # Attribute a task spanning the refresh to the day it started.
                with self._record_lock:
                    day = self._game_day()
                    results = self._results_for_day(day)
                previous = results.get(task_id)
                if previous in (_RoutineStatus.SUCCESS, _RoutineStatus.SKIPPED):
                    skip_reasons[task_id] = (
                        "already_done" if previous == _RoutineStatus.SUCCESS else "already_skipped"
                    )
                    self.task_status[task_id] = _RoutineStatus.SKIPPED
                    continue
                self._execute_routine_item(task_id, task)
                status = self.task_status[task_id]
                if task is None or status == _RoutineStatus.FAILED:
                    continue
                self._record.update(date=day, results={**results, task_id: status})
                self._record.save_file()
            if len(skip_reasons) != len(tasks):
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
        if result == _RoutineStatus.FAILED:
            self.screenshot(f"daily_routine_fail_{task_id}")
        if result != _RoutineStatus.SKIPPED:
            message = "任务完成" if result == _RoutineStatus.SUCCESS else "任务失败"
            self.log_info(f"{message}: {task.name}")

    def _run_routine_task(self, task_id, task, *, single_request: _SingleTaskRequest | None = None):
        self.task_status[task_id] = _RoutineStatus.RUNNING
        try:
            task.info_clear()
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
        else:
            self.task_status[task_id] = _RoutineStatus.SUCCESS if result else _RoutineStatus.FAILED

    def _print_result(self, interrupted=False, skip_reasons=None):
        chinese = self.is_chinese()
        state_texts = REPORT_STATES_ZH if chinese else REPORT_STATES_EN
        results = {"success": [], "failed": [], "skipped": []}
        items = {status: [] for status in results}
        for task_id, status in self.task_status.items():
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
    def _active_task_context(self, task_id, task, task_config=None):
        if task_config is None:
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
