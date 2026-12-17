from src.char.BaseChar import BaseChar
from src.char.Blackbird import Blackbird
from src.combat.planner import FieldClaim, Planner, RoleProfile


class Nitsa(BaseChar):
    cn_name = "妮夏"
    element = BaseChar.ElementType.BLUE

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._released_blackbird_ult = None

    def describe_role(self):
        return RoleProfile(role=Planner.Role.MAIN_DPS, max_field_time=1.8)

    def reset_state(self):
        super().reset_state()
        self._released_blackbird_ult = None

    def combat_plan(self):
        plan = self.plan()
        if self.time_elapsed_accounting_for_freeze(self.last_switch_time) > 2.5:
            plan.add(FieldClaim.normal("Nitsa wants short field time"))
        self.register_ultimate(plan)
        self.register_skill(plan)
        plan.entry = self.perform_entry
        return plan

    def perform_entry(self):
        self.continues_normal_attack(0.2)
        timer = None
        if self.skill_available():
            timer = self.clock.timer(timeout=15)
            while not timer.expired():
                self.click_skill()
                self.sleep(0.2)
                if not self.skill_available():
                    break
        bursted = bool(timer and timer.elapsed() > 2)
        if bursted:
            self.heavy_attack()
            self.continues_normal_attack(2)
            self.click_ultimate()
            self.continues_normal_attack(2)
        self._sync_blackbird_ult(release=bursted)

    def _sync_blackbird_ult(self, *, release: bool) -> None:
        """Hold or release Blackbird's 2nd-stage ult around Nitsa's burst."""
        (blackbird,) = self.get_teammate_by_class(Blackbird)
        if not blackbird or not blackbird.in_ult:
            return
        if release:
            self._released_blackbird_ult = blackbird.last_ultimate_time
            return
        if blackbird.last_ultimate_time == self._released_blackbird_ult:
            return
        if not self.combat_context.is_slot_available(blackbird, slot=Blackbird.END_ULT_SLOT):
            return
        self.combat_context.reserve_actions(
            [Planner.Reserve.action(blackbird, slot=Blackbird.END_ULT_SLOT)],
            until=lambda: (
                self.is_dead
                or not blackbird.in_ult
                or blackbird.last_ultimate_time == self._released_blackbird_ult
            ),
            reason="Nitsa holds Blackbird in_ult until burst completes",
        )
