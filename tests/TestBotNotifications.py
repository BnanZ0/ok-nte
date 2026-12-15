import unittest
from threading import Thread
from types import MethodType, SimpleNamespace
from unittest.mock import Mock, patch

from ok import HeadlessApp, og
from ok.core.notifications import alert_info
from ok.notification import NotificationManager
from ok.ui.qt.MainWindow import MainWindow
from ok.util.GlobalConfig import BARK_NOTIFICATION_ENABLED

from src.events import communicate
from src.patches import bot_notification_patch, startup_patches
from src.patches.bot_notification_patch import BotNotificationMessage
from src.tasks.BaseNTETask import BaseNTETask


def make_notification_manager():
    manager = object.__new__(NotificationManager)
    manager.config = {BARK_NOTIFICATION_ENABLED: True}
    manager.notify_system = Mock()
    manager.pipeline = Mock()
    return manager


def make_task():
    task = object.__new__(BaseNTETask)
    task.logger = Mock()
    task.info = {}
    task._executor = SimpleNamespace(nullable_frame=lambda: None)
    return task


class TestBotNotificationPatch(unittest.TestCase):
    def test_headless_startup_keeps_ordinary_notifications_local(self):
        app = object.__new__(HeadlessApp)
        app.tr = str
        manager = app.notification_manager = make_notification_manager()
        task = make_task()

        with (
            patch.object(startup_patches, "parse_arguments_to_map", return_value={"headless": True}),
            patch.object(startup_patches, "install_i18n_patch"),
            patch.object(bot_notification_patch, "_PATCH_INSTALLED", False),
            patch.object(HeadlessApp, "show_notification", HeadlessApp.show_notification),
            patch.object(NotificationManager, "submit", NotificationManager.submit),
            patch("ok.core.events._dispatcher", None),
        ):
            startup_patches.install_startup_patches()
            with communicate.notification.subscribed(app.show_notification):
                alert_info("framework", tray=True)
                task.log_error("error", notify=True)
                task.log_bot_info("report")
                task.log_info("report", notify=True)

        self.assertEqual(manager.notify_system.call_count, 4)
        manager.notify_system.assert_any_call("", "error", True, True)
        manager.pipeline.submit.assert_called_once_with("", "report", [])

    def test_forwards_changed_sender_parameters_without_constructing_them(self):
        manager = object.__new__(NotificationManager)

        def future_show(window, message, *, priority):
            return window.notification_manager.submit(payload=str(message), priority=priority)

        with (
            patch.object(bot_notification_patch, "_PATCH_INSTALLED", False),
            patch.object(MainWindow, "show_notification", future_show),
            patch.object(NotificationManager, "submit") as sender,
        ):
            bot_notification_patch.install_bot_notification_patch(use_gui=True)
            window = SimpleNamespace(notification_manager=manager)
            result = MainWindow.show_notification(
                window, message=BotNotificationMessage("result"), priority="high"
            )

        sender.assert_called_once_with(manager, payload="result", priority="high")
        self.assertIs(result, sender.return_value)


