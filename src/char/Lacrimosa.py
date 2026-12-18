from src.char.BaseChar import BaseChar
from src.combat.planner import Planner, RoleProfile


class Lacrimosa(BaseChar):
    cn_name = "安魂曲"
    element = BaseChar.ElementType.PURPLE

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

    def describe_role(self):
        return RoleProfile(
            role=Planner.Role.MAIN_DPS,
            max_field_time=1.5,
        )

    def combat_plan(self):
        plan = self.plan()
        self.register_ultimate(plan)
        self.register_skill(plan)
        return plan

    def on_combat_end(self, chars):
        self.switch_other_char()
