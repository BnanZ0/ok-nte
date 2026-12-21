from types import SimpleNamespace
from unittest.mock import patch

from ok.test.TaskTestCase import TaskTestCase

from src.Labels import Labels
from src.config import config
from src.tasks.onetime.DSDFarmTask import DSDFarmTask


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
            task.frame[753:753 + h, x:x + w, :3] = icon[:, :, :3]
            self.assertTrue(any(abs(box.x - x) <= 1 for box in task.find_interac()))

    def test_shifted_health_slash(self):
        self.set_image("tests/images/01.png")
        task = self.task
        slash = task.is_in_team()
        self.assertIsNotNone(slash)
        frame = task.frame
        frame[1320:1380, 1140:1480] = frame[1320:1380, 1109:1449].copy()
        self.assertEqual(task.is_in_team().x, slash.x + 31)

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
                frame[240:960, 2300:] = frame[240:960, 2300 - shift:-shift].copy()
                self.assertEqual(task.in_team(), (True, 2, 4))
                self.assertEqual(task.get_char_box(0).x, portrait.x + shift)
                self.assertEqual(task.get_base_char_element_box().x, element.x + shift)
                self.assertEqual(task._detect_current_char_once().index, 2)
        self.set_image("tests/images/02.png")
        self.assertEqual(task.in_team(), (True, 1, 4))
        self.assertEqual(task.get_char_box(0).x, portrait.x)

    def test_team_shift_requires_consensus(self):
        self.set_image("tests/images/01.png")
        for offsets in ([], [32], [21, 36], [32, 31, -9, 0]):
            self.assertEqual(self.task._resolve_char_ui_offset(offsets), 0)
        self.assertEqual(self.task._resolve_char_ui_offset([32, 32, 33, -9]), 32)

    def test_skill_cooldowns_follow_shifted_hud(self):
        task = self.task
        with patch.object(task, "get_current_char", return_value=SimpleNamespace(index=0)):
            for shift in (35, 0):
                self.set_image("tests/images/01.png")
                frame = task.frame
                if shift:
                    frame[240:960, 2300:] = frame[240:960, 2256:-44].copy()
                    frame[1200:, 2140:] = frame[1200:, 2140 - shift:-shift].copy()
                self.assertEqual(task.in_team(), (True, 2, 4))
                task.scene.cd_refreshed = False
                task.refresh_cd()
                self.assertEqual(task.cds[0]["skill"], 15.7)
                self.assertEqual(task.cds[0]["ultimate"], 20.1)
