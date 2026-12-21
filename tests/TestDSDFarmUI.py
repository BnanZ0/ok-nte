from ok.test.TaskTestCase import TaskTestCase

from src.config import config
from src.tasks.onetime.DSDFarmTask import DSDFarmTask


class TestDSDFarmUI(TaskTestCase):
    task_class = DSDFarmTask
    config = config

    def test_shifted_health_slash(self):
        self.set_image("tests/images/01.png")
        task = self.task
        slash = task.is_in_team()
        self.assertIsNotNone(slash)
        frame = task.frame
        frame[1320:1380, 1140:1480] = frame[1320:1380, 1109:1449].copy()
        self.assertEqual(task.is_in_team().x, slash.x + 31)
