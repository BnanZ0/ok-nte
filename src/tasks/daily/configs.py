"""Daily routine settings, child task configuration and execution records."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import dataclass
from threading import Lock

from ok import Logger
from ok.util.config import Config
from ok.util.file import write_json_file

logger = Logger.get_logger(__name__)
_writer = ThreadPoolExecutor(max_workers=1, thread_name_prefix="DailySettings")
_save_lock = Lock()


class RoutineConfig(Config):
    """Save settings from the daily page in order on a background thread."""

    # Task reload constructs the new task before destroying the old one.
    _last_write = None

    def __init__(self, name, default, *, validator=None):
        self.flush()
        super().__init__(name, default, validator=validator)

    def save_file(self):
        # Both the executor and the UI can edit settings. Never serialize a live dict.
        with _save_lock:
            RoutineConfig._last_write = _writer.submit(
                self._write, self.config_file, deepcopy(dict(self))
            )

    @staticmethod
    def _write(path, values):
        try:
            write_json_file(path, values)
        except Exception as error:
            logger.error(f"Failed to save daily settings: {type(error).__name__}")

    @staticmethod
    def flush():
        with _save_lock:
            pending = RoutineConfig._last_write
        if pending is not None:
            pending.result()


class DailyTaskConfigStore(RoutineConfig):
    """Keep child settings separate from each task's standalone configuration."""

    def verify_config(self, current, default_config):
        # Plugin IDs may be absent at startup. Each task validates its own values on access.
        defaults = {task_id: {} for task_id in current}
        defaults.update(default_config)
        return super().verify_config(current, defaults)

    def reconcile(self, entries):
        defaults = {task_id: {} for task_id in entries}
        if super().verify_config(self, defaults):
            self.save_file()


@dataclass
class DailyTaskSchema:
    default_config: dict
    config_description: dict
    config_type: dict

    @classmethod
    def from_task(cls, entry, task):
        setup_config = getattr(entry.task_class, "setup_config", None)
        if callable(setup_config):
            schema = cls({}, {}, {})
            setup_config(schema, daily=entry.daily_config)
            return schema
        # Form metadata is read-only. Copying bound callbacks would clone the plugin instance.
        return cls(task.default_config, task.config_description, task.config_type)


class DailyTaskConfig(Config):
    """Editable view of one child's settings in the shared daily store."""

    def __init__(self, store, task_id, task, default_config):
        self.store = store
        self.task_id = task_id
        self.default = deepcopy(default_config)
        self.validator = getattr(task, "validate", None)
        stored_values = deepcopy(store.get(task_id, {}))
        if self.verify_config(stored_values, self.default):
            self.save_file()

    def save_file(self):
        self.store[self.task_id] = deepcopy(dict(self))


def load_daily_record() -> Config:
    """Persist progress synchronously before the next child starts."""
    return Config("DailyRoutineSuccess", {"date": "", "results": {}})
