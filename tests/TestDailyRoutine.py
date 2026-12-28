import tempfile
import unittest
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock
from types import SimpleNamespace
from unittest.mock import Mock, patch

from ok import TaskDisabledException, og
from ok.util.config import Config
from ok.util.file import read_json_file, write_json_file

from src.combat.BaseCombatTask import BaseCombatTask, SleepCheckSkip
from src.tasks.BaseNTETask import BaseNTETask
from src.tasks.BaseStaminaTask import BaseStaminaTask, DailyActivity
from src.tasks.daily.DailyRoutineTask import (
    DAILY_ROUTINE_ENTRIES,
    FAILED_REASON_MAX_WIDTH,
    DailyRoutineEntry,
    DailyRoutineTask,
    _display_width,
    format_failed_item,
    register_daily_task,
    routine_has_active_tasks,
    selected_routine_tasks,
    selection_is_complete,
    start_routine_tasks,
)
from src.tasks.NTEOneTimeTask import NTEOneTimeTask
from src.tasks.onetime.AnomalyHunter import AnomalyHunter
from src.tasks.onetime.AnomalyTask import AnomalyTask


@contextmanager
def _temporary_config_folder():
    with tempfile.TemporaryDirectory() as folder, patch.object(Config, "config_folder", folder):
        yield Path(folder)


def _new_routine():
    task = object.__new__(DailyRoutineTask)
    task.config = {}
    task._enabled = task.running = False
    task.single_task_request = None
    task.task_status = {}
    task.monthly_card_config = {"Monthly Card Time": 5}
    task._record_lock = Lock()
    task._record = {}
    task._executor = SimpleNamespace(onetime_tasks=[])
    return task


