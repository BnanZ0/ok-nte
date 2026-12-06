import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np
from ok import Box, CannotFindException
from ok.util.file import read_json_file, write_json_file

from src.combat.BaseCombatTask import TeamSurvivalStatus
from src.scene.PositionMap import PositionMap
from src.tasks.AnomalyHunter import AnomalyHunter
from src.tasks.BaseStaminaTask import BaseStaminaTask
from src.utils.game_templates import WORLDBOSS_ITEM


class TestAnomalyHunterClaimFallback(unittest.TestCase):
    def _make_hunter(self, *, keep_reward_dungeon):
        hunter = object.__new__(AnomalyHunter)
        hunter.config = {}
        if keep_reward_dungeon is not None:
            hunter.config[hunter.CONF_KEEP_DUNGEON] = keep_reward_dungeon
        hunter.info_set = Mock()
        hunter.log_warning = Mock()
        hunter.log_info = Mock()
        hunter.ensure_main = Mock()
        hunter.resolve_stamina_target = Mock(return_value=None)
        hunter.open_hunter_page = Mock()
        hunter.sleep = Mock()
        hunter.get_stamina = Mock(return_value=hunter.TASK_COST)
        hunter.start_hunter_attempt = Mock()
        hunter.wait_in_team = Mock()
        hunter.rotate_and_find_treasure = Mock(return_value=True)
        hunter.walk_until_combat = Mock(return_value=True)
        hunter.combat_once = Mock(return_value=TeamSurvivalStatus.NO_DEATHS)
        hunter.walk_to_boss_treasure = Mock(return_value=True)
        hunter.wait_until = Mock(return_value=True)
        hunter.operate_click = Mock()
        hunter.exit_anomaly = Mock()
        hunter.click_nearest_map_teleport = Mock()
        return hunter

    def _run_hunter(self, hunter):
        with patch.object(BaseStaminaTask, "run"):
            hunter.run()

    def test_claim_failure_retries_when_keep_is_disabled_or_absent(self):
        for keep_reward_dungeon in (False, None):
            with self.subTest(keep_reward_dungeon=keep_reward_dungeon):
                hunter = self._make_hunter(keep_reward_dungeon=keep_reward_dungeon)
                hunter.walk_to_boss_treasure.side_effect = [False, True]

                self.assertTrue(hunter.do_run())

                self.assertEqual(hunter.start_hunter_attempt.call_count, 2)
                hunter.click_nearest_map_teleport.assert_called_once()

    def test_claim_failure_keeps_dungeon_when_enabled(self):
        for leftover_treasure in (True, False):
            with self.subTest(leftover_treasure=leftover_treasure):
                hunter = self._make_hunter(keep_reward_dungeon=True)
                hunter.rotate_and_find_treasure.return_value = leftover_treasure
                hunter.walk_to_boss_treasure.return_value = not leftover_treasure
                hunter.combat_once.return_value = TeamSurvivalStatus.DEAD
                hunter.wait_until.return_value = False

                with self.assertRaisesRegex(Exception, "手动领取"):
                    self._run_hunter(hunter)

                self.assertEqual(hunter.combat_once.call_count, 0 if leftover_treasure else 1)
                hunter.start_hunter_attempt.assert_called_once()
                hunter.exit_anomaly.assert_not_called()
                hunter.click_nearest_map_teleport.assert_not_called()

    def test_wipe_retries_even_when_enabled(self):
        hunter = self._make_hunter(keep_reward_dungeon=True)
        hunter.rotate_and_find_treasure.return_value = False
        hunter.combat_once.side_effect = [TeamSurvivalStatus.WIPED, TeamSurvivalStatus.NO_DEATHS]

        self.assertTrue(hunter.do_run())

        self.assertEqual(hunter.start_hunter_attempt.call_count, 2)
        hunter.click_nearest_map_teleport.assert_called_once()

    def test_unexpected_error_exits_and_propagates_when_enabled(self):
        hunter = object.__new__(AnomalyHunter)
        hunter.config = {hunter.CONF_KEEP_DUNGEON: True}
        error = RuntimeError("unexpected error")
        hunter.do_run = Mock(side_effect=error)
        hunter.exit_anomaly = Mock()

        with self.assertRaises(RuntimeError) as raised:
            self._run_hunter(hunter)

        self.assertIs(raised.exception, error)
        hunter.exit_anomaly.assert_called_once()


