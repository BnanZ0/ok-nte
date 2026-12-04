import unittest
from unittest.mock import Mock

from ok import TaskDisabledException
from ok.task.TaskExecutor import ExecutorJob

from src.tasks.NTEOneTimeTask import NTEOneTimeTask


class _BaseTask:
    def run(self, *args, **kwargs):
        self.base_run_called = True


class _OneTimeTask(NTEOneTimeTask, _BaseTask):
    def __init__(self, *, connected, game_capture_ready=False, job_owner=None):
        self.scene = Mock()
        self.scene.game_capture_ready.return_value = game_capture_ready
        self.executor = Mock()
        self.executor.connected.return_value = connected
        self.executor.interaction = None
        self.executor.current_job = (
            ExecutorJob(self.executor, self.run, owner=job_owner) if job_owner else None
        )
        self.log_warning = Mock()
        self.sleep = Mock()
        self.set_check_monthly_card = Mock()
        self.base_run_called = False


class TestNTEOneTimeTask(unittest.TestCase):
    def test_regular_task_requires_launcher_readiness(self):
        for owner in (None, "run-code"):
            with self.subTest(owner=owner):
                task = _OneTimeTask(connected=True, job_owner=owner)

                with self.assertRaises(TaskDisabledException):
                    task.run()

                self.assertFalse(task.base_run_called)

    def test_mcp_task_requires_capture_connection(self):
        task = _OneTimeTask(connected=False, job_owner="mcp:test-run")

        with self.assertRaises(TaskDisabledException):
            task.run()

        self.assertFalse(task.base_run_called)

    def test_mcp_task_runs_with_connected_capture_without_launcher_readiness(self):
        task = _OneTimeTask(connected=True, job_owner="mcp:test-run")

        task.run()

        self.assertTrue(task.base_run_called)

    def test_regular_task_runs_when_launcher_is_ready_and_capture_is_connected(self):
        task = _OneTimeTask(connected=True, game_capture_ready=True)

        task.run()

        self.assertTrue(task.base_run_called)
        task.set_check_monthly_card.assert_called_once()
