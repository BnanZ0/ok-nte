"""AutoRewindCoinTask 单元测试: 覆盖纯逻辑解析, 权重评分, 蛇形遍历与异常恢复."""

import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np
from ok import TaskDisabledException

from src.config import config as app_config
from src.tasks.AutoRewindCoinTask import (
    ACTION_MODE_BOTH,
    ACTION_MODE_DISCARD_ONLY,
    ACTION_MODE_LOCK_ONLY,
    ACTION_MODE_NONE,
    ACTION_MODE_OPTIONS,
    ARCADE_COIN1_POS,
    ARCADE_COIN10_POS,
    ARCADE_DIFFICULTY_BOX,
    CHAR_EMPTY_CURTAIN_POS,
    CHAR_REWIND_BOX,
    CHAR_REWIND_POS,
    DIFFICULTY_CHECK_BOXES,
    DIFFICULTY_HIGH,
    DIFFICULTY_LOW,
    DIFFICULTY_MID,
    DIFFICULTY_OPTIONS,
    DIFFICULTY_POS,
    LOCK_INNER_BOX,
    PLAY_MODE_OPTIONS,
    PLAY_MODE_RANDOM,
    PULL_MODE_1,
    PULL_MODE_10,
    PULL_MODE_OPTIONS,
    SCAN_ORDER_OPTIONS,
    SCAN_ORDER_ROW,
    SCAN_ORDER_SNAKE,
    SETTLE_CLOSE_POS,
    STRATEGY_CRIT_STRICT,
    STRATEGY_CUSTOM,
    STRATEGY_DEF,
    STRATEGY_DPS_GENERAL,
    STRATEGY_HEURISTIC,
    STRATEGY_HP_HEALER,
    STRATEGY_OPTIONS,
    STRATEGY_SUPPORT_FUNC,
    TRASH_BTN_POS,
    TRASH_INNER_BOX,
    AutoRewindCoinTask,
    DecisionAction,
    DriveBlockInfo,
    SubStat,
    SubStatType,
    build_scan_order,
    compute_button_active_ratio,
    compute_magenta_tab_ratio,
    compute_pink_border_ratio,
    count_nav_icons,
    evaluate_drive_block,
    find_skip_icon_pos,
    parse_coin_number,
    parse_custom_weights,
    parse_drive_type,
    parse_main_attributes,
    parse_pull_cost,
    parse_substat_line,
    parse_substats_from_ocr,
    pick_balance_from_ocr,
    resolve_weights,
    slot_rect_for_layout,
)
from src.tasks.BaseNTETask import BaseNTETask


class _FakeTimer:
    def __init__(self, clock, timeout=None):
        self._clock = clock
        self._timeout = timeout
        self._start = clock.t

    def expired(self):
        return self._timeout is not None and (self._clock.t - self._start) >= self._timeout


class _FakeClock:
    def __init__(self):
        self.t = 0.0

    def now(self):
        return self.t

    def timer(self, timeout=None):
        return _FakeTimer(self, timeout=timeout)

    def advance(self, dt):
        self.t += dt


class _StubConfig(dict):
    def get(self, key, default=None):
        return super().get(key, default)


def _norm_box(name: str, cx: float, cy: float, *, w: float = 0.08, h: float = 0.024, conf=1.0):
    """按 1920x1080 画布构造中心位于 (cx, cy) 的 OCR Box 桩."""
    return SimpleNamespace(
        name=name,
        x=int((cx - w / 2) * 1920),
        y=int((cy - h / 2) * 1080),
        width=int(w * 1920),
        height=int(h * 1080),
        confidence=conf,
    )


class _TestableRewindTask(AutoRewindCoinTask):
    @property
    def width(self):
        return 1920

    @property
    def height(self):
        return 1080

    @property
    def frame(self):
        return self._test_frame


def _make_task(cfg: dict | None = None) -> tuple[_TestableRewindTask, _FakeClock]:
    """构造绕开 ok 框架初始化的轻量任务桩与假时钟."""
    clock = _FakeClock()
    task = object.__new__(_TestableRewindTask)
    task.clock = clock
    task.config = _StubConfig(
        {
            AutoRewindCoinTask.CONF_DIFFICULTY: DIFFICULTY_HIGH,
            AutoRewindCoinTask.CONF_PULL_MODE: PULL_MODE_10,
            AutoRewindCoinTask.CONF_PLAY_MODE: PLAY_MODE_RANDOM,
            AutoRewindCoinTask.CONF_MAX_ROUNDS: 0,
            AutoRewindCoinTask.CONF_MIN_COINS: 0,
            AutoRewindCoinTask.CONF_FALLBACK_SINGLE: False,
            AutoRewindCoinTask.CONF_STRATEGY: STRATEGY_DPS_GENERAL,
            AutoRewindCoinTask.CONF_CUSTOM_WEIGHTS: "",
            AutoRewindCoinTask.CONF_ACTION_MODE: ACTION_MODE_BOTH,
            AutoRewindCoinTask.CONF_LOCK_THRESHOLD: 60,
            AutoRewindCoinTask.CONF_DISCARD_THRESHOLD: 40,
            AutoRewindCoinTask.CONF_SCAN_ORDER: SCAN_ORDER_SNAKE,
            AutoRewindCoinTask.CONF_RETURN_MAIN: False,
        }
    )
    if cfg:
        task.config.update(cfg)
    task.log_info = Mock()
    task.log_warning = Mock()
    task.log_error = Mock()
    task.info_set = Mock()
    task.sleep = Mock(side_effect=lambda dt=0: clock.advance(dt))
    task.next_frame = Mock()
    task.operate_click = Mock(
        side_effect=lambda *a, **kw: clock.advance(kw.get("after_sleep", 0.0) or 0.0)
    )
    task.send_key = Mock()
    task.ensure_main = Mock()
    task.openESCpanel = Mock()
    task.click_ocr_text_box = Mock(return_value=True)
    task.ocr_text_box = Mock(return_value=None)
    task.ocr = Mock(return_value=[])
    task.find_one = Mock(return_value=None)
    task.box_of_screen = Mock(
        side_effect=lambda x1, y1, x2, y2, name="": SimpleNamespace(name=name)
    )
    task._test_frame = np.zeros((1080, 1920, 3), dtype=np.uint8)

    def _wait_until(cond, time_out=3.0, raise_if_not_found=False, settle_time=0.0, **_kw):
        timer = clock.timer(timeout=time_out)
        while True:
            val = cond()
            if val:
                return val
            if timer.expired():
                if raise_if_not_found:
                    raise TimeoutError("wait_until timeout")
                return None
            clock.advance(0.1)

    task.wait_until = Mock(side_effect=_wait_until)
    return task, clock


