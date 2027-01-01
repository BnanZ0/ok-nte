"""自动倒带投币任务: 自动进入倒带投币机, 选定难度并投币, 跳过动画后按词条权重上锁或弃用."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum

import cv2 as cv
import numpy as np
from ok import Box, TaskDisabledException

from src.Labels import Labels
from src.tasks.BaseNTETask import BaseNTETask
from src.tasks.NTEOneTimeTask import NTEOneTimeTask
from src.ui.icons import task_icon

# ── 屏幕区域与相对坐标 (1920x1080 实机标定, 见 auto-rewind-coin-notes) ──
CHAR_LEFT_MENU_BOX = (0.01, 0.18, 0.14, 0.72)
CHAR_REWIND_BOX = (0.01, 0.84, 0.12, 0.97)
CHAR_REWIND_POS = (0.056, 0.895)
CHAR_EMPTY_CURTAIN_POS = (0.075, 0.403)
ESC_MENU_REGION = (0.50, 0.15, 0.99, 0.95)

ARCADE_BALANCE_BOX = (0.650, 0.068, 0.725, 0.125)
ARCADE_DIFFICULTY_BOX = (0.20, 0.86, 0.80, 0.95)
ARCADE_MODE_BOX = (0.22, 0.45, 0.78, 0.65)
ARCADE_WELCOME_BOX = (0.35, 0.50, 0.65, 0.64)
ARCADE_COIN1_COST_BOX = (0.22, 0.77, 0.41, 0.85)
ARCADE_COIN10_COST_BOX = (0.58, 0.77, 0.78, 0.85)
ARCADE_POPUP_BOX = (0.28, 0.30, 0.72, 0.75)

ARCADE_COIN1_POS = (0.316, 0.710)
ARCADE_COIN10_POS = (0.684, 0.710)
ARCADE_RANDOM_POS = (0.375, 0.500)
ARCADE_RANDOM_LABEL_BOX = (0.320, 0.525, 0.430, 0.585)
ARCADE_CUSTOM_LABEL_BOX = (0.580, 0.495, 0.685, 0.550)

DIFFICULTY_LOW = "初级难度"
DIFFICULTY_MID = "中级难度"
DIFFICULTY_HIGH = "高级难度"
DIFFICULTY_OPTIONS = (DIFFICULTY_HIGH, DIFFICULTY_MID, DIFFICULTY_LOW)

DIFFICULTY_POS: dict[str, tuple[float, float]] = {
    DIFFICULTY_LOW: (0.3026, 0.9019),
    DIFFICULTY_MID: (0.4995, 0.9009),
    DIFFICULTY_HIGH: (0.6953, 0.9009),
}
DIFFICULTY_CHECK_BOXES: dict[str, tuple[float, float, float, float]] = {
    DIFFICULTY_LOW: (0.21, 0.875, 0.39, 0.93),
    DIFFICULTY_MID: (0.41, 0.875, 0.59, 0.93),
    DIFFICULTY_HIGH: (0.61, 0.875, 0.79, 0.93),
}

PULL_MODE_10 = "投币10次"
PULL_MODE_1 = "投币1次"
PULL_MODE_OPTIONS = (PULL_MODE_10, PULL_MODE_1)

PLAY_MODE_RANDOM = "随机选择"
PLAY_MODE_KEEP = "保持当前"
PLAY_MODE_OPTIONS = (PLAY_MODE_RANDOM, PLAY_MODE_KEEP)

DEFAULT_PULL_COSTS: dict[str, dict[str, int]] = {
    DIFFICULTY_HIGH: {PULL_MODE_1: 60, PULL_MODE_10: 600},
    DIFFICULTY_MID: {PULL_MODE_1: 60, PULL_MODE_10: 600},
    DIFFICULTY_LOW: {PULL_MODE_1: 80, PULL_MODE_10: 800},
}

SKIP_DETECT_BOX = (0.93, 0.02, 0.98, 0.08)
# 倒带跳过图标: 单个右向箭头和终止竖条, 四周留出背景以区分纯白块.
REWIND_SKIP_MASK = np.zeros((24, 24), np.uint8)
cv.fillConvexPoly(
    REWIND_SKIP_MASK, np.array([(2, 2), (5, 2), (18, 10), (18, 13), (5, 21), (2, 21)]), 255
)
REWIND_SKIP_MASK[2:22, 17:22] = 255

SETTLE_TITLE_BAR_BOX = (0.31, 0.25, 0.51, 0.32)
SETTLE_CLOSE_TEXT_BOX = (0.35, 0.85, 0.65, 0.94)
SETTLE_CLOSE_POS = (0.50, 0.887)

SETTLE_GRID_BOX = (0.177, 0.35, 0.611, 0.688)
SETTLE_DETAIL_BOX = (0.645, 0.255, 0.845, 0.750)
SETTLE_DRIVE_TITLE_BOX = (0.715, 0.27, 0.783, 0.318)
SETTLE_MAIN_ATTR_BOX = (0.66, 0.42, 0.84, 0.51)
SETTLE_SUB_ATTR_BOX = (0.663, 0.560, 0.795, 0.740)
SETTLE_RARITY_BOX = (0.70, 0.27, 0.77, 0.31)

TEN_COLS_X = (0.2216, 0.3075, 0.3935, 0.4795, 0.5655)
TEN_ROWS_Y = (0.4292, 0.6092)
SLOT_HALF_W = 0.041
SLOT_HALF_H = 0.073
SINGLE_SLOT_CENTER = (0.395, 0.528)

TRASH_BTN_POS = (0.7941, 0.2896)
LOCK_BTN_POS = (0.8204, 0.2872)
TRASH_INNER_BOX = (0.788, 0.281, 0.801, 0.298)
LOCK_INNER_BOX = (0.814, 0.279, 0.827, 0.296)

SCAN_ORDER_SNAKE = "蛇形(上左到右/下右到左)"
SCAN_ORDER_ROW = "逐行(从左到右)"
SCAN_ORDER_OPTIONS = (SCAN_ORDER_SNAKE, SCAN_ORDER_ROW)

ACTION_MODE_BOTH = "上锁出货并弃用低质"
ACTION_MODE_LOCK_ONLY = "仅上锁出货"
ACTION_MODE_DISCARD_ONLY = "仅弃用低质"
ACTION_MODE_NONE = "全部不操作(仅记录)"
ACTION_MODE_OPTIONS = (
    ACTION_MODE_BOTH,
    ACTION_MODE_LOCK_ONLY,
    ACTION_MODE_DISCARD_ONLY,
    ACTION_MODE_NONE,
)

STRATEGY_DPS_GENERAL = "输出通用"
STRATEGY_HEURISTIC = "源码启发式(NTE-Tuner)"
STRATEGY_CRIT_STRICT = "双暴优先(严格)"
STRATEGY_SUPPORT_FUNC = "功能辅助(环合/侵陷)"
STRATEGY_HP_HEALER = "生命/奶妈"
STRATEGY_DEF = "防御向"
STRATEGY_CUSTOM = "自定义权重"
STRATEGY_OPTIONS = (
    STRATEGY_DPS_GENERAL,
    STRATEGY_HEURISTIC,
    STRATEGY_CRIT_STRICT,
    STRATEGY_SUPPORT_FUNC,
    STRATEGY_HP_HEALER,
    STRATEGY_DEF,
    STRATEGY_CUSTOM,
)

RE_NUMBER = re.compile(r"(\d[\d,]*)")
RE_STRICT_NUMBER = re.compile(r"^\d[\d,]*$")
RE_DRIVE_SUB_NOISE = re.compile(r"\+(?:5|10|15|20)$")
RE_PERCENT = re.compile(r"(\d+(?:\.\d+)?)%")
RE_FLOAT = re.compile(r"(\d+(?:\.\d+)?)")
RE_STORAGE_FULL = re.compile(
    r"(?:已|背包|仓库|倉庫|容量)[满滿]|上限|(?:空[间間]|容量)不足"
    r"|\b(?:inventory|storage|backpack|bag)\s+(?:is\s+)?full\b"
    r"|\b(?:not enough|insufficient|no(?: more)?)\s+(?:storage\s+)?space\b",
    re.IGNORECASE,
)
RE_CONFIRM_DIALOG = re.compile(r"确[认定]|確[認定]|取消|\b(?:confirm|cancel|OK)\b", re.IGNORECASE)
RE_SETTLE_TITLE = re.compile(r"倒\s*带\s*获\s*得")
RE_SETTLE_CLOSE = re.compile(r"空\s*白|关\s*闭")


class SubStatType(str, Enum):
    """驱动块副词条标准类型."""

    CRIT_RATE = "暴击率"
    DMG_BONUS = "伤害增加"
    CRIT_DMG = "暴击伤害"
    ATK_PCT = "攻击力%"
    ATK_FLAT = "固定攻击力"
    HP_PCT = "生命值%"
    HP_FLAT = "固定生命值"
    DEF_PCT = "防御力%"
    DEF_FLAT = "固定防御力"
    RING_STRENGTH = "环合强度"
    RUPTURE_STRENGTH = "侵陷强度"


class DecisionAction(str, Enum):
    """单个驱动块的最终处理决策."""

    LOCK = "上锁"
    DISCARD = "弃用"
    KEEP = "不操作"
    UNCERTAIN = "存疑跳过"


@dataclass(frozen=True)
class SubStat:
    """单条已解析的驱动块副词条."""

    stat_type: SubStatType
    value: float
    is_percent: bool
    raw_text: str = ""


@dataclass(frozen=True)
class DriveBlockInfo:
    """单个驱动块的完整识别信息."""

    slot_index: int
    drive_type: str = ""
    rarity: str = ""
    main_atk: int | None = None
    main_hp: int | None = None
    substats: tuple[SubStat, ...] = ()


@dataclass(frozen=True)
class EvaluationResult:
    """驱动块评分与决策结果."""

    score: float
    action: DecisionAction
    stat_scores: tuple[tuple[SubStatType, float], ...]
    reason: str = ""


PRESET_WEIGHTS: dict[str, dict[SubStatType, float]] = {
    STRATEGY_DPS_GENERAL: {
        SubStatType.CRIT_RATE: 35.0,
        SubStatType.DMG_BONUS: 30.0,
        SubStatType.CRIT_DMG: 28.0,
        SubStatType.ATK_PCT: 20.0,
        SubStatType.ATK_FLAT: 10.0,
    },
    STRATEGY_HEURISTIC: {
        SubStatType.CRIT_RATE: 36.0,
        SubStatType.ATK_PCT: 30.0,
        SubStatType.DMG_BONUS: 24.0,
        SubStatType.CRIT_DMG: 24.0,
        SubStatType.ATK_FLAT: 16.0,
    },
    STRATEGY_CRIT_STRICT: {
        SubStatType.CRIT_RATE: 35.0,
        SubStatType.CRIT_DMG: 32.0,
        SubStatType.DMG_BONUS: 25.0,
        SubStatType.ATK_PCT: 12.0,
        SubStatType.ATK_FLAT: 5.0,
    },
    STRATEGY_SUPPORT_FUNC: {
        SubStatType.RING_STRENGTH: 35.0,
        SubStatType.RUPTURE_STRENGTH: 35.0,
        SubStatType.CRIT_RATE: 15.0,
        SubStatType.HP_PCT: 15.0,
        SubStatType.DEF_PCT: 10.0,
    },
    STRATEGY_HP_HEALER: {
        SubStatType.HP_PCT: 35.0,
        SubStatType.HP_FLAT: 25.0,
        SubStatType.CRIT_RATE: 15.0,
        SubStatType.RING_STRENGTH: 15.0,
        SubStatType.DEF_PCT: 10.0,
    },
    STRATEGY_DEF: {
        SubStatType.DEF_PCT: 35.0,
        SubStatType.DEF_FLAT: 25.0,
        SubStatType.HP_PCT: 20.0,
        SubStatType.CRIT_RATE: 15.0,
        SubStatType.CRIT_DMG: 10.0,
    },
}

_CUSTOM_STAT_ALIASES: dict[str, SubStatType] = {
    "暴击率": SubStatType.CRIT_RATE,
    "暴击": SubStatType.CRIT_RATE,
    "暴率": SubStatType.CRIT_RATE,
    "伤害增加": SubStatType.DMG_BONUS,
    "通用伤害增强": SubStatType.DMG_BONUS,
    "通用增伤": SubStatType.DMG_BONUS,
    "增伤": SubStatType.DMG_BONUS,
    "伤害加成": SubStatType.DMG_BONUS,
    "暴击伤害": SubStatType.CRIT_DMG,
    "暴伤": SubStatType.CRIT_DMG,
    "攻击力%": SubStatType.ATK_PCT,
    "攻击%": SubStatType.ATK_PCT,
    "攻击百分比": SubStatType.ATK_PCT,
    "攻击力百分比": SubStatType.ATK_PCT,
    "固定攻击力": SubStatType.ATK_FLAT,
    "固定攻击": SubStatType.ATK_FLAT,
    "小攻击": SubStatType.ATK_FLAT,
    "生命值%": SubStatType.HP_PCT,
    "生命%": SubStatType.HP_PCT,
    "生命百分比": SubStatType.HP_PCT,
    "生命值百分比": SubStatType.HP_PCT,
    "固定生命值": SubStatType.HP_FLAT,
    "固定生命": SubStatType.HP_FLAT,
    "小生命": SubStatType.HP_FLAT,
    "防御力%": SubStatType.DEF_PCT,
    "防御%": SubStatType.DEF_PCT,
    "防御百分比": SubStatType.DEF_PCT,
    "防御力百分比": SubStatType.DEF_PCT,
    "固定防御力": SubStatType.DEF_FLAT,
    "固定防御": SubStatType.DEF_FLAT,
    "小防御": SubStatType.DEF_FLAT,
    "环合强度": SubStatType.RING_STRENGTH,
    "环合": SubStatType.RING_STRENGTH,
    "侵陷强度": SubStatType.RUPTURE_STRENGTH,
    "倾陷强度": SubStatType.RUPTURE_STRENGTH,
    "侵陷": SubStatType.RUPTURE_STRENGTH,
    "倾陷": SubStatType.RUPTURE_STRENGTH,
}


def parse_coin_number(text: str | None, *, strict_digits: bool = False) -> int | None:
    """解析带千分位的代币余额或投币消耗整数, 无效时返回 None."""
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


def pick_balance_from_ocr(
    ocr_boxes: Sequence[Box] | None,
    width: int,
    height: int,
    *,
    balance_box: tuple[float, float, float, float] = ARCADE_BALANCE_BOX,
    min_confidence: float = 0.80,
) -> int | None:
    """从右上角代币区选出最靠右的有效整数余额, 支持返回 0."""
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
        value = parse_coin_number(getattr(box, "name", ""), strict_digits=True)
        if value is not None:
            candidates.append((cx, value))
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0])
    return candidates[-1][1]


def parse_pull_cost(
    ocr_boxes: Sequence[Box] | None,
    *,
    pull_mode: str,
    difficulty: str,
) -> int:
    """从投币按钮下方的费用 OCR 解析消耗代币数, 失败时回退到当前难度的默认值."""
    fallback = DEFAULT_PULL_COSTS.get(difficulty, DEFAULT_PULL_COSTS[DIFFICULTY_HIGH]).get(
        pull_mode, 600 if pull_mode == PULL_MODE_10 else 60
    )
    if not ocr_boxes:
        return fallback
    joined = " ".join((getattr(b, "name", "") or "").strip() for b in ocr_boxes)
    match = re.search(r"[×xX*]?\s{0,3}(\d{2,4})", joined)
    if match:
        try:
            val = int(match.group(1))
            if 10 <= val <= 5000:
                return val
        except ValueError:
            pass
    return fallback


def parse_drive_type(
    title_text: str | None,
    main_atk: int | None = None,
    main_hp: int | None = None,
) -> str:
    """解析驱动块型号('2型'/'3型'/'4型'), 优先用主属性数值交叉校准以抵抗罗马数字 OCR 误识."""
    # 10 和 134 跨型号重叠, 两者同时命中时优先 3 型.
    for name, attacks, health in (
        ("2型", (5, 6, 8), (67, 90, 112)),
        ("3型", (7, 10, 12), (101, 134, 168)),
        ("4型", (10, 13, 16), (134, 179, 224)),
    ):
        if main_hp in health and (main_atk is None or main_atk in attacks):
            return name
        if main_hp is None and main_atk in attacks and name != "4型":
            return name
    if main_atk is not None and main_hp is not None:
        return ""

    raw = (title_text or "").upper().replace(" ", "")
    if any(tok in raw for tok in ("IV", "Ⅳ", "4型", "LV")):
        return "4型"
    if any(tok in raw for tok in ("III", "Ⅲ", "IⅢ", "ⅢI", "3型")):
        return "3型"
    if any(tok in raw for tok in ("II", "Ⅱ", "ⅡI", "IⅡ", "2型")):
        return "2型"
    return ""


def _attribute_text(image: np.ndarray) -> np.ndarray:
    """保留灰白文字, 抑制红蓝调试标注."""
    return cv.cvtColor(image[:, :, 1], cv.COLOR_GRAY2BGR)


def parse_main_attributes(ocr_boxes: Sequence[Box] | None) -> tuple[int | None, int | None]:
    """标签与数值可能分框且顺序不定, 只关联右侧同行的数字."""
    boxes = ocr_boxes or ()
    atk = hp = None
    for box in boxes:
        text = box.name.replace(" ", "").upper().replace("攻擊", "攻击")
        label = re.search(r"攻击力|ATK|生命值|HP", text)
        if not label:
            continue
        value = parse_coin_number(text[label.end():])
        if value is None:
            numbers = [
                number
                for other in boxes
                if other.x > box.x
                and box.y < other.y + other.height / 2 < box.y + box.height
                and (number := parse_coin_number(other.name, strict_digits=True)) is not None
            ]
            if len(numbers) == 1:
                value = numbers[0]
        if value is not None:
            if label.group() in ("攻击力", "ATK"):
                atk = value
            else:
                hp = value
    return atk, hp


def parse_substat_line(text: str | None) -> SubStat | None:
    """解析单条驱动块副词条文本, 归一化别名并剥离尾部误粘连的强化等级(+5..+20)."""
    if not text:
        return None
    cleaned = text.replace(" ", "").replace("％", "%").strip()
    stripped = RE_DRIVE_SUB_NOISE.sub("", cleaned).strip()
    # 仅当剥离后仍有数值时才视为强化等级后缀, 避免吞掉唯一数值(如 ATK+20)
    if stripped != cleaned and RE_FLOAT.search(stripped):
        cleaned = stripped
    if not cleaned:
        return None

    # 统一繁体/错别字口径
    normalized = (
        cleaned.replace("傾", "倾")
        .replace("傾陷", "侵陷")
        .replace("倾陷", "侵陷")
        .replace("暴擊", "暴击")
        .replace("傷害", "伤害")
        .replace("攻擊", "攻击")
        .replace("防禦", "防御")
        .replace("環合", "环合")
    )

    pct_match = RE_PERCENT.search(normalized)
    is_percent = pct_match is not None or ("提升" in normalized and "%" in normalized)
    num_match = pct_match or RE_FLOAT.search(normalized)
    if not num_match:
        return None
    try:
        value = float(num_match.group(1))
    except ValueError:
        return None

    stat_type: SubStatType | None = None
    upper = normalized.upper()
    if "暴击率" in normalized or "CRITRATE" in upper:
        stat_type = SubStatType.CRIT_RATE
        is_percent = True
    elif "暴击伤害" in normalized or "CRITDMG" in upper:
        stat_type = SubStatType.CRIT_DMG
        is_percent = True
    elif (
        "伤害增加" in normalized
        or "伤害增强" in normalized
        or "伤害提升" in normalized
        or "DMG" in upper
    ):
        stat_type = SubStatType.DMG_BONUS
        is_percent = True
    elif "环合" in normalized or "CYCLEINTENSITY" in upper:
        stat_type = SubStatType.RING_STRENGTH
        is_percent = False
    elif "侵陷" in normalized or "BREAKINTENSITY" in upper:
        stat_type = SubStatType.RUPTURE_STRENGTH
        is_percent = False
    elif "攻击" in normalized or "ATK" in upper:
        stat_type = SubStatType.ATK_PCT if is_percent else SubStatType.ATK_FLAT
    elif "生命" in normalized or "HP" in upper:
        stat_type = SubStatType.HP_PCT if is_percent else SubStatType.HP_FLAT
    elif "防御" in normalized or "DEF" in upper:
        stat_type = SubStatType.DEF_PCT if is_percent else SubStatType.DEF_FLAT

    if stat_type is None:
        return None

    return SubStat(
        stat_type=stat_type,
        value=value,
        is_percent=is_percent,
        raw_text=cleaned,
    )


def parse_substats_from_ocr(
    ocr_boxes: Sequence[Box] | None,
    width: int,
    height: int,
    *,
    substat_box: tuple[float, float, float, float] = SETTLE_SUB_ATTR_BOX,
    row_tolerance: float = 0.022,
) -> tuple[SubStat, ...]:
    """把副属性框内的 OCR 框按行聚类合并并解析为最多 4 条不重复副词条."""
    if not ocr_boxes or width <= 0 or height <= 0:
        return ()
    sx1, sy1, sx2, sy2 = substat_box
    items: list[tuple[float, float, str]] = []
    for box in ocr_boxes:
        text = (getattr(box, "name", "") or "").strip()
        if not text:
            continue
        _, _, _, _, cx, cy = _norm_box_rect(box, width, height)
        if not (sx1 <= cx <= sx2 and sy1 <= cy <= sy2):
            continue
        items.append((cy, cx, text))

    if not items:
        return ()

    items.sort(key=lambda it: (it[0], it[1]))
    rows: list[list[tuple[float, float, str]]] = []
    for item in items:
        if not rows:
            rows.append([item])
            continue
        avg_y = sum(r[0] for r in rows[-1]) / len(rows[-1])
        if abs(item[0] - avg_y) <= row_tolerance:
            rows[-1].append(item)
        else:
            rows.append([item])

    parsed: list[SubStat] = []
    seen_types: set[SubStatType] = set()
    for row in rows:
        row.sort(key=lambda r: r[1])
        line_text = "".join(r[2] for r in row)
        sub = parse_substat_line(line_text)
        if sub is not None and sub.stat_type not in seen_types:
            seen_types.add(sub.stat_type)
            parsed.append(sub)
        if len(parsed) >= 4:
            break
    return tuple(parsed)


def parse_custom_weights(raw: str | None) -> dict[SubStatType, float]:
    """解析形如 '暴击率:35,伤害增加:30,暴击伤害:28' 的自定义词条权重文本."""
    if not raw:
        return {}
    weights: dict[SubStatType, float] = {}
    tokens = re.split(r"[,;\uff0c\uff1b\n]+", raw)
    for token in tokens:
        part = token.strip()
        if not part:
            continue
        normalized_part = part.replace("\uff1a", ":")
        if ":" in normalized_part:
            name_str, val_str = normalized_part.split(":", 1)
        else:
            eq_match = re.match(r"^([^=]+?)\s*=\s*(-?\d+(?:\.\d+)?)$", normalized_part)
            if not eq_match:
                continue
            name_str, val_str = eq_match.group(1), eq_match.group(2)

        key = name_str.strip().replace(" ", "")
        stat_type = _CUSTOM_STAT_ALIASES.get(key)
        if stat_type is None:
            for alias, mapped in _CUSTOM_STAT_ALIASES.items():
                if alias == key:
                    stat_type = mapped
                    break
        if stat_type is None:
            continue
        try:
            weight = float(val_str.strip())
        except ValueError:
            continue
        weights[stat_type] = weight
    return weights


def resolve_weights(strategy: str, custom_raw: str | None) -> tuple[dict[SubStatType, float], bool]:
    """返回指定策略的权重映射及是否使用了兜底策略."""
    if strategy == STRATEGY_CUSTOM:
        parsed = parse_custom_weights(custom_raw)
        if parsed:
            return parsed, False
        return dict(PRESET_WEIGHTS[STRATEGY_DPS_GENERAL]), True
    preset = PRESET_WEIGHTS.get(strategy)
    if preset is None:
        return dict(PRESET_WEIGHTS[STRATEGY_DPS_GENERAL]), True
    return dict(preset), False


def build_scan_order(slot_count: int, order_mode: str) -> list[int]:
    """生成驱动块格子的遍历索引序列; 十连默认上左到右(0..4)再下右到左(9..5)."""
    if slot_count <= 1:
        return [0] if slot_count == 1 else []
    if slot_count == 10 and order_mode == SCAN_ORDER_SNAKE:
        return [0, 1, 2, 3, 4, 9, 8, 7, 6, 5]
    return list(range(slot_count))


def evaluate_drive_block(
    info: DriveBlockInfo,
    *,
    weights: dict[SubStatType, float],
    action_mode: str = ACTION_MODE_BOTH,
    lock_threshold: float = 60.0,
    discard_threshold: float = 40.0,
) -> EvaluationResult:
    """按归一化词条权重计算驱动块总分, 并结合动作模式与安全阈值给出决策."""
    eff_discard = min(float(discard_threshold), float(lock_threshold))
    eff_lock = float(lock_threshold)

    stat_scores: list[tuple[SubStatType, float]] = []
    total_score = 0.0
    for sub in info.substats:
        w = float(weights.get(sub.stat_type, 0.0))
        stat_scores.append((sub.stat_type, w))
        total_score += w

    if len(info.substats) < 3:
        return EvaluationResult(
            score=total_score,
            action=DecisionAction.UNCERTAIN,
            stat_scores=tuple(stat_scores),
            reason=f"有效副词条仅 {len(info.substats)} 条(<3), 防误弃跳过",
        )

    if action_mode == ACTION_MODE_NONE:
        return EvaluationResult(
            score=total_score,
            action=DecisionAction.KEEP,
            stat_scores=tuple(stat_scores),
            reason="动作模式为仅记录",
        )

    if total_score >= eff_lock:
        if action_mode in (ACTION_MODE_BOTH, ACTION_MODE_LOCK_ONLY):
            return EvaluationResult(
                score=total_score,
                action=DecisionAction.LOCK,
                stat_scores=tuple(stat_scores),
                reason=f"总分 {total_score:.1f} >= 上锁阈值 {eff_lock:.1f}",
            )
        return EvaluationResult(
            score=total_score,
            action=DecisionAction.KEEP,
            stat_scores=tuple(stat_scores),
            reason=f"总分 {total_score:.1f} 达标但当前模式不执行上锁",
        )

    if total_score < eff_discard:
        max_weight = max((float(w) for w in weights.values()), default=0.0)
        missing = max(0, 4 - len(info.substats))
        if total_score + missing * max_weight >= eff_discard:
            return EvaluationResult(
                score=total_score,
                action=DecisionAction.UNCERTAIN,
                stat_scores=tuple(stat_scores),
                reason=(
                    f"仅读到 {len(info.substats)}/4 条词条, 未读词条可能改变弃用结论, 防误弃跳过"
                ),
            )
        if action_mode in (ACTION_MODE_BOTH, ACTION_MODE_DISCARD_ONLY):
            return EvaluationResult(
                score=total_score,
                action=DecisionAction.DISCARD,
                stat_scores=tuple(stat_scores),
                reason=f"总分 {total_score:.1f} < 弃用阈值 {eff_discard:.1f}",
            )
        return EvaluationResult(
            score=total_score,
            action=DecisionAction.KEEP,
            stat_scores=tuple(stat_scores),
            reason=f"总分 {total_score:.1f} 低于阈值但当前模式不执行弃用",
        )

    return EvaluationResult(
        score=total_score,
        action=DecisionAction.KEEP,
        stat_scores=tuple(stat_scores),
        reason=f"总分 {total_score:.1f} 处于保留区间 [{eff_discard:.1f}, {eff_lock:.1f})",
    )


def slot_rect_for_layout(
    slot_index: int, *, single: bool
) -> tuple[float, float, float, float, float, float]:
    """返回指定槽位中心与边框归一化矩形 (cx, cy, x1, y1, x2, y2)."""
    if single:
        cx, cy = SINGLE_SLOT_CENTER
    else:
        row, col = divmod(slot_index, 5)
        cx = TEN_COLS_X[col]
        cy = TEN_ROWS_Y[row]
    return cx, cy, cx - SLOT_HALF_W, cy - SLOT_HALF_H, cx + SLOT_HALF_W, cy + SLOT_HALF_H


def compute_pink_border_ratio(
    frame: np.ndarray | None,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
) -> float:
    """计算网格槽位外环边框中的粉色选中框像素占比."""
    if frame is None or getattr(frame, "ndim", 0) < 3:
        return 0.0
    h, w = frame.shape[:2]
    px1 = max(0, min(w - 1, int(x1 * w)))
    py1 = max(0, min(h - 1, int(y1 * h)))
    px2 = max(px1 + 1, min(w, int(x2 * w)))
    py2 = max(py1 + 1, min(h, int(y2 * h)))
    crop = frame[py1:py2, px1:px2]
    if crop.size == 0:
        return 0.0
    hsv = cv.cvtColor(crop, cv.COLOR_BGR2HSV)
    pink = (
        (hsv[:, :, 0] >= 150) & (hsv[:, :, 0] <= 176) & (hsv[:, :, 1] > 120) & (hsv[:, :, 2] > 140)
    )
    ring = np.zeros_like(pink, dtype=bool)
    border = max(1, round(min(pink.shape) * 0.025))
    ring[:border, :] = True
    ring[-border:, :] = True
    ring[:, :border] = True
    ring[:, -border:] = True
    return float(pink[ring].mean())


def compute_magenta_tab_ratio(
    frame: np.ndarray | None,
    box_norm: tuple[float, float, float, float],
) -> float:
    """计算难度标签区域内洋红选中背景像素占比."""
    if frame is None or getattr(frame, "ndim", 0) < 3:
        return 0.0
    h, w = frame.shape[:2]
    x1, y1, x2, y2 = box_norm
    px1 = max(0, min(w - 1, int(x1 * w)))
    py1 = max(0, min(h - 1, int(y1 * h)))
    px2 = max(px1 + 1, min(w, int(x2 * w)))
    py2 = max(py1 + 1, min(h, int(y2 * h)))
    crop = frame[py1:py2, px1:px2]
    if crop.size == 0:
        return 0.0
    hsv = cv.cvtColor(crop, cv.COLOR_BGR2HSV)
    mask = (
        (hsv[:, :, 0] >= 155) & (hsv[:, :, 0] <= 178) & (hsv[:, :, 1] > 140) & (hsv[:, :, 2] > 140)
    )
    return float(mask.mean())


def compute_button_active_ratio(
    frame: np.ndarray | None,
    inner_box: tuple[float, float, float, float],
) -> float:
    """计算弃用/上锁按钮圆心区域的亮色像素占比, 用于判定按钮是否已激活."""
    if frame is None or getattr(frame, "ndim", 0) < 3:
        return 0.0
    h, w = frame.shape[:2]
    x1, y1, x2, y2 = inner_box
    px1 = max(0, min(w - 1, int(x1 * w)))
    py1 = max(0, min(h - 1, int(y1 * h)))
    px2 = max(px1 + 1, min(w, int(x2 * w)))
    py2 = max(py1 + 1, min(h, int(y2 * h)))
    crop = frame[py1:py2, px1:px2]
    if crop.size == 0:
        return 0.0
    return float((crop.mean(axis=2) > 120).mean())


def count_nav_icons(
    frame: np.ndarray | None,
    box_norm: tuple[float, float, float, float] = CHAR_LEFT_MENU_BOX,
) -> int:
    """统计左侧导航中的方形图标数量, 用于语言无关的角色页判定."""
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
    edges = cv.Canny(gray, 60, 150)
    edges = cv.dilate(edges, np.ones((2, 2), np.uint8), iterations=1)
    contours, _ = cv.findContours(edges, cv.RETR_EXTERNAL, cv.CHAIN_APPROX_SIMPLE)
    count = 0
    for contour in contours:
        area = cv.contourArea(contour)
        if area < 300 or area > 4000:
            continue
        _, _, cw, ch = cv.boundingRect(contour)
        if ch <= 0:
            continue
        if 0.6 <= cw / ch <= 1.6 and 18 <= cw <= 60:
            count += 1
    return count


class AutoRewindCoinTask(NTEOneTimeTask, BaseNTETask):
    """自动倒带投币: 选难度并投币, 跳过动画后按词条权重上锁出货/弃用低质驱动块."""

    NAME = "自动倒带投币"

    CONF_DIFFICULTY = "难度"
    CONF_PULL_MODE = "投币方式"
    CONF_PLAY_MODE = "投币模式"
    CONF_MAX_ROUNDS = "最大投币轮次"
    CONF_MIN_COINS = "保留代币下限"
    CONF_FALLBACK_SINGLE = "余额不足10连时改单抽"
    CONF_STRATEGY = "评分策略"
    CONF_CUSTOM_WEIGHTS = "自定义词条权重"
    CONF_ACTION_MODE = "处理动作模式"
    CONF_LOCK_THRESHOLD = "出货上锁阈值"
    CONF_DISCARD_THRESHOLD = "弃用阈值"
    CONF_SCAN_ORDER = "扫描顺序"
    CONF_RETURN_MAIN = "完成后返回主界面"

    ANIMATION_TIMEOUT = 25.0
    SETTLE_CLOSE_TIMEOUT = 6.0
    ENTRY_TIMEOUT = 15.0
    PINK_SELECT_MIN_RATIO = 0.30
    MAGENTA_TAB_MIN_RATIO = 0.30
    BUTTON_ACTIVE_MIN_RATIO = 0.18
    SETTLE_DIM_MAX_MEAN = 45.0
    CHAR_NAV_MIN_ICONS = 5

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = self.NAME
        self.icon = task_icon("kongmu")
        self.description = (
            "自动倒带投币刷驱动块: 选择难度与投币次数, 自动跳过动画并按词条权重"
            "上锁出货或弃用低质驱动块"
        )
        self.instructions = (
            "可从大世界, 空幕页, 倒带街机界面或结算界面直接启动. "
            "默认选择高级难度 + 投币10次 + 蛇形顺序(上排左到右, 下排右到左). "
            "若仅需保留优质胚子可调整「处理动作模式」或阈值; "
            "设置「保留代币下限」可避免把代币刷光."
        )
        self.default_config.update(
            {
                self.CONF_DIFFICULTY: DIFFICULTY_HIGH,
                self.CONF_PULL_MODE: PULL_MODE_10,
                self.CONF_PLAY_MODE: PLAY_MODE_RANDOM,
                self.CONF_MAX_ROUNDS: 0,
                self.CONF_MIN_COINS: 0,
                self.CONF_FALLBACK_SINGLE: False,
                self.CONF_STRATEGY: STRATEGY_DPS_GENERAL,
                self.CONF_CUSTOM_WEIGHTS: "",
                self.CONF_ACTION_MODE: ACTION_MODE_BOTH,
                self.CONF_LOCK_THRESHOLD: 60,
                self.CONF_DISCARD_THRESHOLD: 40,
                self.CONF_SCAN_ORDER: SCAN_ORDER_SNAKE,
                self.CONF_RETURN_MAIN: False,
            }
        )
        self.config_type[self.CONF_DIFFICULTY] = {
            "type": "drop_down",
            "options": list(DIFFICULTY_OPTIONS),
        }
        self.config_type[self.CONF_PULL_MODE] = {
            "type": "drop_down",
            "options": list(PULL_MODE_OPTIONS),
        }
        self.config_type[self.CONF_PLAY_MODE] = {
            "type": "drop_down",
            "options": list(PLAY_MODE_OPTIONS),
        }
        self.config_type[self.CONF_STRATEGY] = {
            "type": "drop_down",
            "options": list(STRATEGY_OPTIONS),
        }
        self.config_type[self.CONF_ACTION_MODE] = {
            "type": "drop_down",
            "options": list(ACTION_MODE_OPTIONS),
        }
        self.config_type[self.CONF_SCAN_ORDER] = {
            "type": "drop_down",
            "options": list(SCAN_ORDER_OPTIONS),
        }
        self.config_description.update(
            {
                self.CONF_DIFFICULTY: "选择倒带街机难度(高级/中级/初级难度)",
                self.CONF_PULL_MODE: "选择每次投币10次或投币1次",
                self.CONF_PLAY_MODE: "随机选择或保持当前模式(初级难度无模式切换)",
                self.CONF_MAX_ROUNDS: "最多投币轮次(0 表示不限轮次, 直到代币不足)",
                self.CONF_MIN_COINS: "剩余代币低于或扣款后低于此值时停止投币",
                self.CONF_FALLBACK_SINGLE: "选择投币10次但余额不足时自动改为投币1次",
                self.CONF_STRATEGY: "选择驱动块副词条评分预设或使用自定义权重",
                self.CONF_CUSTOM_WEIGHTS: (
                    "当评分策略选「自定义权重」时生效, 格式如: "
                    "暴击率:35,伤害增加:30,暴击伤害:28,攻击力%:20,固定攻击:10"
                ),
                self.CONF_ACTION_MODE: "控制对出货/低质驱动块执行上锁, 弃用或仅记录",
                self.CONF_LOCK_THRESHOLD: "总分大于等于该值视为出货(触发上锁)",
                self.CONF_DISCARD_THRESHOLD: "总分低于该值视为低质(触发弃用)",
                self.CONF_SCAN_ORDER: "十连结算页遍历顺序(默认上排从左到右, 下排从右到左)",
                self.CONF_RETURN_MAIN: "任务结束后按 Esc 返回大世界主界面",
            }
        )

    def reset_to_start(self) -> bool:
        """MCP 基线重置: 保证实时帧可用即可."""
        self.next_frame()
        return True

    def verify_start_state(self) -> bool:
        """MCP 基线校验: 校验可获得非空游戏画面."""
        frame = self.executor.next_frame(time_out=4)
        if frame is None or getattr(frame, "size", 0) == 0:
            raise AssertionError("无法获取游戏实时画面")
        return True

    def run(self): # pyright: ignore[reportIncompatibleMethodOverride]
        super().run()
        return self.do_run()

    def do_run(self) -> bool:
        """主流程: 定位/进入倒带 -> 选难度与模式 -> 循环投币 -> 跳过动画 -> 评分处理 -> 总结."""
        self._warm_ocr()

        difficulty = self.config.get(self.CONF_DIFFICULTY, DIFFICULTY_HIGH)
        if difficulty not in DIFFICULTY_POS:
            difficulty = DIFFICULTY_HIGH
        pull_mode = self.config.get(self.CONF_PULL_MODE, PULL_MODE_10)
        if pull_mode not in PULL_MODE_OPTIONS:
            pull_mode = PULL_MODE_10
        play_mode = self.config.get(self.CONF_PLAY_MODE, PLAY_MODE_RANDOM)
        scan_order = self.config.get(self.CONF_SCAN_ORDER, SCAN_ORDER_SNAKE)
        action_mode = self.config.get(self.CONF_ACTION_MODE, ACTION_MODE_BOTH)
        strategy = self.config.get(self.CONF_STRATEGY, STRATEGY_DPS_GENERAL)
        weights, used_fallback = resolve_weights(
            strategy, self.config.get(self.CONF_CUSTOM_WEIGHTS, "")
        )
        if used_fallback and strategy == STRATEGY_CUSTOM:
            self.log_warning("自定义词条权重解析为空, 已回退至「输出通用」权重")

        max_rounds = self._get_nonneg_int(self.CONF_MAX_ROUNDS, 0)
        min_coins = self._get_nonneg_int(self.CONF_MIN_COINS, 0)
        fallback_single = bool(self.config.get(self.CONF_FALLBACK_SINGLE, False))
        lock_threshold = self._get_float(self.CONF_LOCK_THRESHOLD, 60.0)
        discard_threshold = self._get_float(self.CONF_DISCARD_THRESHOLD, 40.0)

        self.info_set("任务", self.NAME)
        self.info_set("目标难度", difficulty)
        self.info_set("投币方式", pull_mode)

        if not self._ensure_arcade_or_settlement():
            self.log_error("未能进入倒带投币界面, 任务中止", notify=True)
            return False

        stats = {
            "rounds": 0,
            "inspected": 0,
            "locked": 0,
            "discarded": 0,
            "kept": 0,
            "uncertain": 0,
            "balance_start": None,
            "balance_end": None,
        }

        stop_reason = ""
        stop_detail = ""

        # 若起点正好停留在尚未关闭的「倒带获得」结算页, 先完整处理并关闭后再入主循环
        if self._is_settlement_screen():
            self.log_info("检测到已处于「倒带获得」界面, 先处理当前结算驱动块")
            round_stat, closed = self._process_settlement_page(
                expected_slots=None,
                scan_order=scan_order,
                weights=weights,
                action_mode=action_mode,
                lock_threshold=lock_threshold,
                discard_threshold=discard_threshold,
            )
            self._merge_stats(stats, round_stat)
            if not closed:
                return self._finish_failure(stats)

        while True:
            if max_rounds > 0 and stats["rounds"] >= max_rounds:
                stop_reason = f"已达最大轮次({max_rounds})"
                stop_detail = f"已达到最大投币轮次 ({max_rounds})"
                self.log_info(f"{stop_detail}, 结束任务")
                break

            if not self._is_arcade_screen() and not self._ensure_arcade_screen():
                return self._finish_failure(stats, "未检测到倒带投币主界面, 安全退出", error=True)

            if not self._ensure_difficulty_selected(difficulty):
                return self._finish_failure(
                    stats, f"切换至 {difficulty} 失败, 安全退出", error=True
                )

            if play_mode == PLAY_MODE_RANDOM and difficulty != DIFFICULTY_LOW:
                if not self._ensure_random_mode():
                    return self._finish_failure(stats, "切换随机模式后取帧失败")

            balance = self._read_balance()
            if balance is None:
                self.log_warning("代币余额读数失败, 刷新重读一次")
                self.sleep(0.4)
                if self.next_frame() is None:
                    return self._finish_failure(stats, "重读余额时取帧失败")
                balance = self._read_balance()
                if balance is None:
                    return self._finish_failure(
                        stats, "无法读取右上角代币余额, 为防误投中止", error=True
                    )

            if stats["balance_start"] is None:
                stats["balance_start"] = balance
            stats["balance_end"] = balance
            self.info_set("当前代币", balance)

            effective_pull = pull_mode
            cost = self._read_pull_cost(effective_pull, difficulty)
            if balance - cost < min_coins:
                single_cost = self._read_pull_cost(PULL_MODE_1, difficulty)
                if (
                    effective_pull == PULL_MODE_10
                    and fallback_single
                    and balance - single_cost >= min_coins
                ):
                    self.log_info(
                        f"余额 {balance} 不足以10连(需{cost}且保留{min_coins}), "
                        f"改为投币1次(需{single_cost})"
                    )
                    effective_pull = PULL_MODE_1
                    cost = single_cost
                else:
                    needed = (
                        single_cost
                        if (effective_pull == PULL_MODE_10 and fallback_single)
                        else cost
                    )
                    stop_reason, stop_detail = self._format_insufficient_reason(
                        balance=balance,
                        needed_cost=needed,
                        min_coins=min_coins,
                        pull_mode=effective_pull,
                        fallback_single=fallback_single,
                        single_cost=single_cost,
                    )
                    self.info_set("状态", stop_detail)
                    self.log_info(stop_detail)
                    break

            round_idx = stats["rounds"] + 1
            self.log_info(
                f"第 {round_idx} 轮: 难度={difficulty}, 方式={effective_pull}, "
                f"预计消耗={cost}, 当前余额={balance}"
            )

            expected_slots = 10 if effective_pull == PULL_MODE_10 else 1
            self.info_set("本轮检视", f"0/{expected_slots}")
            self.info_set("完成轮次", stats["rounds"])
            self.info_set("投币前余额", balance)
            self.info_set("当前代币", "待确认")
            self.info_set("状态", f"第 {round_idx} 轮等待结算")
            if self.next_frame() is None:
                return self._finish_failure(stats, "投币前取帧失败")
            if self._has_blocking_popup(protect_slots=True):
                return self._finish_failure(stats)
            if (
                self._find_skip_icon() is not None
                or self._is_settlement_screen()
                or self._selected_difficulty() != difficulty
            ):
                return self._finish_failure(stats, "投币前街机界面已变化")
            stats["balance_end"] = "待确认"
            if not self._insert_coin_and_wait_settlement(effective_pull, balance_before=balance):
                return self._finish_failure(stats)

            round_stat, closed = self._process_settlement_page(
                expected_slots=expected_slots,
                scan_order=scan_order,
                weights=weights,
                action_mode=action_mode,
                lock_threshold=lock_threshold,
                discard_threshold=discard_threshold,
            )
            self._merge_stats(stats, round_stat)
            if not closed:
                return self._finish_failure(stats)
            stats["rounds"] += 1

            new_bal = self._read_balance(timeout=2.0)
            if new_bal is not None:
                stats["balance_end"] = new_bal
                self.info_set("当前代币", new_bal)
            else:
                stats["balance_end"] = "未知"

            self.info_set("完成轮次", stats["rounds"])

        if stats["rounds"] == 0 and stop_detail:
            self.log_warning(f"{stop_detail}, 任务已结束", notify=True)
        else:
            self.info_set("状态", stop_detail or stop_reason or "已完成")
            self.log_info(self._format_summary(stats, stop_reason), notify=True)
        self._finish_cleanup()
        return True

    def _finish_failure(self, stats: dict, reason: str = "", *, error: bool = False) -> bool:
        """底层已告警时省略 reason, 仅在新帧确认街机页安全时执行自动返回."""
        if reason:
            self._stop_settlement(reason, error=error)
        self.log_info(self._format_summary(stats, reason or "异常中止"))
        if (
            self.config.get(self.CONF_RETURN_MAIN, False)
            and self.next_frame() is not None
            and self._is_arcade_screen()
            and not self._is_settlement_screen()
            and self._find_skip_icon() is None
            and not self._has_blocking_popup(protect_slots=True, report=False)
        ):
            self._finish_cleanup()
        return False

    @staticmethod
    def _format_summary(stats: dict, stop_reason: str) -> str:
        return (
            "自动倒带投币结束"
            + (f"({stop_reason})" if stop_reason else "")
            + f": 轮次={stats['rounds']}, 检视={stats['inspected']}, "
            f"上锁={stats['locked']}, 弃用={stats['discarded']}, 保留={stats['kept']}, "
            f"存疑跳过={stats['uncertain']}, "
            f"代币={stats['balance_start']} -> {stats['balance_end']}"
        )

    @staticmethod
    def _format_insufficient_reason(
        *,
        balance: int,
        needed_cost: int,
        min_coins: int,
        pull_mode: str,
        fallback_single: bool,
        single_cost: int,
    ) -> tuple[str, str]:
        """区分代币不足与触发保留下限, 生成精简原因与提示文案."""
        if balance < needed_cost:
            detail = f"代币不足(当前={balance}, 需要={needed_cost})"
            if (
                pull_mode == PULL_MODE_10
                and not fallback_single
                and balance - single_cost >= min_coins
            ):
                detail += ", 可开启「余额不足10连时改单抽」或改选投币1次"
            return "代币不足", detail
        detail = f"触发保留代币下限(当前={balance}, 消耗={needed_cost}, 保留下限={min_coins})"
        return "触发保留代币下限", detail

    # ── 入口导航 ──────────────────────────────────────────────────────────

    def _ensure_arcade_or_settlement(self) -> bool:
        if self.next_frame() is None:
            return False
        if self._is_settlement_screen() or self._is_arcade_screen():
            return True
        return self._ensure_arcade_screen()

    def _ensure_arcade_screen(self) -> bool:
        if self._is_arcade_screen():
            return True

        # 已在角色「空幕」页或角色页签内
        if self._is_character_screen():
            if self._enter_rewind_from_character_screen():
                return True

        # 从大世界或未知界面回到大世界后再打开角色页
        self.log_info("当前不在倒带界面, 尝试从大世界进入 角色 -> 空幕 -> 倒带")
        try:
            self.ensure_main(in_world=True, time_out=20)
        except TaskDisabledException:
            raise
        except Exception as exc:
            self.log_warning(f"ensure_main 返回大世界失败: {exc}")

        if not self._open_character_screen():
            return False
        return self._enter_rewind_from_character_screen()

    def _open_character_screen(self) -> bool:
        for _ in range(3):
            self.send_key("c", after_sleep=1.4)
            self.next_frame()
            if self._is_character_screen():
                return True
        try:
            self.openESCpanel()
            self.next_frame()
            if self.click_ocr_text_box("角色", ESC_MENU_REGION, timeout=4.0, after_sleep=1.5):
                self.next_frame()
                return self._is_character_screen()
        except TaskDisabledException:
            raise
        except Exception as exc:
            self.log_warning(f"通过 Esc 菜单进入角色界面失败: {exc}")
        return False

    def _enter_rewind_from_character_screen(self) -> bool:
        # 固定坐标优先: 已在空幕页时重复点击当前标签无副作用
        self.operate_click(*CHAR_EMPTY_CURTAIN_POS, after_sleep=1.0)
        self.next_frame()
        self.operate_click(*CHAR_REWIND_POS, after_sleep=1.5)
        if self._wait_arcade_screen():
            return True

        # 兜底: 固定坐标未进入街机时按当前客户端文案定位入口, 见 auto-rewind-coin-notes 5
        rewind_btn = self.ocr_text_box("倒带", CHAR_REWIND_BOX)
        if rewind_btn is None:
            empty_curtain = self.ocr_text_box("空幕", CHAR_LEFT_MENU_BOX)
            if empty_curtain is None:
                return False
            self.operate_click(empty_curtain, after_sleep=1.0)
            self.next_frame()
            rewind_btn = self.ocr_text_box("倒带", CHAR_REWIND_BOX)
            if rewind_btn is None:
                return False
        self.operate_click(rewind_btn, after_sleep=1.5)
        return self._wait_arcade_screen()

    def _wait_arcade_screen(self) -> bool:
        return bool(
            self.wait_until(
                self._is_arcade_screen,
                time_out=self.ENTRY_TIMEOUT,
                raise_if_not_found=False,
                settle_time=0.4,
            )
        )

    def _is_character_screen(self) -> bool:
        # 左侧导航的纵向小图标是角色页语言无关主判据
        if count_nav_icons(self.frame) >= self.CHAR_NAV_MIN_ICONS:
            return True
        boxes = self.ocr(*CHAR_LEFT_MENU_BOX) or []
        names = " ".join(getattr(b, "name", "") or "" for b in boxes)
        return "空幕" in names and ("弧盘" in names or "觉醒" in names or "异能" in names)

    def _is_arcade_screen(self) -> bool:
        # 街机页必有一个难度被选中, 洋红背景是语言无关主判据
        if self._selected_difficulty() is not None:
            return True
        boxes = self.ocr(*ARCADE_DIFFICULTY_BOX) or []
        joined = " ".join(getattr(b, "name", "") or "" for b in boxes)
        return "初级难度" in joined or "中级难度" in joined or "高级难度" in joined

    def _is_settlement_screen(self) -> bool:
        frame = self.frame
        # 结算页默认选中十连第一格或单抽中央格, 粉色边框是语言无关主判据
        for single in (False, True):
            _, _, x1, y1, x2, y2 = slot_rect_for_layout(0, single=single)
            if compute_pink_border_ratio(frame, x1, y1, x2, y2) >= self.PINK_SELECT_MIN_RATIO:
                return True

        # 用户手动改选其它格时, 仅在结算页整体偏暗的前提下才认, 避免亮场景误判
        if frame is not None and getattr(frame, "ndim", 0) >= 3:
            if float(frame.mean()) < self.SETTLE_DIM_MAX_MEAN:
                for idx in range(1, 10):
                    _, _, x1, y1, x2, y2 = slot_rect_for_layout(idx, single=False)
                    ratio = compute_pink_border_ratio(frame, x1, y1, x2, y2)
                    if ratio >= self.PINK_SELECT_MIN_RATIO:
                        return True

        # 兜底: 选中框尚未渲染时按当前客户端文案判定, 见 auto-rewind-coin-notes 5
        if self._has_settlement_title():
            return True
        bot_boxes = self.ocr(*SETTLE_CLOSE_TEXT_BOX) or []
        return any(RE_SETTLE_CLOSE.search(getattr(b, "name", "") or "") for b in bot_boxes)

    def _has_settlement_title(self) -> bool:
        boxes = self.ocr(*SETTLE_TITLE_BAR_BOX, name="settlement") or []
        return any(RE_SETTLE_TITLE.search(b.name) for b in boxes)

    # ── 街机主界面操作 ─────────────────────────────────────────────────────

    def _selected_difficulty(self) -> str | None:
        frame = self.frame
        best_name: str | None = None
        best_ratio = 0.0
        for name, box_norm in DIFFICULTY_CHECK_BOXES.items():
            ratio = compute_magenta_tab_ratio(frame, box_norm)
            if ratio >= self.MAGENTA_TAB_MIN_RATIO and ratio > best_ratio:
                best_ratio = ratio
                best_name = name
        return best_name

    def _ensure_difficulty_selected(self, difficulty: str) -> bool:
        if self.next_frame() is None:
            return False
        if self._selected_difficulty() == difficulty:
            return True
        pos = DIFFICULTY_POS[difficulty]
        for _ in range(3):
            self.operate_click(*pos, after_sleep=0.8)
            if self.next_frame() is None:
                return False
            if self._selected_difficulty() == difficulty:
                return True

        # 兜底: 固定坐标未命中时才按当前客户端文案定位难度标签, 见 auto-rewind-coin-notes 5
        tab = self.ocr_text_box(difficulty, ARCADE_DIFFICULTY_BOX)
        if tab is None:
            return False
        self.operate_click(tab, after_sleep=0.8)
        return self.next_frame() is not None and self._selected_difficulty() == difficulty

    def _ensure_random_mode(self) -> bool:
        # 选中「随机选择」时文字底部在黑色胶囊内(亮度明显低于未选中态背景), 否则点左侧触发切换
        frame = self.frame
        if frame is not None and getattr(frame, "ndim", 0) >= 3:
            h, w = frame.shape[:2]
            x1, y1, x2, y2 = ARCADE_RANDOM_LABEL_BOX
            rx1, ry1, rx2, ry2 = int(x1 * w), int(y1 * h), int(x2 * w), int(y2 * h)
            cx1, cy1, cx2, cy2 = (
                int(ARCADE_CUSTOM_LABEL_BOX[0] * w),
                int(ARCADE_CUSTOM_LABEL_BOX[1] * h),
                int(ARCADE_CUSTOM_LABEL_BOX[2] * w),
                int(ARCADE_CUSTOM_LABEL_BOX[3] * h),
            )
            rand_dark = float((frame[ry1:ry2, rx1:rx2].mean(axis=2) < 40).mean())
            cust_dark = float((frame[cy1:cy2, cx1:cx2].mean(axis=2) < 40).mean())
            if rand_dark > cust_dark + 0.10:
                return True
        self.operate_click(*ARCADE_RANDOM_POS, after_sleep=0.5)
        return self.next_frame() is not None

    def _read_balance(self, *, timeout: float = 3.0) -> int | None:
        result: list[int] = []

        def read() -> bool:
            boxes = self.ocr(*ARCADE_BALANCE_BOX) or []
            value = pick_balance_from_ocr(boxes, self.width, self.height)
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

    def _read_pull_cost(self, pull_mode: str, difficulty: str) -> int:
        box = ARCADE_COIN10_COST_BOX if pull_mode == PULL_MODE_10 else ARCADE_COIN1_COST_BOX
        boxes = self.ocr(*box) or []
        return parse_pull_cost(boxes, pull_mode=pull_mode, difficulty=difficulty)

    def _stop_settlement(self, reason: str, *, error: bool = False) -> bool:
        self.info_set("状态", reason)
        log = self.log_error if error else self.log_warning
        log(reason, notify=True)
        return False

    def _has_blocking_popup(self, *, protect_slots: bool, report: bool = True) -> bool:
        """仅容量文字可判满包, 其他确认弹窗单独告警并停止操作."""
        boxes = self.ocr(*ARCADE_POPUP_BOX, name="popup") or []
        text = " ".join(b.name for b in boxes)
        text = re.sub(r"(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])", "", text)
        if RE_STORAGE_FULL.search(text):
            if report:
                self._stop_settlement("检测到背包已满或上限提示弹窗, 停止投币", error=True)
            return True

        popup_box = self.box_of_screen(*ARCADE_POPUP_BOX, name="arcade_popup")
        for label in (Labels.confirm_btn_1, Labels.confirm_btn_2):
            button = self.find_one(label, box=popup_box)
            if button is None:
                continue
            if not RE_CONFIRM_DIALOG.search(text):
                patch = button.crop_frame(self.frame)[:, :, :3]
                if cv.cvtColor(patch, cv.COLOR_BGR2GRAY).std() < 12:
                    continue
                # 仅在动画中排除原色不符的候选, 有选框时保留遮挡保护, 见开发笔记 5.13.
                if not protect_slots:
                    template = self.get_feature_by_name(label).mat[:, :, :3]
                    if cv.absdiff(patch, template).mean() > 32:
                        continue
            if report:
                self._stop_settlement("检测到未知确认弹窗, 停止操作")
            return True
        return False

    def _insert_coin_and_wait_settlement(self, pull_mode: str, *, balance_before: int) -> bool:
        pos = ARCADE_COIN10_POS if pull_mode == PULL_MODE_10 else ARCADE_COIN1_POS
        self.operate_click(*pos, after_sleep=0.25)

        return self._wait_settlement_layout(
            pull_mode=pull_mode, balance_before=balance_before
        ) is not None

    # ── 结算页遍历与处理 ───────────────────────────────────────────────────

    def _settlement_selections(self) -> list[tuple[str, int]]:
        """列出当前帧命中选中框的布局及槽位, 保留多处命中的歧义."""
        frame = self.frame
        hits = []
        for layout, count in (("single", 1), ("ten", 10)):
            for idx in range(count):
                _, _, *rect = slot_rect_for_layout(idx, single=layout == "single")
                if compute_pink_border_ratio(frame, *rect) >= self.PINK_SELECT_MIN_RATIO:
                    hits.append((layout, idx))
        if hits:
            regions = [
                self.box_of_screen(*SETTLE_GRID_BOX, name="slots"),
                self.box_of_screen(*SETTLE_DETAIL_BOX, name="details"),
            ]
            for layout, idx in hits:
                _, _, *rect = slot_rect_for_layout(idx, single=layout == "single")
                regions.append(self.box_of_screen(*rect, name=f"{layout}_{idx + 1}"))
            self.draw_boxes("rewind_settlement", regions, color="green")
        return hits

    def _find_skip_icon(self) -> Box | None:
        skip = self.find_one(
            Labels.skip_dialog, box=self.box_of_screen(*SKIP_DETECT_BOX), threshold=0.85
        )
        if skip is not None:
            return skip

        # 只在原搜索区按 1080p 尺寸匹配亮色轮廓, 点击位置取实际匹配框.
        frame = self.frame
        h, w = frame.shape[:2]
        x1, y1, x2, y2 = SKIP_DETECT_BOX
        left, top = round(x1 * w), round(y1 * h)
        region = frame[top:round(y2 * h), left:round(x2 * w)]
        patch = cv.resize(region, (96, 64), interpolation=cv.INTER_AREA)
        white = cv.subtract(patch.min(axis=2), 135)
        scores = cv.matchTemplate(white, REWIND_SKIP_MASK, cv.TM_CCOEFF_NORMED)
        _, score, _, (x, y) = cv.minMaxLoc(scores)
        if score < 0.85:
            return None
        sx, sy = region.shape[1] / patch.shape[1], region.shape[0] / patch.shape[0]
        mh, mw = REWIND_SKIP_MASK.shape
        return Box(left + x * sx, top + y * sy, mw * sx, mh * sy, score, Labels.skip_dialog)

    def _wait_settlement_layout(
        self, *, pull_mode: str | None = None, balance_before: int | None = None
    ) -> str | None:
        """新投币须默认选中首格, 残留页允许改选. 连续确认选中框和详情后才可扫描."""
        expected = None
        if pull_mode is not None:
            expected = ("single" if pull_mode == PULL_MODE_1 else "ten", 0)
        timer = self.clock.timer(timeout=self.ANIMATION_TIMEOUT if pull_mode else 3.0)
        previous = None
        stable = 0
        skip_seen = skipped = False
        seen = pull_mode is None
        detail = "未确认选中框"
        while not timer.expired():
            if self.next_frame() is None:
                self._stop_settlement("等待结算时取帧失败")
                return None

            hits = self._settlement_selections()
            if self._has_blocking_popup(protect_slots=bool(hits)):
                return None
            skip = self._find_skip_icon()
            if timer.expired():
                break
            can_skip = pull_mode is not None and not skipped and not hits and skip is not None
            if can_skip and skip_seen:
                self.operate_click(skip, after_sleep=0.35)
                skipped = True
                self.log_info("已点击跳过, 等待结算")
            skip_seen = can_skip

            selection = None
            if skip is None and self._selected_difficulty() is None:
                if hits:
                    seen = True
                    selection = hits[0] if len(hits) == 1 else None
                    detail = "多个选中框" if len(hits) > 1 else "选中格与投币方式不符"
                elif not seen:
                    seen = self._has_settlement_title()
            if selection is not None and (expected is None or selection == expected):
                atk, hp = self._read_main_attributes()
                if parse_drive_type("", atk, hp):
                    current = (selection, atk, hp)
                    stable = stable + 1 if current == previous else 1
                    previous = current
                    if stable >= 3 and not timer.expired():
                        self.log_info(
                            f"结算已稳定, 槽位#{selection[1] + 1}, 攻击力={atk}, 生命值={hp}"
                        )
                        return selection[0]
                    detail = f"选中框和主属性连续确认 {stable}/3 帧"
                else:
                    detail = f"主属性无法确认 (攻击力={atk}, 生命值={hp})"
                    previous = None
            else:
                previous = None
            self.sleep(0.25)

        reason = f"已见结算但未稳定, {detail}" if seen else "未检测到结算页"
        if skipped:
            reason = f"已点击跳过, {reason}"
        if balance_before is not None and self._is_arcade_screen():
            after = self._read_balance(timeout=1.5)
            if after is not None:
                self.info_set("当前代币", after)
                if after < balance_before:
                    reason += f", 已扣币 {balance_before - after}, 结算未确认"
                elif after == balance_before:
                    reason += ", 余额未变化"
            reason += f", 余额 {balance_before} -> {after if after is not None else '未知'}"
        self._stop_settlement(f"{reason}, 停止扫描")
        return None

    def _process_settlement_page(
        self,
        *,
        expected_slots: int | None,
        scan_order: str,
        weights: dict[SubStatType, float],
        action_mode: str,
        lock_threshold: float,
        discard_threshold: float,
    ) -> tuple[dict[str, int], bool]:
        """返回本页已确认的统计及是否已正常关闭并回到街机页."""
        stat = {"inspected": 0, "locked": 0, "discarded": 0, "kept": 0, "uncertain": 0}
        if expected_slots is None:
            layout = self._wait_settlement_layout()
            if layout is None:
                return stat, False
            single = layout == "single"
            slot_count = 1 if single else 10
        else:
            single = expected_slots == 1
            slot_count = expected_slots

        order = build_scan_order(slot_count, scan_order)

        progress = "已有结算检视" if expected_slots is None else "本轮检视"
        self.info_set("状态", "正在检视结算页")
        previous = 0 if expected_slots is not None else None
        for slot_idx in order:
            if not self._select_slot(slot_idx, single=single, previous=previous):
                self.log_info(
                    f"停止于槽位#{slot_idx + 1}, {progress} {stat['inspected']}/{slot_count}"
                )
                return stat, False
            previous = slot_idx

            info = self._read_current_drive_info(slot_idx)
            result = evaluate_drive_block(
                info,
                weights=weights,
                action_mode=action_mode,
                lock_threshold=lock_threshold,
                discard_threshold=discard_threshold,
            )
            stat["inspected"] += 1
            self.info_set(progress, f"{stat['inspected']}/{slot_count}")
            sub_summary = ", ".join(
                f"{s.stat_type.value}:{s.value}{'%' if s.is_percent else ''}" for s in info.substats
            )

            if result.action in (DecisionAction.LOCK, DecisionAction.DISCARD):
                lock = result.action == DecisionAction.LOCK
                kind = "lock" if lock else "trash"
                if not self._ensure_button_state(kind, slot_idx, single=single):
                    return stat, False
                stat["locked" if lock else "discarded"] += 1
            elif result.action == DecisionAction.UNCERTAIN:
                stat["uncertain"] += 1
            else:
                stat["kept"] += 1

            self.log_info(
                f"槽位#{slot_idx + 1} [{info.drive_type or '?'}] "
                f"攻击力={info.main_atk}, 生命值={info.main_hp}, 评分={result.score:.0f} "
                f"-> {result.action.value} ({result.reason}) | 副词条: [{sub_summary}]"
            )

        return stat, self._close_settlement(order[-1], single=single)

    def _refresh_slot(self, *, single: bool, expected: int | None = None) -> int | None:
        """只返回新帧中唯一且符合预期的选中格."""
        if self.next_frame() is None:
            self._stop_settlement("复核结算时取帧失败")
            return None
        if self._has_blocking_popup(protect_slots=True):
            return None
        if self._find_skip_icon() is not None:
            self._stop_settlement("结算时重新出现跳过图标")
            return None
        if self._is_arcade_screen():
            balance = self._read_balance(timeout=1.5)
            if balance is not None:
                self.info_set("当前代币", balance)
            current = balance if balance is not None else "未知"
            self._stop_settlement(f"已意外退回街机页, 余额 {current}, 停止操作")
            return None
        if self.frame.mean() >= self.SETTLE_DIM_MAX_MEAN:
            self._stop_settlement("画面不符合结算页亮度")
            return None
        layout = "single" if single else "ten"
        hits = self._settlement_selections()
        if len(hits) != 1 or hits[0][0] != layout:
            self._stop_settlement("未确认唯一选中框或布局已变化")
            return None
        if expected is not None and hits[0][1] != expected:
            self._stop_settlement(f"槽位#{expected + 1} 已失去选中状态")
            return None
        return hits[0][1]

    def _select_slot(self, slot_idx: int, *, single: bool, previous: int | None = None) -> bool:
        cx, cy, *_ = slot_rect_for_layout(slot_idx, single=single)
        origin = self._refresh_slot(single=single, expected=previous)
        if origin is None:
            return False
        current = origin
        for _ in range(3):
            if current == slot_idx:
                break
            self.operate_click(cx, cy, after_sleep=0.35)
            current = self._refresh_slot(single=single)
            if current is None:
                return False
            if current not in (origin, slot_idx):
                return self._stop_settlement("切换时选中了非目标格")
        if current != slot_idx:
            return self._stop_settlement(f"槽位#{slot_idx + 1} 切换未生效")
        return self._refresh_slot(single=single, expected=slot_idx) is not None

    def _read_main_attributes(self) -> tuple[int | None, int | None]:
        boxes = self.ocr(*SETTLE_MAIN_ATTR_BOX, name="main", frame_processor=_attribute_text)
        return parse_main_attributes(boxes)

    def _read_current_drive_info(self, slot_idx: int) -> DriveBlockInfo:
        title_boxes = self.ocr(*SETTLE_DRIVE_TITLE_BOX, name="type") or []
        main_atk, main_hp = self._read_main_attributes()
        sub_boxes = self.ocr(*SETTLE_SUB_ATTR_BOX, name="sub", frame_processor=_attribute_text)

        title_text = "".join((getattr(b, "name", "") or "").strip() for b in title_boxes)
        drive_type = parse_drive_type(title_text, main_atk=main_atk, main_hp=main_hp)
        substats = parse_substats_from_ocr(sub_boxes, self.width, self.height)

        return DriveBlockInfo(
            slot_index=slot_idx,
            drive_type=drive_type,
            main_atk=main_atk,
            main_hp=main_hp,
            substats=substats,
        )

    def _ensure_button_state(self, kind: str, slot_idx: int, *, single: bool) -> bool:
        if kind == "lock":
            pos, inner_box = LOCK_BTN_POS, LOCK_INNER_BOX
        else:
            pos, inner_box = TRASH_BTN_POS, TRASH_INNER_BOX

        if self._refresh_slot(single=single, expected=slot_idx) is None:
            return False
        if compute_button_active_ratio(self.frame, inner_box) >= self.BUTTON_ACTIVE_MIN_RATIO:
            return True

        self.operate_click(*pos, after_sleep=0.45)
        if self._refresh_slot(single=single, expected=slot_idx) is None:
            return False
        if compute_button_active_ratio(self.frame, inner_box) < self.BUTTON_ACTIVE_MIN_RATIO:
            return self._stop_settlement(f"槽位#{slot_idx + 1} 标记未确认生效, 停止操作")
        return True

    def _close_settlement(self, slot_idx: int, *, single: bool) -> bool:
        if self._refresh_slot(single=single, expected=slot_idx) is None:
            return False
        timer = self.clock.timer(timeout=self.SETTLE_CLOSE_TIMEOUT)
        self.operate_click(*SETTLE_CLOSE_POS, after_sleep=0.8)
        while not timer.expired():
            if self.next_frame() is None:
                return self._stop_settlement("关闭结算后取帧失败")
            if self._has_blocking_popup(protect_slots=True):
                return False
            if self._find_skip_icon() is not None:
                return self._stop_settlement("关闭结算后出现跳过图标")
            if (
                self._is_arcade_screen()
                and not self._is_settlement_screen()
                and not timer.expired()
            ):
                return True
            self.sleep(0.25)
        return self._stop_settlement("关闭结算后未确认回到街机页", error=True)

    def _finish_cleanup(self) -> None:
        if self.config.get(self.CONF_RETURN_MAIN, False):
            try:
                self.ensure_main(time_out=15)
            except TaskDisabledException:
                raise
            except Exception as exc:
                self.log_warning(f"返回主界面失败: {exc}")

    def _warm_ocr(self) -> None:
        try:
            self.ocr(box=self.box_of_screen(0.3, 0.2, 0.7, 0.5, name="rewind_ocr_warmup"))
        except TaskDisabledException:
            raise
        except Exception as exc:
            self.log_warning(f"OCR 预热失败: {exc}")

    def _get_nonneg_int(self, key: str, default: int) -> int:
        raw = self.config.get(key, default)
        if isinstance(raw, bool):
            return default
        try:
            return max(0, int(raw))  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return default

    def _get_float(self, key: str, default: float) -> float:
        raw = self.config.get(key, default)
        if isinstance(raw, bool):
            return default
        try:
            return float(raw)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return default

    def _merge_stats(self, total: dict, part: dict[str, int]) -> None:
        for key in ("inspected", "locked", "discarded", "kept", "uncertain"):
            total[key] += part.get(key, 0)
        self.info_set(
            "上锁/弃用/保留",
            f"{total['locked']}/{total['discarded']}/{total['kept']}",
        )


Task = AutoRewindCoinTask