class TestDailyRoutineConfig(unittest.TestCase):
    def _routine_task(self, items):
        task = _new_routine()
        task.config = {DailyRoutineTask.CONF_ITEMS: items}
        task.routine_task_configs = {}
        return task

    def test_normalize_inserts_missing_items_without_reordering_saved_items(self):
        saved = [{"id": "daily_claim", "enabled": False}, {"id": "coffee", "enabled": True}]
        task = self._routine_task(saved)

        items = task.normalize_items()

        self.assertEqual(items[0], {"id": "anomaly_pilgrimage", "enabled": False})
        self.assertEqual([item for item in items if item["id"] in {"daily_claim", "coffee"}], saved)
        claim_index = items.index(saved[0])
        self.assertEqual(
            [item["id"] for item in items[claim_index + 1 : claim_index + 3]],
            ["cinema_date", "fountain"],
        )
        self.assertEqual(len(items), len(task.entries_by_id()))
        self.assertIn({"id": "daily_anomaly", "enabled": True}, items)
        self.assertEqual(task.normalize_items(), items)

    def test_normalize_keeps_saved_exclusive_selection_when_adding_a_default(self):
        task = self._routine_task([{"id": "daily_anomaly_hunter", "enabled": True}])

        items = task.normalize_items()

        self.assertIn({"id": "daily_anomaly", "enabled": False}, items)
        self.assertIn({"id": "daily_anomaly_hunter", "enabled": True}, items)

    def test_normalize_keeps_first_enabled_task_in_exclusive_group(self):
        task = self._routine_task(
            [
                {"id": "daily_anomaly_hunter", "enabled": True},
                {"id": "daily_anomaly", "enabled": True},
            ]
        )

        items = task.normalize_items()
        enabled = {item["id"] for item in items if item["enabled"]}

        self.assertIn("daily_anomaly_hunter", enabled)
        self.assertNotIn("daily_anomaly", enabled)

    def test_anomaly_routine_entries_use_the_original_task_classes(self):
        entries = _new_routine().entries_by_id()

        self.assertIs(entries["daily_anomaly"].task_class, AnomalyTask)
        self.assertIs(entries["daily_anomaly_hunter"].task_class, AnomalyHunter)

    def test_on_create_uses_a_separate_task_config_store(self):
        task = self._routine_task([])
        with _temporary_config_folder() as folder:
            task.on_create()
            self.assertEqual(task.routine_task_configs, task.default_task_configs())
            self.assertTrue((folder / "DailyRoutineTaskConfigs.json").is_file())
            self.assertEqual(task._record["results"], {})

    def test_reset_today_rejects_busy_requests_and_preserves_settings(self):
        task = self._routine_task([{"id": "coffee", "enabled": True}])
        task.tr = lambda text: f"tr:{text}"
        task.log_warning = Mock()
        controller = SimpleNamespace(is_task_pending=lambda candidate: candidate is task)
        with (
            _temporary_config_folder(),
            patch.object(og, "app", SimpleNamespace(start_controller=controller)),
        ):
            task.on_create()
            task.routine_task_configs["coffee"] = {"option": True}
            task._record["date"] = task._game_day()
            task._record["results"] = {"coffee": "success"}
            task._request_reset_today()
            task.log_warning.assert_called_once_with(
                "tr:任务正在启动、排队或运行中, 暂时无法重置今日日常记录", notify=True
            )
            controller.is_task_pending = lambda candidate: False
            for attribute in ("_enabled", "running"):
                setattr(task, attribute, True)
                self.assertFalse(task.reset_today())
                setattr(task, attribute, False)
            task.request_single_task("coffee")
            self.assertFalse(task.reset_today())
            task.single_task_request = None
            task.clear_unfinished_statuses()
            self.assertEqual(
                read_json_file(task._record.config_file)["results"], {"coffee": "success"}
            )
            task.log_warning.reset_mock()
            self.assertTrue(task.reset_today())
            task.log_warning.assert_not_called()
            self.assertEqual(task.config[task.CONF_ITEMS], [{"id": "coffee", "enabled": True}])
            self.assertEqual(task.routine_task_configs["coffee"], {"option": True})
            task._request_reset_today()
            task.log_warning.assert_called_once_with("tr:今日暂无可重置的日常记录", notify=True)

    def test_saved_plugin_choices_survive_creation_before_plugin_registration(self):
        task = self._routine_task([])
        defaults = task.default_items()
        saved = defaults.copy()
        saved[1:1] = [{"id": "plugin_on", "enabled": True}, {"id": "plugin_off", "enabled": False}]
        entries = (
            *DAILY_ROUTINE_ENTRIES,
            DailyRoutineEntry("plugin_off", object, enabled_by_default=True),
            DailyRoutineEntry("plugin_on", object, enabled_by_default=False),
        )
        with (
            tempfile.TemporaryDirectory() as tmpdir,
            patch(
                "ok.util.config.get_relative_path",
                side_effect=lambda folder, name: str(Path(tmpdir) / name),
            ),
        ):
            path = Path(tmpdir) / "DailyRoutineTask.json"
            write_json_file(path, {task.CONF_ITEMS: saved})
            task.config = Config("DailyRoutineTask", {task.CONF_ITEMS: defaults})
            task.on_create()
            self.assertEqual(read_json_file(path)[task.CONF_ITEMS], saved)

            with patch("src.tasks.daily.DailyRoutineTask.DAILY_ROUTINE_ENTRIES", entries):
                self.assertEqual(task.normalize_items(), saved)
                self.assertEqual(
                    task.queue_batch_status(), [item["id"] for item in saved if item["enabled"]]
                )

    def test_first_run_prunes_only_tasks_missing_at_execution(self):
        @register_daily_task("cultivation_goal", daily_config=True, exclusive_group="daily_anomaly")
        class Plugin:
            @staticmethod
            def setup_config(schema, *, daily):
                schema.default_config = {"weekly": False} if daily else {}

        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(NTEOneTimeTask, "run"),
            patch(
                "ok.util.config.get_relative_path",
                side_effect=lambda _, name: str(Path(folder) / name),
            ),
        ):

            def start():
                task = self._routine_task([])
                task.config = Config("DailyRoutineTask", {task.CONF_ITEMS: task.default_items()})
                task.on_create()
                task.task_status = {}
                task.single_task_request = None
                task.do_run = Mock()
                return task

            task = start()
            plugin = Plugin()
            task.executor.onetime_tasks.append(plugin)
            task.run()
            task.set_item_enabled("cultivation_goal", True)
            task.daily_task_config("cultivation_goal", plugin)["weekly"] = True
            self.assertNotIn("daily_anomaly", task.queue_batch_status())

            task = start()
            task.set_item_enabled("coffee", True)
            self.assertNotIn("cultivation_goal", task.queue_batch_status())
            path = Path(folder) / "DailyRoutineTaskConfigs.json"
            self.assertEqual(read_json_file(path)["cultivation_goal"], {"weekly": True})

            @register_daily_task(
                "cultivation_goal", daily_config=True, exclusive_group="daily_anomaly"
            )
            class Reloaded(Plugin):
                pass

            child = Reloaded()
            task.executor.onetime_tasks.append(child)
            task.run()
            self.assertIs(task.entries_by_id()["cultivation_goal"].task_class, Reloaded)
            self.assertIn("cultivation_goal", task.queue_batch_status())
            self.assertTrue(task.daily_task_config("cultivation_goal", child)["weekly"])
            task.executor.onetime_tasks.clear()
            self.assertNotIn("cultivation_goal", task.entries_by_id())
            task.run()
            self.assertIn("cultivation_goal", read_json_file(path))
            task = start()
            task.normalize_items()
            self.assertIn("cultivation_goal", read_json_file(path))
            task.run()
            self.assertNotIn("cultivation_goal", read_json_file(path))
            saved = read_json_file(Path(folder) / "DailyRoutineTask.json")[task.CONF_ITEMS]
            self.assertNotIn("cultivation_goal", [item["id"] for item in saved])
            self.assertIn({"id": "coffee", "enabled": True}, saved)

    def test_duplicate_daily_ids_cannot_replace_existing_entries(self):
        @register_daily_task("coffee")
        class Conflict:
            pass

        @register_daily_task("plugin")
        class First:
            pass

        @register_daily_task("plugin")
        class Second:
            pass

        task = self._routine_task([])
        task.log_error_gated = Mock()
        task.executor.onetime_tasks.extend([Conflict(), First(), Second()])
        entries = task.entries_by_id()
        self.assertIsNot(entries["coffee"].task_class, Conflict)
        self.assertIs(entries["plugin"].task_class, First)
        self.assertEqual(task.log_error_gated.call_count, 2)

    def test_daily_task_config_is_saved_separately_without_changing_normal_config(self):
        routine_task = self._routine_task([])
        normal_config = {"领取邮件": True}
        candidate = SimpleNamespace(
            config=normal_config,
            default_config={"领取邮件": True},
            config_description={},
            config_type={},
        )

        config = routine_task.daily_task_config("daily_claim", candidate)
        config["领取邮件"] = False

        self.assertEqual(normal_config, {"领取邮件": True})
        self.assertEqual(
            routine_task.routine_task_configs["daily_claim"],
            {"领取邮件": False},
        )

    def test_daily_anomaly_schema_hides_normal_reward_count(self):
        routine_task = self._routine_task([])
        candidate = SimpleNamespace(
            default_config={BaseNTETask.CONF_CLAIM_REWARD_COUNT: 0},
            config_description={BaseNTETask.CONF_CLAIM_REWARD_COUNT: "normal"},
            config_type={},
        )

        schema = routine_task.daily_task_schema("daily_anomaly", candidate)

        self.assertNotIn(AnomalyTask.CONF_STAMINA_TARGET, schema.default_config)
        self.assertIn(AnomalyTask.CONF_CYCLEB_TASK_MODE, schema.default_config)
        self.assertNotIn(BaseNTETask.CONF_CLAIM_REWARD_COUNT, schema.default_config)
        self.assertNotIn(BaseNTETask.CONF_CLAIM_REWARD_COUNT, schema.config_description)

    def test_legacy_anomaly_target_is_discarded_without_migration(self):
        routine_task = self._routine_task([])
        routine_task.routine_task_configs = {
            "daily_anomaly": {
                AnomalyTask.CONF_TASK_TYPE: AnomalyTask.TASK_EXP_COIN,
                AnomalyTask.CONF_STAMINA_TARGET: 120,
            }
        }
        candidate = SimpleNamespace(
            default_config={BaseNTETask.CONF_CLAIM_REWARD_COUNT: 0},
            config_description={},
            config_type={},
        )

        routine_task.daily_task_config("daily_anomaly", candidate)

        saved = routine_task.routine_task_configs["daily_anomaly"]
        self.assertNotIn(AnomalyTask.CONF_STAMINA_TARGET, saved)
        self.assertNotIn(AnomalyTask.CONF_STAMINA_TARGET, routine_task.config)

    def test_daily_anomaly_cycle_is_saved_to_the_routine_config(self):
        task = _new_routine()
        task.routine_task_configs = {}
        task.task_status = {"daily_anomaly": "pending"}
        task._active_routine_task = None
        task.sleep_check_interval = 1
        task.info_set = Mock()
        task.log_info = Mock()
        task.log_error = Mock()
        task.log_warning = Mock()
        task.screenshot = Mock()
        task.ensure_main = Mock()
        normal_config = {BaseNTETask.CONF_CLAIM_REWARD_COUNT: 3}
        observed = {}

        def on_daily_end(result):
            observed["config"] = child.config
            child.config[AnomalyTask.CONF_CYCLEB_TASK_MODE] = AnomalyTask.CYCLE_SUB_TASK

        child = SimpleNamespace(
            name=AnomalyTask.TASK_NAME,
            enabled=False,
            running=False,
            sleep_check_interval=1,
            config=normal_config,
            default_config={BaseNTETask.CONF_CLAIM_REWARD_COUNT: 0},
            config_description={BaseNTETask.CONF_CLAIM_REWARD_COUNT: "normal"},
            config_type={},
            info_clear=Mock(),
            do_run=Mock(return_value=True),
            on_daily_end=Mock(side_effect=on_daily_end),
        )
        task._execute_routine_item("daily_anomaly", child)

        self.assertIs(child.config, normal_config)
        self.assertIsNot(observed["config"], normal_config)
        self.assertIn(
            AnomalyTask.CONF_CYCLEB_TASK_MODE,
            task.routine_task_configs["daily_anomaly"],
        )
        self.assertNotIn(
            BaseNTETask.CONF_CLAIM_REWARD_COUNT,
            task.routine_task_configs["daily_anomaly"],
        )
        self.assertNotIn(
            AnomalyTask.CONF_STAMINA_TARGET, task.routine_task_configs["daily_anomaly"]
        )
        child.do_run.assert_called_once_with()
        child.info_clear.assert_called_once_with()
        child.on_daily_end.assert_called_once_with(True)

    def test_selected_tasks_follow_persisted_order(self):
        first = Mock(enabled=False, running=False)
        second = Mock(enabled=False, running=False)
        task = self._routine_task(
            [
                {"id": "daily_claim", "enabled": True},
                {"id": "coffee", "enabled": True},
            ]
        )
        task.task_for_id = Mock(side_effect=[first, second, *[Mock() for _ in range(8)]])

        selected = selected_routine_tasks(task)

        self.assertEqual(selected[:2], [first, second])

    def test_selected_tasks_skip_tasks_unavailable_in_the_current_language(self):
        task = self._routine_task(
            [
                {"id": entry.task_id, "enabled": entry.task_id == "coffee"}
                for entry in DAILY_ROUTINE_ENTRIES
            ]
        )
        task.task_for_id = Mock(return_value=None)

        self.assertEqual(selected_routine_tasks(task), [])

    def test_select_all_preserves_the_selected_later_exclusive_item(self):
        task = self._routine_task(
            [
                {"id": "daily_anomaly", "enabled": False},
                {"id": "daily_anomaly_hunter", "enabled": True},
            ]
        )
        task.task_for_id = lambda _task_id: object()

        items = task.set_all_available_items_selected(True)
        enabled = {item["id"] for item in items if item["enabled"]}

        self.assertIn("daily_anomaly_hunter", enabled)
        self.assertNotIn("daily_anomaly", enabled)
        self.assertTrue(selection_is_complete(items, task.entries_by_id()))

    def test_full_selection_accepts_one_choice_per_exclusive_group(self):
        entries = _new_routine().entries_by_id()
        items = [
            {
                "id": entry.task_id,
                "enabled": entry.exclusive_group is None or entry.task_id == "daily_anomaly",
            }
            for entry in entries.values()
        ]

        self.assertTrue(selection_is_complete(items, entries))

        for item in items:
            if item["id"] == "daily_anomaly":
                item["enabled"] = False

        self.assertFalse(selection_is_complete(items, entries))

    def test_enabling_an_exclusive_item_disables_its_peer(self):
        task = self._routine_task(
            [
                {"id": "daily_anomaly", "enabled": True},
                {"id": "daily_anomaly_hunter", "enabled": False},
            ]
        )

        items = task.set_item_enabled("daily_anomaly_hunter", True)

        enabled = {item["id"] for item in items if item["enabled"]}
        self.assertIn("daily_anomaly_hunter", enabled)
        self.assertNotIn("daily_anomaly", enabled)

    def test_select_all_only_changes_tasks_available_in_the_current_language(self):
        task = self._routine_task(
            [
                {"id": "daily_claim", "enabled": False},
                {"id": "gift", "enabled": True},
            ]
        )
        task.task_for_id = Mock(side_effect=lambda task_id: None if task_id == "gift" else Mock())

        items = task.set_all_available_items_selected(False)

        self.assertFalse(next(item for item in items if item["id"] == "daily_claim")["enabled"])
        self.assertTrue(next(item for item in items if item["id"] == "gift")["enabled"])

    def test_daily_anomaly_hunter_migrates_saved_boss_before_opening_task_config(self):
        routine_task = self._routine_task([])
        task_id = "daily_anomaly_hunter"
        target_key = AnomalyHunter.CONF_HUNTER_TARGET
        hunter = object.__new__(AnomalyHunter)
        schema = routine_task.daily_task_schema(task_id, hunter)
        hunter.default_config = schema.default_config
        hunter.config_type = schema.config_type
        stored_configs = routine_task.default_task_configs()
        stored_configs[task_id] = {**schema.default_config, target_key: "海囚"}

        with _temporary_config_folder() as folder:
            config_path = folder / "DailyRoutineTaskConfigs.json"
            write_json_file(config_path, stored_configs)
            write_json_file(folder / "DailyRoutineSuccess.json", {"date": "", "results": {}})
            with patch("ok.util.config.write_json_file", wraps=write_json_file) as write_config:
                routine_task.on_create()
                self.assertEqual(
                    read_json_file(config_path)[task_id][target_key], "Tear of the Sea"
                )
                write_config.assert_called_once()

                config = routine_task.daily_task_config(task_id, hunter, schema)

            self.assertEqual(config[target_key], "Tear of the Sea")
            write_config.assert_called_once()


