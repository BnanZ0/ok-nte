"""Keep notifications local unless a task explicitly requests bot delivery."""

from contextvars import ContextVar
from functools import wraps

_PATCH_INSTALLED = False


class BotNotificationMessage(str):
    """Plain notification text explicitly allowed to reach external providers."""


def install_bot_notification_patch(*, use_gui: bool) -> None:
    global _PATCH_INSTALLED
    if _PATCH_INSTALLED:
        return

    from ok.notification import NotificationManager

    if use_gui:
        from ok.ui.qt.MainWindow import MainWindow as NotificationHost
    else:
        from ok import HeadlessApp as NotificationHost

    original_show = NotificationHost.show_notification
    original_submit = NotificationManager.submit
    allowed = ContextVar("bot_notification_allowed", default=False)

    @wraps(original_show)
    def show_notification(self, message, *args, **kwargs):
        # Translation can strip the message marker before submit() runs.
        token = allowed.set(isinstance(message, BotNotificationMessage))
        try:
            return original_show(self, message, *args, **kwargs)
        finally:
            allowed.reset(token)

    @wraps(original_submit)
    def submit(self, *args, **kwargs):
        if allowed.get():
            return original_submit(self, *args, **kwargs)
        return None

    NotificationHost.show_notification = show_notification
    NotificationManager.submit = submit
    _PATCH_INSTALLED = True