class TestAutoRewindPureLogic(unittest.TestCase):
    """L1 纯逻辑测试: 解析, 权重计算, 扫描顺序与视觉特征纯函数."""

    def test_parse_coin_number_and_pick_balance_handles_zero_and_noise(self):
        """验证代币余额支持千分位与 0 返回, 并过滤图标误识和低置信度噪点."""
        cases = (
            ("11,338", True, 11338),
            (" 0 ", True, 0),
            ("x600", True, None),
            ("×600投币10次", False, 600),
            ("", False, None),
        )
        for text, strict, expected in cases:
            with self.subTest(text=text, strict=strict):
                self.assertEqual(parse_coin_number(text, strict_digits=strict), expected)

        boxes = [
            _norm_box("0", 0.635, 0.095, conf=0.95),     # 左侧图标区域外噪点应排除
            _norm_box("9999", 0.690, 0.095, conf=0.50),  # 低置信度噪点应排除
            _norm_box("10,138", 0.688, 0.095, conf=1.0),
        ]
        self.assertEqual(pick_balance_from_ocr(boxes, 1920, 1080), 10138)
        zero_boxes = [_norm_box("0", 0.704, 0.096, conf=1.0)]
        self.assertEqual(pick_balance_from_ocr(zero_boxes, 1920, 1080), 0)

    def test_parse_pull_cost_parses_ocr_and_falls_back_by_difficulty(self):
        """验证投币费用解析及 OCR 失败时按难度正确回退默认值."""
        self.assertEqual(
            parse_pull_cost(
                [_norm_box("×600投币10次", 0.69, 0.81)],
                pull_mode=PULL_MODE_10,
                difficulty=DIFFICULTY_HIGH,
            ),
            600,
        )
        self.assertEqual(
            parse_pull_cost([], pull_mode=PULL_MODE_10, difficulty=DIFFICULTY_LOW),
            800,
        )
        self.assertEqual(
            parse_pull_cost([], pull_mode=PULL_MODE_1, difficulty=DIFFICULTY_MID),
            60,
        )

    def test_parse_drive_type_and_main_attributes_resist_roman_ocr_errors(self):
        """验证罗马数字 OCR 误识(IⅢ/ⅡI)可通过主属性交叉校准准确识别型号."""
        self.assertEqual(parse_drive_type("IⅢ型驱动", main_atk=12, main_hp=168), "3型")
        self.assertEqual(parse_drive_type("ⅡI型驱动", main_atk=8, main_hp=112), "2型")
        self.assertEqual(parse_drive_type("模糊", main_atk=16, main_hp=224), "4型")
        self.assertEqual(parse_drive_type("IV型驱动"), "4型")
        # 紫卡主属性 (80%): 2型 6/90, 3型 10/134, 4型 13/179
        self.assertEqual(parse_drive_type("乱码", main_atk=10, main_hp=134), "3型")
        self.assertEqual(parse_drive_type("乱码", main_atk=13, main_hp=179), "4型")

        main_boxes = [
            _norm_box("攻击力", 0.68, 0.44),
            _norm_box("12", 0.82, 0.44),
            _norm_box("生命值", 0.68, 0.48),
            _norm_box("168", 0.82, 0.48),
        ]
        self.assertEqual(parse_main_attributes(main_boxes), (12, 168))

        english_main = [
            _norm_box("ATK", 0.68, 0.44),
            _norm_box("10", 0.82, 0.44),
            _norm_box("HP", 0.68, 0.48),
            _norm_box("134", 0.82, 0.48),
        ]
        self.assertEqual(parse_main_attributes(english_main), (10, 134))

    def test_parse_substat_line_and_ocr_clustering(self):
        """验证 11 种副词条解析, 别名归一化, 尾部 +5..+20 剥离与同行碎片合并."""
        line_cases = (
            ("暴击率提升4.00%", SubStatType.CRIT_RATE, 4.0, True),
            ("伤害增加3.00%", SubStatType.DMG_BONUS, 3.0, True),
            ("暴击伤害提升8.00%+5", SubStatType.CRIT_DMG, 8.0, True),
            ("攻击力提升2.50%", SubStatType.ATK_PCT, 2.5, True),
            ("攻击力增加32+15", SubStatType.ATK_FLAT, 32.0, False),
            ("生命值提升5.00%", SubStatType.HP_PCT, 5.0, True),
            ("生命值增加400", SubStatType.HP_FLAT, 400.0, False),
            ("防御力提升7.00%", SubStatType.DEF_PCT, 7.0, True),
            ("防御力增加24", SubStatType.DEF_FLAT, 24.0, False),
            ("环合强度增加18", SubStatType.RING_STRENGTH, 18.0, False),
            ("倾陷强度增加12+20", SubStatType.RUPTURE_STRENGTH, 12.0, False),
        )
        for text, stype, val, is_pct in line_cases:
            with self.subTest(text=text):
                parsed = parse_substat_line(text)
                self.assertIsNotNone(parsed)
                self.assertEqual(parsed.stat_type, stype)
                self.assertAlmostEqual(parsed.value, val, places=4)
                self.assertEqual(parsed.is_percent, is_pct)

        # 同行碎片合并 + 框外 +5/+10 过滤
        ocr_boxes = [
            _norm_box("暴击伤害提升", 0.70, 0.580),
            _norm_box("8.00%", 0.76, 0.581),
            _norm_box("+5", 0.82, 0.580),  # 框外锁头旁等级应排除
            _norm_box("攻击力增加32", 0.71, 0.625),
            _norm_box("倾陷强度增加24", 0.71, 0.670),
            _norm_box("暴击率提升4.00%", 0.71, 0.713),
        ]
        english_cases = (
            ("ATK +3.00%", SubStatType.ATK_PCT, 3.0, True),
            ("ATK +14", SubStatType.ATK_FLAT, 14.0, False),
            ("DEF +4.20%", SubStatType.DEF_PCT, 4.2, True),
            ("DEF +14", SubStatType.DEF_FLAT, 14.0, False),
            ("HP +3.00%", SubStatType.HP_PCT, 3.0, True),
            ("HP +180", SubStatType.HP_FLAT, 180.0, False),
            ("CRIT Rate +1.80%", SubStatType.CRIT_RATE, 1.8, True),
            ("CRIT DMG +4.80%", SubStatType.CRIT_DMG, 4.8, True),
            ("DMG +1.80%", SubStatType.DMG_BONUS, 1.8, True),
            ("Cycle Intensity +11", SubStatType.RING_STRENGTH, 11.0, False),
            ("Break Intensity +14", SubStatType.RUPTURE_STRENGTH, 14.0, False),
        )
        for text, stype, val, is_pct in english_cases:
            with self.subTest(text=text):
                parsed = parse_substat_line(text)
                self.assertIsNotNone(parsed)
                self.assertEqual(parsed.stat_type, stype)
                self.assertAlmostEqual(parsed.value, val, places=4)
                self.assertEqual(parsed.is_percent, is_pct)

        subs = parse_substats_from_ocr(ocr_boxes, 1920, 1080)
        self.assertEqual(
            [s.stat_type for s in subs],
            [
                SubStatType.CRIT_DMG,
                SubStatType.ATK_FLAT,
                SubStatType.RUPTURE_STRENGTH,
                SubStatType.CRIT_RATE,
            ],
        )

    def test_build_scan_order_supports_snake_row_and_single(self):
        """验证蛇形顺序(上排左到右, 下排右到左), 逐行顺序与单抽索引."""
        self.assertEqual(
            build_scan_order(10, SCAN_ORDER_SNAKE),
            [0, 1, 2, 3, 4, 9, 8, 7, 6, 5],
        )
        self.assertEqual(build_scan_order(10, SCAN_ORDER_ROW), list(range(10)))
        self.assertEqual(build_scan_order(1, SCAN_ORDER_SNAKE), [0])

    def test_evaluate_drive_block_scoring_normalization_and_safety_guards(self):
        """验证同型号归一化评分, 出货上锁/低质弃用/保留区间, 模式开关与缺词条保护."""
        weights, _ = resolve_weights(STRATEGY_DPS_GENERAL, "")

        def make_block(drive_type: str, pairs: list[tuple[SubStatType, float]]) -> DriveBlockInfo:
            return DriveBlockInfo(
                slot_index=0,
                drive_type=drive_type,
                substats=tuple(
                    SubStat(t, v, t.value.endswith("%") or "暴击" in t.value or "伤害" in t.value)
                    for t, v in pairs
                ),
            )

        # 2型双暴(2.0%+4.0%)=63分 与 4型双暴(4.0%+8.0%)=63分 均应上锁
        for dtype, mult in (("2型", 0.5), ("4型", 1.0)):
            with self.subTest(dtype=dtype):
                b = make_block(
                    dtype,
                    [
                        (SubStatType.CRIT_DMG, 8.0 * mult),
                        (SubStatType.HP_PCT, 5.0 * mult),
                        (SubStatType.CRIT_RATE, 4.0 * mult),
                        (SubStatType.DEF_FLAT, 32.0 * mult),
                    ],
                )
                res = evaluate_drive_block(b, weights=weights)
                self.assertEqual(res.score, 63.0)
                self.assertEqual(res.action, DecisionAction.LOCK)

        # 低质块 -> 弃用 (10 < 40)
        trash_block = make_block(
            "3型",
            [
                (SubStatType.DEF_PCT, 5.25),
                (SubStatType.DEF_FLAT, 24.0),
                (SubStatType.HP_PCT, 3.75),
                (SubStatType.ATK_FLAT, 24.0),
            ],
        )
        self.assertEqual(
            evaluate_drive_block(trash_block, weights=weights).action,
            DecisionAction.DISCARD,
        )

        # 动作模式切换: 仅上锁不弃用 / 仅弃用不上锁 / 全不操作
        self.assertEqual(
            evaluate_drive_block(
                trash_block, weights=weights, action_mode=ACTION_MODE_LOCK_ONLY
            ).action,
            DecisionAction.KEEP,
        )
        good_block = make_block(
            "4型",
            [
                (SubStatType.CRIT_RATE, 4.0),
                (SubStatType.DMG_BONUS, 4.0),
                (SubStatType.ATK_FLAT, 32.0),
                (SubStatType.HP_FLAT, 400.0),
            ],
        )
        self.assertEqual(
            evaluate_drive_block(
                good_block, weights=weights, action_mode=ACTION_MODE_DISCARD_ONLY
            ).action,
            DecisionAction.KEEP,
        )
        self.assertEqual(
            evaluate_drive_block(
                good_block, weights=weights, action_mode=ACTION_MODE_NONE
            ).action,
            DecisionAction.KEEP,
        )

        # 铁血保护: 有效副词条 < 3 条时即使 0 分也不弃用
        partial = make_block("4型", [(SubStatType.DEF_FLAT, 32.0), (SubStatType.HP_FLAT, 400.0)])
        self.assertEqual(
            evaluate_drive_block(partial, weights=weights).action,
            DecisionAction.UNCERTAIN,
        )

        # 阈值反转钳制: discard_threshold=80 > lock_threshold=60 时不应冲突或误弃 63 分出货块
        res_clamped = evaluate_drive_block(
            make_block(
                "4型",
                [
                    (SubStatType.CRIT_RATE, 4.0),
                    (SubStatType.CRIT_DMG, 8.0),
                    (SubStatType.HP_FLAT, 400.0),
                    (SubStatType.DEF_FLAT, 32.0),
                ],
            ),
            weights=weights,
            lock_threshold=60,
            discard_threshold=80,
        )
        self.assertEqual(res_clamped.action, DecisionAction.LOCK)

    def test_custom_weights_and_presets_resolve_correctly(self):
        """验证自定义词条权重解析(含中英文分隔符)及全部预设可解析."""
        custom = parse_custom_weights(
            "暴击率:40, 伤害增加:35\uff1b暴击伤害\uff1a25\uff0c侵陷:20"
        )
        self.assertEqual(
            custom,
            {
                SubStatType.CRIT_RATE: 40.0,
                SubStatType.DMG_BONUS: 35.0,
                SubStatType.CRIT_DMG: 25.0,
                SubStatType.RUPTURE_STRENGTH: 20.0,
            },
        )
        w_custom, fb_custom = resolve_weights(STRATEGY_CUSTOM, "暴击率:50")
        self.assertFalse(fb_custom)
        self.assertEqual(w_custom[SubStatType.CRIT_RATE], 50.0)

        w_empty, fb_empty = resolve_weights(STRATEGY_CUSTOM, "无效文本")
        self.assertTrue(fb_empty)
        self.assertEqual(w_empty, resolve_weights(STRATEGY_DPS_GENERAL, "")[0])

        for preset in (
            STRATEGY_DPS_GENERAL,
            STRATEGY_HEURISTIC,
            STRATEGY_CRIT_STRICT,
            STRATEGY_SUPPORT_FUNC,
            STRATEGY_HP_HEALER,
            STRATEGY_DEF,
        ):
            w, fb = resolve_weights(preset, "")
            self.assertFalse(fb)
            self.assertTrue(len(w) >= 4)

    def test_pixel_detectors_distinguish_active_and_inactive_states(self):
        """验证粉色选中框, 难度洋红标签, 按钮亮心与跳过图标检测纯函数."""
        frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
        # 在 slot 0 绘制高饱和洋红边框 BGR=(180, 30, 240) -> H约164
        _, _, x1, y1, x2, y2 = slot_rect_for_layout(0, single=False)
        px1, py1, px2, py2 = int(x1 * 1920), int(y1 * 1080), int(x2 * 1920), int(y2 * 1080)
        frame[py1:py1 + 8, px1:px2] = (180, 30, 240)
        frame[py2 - 8:py2, px1:px2] = (180, 30, 240)
        self.assertGreater(compute_pink_border_ratio(frame, x1, y1, x2, y2), 0.3)

        _, _, nx1, ny1, nx2, ny2 = slot_rect_for_layout(1, single=False)
        self.assertEqual(compute_pink_border_ratio(frame, nx1, ny1, nx2, ny2), 0.0)

        # 绘制难度洋红高亮块
        frame[945:1004, 1171:1516] = (180, 30, 240)
        self.assertGreater(compute_magenta_tab_ratio(frame, (0.61, 0.875, 0.79, 0.93)), 0.9)
        self.assertEqual(compute_magenta_tab_ratio(frame, (0.21, 0.875, 0.39, 0.93)), 0.0)

        # 按钮激活圆心亮像素 vs 未激活暗像素
        lx1, ly1, lx2, ly2 = LOCK_INNER_BOX
        frame[int(ly1 * 1080):int(ly2 * 1080), int(lx1 * 1920):int(lx2 * 1920)] = (200, 200, 200)
        self.assertGreater(compute_button_active_ratio(frame, LOCK_INNER_BOX), 0.9)
        self.assertEqual(compute_button_active_ratio(frame, TRASH_INNER_BOX), 0.0)

        # 黑底动画右上角跳过图标检测
        anim = np.zeros((1080, 1920, 3), dtype=np.uint8)
        anim[48:62, 1825:1840] = (240, 240, 240)
        pos = find_skip_icon_pos(anim)
        self.assertIsNotNone(pos)
        self.assertAlmostEqual(pos[0], 1832 / 1920, delta=0.01)


