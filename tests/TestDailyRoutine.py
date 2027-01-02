import tempfile
import unittest
from contextlib import contextmanager
from datetime import UTC, date, datetime
from pathlib import Path
from threading import Lock
from types import SimpleNamespace
from unittest.mock import Mock, patch

from ok import TaskDisabledException, og
from ok.util.config import Config
from ok.util.file import read_json_file, write_json_file

from src.combat.BaseCombatTask import SleepCheckSkip
from src.tasks.BaseNTETask import BaseNTETask
from src.tasks.BaseStaminaTask import BaseStaminaTask, DailyActivity
from src.tasks.daily.configs import RoutineConfig
from src.tasks.daily.DailyRoutineTask import (
    DAILY_ROUTINE_ENTRIES,
    SCHEDULE_MODE_DAILY,
    SCHEDULE_MODE_WEEKLY,
    DailyRoutineEntry,
    DailyRoutineTask,
    format_failed_item,
    normalize_schedule,
    register_daily_task,
)
from src.tasks.NTEOneTimeTask import NTEOneTimeTask
from src.tasks.onetime.AnomalyHunter import AnomalyHunter
from src.tasks.onetime.AnomalyTask import AnomalyTask


@contextmanager
def _temporary_config_folder():
    with tempfile.TemporaryDirectory() as folder, patch.object(Config, "config_folder", folder):
        try:
            yield Path(folder)
        finally:
            RoutineConfig.flush()


def _new_routine(items=()):
    task = object.__new__(DailyRoutineTask)
    task.default_config = {task.CONF_ITEMS: task.default_items()}
    task.config_type = {task.CONF_ITEMS: {"hidden": True}}
    task.config = {task.CONF_ITEMS: list(items)}
    task.routine_task_configs = {}
    task._enabled = task.running = False
    task.single_task_request = None
    task.task_status = {}
    task.monthly_card_config = {"Monthly Card Time": 5}
    task._record_lock = Lock()
    task._record = {}
    task._executor = SimpleNamespace(onetime_tasks=[])
    return task


def _batch(case, *task_ids):
    """Use real task configuration and hooks, with game actions replaced at the boundary."""
    task = _new_routine()
    task.config[task.CONF_ITEMS] = [
        {"id": entry.task_id, "enabled": entry.task_id in task_ids}
        for entry in DAILY_ROUTINE_ENTRIES
    ]
    folder = case.enterContext(tempfile.TemporaryDirectory())
    task._record = Config("DailyRoutineSuccess", {"date": "", "results": {}}, folder=folder)
    task.scene = Mock()
    task._active_routine_task = None
    task.sleep_check_interval = 1
    task.info = {}
    task.info_set = task.info.__setitem__
    task.is_chinese = Mock(return_value=False)
    for method in (
        "log_info",
        "log_warning",
        "log_error",
        "log_bot_info",
        "screenshot",
        "ensure_main",
    ):
        setattr(task, method, Mock())

    children = {}
    for entry in DAILY_ROUTINE_ENTRIES:
        if entry.task_id not in task_ids:
            continue
        child = object.__new__(entry.task_class)
        child.name = entry.task_id
        child._enabled = child.running = False
        child.info = {}
        child.info_set = child.info.__setitem__
        child.sleep_check_interval = 0.2
        child.monthly_card_config = task.monthly_card_config
        child.config = {"normal": True}
        child.default_config = {}
        child.config_description = {}
        child.config_type = {}
        child.do_run = Mock(return_value=True)
        children[entry.task_id] = child
    task.executor.get_task_by_class = lambda cls: next(
        (child for child in children.values() if type(child) is cls), None
    )
    return task, children


