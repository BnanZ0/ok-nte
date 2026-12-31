import threading
import unittest
from concurrent.futures import Future
from types import SimpleNamespace
from unittest.mock import Mock, patch

import shiboken6
from ok.core.events import EventSignal
from PySide6.QtWidgets import QApplication

from src.ui.RunCodeTab import RunCodeTab


class SampleTask:
    pass


class RunCodeTabTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tasks = [SampleTask()]
        self.updated = EventSignal("task_list_updated")
        self.enterContext(patch("src.ui.RunCodeTab.communicate", task_list_updated=self.updated))
        config = {"target_task": "SampleTask"}
        self.enterContext(patch("src.ui.RunCodeTab.Config", return_value=config))
        self.tab = RunCodeTab()
        self.addCleanup(self.cleanup_tab)
        self.executor = SimpleNamespace(
            get_all_tasks=lambda: self.tasks, submit=Mock(), exit_event=threading.Event()
        )
        self.tab.executor = self.executor
        self.app.processEvents()

    def cleanup_tab(self):
        if shiboken6.isValid(self.tab):
            self.tab.dispose()
            shiboken6.delete(self.tab)

    def submit_code(self, code):
        future = Future()
        self.executor.submit.return_value = SimpleNamespace(future=future)
        self.tab.editor.setPlainText(code)
        self.tab.run_code()
        run = self.executor.submit.call_args.args[0]
        future.set_result(run())

    def test_search_matches_substring_and_incomplete_search_cannot_run_previous_task(self):
        selector = self.tab.task_selector
        self.assertIs(selector.currentData(), self.tasks[0])
        selector.setEditText("pLEt")
        completer = selector.completer()
        completer.setCompletionPrefix(selector.currentText())
        self.assertEqual(completer.completionCount(), 1)
        self.assertEqual(completer.currentCompletion(), "SampleTask")
        with patch("src.ui.RunCodeTab.show_toast"):
            self.tab.run_code()
        self.executor.submit.assert_not_called()
        selector.setCurrentIndex(0)
        self.assertIsNone(selector.currentData())
        self.assertEqual(self.tab.config["target_task"], "")

    def test_no_task_run_removes_both_aliases_and_keeps_session_variables(self):
        self.submit_code("answer = 42")
        self.app.processEvents()
        self.tab.task_selector.setCurrentIndex(0)
        self.submit_code("answer, 'self' in globals(), 'task' in globals()")
        self.app.processEvents()
        self.assertIn(">>> (42, False, False)", self.tab.output.toPlainText())

    def test_reload_replaces_selection_and_releases_bindings_only(self):
        self.submit_code("answer = 42\nself is task")
        self.app.processEvents()
        self.assertIn(">>> True", self.tab.output.toPlainText())
        namespace = self.tab.session.namespace
        self.tasks[:] = [type("SampleTask", (), {"__module__": __name__})()]
        self.updated.emit()
        self.assertIs(self.tab.task_selector.currentData(), self.tasks[0])
        self.assertNotIn("task", namespace)
        self.assertNotIn("self", namespace)
        self.assertEqual(namespace["answer"], 42)

    def test_reload_during_job_defers_unbinding_until_queued_completion(self):
        self.submit_code("print('running')")
        self.tasks.clear()
        self.updated.emit()
        namespace = self.tab.session.namespace
        self.assertIs(namespace["self"], namespace["task"])
        self.app.processEvents()
        self.assertNotIn("task", namespace)
        self.assertNotIn("self", namespace)

    def test_output_actions_wait_for_queued_completion_and_clear(self):
        def assert_actions(enabled):
            self.assertEqual(self.tab.copy_button.isEnabled(), enabled)
            self.assertEqual(self.tab.clear_output_button.isEnabled(), enabled)

        assert_actions(False)
        self.submit_code("print('hello')")
        self.assertIn("hello", self.tab.output.toPlainText())
        assert_actions(False)
        self.app.processEvents()
        assert_actions(True)
        self.tab.clear_output()
        self.assertTrue(self.tab.output.document().isEmpty())
        assert_actions(False)

    def test_dispose_ignores_pending_screenshot_and_task_updates(self):
        self.tab.selected_images = ["frame.png"]
        with patch("src.ui.RunCodeTab.threading.Thread"):
            self.tab.run_code()
        self.assertFalse(self.tab.run_button.isEnabled())
        self.tab.dispose()
        self.tab.capture_prepared.emit(("", self.tasks[0], object(), object(), None))
        self.executor.submit.assert_not_called()
        self.tasks.clear()
        self.updated.emit()
        self.assertEqual(self.tab.task_selector.count(), 2)

    def test_screenshot_worker_can_finish_after_qt_deletion(self):
        self.tab.selected_images = ["frame.png"]
        with patch("src.ui.RunCodeTab.threading.Thread") as thread:
            self.tab.run_code()
        worker = thread.call_args.kwargs
        self.cleanup_tab()
        with patch("ok.device.capture_methods.image.ImageCaptureMethod") as capture:
            worker["target"](*worker["args"])
            capture.assert_called_once_with(self.executor.exit_event, ["frame.png"])
        self.executor.submit.assert_not_called()

    def test_worker_callbacks_after_qt_deletion_are_harmless(self):
        future = Future()
        job = SimpleNamespace(future=future)
        with patch("src.ui.RunCodeTab.CodeSession.submit", return_value=job) as submit:
            self.tab.run_code()
        output = submit.call_args.kwargs["on_output"]
        self.cleanup_tab()
        output("late output")
        with self.assertNoLogs("concurrent.futures", level="ERROR"):
            future.set_result(None)
