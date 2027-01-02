# Test case
import unittest

from ok.test.TaskTestCase import TaskTestCase

from src.config import config
from src.tasks.trigger.AutoCombatTask import AutoCombatTask


class TestAutoCombatTask(TaskTestCase):
    task_class = AutoCombatTask

    config = config

    def test_in_team_identifies_active_character_and_team_size(self):
        for image, index in (("01.png", 2), ("02.png", 1)):
            with self.subTest(image=image):
                self.set_image(f"tests/images/{image}")
                self.assertEqual(self.task.in_team(), (True, index, 4))


if __name__ == '__main__':
    unittest.main()