class TestAutoRewindConfigAndRegistration(unittest.TestCase):
    """契约测试: 配置项, 默认值与 src/config.py 任务注册."""

    def test_config_defaults_and_registration_contract(self):
        """验证任务在 onetime_tasks 注册, 且所有配置键与安全默认值正确."""
        self.assertIn(
            ["src.tasks.AutoRewindCoinTask", "AutoRewindCoinTask"],
            app_config["onetime_tasks"],
        )
        with patch.object(BaseNTETask, "__init__", return_value=None):
            task = AutoRewindCoinTask.__new__(AutoRewindCoinTask)
            task.default_config = {}
            task.config_description = {}
            task.config_type = {}
            AutoRewindCoinTask.__init__(task)

        self.assertEqual(task.name, "自动倒带投币")
        self.assertEqual(task.default_config[task.CONF_DIFFICULTY], DIFFICULTY_HIGH)
        self.assertEqual(task.default_config[task.CONF_PULL_MODE], PULL_MODE_10)
        self.assertEqual(task.default_config[task.CONF_PLAY_MODE], PLAY_MODE_RANDOM)
        self.assertEqual(task.default_config[task.CONF_MAX_ROUNDS], 0)
        self.assertEqual(task.default_config[task.CONF_MIN_COINS], 0)
        self.assertEqual(task.default_config[task.CONF_FALLBACK_SINGLE], False)
        self.assertEqual(task.default_config[task.CONF_STRATEGY], STRATEGY_DPS_GENERAL)
        self.assertEqual(task.default_config[task.CONF_CUSTOM_WEIGHTS], "")
        self.assertEqual(task.default_config[task.CONF_ACTION_MODE], ACTION_MODE_BOTH)
        self.assertEqual(task.default_config[task.CONF_LOCK_THRESHOLD], 60)
        self.assertEqual(task.default_config[task.CONF_DISCARD_THRESHOLD], 40)
        self.assertEqual(task.default_config[task.CONF_SCAN_ORDER], SCAN_ORDER_SNAKE)
        self.assertEqual(task.default_config[task.CONF_RETURN_MAIN], False)

        self.assertEqual(
            tuple(task.config_type[task.CONF_DIFFICULTY]["options"]),
            DIFFICULTY_OPTIONS,
        )
        self.assertEqual(
            tuple(task.config_type[task.CONF_PULL_MODE]["options"]),
            PULL_MODE_OPTIONS,
        )
        self.assertEqual(
            tuple(task.config_type[task.CONF_PLAY_MODE]["options"]),
            PLAY_MODE_OPTIONS,
        )
        self.assertEqual(
            tuple(task.config_type[task.CONF_STRATEGY]["options"]),
            STRATEGY_OPTIONS,
        )
        self.assertEqual(
            tuple(task.config_type[task.CONF_ACTION_MODE]["options"]),
            ACTION_MODE_OPTIONS,
        )
        self.assertEqual(
            tuple(task.config_type[task.CONF_SCAN_ORDER]["options"]),
            SCAN_ORDER_OPTIONS,
        )


