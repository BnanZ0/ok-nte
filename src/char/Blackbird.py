from src.char.BaseChar import BaseChar
from src.combat.planner import (
    FieldClaim,
    Planner,
    RoleProfile,
)
from src.Labels import Labels


class Blackbird(BaseChar):
    cn_name = "黑羽"
    element = BaseChar.ElementType.BLUE
    ULT_DURATION = 15
    ENH_SKILL_COUNT = 1
    END_ULT_SLOT = "blackbird_end_ult"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.in_ult = None
        self.claim_after_skill = False

    def describe_role(self):
        return RoleProfile(role=Planner.Role.SUB_DPS)

    def combat_plan(self):
        plan = self.plan()
        self.register_skill(
            plan,
            add_tags=Planner.ActionTag.HIGH_PRIORITY,
            can_execute=self._can_use_skill,
            priority_ready=self._skill_priority_ready,
        )
        plan.register(
            self.start_ultimate,
            name=f"{self}_ultimate",
            slot=Planner.ActionSlot.ULTIMATE,
            tags={Planner.ActionTag.ULTIMATE_ACTION, Planner.ActionTag.TEAM_BUFF},
            reason="ultimate action available",
            can_execute=self._can_start_ultimate,
            priority_ready=self._can_start_ultimate,
        )
        plan.register(
            self.end_ultimate,
            name=f"{self}_end_ultimate",
            slot=self.END_ULT_SLOT,
            tags={Planner.ActionTag.ULTIMATE_ACTION},
            reason="end ultimate available",
            can_execute=self._can_end_ultimate,
            priority_ready=self._can_end_ultimate_priority,
        )

        if self._should_return_from_ult():
            plan.add(FieldClaim.low(reason="in ultimate"))

        plan.entry = self.perform_entry
        return plan

    def _can_use_skill(self):
        return bool(self.in_ult) or self.should_instant_cycle()

    def _skill_priority_ready(self):
        if self.in_ult and not self._should_return_from_ult():
            return False
        return self.should_instant_cycle()

    def _can_start_ultimate(self):
        return not self.in_ult and self.ultimate_available()

    def _can_end_ultimate(self):
        return bool(self.in_ult)

    def _can_end_ultimate_priority(self):
        return bool(self.in_ult) and self.ultimate_available()

    def start_ultimate(self) -> bool:
        if not self.click_ultimate():
            return False
        self.in_ult = True
        return True

    def end_ultimate(self) -> bool:
        if not self.in_ult:
            return False
        self.click_ultimate()
        self.in_ult = False
        return True

    def perform_entry(self):
        if self.in_ult is None:
            self.in_ult = bool(
                self.task.wait_until(
                    lambda: self.task.find_one(Labels.blackbird_ult_2),
                    post_action=self.click_with_interval,
                    time_out=0.5,
                )
            )

        if self.in_ult:
            if not self.end_ultimate():
                self.continues_normal_attack(1.8)
                self.click_skill()
                return

        if self.click_skill() and self.ultimate_available() and not self.claim_after_skill:
            self.claim_after_skill = True
            if next_char := self.find_element_reaction_target():
                if next_char.describe_role().role is Planner.Role.MAIN_DPS:
                    self.combat_context.request_route(
                        next_char.normal_attack, return_to_source=True
                    )
                else:
                    self.combat_context.request_route(next_char, return_to_source=True)
            return

        self.claim_after_skill = False

        if self.start_ultimate():
            self.perform_in_ult()
            self.combat_context.request_route(
                self.get_teammates_by_role(Planner.Role.MAIN_DPS),
                reason="Blackbird request dps",
            )

    def _should_return_from_ult(self):
        if not self.in_ult:
            return False
        return self.combat_context.is_slot_available(self, slot=self.END_ULT_SLOT)

    def perform_in_ult(self):
        self.logger.info("start perform_in_ult")
        timer = self.clock.timer(timeout=self.ULT_DURATION)
        skill_count = 0
        while not timer.expired():
            if timer.elapsed() > 1 and not self.ultimate_available(False):
                break
            if skill_count < self.ENH_SKILL_COUNT and self.click_skill():
                skill_count += 1
            if skill_count >= self.ENH_SKILL_COUNT:
                break
            self.normal_attack()
            self.sleep(0.1)
        self.logger.info("end perform_in_ult")

    def reset_state(self):
        super().reset_state()
        self.in_ult = None
        self.claim_after_skill = False

    def on_combat_end(self, chars):
        super().on_combat_end(chars)
        self.in_ult = None
        self.claim_after_skill = False
        self.switch_other_char()

    @property
    def ultimate_freeze_wait(self):
        return 2 if self.in_ult else 2.6

    def click_skill(
        self,
        down_time: float = 0.05,
        post_sleep: float = 0,
        send_click: bool = True,
        time_out: float = 0,
    ) -> bool:
        ret = super().click_skill(down_time, post_sleep, send_click, time_out)
        if not self.in_ult and ret:
            self.task.wait_until(self.is_cycle_full, time_out=1)
        return ret
