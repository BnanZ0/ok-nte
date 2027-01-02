"""Exercise the daily page's config boundary and task controls."""

import os
import tempfile
import unittest
from copy import deepcopy
from threading import get_ident
from types import SimpleNamespace
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from ok import og
from ok.ui.qt.Communicate import communicate
from ok.ui.qt.kit import Button
from ok.util.config import Config
from PySide6.QtCore import QCoreApplication, QEvent, QLocale, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from src.tasks.daily.DailyRoutineTask import (
    SCHEDULE_MODE_WEEKLY,
    DailyRoutineTask,
    register_daily_task,
)
from src.tasks.onetime.AnomalyTask import AnomalyTask
from src.ui.DailyRoutineTab import DailyRoutineTab, _TaskSchedulePanel
from tests.support.qt_events import click_at, send_key


class _MemoryConfig(Config):
    def __init__(self, default, values=None):
        self.default = deepcopy(default)
        self.validator = None
        self.writes = 0
        dict.__init__(self, deepcopy(default if values is None else values))

    def save_file(self):
        self.writes += 1


class TestDailyRoutineUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.runtime_patch = patch.object(og, "app", None)
        self.runtime_patch.start()
        self.addCleanup(self.runtime_patch.stop)
        self.routine = object.__new__(DailyRoutineTask)
        self.routine._executor = SimpleNamespace(onetime_tasks=[])
        self.routine.name = "Daily routine"
        self.routine._enabled = False
        self.routine._paused = False
        self.routine.running = False
        self.routine.first_run_alert = None
        self.routine.info = {}
        self.routine.single_task_request = None
        self.routine.task_status = {}
        self.routine.default_config = {
            DailyRoutineTask.CONF_ITEMS: self.routine.default_items(),
            "Notify": True,
        }
        self.routine.config_description = {}
        self.routine.config_type = {DailyRoutineTask.CONF_ITEMS: {"hidden": True}}
        self.routine.config = _MemoryConfig(self.routine.default_config)
        self.children = {
            task_id: SimpleNamespace(
                name=task_id,
                enabled=False,
                running=False,
                info={},
                config=_MemoryConfig({"Option": True, "Count": 2}),
                default_config={"Option": True, "Count": 2},
                config_description={},
                config_type={},
            )
            for task_id in self.routine.entries_by_id()
        }
        self.routine.task_for_id = lambda task_id: self.children.get(task_id)
        # Populate valid stored configs before rendering, then count UI writes only.
        stored = {
            task_id: self.routine.daily_task_schema(task_id, child).default_config
            for task_id, child in self.children.items()
        }
        self.routine.routine_task_configs = _MemoryConfig(stored)
        self.page = DailyRoutineTab()
        self.addCleanup(self._dispose_page)
        self.page.executor = SimpleNamespace(get_task_by_class=lambda cls: self.routine)
        self.page.resize(1080, 720)

    def _dispose_page(self):
        self.page.dispose()
        self.page.close()
        self.page.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.app.processEvents()

    @staticmethod
    def _app(controller):
        return SimpleNamespace(
            start_controller=controller, tr=lambda text: text, locale=QLocale("en_US")
        )

    @staticmethod
    def _mouse(widget, event_type, local, global_position, button, buttons):
        event = QMouseEvent(
            event_type,
            QPointF(local),
            QPointF(global_position),
            button,
            buttons,
            Qt.KeyboardModifier.NoModifier,
        )
        QApplication.sendEvent(widget, event)

    def _begin_drag(self, task_id, destination):
        handle = self.page.rows[task_id].drag_handle
        press = handle.rect().center()
        self._mouse(
            handle,
            QEvent.Type.MouseButtonPress,
            press,
            handle.mapToGlobal(press),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
        )
        self._mouse(
            handle,
            QEvent.Type.MouseMove,
            press,
            destination,
            Qt.MouseButton.NoButton,
            Qt.MouseButton.LeftButton,
        )
        return handle, press

    def _release_drag(self, handle, press, destination):
        self._mouse(
            handle,
            QEvent.Type.MouseButtonRelease,
            press,
            destination,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.NoButton,
        )

    def test_plugin_rows_follow_loaded_tasks_and_keep_selection_after_reload(self):
        @register_daily_task("city_delivery")
        class Delivery(SimpleNamespace):
            pass

        child = Delivery(**vars(self.children["coffee"]))
        self.children["city_delivery"] = child
        tasks = self.routine.executor.onetime_tasks
        tasks.append(child)
        self.page.refresh_tasks()
        row = self.page.rows["city_delivery"]
        self.assertFalse(row.enabled_check.isChecked())
        row.enabled_check.click()
        self.page.select_task("city_delivery")

        tasks.clear()
        self.page.refresh_tasks()
        self.assertNotIn("city_delivery", self.page.rows)
        self.assertIsNone(self.page.selected_task_id)
        self.page.rows["coffee"].enabled_check.click()
        tasks.append(child)
        self.page.refresh_tasks()
        self.assertTrue(self.page.rows["city_delivery"].enabled_check.isChecked())

    def test_plugin_settings_button_targets_the_loaded_task(self):
        @register_daily_task("delivery")
        class Delivery(SimpleNamespace):
            def refresh(self):
                self.info["refreshed"] = True

        child = Delivery(**vars(self.children["coffee"]))
        child.config_type = {"Refresh": {"type": "button", "callback": child.refresh}}
        self.routine.executor.onetime_tasks.append(child)
        self.children["delivery"] = child
        self.page.refresh_tasks()
        self.page.select_task("delivery")
        editor = self.page.task_form.config_widget_by_key["Refresh"]
        editor.findChild(Button).click()
        self.assertTrue(child.info.get("refreshed"))

    def test_edit_and_reset_daily_settings_never_changes_normal_task_config(self):
        self.page.select_task("daily_claim")
        child = self.children["daily_claim"]
        normal = child.config
        form = self.page.task_form
        form.config_widget_by_key["Option"].switch_button.click()
        self.assertFalse(self.routine.routine_task_configs["daily_claim"]["Option"])
        self.assertTrue(normal["Option"])
        self.assertIs(child.config, normal)
        self.page.reset_button.click()
        self.assertTrue(
            self.page.task_form.config_widget_by_key["Option"].switch_button.isChecked()
        )
        self.assertTrue(self.routine.routine_task_configs["daily_claim"]["Option"])
        self.assertEqual(dict(normal), {"Option": True, "Count": 2})
        self.assertEqual(normal.writes, 0)

    def test_enable_checkbox_and_select_all_preserve_exclusivity_and_selection(self):
        self.page.select_task("daily_claim")
        rows = self.page.rows
        select_all = self.page.select_all_check
        hunter = rows["daily_anomaly_hunter"].enabled_check
        hunter.click()
        self.assertTrue(hunter.isChecked())
        self.assertFalse(rows["daily_anomaly"].enabled_check.isChecked())
        self.assertEqual(self.page.selected_task_id, "daily_claim")

        select_all.click()
        self.assertTrue(select_all.isChecked())
        enabled = {i["id"] for i in self.routine.normalize_items() if i["enabled"]}
        self.assertEqual(enabled, set(rows) - {"daily_anomaly"})
        self.assertTrue(rows["gift"].enabled_check.isChecked())

        hunter.click()
        self.assertFalse(select_all.isChecked())
        select_all.click()
        self.assertTrue(rows["daily_anomaly"].enabled_check.isChecked())
        self.assertFalse(hunter.isChecked())
        select_all.click()
        self.assertFalse(any(item["enabled"] for item in self.routine.normalize_items()))
        self.assertFalse(self.page.start_button.isEnabled())

    def test_select_all_can_replace_an_unavailable_exclusive_choice(self):
        self.children.pop("daily_anomaly")
        self.page.refresh_tasks()
        self.page.select_all_check.click()

        self.assertTrue(self.page.select_all_check.isChecked())
        self.assertTrue(self.page.rows["daily_anomaly_hunter"].enabled_check.isChecked())
        enabled = {i["id"] for i in self.routine.normalize_items() if i["enabled"]}
        self.assertEqual(enabled, set(self.page.rows))

    def test_handle_reorder_preserves_selected_id_and_unavailable_entry_position(self):
        self.children.pop("coffee")
        self.page.refresh_tasks()
        unavailable_position = [item["id"] for item in self.routine.normalize_items()].index(
            "coffee"
        )
        self.page.select_task("daily_claim")
        self.page.show()
        self.app.processEvents()
        sibling = self.page.rows["daily_anomaly"]
        start_y = sibling.y()
        destination = self.page.list_contents.mapToGlobal(self.page.list_contents.rect().topLeft())
        handle, press = self._begin_drag("daily_claim", destination)
        self.assertEqual(sibling.y(), start_y)
        self.page._swaps.setCurrentTime(self.page._swaps.duration() // 2)
        middle_y = sibling.y()
        self.page._swaps.setCurrentTime(self.page._swaps.duration())
        self.assertLess(start_y, middle_y)
        self.assertLess(middle_y, sibling.y())
        self._release_drag(handle, press, destination)
        order = [item["id"] for item in self.routine.normalize_items()]
        self.assertEqual(order[0], "daily_claim")
        self.assertEqual(order.index("coffee"), unavailable_position)
        self.assertEqual(self.page.schedule_table.item(0, 0).text(), "daily_claim")
        self.page.refresh_tasks()
        self.assertEqual(next(iter(self.page.rows)), "daily_claim")
        self.assertEqual(self.page.selected_task_id, "daily_claim")

    def test_drag_cancel_restores_order_after_scrolling_and_on_refresh(self):
        self.page.resize(1080, 380)
        self.page.show()
        self.app.processEvents()
        persisted = self.routine.normalize_items()
        visible_order = list(self.page.rows)
        viewport = self.page.list_scroll.viewport()
        destination = viewport.mapToGlobal(viewport.rect().bottomLeft() + QPoint(12, 20))
        scroll_bar = self.page.list_scroll.verticalScrollBar()
        for cancel in ("escape", "refresh"):
            with self.subTest(cancel=cancel):
                scroll_bar.setValue(0)
                handle, _ = self._begin_drag("daily_anomaly", destination)
                self.assertGreater(scroll_bar.value(), 0)
                self.assertNotEqual(
                    [row.task_id for row in self.page._ordered_rows()], visible_order
                )
                if cancel == "escape":
                    send_key(handle, Qt.Key.Key_Escape)
                else:
                    self.page.refresh_tasks()
                self.assertIsNone(self.page._drag_proxy)
                self.assertIsNone(self.page.rows["daily_anomaly"].graphicsEffect())
                self.assertEqual([row.task_id for row in self.page._ordered_rows()], visible_order)
                self.assertEqual(self.routine.normalize_items(), persisted)

    def test_reorder_rejected_after_availability_change_restores_saved_order(self):
        self.page.show()
        self.app.processEvents()
        persisted = self.routine.normalize_items()
        destination = self.page.list_contents.mapToGlobal(self.page.list_contents.rect().topLeft())
        handle, press = self._begin_drag("daily_claim", destination)
        self.assertEqual(self.page._ordered_rows()[0].task_id, "daily_claim")

        self.children.pop("coffee")
        self._release_drag(handle, press, destination)

        visible_order = [item["id"] for item in persisted if item["id"] != "coffee"]
        self.assertEqual([row.task_id for row in self.page._ordered_rows()], visible_order)
        self.assertEqual(self.routine.normalize_items(), persisted)

    def test_refresh_selection_and_show_do_not_write_hydrated_configs(self):
        self.page.select_task("daily_claim")
        self.routine.config.writes = 0
        self.routine.routine_task_configs.writes = 0
        before = deepcopy(dict(self.routine.routine_task_configs))
        self.page.refresh_tasks()
        self.page.tabs.item("schedule").click()
        self.page.select_task("coffee")
        self.page.select_task("daily_claim")
        self.page._refresh_state()
        self.page.show()
        self.app.processEvents()
        self.assertEqual(self.routine.config.writes, 0)
        self.assertEqual(self.routine.routine_task_configs.writes, 0)
        self.assertEqual(dict(self.routine.routine_task_configs), before)
        self.assertTrue(all(child.config.writes == 0 for child in self.children.values()))

    def test_restore_preserves_settings_scroll_and_updates_task_status(self):
        self.page.timer.stop()
        self.page.resize(800, 480)
        self.page.select_task("daily_anomaly")
        self.page.show()
        self.app.processEvents()
        scroll = self.page.task_scroll.verticalScrollBar()
        position = scroll.maximum()
        self.assertGreater(position, 0)
        scroll.setValue(position)

        self.page.showMinimized()
        self.app.processEvents()
        self.routine.task_status["daily_anomaly"] = "success"
        self.page.showNormal()
        self.app.processEvents()

        self.assertEqual(scroll.value(), position)
        self.assertTrue(self.page.rows["daily_anomaly"].status_label.isVisible())

    def test_long_setting_description_fits_after_narrowing_and_widening(self):
        self.page.select_task("daily_anomaly")
        self.page.show()
        editor = self.page.task_form.config_widget_by_key[AnomalyTask.CONF_CYCLEB_TASK_MODE]
        description = editor.description_label
        heights = []
        for width in (1200, 800, 1200):
            self.page.resize(width, 480)
            self.app.processEvents()
            self.app.processEvents()
            measured = description.heightForWidth(description.width())
            self.assertGreaterEqual(description.height(), measured)
            heights.append(measured)
        self.assertGreater(heights[1], heights[0])
        self.assertEqual(heights[2], heights[0])

    def test_parent_controller_actions_and_dispose_unsubscribe(self):
        start = Mock()
        self.routine.pause = Mock()
        self.routine.disable = Mock(side_effect=lambda: setattr(self.routine, "_enabled", False))
        self.routine.unpause = Mock(side_effect=lambda: setattr(self.routine, "_paused", False))
        with patch.object(
            og,
            "app",
            self._app(SimpleNamespace(start=start)),
        ):
            self.page.start_button.click()
            start.assert_called_once_with(self.routine)
            self.routine._enabled = True
            self.routine.running = True
            self.page._refresh_state()
            self.page.pause_button.click()
            self.routine.pause.assert_called_once_with()
            self.routine._paused = True
            self.page._refresh_state()
            self.page.start_button.click()
            self.routine.unpause.assert_called_once_with()
            self.page.stop_button.click()
            self.routine.disable.assert_called_once_with()
        self.page.dispose()
        self.page.dispose()
        self.assertFalse(self.page.timer.isActive())
        self.assertNotIn(self.page._on_task_event, communicate.task._subscribers)
        self.assertNotIn(self.page.refresh_tasks, communicate.task_list_updated._subscribers)

    def test_detail_reuses_live_task_until_list_refresh(self):
        self.page.select_task("coffee")
        coffee = self.children["coffee"]
        with patch.object(self.routine, "task_for_id", wraps=self.routine.task_for_id) as lookup:
            for description in ("Preparing", "Ready"):
                coffee.description = description
                self.page._refresh_state()
                self.assertEqual(self.page.detail_description.text(), description)
            lookup.assert_not_called()

        self.children["coffee"] = SimpleNamespace(**{**vars(coffee), "description": "Reloaded"})
        self.page.refresh_tasks()
        self.assertEqual(self.page.detail_description.text(), "Reloaded")

    def test_info_follows_selected_task_and_row_status_follows_routine(self):
        self.page.select_task("daily_claim")
        claim = self.children["daily_claim"]
        normal = claim.config
        claim.info = {"Progress": "preparing"}
        self.children["coffee"].info = {"Supplies": "available"}
        self.children["coffee"].enabled = True
        self.routine._enabled = True
        self.routine.running = True
        self.routine.task_status = {"daily_claim": "running", "furniture": "pending"}
        self.routine.info = {"Result": "working"}
        communicate.task.emit(self.routine)
        self.assertEqual(self.page.rows["daily_claim"].status_label.text(), "Running")
        self.assertEqual(self.page.rows["daily_claim"].status_label.property("tone"), "success")
        self.assertTrue(self.page.rows["coffee"].status_label.isHidden())
        self.assertTrue(self.page.routine_row.property("selected"))
        self.page.select_task("furniture")
        self.assertIs(self.page.pages.currentWidget(), self.page.task_scroll)
        self.assertTrue(self.page.tabs.item("info").isHidden())
        self.page.select_task("daily_claim")
        self.assertIs(self.page.pages.currentWidget(), self.page.info_table)
        self.page.tabs.item("settings").click()
        self.page._refresh_state()
        self.assertEqual(self.page.tabs.current_key(), "settings")
        self.page.tabs.item("info").click()
        self.assertEqual(self.page.info_table.rowCount(), 1)
        self.assertEqual(self.page.info_table.item(0, 0).text(), "Progress")
        self.assertEqual(self.page.info_table.item(0, 1).text(), "preparing")
        claim.info["Progress"] = "claiming"
        self.page._refresh_state()
        self.assertEqual(self.page.info_table.item(0, 1).text(), "claiming")
        self.page.select_task("coffee")
        self.assertIs(self.page.pages.currentWidget(), self.page.info_table)
        self.assertEqual(self.page.info_table.item(0, 0).text(), "Supplies")
        self.page.select_task("daily_claim")
        self.routine.routine_task_configs["daily_claim"] = {"Option": False, "Count": 3}
        self.routine._enabled = False
        self.routine.running = False
        self.routine.task_status = {"daily_claim": "success"}
        self.routine.info = {"Result": "completed"}
        claim.info["Progress"] = "claimed"
        communicate.task.emit(self.routine)
        self.assertEqual(self.page.info_table.item(0, 1).text(), "claimed")
        self.assertEqual(self.page.rows["daily_claim"].status_label.text(), "Succeeded")
        self.assertFalse(self.page.task_form.config["Option"])
        self.assertIs(claim.config, normal)
        self.page.select_task(None)
        self.assertEqual(self.page.info_table.item(0, 1).text(), "completed")
        self.page.close_info_button.click()
        self.page._refresh_state()
        self.assertTrue(self.page.tabs.item("info").isHidden())
        self.assertIs(self.page.pages.currentWidget(), self.page.routine_scroll)
        self.assertEqual(self.routine.info["Result"], "completed")
        self.routine.info.clear()
        self.routine._enabled = True
        communicate.task.emit(self.routine)
        self.assertIs(self.page.pages.currentWidget(), self.page.info_table)
        self.assertEqual(self.page.info_table.rowCount(), 0)
        self.page.select_task("daily_claim")
        self.assertEqual(self.page.info_table.item(0, 1).text(), "claimed")
        self.assertEqual(self.page.rows["daily_claim"].status_label.text(), "Pending")

    def test_batch_queue_shows_only_checked_items_and_clears_on_cancel(self):
        self.routine.set_item_enabled("coffee", False)
        self.page.refresh_tasks()

        def start(task):
            pending.append(task)
            controller.starting = True
            communicate.task.emit(task)

        def cancel(task):
            pending.remove(task)
            communicate.task.emit(task)

        pending = []
        controller = SimpleNamespace(
            start=start, is_task_pending=pending.__contains__, cancel_task=cancel, starting=False
        )
        app = self._app(controller)
        self.routine.disable = Mock()
        self.routine.unpause = Mock()
        self.routine.task_status = {"coffee": "success"}
        with patch.object(og, "app", app):
            self.page.start_button.click()

            self.assertEqual(self.page.rows["daily_claim"].status_label.text(), "Pending")
            self.assertEqual(self.page.rows["daily_anomaly"].status_label.text(), "Pending")
            self.assertTrue(self.page.rows["coffee"].status_label.isHidden())

            self.page.stop_button.click()
            controller.starting = False
            self.page._tick()

            self.assertTrue(all(row.status_label.isHidden() for row in self.page.rows.values()))
            self.assertFalse(self.page.start_button.isHidden())

    def test_detail_runs_selected_unchecked_item_and_locks_while_active(self):
        self.routine.set_item_enabled("coffee", False)
        self.page.refresh_tasks()
        row = self.page.rows["coffee"]
        child = self.children["coffee"]
        child.info = {"Previous": "stale"}
        run_button = self.page.run_button
        self.assertTrue(run_button.isHidden())
        self.assertFalse(row.enabled_check.isChecked())
        pending = []

        def start_item(task):
            controller.starting = True
            pending.append(task)
            communicate.task.emit(task)

        controller = SimpleNamespace(
            start=Mock(side_effect=start_item), is_task_pending=pending.__contains__, starting=False
        )
        app = self._app(controller)
        with patch.object(og, "app", app):
            self.routine._enabled = True
            communicate.task.emit(self.routine)
            self.page.select_task("coffee")
            self.assertFalse(run_button.isHidden())
            self.assertFalse(run_button.isEnabled())
            run_button.click()
            controller.start.assert_not_called()

            self.routine._enabled = False
            self.routine.task_status = {"daily_claim": "success", "furniture": "skipped"}
            communicate.task.emit(self.routine)
            previous_result = self.page.rows["daily_claim"].status_label
            previous_skip = self.page.rows["furniture"].status_label
            self.assertEqual(previous_result.text(), "Succeeded")
            self.assertEqual(previous_skip.text(), "Skipped")
            self.page.tabs.item("settings").click()
            run_button.click()
            controller.start.assert_called_once_with(self.routine)
            request = self.routine.single_task_request
            self.assertEqual(request.task_id, "coffee")
            self.assertEqual(row.status_label.text(), "Pending")
            self.assertTrue(previous_result.isHidden())
            self.assertTrue(previous_skip.isHidden())
            self.assertFalse(row.enabled_check.isChecked())
            self.assertFalse(run_button.isEnabled())
            self.assertFalse(self.page.stop_button.isHidden())
            self.assertEqual(self.page.selected_task_id, "coffee")
            self.assertIs(self.page.pages.currentWidget(), self.page.info_table)
            self.assertEqual(self.page.info_table.rowCount(), 0)

            pending.clear()
            self.page._refresh_state()
            self.assertTrue(self.page.start_button.isHidden())
            self.assertFalse(run_button.isEnabled())
            self.page.start_button.click()
            controller.start.assert_called_once_with(self.routine)
            self.assertIs(self.routine.single_task_request, request)

            self.routine.single_task_request = None
            self.routine._enabled = True
            self.routine.running = True
            controller.starting = False
            communicate.task.emit(self.routine)
            self.assertEqual(self.page.selected_task_id, "coffee")
            self.assertFalse(run_button.isEnabled())
            self.assertIs(self.page.pages.currentWidget(), self.page.info_table)
            self.assertEqual(self.page.info_table.rowCount(), 0)

            self.routine.task_status["coffee"] = "running"
            child.info.clear()
            request.started = True
            child.info["Progress"] = "collecting"
            self.page._refresh_state()
            self.assertEqual(self.page.info_table.item(0, 1).text(), "collecting")
            self.assertEqual(row.status_label.text(), "Running")

            self.routine._enabled = False
            self.routine.running = False
            self.routine.task_status["coffee"] = "success"
            communicate.task.emit(self.routine)
            self.assertEqual(self.page.selected_task_id, "coffee")
            self.assertTrue(run_button.isEnabled())
            self.assertEqual(row.status_label.text(), "Succeeded")
            self.assertTrue(previous_result.isHidden())
            self.assertTrue(previous_skip.isHidden())

            self.routine._enabled = True
            communicate.task.emit(self.routine)
            self.assertIsNone(self.page.selected_task_id)
            self.assertTrue(self.page.routine_row.property("selected"))
            self.assertEqual(previous_result.text(), "Pending")
            self.assertTrue(row.status_label.isHidden())

    def test_detail_run_is_disabled_while_selected_child_is_active_elsewhere(self):
        child = self.children["coffee"]
        pending = []
        controller = SimpleNamespace(start=Mock(), is_task_pending=pending.__contains__)
        app = self._app(controller)
        with patch.object(og, "app", app):
            self.page.select_task("coffee")
            self.assertTrue(self.page.run_button.isEnabled())
            for enabled, running, launching in (
                (True, False, False),
                (False, True, False),
                (False, False, True),
            ):
                with self.subTest(enabled=enabled, running=running, launching=launching):
                    child.enabled, child.running = enabled, running
                    pending[:] = [child] if launching else []
                    self.page._refresh_state()
                    self.assertFalse(self.page.run_button.isEnabled())
                    self.page.run_button.click()
                    controller.start.assert_not_called()

            pending.clear()
            self.page._refresh_state()
            self.assertTrue(self.page.run_button.isEnabled())

    def test_stop_cancels_single_item_even_after_controller_drops_pending_entry(self):
        controller = SimpleNamespace(start=Mock(), starting=True)
        app = self._app(controller)
        self.routine.disable = Mock()
        self.routine.unpause = Mock()
        with patch.object(og, "app", app):
            self.page.select_task("coffee")
            self.page.run_button.click()
            request = self.routine.single_task_request
            self.page.stop_button.click()
            self.assertTrue(request.cancelled)
            self.assertIs(self.routine.single_task_request, request)

            controller.starting = False
            self.page._refresh_state()
            self.assertIsNone(self.routine.single_task_request)
            self.assertTrue(self.page.run_button.isEnabled())
            self.assertTrue(self.page.rows["coffee"].status_label.isHidden())

    def test_routine_reset_restores_order_and_selection_without_resetting_daily_config(self):
        self.routine.set_available_item_order(list(reversed(self.page.rows)))
        self.page.refresh_tasks()
        self.assertNotEqual(
            list(self.page.rows), [item["id"] for item in self.routine.default_items()]
        )
        self.page.select_task("daily_claim")
        self.page.task_form.config_widget_by_key["Option"].switch_button.click()
        self.page.rows["daily_claim"].enabled_check.click()
        row = self.page.routine_row
        click_at(row, row.rect().center())
        self.assertIsNone(self.page.selected_task_id)
        self.assertIs(self.page.pages.currentWidget(), self.page.routine_scroll)
        self.page.reset_button.click()
        defaults = self.routine.default_items()
        self.assertEqual(self.routine.normalize_items(), defaults)
        self.assertEqual(list(self.page.rows), [item["id"] for item in defaults])
        self.assertTrue(self.page.rows["daily_claim"].enabled_check.isChecked())
        self.assertFalse(self.routine.routine_task_configs["daily_claim"]["Option"])

    def test_late_executor_injection_and_empty_availability(self):
        self.page.executor = None
        self.assertFalse(self.page.rows)
        self.assertTrue(self.page.routine_row.isHidden())
        self.assertFalse(self.page.start_button.isEnabled())
        self.children.clear()
        self.page.executor = SimpleNamespace(get_task_by_class=lambda cls: self.routine)
        self.assertFalse(self.page.rows)
        self.assertFalse(self.page.routine_row.isHidden())
        self.assertIsNone(self.page.selected_task_id)
        self.assertFalse(self.page.select_all_check.isEnabled())
        self.assertFalse(self.page.start_button.isEnabled())
        self.assertTrue(self.page.tabs.item("schedule").isHidden())

    def test_schedule_edits_survive_mode_switch_and_settings_reset(self):
        self.assertFalse(self.page.tabs.item("schedule").isHidden())
        self.page.select_task("coffee")
        self.page.tabs.item("schedule").click()
        panel = self.page.task_schedule_panel
        row = self.page.rows["coffee"]

        self.assertIs(self.page.pages.currentWidget(), self.page.task_schedule_scroll)
        self.assertEqual(panel.mode_combo.currentIndex(), 0)
        self.assertTrue(panel.days_row.isHidden())
        self.assertTrue(self.page.reset_button.isHidden())
        self.assertTrue(row.schedule_label.isHidden())

        # Switching untouched item to specific weekdays defaults to Monday ([1]).
        panel.mode_combo.setCurrentIndex(1)
        self.assertFalse(panel.days_row.isHidden())
        self.assertFalse(self.page.reset_button.isHidden())
        self.assertTrue(panel.weekday_picker.buttons[1].isChecked())
        self.assertFalse(row.schedule_label.isHidden())
        self.assertIn("Mon", row.schedule_label.text())

        # Toggle Wednesday on and Monday off, then allow empty weekday selection.
        wednesday = panel.weekday_picker.buttons[3]
        send_key(wednesday, Qt.Key.Key_Space)
        send_key(wednesday, Qt.Key.Key_Space, QEvent.Type.KeyRelease)
        panel.weekday_picker.buttons[1].click()
        self.assertEqual(row.schedule_label.text(), "Wed")
        panel.weekday_picker.buttons[3].click()
        self.assertEqual(row.schedule_label.text(), "未选择日期")

        # Switching to daily hides days and subtitle while preserving previous weekdays.
        panel.weekday_picker.buttons[5].click()
        panel.mode_combo.setCurrentIndex(0)
        self.assertTrue(panel.days_row.isHidden())
        self.assertTrue(row.schedule_label.isHidden())
        self.assertTrue(self.page.reset_button.isHidden())
        panel.mode_combo.setCurrentIndex(1)
        self.assertEqual(panel.weekday_picker.selected_weekdays(), [5])

        # Settings reset leaves schedule untouched; Schedule reset clears only schedule.
        self.page.tabs.item("settings").click()
        self.page.task_form.config_widget_by_key["Option"].switch_button.click()
        self.page.reset_button.click()
        self.assertEqual(row.schedule_label.text(), "Fri")
        option = self.page.task_form.config_widget_by_key["Option"].switch_button
        self.assertTrue(option.isChecked())
        option.click()
        self.page.tabs.item("schedule").click()
        self.page.reset_button.click()
        self.assertFalse(self.routine.routine_task_configs["coffee"]["Option"])
        item = next(entry for entry in self.routine.normalize_items() if entry["id"] == "coffee")
        self.assertNotIn("schedule", item)
        self.assertTrue(panel.days_row.isHidden())
        self.assertTrue(row.schedule_label.isHidden())
        self.assertTrue(self.page.reset_button.isHidden())

    def test_schedule_overview_lists_items_and_jumps_to_subtask_schedule(self):
        self.routine.set_item_enabled("coffee", False)
        self.routine.set_item_schedule("coffee", mode=SCHEDULE_MODE_WEEKLY, weekdays=[1, 3])
        self.routine.set_item_schedule("gift", mode=SCHEDULE_MODE_WEEKLY, weekdays=[])
        self.page.refresh_tasks()
        self.page.select_task(None)
        self.page.tabs.item("schedule").click()

        self.assertIs(self.page.pages.currentWidget(), self.page.schedule_overview)
        self.assertTrue(self.page.reset_button.isHidden())
        table = self.page.schedule_table
        rows = {table.item(i, 0).data(Qt.ItemDataRole.UserRole): i for i in range(table.rowCount())}
        self.assertEqual(list(rows), list(self.page.rows))

        coffee_row = rows["coffee"]
        self.assertIn("未启用", table.item(coffee_row, 0).text())
        self.assertEqual(table.item(coffee_row, 1).text(), "Mon, Wed")

        gift_row = rows["gift"]
        self.assertEqual(table.item(gift_row, 1).text(), "未选择日期")

        claim_row = rows["daily_claim"]
        self.assertEqual(table.item(claim_row, 0).text(), "daily_claim")
        self.assertEqual(table.item(claim_row, 1).text(), "每天")

        self.page.show()
        self.app.processEvents()
        table.scrollToItem(table.item(coffee_row, 0))
        click_at(table.viewport(), table.visualItemRect(table.item(coffee_row, 0)).center())
        self.assertEqual(self.page.selected_task_id, "coffee")
        self.assertEqual(self.page.tabs.current_key(), "schedule")
        self.assertIs(self.page.pages.currentWidget(), self.page.task_schedule_scroll)

    def test_enter_on_running_task_opens_schedule_instead_of_info(self):
        self.page.show()
        self.routine._enabled = self.routine.running = True
        self.routine.task_status = {"daily_claim": "running"}
        communicate.task.emit(self.routine)
        self.page.tabs.item("schedule").click()
        self.app.processEvents()
        table = self.page.schedule_table
        row = next(
            i
            for i in range(table.rowCount())
            if table.item(i, 0).data(Qt.ItemDataRole.UserRole) == "daily_claim"
        )
        table.setCurrentCell(row, 1)
        table.setFocus()
        send_key(table, Qt.Key.Key_Return)
        self.assertEqual(self.page.selected_task_id, "daily_claim")
        self.assertIs(self.page.pages.currentWidget(), self.page.task_schedule_scroll)

    def test_schedule_edits_save_off_ui_thread_and_survive_immediate_reload(self):
        ui_thread = get_ident()
        writes = []
        open_file = open

        def track_open(path, mode="r", *args, **kwargs):
            if "w" in mode and path in settings:
                writes.append((path, get_ident()))
            return open_file(path, mode, *args, **kwargs)

        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(Config, "config_folder", folder))
        task = self.routine
        self.addCleanup(task.on_destroy)
        task.load_config()
        task.on_create()
        task.set_item_enabled("coffee", False)
        settings = {task.config.config_file, task.routine_task_configs.config_file}
        with patch("builtins.open", track_open):
            self.page.refresh_tasks()
            self.page.select_task("coffee")
            self.page.tabs.item("schedule").click()
            panel = self.page.task_schedule_panel
            panel.mode_combo.setCurrentIndex(1)
            panel.weekday_picker.buttons[3].click()
            self.page.reset_button.click()
            panel.mode_combo.setCurrentIndex(1)
            panel.weekday_picker.buttons[4].click()
            self.page.rows["coffee"].enabled_check.click()
            self.page.tabs.item("settings").click()
            self.page.task_form.config_widget_by_key["Option"].switch_button.click()
            task.load_config()
            task.on_create()

        coffee = next(i for i in task.config[task.CONF_ITEMS] if i["id"] == "coffee")
        self.assertTrue(coffee["enabled"])
        self.assertEqual(coffee["schedule"], {"mode": "weekly", "weekdays": [1, 4]})
        self.assertFalse(task.routine_task_configs["coffee"]["Option"])
        self.assertEqual({path for path, _ in writes}, settings)
        self.assertNotIn(ui_thread, [thread for _, thread in writes])

    def test_switching_schedules_keeps_layout_stable_and_edits_the_selected_task(self):
        self.routine.set_item_schedule("coffee", mode=SCHEDULE_MODE_WEEKLY, weekdays=[1, 3, 5])
        self.page.show()
        self.page.select_task("coffee")
        self.page.tabs.item("schedule").click()
        self.app.processEvents()
        panel = self.page.task_schedule_panel
        self.assertFalse(panel.days_row.isHidden())
        self.assertEqual(panel.days_row.description_label.text(), "Mon, Wed, Fri")
        weekly_height = panel.mode_row.height()

        self.page.select_task("daily_claim")
        self.assertTrue(panel.days_row.isHidden())
        immediate_height = panel.mode_row.height()
        self.app.processEvents()
        self.assertEqual(panel.mode_row.height(), immediate_height)
        self.assertEqual(panel.card.contentsRect().height(), panel.mode_row.height())
        panel.mode_combo.setCurrentIndex(1)
        panel.weekday_picker.buttons[2].click()
        self.assertEqual(self.page.rows["daily_claim"].schedule_label.text(), "Mon, Tue")

        self.page.select_task("coffee")
        self.assertEqual(panel.weekday_picker.selected_weekdays(), [1, 3, 5])
        panel.mode_combo.setCurrentIndex(0)
        after_toggle_height = panel.mode_row.height()
        self.app.processEvents()
        self.assertEqual(panel.mode_row.height(), after_toggle_height)
        self.assertEqual(after_toggle_height, weekly_height)
        self.assertEqual(panel.card.contentsRect().height(), panel.mode_row.height())

    def test_anomaly_pilgrimage_preset_displays_and_resets_without_spurious_writes(self):
        self.routine.config.writes = 0
        self.page.refresh_tasks()
        row = self.page.rows["anomaly_pilgrimage"]
        self.assertFalse(row.schedule_label.isHidden())
        self.assertEqual(row.schedule_label.text(), "Fri, Sat, Sun")

        self.page.select_task(None)
        self.page.tabs.item("schedule").click()
        table = self.page.schedule_table
        pilgrimage_row = next(
            index
            for index in range(table.rowCount())
            if table.item(index, 0).data(Qt.ItemDataRole.UserRole) == "anomaly_pilgrimage"
        )
        self.assertEqual(table.item(pilgrimage_row, 1).text(), "Fri, Sat, Sun")
        self.assertEqual(self.routine.config.writes, 0)

        self.page.select_task("anomaly_pilgrimage")
        panel = self.page.task_schedule_panel
        self.assertEqual(panel.mode_combo.currentIndex(), 1)
        self.assertEqual(panel.weekday_picker.selected_weekdays(), [5, 6, 7])
        self.assertTrue(self.page.reset_button.isHidden())
        self.assertEqual(self.routine.config.writes, 0)

        # Override to daily shows reset button and hides left subtitle.
        panel.mode_combo.setCurrentIndex(0)
        self.assertTrue(row.schedule_label.isHidden())
        self.assertFalse(self.page.reset_button.isHidden())
        panel.mode_combo.setCurrentIndex(1)
        self.assertEqual(panel.weekday_picker.selected_weekdays(), [5, 6, 7])
        self.assertTrue(self.page.reset_button.isHidden())
        panel.weekday_picker.buttons[1].click()
        self.assertEqual(row.schedule_label.text(), "Mon, Fri, Sat, Sun")

        # Reset returns to the Fri/Sat/Sun preset and hides reset button again.
        self.page.reset_button.click()
        item = next(
            entry for entry in self.routine.normalize_items() if entry["id"] == "anomaly_pilgrimage"
        )
        self.assertNotIn("schedule", item)
        self.assertFalse(row.schedule_label.isHidden())
        self.assertEqual(row.schedule_label.text(), "Fri, Sat, Sun")
        self.assertTrue(self.page.reset_button.isHidden())

    def test_qlocale_weekday_picker_is_compact_and_row_tooltip_keeps_full_text(self):
        expected_summaries = {
            "zh_CN": "周一、三、五",
            "zh_TW": "週一、三、五",
            "en_US": "Mon, Wed, Fri",
            "ja_JP": "月、水、金",
            "ko_KR": "월, 수, 금",
            "es_ES": "lun, mié, vie",
            "pt_BR": "seg, qua, sex",
        }
        for locale_name, expected in expected_summaries.items():
            app = self._app(None)
            app.locale = QLocale(locale_name)
            with self.subTest(locale=locale_name), patch.object(og, "app", app):
                panel = _TaskSchedulePanel(app.tr)
                self.addCleanup(panel.deleteLater)
                panel.set_schedule({"mode": SCHEDULE_MODE_WEEKLY, "weekdays": [1, 3, 5]})
                picker = panel.weekday_picker
                for day, button in picker.buttons.items():
                    self.assertEqual(len(button.text()), 1)
                    self.assertEqual(
                        button.toolTip(), app.locale.dayName(day, QLocale.FormatType.LongFormat)
                    )
                self.assertLessEqual(picker.sizeHint().width(), 260)
                self.assertEqual(panel.days_row.description_label.text(), expected)

        self.page.select_task("coffee")
        self.page.tabs.item("schedule").click()
        panel = self.page.task_schedule_panel
        panel.mode_combo.setCurrentIndex(1)
        for day in range(2, 8):
            panel.weekday_picker.buttons[day].click()
        row = self.page.rows["coffee"]
        self.assertEqual(row.toolTip(), "coffee\nMon, Tue, Wed, Thu, Fri, Sat, Sun")
        panel.mode_combo.setCurrentIndex(0)
        self.assertEqual(row.toolTip(), "coffee")


if __name__ == "__main__":
    unittest.main()