class TestAnomalyHunterWorldBossIntegration(unittest.TestCase):
    def _make_list_hunter(self):
        hunter = object.__new__(AnomalyHunter)
        hunter._executor = SimpleNamespace(
            method=SimpleNamespace(width=2560, height=1440),
            device_manager=SimpleNamespace(supported_ratio=16 / 9),
        )
        hunter.pos = PositionMap(hunter)
        return hunter

    def test_setup_config_uses_worldboss_items_and_defaults_to_first_option(self):
        schema = SimpleNamespace(
            default_config={},
            config_type={},
            config_description={},
            add_claim_reward_count_config=Mock(),
        )
        template_names = ("New Boss Material", "Another Boss Material")
        with patch.object(WORLDBOSS_ITEM, "list_names", return_value=template_names):
            AnomalyHunter.setup_config(schema, daily=False)

        options = schema.config_type[AnomalyHunter.CONF_HUNTER_TARGET]["options"]
        self.assertEqual(options, list(template_names))
        self.assertEqual(
            schema.default_config[AnomalyHunter.CONF_HUNTER_TARGET],
            template_names[0],
        )
        self.assertEqual(schema.config_type[AnomalyHunter.CONF_HUNTER_TARGET]["type"], "drop_down")
        schema.add_claim_reward_count_config.assert_called_once_with()

    def test_normalize_target_keeps_valid_name_and_falls_back_on_unknown(self):
        hunter = object.__new__(AnomalyHunter)
        hunter.log_warning = Mock()
        default_target = WORLDBOSS_ITEM.list_names()[0]

        self.assertEqual(hunter.normalize_target(None), default_target)
        self.assertEqual(hunter.normalize_target("Tear of the Sea"), "Tear of the Sea")
        hunter.log_warning.assert_not_called()
        self.assertEqual(hunter.normalize_target("unknown_boss"), default_target)
        hunter.log_warning.assert_called_once()

    def test_load_config_migrates_saved_boss_even_if_save_fails(self):
        hunter = object.__new__(AnomalyHunter)
        hunter.default_config = {}
        hunter.config_type = {}
        hunter.config_description = {}
        hunter.setup_config(hunter)
        target_key = AnomalyHunter.CONF_HUNTER_TARGET

        with tempfile.TemporaryDirectory() as tmpdir:
            config_path = Path(tmpdir) / "AnomalyHunter.json"
            for save_error in (None, PermissionError("read-only config")):
                with self.subTest(save_error=save_error):
                    write_json_file(config_path, {**hunter.default_config, target_key: "海囚"})
                    with (
                        patch("ok.util.config.get_relative_path", return_value=str(config_path)),
                        patch(
                            "ok.util.config.write_json_file",
                            wraps=write_json_file,
                            side_effect=save_error,
                        ) as write_config,
                    ):
                        hunter.load_config()

                    self.assertEqual(hunter.config[target_key], "Tear of the Sea")
                    write_config.assert_called_once()
                    expected_on_disk = "海囚" if save_error else "Tear of the Sea"
                    self.assertEqual(read_json_file(config_path)[target_key], expected_on_disk)

    def test_travel_to_hunter_target_matches_worldboss_template_and_clicks_goto(self):
        hunter = self._make_list_hunter()
        hunter.log_info = Mock()
        hunter.scroll_and_is_end = Mock(side_effect=[True, True])
        matched_box = Box(1175, 695, 50, 50)
        hunter.find_one = Mock(side_effect=[None, matched_box])
        hunter.operate_click = Mock()
        hunter.click_traval_button = Mock()
        hunter.wait_in_team = Mock()

        template = np.zeros((50, 50, 3), dtype=np.uint8)
        mask = np.full((50, 50), 255, dtype=np.uint8)
        with patch("src.tasks.AnomalyHunter.WORLDBOSS_ITEM") as templates:
            templates.get_template.return_value = (template, mask)
            hunter.travel_to_hunter_target("Tear of the Sea")

        templates.get_template.assert_called_once_with("Tear of the Sea", 1440)
        hunter.operate_click.assert_called_once_with(0.857812, 0.5, after_sleep=0.5)
        hunter.click_traval_button.assert_called_once_with()
        hunter.wait_in_team.assert_called_once_with(time_out=300)

    def test_find_hunter_target_raises_when_not_in_list(self):
        hunter = self._make_list_hunter()
        hunter.scroll_and_is_end = Mock(side_effect=[True, True])
        hunter.find_one = Mock(return_value=None)

        template = np.zeros((50, 50, 3), dtype=np.uint8)
        with patch("src.tasks.AnomalyHunter.WORLDBOSS_ITEM") as templates:
            templates.get_template.return_value = (template, None)
            with self.assertRaises(CannotFindException):
                hunter.find_hunter_target("Tear of the Sea")