class TestDailyRoutineConfig(unittest.TestCase):
    def test_coffee_is_enabled_by_default(self):
        self.assertIn({"id": "coffee", "enabled": True}, DailyRoutineTask.default_items())

    def test_normalize_inserts_missing_items_without_reordering_saved_items(self):
        saved = [{"id": "daily_claim", "enabled": False}, {"id": "coffee", "enabled": True}]
        task = _new_routine(saved)

        items = task.normalize_items()

        self.assertEqual(items[0], {"id": "anomaly_pilgrimage", "enabled": False})
        self.assertEqual([item for item in items if item["id"] in {"daily_claim", "coffee"}], saved)
        self.assertEqual(len(items), len(task.entries_by_id()))
        self.assertIn({"id": "daily_anomaly", "enabled": True}, items)
        self.assertEqual(task.normalize_items(), items)

    def test_normalize_keeps_saved_exclusive_selection_when_adding_a_default(self):
        task = _new_routine([{"id": "daily_anomaly_hunter", "enabled": True}])

        items = task.normalize_items()

        self.assertIn({"id": "daily_anomaly", "enabled": False}, items)
        self.assertIn({"id": "daily_anomaly_hunter", "enabled": True}, items)

    def test_normalize_keeps_first_enabled_task_in_exclusive_group(self):
        task = _new_routine(
            [
                {"id": "daily_anomaly_hunter", "enabled": True},
                {"id": "daily_anomaly", "enabled": True},
            ]
        )

        items = task.normalize_items()
        enabled = {item["id"] for item in items if item["enabled"]}

        self.assertIn("daily_anomaly_hunter", enabled)
        self.assertNotIn("daily_anomaly", enabled)

    def test_reset_today_rejects_busy_requests_and_preserves_settings(self):
        task = _new_routine([{"id": "coffee", "enabled": True}])
        task.tr = str
        task.log_warning = Mock()
        task.lock = Lock()
        task._handler = Mock()
        controller = SimpleNamespace(is_task_pending=lambda candidate: candidate is task)
        with (
            _temporary_config_folder(),
            patch.object(og, "app", SimpleNamespace(start_controller=controller)),
        ):
            task.on_create()
            self.assertEqual(task._record["results"], {})
            task.routine_task_configs["coffee"] = {"option": True}
            task._record["date"] = task.game_day().isoformat()
            task._record["results"] = {"coffee": "success"}
            task._request_reset_today()
            task.handler.post.assert_not_called()
            self.assertTrue(task.log_warning.call_args.kwargs["notify"])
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
            task._request_reset_today()
            task.handler.post.assert_called_once()
            reset = task.handler.post.call_args.args[0]
            # The executor can become busy between clicking reset and handling the request.
            task.running = True
            self.assertFalse(reset())
            self.assertEqual(task._record["results"], {"coffee": "success"})
            task.running = False
            self.assertTrue(task.reset_today())
            self.assertEqual(read_json_file(task._record.config_file)["results"], {})
            self.assertEqual(task.config[task.CONF_ITEMS], [{"id": "coffee", "enabled": True}])
            self.assertEqual(task.routine_task_configs["coffee"], {"option": True})
            self.assertFalse(task.reset_today())

    def test_saved_plugin_choices_survive_creation_before_plugin_registration(self):
        @register_daily_task("plugin_on")
        class Enabled:
            pass

        @register_daily_task("plugin_off", enabled_by_default=True)
        class Disabled:
            pass

        task = _new_routine()
        saved = task.default_items()
        saved[1:1] = [{"id": "plugin_on", "enabled": True}, {"id": "plugin_off", "enabled": False}]
        with _temporary_config_folder() as folder:
            path = folder / "DailyRoutineTask.json"
            write_json_file(path, {task.CONF_ITEMS: saved})
            task.load_config()
            task.on_create()
            self.assertEqual(read_json_file(path)[task.CONF_ITEMS], saved)

            task.executor.onetime_tasks.extend([Disabled(), Enabled()])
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

        with _temporary_config_folder() as folder, patch.object(NTEOneTimeTask, "run"):

            def start():
                task = _new_routine()
                task.load_config()
                task.on_create()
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
            path = folder / "DailyRoutineTaskConfigs.json"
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
            RoutineConfig.flush()
            self.assertNotIn("cultivation_goal", read_json_file(path))
            saved = read_json_file(folder / "DailyRoutineTask.json")[task.CONF_ITEMS]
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

        task = _new_routine()
        task.log_error_gated = Mock()
        task.executor.onetime_tasks.extend([Conflict(), First(), Second()])
        entries = task.entries_by_id()
        self.assertIsNot(entries["coffee"].task_class, Conflict)
        self.assertIs(entries["plugin"].task_class, First)

    def test_daily_anomaly_schema_hides_normal_reward_count(self):
        routine_task = _new_routine()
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
        routine_task = _new_routine()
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

    def test_select_all_only_changes_tasks_available_in_the_current_language(self):
        task, children = _batch(self, "daily_claim", "gift")
        del children["gift"]

        items = task.set_all_available_items_selected(False)

        self.assertEqual([item["id"] for item in items if item["enabled"]], ["gift"])

    def test_daily_anomaly_hunter_migrates_saved_boss_before_opening_task_config(self):
        routine_task = _new_routine()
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
            with patch(
                "src.tasks.daily.configs.write_json_file", wraps=write_json_file
            ) as write_config:
                routine_task.on_create()
                RoutineConfig.flush()
                self.assertEqual(
                    read_json_file(config_path)[task_id][target_key], "Tear of the Sea"
                )
                write_config.assert_called_once()

                config = routine_task.daily_task_config(task_id, hunter, schema)
                RoutineConfig.flush()

            self.assertEqual(config[target_key], "Tear of the Sea")
            write_config.assert_called_once()


