"""在受支持的低版本 Windows（19041 <= build < 20348）上启用带边框的 WGC 探测。

ok-script 的 ``windows_graphics_available()`` 用硬编码 build 号判断：build 小于
20348 时直接返回 None，连 WGC 工厂是否存在都不探测。后果是 WGC 被静默丢弃、
实际回退到 BitBlt，但配置与界面仍显示 WGC，不会留下任何日志说明已降级。

这里只在该区间接管判定：真实探测 GraphicsCaptureItem 激活工厂是否存在，
探测成功返回 True，失败则告警并照常降级。区间之外仍交回原实现。
"""

from functools import wraps

import ok
from ok.device.capture_methods import update
from ok.util import window
from ok.util.logger import Logger

logger = Logger.get_logger(__name__)


def _has_window_capture_factory():
    from ok.rotypes.roapi import GetActivationFactory
    from ok.rotypes.Windows.Graphics.Capture import IGraphicsCaptureItemInterop

    return bool(GetActivationFactory('Windows.Graphics.Capture.GraphicsCaptureItem').astype(
        IGraphicsCaptureItemInterop))


def install_wgc_compat():
    original = window.windows_graphics_available
    if getattr(original, '_ok_nte_bordered_wgc', False):
        return

    @wraps(original)
    def available():
        if not window.WGC_MIN_BUILD <= window.WINDOWS_BUILD_NUMBER < window.WGC_NO_BORDER_MIN_BUILD:
            return original()
        try:
            return _has_window_capture_factory()
        except Exception as error:
            logger.warning(f'Bordered WGC unavailable: {error}')
            return False

    available._ok_nte_bordered_wgc = True
    window.windows_graphics_available = available
    update.windows_graphics_available = available
    # OK 是惰性解析这个名字的，但别的导入方可能已经缓存了引用。
    ok.windows_graphics_available = available
