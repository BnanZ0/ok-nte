import unittest
from concurrent.futures import Future
from unittest.mock import Mock

from src.combat.CombatCheck import CombatCheck


class TestableCombatCheck(CombatCheck):
    @property
    def thread_pool_executor(self):
        return self.fake_executor


class TestCombatDetectAsync(unittest.TestCase):
    def setUp(self):
        self.first = Future()
        self.second = Future()
        task = self.task = object.__new__(TestableCombatCheck)
        task._lv_async = True
        task.find_lv_future = None
        task.fake_executor = Mock()
        task.fake_executor.submit.side_effect = [self.first, self.second]
        task.find_lv_async(frame="old")

    def test_forced_lv_refresh_ignores_cancelled_old_future(self):
        self.assertTrue(self.task.find_lv_async(frame="new", force=True))
        self.assertTrue(self.first.cancelled())
        self.assertIs(self.task.find_lv_future, self.second)
        self.assertTrue(self.task._lv_async)

    def test_old_result_does_not_clear_pending_refresh(self):
        self.first.set_running_or_notify_cancel()
        self.task.find_lv_async(frame="new", force=True)
        self.first.set_result(False)
        self.assertIs(self.task.find_lv_future, self.second)
        self.assertTrue(self.task._lv_async)
        self.second.set_result(False)
        self.assertIs(self.task._lv_async, False)

    def test_running_old_request_cannot_overwrite_new_result(self):
        self.first.set_running_or_notify_cancel()
        self.task.find_lv_async(frame="new", force=True)
        self.second.set_result(False)
        self.assertIs(self.task._lv_async, False)
        self.first.set_result(True)
        self.assertIs(self.task._lv_async, False)
        self.assertIsNone(self.task.find_lv_future)


if __name__ == "__main__":
    unittest.main()