class TestDailyRoutineStart(unittest.TestCase):
    def _single_item(self):
        task, children = _batch(self, "coffee")
        self.enterContext(_temporary_config_folder())
        task.on_create()
        task.routine_task_configs["removed_plugin"] = {}
        task.request_single_task("coffee")
        child = children["coffee"]
        child.default_config = {"Option": False}
        task.routine_task_configs["coffee"] = {"Option": True}
        child.info["previous result"] = 2
        child.on_daily_end = Mock()
        child.sleep_check = Mock()
        return task, child

    @patch.object(NTEOneTimeTask, "run")
    def test_single_item_uses_daily_settings_without_batch_completion(self, prepare):
        task, child = self._single_item()
        task.set_item_schedule("coffee", mode=SCHEDULE_MODE_WEEKLY, weekdays=[])
        task._record.update(date=task.game_day().isoformat(), results={"coffee": "skipped"})
        original_config = child.config

        def run_child():
            self.assertEqual(task.current_task_key, "coffee")
            self.assertEqual(child.config, {"Option": True})
            self.assertEqual(child.info, {})
            self.assertEqual(task.sleep_check_interval, child.sleep_check_interval)
            task.sleep_check()
            return True

        child.do_run.side_effect = run_child

        task.run()

        prepare.assert_called_once_with()
        child.sleep_check.assert_called_once_with()
        child.on_daily_end.assert_not_called()
        task.log_bot_info.assert_not_called()
        self.assertNotIn("removed_plugin", task.routine_task_configs)
        self.assertEqual(task.task_status, {"coffee": "success"})
        self.assertEqual(task._record["results"], {"coffee": "skipped"})
        self.assertIs(child.config, original_config)
        self.assertEqual(task.sleep_check_interval, 1)

        task.run()
        child.do_run.assert_called_once_with()
        self.assertEqual(task.task_status, {"coffee": "skipped"})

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
        self.assertIn("removed_plugin", task.routine_task_configs)
        child.do_run.assert_not_called()
        self.assertEqual(task.task_status, {})