class TestAnomalyHunterPageSwitch(unittest.TestCase):
    def _make_hunter(self, *, page_open):
        hunter = object.__new__(AnomalyHunter)
        hunter._executor = SimpleNamespace(
            method=SimpleNamespace(width=2560, height=1440),
            device_manager=SimpleNamespace(supported_ratio=16 / 9),
        )
        hunter.pos = PositionMap(hunter)
        hunter.ensure_main = Mock()
        hunter.log_info = Mock()
        hunter.open_f1_domain = Mock()
        hunter.operate_click = Mock()
        hunter.wait_until = Mock(return_value=page_open)
        return hunter

    def test_open_hunter_page_clicks_position_map_tab_and_checks_page(self):
        hunter = self._make_hunter(page_open=True)

        hunter.open_hunter_page()

        tab = hunter.pos.panels.f1.domain.hunter
        hunter.open_f1_domain.assert_called_once_with()
        hunter.operate_click.assert_called_once_with(*tab, after_sleep=1.5)
        hunter.wait_until.assert_called_once_with(
            hunter.is_hunter_page_open,
            time_out=hunter.PAGE_PROBE_TIMEOUT,
            raise_if_not_found=False,
        )

    def test_open_hunter_page_raises_when_tab_did_not_switch(self):
        hunter = self._make_hunter(page_open=False)

        with self.assertRaisesRegex(CannotFindException, "页签"):
            hunter.open_hunter_page()

    def test_is_hunter_page_open_matches_any_template_in_list(self):
        hunter = self._make_hunter(page_open=True)
        hunter.find_one = Mock(return_value=None)
        template = np.zeros((50, 50, 3), dtype=np.uint8)
        mask = np.full((50, 50), 255, dtype=np.uint8)

        with patch("src.tasks.AnomalyHunter.WORLDBOSS_ITEM") as templates:
            templates.list_names.return_value = ("First Material", "Second Material")
            templates.get_template.return_value = (template, mask)

            self.assertFalse(hunter.is_hunter_page_open())
            self.assertEqual(hunter.find_one.call_count, 2)

            hunter.find_one.reset_mock()
            hunter.find_one.side_effect = [None, Box(1, 2, 50, 50)]
            self.assertTrue(hunter.is_hunter_page_open())
            self.assertEqual(hunter.find_one.call_count, 2)

    def test_is_hunter_page_open_raises_when_no_template_is_usable(self):
        hunter = self._make_hunter(page_open=True)
        hunter.find_one = Mock(return_value=None)

        with patch("src.tasks.AnomalyHunter.WORLDBOSS_ITEM") as templates:
            templates.list_names.return_value = ("Broken Material",)
            templates.get_template.return_value = None

            with self.assertRaisesRegex(ValueError, "追猎素材"):
                hunter.is_hunter_page_open()

        hunter.find_one.assert_not_called()

    def test_is_hunter_page_open_skips_unreadable_template_and_keeps_matching(self):
        hunter = self._make_hunter(page_open=True)
        template = np.zeros((50, 50, 3), dtype=np.uint8)
        hunter.find_one = Mock(return_value=None)

        with patch("src.tasks.AnomalyHunter.WORLDBOSS_ITEM") as templates:
            templates.list_names.return_value = ("Broken Material", "Good Material")
            templates.get_template.side_effect = [None, (template, None)]

            self.assertFalse(hunter.is_hunter_page_open())

        self.assertEqual(hunter.find_one.call_count, 1)
