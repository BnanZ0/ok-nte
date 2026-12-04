"""自动商店兑换任务: 从上到下, 从左到右拉满兑换当前商店内的所有有库存道具与材料."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

import cv2 as cv
import numpy as np
from ok import Box, TaskDisabledException

from src.Labels import Labels
from src.tasks.BaseNTETask import BaseNTETask
from src.tasks.NTEOneTimeTask import NTEOneTimeTask
from src.ui.icons import task_icon

# ── 屏幕区域与相对坐标 (1920x1080 实机标定, 见 auto-shop-exchange-notes) ──
SHOP_BALANCE_BOX = (0.55, 0.02, 0.935, 0.085)
SHOP_HEADER_BOX = (0.0, 0.0, 0.96, 0.22)
SHOP_LEFT_NAV_BOX = (0.01, 0.14, 0.17, 0.92)
SHOP_TOP_TAB_BOX = (0.18, 0.11, 0.96, 0.21)
PHONE_MENU_REGION = (0.50, 0.15, 0.99, 0.95)
SHOP_GRID_BOX = (0.175, 0.215, 0.960, 0.900)
SHOP_SCROLL_POS = (0.55, 0.55)
SHOP_SCROLL_TOP_STEP = 10
SHOP_SCROLL_DOWN_STEP = -10
SHOP_TOP_RESET_MAX = 15

SHOP_DIALOG_TITLE_BOX = (0.43, 0.22, 0.57, 0.30)
SHOP_DIALOG_NAME_BOX = (0.16, 0.32, 0.35, 0.41)
SHOP_DIALOG_STOCK_BOX = (0.35, 0.31, 0.52, 0.38)
SHOP_DIALOG_QTY_BOX = (0.455, 0.610, 0.525, 0.675)
SHOP_DIALOG_COST_BOX = (0.46, 0.70, 0.58, 0.78)
SHOP_CANCEL_BOX = (0.26, 0.70, 0.42, 0.78)
SHOP_BUY_BOX = (0.58, 0.70, 0.74, 0.78)
SHOP_CONFIRM_BOX = (0.62, 0.58, 0.74, 0.73)
SHOP_REWARD_OCR_BOX = (0.30, 0.22, 0.70, 0.96)
SHOP_REWARD_TEMPLATE_BOX = (0.42, 0.22, 0.58, 0.46)

SHOP_MINUS_POS = (0.542, 0.642)
SHOP_PLUS_POS = (0.788, 0.642)
SHOP_BUY_MAX_POS = (0.823, 0.642)
SHOP_CANCEL_POS = (0.342, 0.738)
SHOP_BUY_POS = (0.659, 0.738)
SHOP_DIALOG_CLOSE_POS = (0.980, 0.260)
SHOP_REWARD_CLOSE_POS = (0.500, 0.900)

PHONE_MENU_SHOP_POS = (0.748, 0.492)
SHOP_NAV_GAMEPLAY_POS = (0.0917, 0.838)
SHOP_TOP_TAB_POS: dict[str, tuple[float, float]] = {
    "呗果商店": (0.2646, 0.1602),
    "物流商店": (0.4391, 0.1616),
    "勋章商店": (0.6141, 0.1602),
    "异境回收站": (0.7893, 0.1611),
}

SHOP_CURRENT = "当前商店页"
GAMEPLAY_SHOPS = ("物流商店", "呗果商店", "勋章商店", "异境回收站")
TARGET_SHOP_OPTIONS = (SHOP_CURRENT, *GAMEPLAY_SHOPS)
SKIP_ITEM_OPTIONS = (
    "甲硬币",
    "方斯",
    "染剂",
    "猎人攻略",
    "井屑达人",
    "超屑井主",
    "捏造骰子",
)
# 中文选项到游戏内英文/繁体商品名的别名, 用于跨语言跳过匹配
SKIP_ITEM_ALIASES: dict[str, tuple[str, ...]] = {
    "甲硬币": ("Beetle Coin", "甲硬幣"),
    "方斯": ("FNO", "Fons"),
    "染剂": ("Dye", "Colorless Dy", "Chaotic Dy", "染劑"),
    "猎人攻略": ("Hunter Guide", "Elite Hunter", "Senior Hunter", "Top Hunter", "獵人攻略"),
    "井屑达人": ("Manhole Crook", "井屑達人"),
    "超屑井主": ("Manhole Boss", "超屑井主"),
    "捏造骰子": ("Dice", "捏造骰子"),
}

RE_NUMBER = re.compile(r"(\d[\d,]*)")
RE_STRICT_NUMBER = re.compile(r"^\d[\d,]*$")
RE_STOCK_HINT = re.compile(r"(?:库存|庫存|限购|限購|剩余|剩餘|Stock)", re.IGNORECASE)
RE_STOCK_LABELED = re.compile(
    r"(?:库存|庫存|限购|限購|剩余|剩餘|Stock)\s*[:：]?\s*(\d+)\s*/\s*(\d+)",
    re.IGNORECASE,
)
RE_STOCK_RATIO = re.compile(r"(\d+)\s*/\s*(\d+)")
RE_SOLD_OUT = re.compile(r"(?:已售罄|售罄|已兑完|已兌完|Sold\s*Out|^罄$)", re.IGNORECASE)
RE_DIALOG_TITLE = re.compile(r"购\s*买|購\s*買|Buy|Purchase", re.IGNORECASE)
RE_REWARD_TEXT = re.compile(
    r"获\s*得\s*物\s*品|獲\s*得\s*物\s*品|点\s*击\s*空\s*白|點\s*擊\s*空\s*白",
    re.IGNORECASE,
)
RE_INSUFFICIENT_FUNDS = re.compile(r"不\s*足|不\s*够|不\s*夠|Insufficient", re.IGNORECASE)
RE_SHOP_PAGE_HINT = re.compile(
    r"商\s*城|玩法商店|呗果商店|物流商店|勋章商店|异境回收站|弧盘商店|集市兑换|猎人交易所"
)


@dataclass(frozen=True)
class ShopCard:
    """商店网格中识别到的一张有效商品卡片 (有限库存或无限库存)."""

    stock_left: int | None
    stock_total: int | None
    center_x: float
    center_y: float
    name: str = ""
    price: int | None = None
    click_x: float = 0.0
    click_y: float = 0.0

    @property
    def is_unlimited(self) -> bool:
        """当前商品是否为不限购 (无限库存) 商品."""
        return self.stock_left is None and self.stock_total is None


@dataclass(frozen=True)
class DialogInfo:
    """购买弹窗的 OCR 观测快照."""

    name: str = ""
    stock_left: int | None = None
    stock_total: int | None = None
    quantity: int | None = None
    total_cost: int | None = None
    balance: int | None = None


def parse_shop_number(text: str | None, *, strict_digits: bool = False) -> int | None:
    """解析商店余额/价格/数量等整数字符串, 无效时返回 None."""
    if not text:
        return None
    cleaned = text.replace(" ", "").strip()
    if strict_digits:
        if not RE_STRICT_NUMBER.fullmatch(cleaned):
            return None
        num_str = cleaned
    else:
        match = RE_NUMBER.search(cleaned)
        if not match:
            return None
        num_str = match.group(1)
    try:
        return int(num_str.replace(",", ""))
    except ValueError:
        return None


def parse_stock_ratio(text: str | None, *, require_label: bool = False) -> tuple[int, int] | None:
    """解析 '库存: 40/40' 或 '40/40', 返回 (剩余, 上限) 或 None."""
    if not text:
        return None
    normalized = text.replace(" ", "")
    match = RE_STOCK_LABELED.search(normalized)
    if not match and not require_label:
        match = RE_STOCK_RATIO.search(normalized)
    if not match:
        return None
    try:
        left = int(match.group(1))
        total = int(match.group(2))
    except ValueError:
        return None
    if total <= 0 or left < 0 or left > total:
        return None
    return left, total


def parse_skip_keywords(raw: str | None) -> tuple[str, ...]:
    """把逗号/分号分隔的跳过关键字解析为去重后的有序元组."""
    if not raw:
        return ()
    parts = re.split(r"[,;\uff0c\uff1b\n]+", raw)
    result: list[str] = []
    for part in parts:
        token = part.strip()
        if token and token not in result:
            result.append(token)
    return tuple(result)


def merge_skip_rules(
    selected_items: Sequence[str] | str | None,
    raw_keywords: str | None,
) -> tuple[str, ...]:
    """合并多选「不兑换商品」勾选列表与自定义关键字, 去重并保持顺序."""
    result: list[str] = []
    if isinstance(selected_items, str):
        selected_seq: Sequence[str] = parse_skip_keywords(selected_items)
    elif selected_items:
        selected_seq = selected_items
    else:
        selected_seq = ()

    for item in selected_seq:
        token = str(item).strip()
        if token and token not in result:
            result.append(token)
    for token in parse_skip_keywords(raw_keywords):
        if token not in result:
            result.append(token)
    return tuple(result)


def should_skip_item(name: str | None, keywords: Sequence[str]) -> bool:
    """商品名包含任意跳过关键字或其跨语言别名时返回 True."""
    if not name or not keywords:
        return False
    lowered = name.strip().lower()
    for keyword in keywords:
        if not keyword:
            continue
        if keyword.lower() in lowered:
            return True
        for alias in SKIP_ITEM_ALIASES.get(keyword, ()):
            if alias.lower() in lowered:
                return True
    return False


def count_nav_bars(
    frame: np.ndarray | None,
    box_norm: tuple[float, float, float, float] = SHOP_LEFT_NAV_BOX,
    *,
    min_area: int = 3000,
    min_aspect: float = 2.5,
    max_aspect: float = 12.0,
) -> int:
    """统计区域内宽高比接近左导航条目的圆角矩形数量, 用于语言无关的商店页判定."""
    if frame is None or getattr(frame, "ndim", 0) < 3:
        return 0
    h, w = frame.shape[:2]
    x1, y1, x2, y2 = box_norm
    px1, py1 = max(0, int(x1 * w)), max(0, int(y1 * h))
    px2, py2 = min(w, int(x2 * w)), min(h, int(y2 * h))
    crop = frame[py1:py2, px1:px2]
    if crop.size == 0:
        return 0
    gray = cv.cvtColor(crop, cv.COLOR_BGR2GRAY)
    edges = cv.Canny(gray, 40, 120)
    edges = cv.dilate(edges, np.ones((3, 3), np.uint8), iterations=1)
    contours, _ = cv.findContours(edges, cv.RETR_EXTERNAL, cv.CHAIN_APPROX_SIMPLE)
    count = 0
    for contour in contours:
        if cv.contourArea(contour) < min_area:
            continue
        _, _, cw, ch = cv.boundingRect(contour)
        if ch <= 0 or cw <= 0:
            continue
        if min_aspect <= cw / ch <= max_aspect and cw > 120:
            count += 1
    return count


def detect_price_bars(
    frame: np.ndarray | None,
    box_norm: tuple[float, float, float, float] = SHOP_GRID_BOX,
    *,
    min_value: int = 200,
) -> list[tuple[float, float]]:
    """检测网格内的价格条, 返回可购买卡片中心相对坐标, 按从上到下从左到右排序.

    价格条只出现在可购买卡片上, 售罄卡片的条更暗通常不会命中, 天然过滤售罄.
    """
    if frame is None or getattr(frame, "ndim", 0) < 3:
        return []
    h, w = frame.shape[:2]
    x1, y1, x2, y2 = box_norm
    px1, py1 = max(0, int(x1 * w)), max(0, int(y1 * h))
    px2, py2 = min(w, int(x2 * w)), min(h, int(y2 * h))
    crop = frame[py1:py2, px1:px2]
    if crop.size == 0:
        return []
    gray = cv.cvtColor(crop, cv.COLOR_BGR2GRAY)
    mask = (gray > min_value).astype(np.uint8) * 255
    mask = cv.morphologyEx(mask, cv.MORPH_CLOSE, np.ones((7, 7), np.uint8))
    contours, _ = cv.findContours(mask, cv.RETR_EXTERNAL, cv.CHAIN_APPROX_SIMPLE)
    points: list[tuple[float, float]] = []
    for contour in contours:
        if cv.contourArea(contour) < 2000:
            continue
        bx, by, bw, bh = cv.boundingRect(contour)
        if bh <= 0:
            continue
        if 4.0 <= bw / bh <= 10.0 and 150 <= bw <= 320 and 15 <= bh <= 70:
            cx = px1 + bx + bw / 2
            cy = py1 + max(0, by - 110)
            points.append((cx / w, cy / h))
    points.sort(key=lambda p: (round(p[1], 2), p[0]))
    return points


def _norm_box_rect(
    box: Box, width: int, height: int
) -> tuple[float, float, float, float, float, float]:
    """返回归一化 (x1, y1, x2, y2, cx, cy)."""
    w = max(float(width), 1.0)
    h = max(float(height), 1.0)
    x1 = box.x / w
    y1 = box.y / h
    x2 = (box.x + box.width) / w
    y2 = (box.y + box.height) / h
    return x1, y1, x2, y2, (x1 + x2) / 2.0, (y1 + y2) / 2.0


def pick_top_right_balance(
    ocr_boxes: Sequence[Box] | None,
    width: int,
    height: int,
    *,
    balance_box: tuple[float, float, float, float] = SHOP_BALANCE_BOX,
    min_confidence: float = 0.80,
) -> int | None:
    """从右上角货币栏选出最靠右的有效数字作为当前商店兑换币余额."""
    if not ocr_boxes or width <= 0 or height <= 0:
        return None
    bx1, by1, bx2, by2 = balance_box
    candidates: list[tuple[float, int]] = []
    for box in ocr_boxes:
        conf = getattr(box, "confidence", None)
        if isinstance(conf, (int, float)) and conf > 0:
            normalized_conf = conf / 100.0 if conf > 1.0 else float(conf)
            if normalized_conf < min_confidence:
                continue
        _, _, _, _, cx, cy = _norm_box_rect(box, width, height)
        if not (bx1 <= cx <= bx2 and by1 <= cy <= by2):
            continue
        value = parse_shop_number(getattr(box, "name", ""), strict_digits=True)
        if value is not None:
            candidates.append((cx, value))
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0])
    return candidates[-1][1]


def extract_grid_cards(
    ocr_boxes: Sequence[Box] | None,
    width: int,
    height: int,
    *,
    grid_box: tuple[float, float, float, float] = SHOP_GRID_BOX,
    row_tolerance: float = 0.08,
    col_tolerance: float = 0.075,
) -> list[ShopCard]:
    """从网格 OCR 框提取有效商品卡片 (含有限与无限库存), 严格按从上到下, 从左到右排序."""
    if not ocr_boxes or width <= 0 or height <= 0:
        return []
    gx1, gy1, gx2, gy2 = grid_box
    norm_boxes: list[tuple[str, float, float]] = []
    sold_out_points: list[tuple[float, float]] = []
    zero_stock_points: list[tuple[float, float]] = []
    stock_hint_points: list[tuple[float, float]] = []
    stock_hits: list[tuple[int, int, float, float]] = []

    for box in ocr_boxes:
        text = (getattr(box, "name", "") or "").strip()
        if not text:
            continue
        _, _, _, _, cx, cy = _norm_box_rect(box, width, height)
        if not (gx1 <= cx <= gx2 and gy1 <= cy <= gy2):
            continue
        if RE_SOLD_OUT.search(text):
            sold_out_points.append((cx, cy))
            continue
        ratio = parse_stock_ratio(text, require_label=True)
        if ratio is not None:
            left, total = ratio
            if left > 0:
                stock_hits.append((left, total, cx, cy))
            else:
                zero_stock_points.append((cx, cy))
            continue
        if RE_STOCK_HINT.search(text):
            stock_hint_points.append((cx, cy))
            continue
        norm_boxes.append((text, cx, cy))

    cards: list[ShopCard] = []
    used_norm_indices: set[int] = set()
    limited_anchors: list[tuple[float, float]] = []

    # 阶段 A: 有限库存卡片 (按 `库存: N/M` 锚点向下方匹配商品名与价格)
    for left, total, sx, sy in stock_hits:
        limited_anchors.append((sx, sy))
        if any(
            abs(ox - sx) <= col_tolerance and -0.14 <= (sy - oy) <= 0.14
            for ox, oy in sold_out_points
        ):
            continue

        name = ""
        name_idx: int | None = None
        best_name_dy = 1.0
        price: int | None = None
        price_idx: int | None = None
        best_price_dy = 1.0

        for idx, (text, tx, ty) in enumerate(norm_boxes):
            if abs(tx - sx) > col_tolerance:
                continue
            dy = ty - sy
            if 0.008 <= dy <= 0.055 and parse_shop_number(text, strict_digits=True) is None:
                if dy < best_name_dy:
                    best_name_dy = dy
                    name = text
                    name_idx = idx
            elif 0.050 <= dy <= 0.115:
                parsed = parse_shop_number(text, strict_digits=True)
                if parsed is not None and dy < best_price_dy:
                    best_price_dy = dy
                    price = parsed
                    price_idx = idx

        if name_idx is not None:
            used_norm_indices.add(name_idx)
        if price_idx is not None:
            used_norm_indices.add(price_idx)

        click_y = min(max(sy, gy1 + 0.01), gy2 - 0.01)
        cards.append(
            ShopCard(
                stock_left=left,
                stock_total=total,
                center_x=sx,
                center_y=sy,
                name=name,
                price=price,
                click_x=sx,
                click_y=click_y,
            )
        )

    # 阶段 B: 无限库存卡片 (无 `库存: N/M` 行, 由未被占用的价格与正上方紧邻商品名配对)
    blocked_stock_points = zero_stock_points + stock_hint_points
    for p_idx, (p_text, px, py) in enumerate(norm_boxes):
        if p_idx in used_norm_indices:
            continue
        price = parse_shop_number(p_text, strict_digits=True)
        if price is None or price <= 0:
            continue
        if any(
            abs(sx - px) <= col_tolerance and 0.0 <= (py - sy) <= 0.13
            for sx, sy in limited_anchors
        ):
            continue
        if any(
            abs(ox - px) <= col_tolerance and -0.02 <= (py - oy) <= 0.24
            for ox, oy in sold_out_points
        ):
            continue
        if any(
            abs(zx - px) <= col_tolerance and 0.0 <= (py - zy) <= 0.14
            for zx, zy in blocked_stock_points
        ):
            continue

        best_name = ""
        best_name_idx: int | None = None
        best_name_pos: tuple[float, float] | None = None
        best_dy = 1.0
        for n_idx, (n_text, nx, ny) in enumerate(norm_boxes):
            if n_idx == p_idx or n_idx in used_norm_indices:
                continue
            if abs(nx - px) > col_tolerance:
                continue
            dy = py - ny
            if 0.020 <= dy <= 0.085 and parse_shop_number(n_text, strict_digits=True) is None:
                if dy < best_dy:
                    best_dy = dy
                    best_name = n_text
                    best_name_idx = n_idx
                    best_name_pos = (nx, ny)

        if best_name_idx is None or best_name_pos is None:
            continue

        nx, ny = best_name_pos
        # 顶边半截裁切卡片 (ny < gy1 + 0.14) 无法看到上方 售罄/库存 行, 且上一页已完整扫描, 直接忽略
        if ny < gy1 + 0.14:
            continue
        used_norm_indices.add(p_idx)
        used_norm_indices.add(best_name_idx)
        click_y = min(max(ny - 0.05, gy1 + 0.02), gy2 - 0.02)
        cards.append(
            ShopCard(
                stock_left=None,
                stock_total=None,
                center_x=nx,
                center_y=ny,
                name=best_name,
                price=price,
                click_x=nx,
                click_y=click_y,
            )
        )

    if not cards:
        return []

    # 按 y 聚类分行, 每行内按 x 升序排列
    cards.sort(key=lambda c: c.center_y)
    rows: list[list[ShopCard]] = []
    for card in cards:
        if not rows:
            rows.append([card])
            continue
        avg_y = sum(item.center_y for item in rows[-1]) / len(rows[-1])
        if abs(card.center_y - avg_y) <= row_tolerance:
            rows[-1].append(card)
        else:
            rows.append([card])

    ordered: list[ShopCard] = []
    rows.sort(key=lambda row: sum(item.center_y for item in row) / len(row))
    for row in rows:
        row.sort(key=lambda item: item.center_x)
        ordered.extend(row)
    return ordered


def compute_max_affordable_qty(
    balance: int | None,
    unit_price: int | None,
    stock_left: int | None,
) -> int | None:
    """计算当前余额和剩余库存下可购买的最大数量."""
    if unit_price is None or unit_price <= 0:
        return None
    if balance is None:
        return stock_left
    if balance < unit_price:
        return 0
    affordable = balance // unit_price
    if stock_left is None:
        return affordable
    return max(0, min(stock_left, affordable))


def frames_similar(
    prev_crop: np.ndarray | None,
    cur_crop: np.ndarray | None,
    *,
    diff_threshold: float = 2.5,
) -> bool:
    """比较两次滚动后的网格画面裁剪是否几乎无变化 (用于判断是否触顶/触底)."""
    if prev_crop is None or cur_crop is None:
        return False
    if prev_crop.shape != cur_crop.shape or prev_crop.size == 0:
        return False
    mean_diff = float(np.mean(cv.absdiff(prev_crop, cur_crop)))
    return mean_diff <= diff_threshold


class AutoShopExchangeTask(NTEOneTimeTask, BaseNTETask):
    """自动兑换当前或指定商店页面内的全部道具与材料."""

    NAME = "自动商店兑换"

    CONF_TARGET_SHOP = "目标商店"
    CONF_START_FROM_TOP = "从顶部开始"
    CONF_MAX_SCROLLS = "最大滚动次数"
    CONF_SKIP_ITEMS = "不兑换商品"
    CONF_SKIP_KEYWORDS = "跳过商品关键字"
    CONF_RETURN_MAIN = "完成后返回主界面"

    DIALOG_TIMEOUT = 4.0
    REWARD_TIMEOUT = 5.0
    MAX_ITEM_RETRIES = 2
    MAX_NO_CHANGE_SCROLLS = 2
    MAX_STEP_CLICKS = 20
    SHOP_NAV_MIN_BARS = 6

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = self.NAME
        self.icon = task_icon("shop")
        self.description = (
            "自动兑换商店内的道具与材料: 按从左到右顺序拉满兑换, "
            "一页兑完自动滚动, 直到兑换币不足或全部兑完"
        )
        self.instructions = (
            "默认兑换当前已打开的商店页; 如需从大世界自动进店, "
            "可在配置中选择物流商店, 呗果商店, 勋章商店或异境回收站. "
            "默认全部兑换(包含不限购商品); 如需保留部分商品不兑换, "
            "可在「不兑换商品」中勾选或补充关键字."
        )
        self.default_config.update(
            {
                self.CONF_TARGET_SHOP: SHOP_CURRENT,
                self.CONF_START_FROM_TOP: True,
                self.CONF_MAX_SCROLLS: 30,
                self.CONF_SKIP_ITEMS: [],
                self.CONF_SKIP_KEYWORDS: "",
                self.CONF_RETURN_MAIN: False,
            }
        )
        self.config_type[self.CONF_TARGET_SHOP] = {
            "type": "drop_down",
            "options": list(TARGET_SHOP_OPTIONS),
        }
        self.config_type[self.CONF_SKIP_ITEMS] = {
            "type": "multi_selection",
            "options": list(SKIP_ITEM_OPTIONS),
        }
        self.config_description.update(
            {
                self.CONF_TARGET_SHOP: "选择当前已打开的商店页, 或指定玩法商店自动前往",
                self.CONF_START_FROM_TOP: "启动后先将商店商品列表滚回顶部再开始兑换",
                self.CONF_MAX_SCROLLS: "向下滚动的最大页数上限, 防止异常页面无限滚动",
                self.CONF_SKIP_ITEMS: "勾选不需要自动兑换的商品名称(默认不勾选即全部兑换)",
                self.CONF_SKIP_KEYWORDS: (
                    "补充要跳过的自定义商品名称或关键字(英文逗号分隔, 与上方不兑换商品合并生效)"
                ),
                self.CONF_RETURN_MAIN: "兑换完成后按 Esc 返回大世界主界面",
            }
        )

    def reset_to_start(self) -> bool:
        """MCP 基线重置: 关闭残留弹窗, 尽量恢复到商店列表页或大世界."""
        self.next_frame()
        if self._has_reward_popup():
            self._close_reward_popup()
        if self._is_buy_dialog_open():
            self._close_buy_dialog()
        return True

    def verify_start_state(self) -> bool:
        """MCP 基线校验: 指定玩法商店只需帧就绪, 当前商店模式校验在商店内."""
        frame = self.executor.next_frame(time_out=4)
        if frame is None or getattr(frame, "size", 0) == 0:
            raise AssertionError("无法获取游戏实时画面")
        target = self.config.get(self.CONF_TARGET_SHOP, SHOP_CURRENT)
        if target == SHOP_CURRENT and not self._is_shop_screen():
            raise AssertionError("当前界面不是商店页面, 请先打开目标商店后再运行")
        return True

    def run(self):
        try:
            super().run()
        except TaskDisabledException:
            if not self._live_frame_available():
                raise
            self.log_info("捕获标志未就绪但实时帧可用(MCP 模式), 继续执行")
        return self.do_run()

    def do_run(self) -> bool:
        """主流程: 进店/校验 -> 回顶部 -> 从左到右拉满兑换 -> 滚页直到余额不足或全店兑完."""
        self._warm_ocr()
        target_shop = self.config.get(self.CONF_TARGET_SHOP, SHOP_CURRENT)
        if target_shop != SHOP_CURRENT:
            if not self._open_gameplay_shop(target_shop):
                self.log_error(f"无法进入目标商店: {target_shop}", notify=True)
                return False
        elif not self._is_shop_screen():
            self.log_error("未检测到商店页面, 请先在游戏内打开目标商店", notify=True)
            return False

        if self._has_reward_popup():
            self._close_reward_popup()
        if self._is_buy_dialog_open():
            self._close_buy_dialog()

        balance = self._read_balance()
        if balance is None:
            self.log_error("无法读取右上角兑换币余额, 任务中止", notify=True)
            return False
        self.log_info(f"当前商店兑换币余额: {balance}")
        if balance <= 0:
            self.log_info("兑换币余额为 0, 无需兑换")
            self._finish_cleanup()
            return True

        if self.config.get(self.CONF_START_FROM_TOP, True):
            self._scroll_to_top()

        skip_keywords = merge_skip_rules(
            self.config.get(self.CONF_SKIP_ITEMS, []),
            self.config.get(self.CONF_SKIP_KEYWORDS, ""),
        )
        max_scrolls = self._get_max_scrolls()

        purchased: list[str] = []
        skipped_prices: dict[str, int | None] = {}
        fail_counts: dict[str, int] = {}
        last_bought_key: str | None = None
        last_balance_before: int | None = None
        attempted_keys: set[str] = set()
        aborted = False
        scrolls = 0
        no_change_scrolls = 0

        while scrolls <= max_scrolls:
            balance = self._read_balance()
            if balance is None:
                self.log_warning("余额读数短暂失败, 尝试刷新画面重读")
                self.sleep(0.5)
                self.next_frame()
                balance = self._read_balance()
                if balance is None:
                    self.log_error("无法读取当前余额, 为防误操作中止兑换", notify=True)
                    aborted = True
                    break

            if last_bought_key is not None and last_balance_before is not None:
                if balance >= last_balance_before:
                    fail_counts[last_bought_key] = fail_counts.get(last_bought_key, 0) + 1
                    self.log_warning(
                        f"兑换 {last_bought_key} 后余额未下降 "
                        f"({balance} >= {last_balance_before}), "
                        f"记录异常 ({fail_counts[last_bought_key]}/{self.MAX_ITEM_RETRIES})"
                    )
                last_bought_key = None
                last_balance_before = None

            if balance <= 0:
                self.log_info("兑换币已用完 (余额=0), 兑换结束")
                break

            cards = self._scan_visible_cards()
            candidate = self._pick_next_card(
                cards,
                balance=balance,
                skip_keywords=skip_keywords,
                skipped_prices=skipped_prices,
                fail_counts=fail_counts,
                attempted=attempted_keys,
            )

            if candidate is not None:
                attempted_keys.add(self._card_key(candidate))
                if candidate.price is not None and candidate.price > balance:
                    key = self._card_key(candidate)
                    skipped_prices[key] = candidate.price
                    self.log_info(
                        f"跳过 {key}: 单价 {candidate.price} > 当前余额 {balance}"
                    )
                    continue

                bought_desc = self._buy_card(
                    candidate,
                    balance=balance,
                    skip_keywords=skip_keywords,
                    skipped_prices=skipped_prices,
                    fail_counts=fail_counts,
                )
                if bought_desc is not None:
                    purchased.append(bought_desc)
                    last_bought_key = self._card_key(candidate)
                    last_balance_before = balance
                    no_change_scrolls = 0
                continue

            if scrolls >= max_scrolls:
                self.log_info(f"已达到最大滚动次数上限 ({max_scrolls}), 结束扫描")
                break

            attempted_keys.clear()
            moved = self._scroll_grid_down()
            if not moved:
                no_change_scrolls += 1
                if no_change_scrolls >= self.MAX_NO_CHANGE_SCROLLS:
                    self.log_info("商店列表已滚动到底部, 所有可兑换商品处理完毕")
                    break
            else:
                no_change_scrolls = 0
                scrolls += 1

        self.log_info(
            f"自动商店兑换结束: 共完成 {len(purchased)} 笔兑换"
            + (f" ({', '.join(purchased)})" if purchased else "")
        )
        self._finish_cleanup()
        return not aborted

    def _open_gameplay_shop(self, target_shop: str) -> bool:
        """从大世界或商城页导航进入指定的玩法商店子页签."""
        if not self._is_shop_screen():
            self.ensure_main(in_world=False)
            self.send_key("esc", after_sleep=1.2)
            self.next_frame()
            self.operate_click(*PHONE_MENU_SHOP_POS, after_sleep=1.5)
            if not self.wait_until(self._is_shop_screen, time_out=6.0, raise_if_not_found=False):
                # 兜底: 固定坐标未进商店时按当前客户端文案定位, 见 auto-shop-exchange-notes 5
                if not self.click_ocr_text_box(
                    "商城", PHONE_MENU_REGION, timeout=5.0, after_sleep=1.5
                ):
                    return False
                if not self.wait_until(
                    self._is_shop_screen, time_out=6.0, raise_if_not_found=False
                ):
                    return False

        self.operate_click(*SHOP_NAV_GAMEPLAY_POS, after_sleep=1.0)
        tab_pos = SHOP_TOP_TAB_POS.get(target_shop)
        if tab_pos is None:
            return self.click_ocr_text_box(
                target_shop, SHOP_TOP_TAB_BOX, timeout=5.0, after_sleep=1.0
            )
        self.operate_click(*tab_pos, after_sleep=1.0)
        if self.wait_until(
            lambda: self._is_shop_subpage_active(target_shop),
            time_out=3.0,
            raise_if_not_found=False,
            settle_time=0.2,
        ):
            return True
        # 重试一次(点击幂等), 仍无法确认则保守返回 False, 避免在其他子页读取余额或下单
        self.operate_click(*tab_pos, after_sleep=1.0)
        self.next_frame()
        return self._is_shop_subpage_active(target_shop)

    def _is_shop_subpage_active(
        self, shop_name: str, *, min_mean_v: float = 150.0
    ) -> bool:
        """选中子页签整体更亮(实测 V≈205 对未选中≈64), 用于确认目标子页已打开."""
        pos = SHOP_TOP_TAB_POS.get(shop_name)
        if pos is None or self.frame is None:
            return False
        h, w = self.frame.shape[:2]
        cx, cy = pos
        x1, x2 = max(0, int((cx - 0.07) * w)), min(w, int((cx + 0.07) * w))
        y1, y2 = max(0, int((cy - 0.035) * h)), min(h, int((cy + 0.035) * h))
        crop = self.frame[y1:y2, x1:x2]
        if crop.size == 0:
            return False
        v = cv.cvtColor(crop, cv.COLOR_BGR2HSV)[:, :, 2]
        return float(v.mean()) >= min_mean_v

    def _finish_cleanup(self) -> None:
        if self.config.get(self.CONF_RETURN_MAIN, False):
            try:
                self.ensure_main()
            except TaskDisabledException:
                raise
            except Exception as exc:
                self.log_warning(f"返回主界面失败: {exc}")

    def _get_max_scrolls(self) -> int:
        raw = self.config.get(self.CONF_MAX_SCROLLS, 30)
        try:
            return max(0, int(raw))
        except (TypeError, ValueError):
            return 30

    def _warm_ocr(self) -> None:
        try:
            self.ocr(box=self.box_of_screen(0.3, 0.2, 0.7, 0.5, name="shop_ocr_warmup"))
        except TaskDisabledException:
            raise
        except Exception as exc:
            self.log_warning(f"OCR 预热失败: {exc}")

    def _is_shop_screen(self) -> bool:
        if self._is_buy_dialog_open() or self._has_reward_popup():
            return True
        if self.is_in_team():
            return False
        # 左侧导航的等距圆角长条是商店页语言无关主判据
        if count_nav_bars(self.frame) >= self.SHOP_NAV_MIN_BARS:
            return True
        header_boxes = self.ocr(*SHOP_HEADER_BOX) or []
        if any(RE_SHOP_PAGE_HINT.search(getattr(b, "name", "") or "") for b in header_boxes):
            return True
        grid_boxes = self.ocr(*SHOP_GRID_BOX) or []
        for box in grid_boxes:
            text = getattr(box, "name", "") or ""
            if parse_stock_ratio(text, require_label=True) is not None or RE_SOLD_OUT.search(text):
                return True
        return False

    def _read_balance(self, *, timeout: float = 3.0) -> int | None:
        result: list[int] = []

        def read() -> bool:
            boxes = self.ocr(*SHOP_BALANCE_BOX) or []
            value = pick_top_right_balance(boxes, self.width, self.height)
            if value is None:
                return False
            result.append(value)
            return True

        found = self.wait_until(
            read,
            time_out=timeout,
            raise_if_not_found=False,
            settle_time=0.15,
        )
        return result[-1] if found and result else None

    def _grid_crop(self):
        frame = self.frame
        if frame is None or getattr(frame, "ndim", 0) < 2:
            return None
        box = self.box_of_screen(*SHOP_GRID_BOX, name="shop_grid")
        return box.crop_frame(frame)

    def _scroll_to_top(self) -> None:
        self.log_info("滚回商店列表顶部")
        for _ in range(SHOP_TOP_RESET_MAX):
            prev = self._grid_crop()
            self.scroll_relative(*SHOP_SCROLL_POS, SHOP_SCROLL_TOP_STEP)
            self.sleep(0.25)
            self.next_frame()
            cur = self._grid_crop()
            if frames_similar(prev, cur):
                break
        self.sleep(0.2)

    def _scroll_grid_down(self) -> bool:
        prev = self._grid_crop()
        self.scroll_relative(*SHOP_SCROLL_POS, SHOP_SCROLL_DOWN_STEP)
        self.sleep(0.45)
        self.next_frame()
        cur = self._grid_crop()
        return not frames_similar(prev, cur)

    def _scan_visible_cards(self) -> list[ShopCard]:
        self.next_frame()
        boxes = self.ocr(*SHOP_GRID_BOX) or []
        cards = list(extract_grid_cards(boxes, self.width, self.height))
        bars = detect_price_bars(self.frame)
        if not bars:
            return cards
        if not cards:
            return [ShopCard(None, None, cx, cy, "", None, cx, cy) for cx, cy in bars]

        # OCR 只识别到部分卡片时, 未被匹配的价格条仍作为无名候选项补充
        unmatched = list(bars)
        for card in cards:
            for pos in unmatched:
                if abs(pos[0] - card.center_x) <= 0.06 and abs(pos[1] - card.center_y) <= 0.12:
                    unmatched.remove(pos)
                    break
        for cx, cy in unmatched:
            cards.append(ShopCard(None, None, cx, cy, "", None, cx, cy))
        cards.sort(key=lambda c: (round(c.center_y, 2), c.center_x))
        return cards

    @staticmethod
    def _card_key(card: ShopCard) -> str:
        if card.name:
            return card.name
        return f"pos({card.center_x:.2f},{card.center_y:.2f})"

    def _pick_next_card(
        self,
        cards: Sequence[ShopCard],
        *,
        balance: int,
        skip_keywords: Sequence[str],
        skipped_prices: dict[str, int | None],
        fail_counts: dict[str, int],
        attempted: set[str] | None = None,
    ) -> ShopCard | None:
        for card in cards:
            key = self._card_key(card)
            if attempted and key in attempted:
                continue
            if not card.name:
                # 无名卡片的位置键会随滚动指向别的商品, 只用于本屏定位, 不参与跨轮跳过
                return card
            if should_skip_item(card.name, skip_keywords):
                continue
            if fail_counts.get(key, 0) >= self.MAX_ITEM_RETRIES:
                continue
            if key in skipped_prices:
                known_price = skipped_prices[key]
                if known_price is None or balance < known_price:
                    continue
            return card
        return None

    def _buy_card(
        self,
        card: ShopCard,
        *,
        balance: int,
        skip_keywords: Sequence[str],
        skipped_prices: dict[str, int | None],
        fail_counts: dict[str, int],
    ) -> str | None:
        key = self._card_key(card)
        self.operate_click(card.click_x, card.click_y, after_sleep=0.5)
        if not self._wait_buy_dialog():
            fail_counts[key] = fail_counts.get(key, 0) + 1
            self.log_warning(
                f"点击 {key} 后未弹出购买窗口 ({fail_counts[key]}/{self.MAX_ITEM_RETRIES})"
            )
            if self._has_reward_popup():
                self._close_reward_popup()
            return None

        info = self._read_dialog_info()
        reliable_name = info.name or card.name
        if not reliable_name and skip_keywords:
            self.log_warning(f"无法识别商品名称且已启用跳过规则, 安全跳过 {key}")
            if self._is_buy_dialog_open():
                self._close_buy_dialog()
            return None
        item_name = reliable_name or key
        if should_skip_item(item_name, skip_keywords):
            self.log_info(f"按关键字跳过商品: {item_name}")
            skipped_prices[item_name] = None
            self._close_buy_dialog()
            return None

        cur_balance = info.balance if info.balance is not None else balance
        unit_price = info.total_cost if info.total_cost is not None else card.price
        stock_left = info.stock_left if info.stock_left is not None else card.stock_left

        if stock_left is not None and stock_left <= 0:
            self.log_info(f"商品 {item_name} 已无剩余库存, 跳过")
            skipped_prices[key] = None
            skipped_prices[item_name] = None
            self._close_buy_dialog()
            return None

        if unit_price is not None and cur_balance < unit_price:
            self.log_info(f"跳过 {item_name}: 单价 {unit_price} > 当前余额 {cur_balance}")
            skipped_prices[key] = unit_price
            skipped_prices[item_name] = unit_price
            self._close_buy_dialog()
            return None

        target_qty = compute_max_affordable_qty(cur_balance, unit_price, stock_left)
        if target_qty == 0:
            self.log_info(f"跳过 {item_name}: 余额 {cur_balance} 不足")
            skipped_prices[key] = unit_price
            skipped_prices[item_name] = unit_price
            self._close_buy_dialog()
            return None

        if not self._set_dialog_max_quantity(card, target_qty, cur_balance, unit_price):
            fail_counts[key] = fail_counts.get(key, 0) + 1
            self.log_warning(f"调整 {item_name} 购买数量超过可用余额, 安全取消")
            if self._is_buy_dialog_open():
                self._close_buy_dialog()
            return None

        final_info = self._read_dialog_info()
        final_qty = final_info.quantity or target_qty or 1
        final_cost = final_info.total_cost
        if final_cost is None and unit_price is not None and final_info.quantity:
            final_cost = unit_price * final_info.quantity
        if final_cost is None:
            self.log_warning(f"{item_name} 无法确认最终总价, 安全取消")
            self._close_buy_dialog()
            return None
        if final_cost > cur_balance:
            self.log_warning(
                f"{item_name} 最终总价 {final_cost} 超过余额 {cur_balance}, 安全取消"
            )
            skipped_prices[key] = unit_price
            skipped_prices[item_name] = unit_price
            self._close_buy_dialog()
            return None

        self.log_info(
            f"兑换 {item_name} x{final_qty}"
            + (f" (总价 {final_cost}, 余额 {cur_balance})" if final_cost is not None else "")
        )
        self._click_buy_button()
        self.wait_click_confirm(
            range=SHOP_CONFIRM_BOX,
            time_out=0.8,
            raise_if_not_found=False,
        )

        if self._wait_reward_popup():
            self._close_reward_popup()
            return f"{item_name}x{final_qty}"

        state = self._purchase_state(cur_balance)
        if state == "not_charged":
            self.log_info(f"兑换 {item_name} 后未扣款, 视为余额不足或购买被拒, 跳过")
            if reliable_name:
                skipped_prices[item_name] = unit_price
            fail_counts[key] = fail_counts.get(key, 0) + 1
            self._close_buy_dialog()
            return None
        if state == "charged":
            self.log_warning(f"兑换 {item_name} 未检测到获得物品弹窗, 但余额已下降, 按成功计")
            return f"{item_name}x{final_qty}"

        fail_counts[key] = fail_counts.get(key, 0) + 1
        self.log_warning(f"兑换 {item_name} 后未检测到获得物品弹窗且余额无法确认")
        if self._is_buy_dialog_open():
            self._close_buy_dialog()
        return None

    def _set_dialog_max_quantity(
        self,
        card: ShopCard,
        target_qty: int | None,
        balance: int | None,
        unit_price: int | None,
    ) -> bool:
        """优先点击 ^^ 一键拉满; 若未自动按余额钳制则选更少点击数回退调节."""
        if target_qty == 1:
            return True

        max_btn = self.find_one(Labels.buy_max)
        if max_btn is not None:
            self.operate_click(max_btn, after_sleep=0.45)
        else:
            self.operate_click(*SHOP_BUY_MAX_POS, after_sleep=0.45)

        self.next_frame()
        after_info = self._read_dialog_info()
        if (
            balance is None
            or after_info.total_cost is None
            or after_info.total_cost <= balance
        ):
            return True

        if target_qty is None or target_qty <= 0 or unit_price is None or unit_price <= 0:
            return False

        cur_qty = after_info.quantity
        if cur_qty is not None and cur_qty > target_qty:
            diff = cur_qty - target_qty
            if diff <= self.MAX_STEP_CLICKS and diff <= target_qty - 1:
                for _ in range(diff):
                    self.operate_click(*SHOP_MINUS_POS, after_sleep=0.15)
                self.sleep(0.25)
                self.next_frame()
                checked = self._read_dialog_info()
                return checked.total_cost is not None and checked.total_cost <= balance

        if target_qty - 1 <= self.MAX_STEP_CLICKS:
            if not self._close_buy_dialog():
                self.log_warning("购买弹窗未能关闭, 放弃本次数量调整")
                return False
            self.operate_click(card.click_x, card.click_y, after_sleep=0.5)
            if not self._wait_buy_dialog():
                return False
            for _ in range(target_qty - 1):
                self.operate_click(*SHOP_PLUS_POS, after_sleep=0.15)
            self.sleep(0.25)
            self.next_frame()
            checked = self._read_dialog_info()
            return checked.total_cost is not None and checked.total_cost <= balance

        return False

    def _is_buy_dialog_open(self) -> bool:
        if self.find_one(Labels.buy_max) is not None:
            return True
        title_boxes = self.ocr(*SHOP_DIALOG_TITLE_BOX) or []
        return any(RE_DIALOG_TITLE.search(getattr(b, "name", "") or "") for b in title_boxes)

    def _wait_buy_dialog(self) -> bool:
        found = self.wait_until(
            self._is_buy_dialog_open,
            time_out=self.DIALOG_TIMEOUT,
            raise_if_not_found=False,
            settle_time=0.2,
        )
        return bool(found)

    def _read_dialog_info(self) -> DialogInfo:
        self.next_frame()
        name_boxes = self.ocr(*SHOP_DIALOG_NAME_BOX) or []
        stock_boxes = self.ocr(*SHOP_DIALOG_STOCK_BOX) or []
        qty_boxes = self.ocr(*SHOP_DIALOG_QTY_BOX) or []
        cost_boxes = self.ocr(*SHOP_DIALOG_COST_BOX) or []
        bal_boxes = self.ocr(*SHOP_BALANCE_BOX) or []

        name = "".join((getattr(b, "name", "") or "").strip() for b in name_boxes).strip()
        stock_text = "".join((getattr(b, "name", "") or "").strip() for b in stock_boxes)
        stock = parse_stock_ratio(stock_text)
        qty = parse_shop_number("".join((getattr(b, "name", "") or "") for b in qty_boxes))
        cost = parse_shop_number("".join((getattr(b, "name", "") or "") for b in cost_boxes))
        bal = pick_top_right_balance(bal_boxes, self.width, self.height)

        return DialogInfo(
            name=name,
            stock_left=stock[0] if stock else None,
            stock_total=stock[1] if stock else None,
            quantity=qty,
            total_cost=cost,
            balance=bal,
        )

    def _click_buy_button(self) -> None:
        self.operate_click(*SHOP_BUY_POS, after_sleep=0.8)
        self.next_frame()
        if not self._is_buy_dialog_open() or self._has_reward_popup():
            return

        # 兜底: 固定坐标未生效时按当前客户端文案定位购买按钮, 见 auto-shop-exchange-notes 5
        boxes = self.ocr(*SHOP_BUY_BOX) or []
        for box in boxes:
            if RE_DIALOG_TITLE.search(getattr(box, "name", "") or ""):
                self.operate_click(box, after_sleep=0.8)
                return

    def _close_buy_dialog(self) -> bool:
        if not self._is_buy_dialog_open():
            return True
        self.operate_click(*SHOP_CANCEL_POS, after_sleep=0.4)
        self.next_frame()
        if self.wait_until(
            lambda: not self._is_buy_dialog_open(),
            time_out=1.5,
            raise_if_not_found=False,
            settle_time=0.1,
        ):
            return True

        # 兜底: 固定坐标未关闭弹窗时按当前客户端文案定位取消按钮, 见 auto-shop-exchange-notes 5
        boxes = self.ocr(*SHOP_CANCEL_BOX) or []
        for box in boxes:
            if "取消" in (getattr(box, "name", "") or ""):
                self.operate_click(box, after_sleep=0.4)
                return not self._is_buy_dialog_open()
        self.operate_click(*SHOP_CANCEL_POS, after_sleep=0.4)
        if self._is_buy_dialog_open():
            self.send_key("esc", after_sleep=0.4)
        return not self._is_buy_dialog_open()

    def _has_reward_popup(self) -> bool:
        reward_box = self.box_of_screen(*SHOP_REWARD_TEMPLATE_BOX, name="shop_reward_popup")
        if self.find_one(Labels.reward_popup, box=reward_box) is not None:
            return True
        boxes = self.ocr(*SHOP_REWARD_OCR_BOX) or []
        return any(RE_REWARD_TEXT.search(getattr(b, "name", "") or "") for b in boxes)

    def _wait_reward_popup(self) -> bool:
        found = self.wait_until(
            self._has_reward_popup,
            time_out=self.REWARD_TIMEOUT,
            raise_if_not_found=False,
            settle_time=0.2,
        )
        return bool(found)

    def _close_reward_popup(self) -> None:
        timer = self.clock.timer(timeout=4.0)
        while not timer.expired():
            self.operate_click(*SHOP_REWARD_CLOSE_POS, after_sleep=0.45)
            self.next_frame()
            if not self._has_reward_popup():
                return
        self.send_key("esc", after_sleep=0.4)

    def _purchase_state(self, balance_before: int | None) -> str:
        """奖励弹窗缺失时用余额变化判断结果, 语言无关: charged / not_charged / unknown."""
        if balance_before is not None:
            after = self._read_balance(timeout=1.5)
            if after is not None:
                return "not_charged" if after >= balance_before else "charged"
        return "not_charged" if self._has_insufficient_hint() else "unknown"

    def _purchase_not_charged(self, balance_before: int | None) -> bool:
        """兼容旧调用: 仅在确认未扣款时为 True."""
        return self._purchase_state(balance_before) == "not_charged"

    def _has_insufficient_hint(self) -> bool:
        boxes = self.ocr(0.30, 0.10, 0.70, 0.85) or []
        return any(RE_INSUFFICIENT_FUNDS.search(getattr(b, "name", "") or "") for b in boxes)


Task = AutoShopExchangeTask
