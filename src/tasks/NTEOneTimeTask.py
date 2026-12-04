from ok import PostMessageInteraction, TaskDisabledException
from ok.device.intercation import PynputInteraction


class NTEOneTimeTask:
    # MCP 文件任务模式下游戏由外部拉起, app 的采集就绪标志从不置位;
    # 默认改成"抓不到实时帧才拦", 停止/禁用请求仍照常抛出。置 False 可退回只认标志位。
    capture_guard_fallback = True

    def run(self, *args, **kwargs):
        capture_ready = self.scene.game_capture_ready() and self.executor.connected()
        if not capture_ready and not (
            self.capture_guard_fallback and self._live_frame_available()
        ):
            self.log_warning("Game launch or capture initialization is incomplete; skipping task")
            raise TaskDisabledException("Game capture is not ready")
        if not capture_ready:
            self.log_info("capture ready flag unset but live frame available; continue")
        if isinstance(self.executor.interaction, PostMessageInteraction):
            self.executor.interaction.activate()
        elif isinstance(self.executor.interaction, PynputInteraction):
            self.bring_to_front()
        self.sleep(0.5)
        self.set_check_monthly_card()
        return super().run(*args, **kwargs)

    def _live_frame_available(self) -> bool:
        """兜底判据: 连接在 + 停止/禁用请求穿透 + 真能抓到一帧。

        注意不能只看 nullable_frame(): 任务刚启动时缓存帧还是空的, 必须主动抓一帧。
        """
        self.executor.check_enabled(check_pause=False)
        if not self.executor.connected():
            return False
        frame = self.executor.next_frame()
        if frame is None:
            return False
        size = getattr(frame, "size", 0)
        return isinstance(size, int) and size > 0