class TestBotNotifications(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(bot_notification_patch, "_PATCH_INSTALLED", False))
        self.enterContext(patch.object(MainWindow, "show_notification", MainWindow.show_notification))
        self.enterContext(patch.object(NotificationManager, "submit", NotificationManager.submit))
        bot_notification_patch.install_bot_notification_patch(use_gui=True)
        self.manager = make_notification_manager()
        self.external_submit = self.manager.pipeline.submit
        self.window = SimpleNamespace(
            notification_manager=self.manager,
            window=lambda: None,
            navigate_tab=Mock(),
        )
        self.window.show_notification = MethodType(MainWindow.show_notification, self.window)
        self.enterContext(communicate.notification.subscribed(self.window.show_notification))
        self.popup = self.enterContext(patch("ok.ui.qt.MainWindow.show_toast"))
        self.enterContext(patch.object(og, "app", SimpleNamespace(tr=lambda text: text)))
        self.enterContext(patch("ok.core.events._dispatcher", None))
        self.task = make_task()

    def test_framework_and_task_notifications_stay_local(self):
        alert_info("framework notification", tray=True)
        self.task.log_info("info", notify=True)
        self.task.log_warning("warning", notify=True)
        self.task.log_error("error", notify=True)

        self.external_submit.assert_not_called()
        self.assertEqual(self.popup.call_count, 4)
        self.assertEqual(self.manager.notify_system.call_count, 4)
        self.manager.notify_system.assert_any_call("", "error", True, True)

    def test_custom_bar_uses_the_ui_thread_without_replacing_framework_notifications(self):
        from ok.ui.qt.events import QtEventDispatcher
        from PySide6.QtCore import QCoreApplication, QEvent, QThread
        from PySide6.QtWidgets import QApplication, QWidget

        from src.ui.foundation.info_bar import install_info_bar_handler

        type(self)._qt_app = QApplication.instance() or QApplication([])
        app = type(self)._qt_app
        parent = QWidget()
        threads = []
        forwarded = []
        dispatcher = QtEventDispatcher()
        with (
            patch("ok.core.events._dispatcher", dispatcher.dispatch),
            communicate.any.subscribed(forwarded.append),
            patch(
                "src.ui.foundation.info_bar.show_toast",
                side_effect=lambda *args, **kwargs: threads.append(QThread.currentThread()),
            ) as toast,
        ):
            install_info_bar_handler(parent)
            install_info_bar_handler(parent)
            self.addCleanup(communicate.info_bar_requested.disconnect, parent._info_bar_handler)
            worker = Thread(
                target=communicate.info_bar_requested.emit,
                kwargs={"title": "External Code", "content": "external error", "duration": -1},
            )
            worker.start()
            worker.join(timeout=5)
            self.assertFalse(worker.is_alive())
            toast.assert_not_called()
            app.processEvents()
            toast.assert_called_once()
            self.assertEqual(threads, [app.thread()])
            self.assertEqual(toast.call_args.kwargs["duration"], 0)
            self.assertEqual(toast.call_args.kwargs["tone"], "danger")
            self.assertIs(toast.call_args.args[0], parent)
            events = [event for event in forwarded if event.name == "info_bar_requested"]
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0].kwargs["duration"], -1)
            self.popup.assert_not_called()
            self.task.log_error("ordinary error", notify=True)
            self.popup.assert_called_once_with(
                None, "ordinary error", None, "danger", duration=8000
            )

            communicate.info_bar_requested.emit(
                title="Saved", content="custom duration", success=True, duration=12000
            )
            app.processEvents()
            self.assertEqual(toast.call_args.kwargs["duration"], 12000)
            self.assertEqual(toast.call_args.kwargs["tone"], "success")
            pending = []
            with patch(
                "ok.core.events._dispatcher", side_effect=lambda *args: pending.append(args)
            ):
                communicate.info_bar_requested.emit(title="Queued", content="before destruction")
            parent.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            for callback, args, kwargs in pending:
                callback(*args, **kwargs)
            communicate.info_bar_requested.emit(title="Closed", content="after destruction")
            app.processEvents()
            self.assertEqual(toast.call_count, 2)

        self.external_submit.assert_not_called()

    def test_queued_bot_log_sends_original_text_once(self):
        pending = []
        message = "success: ['daily']\nfailed: []\nskipped: []"
        with patch("ok.core.events._dispatcher", side_effect=lambda *args: pending.append(args)):
            self.task.log_bot_info(message)
            alert_info(message, tray=True)
        for callback, args, kwargs in pending:
            callback(*args, **kwargs)

        self.assertEqual(self.task.info["Log"], message)
        self.popup.assert_any_call(None, message, None, "neutral", duration=8000)
        self.manager.notify_system.assert_any_call("", message, False, True)
        self.external_submit.assert_called_once_with("", message, [])

    def test_nested_notification_and_exception_do_not_leak_permission(self):
        def nested_popup(_window, message, *_, **_options):
            if message == "bot result":
                self.window.show_notification("ordinary nested notification", tray=True)

        self.popup.side_effect = nested_popup
        self.window.show_notification(BotNotificationMessage("bot result"), tray=True)
        self.external_submit.assert_called_once_with("", "bot result", [])

        self.window.navigate_tab.side_effect = RuntimeError("notification failed")
        with self.assertRaises(RuntimeError):
            self.window.show_notification(BotNotificationMessage("another result"))
        self.manager.submit("", "ordinary notification after error")

        self.assertEqual(self.external_submit.call_count, 2)

    def test_reinstall_keeps_the_same_handlers(self):
        show = MainWindow.show_notification
        submit = NotificationManager.submit
        bot_notification_patch.install_bot_notification_patch(use_gui=True)
        self.assertIs(MainWindow.show_notification, show)
        self.assertIs(NotificationManager.submit, submit)
        self.task.log_bot_info("result")
        self.external_submit.assert_called_once_with("", "result", [])