class TestDailyRoutineStart(unittest.TestCase):
    def test_starts_daily_routine_task_through_the_standard_controller(self):
        routine_task = Mock(enabled=False, running=False)
        controller = Mock()
        controller.do_start.return_value = True

        started = start_routine_tasks(controller, routine_task)

        self.assertTrue(started)
        controller.do_start.assert_called_once_with(routine_task)

    def test_run_propagates_batch_result_to_executor(self):
        for result in (True, False):
            with self.subTest(result=result), patch.object(NTEOneTimeTask, "run"):
                task = _new_routine()
                task.single_task_request = None
                task._plugin_configs_checked = True
                task.task_status = {}
                task.do_run = Mock(return_value=result)

                self.assertIs(task.run(), result)

    def test_daily_routine_do_run_executes_selected_tasks_in_order_and_records_results(self):
        task = _new_routine()
        folder = self.enterContext(tempfile.TemporaryDirectory())
        task._record = Config("DailyRoutineSuccess", {"date": "", "results": {}}, folder=folder)
        task.scene = Mock()
        task.is_chinese = Mock(return_value=False)
        task.normalize_items = Mock(
            return_value=[
                {"id": "daily_claim", "enabled": True},
                {"id": "coffee", "enabled": True},
                {"id": "gift", "enabled": False},
            ]
        )
        task.log_info = Mock()
        task.log_warning = Mock()
        task.log_error = Mock()
        task.screenshot = Mock()
        task.info_set = Mock()
        task.ensure_main = Mock()
        task._active_routine_task = None
        task.sleep_check_interval = 1
        task.config = {}
        task.routine_task_configs = {}
        first = Mock(name="领取", enabled=False, running=False)
        second = Mock(name="一咖舍", enabled=False, running=False)
        for child in (first, second):
            child.info = {}
            child.info_clear = child.info.clear
            child.sleep_check_interval = 1
            child.config = {}
            child.default_config = {}
            child.config_description = {}
            child.config_type = {}
        first.do_run.return_value = True
        second.do_run.return_value = False
        task.task_for_id = Mock(
            side_effect=lambda task_id: {"daily_claim": first, "coffee": second}.get(task_id)
        )

        result = task.do_run()

        self.assertFalse(result)
        self.assertEqual(task.task_status, {"daily_claim": "success", "coffee": "failed"})
        self.assertEqual(task.ensure_main.call_count, 3)
        first.do_run.assert_called_once_with()
        second.do_run.assert_called_once_with()

    def test_active_task_context_delegates_sleep_checks(self):
        task = _new_routine()
        task._active_routine_task = None
        task.sleep_check_interval = 1
        task.config = {}
        task.routine_task_configs = {}
        normal_config = {"normal": True}
        child = SimpleNamespace(
            sleep_check_interval=0.2,
            sleep_check=Mock(),
            config=normal_config,
            default_config={"daily": True},
            config_description={},
            config_type={},
        )

        with task._active_task_context("daily_claim", child):
            self.assertIs(task._active_routine_task, child)
            self.assertEqual(task.sleep_check_interval, 0.2)
            self.assertIsNot(child.config, normal_config)
            task.sleep_check()

        child.sleep_check.assert_called_once_with()
        self.assertIsNone(task._active_routine_task)
        self.assertEqual(task.sleep_check_interval, 1)
        self.assertIs(child.config, normal_config)

    def test_daily_routine_do_run_skips_already_active_tasks(self):
        task = _new_routine()
        task.scene = Mock()
        task.normalize_items = Mock(return_value=[{"id": "daily_claim", "enabled": True}])
        task.log_info = Mock()
        task.log_warning = Mock()
        active = Mock(enabled=True, running=False)
        task.task_for_id = Mock(return_value=active)

        result = task.do_run()

        self.assertFalse(result)
        task.task_for_id.assert_called_once_with("daily_claim")
        self.assertEqual(task.task_status, {})

    def test_active_task_detection(self):
        self.assertTrue(routine_has_active_tasks([SimpleNamespace(enabled=True, running=False)]))
        self.assertTrue(routine_has_active_tasks([SimpleNamespace(enabled=False, running=True)]))
        self.assertFalse(routine_has_active_tasks([SimpleNamespace(enabled=False, running=False)]))

    def _single_item(self):
        child = Mock(
            enabled=False, running=False, config={"Option": False}, sleep_check_interval=0.2
        )
        child.info = {"previous result": 2}
        child.info_clear.side_effect = child.info.clear
        child.info_set.side_effect = child.info.__setitem__
        task = _new_routine()
        task.request_single_task("coffee")
        task._plugin_configs_checked = False
        task._prune_missing_tasks = Mock()
        task.sleep_check_interval = -1
        task._active_routine_task = None
        task.task_for_id = Mock(return_value=child)
        task.daily_task_config = Mock(return_value={"Option": True})
        task.ensure_main = Mock()
        task.info_set = Mock()
        task.do_run = Mock()
        task._print_result = Mock()
        task.log_bot_info = Mock()
        return task, child

    @patch.object(NTEOneTimeTask, "run")
    def test_single_item_uses_daily_settings_without_batch_completion(self, prepare):
        task, child = self._single_item()
        task._record = {"date": task._game_day(), "results": {"coffee": "success"}}
        original_config = child.config

        def run_child():
            self.assertEqual(task.current_task_key, "coffee")
            self.assertEqual(child.config, {"Option": True})
            self.assertEqual(child.info, {})
            return True

        child.do_run.side_effect = run_child

        task.run()

        task._prune_missing_tasks.assert_called_once_with()
        prepare.assert_called_once_with()
        task.task_for_id.assert_called_once_with("coffee")
        child.do_run.assert_called_once_with()
        child.on_daily_end.assert_not_called()
        task.do_run.assert_not_called()
        task._print_result.assert_not_called()
        task.log_bot_info.assert_not_called()
        self.assertEqual(task.task_status, {"coffee": "success"})
        self.assertIsNone(task.current_task_key)
        self.assertIs(child.config, original_config)

        task.run()
        task.do_run.assert_called_once_with()
        task._prune_missing_tasks.assert_called_once_with()

    @patch.object(NTEOneTimeTask, "run")
    def test_single_item_records_unsuccessful_outcomes(self, _prepare):
        for result, status in ((False, "failed"), (None, "skipped")):
            with self.subTest(result=result):
                task, child = self._single_item()
                child.do_run.return_value = result

                task.run()

                self.assertEqual(task.task_status, {"coffee": status})

    @patch.object(NTEOneTimeTask, "run")
    def test_single_item_exception_is_available_in_child_info(self, _prepare):
        task, child = self._single_item()
        child.do_run.side_effect = RuntimeError("single item failed")

        with self.assertRaisesRegex(RuntimeError, "single item failed"):
            task.run()

        self.assertEqual(child.info, {"Error": "single item failed"})
        self.assertEqual(task.task_status, {"coffee": "failed"})
        task.log_bot_info.assert_not_called()

    @patch.object(NTEOneTimeTask, "run")
    def test_single_item_cancelled_during_start_handoff_runs_no_task(self, prepare):
        task, child = self._single_item()
        task.single_task_request.cancelled = True

        with self.assertRaises(TaskDisabledException):
            task.run()

        prepare.assert_not_called()
        task._prune_missing_tasks.assert_not_called()
        child.do_run.assert_not_called()
        task.do_run.assert_not_called()
        self.assertEqual(task.task_status, {})


