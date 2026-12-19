from ok import BaseTask, TaskDisabledException

from src.tasks.flow.scene_flow import SceneFlow


class SceneFlowMixin(BaseTask):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.scene_flow = SceneFlow()
        self.scene_flow.propagate(TaskDisabledException)
        self.scene_flow.before_step(self.next_frame)

    def wait_until(
        self,
        condition,
        time_out=0,
        pre_action=None,
        post_action=None,
        settle_time=-1,
        raise_if_not_found=False,
        **kwargs,
    ):
        """Make ordinary waits SceneFlow interrupt safe points while active."""
        effective_condition = condition
        if self.scene_flow.active and not self.scene_flow.handling_interrupt:
            def observed_condition():
                self.scene_flow.safe_point()
                return condition()

            effective_condition = observed_condition

        return super().wait_until(
            effective_condition,
            time_out=time_out,
            pre_action=pre_action,
            post_action=post_action,
            settle_time=settle_time,
            raise_if_not_found=raise_if_not_found,
            **kwargs,
        )