class TestAutoRewindFlow(unittest.TestCase):
    """L2 任务流程桩测试: 蛇形遍历, 配置生效回归, 单抽回退与失败恢复."""

    def test_ten_pull_snake_order_locks_discards_and_closes_settlement(self):
        """验证十连严格按蛇形 [0..4, 9..5] 遍历, 按评分精准点击上锁/弃用/不操作."""
        task, _ = _make_task(
            {
                AutoRewindCoinTask.CONF_MAX_ROUNDS: 1,
                AutoRewindCoinTask.CONF_SCAN_ORDER: SCAN_ORDER_SNAKE,
            }
        )
        state = {"balance": 1000, "settled": False}
        visited: list[int] = []
        actions_taken: list[tuple[int, str]] = []

        # 槽位 4, 6 出货(上锁); 槽位 0, 1, 2, 7, 9 低质(弃用); 其余 3, 5, 8 保留(不操作)
        good_subs = (
            SubStat(SubStatType.CRIT_RATE, 4.0, True),
            SubStat(SubStatType.DMG_BONUS, 4.0, True),
            SubStat(SubStatType.ATK_FLAT, 32.0, False),
            SubStat(SubStatType.HP_FLAT, 400.0, False),
        )
        keep_subs = (
            SubStat(SubStatType.CRIT_RATE, 4.0, True),
            SubStat(SubStatType.ATK_FLAT, 32.0, False),
            SubStat(SubStatType.DEF_FLAT, 32.0, False),
            SubStat(SubStatType.HP_FLAT, 400.0, False),
        )
        trash_subs = (
            SubStat(SubStatType.DEF_PCT, 7.0, True),
            SubStat(SubStatType.DEF_FLAT, 32.0, False),
            SubStat(SubStatType.HP_PCT, 5.0, True),
            SubStat(SubStatType.ATK_FLAT, 32.0, False),
        )
        blocks = {
            idx: DriveBlockInfo(
                slot_index=idx,
                drive_type="4型",
                substats=(
                    good_subs
                    if idx in (4, 6)
                    else keep_subs
                    if idx in (3, 5, 8)
                    else trash_subs
                ),
            )
            for idx in range(10)
        }

        task._is_arcade_screen = Mock(side_effect=lambda: not state["settled"])
        task._is_settlement_screen = Mock(side_effect=lambda: state["settled"])
        task._ensure_difficulty_selected = Mock(return_value=True)
        task._ensure_random_mode = Mock()
        task._read_balance = Mock(side_effect=lambda **_kw: state["balance"])
        task._read_pull_cost = Mock(return_value=600)

        def fake_insert(pull_mode, *, balance_before):
            state["balance"] -= 600
            state["settled"] = True
            return True

        task._insert_coin_and_wait_settlement = Mock(side_effect=fake_insert)
        task._select_slot = Mock(side_effect=lambda idx, single=False: visited.append(idx) or True)
        task._read_current_drive_info = Mock(side_effect=lambda idx: blocks[idx])
        task._ensure_button_state = Mock(
            side_effect=lambda kind: actions_taken.append((visited[-1], kind)) or True
        )
        task._close_settlement = Mock(
            side_effect=lambda: state.__setitem__("settled", False) or True
        )

        self.assertTrue(task.do_run())
        self.assertEqual(visited, [0, 1, 2, 3, 4, 9, 8, 7, 6, 5])
        self.assertEqual(
            actions_taken,
            [
                (0, "trash"),
                (1, "trash"),
                (2, "trash"),
                (4, "lock"),
                (9, "trash"),
                (7, "trash"),
                (6, "lock"),
            ],
        )
        self.assertEqual(state["balance"], 400)

    def test_numeric_configs_max_rounds_min_coins_and_thresholds_take_effect(self):
        """回归保护: 最大投币轮次, 保留代币下限与上锁/弃用阈值必须从 self.config 生效."""
        # 1. 最大投币轮次=1 在余额足够多轮时必须于 1 轮后停止
        task1, _ = _make_task(
            {
                AutoRewindCoinTask.CONF_MAX_ROUNDS: 1,
                AutoRewindCoinTask.CONF_LOCK_THRESHOLD: 50,
                AutoRewindCoinTask.CONF_DISCARD_THRESHOLD: 30,
                AutoRewindCoinTask.CONF_PULL_MODE: PULL_MODE_1,
            }
        )
        bal1 = {"v": 3000}
        settled1 = {"v": False}
        btn_calls: list[str] = []
        # 评分 45 在默认 [40, 60) 为 KEEP; 评分 55 在本配置阈值 50 下应 LOCK
        block_55 = DriveBlockInfo(
            0,
            "4型",
            substats=(
                SubStat(SubStatType.CRIT_RATE, 4.0, True),
                SubStat(SubStatType.ATK_PCT, 5.0, True),
                SubStat(SubStatType.HP_FLAT, 400.0, False),
                SubStat(SubStatType.DEF_FLAT, 32.0, False),
            ),
        )
        task1._is_arcade_screen = Mock(side_effect=lambda: not settled1["v"])
        task1._is_settlement_screen = Mock(side_effect=lambda: settled1["v"])
        task1._ensure_difficulty_selected = Mock(return_value=True)
        task1._ensure_random_mode = Mock()
        task1._read_balance = Mock(side_effect=lambda **_kw: bal1["v"])
        task1._read_pull_cost = Mock(return_value=60)

        def _do_single(*_a, **_kw):
            bal1["v"] -= 60
            settled1["v"] = True
            return True

        task1._insert_coin_and_wait_settlement = Mock(side_effect=_do_single)
        task1._select_slot = Mock(return_value=True)
        task1._read_current_drive_info = Mock(return_value=block_55)
        task1._ensure_button_state = Mock(side_effect=lambda k: btn_calls.append(k) or True)
        task1._close_settlement = Mock(side_effect=lambda: settled1.__setitem__("v", False) or True)

        self.assertTrue(task1.do_run())
        self.assertEqual(task1._insert_coin_and_wait_settlement.call_count, 1)
        self.assertEqual(btn_calls, ["lock"])

        # 2. 保留代币下限=500 在余额 520 时必须零消费停止 (520 - 60 < 500)
        task2, _ = _make_task(
            {
                AutoRewindCoinTask.CONF_MIN_COINS: 500,
                AutoRewindCoinTask.CONF_PULL_MODE: PULL_MODE_1,
            }
        )
        task2._is_arcade_screen = Mock(return_value=True)
        task2._is_settlement_screen = Mock(return_value=False)
        task2._ensure_difficulty_selected = Mock(return_value=True)
        task2._ensure_random_mode = Mock()
        task2._read_balance = Mock(return_value=520)
        task2._read_pull_cost = Mock(return_value=60)
        task2._insert_coin_and_wait_settlement = Mock()

        self.assertTrue(task2.do_run())
        task2._insert_coin_and_wait_settlement.assert_not_called()

    def test_zero_balance_and_fallback_single_pull_behavior(self):
        """验证余额为 0 立即干净退出不超时, 以及余额不足 10 连时按配置决定是否改单抽."""
        # 1. 余额=0 通过真实 _read_balance + wait_until
        task_zero, _ = _make_task()
        task_zero._is_arcade_screen = Mock(return_value=True)
        task_zero._is_settlement_screen = Mock(return_value=False)
        task_zero._ensure_difficulty_selected = Mock(return_value=True)
        task_zero._ensure_random_mode = Mock()
        task_zero.ocr = Mock(return_value=[_norm_box("0", 0.704, 0.096, conf=1.0)])
        task_zero._insert_coin_and_wait_settlement = Mock()

        self.assertTrue(task_zero.do_run())
        task_zero.wait_until.assert_called_once()
        task_zero._insert_coin_and_wait_settlement.assert_not_called()

        # 2. 余额 100, 开启改单抽 -> 改走投币1次
        task_fb, _ = _make_task(
            {
                AutoRewindCoinTask.CONF_PULL_MODE: PULL_MODE_10,
                AutoRewindCoinTask.CONF_FALLBACK_SINGLE: True,
                AutoRewindCoinTask.CONF_MAX_ROUNDS: 1,
            }
        )
        bal = {"v": 100}
        settled = {"v": False}
        used_modes: list[str] = []
        task_fb._is_arcade_screen = Mock(side_effect=lambda: not settled["v"])
        task_fb._is_settlement_screen = Mock(side_effect=lambda: settled["v"])
        task_fb._ensure_difficulty_selected = Mock(return_value=True)
        task_fb._ensure_random_mode = Mock()
        task_fb._read_balance = Mock(side_effect=lambda **_kw: bal["v"])
        task_fb._read_pull_cost = Mock(
            side_effect=lambda mode, _diff: 600 if mode == PULL_MODE_10 else 60
        )
        task_fb._insert_coin_and_wait_settlement = Mock(
            side_effect=lambda mode, balance_before: (
                used_modes.append(mode),
                bal.__setitem__("v", bal["v"] - 60),
                settled.__setitem__("v", True),
                True,
            )[-1]
        )
        task_fb._process_settlement_page = Mock(
            return_value={"inspected": 1, "locked": 0, "discarded": 0, "kept": 1, "uncertain": 0}
        )
        task_fb._close_settlement = Mock(
            side_effect=lambda: settled.__setitem__("v", False) or True
        )

        self.assertTrue(task_fb.do_run())
        self.assertEqual(used_modes, [PULL_MODE_1])

    def test_failure_and_recovery_paths_protect_against_misclick_and_hang(self):
        """覆盖失败恢复分支(C7): 背包满弹窗, 动画超时, 边框未选中保护, 按钮防反转与禁用透传."""
        # 1. 背包满弹窗立即中止
        task_full, _ = _make_task()
        task_full._is_settlement_screen = Mock(return_value=False)
        task_full._is_arcade_screen = Mock(return_value=True)
        task_full._has_storage_full_popup = Mock(return_value=True)
        self.assertFalse(
            task_full._insert_coin_and_wait_settlement(PULL_MODE_10, balance_before=600)
        )
        task_full.operate_click.assert_called_once_with(*ARCADE_COIN10_POS, after_sleep=0.25)

        # 2. 动画超时退出不死循环 (假时钟推进至超时)
        task_to, clock = _make_task()
        task_to._is_settlement_screen = Mock(return_value=False)
        task_to._has_storage_full_popup = Mock(return_value=False)
        task_to._is_arcade_screen = Mock(return_value=False)
        self.assertFalse(task_to._insert_coin_and_wait_settlement(PULL_MODE_1, balance_before=600))
        task_to.operate_click.assert_called_once_with(*ARCADE_COIN1_POS, after_sleep=0.25)
        self.assertGreaterEqual(clock.now(), task_to.ANIMATION_TIMEOUT)

        # 3. 槽位未检出粉色边框 -> 安全跳过, 不调弃用或上锁
        task_sel, _ = _make_task()
        task_sel._select_slot = Mock(return_value=False)
        task_sel._read_current_drive_info = Mock()
        task_sel._ensure_button_state = Mock()
        stat = task_sel._process_settlement_page(
            expected_slots=1,
            scan_order=SCAN_ORDER_SNAKE,
            weights={SubStatType.CRIT_RATE: 35.0},
            action_mode=ACTION_MODE_BOTH,
            lock_threshold=60.0,
            discard_threshold=40.0,
        )
        self.assertEqual(stat["uncertain"], 1)
        task_sel._read_current_drive_info.assert_not_called()
        task_sel._ensure_button_state.assert_not_called()

        # 4. 按钮已激活时不重复点击(防止再次点击解除锁定/取消弃用)
        task_btn, _ = _make_task()
        lx1, ly1, lx2, ly2 = LOCK_INNER_BOX
        task_btn._test_frame[int(ly1 * 1080):int(ly2 * 1080), int(lx1 * 1920):int(lx2 * 1920)] = (
            210,
            210,
            210,
        )
        self.assertTrue(task_btn._ensure_button_state("lock"))
        task_btn.operate_click.assert_not_called()

        # 按钮未激活 -> 点击一次并校验生效
        task_btn2, _ = _make_task()
        tx1, ty1, tx2, ty2 = TRASH_INNER_BOX

        def activate_trash():
            task_btn2._test_frame[
                int(ty1 * 1080):int(ty2 * 1080), int(tx1 * 1920):int(tx2 * 1920)
            ] = (210, 210, 210)

        task_btn2.operate_click = Mock(side_effect=lambda *a, **kw: activate_trash())
        self.assertTrue(task_btn2._ensure_button_state("trash"))
        task_btn2.operate_click.assert_called_once_with(*TRASH_BTN_POS, after_sleep=0.45)

        # 5. TaskDisabledException 透传与关闭结算超时
        task_dis, _ = _make_task()
        task_dis._live_frame_available = Mock(return_value=False)
        with patch(
            "src.tasks.NTEOneTimeTask.NTEOneTimeTask.run",
            side_effect=TaskDisabledException("stop"),
        ):
            with self.assertRaises(TaskDisabledException):
                task_dis.run()

        task_close, _ = _make_task()
        task_close._is_settlement_screen = Mock(return_value=True)
        self.assertFalse(task_close._close_settlement())
        self.assertTrue(
            all(call.args == SETTLE_CLOSE_POS for call in task_close.operate_click.call_args_list)
        )

    def test_residual_settlement_resume_detects_single_vs_ten_layout(self):
        """验证从残留「倒带获得」页面启动时能自动区分单抽/十连布局并先收尾."""
        # 单抽残留: 仅中央格带粉色选中框
        task_s, _ = _make_task({AutoRewindCoinTask.CONF_MAX_ROUNDS: 0})
        _, _, sx1, sy1, sx2, sy2 = slot_rect_for_layout(0, single=True)
        px1, py1, px2, py2 = int(sx1 * 1920), int(sy1 * 1080), int(sx2 * 1920), int(sy2 * 1080)
        task_s._test_frame[py1:py1 + 8, px1:px2] = (180, 30, 240)
        task_s._test_frame[py2 - 8:py2, px1:px2] = (180, 30, 240)
        self.assertTrue(task_s._detect_single_layout())

        # 十连残留: 槽位 0 带粉色边框 -> 判为十连
        task_t, _ = _make_task({AutoRewindCoinTask.CONF_MAX_ROUNDS: 0})
        _, _, tx1, ty1, tx2, ty2 = slot_rect_for_layout(0, single=False)
        q1, r1, q2, r2 = int(tx1 * 1920), int(ty1 * 1080), int(tx2 * 1920), int(ty2 * 1080)
        task_t._test_frame[r1:r1 + 8, q1:q2] = (180, 30, 240)
        task_t._test_frame[r2 - 8:r2, q1:q2] = (180, 30, 240)
        self.assertFalse(task_t._detect_single_layout())

        # 启动时处于残留结算页 -> 先处理并关闭后再检余额为 0 退出
        settled = {"v": True}
        processed_slots: list[int] = []
        task_s._is_settlement_screen = Mock(side_effect=lambda: settled["v"])
        task_s._is_arcade_screen = Mock(side_effect=lambda: not settled["v"])
        task_s._ensure_difficulty_selected = Mock(return_value=True)
        task_s._ensure_random_mode = Mock()
        task_s._read_balance = Mock(return_value=0)
        task_s._read_pull_cost = Mock(return_value=600)
        task_s._select_slot = Mock(
            side_effect=lambda idx, single=False: processed_slots.append(idx) or True
        )
        task_s._read_current_drive_info = Mock(
            return_value=DriveBlockInfo(
                0,
                "2型",
                substats=(
                    SubStat(SubStatType.CRIT_RATE, 2.0, True),
                    SubStat(SubStatType.DMG_BONUS, 2.0, True),
                    SubStat(SubStatType.ATK_FLAT, 16.0, False),
                    SubStat(SubStatType.HP_FLAT, 200.0, False),
                ),
            )
        )
        task_s._ensure_button_state = Mock(return_value=True)
        task_s._close_settlement = Mock(
            side_effect=lambda: settled.__setitem__("v", False) or True
        )

        self.assertTrue(task_s.do_run())
        self.assertEqual(processed_slots, [0])
        task_s._ensure_button_state.assert_called_once_with("lock")

    def test_user_notifications_for_insufficient_coins_and_completion(self):
        """验证代币不足0轮退出与完成投币后都会发送 notify=True 提示并更新状态."""
        # 1. 余额 258 不足 10 连 (需 600) 且未开启改单抽 -> 触发 log_warning(notify=True)
        task_low, _ = _make_task(
            {
                AutoRewindCoinTask.CONF_PULL_MODE: PULL_MODE_10,
                AutoRewindCoinTask.CONF_FALLBACK_SINGLE: False,
            }
        )
        task_low._is_arcade_screen = Mock(return_value=True)
        task_low._is_settlement_screen = Mock(return_value=False)
        task_low._ensure_difficulty_selected = Mock(return_value=True)
        task_low._ensure_random_mode = Mock()
        task_low._read_balance = Mock(return_value=258)
        task_low._read_pull_cost = Mock(
            side_effect=lambda mode, _diff: 600 if mode == PULL_MODE_10 else 60
        )

        self.assertTrue(task_low.do_run())
        warn_notifies = [
            call for call in task_low.log_warning.call_args_list if call.kwargs.get("notify")
        ]
        self.assertEqual(len(warn_notifies), 1)
        self.assertIn("258", warn_notifies[0].args[0])
        self.assertTrue(
            any(call.args[0] == "状态" for call in task_low.info_set.call_args_list)
        )

        # 2. 正常完成 1 轮后因达到轮次上限结束 -> 触发 log_info(notify=True) 结束提示
        task_done, _ = _make_task(
            {
                AutoRewindCoinTask.CONF_PULL_MODE: PULL_MODE_1,
                AutoRewindCoinTask.CONF_MAX_ROUNDS: 1,
            }
        )
        settled = {"v": False}
        bal = {"v": 258}
        task_done._is_arcade_screen = Mock(side_effect=lambda: not settled["v"])
        task_done._is_settlement_screen = Mock(side_effect=lambda: settled["v"])
        task_done._ensure_difficulty_selected = Mock(return_value=True)
        task_done._ensure_random_mode = Mock()
        task_done._read_balance = Mock(side_effect=lambda **_kw: bal["v"])
        task_done._read_pull_cost = Mock(return_value=60)

        def _pull_once(*_a, **_kw):
            bal["v"] -= 60
            settled["v"] = True
            return True

        task_done._insert_coin_and_wait_settlement = Mock(side_effect=_pull_once)
        task_done._process_settlement_page = Mock(
            return_value={"inspected": 1, "locked": 1, "discarded": 0, "kept": 0, "uncertain": 0}
        )
        task_done._close_settlement = Mock(
            side_effect=lambda: settled.__setitem__("v", False) or True
        )

        self.assertTrue(task_done.do_run())
        info_notifies = [
            call for call in task_done.log_info.call_args_list if call.kwargs.get("notify")
        ]
        self.assertEqual(len(info_notifies), 1)
        self.assertTrue(
            any(call.args[0] == "状态" for call in task_done.info_set.call_args_list)
        )

    def test_ensure_difficulty_selected_prefers_fixed_position_then_ocr_fallback(self):
        """验证难度切换先点固定坐标并用洋红校验, 固定坐标全部失败后才用文字 OCR 兜底."""
        task_ok, _ = _make_task()
        task_ok._selected_difficulty = Mock(return_value=DIFFICULTY_HIGH)
        self.assertTrue(task_ok._ensure_difficulty_selected(DIFFICULTY_HIGH))
        task_ok.operate_click.assert_not_called()
        task_ok.ocr_text_box.assert_not_called()

        task_pos, _ = _make_task()
        task_pos._selected_difficulty = Mock(side_effect=[None, DIFFICULTY_MID])
        self.assertTrue(task_pos._ensure_difficulty_selected(DIFFICULTY_MID))
        task_pos.operate_click.assert_called_once_with(
            *DIFFICULTY_POS[DIFFICULTY_MID], after_sleep=0.8
        )
        task_pos.ocr_text_box.assert_not_called()

        task_fb, _ = _make_task()
        task_fb._selected_difficulty = Mock(side_effect=[None, None, None, None, DIFFICULTY_LOW])
        tab_box = SimpleNamespace(name="初级难度")
        task_fb.ocr_text_box = Mock(return_value=tab_box)
        self.assertTrue(task_fb._ensure_difficulty_selected(DIFFICULTY_LOW))
        self.assertEqual(task_fb.operate_click.call_count, 4)
        task_fb.operate_click.assert_called_with(tab_box, after_sleep=0.8)
        task_fb.ocr_text_box.assert_called_once_with(DIFFICULTY_LOW, ARCADE_DIFFICULTY_BOX)

        task_none, _ = _make_task()
        task_none._selected_difficulty = Mock(return_value=None)
        self.assertFalse(task_none._ensure_difficulty_selected(DIFFICULTY_LOW))
        self.assertEqual(task_none.operate_click.call_count, 3)
        task_none.ocr_text_box.assert_called_once()

    def test_enter_rewind_prefers_fixed_positions_then_ocr_fallback(self):
        """验证从角色页进倒带先走固定坐标, 仅在未进入街机时才用文字 OCR 兜底."""
        task_ok, _ = _make_task()
        task_ok._wait_arcade_screen = Mock(return_value=True)
        self.assertTrue(task_ok._enter_rewind_from_character_screen())
        self.assertEqual(
            [call.args for call in task_ok.operate_click.call_args_list],
            [CHAR_EMPTY_CURTAIN_POS, CHAR_REWIND_POS],
        )
        task_ok.ocr_text_box.assert_not_called()

        task_fb, _ = _make_task()
        task_fb._wait_arcade_screen = Mock(side_effect=[False, True])
        rewind_box = SimpleNamespace(name="倒带")
        task_fb.ocr_text_box = Mock(return_value=rewind_box)
        self.assertTrue(task_fb._enter_rewind_from_character_screen())
        task_fb.operate_click.assert_called_with(rewind_box, after_sleep=1.5)
        task_fb.ocr_text_box.assert_called_once_with("倒带", CHAR_REWIND_BOX)

        task_none, _ = _make_task()
        task_none._wait_arcade_screen = Mock(return_value=False)
        self.assertFalse(task_none._enter_rewind_from_character_screen())

    def test_wait_arcade_screen_reports_timeout_without_raising(self):
        """验证等待街机界面超时返回 False 而不是抛异常."""
        task, _ = _make_task()
        task._is_arcade_screen = Mock(return_value=False)
        self.assertFalse(task._wait_arcade_screen())

    def test_storage_full_popup_prefers_confirm_template_then_text_fallback(self):
        """验证背包满判定优先用弹窗区确认按钮模板, 未命中时回退中文提示."""
        task_tpl, _ = _make_task()
        task_tpl.find_one = Mock(return_value=SimpleNamespace(name="confirm"))
        self.assertTrue(task_tpl._has_storage_full_popup())
        task_tpl.ocr.assert_not_called()

        task_text, _ = _make_task()
        task_text.ocr = Mock(return_value=[_norm_box("背包已满", 0.50, 0.45)])
        self.assertTrue(task_text._has_storage_full_popup())

        task_none, _ = _make_task()
        self.assertFalse(task_none._has_storage_full_popup())

    def test_is_settlement_screen_prefers_pink_selection_before_text_ocr(self):
        """验证结算页判定优先用默认选中格粉色边框, 其它格需画面偏暗, 否则回退中文文案."""

        def paint_pink(task, slot_index, *, single=False):
            _, _, x1, y1, x2, y2 = slot_rect_for_layout(slot_index, single=single)
            px1, py1 = int(x1 * 1920), int(y1 * 1080)
            px2, py2 = int(x2 * 1920), int(y2 * 1080)
            task._test_frame[py1:py1 + 8, px1:px2] = (180, 30, 240)
            task._test_frame[py2 - 8:py2, px1:px2] = (180, 30, 240)

        task_ten, _ = _make_task()
        paint_pink(task_ten, 0)
        self.assertTrue(task_ten._is_settlement_screen())
        task_ten.ocr.assert_not_called()

        task_single, _ = _make_task()
        paint_pink(task_single, 0, single=True)
        self.assertTrue(task_single._is_settlement_screen())
        task_single.ocr.assert_not_called()

        task_arcade, _ = _make_task()
        self.assertFalse(task_arcade._is_settlement_screen())
        task_arcade.ocr.assert_called()

        task_other, _ = _make_task()
        paint_pink(task_other, 5)
        self.assertTrue(task_other._is_settlement_screen())
        task_other.ocr.assert_not_called()

        task_bright, _ = _make_task()
        task_bright._test_frame = np.full((1080, 1920, 3), 120, dtype=np.uint8)
        paint_pink(task_bright, 5)
        self.assertFalse(task_bright._is_settlement_screen())
        task_bright.ocr.assert_called()

    def test_is_character_screen_prefers_nav_icons_before_text_ocr(self):
        """验证角色页判定优先用左侧导航方形图标数量, 未命中才回退中文标签."""
        task_icons, _ = _make_task()
        frame = task_icons._test_frame
        for i in range(6):
            y = 220 + i * 76
            frame[y:y + 40, 40:80] = 10
            frame[y:y + 2, 40:80] = 200
            frame[y + 38:y + 40, 40:80] = 200
            frame[y:y + 40, 40:42] = 200
            frame[y:y + 40, 78:80] = 200
        self.assertGreaterEqual(count_nav_icons(frame), 5)
        self.assertTrue(task_icons._is_character_screen())
        task_icons.ocr.assert_not_called()

        task_text, _ = _make_task()
        task_text.ocr = Mock(
            return_value=[_norm_box("空幕", 0.05, 0.30), _norm_box("觉醒", 0.05, 0.40)]
        )
        self.assertTrue(task_text._is_character_screen())

        task_none, _ = _make_task()
        self.assertFalse(task_none._is_character_screen())

    def test_is_arcade_screen_prefers_magenta_selection_before_text_ocr(self):
        """验证街机页判定优先用难度标签洋红选中态, 未命中才回退中文难度名."""
        task_sel, _ = _make_task()
        x1, y1, x2, y2 = DIFFICULTY_CHECK_BOXES[DIFFICULTY_HIGH]
        px1, py1 = int(x1 * 1920), int(y1 * 1080)
        px2, py2 = int(x2 * 1920), int(y2 * 1080)
        task_sel._test_frame[py1:py2, px1:px2] = (180, 30, 240)
        self.assertTrue(task_sel._is_arcade_screen())
        task_sel.ocr.assert_not_called()

        task_text, _ = _make_task()
        task_text.ocr = Mock(return_value=[_norm_box("高级难度", 0.70, 0.90)])
        self.assertTrue(task_text._is_arcade_screen())

        task_none, _ = _make_task()
        self.assertFalse(task_none._is_arcade_screen())


if __name__ == "__main__":
    unittest.main()