class FakeStaminaTask(BaseStaminaTask, BaseCombatTask):
    enabled = False
    running = False

    def __init__(self, **attributes):
        self.__dict__.update(attributes)
        self.sleep_check_skip = SleepCheckSkip()


class TestDailyRoutineExecution(unittest.TestCase):
    def _routine(self, task_id="daily_anomaly", activity=DailyActivity(60, 40), target=120):
        task = _new_routine()
        folder = self.enterContext(tempfile.TemporaryDirectory())
        task._record = Config("DailyRoutineSuccess", {"date": "", "results": {}}, folder=folder)
        task.scene = Mock()
        task.config = {BaseStaminaTask.CONF_STAMINA_TARGET: target}
        task.routine_task_configs = {}
        task._active_routine_task = None
        task.sleep_check_interval = 1
        task.is_chinese = Mock(return_value=False)
        for method in (
            "info_set",
            "log_info",
            "log_warning",
            "log_error",
            "log_bot_info",
            "screenshot",
            "ensure_main",
        ):
            setattr(task, method, Mock())
        children = {
            key: (FakeStaminaTask if key == task_id else SimpleNamespace)(
                name=key,
                enabled=False,
                running=False,
                info={},
                sleep_check_interval=0.2,
                config={"normal": True},
                default_config={},
                config_description={},
                config_type={},
                do_run=Mock(return_value=True),
            )
            for key in (task_id, "daily_claim")
        }
        children["daily_claim"].info_clear = children["daily_claim"].info.clear
        for child in children.values():
            child.info_set = Mock(side_effect=child.info.__setitem__)
        children[task_id].read_daily_activity = Mock(return_value=activity)
        children[task_id].log_info = task.log_info
        if task_id == "daily_anomaly":
            children[task_id].shift_id = Mock()
            children[task_id].on_daily_end = Mock(
                wraps=AnomalyTask.on_daily_end.__get__(children[task_id])
            )
        child = children[task_id]
        child.stamina_targets = []

        def do_run():
            stamina_target = child.resolve_stamina_target()
            if stamina_target == 0:
                return None
            child.stamina_targets.append(stamina_target)
            return child.do_run.return_value

        child.do_run.side_effect = do_run
        items = [{"id": key, "enabled": True} for key in children]
        task.normalize_items = Mock(return_value=items)
        task.task_for_id = Mock(side_effect=children.get)
        return task, children

    def test_daily_restore_settings_apply_to_both_variants_without_child_overrides(self):
        for task_id in ("daily_anomaly", "daily_anomaly_hunter"):
            with self.subTest(task_id=task_id):
                task, children = self._routine(task_id)
                child = children[task_id]
                task.config[child.CONF_AUTO_RESTORE] = True
                task.routine_task_configs[task_id] = {child.CONF_AUTO_RESTORE: False}
                child.info_set("used stamina", 0)
                child.get_stamina = Mock(return_value=0)
                child.restore_stamina = Mock(return_value=180)
                with task._active_task_context(task_id, child):
                    self.assertEqual(child.prepare_reward_count(180, 60), 3)
                    self.assertNotIn(child.CONF_AUTO_RESTORE, child.config)
                child.restore_stamina.assert_called_once_with(0, 180)
                self.assertIsNone(child.daily_stamina_config)

    def test_daily_variants_share_routine_target_only_during_execution(self):
        for task_id in ("daily_anomaly", "daily_anomaly_hunter"):
            with self.subTest(task_id=task_id):
                task, children = self._routine(task_id)
                child = children[task_id]
                original_config = child.config

                self.assertTrue(task.do_run())

                child.do_run.assert_called_once_with()
                self.assertEqual(child.stamina_targets, [60])
                children["daily_claim"].do_run.assert_called_once_with()
                self.assertEqual(task.task_status, {task_id: "success", "daily_claim": "success"})
                self.assertEqual(task.config[BaseStaminaTask.CONF_STAMINA_TARGET], 120)
                self.assertIsNone(child.daily_stamina_config)
                self.assertNotIn(
                    BaseStaminaTask.CONF_STAMINA_TARGET, task.routine_task_configs[task_id]
                )
                self.assertIs(child.config, original_config)
                self.assertIsNone(task.current_task_key)
                self.assertIsNone(task._active_routine_task)
                self.assertEqual(task.sleep_check_interval, 1)
                child.read_daily_activity.assert_called_once_with()

    def test_completed_activity_or_user_target_skips_stamina_task_and_cycle(self):
        for activity in (
            DailyActivity(180, None),
            DailyActivity(None, 100),
            DailyActivity(120, 40),
            DailyActivity(120, None),
        ):
            with self.subTest(activity=activity):
                task, children = self._routine(activity=activity)

                self.assertTrue(task.do_run())

                children["daily_anomaly"].do_run.assert_called_once_with()
                children["daily_anomaly"].on_daily_end.assert_called_once_with(None)
                self.assertEqual(
                    task._record["results"], {"daily_anomaly": "skipped", "daily_claim": "success"}
                )
                children["daily_anomaly"].shift_id.assert_not_called()
                children["daily_claim"].do_run.assert_called_once_with()
                self.assertEqual(
                    task.task_status, {"daily_anomaly": "skipped", "daily_claim": "success"}
                )
                self.assertIsNone(task.current_task_key)

    def test_zero_target_skips_activity_reading(self):
        task, children = self._routine(target=0)

        self.assertTrue(task.do_run())

        children["daily_anomaly"].read_daily_activity.assert_not_called()
        children["daily_anomaly"].do_run.assert_called_once_with()
        self.assertEqual(task.task_status["daily_anomaly"], "skipped")

    @patch.object(NTEOneTimeTask, "run")
    def test_restart_retries_only_failure_and_reset_runs_all(self, _prepare):
        with _temporary_config_folder():
            task, children = self._routine()
            task.on_create()
            children["daily_anomaly"].do_run.return_value = False
            self.assertFalse(task.run())
            children["daily_claim"].do_run.assert_called_once()

            task, children = self._routine()
            task.on_create()
            self.assertTrue(task.run())
            children["daily_anomaly"].do_run.assert_called_once()
            children["daily_claim"].do_run.assert_not_called()
            report = next(
                call.args[0]
                for call in task.log_info.call_args_list
                if "Daily Routine Report" in call.args[0]
            )
            self.assertIn("Succeeded: 1 | Failed: 0 | Skipped: 1", report)
            self.assertIn("daily_claim (already completed today)", report)
            self.assertTrue(task.run())
            self.assertEqual(set(task.task_status.values()), {"skipped"})
            self.assertTrue(task.reset_today())
            task.on_create()
            self.assertTrue(task.run())
            self.assertEqual(set(task.task_status.values()), {"success"})

    @patch.object(NTEOneTimeTask, "run")
    def test_restart_remembers_child_skip_but_retries_unavailable_task(self, _prepare):
        with _temporary_config_folder():
            task, children = self._routine(activity=DailyActivity(180, 100))
            task.on_create()
            del children["daily_claim"]
            self.assertTrue(task.run())
            self.assertEqual(set(task.task_status.values()), {"skipped"})

            task, children = self._routine()
            task.on_create()
            self.assertTrue(task.run())
            children["daily_anomaly"].do_run.assert_not_called()
            children["daily_claim"].do_run.assert_called_once()
            self.assertEqual(
                task.task_status, {"daily_anomaly": "skipped", "daily_claim": "success"}
            )
            self.assertIn(
                "daily_anomaly (already skipped today)", str(task.log_info.call_args_list)
            )
            self.assertTrue(task.reset_today())
            task.on_create()
            self.assertTrue(task.run())
            self.assertEqual(set(task.task_status.values()), {"success"})

    def test_interrupted_report_keeps_prior_skip_reasons(self):
        task, _ = self._routine()
        task._record.update(date=task._game_day(), results={"daily_anomaly": "skipped"})
        task.ensure_main.side_effect = [None, RuntimeError("lost main screen")]
        with self.assertRaises(RuntimeError):
            task.do_run()
        report = task.log_bot_info.call_args.args[0]
        self.assertIn("Interrupted", report)
        self.assertIn("daily_anomaly (already skipped today)", report)

    @patch("src.tasks.daily.DailyRoutineTask.datetime")
    def test_refresh_during_batch(self, clock):
        task, children = self._routine()
        task.monthly_card_config["Monthly Card Time"] = 6
        local = clock.now.return_value
        local.astimezone.return_value = datetime(2026, 1, 1, 5, 59, 59, tzinfo=UTC)

        def refresh(result):
            local.astimezone.return_value = datetime(2026, 1, 1, 6, tzinfo=UTC)

        children["daily_anomaly"].on_daily_end.side_effect = refresh
        self.assertTrue(task.do_run())
        self.assertTrue(task.do_run())
        self.assertEqual(task.task_status, {"daily_anomaly": "success", "daily_claim": "skipped"})

    def test_each_run_after_reset_reads_fresh_progress_and_keeps_user_target(self):
        task, children = self._routine()
        children["daily_anomaly"].read_daily_activity.side_effect = [
            DailyActivity(60, 40),
            DailyActivity(100, 80),
        ]

        self.assertTrue(task.do_run())
        self.assertTrue(task.reset_today())
        self.assertTrue(task.do_run())

        self.assertEqual(children["daily_anomaly"].stamina_targets, [60, 20])
        self.assertEqual(task.config[AnomalyTask.CONF_STAMINA_TARGET], 120)

    def test_failed_stamina_execution_restores_config_and_does_not_advance_cycle(self):
        task, children = self._routine()
        child = children["daily_anomaly"]
        original_config = child.config
        child.do_run.return_value = False

        self.assertFalse(task.do_run())

        child.on_daily_end.assert_called_once_with(False)
        child.shift_id.assert_not_called()
        self.assertIs(child.config, original_config)
        self.assertEqual(task.task_status, {"daily_anomaly": "failed", "daily_claim": "success"})
        self.assertIsNone(task.current_task_key)

    def test_unreadable_activity_fails_only_stamina_task(self):
        for activity in (
            DailyActivity(None, 40),
            DailyActivity(60, None),
            DailyActivity(None, None),
        ):
            with self.subTest(activity=activity):
                task, children = self._routine(activity=activity)

                self.assertFalse(task.do_run())

                children["daily_anomaly"].do_run.assert_called_once_with()
                children["daily_anomaly"].shift_id.assert_not_called()
                children["daily_claim"].do_run.assert_called_once_with()
                self.assertIn("Error", children["daily_anomaly"].info)
                self.assertEqual(
                    task.task_status, {"daily_anomaly": "failed", "daily_claim": "success"}
                )
                self.assertIsNone(task.current_task_key)

    def test_navigation_failure_is_recorded_and_next_task_continues(self):
        task, children = self._routine()
        task.ensure_main.side_effect = [RuntimeError("navigation failed"), None, None]

        self.assertFalse(task.do_run())

        children["daily_anomaly"].do_run.assert_not_called()
        self.assertEqual(children["daily_anomaly"].info, {"Error": "navigation failed"})
        children["daily_claim"].do_run.assert_called_once_with()
        self.assertEqual(task.task_status, {"daily_anomaly": "failed", "daily_claim": "success"})
        self.assertIsNone(task.current_task_key)

    def test_interruption_restores_context_and_clears_unfinished_statuses(self):
        task, children = self._routine()
        child = children["daily_anomaly"]
        original_config = child.config
        child.do_run.side_effect = TaskDisabledException("stopped")

        with self.assertRaises(TaskDisabledException):
            task.do_run()

        self.assertEqual(task.task_status, {})
        self.assertIs(child.config, original_config)
        self.assertIsNone(task._active_routine_task)
        self.assertIsNone(task.current_task_key)
        self.assertEqual(task.sleep_check_interval, 1)
        children["daily_claim"].do_run.assert_not_called()

    def test_interruption_preserves_completed_task_status(self):
        task, children = self._routine()
        children["daily_claim"].do_run.side_effect = TaskDisabledException("stopped")

        with self.assertRaises(TaskDisabledException):
            task.do_run()

        self.assertEqual(task.task_status, {"daily_anomaly": "success"})
        self.assertEqual(
            read_json_file(task._record.config_file)["results"], {"daily_anomaly": "success"}
        )

    def test_failed_config_load_leaves_context_unchanged(self):
        task, children = self._routine()
        child = children["daily_claim"]
        original_config = child.config
        task.daily_task_config = Mock(side_effect=ValueError("invalid config"))

        with self.assertRaises(ValueError):
            with task._active_task_context("daily_claim", child):
                self.fail("failed config must not enter the task context")

        self.assertIs(child.config, original_config)
        self.assertIsNone(task._active_routine_task)
        self.assertEqual(task.sleep_check_interval, 1)