class TestDailyRoutineExecution(unittest.TestCase):
    def _routine(self, task_id="daily_anomaly", activity=DailyActivity(60, 40)):
        task, children = _batch(self, task_id, "daily_claim")
        task.config[BaseStaminaTask.CONF_STAMINA_TARGET] = 120
        child = children[task_id]
        child.sleep_check_skip = SleepCheckSkip()
        child.read_daily_activity = Mock(return_value=activity)
        child.log_info = task.log_info
        if task_id == "daily_anomaly":
            child.sync_config = Mock()
            task.routine_task_configs[task_id] = {
                child.CONF_CYCLEB_TASK_MODE: child.CYCLE_SUB_TASK,
                child.CONF_EXP_TARGET: child.EXP_CHAR,
            }
        child.stamina_targets = []

        def do_run():
            stamina_target = child.resolve_stamina_target()
            if stamina_target == 0:
                return None
            child.stamina_targets.append(stamina_target)
            return child.do_run.return_value

        child.do_run.side_effect = do_run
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

    def test_success_advances_only_the_daily_anomaly_cycle(self):
        task, children = self._routine()
        child = children["daily_anomaly"]
        normal = child.config

        self.assertTrue(task.do_run())

        self.assertIs(child.config, normal)
        self.assertEqual(normal, {"normal": True})
        daily = task.routine_task_configs["daily_anomaly"]
        self.assertEqual(daily[child.CONF_EXP_TARGET], child.EXP_ARC)
        self.assertNotIn(child.CONF_CLAIM_REWARD_COUNT, daily)

    def test_satisfied_target_skips_cycle_but_continues_batch(self):
        for activity, target in (
            (DailyActivity(None, 100), 120),
            (DailyActivity(120, None), 120),
            (None, 0),
        ):
            with self.subTest(activity=activity, target=target):
                task, children = self._routine(activity=activity)
                task.config[BaseStaminaTask.CONF_STAMINA_TARGET] = target
                self.assertTrue(task.do_run())
                if target == 0:
                    children["daily_anomaly"].read_daily_activity.assert_not_called()
                self.assertEqual(
                    task._record["results"], {"daily_anomaly": "skipped", "daily_claim": "success"}
                )
                daily = task.routine_task_configs["daily_anomaly"]
                self.assertEqual(daily[AnomalyTask.CONF_EXP_TARGET], AnomalyTask.EXP_CHAR)
                children["daily_claim"].do_run.assert_called_once_with()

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
            task.log_bot_info.assert_not_called()
            self.assertIn("daily_claim (already completed today)", task.info["skipped"])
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
            self.assertIn("daily_anomaly (already skipped today)", task.info["skipped"])
            self.assertTrue(task.reset_today())
            task.on_create()
            self.assertTrue(task.run())
            self.assertEqual(set(task.task_status.values()), {"success"})

    def test_interrupted_report_keeps_prior_skip_reasons(self):
        task, _ = self._routine()
        task._record.update(date=task.game_day().isoformat(), results={"daily_anomaly": "skipped"})
        task.ensure_main.side_effect = [None, RuntimeError("lost main screen")]
        with self.assertRaises(RuntimeError):
            task.do_run()
        report = task.log_bot_info.call_args.args[0]
        self.assertIn("Interrupted", report)
        self.assertIn("daily_anomaly (already skipped today)", report)

    @patch("src.tasks.BaseNTETask.datetime")
    def test_refresh_during_batch(self, clock):
        task, children = self._routine()
        task.monthly_card_config["Monthly Card Time"] = 6
        # Jan 1 is Thursday. The claim only becomes eligible after the refresh.
        task.set_item_schedule("daily_claim", mode=SCHEDULE_MODE_WEEKLY, weekdays=[4])
        local = clock.now.return_value
        local.astimezone.return_value = datetime(2026, 1, 1, 5, 59, 59, tzinfo=UTC)

        def refresh(result):
            local.astimezone.return_value = datetime(2026, 1, 1, 6, tzinfo=UTC)

        children["daily_anomaly"].on_daily_end = refresh
        self.assertTrue(task.do_run())
        children["daily_claim"].do_run.assert_called_once_with()
        self.assertEqual(task._record["date"], "2026-01-01")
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

        self.assertEqual(
            task.routine_task_configs["daily_anomaly"][child.CONF_EXP_TARGET], child.EXP_CHAR
        )
        self.assertIs(child.config, original_config)
        self.assertEqual(task.task_status, {"daily_anomaly": "failed", "daily_claim": "success"})
        self.assertIsNone(task.current_task_key)

    def test_unreadable_activity_fails_only_stamina_task(self):
        task, children = self._routine(activity=DailyActivity(None, 40))

        self.assertFalse(task.do_run())

        self.assertIn("Error", children["daily_anomaly"].info)
        self.assertEqual(
            task.routine_task_configs["daily_anomaly"][AnomalyTask.CONF_EXP_TARGET],
            AnomalyTask.EXP_CHAR,
        )
        self.assertEqual(task.task_status, {"daily_anomaly": "failed", "daily_claim": "success"})
        children["daily_claim"].do_run.assert_called_once_with()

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
        child.validate = Mock(side_effect=ValueError("invalid config"))
        child.default_config = {"Option": True}
        task.routine_task_configs["daily_claim"] = {"Option": False}

        self.assertFalse(task.do_run())

        child.do_run.assert_not_called()
        self.assertEqual(child.info["Error"], "invalid config")
        self.assertEqual(task.task_status, {"daily_anomaly": "success", "daily_claim": "failed"})
        self.assertIs(child.config, original_config)
        self.assertIsNone(task._active_routine_task)
        self.assertEqual(task.sleep_check_interval, 1)


