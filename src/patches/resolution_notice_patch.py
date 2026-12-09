"""Keep OK-NTE's resolution diagnostics in the log instead of popping alerts."""

from functools import update_wrapper
from types import FunctionType

from ok.core.start_controller import StartController
from ok.util.logger import Logger

logger = Logger.get_logger(__name__)


def _log_notice(message, tray=False, show_tab=None):
    logger.info(f"Resolution advisory: {message}")


def install_resolution_notice_patch():
    original = StartController.check_resolution
    if getattr(original, "_ok_nte_resolution_notice_patch", False):
        return
    # Use a private globals mapping for this method only. Do not replace the
    # module's notification functions: other startup errors must still show.
    scoped_globals = dict(original.__globals__, alert_info=_log_notice, alert_error=_log_notice)
    patched = FunctionType(
        original.__code__, scoped_globals, original.__name__, original.__defaults__, original.__closure__
    )
    patched.__kwdefaults__ = original.__kwdefaults__
    update_wrapper(patched, original)
    patched._ok_nte_resolution_notice_patch = True
    StartController.check_resolution = patched