class TestDailyReportFailureFormatting(unittest.TestCase):
    def test_format_failed_item_without_or_blank_reason_omits_subline(self):
        for reason in (None, "", "   \n\t  "):
            with self.subTest(reason=reason):
                self.assertEqual(format_failed_item("Coffee", reason), "• Coffee")

    def test_format_failed_item_formats_short_reasons_and_collapses_whitespace(self):
        self.assertEqual(
            format_failed_item("咖啡馆", "未找到交互按钮"),
            "• 咖啡馆\n  └ 未找到交互按钮",
        )
        self.assertEqual(
            format_failed_item("Coffee", "  Interact\t   button   not found  "),
            "• Coffee\n  └ Interact button not found",
        )

    def test_format_failed_item_preserves_explicit_newlines_and_truncates(self):
        reason = "Sagiri: No gift on page 1\n\nNanally: Gift count unchanged"
        self.assertEqual(
            format_failed_item("Bond Gift", reason),
            "• Bond Gift\n  └ Sagiri: No gift on page 1\n    Nanally: Gift count unchanged",
        )

        four_lines = "\n".join(
            [
                "Sagiri: No gift on page 1",
                "Nanally: Gift count unchanged",
                "Mint: No gift on page 1",
                "Hotori: Gift count unchanged",
            ]
        )
        self.assertEqual(
            format_failed_item("Bond Gift", four_lines),
            "• Bond Gift\n"
            "  └ Sagiri: No gift on page 1\n"
            "    Nanally: Gift count unchanged\n"
            "    Mint: No gift on page 1\n"
            "    Hotori: Gift count unchanged",
        )

        seven_lines = "\n".join(f"Char{idx}: No gift on page 1" for idx in range(1, 8))
        self.assertEqual(
            format_failed_item("Bond Gift", seven_lines),
            "• Bond Gift\n"
            "  └ Char1: No gift on page 1\n"
            "    Char2: No gift on page 1\n"
            "    Char3: No gift on page 1\n"
            "    Char4: No gift on page 1\n"
            "    Char5: No gift on page 1\n"
            "    Char6: No gift on page 1...",
        )

    def test_format_failed_item_wraps_long_chinese_by_display_width(self):
        reason = "进入副本超时, 多次重试后仍未检测到战斗界面, 请检查队伍"
        formatted = format_failed_item("异象讨伐", reason)
        lines = formatted.splitlines()

        self.assertEqual(lines[0], "• 异象讨伐")
        self.assertTrue(lines[1].startswith("  └ "))
        self.assertTrue(lines[2].startswith("    "))
        self.assertEqual(len(lines), 3)
        self.assertLessEqual(_display_width(lines[1].removeprefix("  └ ")), FAILED_REASON_MAX_WIDTH)
        self.assertLessEqual(_display_width(lines[2].removeprefix("    ")), FAILED_REASON_MAX_WIDTH)

    def test_format_failed_item_wraps_english_at_word_boundaries(self):
        reason = "Timed out entering combat after multiple retries please check team setup"
        formatted = format_failed_item("Anomaly Hunter", reason)
        lines = formatted.splitlines()

        self.assertEqual(lines[0], "• Anomaly Hunter")
        self.assertEqual(
            lines[1:],
            [
                "  └ Timed out entering combat after",
                "    multiple retries please check team",
                "    setup",
            ],
        )

    def test_format_failed_item_mixed_cjk_and_ascii_does_not_backtrack_past_cjk(self):
        reason = "Wait timeout: 未检测到当前活动战斗界面按钮状态是否就绪"
        formatted = format_failed_item("活动", reason, max_width=24, max_lines=3)
        lines = formatted.splitlines()

        self.assertTrue(lines[1].startswith("  └ Wait timeout: 未检测到"))
        self.assertLessEqual(_display_width(lines[1].removeprefix("  └ ")), 24)

    def test_exactly_six_full_lines_do_not_need_an_ellipsis(self):
        reason = "中" * 17 + "X" * 170
        self.assertEqual(
            format_failed_item("Task", reason),
            "• Task\n  └ " + "中" * 17 + ("\n    " + "X" * 34) * 5,
        )

    def test_format_failed_item_truncates_with_ellipsis_on_max_lines(self):
        reason = (
            "Entered stage failed repeatedly after checking network connection, "
            "team preset, stamina balance, and confirmation button visibility"
        )
        formatted = format_failed_item("Anomaly Hunter", reason, max_width=30, max_lines=3)
        lines = formatted.splitlines()

        self.assertEqual(len(lines), 4)  # title + 3 reason lines
        self.assertTrue(lines[-1].endswith("..."))
        for body in [lines[1].removeprefix("  └ "), *(s.removeprefix("    ") for s in lines[2:])]:
            self.assertLessEqual(_display_width(body), 30)

        unspaced = "X" * 100
        unspaced_lines = format_failed_item(
            "Task", unspaced, max_width=20, max_lines=2
        ).splitlines()
        self.assertEqual(len(unspaced_lines), 3)
        self.assertTrue(unspaced_lines[-1].endswith("..."))
        self.assertEqual(_display_width(unspaced_lines[-1].removeprefix("    ")), 20)

    def test_base_task_set_daily_failure_reason_uses_dedicated_info_key(self):
        task = object.__new__(BaseNTETask)
        task.info = {}
        task.info_set = Mock(side_effect=task.info.__setitem__)
        task.is_chinese = Mock(return_value=True)

        task.set_daily_failure_reason("  未检测到交互按钮  ")
        task.info_set.assert_called_once_with(
            BaseNTETask.INFO_DAILY_FAILURE_REASON, "未检测到交互按钮"
        )
        self.assertEqual(task.info, {BaseNTETask.INFO_DAILY_FAILURE_REASON: "未检测到交互按钮"})

        task.set_daily_failure_reason(("  未找到入口  ", "  Entry not found  "))
        self.assertEqual(task.info, {BaseNTETask.INFO_DAILY_FAILURE_REASON: "未找到入口"})

        task.is_chinese.return_value = False
        task.set_daily_failure_reason(("  未找到入口  ", "  Entry not found  "))
        self.assertEqual(task.info, {BaseNTETask.INFO_DAILY_FAILURE_REASON: "Entry not found"})

        task.set_daily_failure_reason(("   ", "valid"))
        task.is_chinese.return_value = True
        task.set_daily_failure_reason(("   ", "valid"))
        self.assertEqual(task.info, {})

        task.set_daily_failure_reason("second reason")
        task.set_daily_failure_reason(None)
        self.assertEqual(task.info, {})

    def _routine_for_report(self, chinese: bool):
        task = _new_routine()
        folder = self.enterContext(tempfile.TemporaryDirectory())
        task._record = Config("DailyRoutineSuccess", {"date": "", "results": {}}, folder=folder)
        task.scene = Mock()
        task.config = {}
        task.routine_task_configs = {
            "coffee": {},
            "daily_claim": {},
            "fountain": {},
            "furniture": {},
        }
        task._active_routine_task = None
        task.sleep_check_interval = 1
        task.is_chinese = Mock(return_value=chinese)
        for method in (
            "info_set",
            "log_info",
            "log_warning",
            "log_error",
            "log_bot_info",
            "screenshot",
            "ensure_main",
        ):
            setattr(task, method, Mock())

        names = {
            "coffee": "咖啡馆" if chinese else "Coffee",
            "daily_claim": "每日领取" if chinese else "Daily Claim",
            "fountain": "喷泉许愿" if chinese else "Fountain",
            "furniture": "家具" if chinese else "Furniture",
        }
        children = {}
        for key, display_name in names.items():
            child = SimpleNamespace(
                name=display_name,
                enabled=False,
                running=False,
                info={},
                INFO_DAILY_FAILURE_REASON=BaseNTETask.INFO_DAILY_FAILURE_REASON,
                is_chinese=Mock(return_value=chinese),
                sleep_check_interval=0.2,
                config={},
                default_config={},
                config_description={},
                config_type={},
                do_run=Mock(return_value=True),
            )
            child.info_clear = child.info.clear
            child.info_set = Mock(side_effect=child.info.__setitem__)
            child.set_daily_failure_reason = BaseNTETask.set_daily_failure_reason.__get__(child)
            children[key] = child

        task.normalize_items = Mock(return_value=[{"id": key, "enabled": True} for key in children])
        task.task_for_id = Mock(side_effect=children.get)
        return task, children

    def test_print_result_includes_indented_failure_reasons_in_zh_and_en(self):
        for chinese in (True, False):
            with self.subTest(chinese=chinese):
                task, children = self._routine_for_report(chinese=chinese)

                def fail_coffee():
                    children["coffee"].set_daily_failure_reason(
                        ("未找到交互按钮", "Interact button not found")
                    )
                    return False

                def fail_fountain():
                    children["fountain"].info_set(
                        BaseNTETask.INFO_DAILY_FAILURE_REASON,
                        "许愿超时" if chinese else "Wishing timed out",
                    )
                    return False

                children["coffee"].do_run.side_effect = fail_coffee
                children["daily_claim"].do_run.return_value = False
                children["fountain"].do_run.side_effect = fail_fountain
                children["furniture"].do_run.return_value = True

                self.assertFalse(task.do_run())

                task.log_bot_info.assert_called_once()
                report = task.log_bot_info.call_args.args[0]
                if chinese:
                    self.assertIn("• 咖啡馆\n  └ 未找到交互按钮", report)
                    self.assertIn("• 每日领取\n• 喷泉许愿\n  └ 许愿超时", report)
                    self.assertIn("✅ 成功\n• 家具", report)
                    self.assertEqual(
                        children["coffee"].info,
                        {BaseNTETask.INFO_DAILY_FAILURE_REASON: "未找到交互按钮"},
                    )
                else:
                    self.assertIn("• Coffee\n  └ Interact button not found", report)
                    self.assertIn("• Daily Claim\n• Fountain\n  └ Wishing timed out", report)
                    self.assertIn("✅ Succeeded\n• Furniture", report)
                    self.assertEqual(
                        children["coffee"].info,
                        {BaseNTETask.INFO_DAILY_FAILURE_REASON: "Interact button not found"},
                    )

    def test_print_result_ignores_info_error_and_succeeded_task_reasons(self):
        task, children = self._routine_for_report(chinese=False)
        task.task_status = {"furniture": "success", "coffee": "failed", "daily_claim": "failed"}
        children["furniture"].info[BaseNTETask.INFO_DAILY_FAILURE_REASON] = "stale error"
        children["daily_claim"].info["Error"] = "unrelated info error"
        children["coffee"].info[BaseNTETask.INFO_DAILY_FAILURE_REASON] = "timeout"

        task._print_result()

        report = task.log_bot_info.call_args.args[0]
        self.assertIn("• Coffee\n  └ timeout\n• Daily Claim", report)
        self.assertIn("✅ Succeeded\n• Furniture\n", report)
        self.assertNotIn("stale error", report)
        self.assertNotIn("unrelated info error", report)