class TestDailyReportFailureFormatting(unittest.TestCase):
    def test_format_failed_item_without_or_blank_reason_omits_subline(self):
        for reason in (None, "", "   \n\t  "):
            with self.subTest(reason=reason):
                self.assertEqual(format_failed_item("Coffee", reason), "• Coffee")

    def test_failure_reason_normalizes_whitespace_and_preserves_paragraphs(self):
        self.assertEqual(
            format_failed_item("Gift", "  No\t  gift  \n\n  Count unchanged "),
            "• Gift\n  └ No gift\n    Count unchanged",
        )

    def test_failure_reason_wraps_wide_characters_and_keeps_english_words_intact(self):
        for reason, expected in (
            ("未找到交互按钮", "未找到交互\n    按钮"),
            ("No gift found", "No gift\n    found"),
            ("Wait: 未检测到", "Wait: 未检\n    测到"),
        ):
            with self.subTest(reason=reason):
                self.assertEqual(
                    format_failed_item("Task", reason, max_width=10), "• Task\n  └ " + expected
                )

    def test_exactly_six_full_lines_do_not_need_an_ellipsis(self):
        reason = "中" * 17 + "X" * 170
        self.assertEqual(
            format_failed_item("Task", reason),
            "• Task\n  └ " + "中" * 17 + ("\n    " + "X" * 34) * 5,
        )

    def test_failure_reason_ellipsis_fits_the_last_line(self):
        self.assertEqual(
            format_failed_item("Task", "one\ntwo\nthree\nfour\nfive\nsix\nseven"),
            "• Task\n  └ one\n    two\n    three\n    four\n    five\n    six...",
        )
        self.assertEqual(
            format_failed_item("Task", "X" * 21, max_width=10, max_lines=2),
            "• Task\n  └ XXXXXXXXXX\n    XXXXXXX...",
        )

    def test_base_task_set_daily_failure_reason_uses_dedicated_info_key(self):
        task = object.__new__(BaseNTETask)
        task.info = {}
        task.info_set = task.info.__setitem__
        task.is_chinese = lambda: True
        for empty in (("  ", "valid"), None):
            with self.subTest(empty=empty):
                task.set_daily_failure_reason("  未检测到交互按钮  ")
                self.assertEqual(task.info, {task.INFO_DAILY_FAILURE_REASON: "未检测到交互按钮"})
                task.set_daily_failure_reason(empty)
                self.assertEqual(task.info, {})

    def _routine_for_report(self, chinese):
        task, children = _batch(self, "coffee", "daily_claim", "fountain", "furniture")
        task.is_chinese.return_value = chinese
        for key, name in {
            "coffee": "咖啡馆" if chinese else "Coffee",
            "daily_claim": "每日领取" if chinese else "Daily Claim",
            "fountain": "喷泉许愿" if chinese else "Fountain",
            "furniture": "家具" if chinese else "Furniture",
        }.items():
            children[key].name = name
            children[key].is_chinese = task.is_chinese
        return task, children

    def test_print_result_includes_indented_failure_reasons_in_zh_and_en(self):
        for chinese in (True, False):
            with self.subTest(chinese=chinese):
                task, children = self._routine_for_report(chinese=chinese)

                def fail_coffee():
                    children["coffee"].set_daily_failure_reason(
                        ("  未找到交互按钮  ", "  Interact button not found  ")
                    )
                    return False

                def fail_fountain():
                    children["fountain"].info_set(
                        BaseNTETask.INFO_DAILY_FAILURE_REASON,
                        "许愿超时" if chinese else "Wishing timed out",
                    )
                    return False

                def fail_claim():
                    children["daily_claim"].info["Error"] = "unrelated error"
                    return False

                def succeed_with_stale_reason():
                    children["furniture"].set_daily_failure_reason("stale reason")
                    return True

                children["coffee"].do_run.side_effect = fail_coffee
                children["daily_claim"].do_run.side_effect = fail_claim
                children["fountain"].do_run.side_effect = fail_fountain
                children["furniture"].do_run.side_effect = succeed_with_stale_reason

                self.assertFalse(task.do_run())

                task.log_bot_info.assert_called_once()
                report = task.log_bot_info.call_args.args[0]
                counts = (
                    "成功 1 项 | 失败 3 项 | 跳过 0 项"
                    if chinese
                    else "Succeeded: 1 | Failed: 3 | Skipped: 0"
                )
                self.assertIn(counts, report)
                self.assertNotIn("stale reason", report)
                self.assertNotIn("unrelated error", report)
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


