"""AutoShopExchangeTask 单元测试: 覆盖纯逻辑解析, 卡片排序, 兑换流程与异常恢复."""

import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np
from ok import TaskDisabledException

from src.config import config as app_config
from src.tasks.AutoShopExchangeTask import (
    GAMEPLAY_SHOPS,
    PHONE_MENU_SHOP_POS,
    SHOP_BUY_MAX_POS,
    SHOP_BUY_POS,
    SHOP_CANCEL_POS,
    SHOP_CURRENT,
    SHOP_MINUS_POS,
    SHOP_NAV_GAMEPLAY_POS,
    SHOP_PLUS_POS,
    SHOP_TOP_TAB_POS,
    SKIP_ITEM_OPTIONS,
    TARGET_SHOP_OPTIONS,
    AutoShopExchangeTask,
    DialogInfo,
    ShopCard,
    compute_max_affordable_qty,
    count_nav_bars,
    detect_price_bars,
    extract_grid_cards,
    frames_similar,
    merge_skip_rules,
    parse_shop_number,
    parse_skip_keywords,
    parse_stock_ratio,
    pick_top_right_balance,
    should_skip_item,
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


def _norm_box(name: str, cx: float, cy: float, *, w: float = 0.06, h: float = 0.025, conf=1.0):
    """按 1920x1080 画布构造中心位于 (cx, cy) 的 OCR Box 桩."""
    return SimpleNamespace(
        name=name,
        x=int((cx - w / 2) * 1920),
        y=int((cy - h / 2) * 1080),
        width=int(w * 1920),
        height=int(h * 1080),
        confidence=conf,
    )


class _TestableShopTask(AutoShopExchangeTask):
    @property
    def width(self):
        return 1920

    @property
    def height(self):
        return 1080

    @property
    def frame(self):
        return self._test_frame


def _make_task(cfg: dict | None = None) -> tuple[_TestableShopTask, _FakeClock]:
    """构造绕开 ok 框架初始化的轻量任务桩与假时钟."""
    clock = _FakeClock()
    task = object.__new__(_TestableShopTask)
    task.clock = clock
    task.config = _StubConfig(
        {
            AutoShopExchangeTask.CONF_TARGET_SHOP: SHOP_CURRENT,
            AutoShopExchangeTask.CONF_START_FROM_TOP: True,
            AutoShopExchangeTask.CONF_MAX_SCROLLS: 30,
            AutoShopExchangeTask.CONF_SKIP_ITEMS: [],
            AutoShopExchangeTask.CONF_SKIP_KEYWORDS: "",
            AutoShopExchangeTask.CONF_RETURN_MAIN: False,
        }
    )
    if cfg:
        task.config.update(cfg)
    task.log_info = Mock()
    task.log_warning = Mock()
    task.log_error = Mock()
    task.sleep = Mock(side_effect=lambda dt=0: clock.advance(dt))
    task.next_frame = Mock()
    task.operate_click = Mock()
    task.send_key = Mock()
    task.scroll_relative = Mock()
    task.find_one = Mock(return_value=None)
    task.wait_click_confirm = Mock(return_value=False)
    task.is_in_team = Mock(return_value=False)
    task.ensure_main = Mock()
    task.ocr = Mock(return_value=[])
    task.click_ocr_text_box = Mock(return_value=True)
    task.box_of_screen = Mock(
        side_effect=lambda x1, y1, x2, y2, name="": SimpleNamespace(
            name=name,
            crop_frame=Mock(return_value=np.zeros((10, 10, 3), dtype=np.uint8)),
        )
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


class TestAutoShopPureLogic(unittest.TestCase):
    """L1 纯逻辑测试: 解析, 排序, 余额过滤与数量计算."""

    def test_parse_shop_number_handles_valid_and_invalid_inputs(self):
        """验证数字解析能处理千分位和空格, 并能在严格模式拒绝混字母噪点."""
        cases = (
            ("4,700", False, 4700),
            (" 0 ", True, 0),
            ("1,234", True, 1234),
            ("F1", True, None),
            ("甲硬币x5000", True, None),
            ("甲硬币x5000", False, 5000),
            ("", False, None),
            ("abc", False, None),
        )
        for text, strict, expected in cases:
            with self.subTest(text=text, strict=strict):
                self.assertEqual(parse_shop_number(text, strict_digits=strict), expected)

    def test_parse_stock_ratio_accepts_valid_and_rejects_impossible(self):
        """验证库存解析支持多语言标签并拒绝 left > total 等无效值."""
        cases = (
            ("库存: 40/40", True, (40, 40)),
            ("庫存：0/30", True, (0, 30)),
            ("限购 3/15", True, (3, 15)),
            ("15/15", True, None),
            ("15/15", False, (15, 15)),
            ("41/40", True, None),
            ("无标签", False, None),
        )
        for text, req, expected in cases:
            with self.subTest(text=text, req=req):
                self.assertEqual(parse_stock_ratio(text, require_label=req), expected)

    def test_pick_top_right_balance_picks_rightmost_confident_number(self):
        """验证多货币顶栏取最靠右数字, 且过滤低置信度与混字母噪点."""
        boxes = [
            _norm_box("120", 0.65, 0.05, conf=0.99),
            _norm_box("4,700", 0.89, 0.05, conf=0.98),
            _norm_box("9999", 0.91, 0.05, conf=0.55),  # 低置信度噪点应忽略
            _norm_box("F4", 0.92, 0.05, conf=0.99),  # 混字母按钮应忽略
            _norm_box("888", 0.90, 0.50, conf=0.99),  # 非余额区应忽略
        ]
        self.assertEqual(pick_top_right_balance(boxes, 1920, 1080), 4700)

        zero_boxes = [_norm_box("0", 0.89, 0.05, conf=0.99)]
        self.assertEqual(pick_top_right_balance(zero_boxes, 1920, 1080), 0)

    def test_extract_grid_cards_orders_top_to_bottom_left_to_right_and_filters_sold_out(self):
        """验证网格卡片严格按行从左到右排列, 跳过售罄项并正确关联带数字商品名."""
        boxes = [
            # 第2行右侧先出现 (故意打乱输入顺序)
            _norm_box("库存:50/50", 0.41, 0.76),
            _norm_box("甲硬币x5000", 0.41, 0.79),
            _norm_box("15", 0.42, 0.84),
            # 第1行右侧
            _norm_box("库存:15/15", 0.57, 0.44),
            _norm_box("茫昧絮语", 0.57, 0.47),
            _norm_box("9", 0.58, 0.52),
            # 第1行左侧
            _norm_box("库存:40/40", 0.25, 0.43),
            _norm_box("无彩染剂", 0.25, 0.46),
            _norm_box("8", 0.26, 0.51),
            # 第2行左侧已售罄 (库存 0/1 + 售罄标记)
            _norm_box("售罄", 0.25, 0.70),
            _norm_box("库存:0/1", 0.25, 0.76),
            _norm_box("C001", 0.25, 0.79),
            # 另一张仅有库存0的卡片
            _norm_box("库存:0/20", 0.73, 0.76),
            # 区域外噪音应忽略
            _norm_box("库存:9/9", 0.08, 0.50),
        ]
        cards = extract_grid_cards(boxes, 1920, 1080)
        self.assertEqual([(c.name, c.stock_left, c.price) for c in cards], [
            ("无彩染剂", 40, 8),
            ("茫昧絮语", 15, 9),
            ("甲硬币x5000", 50, 15),
        ])

    def test_compute_max_affordable_qty_and_skip_helpers(self):
        """验证最大可购数量边界, 关键字过滤与画面静止判定."""
        self.assertEqual(compute_max_affordable_qty(4700, 8, 40), 40)
        self.assertEqual(compute_max_affordable_qty(100, 15, 30), 6)
        self.assertEqual(compute_max_affordable_qty(10, 15, 30), 0)
        self.assertIsNone(compute_max_affordable_qty(100, 0, 30))

        kws = parse_skip_keywords("染剂, 攻略，染剂;  ")
        self.assertEqual(kws, ("染剂", "攻略"))
        self.assertTrue(should_skip_item("无彩染剂", kws))
        self.assertFalse(should_skip_item("失落絮语", kws))

        img_a = np.zeros((20, 20, 3), dtype=np.uint8)
        img_b = np.full((20, 20, 3), 2, dtype=np.uint8)
        img_c = np.full((20, 20, 3), 50, dtype=np.uint8)
        self.assertTrue(frames_similar(img_a, img_b))
        self.assertFalse(frames_similar(img_a, img_c))

    def test_extract_grid_cards_supports_unlimited_and_filters_partial_sold_out_ocr(self):
        """验证可识别无限库存卡片, 且售罄/单字罄/0库存/无斜杠库存误识均不会误判."""
        boxes = [
            # 第1行第1列: 不限购无限库存商品 (无 库存:N/M 行)
            _norm_box("甲硬币x100", 0.254, 0.445),
            _norm_box("100", 0.267, 0.490),
            # 滚页后顶边半截露头卡片 (上方 售罄/库存 已被顶边裁切, 严禁误判为无限库存)
            _norm_box("无彩柴剂", 0.889, 0.235),
            _norm_box("8", 0.902, 0.280),
            # 图标区域上方噪点数字应忽略
            _norm_box("8", 0.414, 0.290),
            # 第1行第2列: 售罄 + OCR 斜杠误识为 `库存:016`
            _norm_box("售罄", 0.414, 0.349),
            _norm_box("库存:016", 0.413, 0.415),
            _norm_box("捏造骰子", 0.414, 0.444),
            _norm_box("700", 0.425, 0.489),
            # 第1行第3列: `售罄` 漏识但保留 `库存:0/1`
            _norm_box("库存:0/1", 0.572, 0.416),
            _norm_box("呗果主义", 0.572, 0.444),
            _norm_box("12000", 0.585, 0.488),
            # 第1行第4列: 正常有限库存
            _norm_box("库存:5/15", 0.731, 0.415),
            _norm_box("茫昧絮语", 0.731, 0.445),
            _norm_box("9", 0.744, 0.489),
            # 第2行第1列: 实机截断的单字 `罄` + `库存:010`
            _norm_box("罄", 0.255, 0.678),
            _norm_box("库存:010", 0.255, 0.744),
            _norm_box("方斯x2500", 0.255, 0.774),
            _norm_box("20", 0.267, 0.819),
            # 第2行第2列: 仅有价格数字无商品名
            _norm_box("99", 0.425, 0.819),
            # 第2行第3列: 第二行无限库存商品
            _norm_box("甲硬币x2000", 0.572, 0.775),
            _norm_box("20", 0.585, 0.820),
        ]
        cards = extract_grid_cards(boxes, 1920, 1080)
        self.assertEqual(
            [(c.name, c.stock_left, c.price, c.is_unlimited) for c in cards],
            [
                ("甲硬币x100", None, 100, True),
                ("茫昧絮语", 5, 9, False),
                ("甲硬币x2000", None, 20, True),
            ],
        )

    def test_should_skip_item_matches_english_aliases(self):
        """验证中文跳过选项能匹配游戏内英文商品名."""
        self.assertTrue(should_skip_item("Beetle Coin ×100", ("甲硬币",)))
        self.assertTrue(should_skip_item("Chaotic Dye", ("染剂",)))
        self.assertTrue(should_skip_item("Colorless Dy", ("染剂",)))
        self.assertTrue(should_skip_item("Senior Hunter Guide", ("猎人攻略",)))
        self.assertTrue(should_skip_item("Manhole Crook", ("井屑达人",)))
        self.assertTrue(should_skip_item("Manhole Boss", ("超屑井主",)))
        self.assertTrue(should_skip_item("甲硬幣x100", ("甲硬币",)))
        self.assertTrue(should_skip_item("混沌染劑", ("染剂",)))
        self.assertTrue(should_skip_item("資深獵人攻略", ("猎人攻略",)))
        self.assertTrue(should_skip_item("井屑達人", ("井屑达人",)))
        self.assertFalse(should_skip_item("Bagelism", ("甲硬币", "染剂")))
        self.assertFalse(should_skip_item("唄果主義", ("甲硬币", "染剂")))

    def test_merge_skip_rules_deduplicates_and_merges_selection_with_keywords(self):
        """验证多选不兑换商品与自定义关键字去重合并并兼容多类型输入."""
        self.assertEqual(
            merge_skip_rules(["甲硬币", "方斯", ""], "染剂, 甲硬币，攻略"),
            ("甲硬币", "方斯", "染剂", "攻略"),
        )
        self.assertEqual(merge_skip_rules(None, None), ())
        self.assertEqual(merge_skip_rules("甲硬币,染剂", "染剂"), ("甲硬币", "染剂"))


class TestAutoShopConfigAndRegistration(unittest.TestCase):
    """契约测试: 配置项, 默认值与 src/config.py 任务注册."""

    def test_config_defaults_and_registration_contract(self):
        """验证任务在 onetime_tasks 注册, 且所有用户配置键与安全默认值正确."""
        self.assertIn(
            ["src.tasks.AutoShopExchangeTask", "AutoShopExchangeTask"],
            app_config["onetime_tasks"],
        )
        with patch.object(BaseNTETask, "__init__", return_value=None):
            task = AutoShopExchangeTask.__new__(AutoShopExchangeTask)
            task.default_config = {}
            task.config_description = {}
            task.config_type = {}
            AutoShopExchangeTask.__init__(task)

        self.assertEqual(task.name, "自动商店兑换")
        self.assertEqual(task.default_config[task.CONF_TARGET_SHOP], SHOP_CURRENT)
        self.assertEqual(task.default_config[task.CONF_START_FROM_TOP], True)
        self.assertEqual(task.default_config[task.CONF_MAX_SCROLLS], 30)
        self.assertEqual(task.default_config[task.CONF_SKIP_ITEMS], [])
        self.assertEqual(task.default_config[task.CONF_SKIP_KEYWORDS], "")
        self.assertEqual(task.default_config[task.CONF_RETURN_MAIN], False)
        self.assertEqual(
            task.config_type[task.CONF_SKIP_ITEMS]["type"],
            "multi_selection",
        )
        self.assertEqual(
            tuple(task.config_type[task.CONF_SKIP_ITEMS]["options"]),
            SKIP_ITEM_OPTIONS,
        )
        self.assertEqual(
            tuple(task.config_type[task.CONF_TARGET_SHOP]["options"]),
            TARGET_SHOP_OPTIONS,
        )
        for shop in GAMEPLAY_SHOPS:
            self.assertIn(shop, TARGET_SHOP_OPTIONS)


class TestAutoShopFlow(unittest.TestCase):
    """L2 任务流程桩测试: 真实控制流下验证多页购买, 跳过高价与异常恢复."""

    def test_reads_zero_balance_without_timeout_and_stops_cleanly(self):
        """回归保护: 余额为 0 时 wait_until 不得因 falsy 判超时误报异常."""
        task, _ = _make_task()
        task._is_shop_screen = Mock(return_value=True)
        task._has_reward_popup = Mock(return_value=False)
        task._is_buy_dialog_open = Mock(return_value=False)
        task.ocr = Mock(return_value=[_norm_box("0", 0.89, 0.05)])

        ok = task.do_run()

        self.assertTrue(ok)
        task.log_error.assert_not_called()
        task.wait_until.assert_called_once()
        task.operate_click.assert_not_called()

    def test_multi_page_exchange_buys_left_to_right_scrolls_and_skips_expensive(self):
        """验证优先买完当前页商品并自动滚动下一页, 跳过买不起项继续买便宜项."""
        task, _ = _make_task()
        state = {"balance": 100, "page": 0, "top_resets": 0}
        # 第0页: A(单价8, 库存5 -> 花40剩60), B(单价200 买不起), C(单价15, 库存2 -> 花30剩30)
        # 第1页: D(单价10, 库存3 -> 花30剩0)
        pages = [
            [
                ShopCard(5, 5, 0.25, 0.43, "物品A", 8, 0.25, 0.43),
                ShopCard(1, 1, 0.41, 0.43, "高价B", 200, 0.41, 0.43),
                ShopCard(2, 2, 0.57, 0.43, "物品C", 15, 0.57, 0.43),
            ],
            [
                ShopCard(3, 3, 0.25, 0.43, "物品D", 10, 0.25, 0.43),
            ],
        ]
        stock_left = {"物品A": 5, "高价B": 1, "物品C": 2, "物品D": 3}
        prices = {"物品A": 8, "高价B": 200, "物品C": 15, "物品D": 10}
        bought_log: list[tuple[str, int]] = []
        active_item = {"name": None}

        task._is_shop_screen = Mock(return_value=True)
        task._has_reward_popup = Mock(return_value=False)
        task._is_buy_dialog_open = Mock(return_value=False)
        task._read_balance = Mock(side_effect=lambda **_kw: state["balance"])
        task._scroll_to_top = Mock(side_effect=lambda: state.__setitem__("top_resets", 1))

        def scan():
            return [
                ShopCard(
                    stock_left[c.name], c.stock_total,
                    c.center_x, c.center_y, c.name, prices[c.name], c.click_x, c.click_y,
                )
                for c in pages[state["page"]]
                if stock_left[c.name] > 0
            ]

        def scroll_down():
            if state["page"] == 0:
                state["page"] = 1
                return True
            return False

        def buy_card(card, *, balance, skip_keywords, skipped_prices, fail_counts):
            active_item["name"] = card.name
            qty = min(card.stock_left, balance // prices[card.name])
            cost = qty * prices[card.name]
            state["balance"] -= cost
            stock_left[card.name] -= qty
            bought_log.append((card.name, qty))
            return f"{card.name}x{qty}"

        task._scan_visible_cards = Mock(side_effect=scan)
        task._scroll_grid_down = Mock(side_effect=scroll_down)
        task._buy_card = Mock(side_effect=buy_card)

        ok = task.do_run()

        self.assertTrue(ok)
        self.assertEqual(state["top_resets"], 1)
        self.assertEqual(bought_log, [("物品A", 5), ("物品C", 2), ("物品D", 3)])
        self.assertEqual(state["balance"], 0)

    def test_dialog_buy_flow_clamps_unclamped_buy_max_and_never_overspends(self):
        """验证游戏点击 ^^ 未按余额自动钳制时, 任务主动减量并在仍超余额时安全取消."""
        task, _ = _make_task()
        card = ShopCard(30, 30, 0.25, 0.43, "染料", 15, 0.25, 0.43)

        # 场景1: 余额 45, 单价 15 -> 目标 3; 点击 ^^ 后误给 qty=5/cost=75; 点两次 - 后变 3/45
        clicks = []
        task.operate_click = Mock(side_effect=lambda *a, **kw: clicks.append(a))
        task.find_one = Mock(return_value=None)
        task._wait_buy_dialog = Mock(return_value=True)
        task._has_reward_popup = Mock(return_value=False)
        task._is_buy_dialog_open = Mock(return_value=True)
        task._wait_reward_popup = Mock(return_value=True)
        task._close_reward_popup = Mock()
        task._click_buy_button = Mock()

        dialog_seq = iter([
            DialogInfo("染料", 30, 30, 1, 15, 45),   # 刚打开弹窗
            DialogInfo("染料", 30, 30, 5, 75, 45),   # 点 ^^ 后超余额 (diff=2)
            DialogInfo("染料", 30, 30, 3, 45, 45),   # 点 2 次 - 校验通过
            DialogInfo("染料", 30, 30, 3, 45, 45),   # 购买前最终校验
        ])
        task._read_dialog_info = Mock(side_effect=lambda: next(dialog_seq))

        res = task._buy_card(
            card,
            balance=45,
            skip_keywords=(),
            skipped_prices={},
            fail_counts={},
        )
        self.assertEqual(res, "染料x3")
        self.assertIn(SHOP_BUY_MAX_POS, clicks)
        self.assertEqual(clicks.count(SHOP_MINUS_POS), 2)
        task._click_buy_button.assert_called_once()

        # 场景2: 点 ^^ 后即便点减号仍超余额 (cost=60 > 45) -> 必须取消, 绝不点击购买
        task._click_buy_button.reset_mock()
        task._close_buy_dialog = Mock()
        bad_seq = iter([
            DialogInfo("染料", 30, 30, 1, 15, 45),
            DialogInfo("染料", 30, 30, 5, 75, 45),
            DialogInfo("染料", 30, 30, 4, 60, 45),
        ])
        task._read_dialog_info = Mock(side_effect=lambda: next(bad_seq))
        res_bad = task._buy_card(
            card,
            balance=45,
            skip_keywords=(),
            skipped_prices={},
            fail_counts={},
        )
        self.assertIsNone(res_bad)
        task._click_buy_button.assert_not_called()
        task._close_buy_dialog.assert_called_once()

    def test_dialog_reopens_and_uses_plus_when_minus_exceeds_limit(self):
        """验证 ^^ 给出数量过多且 target_qty 较小时, 关弹窗重开并点 + 调节."""
        task, _ = _make_task()
        card = ShopCard(30, 30, 0.25, 0.43, "染料", 15, 0.25, 0.43)
        clicks = []
        task.operate_click = Mock(side_effect=lambda *a, **kw: clicks.append(a))
        task._wait_buy_dialog = Mock(return_value=True)
        task._close_buy_dialog = Mock()
        seq = iter([
            DialogInfo("染料", 30, 30, 30, 450, 45),  # diff=27 > 12, target_qty=3
            DialogInfo("染料", 30, 30, 3, 45, 45),
        ])
        task._read_dialog_info = Mock(side_effect=lambda: next(seq))

        ok = task._set_dialog_max_quantity(card, target_qty=3, balance=45, unit_price=15)
        self.assertTrue(ok)
        task._close_buy_dialog.assert_called_once()
        self.assertEqual(clicks.count(SHOP_PLUS_POS), 2)

    def test_skip_keywords_and_failure_branches_abort_safely(self):
        """覆盖失败与恢复路径(C7): 非商店页, 余额失败, 弹窗失败, 余额不足提示, 滚动上限."""
        # 1. 当前商店模式但不在商店页 -> 直接中止不点击
        task, _ = _make_task()
        task._is_shop_screen = Mock(return_value=False)
        self.assertFalse(task.do_run())
        task.operate_click.assert_not_called()

        # 2. 余额读数失败 -> 安全退出不触发购买
        task, _ = _make_task()
        task._is_shop_screen = Mock(return_value=True)
        task._has_reward_popup = Mock(return_value=False)
        task._is_buy_dialog_open = Mock(return_value=False)
        task._read_balance = Mock(return_value=None)
        self.assertFalse(task.do_run())
        task.operate_click.assert_not_called()

        # 3. 关键字跳过与无弹窗有限重试
        task, _ = _make_task(
            {
                AutoShopExchangeTask.CONF_SKIP_KEYWORDS: "染剂",
                AutoShopExchangeTask.CONF_MAX_SCROLLS: 1,
            }
        )
        task._is_shop_screen = Mock(return_value=True)
        task._has_reward_popup = Mock(return_value=False)
        task._is_buy_dialog_open = Mock(return_value=False)
        task._read_balance = Mock(return_value=500)
        task._scroll_to_top = Mock()
        task._scroll_grid_down = Mock(return_value=True)
        cards = [
            ShopCard(10, 10, 0.25, 0.43, "无彩染剂", 8, 0.25, 0.43),
            ShopCard(10, 10, 0.41, 0.43, "卡死项", 8, 0.41, 0.43),
        ]
        task._scan_visible_cards = Mock(return_value=cards)
        task._wait_buy_dialog = Mock(return_value=False)

        self.assertTrue(task.do_run())
        # "无彩染剂" 0 次点击; "卡死项" 最多重试 MAX_ITEM_RETRIES 次; 达到 max_scrolls=1 后有限退出
        self.assertEqual(task.operate_click.call_count, task.MAX_ITEM_RETRIES)

        # 4. 购买后出现余额不足提示 -> 关闭购买弹窗并标记跳过, 绝不误记为成功
        task, _ = _make_task()
        card = ShopCard(10, 10, 0.25, 0.43, "道具X", 10, 0.25, 0.43)
        task._wait_buy_dialog = Mock(return_value=True)
        task._read_dialog_info = Mock(return_value=DialogInfo("道具X", 10, 10, 1, 10, 100))
        task._set_dialog_max_quantity = Mock(return_value=True)
        task._click_buy_button = Mock()
        task._wait_reward_popup = Mock(return_value=False)
        task._has_insufficient_hint = Mock(return_value=True)
        task._close_buy_dialog = Mock()
        skipped: dict[str, int | None] = {}
        self.assertIsNone(
            task._buy_card(
                card, balance=100, skip_keywords=(), skipped_prices=skipped, fail_counts={}
            )
        )
        task._close_buy_dialog.assert_called_once()
        self.assertEqual(skipped["道具X"], 10)

    def test_target_shop_navigation_and_task_disabled_propagation(self):
        """验证指定具体玩法商店时自动进店导航, 以及 TaskDisabledException 不被吞掉."""
        task, _ = _make_task({AutoShopExchangeTask.CONF_TARGET_SHOP: "物流商店"})
        task._open_gameplay_shop = Mock(return_value=False)
        self.assertFalse(task.do_run())
        task._open_gameplay_shop.assert_called_once_with("物流商店")

        task2, _ = _make_task()
        task2._live_frame_available = Mock(return_value=False)
        with patch(
            "src.tasks.NTEOneTimeTask.NTEOneTimeTask.run",
            side_effect=TaskDisabledException("stop"),
        ):
            with self.assertRaises(TaskDisabledException):
                task2.run()

    def test_unlimited_item_buys_until_balance_insufficient_and_honors_skip_items(self):
        """验证无限库存商品默认全部兑换至余额不足, 且勾选「不兑换商品」与余额不减熔断生效."""
        # 1. 默认配置: 无限库存连续兑换直到余额 < 单价
        task, _ = _make_task({AutoShopExchangeTask.CONF_MAX_SCROLLS: 1})
        state = {"balance": 56913}
        bought_log: list[tuple[str, int]] = []
        unlimited_card = ShopCard(None, None, 0.254, 0.445, "甲硬币x100", 100, 0.254, 0.395)

        task._is_shop_screen = Mock(return_value=True)
        task._has_reward_popup = Mock(return_value=False)
        task._is_buy_dialog_open = Mock(return_value=False)
        task._scroll_to_top = Mock()
        task._scroll_grid_down = Mock(return_value=False)
        task._read_balance = Mock(side_effect=lambda **_kw: state["balance"])
        task._scan_visible_cards = Mock(return_value=[unlimited_card])

        def buy_unlimited(card, *, balance, skip_keywords, skipped_prices, fail_counts):
            qty = min(500, balance // card.price)
            state["balance"] -= qty * card.price
            bought_log.append((card.name, qty))
            return f"{card.name}x{qty}"

        task._buy_card = Mock(side_effect=buy_unlimited)
        self.assertTrue(task.do_run())
        self.assertEqual(bought_log, [("甲硬币x100", 500), ("甲硬币x100", 69)])
        self.assertEqual(state["balance"], 13)

        # 2. 勾选不兑换商品: 仅跳过指定项, 继续购买其余商品
        task2, _ = _make_task(
            {
                AutoShopExchangeTask.CONF_SKIP_ITEMS: ["甲硬币", "方斯"],
                AutoShopExchangeTask.CONF_MAX_SCROLLS: 1,
            }
        )
        task2._is_shop_screen = Mock(return_value=True)
        task2._has_reward_popup = Mock(return_value=False)
        task2._is_buy_dialog_open = Mock(return_value=False)
        task2._scroll_to_top = Mock()
        task2._scroll_grid_down = Mock(return_value=False)
        bal2 = {"val": 500}
        task2._read_balance = Mock(side_effect=lambda **_kw: bal2["val"])
        cards2 = [
            ShopCard(None, None, 0.25, 0.44, "甲硬币x100", 100, 0.25, 0.39),
            ShopCard(2, 2, 0.41, 0.44, "方斯x2500", 20, 0.41, 0.44),
            ShopCard(1, 1, 0.57, 0.44, "无彩染剂", 10, 0.57, 0.44),
        ]
        bought2: list[str] = []
        task2._scan_visible_cards = Mock(
            side_effect=lambda: [c for c in cards2 if c.name not in bought2]
        )

        def buy2(card, *, balance, **_kw):
            bought2.append(card.name)
            bal2["val"] -= card.price
            return f"{card.name}x1"

        task2._buy_card = Mock(side_effect=buy2)
        self.assertTrue(task2.do_run())
        self.assertEqual(bought2, ["无彩染剂"])

        # 3. 购买无限库存后若余额未减少 -> 达到 MAX_ITEM_RETRIES 自动熔断跳过
        task3, _ = _make_task({AutoShopExchangeTask.CONF_MAX_SCROLLS: 1})
        task3._is_shop_screen = Mock(return_value=True)
        task3._has_reward_popup = Mock(return_value=False)
        task3._is_buy_dialog_open = Mock(return_value=False)
        task3._scroll_to_top = Mock()
        task3._scroll_grid_down = Mock(return_value=False)
        task3._read_balance = Mock(return_value=500)
        task3._scan_visible_cards = Mock(return_value=[unlimited_card])
        task3._buy_card = Mock(return_value="甲硬币x100x5")

        self.assertTrue(task3.do_run())
        self.assertEqual(task3._buy_card.call_count, task3.MAX_ITEM_RETRIES)

    def test_buy_button_prefers_fixed_position_and_skips_ocr_when_dialog_closed(self):
        """验证点击购买先走固定坐标, 弹窗已关闭或已弹奖励时不再读文字."""
        task_ok, _ = _make_task()
        task_ok._is_buy_dialog_open = Mock(return_value=False)
        task_ok._has_reward_popup = Mock(return_value=False)
        task_ok._click_buy_button()
        task_ok.operate_click.assert_called_once_with(*SHOP_BUY_POS, after_sleep=0.8)
        task_ok.ocr.assert_not_called()

        task_reward, _ = _make_task()
        task_reward._is_buy_dialog_open = Mock(return_value=True)
        task_reward._has_reward_popup = Mock(return_value=True)
        task_reward._click_buy_button()
        task_reward.operate_click.assert_called_once_with(*SHOP_BUY_POS, after_sleep=0.8)
        task_reward.ocr.assert_not_called()

        task_fb, _ = _make_task()
        task_fb._is_buy_dialog_open = Mock(return_value=True)
        task_fb._has_reward_popup = Mock(return_value=False)
        task_fb.ocr = Mock(
            return_value=[_norm_box("价格", 0.50, 0.74), _norm_box("购买", 0.66, 0.74)]
        )
        task_fb._click_buy_button()
        self.assertEqual(task_fb.operate_click.call_count, 2)
        self.assertEqual(task_fb.operate_click.call_args.args[0].name, "购买")

    def test_close_buy_dialog_prefers_fixed_position_then_ocr_then_esc(self):
        """验证关闭购买弹窗按坐标, 文字, Esc 逐级降级, 无弹窗时不误点网格."""
        task_ok, _ = _make_task()
        task_ok._is_buy_dialog_open = Mock(return_value=False)
        task_ok._close_buy_dialog()
        task_ok.operate_click.assert_not_called()
        task_ok.ocr.assert_not_called()
        task_ok.send_key.assert_not_called()

        task_fb, _ = _make_task()
        task_fb._is_buy_dialog_open = Mock(return_value=True)
        task_fb.ocr = Mock(return_value=[_norm_box("取消", 0.34, 0.74)])
        task_fb._close_buy_dialog()
        self.assertEqual(task_fb.operate_click.call_count, 2)
        self.assertEqual(task_fb.operate_click.call_args.args[0].name, "取消")
        task_fb.send_key.assert_not_called()

        task_esc, _ = _make_task()
        task_esc._is_buy_dialog_open = Mock(return_value=True)
        task_esc._close_buy_dialog()
        self.assertEqual(task_esc.operate_click.call_count, 2)
        task_esc.operate_click.assert_called_with(*SHOP_CANCEL_POS, after_sleep=0.4)
        task_esc.send_key.assert_called_once_with("esc", after_sleep=0.4)

    def test_detect_price_bars_finds_purchasable_cards_and_scan_falls_back(self):
        """验证文字识别不到卡片时用价格条定位, 且售罄暗条不会被命中."""
        task, _ = _make_task()
        frame = task._test_frame
        for row in range(2):
            for col in range(4):
                y = 300 + row * 355
                x = 360 + col * 305
                frame[y:y + 43, x:x + 274] = 230
        frame[655:698, 1580:1854] = 150

        points = detect_price_bars(frame)
        self.assertEqual(len(points), 8)
        self.assertAlmostEqual(points[0][0], (360 + 137) / 1920, places=2)

        task.ocr = Mock(return_value=[])
        cards = task._scan_visible_cards()
        self.assertEqual(len(cards), 8)
        self.assertTrue(all(c.is_unlimited for c in cards))

    def test_open_gameplay_shop_uses_fixed_positions_before_text_ocr(self):
        """验证进店导航先点固定坐标, 固定坐标失败才回退文字定位."""
        task, _ = _make_task()
        task._is_shop_screen = Mock(return_value=False)
        task.wait_until = Mock(return_value=True)

        self.assertTrue(task._open_gameplay_shop("物流商店"))
        self.assertEqual(
            [call.args for call in task.operate_click.call_args_list],
            [PHONE_MENU_SHOP_POS, SHOP_NAV_GAMEPLAY_POS, SHOP_TOP_TAB_POS["物流商店"]],
        )
        task.click_ocr_text_box.assert_not_called()

    def test_shop_screen_detected_by_nav_bars_before_text_ocr(self):
        """验证商店页判定优先用左导航圆角长条数量, 空白场景回退文字判据."""

        def paint_bars(task, count):
            frame = task._test_frame
            for i in range(count):
                y = 161 + i * 98
                frame[y:y + 84, 30:273] = 10
                frame[y:y + 2, 30:273] = 200
                frame[y + 82:y + 84, 30:273] = 200
                frame[y:y + 84, 30:32] = 200
                frame[y:y + 84, 271:273] = 200

        task_bars, _ = _make_task()
        paint_bars(task_bars, 8)
        self.assertGreaterEqual(count_nav_bars(task_bars._test_frame), 6)
        self.assertTrue(task_bars._is_shop_screen())

        task_empty, _ = _make_task()
        self.assertEqual(count_nav_bars(task_empty._test_frame), 0)
        self.assertFalse(task_empty._is_shop_screen())

    def test_purchase_failure_uses_balance_delta_before_text_hint(self):
        """验证奖励弹窗缺失时优先用余额是否下降判断失败, 余额读不到才回退文字提示."""
        task_ok, _ = _make_task()
        task_ok._read_balance = Mock(return_value=95)
        task_ok._has_insufficient_hint = Mock(return_value=True)
        self.assertFalse(task_ok._purchase_not_charged(100))
        task_ok._has_insufficient_hint.assert_not_called()

        task_fail, _ = _make_task()
        task_fail._read_balance = Mock(return_value=100)
        task_fail._has_insufficient_hint = Mock(return_value=False)
        self.assertTrue(task_fail._purchase_not_charged(100))
        task_fail._has_insufficient_hint.assert_not_called()

        task_none, _ = _make_task()
        task_none._read_balance = Mock(return_value=None)
        task_none._has_insufficient_hint = Mock(return_value=True)
        self.assertTrue(task_none._purchase_not_charged(100))
        task_none._has_insufficient_hint.assert_called_once()

        task_unknown, _ = _make_task()
        task_unknown._read_balance = Mock(return_value=100)
        task_unknown._has_insufficient_hint = Mock(return_value=True)
        self.assertTrue(task_unknown._purchase_not_charged(None))
        task_unknown._has_insufficient_hint.assert_called_once()


if __name__ == "__main__":
    unittest.main()
