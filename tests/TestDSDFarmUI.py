from types import SimpleNamespace
from unittest.mock import patch

from ok.test.TaskTestCase import TaskTestCase

from src.combat.BaseCombatTask import BaseCombatTask
from src.config import config
from src.Labels import Labels
from src.tasks.daily.DailyNightsTask import DailyNightsTask
from src.tasks.onetime.DSDFarmTask import DSDFarmTask
from src.tasks.trigger.AutoCombatTask import AutoCombatTask


class TestDSDFarmUI(TaskTestCase):
    task_class = DSDFarmTask
    config = config

    def test_shifted_campfire_prompt(self):
        self.set_image("tests/images/01.png")
        task = self.task
        icon = task.get_feature_by_name(Labels.interactable).mat
        h, w = icon.shape[:2]
        for x in (1536, 1567):
            self.set_image("tests/images/01.png")
            task.frame[753 : 753 + h, x : x + w, :3] = icon[:, :, :3]
            self.assertTrue(any(abs(box.x - x) <= 1 for box in task.find_interac()))

    def test_shifted_health_slash(self):
        self.set_image("tests/images/01.png")
        task = self.task
        slash = task.is_in_team()
        self.assertIsNotNone(slash)
        frame = task.frame
        frame[1320:1380, 1140:1480] = frame[1320:1380, 1109:1449].copy()
        self.assertEqual(task.is_in_team().x, slash.x + 31)

    def test_daily_nights_recognizes_shifted_team(self):
        self.set_image("tests/images/01.png")
        task = DailyNightsTask(self.task.executor, None)
        task.after_init(executor=self.task.executor, scene=self.task.scene)
        self.assertEqual(task.in_team(), (True, 2, 4))
        original_x = task.get_char_box(0).x
        self.set_image("tests/images/01.png")
        frame = task.frame
        frame[240:960, 2300:] = frame[240:960, 2259:-41].copy()
        self.assertEqual(task.in_team(), (True, 2, 4))
        self.assertEqual(task.get_char_box(0).x, original_x + 41)

    def test_team_moves_right_and_returns_to_world(self):
        self.set_image("tests/images/01.png")
        task = self.task
        self.assertEqual(task.in_team(), (True, 2, 4))
        portrait = task.get_char_box(0)
        element = task.get_base_char_element_box()
        for shift in (30, 41, 44):
            with self.subTest(shift=shift):
                self.set_image("tests/images/01.png")
                frame = task.frame
                frame[240:960, 2300:] = frame[240:960, 2300 - shift : -shift].copy()
                self.assertEqual(task.in_team(), (True, 2, 4))
                self.assertEqual(task.get_char_box(0).x, portrait.x + shift)
                self.assertEqual(task.get_base_char_element_box().x, element.x + shift)
                self.assertEqual(task.get_base_char_element_box().width, element.width)
                self.assertEqual(task._detect_current_char_once().index, 2)
        self.set_image("tests/images/02.png")
        self.assertEqual(task.in_team(), (True, 1, 4))
        self.assertEqual(task.get_char_box(0).x, portrait.x)

    def test_team_shift_requires_consensus_and_survives_occlusion(self):
        self.set_image("tests/images/01.png")
        task = self.task
        task.in_team()
        skill = task.get_box_by_name(Labels.box_skill)

        def calibrate(offsets):
            matches = [
                task.get_box_by_name(f"char_{i + 1}_text").copy(x_offset=dx)
                for i, dx in enumerate(offsets)
            ]
            matches.extend([None] * (4 - len(matches)))
            with patch.object(task, "_multi_stage_char_match", return_value=matches):
                task._update_char_ui_offset()
            return task.get_box_by_name(Labels.box_skill).x - skill.x

        ambiguous = ([], [32], [21, 36], [32, 31, -9, 0])
        for offsets in ambiguous:
            self.assertEqual(calibrate(offsets), 0)
        self.assertEqual(calibrate([32, 32, 33, -9]), 32)
        for offsets in ambiguous:
            self.assertEqual(calibrate(offsets), 32)
        self.assertEqual(calibrate([0, 0, 1]), 0)

    def test_base_combat_keeps_original_layout(self):
        self.set_image("tests/images/01.png")
        task = self.task
        normal = BaseCombatTask(task.executor, None)
        normal.after_init(executor=task.executor, scene=task.scene)
        self.assertEqual(normal.in_team(), (True, 2, 4))
        portrait = normal.get_char_box(0)
        frame = task.frame
        frame[240:960, 2300:] = frame[240:960, 2259:-41].copy()
        self.assertEqual(task.in_team(), (True, 2, 4))
        self.assertEqual(normal.get_char_box(0).x, portrait.x)
        self.assertEqual(task.get_char_box(0).x, portrait.x + 41)
        for label in (Labels.box_skill, Labels.box_ultimate):
            self.assertEqual(task.get_box_by_name(label).x, normal.get_box_by_name(label).x + 32)
        self.assertLess(normal.interac_box.width, task.interac_box.width)
        frame[1320:1380, 1140:1480] = frame[1320:1380, 1109:1449].copy()
        self.assertIsNotNone(task.is_in_team())
        self.assertIsNone(normal.is_in_team())

    def test_auto_combat_resets_offset_on_next_trigger(self):
        self.set_image("tests/images/01.png")
        task = AutoCombatTask(self.task.executor, None)
        task.after_init(executor=self.task.executor, scene=self.task.scene)
        self.assertEqual(task.in_team(), (True, 2, 4))
        portrait = task.get_char_box(0)
        labels = (Labels.box_skill, Labels.box_ultimate)
        original = [task.get_box_by_name(label).x for label in labels]

        frame = task.frame
        frame[240:960, 2300:] = frame[240:960, 2259:-41].copy()
        frame[1320:1380, 1140:1480] = frame[1320:1380, 1109:1449].copy()
        self.assertEqual(task.in_team(), (True, 2, 4))
        self.assertEqual(task.get_char_box(0).x, portrait.x + 41)
        for label, x in zip(labels, original):
            self.assertEqual(task.get_box_by_name(label).x, x + 32)

        # 队伍栏暂时被遮挡时保留偏移, 下一次触发时清零。
        frame[240:960, 2300:] = 0
        self.assertFalse(task.in_team()[0])
        for label, x in zip(labels, original):
            self.assertEqual(task.get_box_by_name(label).x, x + 32)
        with patch.object(task, "in_combat", return_value=False):
            task.run()
        for label, x in zip(labels, original):
            self.assertEqual(task.get_box_by_name(label).x, x)
        self.set_image("tests/images/01.png")
        self.assertEqual(task.in_team(), (True, 2, 4))
        self.assertEqual(task.get_char_box(0).x, portrait.x)

    def test_skill_cooldowns_follow_shifted_hud(self):
        task = self.task
        with patch.object(task, "get_current_char", return_value=SimpleNamespace(index=0)):
            for shift in (35, 0):
                self.set_image("tests/images/01.png")
                frame = task.frame
                if shift:
                    frame[240:960, 2300:] = frame[240:960, 2256:-44].copy()
                    frame[1200:, 2140:] = frame[1200:, 2140 - shift : -shift].copy()
                self.assertEqual(task.in_team(), (True, 2, 4))
                task.scene.cd_refreshed = False
                task.refresh_cd()
                self.assertEqual(task.cds[0]["skill"], 15.7)
                self.assertEqual(task.cds[0]["ultimate"], 20.1)