class TestDailyRoutineSchedule(unittest.TestCase):
    def test_normalize_schedule_validates_and_keeps_untouched_items_clean(self):
        for invalid in (None, {"mode": "monthly"}, {"mode": "daily", "weekdays": "bad"}):
            with self.subTest(schedule=invalid):
                self.assertIsNone(normalize_schedule(invalid))

        # Missing weekdays get Monday. Explicitly selecting no days must stay empty.
        for days, expected in (("bad", [1]), ([], []), ([5, 2, 5, True, False, 0, 8, "3"], [2, 5])):
            with self.subTest(weekdays=days):
                self.assertEqual(
                    normalize_schedule({"mode": "weekly", "weekdays": days}),
                    {"mode": SCHEDULE_MODE_WEEKLY, "weekdays": expected},
                )

        task = _new_routine(
            [
                {"id": "coffee", "enabled": True},
                {"id": "gift", "enabled": True, "schedule": {"mode": "invalid"}},
            ]
        )
        task.normalize_items()
        items = {item["id"]: item for item in task.config[task.CONF_ITEMS]}
        for task_id in ("coffee", "gift"):
            self.assertNotIn("schedule", items[task_id])

    def test_selection_and_reordering_preserve_weekly_preferences(self):
        task, children = _batch(self, "coffee", "gift")
        task.set_item_schedule("coffee", mode=SCHEDULE_MODE_WEEKLY, weekdays=[3, 5])
        task.set_item_schedule("gift", mode=SCHEDULE_MODE_WEEKLY, weekdays=[])
        task.set_all_available_items_selected(False)
        task.set_all_available_items_selected(True)
        task.set_item_enabled("coffee", False)
        items = task.set_available_item_order(["gift", "coffee"])
        self.assertEqual(
            [item["id"] for item in items if item["id"] in children], ["gift", "coffee"]
        )
        coffee = next(item for item in items if item["id"] == "coffee")
        self.assertEqual(coffee["schedule"], {"mode": "weekly", "weekdays": [3, 5]})
        task.set_item_schedule("gift", mode=SCHEDULE_MODE_DAILY)
        items = task.set_item_schedule("gift", mode=SCHEDULE_MODE_WEEKLY)
        gift = next(item for item in items if item["id"] == "gift")
        self.assertEqual(gift["schedule"], {"mode": "weekly", "weekdays": []})

    def test_unloaded_plugin_schedule_is_preserved(self):
        saved = [
            {
                "id": "plugin_task",
                "enabled": True,
                "schedule": {"mode": SCHEDULE_MODE_WEEKLY, "weekdays": [2, 6]},
            }
        ]
        task = _new_routine(saved)
        task.set_item_enabled("coffee", True)
        raw_items = task.config[DailyRoutineTask.CONF_ITEMS]
        plugin = next(item for item in raw_items if item["id"] == "plugin_task")
        self.assertEqual(
            plugin["schedule"],
            {"mode": SCHEDULE_MODE_WEEKLY, "weekdays": [2, 6]},
        )

    def test_batch_runs_in_saved_order_and_records_only_completed_tasks(self):
        task, children = _batch(self, "coffee", "daily_claim", "gift")
        task.set_item_enabled("gift", False)
        task.set_available_item_order(["daily_claim", "gift", "coffee"])
        executed = []

        def run_child(key):
            executed.append(key)
            return key != "coffee"

        for key, child in children.items():
            child.do_run.side_effect = lambda key=key: run_child(key)

        self.assertFalse(task.do_run())
        self.assertEqual(executed, ["daily_claim", "coffee"])
        self.assertEqual(task.task_status, {"daily_claim": "success", "coffee": "failed"})
        self.assertEqual(task._record["results"], {"daily_claim": "success"})

    def test_non_retryable_failure_is_reported_and_skipped_only_for_current_day(self):
        task, children = _batch(self, "gift")
        gift = children["gift"]

        def missing_gift():
            gift.set_daily_failure_reason("No gift on page 1", retryable=False)
            return False

        gift.do_run.side_effect = missing_gift
        with patch.object(task, "game_day", return_value=date(2026, 12, 30)):
            self.assertTrue(task.do_run())
            report = task.log_bot_info.call_args.args[0]
            self.assertIn("Failed: 1", report)
            self.assertIn("└ No gift on page 1", report)
            self.assertEqual(
                read_json_file(task._record.config_file)["results"], {"gift": "failed_no_retry"}
            )
            self.assertTrue(task.do_run())
            gift.do_run.assert_called_once()
            self.assertIn("failed today, no retry needed", task.info["skipped"])

        gift.do_run.side_effect = None
        gift.do_run.return_value = False
        with patch.object(task, "game_day", return_value=date(2026, 12, 31)):
            self.assertFalse(task.do_run())
            self.assertEqual(gift.do_run.call_count, 2)

    def test_mixed_failures_retry_only_retryable_tasks(self):
        task, children = _batch(self, "coffee", "gift")

        def missing_gift():
            children["gift"].set_daily_failure_reason("No gift", retryable=False)
            return False

        children["gift"].do_run.side_effect = missing_gift
        children["coffee"].do_run.side_effect = [False, True]
        self.assertFalse(task.do_run())
        self.assertTrue(task.do_run())
        children["gift"].do_run.assert_called_once()
        self.assertEqual(children["coffee"].do_run.call_count, 2)

    def test_conflicting_later_task_prevents_partial_execution(self):
        for state in ("_enabled", "running"):
            with self.subTest(state=state):
                task, children = _batch(self, "coffee", "daily_claim")
                setattr(children["daily_claim"], state, True)
                self.assertFalse(task.do_run())
                children["coffee"].do_run.assert_not_called()
                children["daily_claim"].do_run.assert_not_called()
                self.assertEqual(task._record["results"], {})
                self.assertEqual(task.task_status, {})

    @patch("src.tasks.BaseNTETask.datetime")
    def test_non_scheduled_queue_does_not_block_batch_or_consume_daily_attempt(self, clock):
        # Tuesday before the 05:00 reset still belongs to Monday.
        clock.now.return_value.astimezone.return_value = datetime(2026, 12, 29, 3, tzinfo=UTC)
        task, children = _batch(self, "coffee", "daily_claim", "gift")
        task.set_item_schedule("coffee", mode=SCHEDULE_MODE_WEEKLY, weekdays=[2])
        task.set_item_schedule("gift", mode=SCHEDULE_MODE_WEEKLY, weekdays=[])
        children["coffee"]._enabled = True
        children["gift"]._enabled = True

        self.assertTrue(task.do_run())
        children["daily_claim"].do_run.assert_called_once_with()
        children["coffee"].do_run.assert_not_called()
        children["gift"].do_run.assert_not_called()
        self.assertEqual(task._record["date"], "2026-12-28")
        self.assertEqual(task._record["results"], {"daily_claim": "success"})
        self.assertEqual(
            task.task_status, {"coffee": "skipped", "daily_claim": "success", "gift": "skipped"}
        )
        self.assertIn("coffee (not scheduled today)", task.info["skipped"])
        self.assertIn("gift (not scheduled today)", task.info["skipped"])

        children["coffee"]._enabled = False
        task.set_item_schedule("coffee", weekdays=[1, 2])
        self.assertTrue(task.do_run())
        children["coffee"].do_run.assert_called_once_with()
        children["daily_claim"].do_run.assert_called_once_with()
        self.assertEqual(task._record["results"], {"daily_claim": "success", "coffee": "success"})

    def test_pilgrimage_preset_and_explicit_daily_override(self):
        key = "anomaly_pilgrimage"
        task, children = _batch(self, key)
        child = children[key]
        task.set_item_schedule(key, mode=SCHEDULE_MODE_WEEKLY, weekdays=[5, 6, 7])
        self.assertNotIn(
            "schedule", next(i for i in task.config[task.CONF_ITEMS] if i["id"] == key)
        )

        for day in (25, 26, 27):
            with (
                self.subTest(day=day),
                patch.object(task, "game_day", return_value=date(2026, 12, day)),
            ):
                self.assertTrue(task.do_run())
                self.assertEqual(task.task_status[key], "success")

        with patch("src.tasks.BaseNTETask.datetime") as clock:
            clock.now.return_value.astimezone.return_value = datetime(2026, 12, 28, 9, tzinfo=UTC)
            self.assertTrue(task.do_run())
            self.assertEqual(task.task_status[key], "skipped")
            self.assertEqual(task._record["date"], "2026-12-27")
            task.set_item_schedule(key, mode=SCHEDULE_MODE_DAILY)
            # Exercise the real child, including its settings, up to game navigation.
            del child.do_run
            child.resolve_targets = Mock(return_value=["A"])
            child._run_queue = Mock(return_value=True)
            self.assertTrue(task.do_run())
            child._run_queue.assert_called_once()
            self.assertEqual(task.task_status[key], "success")

    def test_register_daily_task_supports_default_weekdays_and_validates(self):
        @register_daily_task("plugin_preset", default_weekdays=(4, 2, 4))
        class PresetPlugin:
            pass

        task = _new_routine()
        task.executor.onetime_tasks.append(PresetPlugin())
        entry = task.entries_by_id()["plugin_preset"]
        item = next(item for item in task.normalize_items() if item["id"] == entry.task_id)
        self.assertEqual(
            entry.schedule_for(item),
            {"mode": SCHEDULE_MODE_WEEKLY, "weekdays": [2, 4]},
        )

        for invalid in ((0,), (8,), (True,), ("1",)):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                DailyRoutineEntry("bad", object, default_weekdays=invalid)
