"""从大世界进入轨外之境, 按路线和站序连续挑战。

游戏预设决定出战阵容, 角色中心绑定的出招表决定战斗动作。
限时环线首站套用上下行预设, 后续站仅重新套用头像核验不一致的行线。
"""

import re
from contextlib import contextmanager
from dataclasses import dataclass
from functools import cache
from itertools import groupby
from sys import exception
from time import sleep as sleep_input

import cv2 as cv
import numpy as np
from ok import Box, TaskDisabledException, get_path_relative_to_exe

from src.char.core.CharFactory import get_char_implementation_class
from src.char.custom.CustomCharManager import CustomCharManager
from src.combat.BaseCombatTask import BaseCombatTask, NotInCombatException
from src.Labels import Labels
from src.tasks.NTEOneTimeTask import NTEOneTimeTask
from src.ui.icons import task_icon

ROUTE_DAILY = "节理环线"
# 赛季换名不影响识别: 下方卡片即限时线, [前往] 按环线名 OCR 就近匹配。
ROUTE_SPECIAL = "限时环线"
DEFAULT_ROUTE = ROUTE_SPECIAL
ROUTES = (ROUTE_DAILY, ROUTE_SPECIAL)
LEGACY_SPECIAL_ROUTES = ("霜寒环线", "云巢环线", "特别路线")

ROUTE_STATION_COUNT = {ROUTE_DAILY: 10, ROUTE_SPECIAL: 12}

# 站点节点中心 (基于 1920x1080 折算相对屏幕比例)
ROUTE_NODE_POS = {
    ROUTE_DAILY: {
        1: (1418 / 1920, 373 / 1080),
        2: (1218 / 1920, 373 / 1080),
        3: (1218 / 1920, 568 / 1080),
        4: (1218 / 1920, 743 / 1080),
        5: (1058 / 1920, 820 / 1080),
        6: (898 / 1920, 820 / 1080),
        7: (711 / 1920, 743 / 1080),
        8: (711 / 1920, 545 / 1080),
        9: (508 / 1920, 545 / 1080),
        10: (508 / 1920, 351 / 1080),
    },
    ROUTE_SPECIAL: {
        1: (994 / 1920, 968 / 1080),
        2: (994 / 1920, 792 / 1080),
        3: (919 / 1920, 633 / 1080),
        4: (794 / 1920, 507 / 1080),
        5: (792 / 1920, 338 / 1080),
        6: (594 / 1920, 338 / 1080),
        7: (596 / 1920, 175 / 1080),
        8: (781 / 1920, 175 / 1080),
        9: (965 / 1920, 175 / 1080),
        10: (1144 / 1920, 175 / 1080),
        11: (1331 / 1920, 175 / 1080),
        12: (1331 / 1920, 350 / 1080),
    },
}

# OCR 区域 (16:9 相对坐标)
ROUTE_PANEL_TITLE_BOX = (0.010, 0.025, 0.170, 0.090)
GUIDE_TAB_BOX = (0.690, 0.110, 0.875, 0.195)
GOTO_ROW_BOX = (0.780, 0.230, 0.995, 0.510)
ROUTE_LABEL_BOX = (0.090, 0.230, 0.220, 0.480)
MAP_TITLE_BOX = (0.700, 0.040, 0.990, 0.190)
TELEPORT_BTN_BOX = (0.700, 0.830, 0.995, 0.945)
PREP_GOAL_BOX = (0.330, 0.150, 0.500, 0.230)
STATION_TITLE_BOX = (0.030, 0.248, 0.255, 0.300)
WAVE_BOX = (0.030, 0.295, 0.255, 0.375)
WAVE_NUMBER_BOX = (0.132, 0.290, 0.205, 0.335)  # 波次数字，不含下方挑战目标
TIMER_BOX = (0.420, 0.105, 0.580, 0.190)
BUFF_POPUP_BOX = (0.380, 0.790, 0.620, 0.880)
NPC_SEEK_BOX = (0.060, 0.100, 0.940, 0.830)
NAV_MARKER_BOX = (0.098, 0.104, 0.896, 0.894)
# 左上角是小地图, 排除掉避免把地图上的同类图标当成世界标记
DOOR_SCAN_BOX = (0.06, 0.10, 0.98, 0.92)
LEFT_DOOR_SCAN_BOX = (0.025, 0.20, 0.22, 0.92)
ESC_QUIT_BOX = (0.660, 0.530, 0.860, 0.670)
CONFIRM_OK_BOX = (0.450, 0.600, 0.760, 0.880)
RECORD_CONFIRM_OK_BOX = (0.530, 0.735, 0.645, 0.855)  # 覆盖记录弹窗右侧「确认」

# 固定点 (相对屏幕比例)
BLANK_CLICK_POS = (154 / 1920, 1004 / 1080)  # buff 弹窗 "点击空白区域关闭" 的空白角落
PANEL_CLOSE_POS = (0.958, 0.055)  # 路线图/准备页右上角 X
# 满星后路线图右上角的累计奖励入口与奖励面板 (1920x1080 基准截图标定)
REWARD_ENTRY_BOX = (0.860, 0.100, 0.980, 0.235)
CLAIM_BUTTON_BOX = (0.700, 0.200, 0.900, 0.920)
REWARD_CLOSE_POS = (0.870, 0.135)  # 奖励面板右上角 X
REWARD_SCROLL_POS = (0.855, 0.520)
# 路线图面板左侧环线卡片 (点击切换查看; 已选中的卡片再点一次无副作用)
ROUTE_CARD_POS = {
    ROUTE_DAILY: (173 / 1920, 243 / 1080),
    ROUTE_SPECIAL: (173 / 1920, 435 / 1080),
}

# ── 右侧站点票列表 (1920x1080 标定): 每行 "0N / 第N站 / 三颗星" ──
STAR_LIST_BOX = (0.840, 0.165, 0.995, 0.955)
STAR_TOTAL_BOX = (0.860, 0.170, 0.995, 0.225)
STAR_X_RATIOS = (1647 / 1920, 1703 / 1920, 1759 / 1920)
STAR_Y_OFFSET = 96  # 站点数字 OCR 顶边 -> 星标中心的像素偏移
STAR_PATCH_RADIUS = 14
STAR_GOLD_LOWER = (12, 110, 140)
STAR_GOLD_UPPER = (40, 255, 255)
STAR_MIN_GOLD_PIXELS = 150  # 亮星实心区域约 270-430 像素
STAR_SCAN_SCROLL = -4
STAR_SCAN_MAX_STEPS = 20
# 星标行贴近列表底部时可能被票尾遮挡, 底部留出边距才计入; 详情见 trackless-realm-notes.
STAR_EDGE_MARGIN = 60

# ── 编队界面 (1920x1080 基准标定) ──
CHAR_UI_MARK_BOX = (0.02, 0.11, 0.30, 0.18)  # 角色列表/预设编队 页签
PRESET_MIN_TEAM = 1
PRESET_MAX_TEAM = 6
DEFAULT_UPPER_TEAM = 2
DEFAULT_LOWER_TEAM = 4
PRESET_ROW_SCAN_Y_RANGE = (240, 881, 5)
PRESET_ROW_DEDUP_PX = 40
PRESET_SCROLL_VIEW_Y = (0.20, 0.83)
PRESET_SCROLL_MATCH_THRESHOLD = 0.75
PRESET_LIST_SCROLL_POS = (0.16, 0.50)
PRESET_SCROLL_TOP_RETRIES = 3
PRESET_SCROLL_DOWN_LIMIT = 20
# 1920x1080：滚动条滑块紧贴顶部时，灰色竖条贯穿这块区域；不读队名。
PRESET_SCROLL_TOP_BOX = (596, 222, 612, 249)
PRESET_AVATAR_X = (110, 245, 377, 514)
PRESET_AVATAR_Y = {1: 309, 2: 493, 3: 676, 4: 855}
PRESET_SELECTION_HINT = (
    f"按列表从上到下选第 {PRESET_MIN_TEAM}–{PRESET_MAX_TEAM} 项, "
    f"第 {max(PRESET_AVATAR_Y) + 1}–{PRESET_MAX_TEAM} 项会自动滚动定位"
)
FORMATION_ROW_HIT = {"上行线": (860, 610), "下行线": (860, 790)}
FORMATION_AVATAR_X = (967, 1102, 1243, 1378)
FORMATION_AVATAR_Y = {"上行线": 623, "下行线": 798}
AVATAR_CROP_RADIUS = 44
FORMATION_SLOT_RADIUS = 62
AVATAR_MATCH_THRESHOLD = 0.88
CHAR_UI_CLOSE = (0.958, 0.055)

# 行线 OCR 常掉 "行" 字 (上行线 -> 下线), 只按 上/下 前缀判别
RE_STATION_LINE = re.compile(r"(上行|下行)")
RE_WAVE = re.compile(r"(\d{1,2})\s*/\s*(\d{1,2})")
# 赛季换名 (霜寒 -> 云巢), OCR 还可能错字 (云巢 -> 云集); 只认 "xx环线" 结构
RE_ROUTE_NAME = re.compile(r"[\u4e00-\u9fa5]{2,6}环线")
RE_STAR_TOTAL = re.compile(r"(\d{1,2})\s*/\s*(\d{1,2})")


@cache
def _enemy_templates(height):
    path = get_path_relative_to_exe(
        "assets", "templates", f"{Labels.trackless_enemy_indicator.value}_1920x1080_224_626.png"
    )
    image = cv.imread(path)
    if image is None:
        raise FileNotFoundError(path)
    skull = image[6:38, 5:37, 2]
    sizes = [round(px * height / 1080) for px in (28, 31, 34)]
    return tuple(cv.resize(skull, (s, s), interpolation=cv.INTER_AREA) for s in sizes)


@cache
def _station_door_detail_templates(height):
    source = get_path_relative_to_exe(
        "assets", "templates", f"{Labels.trackless_station_door_left.value}_1920x1080_206_499.png"
    )
    image = cv.imread(source)
    if image is None:
        return ()
    h, w = image.shape[:2]
    return tuple(
        cv.resize(
            image,
            (max(1, round(w * scale * height / 1080)), max(1, round(h * scale * height / 1080))),
            interpolation=cv.INTER_AREA,
        )
        for scale in (0.85, 0.92, 1.0)
    )


@dataclass
class _TriggerTarget:
    marker: Box
    paused: bool = False


def enemy_direction(frame) -> str | None:
    """按最可信的屏外骷髅位置选择短步方向。"""
    height, width = frame.shape[:2]
    small = cv.resize(frame, (960, 540), interpolation=cv.INTER_LINEAR)
    mask = cv.inRange(small, (55, 45, 150), (225, 215, 255))
    red = cv.subtract(cv.extractChannel(small, 2), cv.extractChannel(small, 1))
    mask &= cv.inRange(red, 32, 180)
    contours, _ = cv.findContours(mask, cv.RETR_EXTERNAL, cv.CHAIN_APPROX_SIMPLE)
    radius = round(25 * height / 1080)
    templates = _enemy_templates(height)
    best = 0.72
    direction = None
    for contour in contours:
        x, y, w, h = cv.boundingRect(contour)
        if not (9 <= w <= 19 and 9 <= h <= 19 and abs(w - h) <= 5):
            continue
        dx, dy = x + w / 2 - 480, y + h / 2 - 270
        if abs(dx) < 270 and abs(dy) < 135:
            continue
        cx, cy = round((dx + 480) * width / 960), round((dy + 270) * height / 540)
        patch = frame[max(0, cy - radius):cy + radius, max(0, cx - radius):cx + radius, 2]
        if min(patch.shape) < templates[-1].shape[0]:
            continue
        score = max(
            cv.matchTemplate(patch, template, cv.TM_CCOEFF_NORMED).max()
            for template in templates
        )
        if score > best:
            best = score
            if abs(dx) > abs(dy):
                direction = "a" if dx < 0 else "d"
            else:
                direction = "w" if dy < 0 else "s"
    return direction


def parse_wave_text(text):
    """从波次计数区 OCR 文本解析 (已完成, 总数), 无效返回 None。

    斜杠常被误读成数字 (实测 2/2 -> 212/272): 优先按 N/M 正则, 失败后按
    "末位是总波数 M, 其余是已完成 N" 兜底; 假设 M 为个位数。兜底要求文本
    带 "波次" 标签: 大世界任务追踪 ("前往魔女之家 787m") 落在同一 OCR 区,
    纯数字兜底会把里程碑距离读成 7/7 (2026-11-29 实机)。
    """
    if not text:
        return None
    text = text.replace(" ", "")
    match = RE_WAVE.search(text)
    if match:
        try:
            done, total = int(match.group(1)), int(match.group(2))
        except ValueError:
            return None
        return (done, total) if 0 <= done <= total and total > 0 else None
    if "波次" not in text:
        return None
    digits = re.sub(r"\D", "", text.replace("怪物波次", ""))
    if not digits:
        return None
    try:
        total = int(digits[-1])
        done = int(digits[:-1])
    except ValueError:
        return None
    if done > total:
        done = int(digits[0])
    if total <= 0 or done > total:
        return None
    return done, total


def parse_station_line_text(text):
    """从站名 HUD OCR 文本识别行线; 上/下 前缀判别 (行字常被 OCR 丢掉)。"""
    if not text:
        return None
    if "上" in text:
        return "上行线"
    if "下" in text:
        return "下行线"
    return None


def parse_star_total(text, expected_total=None):
    """从 "21/36" 解析已获得星数; 无效返回 None。

    斜杠被 OCR 读歪时 N/M 正则落空 (实测 36/36 -> "36136", 斜杠读成 1):
    给定期望总数 (站数 x 3) 后按数字串兜底 —— 数字串以期望总数结尾, 去掉
    尾部期望总数后剩余即 "已获星数 + 斜杠误读位"; 先按 "斜杠被丢掉" 解读
    剩余串, 越界再按 "斜杠是一个数字" 丢掉其末位重试。歧义串 (如 "2136"
    可能是 21/36 丢斜杠或 2/36 斜杠读成 1) 无从分辨, 只在星数扫描不完整
    时作为粗略兜底, 结果会再与扫描值交叉核对。
    """
    if not text:
        return None
    compact = text.replace(" ", "")
    match = RE_STAR_TOTAL.search(compact)
    if match:
        try:
            current, total = int(match.group(1)), int(match.group(2))
        except ValueError:
            return None
        if expected_total is not None and total != expected_total:
            return None
        if not (0 <= current <= total <= 60):
            return None
        return current
    if expected_total is None or expected_total <= 0:
        return None
    digits = re.sub(r"\D", "", compact)
    tail = str(expected_total)
    if not digits or not digits.endswith(tail):
        return None
    head = digits[: -len(tail)]
    for candidate in (head, head[:-1]):
        if candidate.isdigit():
            value = int(candidate)
            if 0 <= value <= expected_total:
                return value
    return None


def first_unfull_station(star_counts, station_total):
    """第一个未满星站点 (三颗亮星才算满)。未扫描或读数不可信的行返回 None。"""
    for station in range(1, station_total + 1):
        counts = star_counts.get(station)
        if counts is None or len(counts) < 3:
            return None
        state = star_row_state(counts)
        if state is None:
            return None
        if not state:
            return station
    return None


def star_row_state(counts):
    """单站三颗星的亮暗: True 满星 / False 未满星 / None 读数不可信。

    亮星实测 419-424, 灰星精确为 0。介于两者之间 (如裁剪遮挡后的 [8,8,6])
    既不是灰星也不是亮星, 属于不可信读数, 不能据此判定星态。
    """
    if not counts or len(counts) < 3:
        return None
    if any(0 < count < STAR_MIN_GOLD_PIXELS for count in counts):
        return None
    return all(count >= STAR_MIN_GOLD_PIXELS for count in counts)


def first_unfull_in_scanned_prefix(star_counts, station_total):
    """已按站序连续扫描到的行里, 第一个未满星站; 前缀尚未覆盖时返回 None。

    与 first_unfull_station 的区别: 后者要求整张列表都已扫描, 前者只要求
    从第 1 站起连续无缺行 —— 选站只需要最低未满星站, 扫到它即可提前结束,
    不必滚完整张票列表 (12 站全量扫描实测 20-30s)。遇到不可信读数时
    继续扫描, 等该行滚到中部再判定。
    """
    for station in range(1, station_total + 1):
        counts = star_counts.get(station)
        if counts is None or len(counts) < 3:
            return None
        state = star_row_state(counts)
        if state is None:
            return None
        if not state:
            return station
    return None


def verified_full_prefix(star_counts, station_total):
    """从第 1 站起连续确认满星的站数。

    星数扫描从列表顶部验证过时, 第 1~k 站连续满星是可信事实; 扫描不完整
    时仍可用它确定 "至少已打到第 k 站", 避免回退到配置起始站重打满星站。
    """
    verified = 0
    for station in range(1, station_total + 1):
        counts = star_counts.get(station)
        if counts is None or len(counts) < 3:
            break
        if any(count < STAR_MIN_GOLD_PIXELS for count in counts):
            break
        verified = station
    return verified


def count_gold_pixels(patch, scale_factor: float = 1.0):
    """星标小图里的金色像素数 (按面积比归一化回 1080p 等效像素, 亮星约 270-430, 灰星为 0)."""
    if patch is None or patch.size == 0:
        return 0
    hsv = cv.cvtColor(patch, cv.COLOR_BGR2HSV)
    mask = cv.inRange(hsv, STAR_GOLD_LOWER, STAR_GOLD_UPPER)
    return int(round((mask.sum() / 255) * scale_factor))


@cache
def _formation_avatar_rim_masks():
    radius = FORMATION_SLOT_RADIUS
    y, x = np.ogrid[-radius:radius, -radius:radius]
    squared_radius = x * x + y * y
    rim = (49**2 <= squared_radius) & (squared_radius <= 58**2)
    return tuple(rim & arc for arc in (x < -18, x > 18, y < -18))


def formation_slot_has_avatar(image) -> bool:
    """验证准备页槽位是否有头像，不比较角色身份。"""
    if image is None or image.size == 0:
        return False
    size = FORMATION_SLOT_RADIUS * 2
    if image.shape[:2] != (size, size):
        image = cv.resize(image, (size, size), interpolation=cv.INTER_LINEAR)
    hsv = cv.cvtColor(image[:, :, :3], cv.COLOR_BGR2HSV)
    saturated = (hsv[:, :, 1] >= 100) & (hsv[:, :, 2] >= 140)
    # 有角色的彩色头像描边分布在多个弧段；空位的灰色加号不会通过。
    return all(saturated[arc].mean() >= 0.25 for arc in _formation_avatar_rim_masks())


def avatar_histogram(image):
    """保留 HSV 直方图和统一尺度的头像纹理。"""
    if image is None or image.size == 0:
        return None
    hsv = cv.cvtColor(image, cv.COLOR_BGR2HSV)
    hist = cv.calcHist([hsv], [0, 1], None, [16, 16], [0, 180, 0, 256])
    cv.normalize(hist, hist)
    portrait = cv.resize(image[:, :, :3], (88, 88), interpolation=cv.INTER_AREA)
    return hist, cv.GaussianBlur(portrait, (5, 5), 1)


def avatar_similarity(first, second):
    """在预设中定位当前头像中心, 用归一化相关性抵消亮度和位置变化。"""
    if first is None or second is None:
        return 0.0
    color = cv.compareHist(first[0], second[0], cv.HISTCMP_CORREL)
    center = second[1][24:64, 24:64]
    if not np.any(center != center[0, 0]):
        return float(color)
    scores = cv.matchTemplate(first[1], center, cv.TM_CCOEFF_NORMED)
    return 0.9 * float(scores.max()) + 0.1 * color


def compare_avatar_series(reference, actual, threshold=AVATAR_MATCH_THRESHOLD):
    """逐位比对两组头像直方图, 返回 (是否全部达标, 相似度)。"""
    scores = [
        round(avatar_similarity(first, second), 3) for first, second in zip(reference, actual)
    ]
    if len(scores) < 4:
        return False, scores
    return all(score >= threshold for score in scores), scores


def _preset_scroll_delta(previous, current) -> float | None:
    """匹配相邻两帧的重叠区域, 返回列表向上移动的 1080p 像素数。"""
    height = current.shape[0]
    # 避开顶部渐隐区, 用当前帧上半部在前一帧中沿 Y 轴查找。
    margin = height // 16
    template = current[margin : height // 2 - margin]
    scores = cv.matchTemplate(previous[margin:], template, cv.TM_CCOEFF_NORMED)
    _, score, _, (_, shift) = cv.minMaxLoc(scores)
    if score < PRESET_SCROLL_MATCH_THRESHOLD:
        return None
    top, bottom = PRESET_SCROLL_VIEW_Y
    scale = (bottom - top) * 1080 / height
    # 排除主峰附近的响应, 只比较相隔至少半行的候选位移。
    distant = np.abs(np.arange(len(scores)) - shift) * scale >= 90
    if np.any(scores[distant] >= max(PRESET_SCROLL_MATCH_THRESHOLD, score - 0.05)):
        return None
    return shift * scale


def select_ticket_rows(boxes, x_min, x_max, station_total, frame_height: float = 1080):
    """从 OCR 结果里挑出站点票号列, 过滤过场/战斗界面的杂数字.

    行距阈值按 frame_height / 1080.0 等比例缩放, 适配 1080p/1440p/2160p.
    """
    rows = {}
    for box in boxes:
        text = box.name.strip()
        if not re.fullmatch(r"\d{1,2}", text):
            continue
        if getattr(box, "confidence", 1.0) < 0.8:
            continue
        if not (x_min <= box.x <= x_max):
            continue
        station = int(text)
        if 1 <= station <= station_total:
            rows[station] = box
    ordered = sorted(rows.items(), key=lambda item: item[1].y)
    if len(ordered) < 2:
        return {}
    stations = [station for station, _box in ordered]
    gaps = [b.y - a.y for (_, a), (_, b) in zip(ordered, ordered[1:])]
    # 允许 OCR 漏一行: 站序步长 1-2, 行距 1-2 个票高(随分辨率等比缩放).
    if any(not 1 <= later - earlier <= 2 for earlier, later in zip(stations, stations[1:])):
        return {}
    scale = (frame_height or 1080.0) / 1080.0
    min_gap = 110.0 * scale
    max_gap = 330.0 * scale
    if any(not min_gap <= gap <= max_gap for gap in gaps):
        return {}
    return rows


def normalize_route(value):
    """保留有效路线，兼容旧限时环线名称，无有效值时使用默认路线。"""
    if value in LEGACY_SPECIAL_ROUTES:
        return ROUTE_SPECIAL
    if value in ROUTES:
        return value
    return DEFAULT_ROUTE


RE_NPC_NAME = re.compile(r"浮游小姐")

MSG_NO_CONFIG = "站点准备页未找到[开始挑战], 请确认目标站序正确且已完成配队"


class RoundAbort(Exception):
    """单轮中止: 由 do_run 记为失败并停止任务。"""


class TracklessRealmTask(NTEOneTimeTask, BaseCombatTask):
    """自动轨外之境: 选路线/站序, 自动战斗清站, 支持连续多站与预设编队。"""

    CONF_ROUTE = "目标路线"
    CONF_AUTO_START = "从最低未满星站开始"
    CONF_START_STATION = "起始站序"
    CONF_STATION_COUNT = "连打站数"
    CONF_UPPER_TEAM = "上行线预设队伍"
    CONF_LOWER_TEAM = "下行线预设队伍"
    CONF_CLAIM_REWARD = "满星后自动领取奖励"

    RE_TIMER = re.compile(r"(\d{1,2})\s*[:：]\s*(\d{2})")
    TRIGGER_WALK_TIMEOUT = 12
    TRIGGER_SWEEP_ATTEMPTS = 6
    CLEARED_IDLE_CHECKS = 4
    NPC_SEEK_ATTEMPTS = 12
    NPC_APPROACH_STEP_SECONDS = 0.35
    NPC_DOOR_TRACK_SECONDS = 12
    NPC_STALLED_STEPS = 2
    NPC_MAX_SWEEPS = 2
    # 连续这么多次寻路都碰不到浮游小姐时, 改走路线图直选下一站
    NPC_SEEK_FAILURES_BEFORE_MAP = 4
    # 短移 + 中键重居中只改变观察方向，不保证固定角度或扫满一周。
    NPC_LOOK_DIRECTIONS = ("d",) * 8
    NPC_LOOK_STEP_SECONDS = 0.18
    NPC_LOOK_SETTLE = 0.7
    STATION_MAX_SECONDS = 12 * 60
    COMBAT_MAX_TIME = 600
    HALF_SWITCH_WAIT = 20
    PANEL_WAIT_TIMEOUT = 150
    LOADING_WAIT_TIMEOUT = 60
    PRESET_VERIFY_RETRIES = 2
    CLAIM_SCROLL_MAX = 20
    CLAIM_IDLE_SCROLLS = 3
    # 准备页刚打开时头像可能仍在淡入，有限次刷新画面后再报空位。
    FORMATION_CHECKS = 3
    FORMATION_SETTLE = 0.6

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._confirm_dialog_stuck = 0
        self._preset_baselines = {}
        self._watch_line_switch = False
        self._line_poll_timer = None
        self._lower_handoff = False
        # 玩法文案与坐标标定只对国服简中客户端有效, 框架按此属性隐藏任务。
        self.supported_languages = ["zh_CN"]
        self.name = "轨外之境"
        self.icon = task_icon("ghost_train")
        self.description = "先配置内置轴或外置轴, 再从大世界启动。可从最低未满星站或指定站点连打。"
        self.instructions = (
            "<b>1. 先为出战角色配置战斗轴（出招表）</b>\n"
            "打开「角色中心」, 在「角色管理」中为出战角色录入识别特征。"
            "上下行使用不同阵容时, 请关闭「队伍管理」里的「固定」。\n"
            "• 内置轴随软件安装。在「角色管理」中选中角色, 在「出招表」里选择对应的「内置代码」。\n"
            "• 外置轴请在「队伍管理」中从「工坊」导入, 或点「导入」选择可信的 ZIP 包。"
            "核对方案中的角色和出招表后点「应用方案」。"
            "外置代码会在本机运行, 请只安装可信来源的轴。\n\n"
            "<b>2. 选择路线并准备队伍</b>\n"
            "默认选「限时环线」, 赛季更名后仍选这一项。尚未解锁时, 先选「节理环线」通关全日路线。\n"
            "挑战限时环线前, 在游戏「预设编队」中保存两支满员队伍。"
            f"在任务设置里分别为上下行{PRESET_SELECTION_HINT}。"
            f"默认上行第 {DEFAULT_UPPER_TEAM} 队, 下行第 {DEFAULT_LOWER_TEAM} 队。"
            "队名不影响选择, 滚动时只计算满员队伍。游戏预设只负责选人, 不会安装战斗轴。\n\n"
            "<b>3. 设置站点并启动</b>\n"
            "默认从最低未满三星的站点开始。要指定站点, 请关闭「从最低未满星站开始」, "
            "再填「起始站序」（1 为始发站）。首次建议将「连打站数」设为 1。\n"
            "回到大世界, 在「手动」页启动「轨外之境」。任务会自动前往站点、编队并挑战。"
            "若头像复验失败, 请检查上下行预设序号和队员。若未识别到角色, 请检查角色特征。\n\n"
            "<b>4. 连打与领奖</b>\n"
            "清站后任务会寻找浮游小姐前往下一站, 多次找不到时会尝试从路线图选站。"
            "连打最多到路线末站。如需领取累计奖励, 请开启「满星后自动领取奖励」。\n\n"
            '任务作者 <a href="https://github.com/os233">os233</a>'
        )
        self.default_config.update(
            {
                self.CONF_ROUTE: DEFAULT_ROUTE,
                self.CONF_AUTO_START: True,
                self.CONF_START_STATION: 1,
                self.CONF_STATION_COUNT: 12,
                self.CONF_UPPER_TEAM: DEFAULT_UPPER_TEAM,
                self.CONF_LOWER_TEAM: DEFAULT_LOWER_TEAM,
                self.CONF_CLAIM_REWARD: False,
            }
        )
        self.config_type.update(
            {
                self.CONF_ROUTE: {
                    "type": "drop_down",
                    "options": list(ROUTES),
                },
                self.CONF_AUTO_START: {},
                self.CONF_START_STATION: {
                    "min": 1,
                    "max": 12,
                },
                self.CONF_STATION_COUNT: {
                    "min": 1,
                    "max": 12,
                },
                self.CONF_UPPER_TEAM: {
                    "min": PRESET_MIN_TEAM,
                    "max": PRESET_MAX_TEAM,
                },
                self.CONF_LOWER_TEAM: {
                    "min": PRESET_MIN_TEAM,
                    "max": PRESET_MAX_TEAM,
                },
                self.CONF_CLAIM_REWARD: {},
            }
        )
        self.config_description.update(
            {
                self.CONF_ROUTE: "默认限时环线；未解锁时请选择节理环线（全日路线）",
                self.CONF_AUTO_START: "打开时忽略起始站序, 从最低未满星站开始打",
                self.CONF_START_STATION: "关闭自动选站时从第几站开始 (1 = 始发站)",
                self.CONF_STATION_COUNT: "从起始站开始连续挑战的站数 (12 = 打到最后一站)",
                self.CONF_UPPER_TEAM: f"上行线套用的预设队伍（{PRESET_SELECTION_HINT}）",
                self.CONF_LOWER_TEAM: f"下行线套用的预设队伍（{PRESET_SELECTION_HINT}）",
                self.CONF_CLAIM_REWARD: ("打开后满星时在路线图自动打开累计奖励面板并逐项领取"),
            }
        )
        # 注意: 任务构造时 self.config 尚未创建 (框架稍后 load_config), 旧赛季名
        # 迁移放到 run() 里做, 见 _migrate_route_config。

    def run(self):
        self.info.pop("Error", None)
        self.info.pop("Warning", None)
        super().run()
        self.start_rounds()
        self._reset_combat_state()
        self._confirm_dialog_stuck = 0
        self._preset_baselines = {}
        self._migrate_route_config()
        try:
            self.do_run()
        except TaskDisabledException:
            raise
        except RoundAbort as e:
            self.log_warning(f"轨外之境任务中止: {e}")
        except Exception as e:
            self.log_error("轨外之境任务出错", e, notify=True)
            raise

    # ── 主流程 ───────────────────────────────────────────────────────

    def do_run(self):
        route = self.resolve_route()
        station_total = ROUTE_STATION_COUNT[route]
        self.info_set("目标路线", route)

        self.leave_station_if_inside()
        self.ensure_main(in_world=True)
        self.open_rail_realm_page()
        self.travel_to_platform(route)
        self.open_route_panel()
        self.select_route(route)

        if bool(self.config.get(self.CONF_AUTO_START, True)):
            start = self.find_first_unfull_station(station_total)
            if start is None:
                self.log_info("轨外之境没有未满星站点, 本次无需挑战")
                self.claim_rewards_if_full(route)
                self.close_route_panel()
                return True
        else:
            start = int(self.config.get(self.CONF_START_STATION, 1) or 1)
        count = int(self.config.get(self.CONF_STATION_COUNT, 1) or 1)
        start = min(max(1, start), station_total)
        count = max(1, min(count, station_total - start + 1))
        stations = list(range(start, start + count))
        self.info_set("计划站序", f"{stations[0]} ~ {stations[-1]}")
        self.log_info(f"轨外之境: 路线={route}, 站序={stations}")
        completed = []
        try:
            for idx, station in enumerate(stations):
                last = idx == len(stations) - 1
                self.info_set("当前站点", f"第{station}站")
                try:
                    self.run_station(route, station, first=(idx == 0))
                    completed.append(station)
                    self.add_success()
                    self._scan_after_station_clear()
                    if not last:
                        if not self.advance_station(route, station + 1):
                            # NPC 对话判定行程应结束 (无[去下一站]): 提前收尾,
                            # 不把剩余计划站点当失败。
                            remaining = stations[idx + 1 :]
                            self.log_info(f"对话判定行程结束, 跳过剩余计划站点: {remaining}")
                            self.info_set("计划站序", f"{stations[0]} ~ {station}")
                            break
                    else:
                        self.exit_run()
                except TaskDisabledException:
                    raise
                except Exception as e:
                    if station not in completed:
                        self.add_failed(f"第{station}站: {e}")
                    raise
        finally:
            self.info_set("当前站点", None)
            self.finish_info(completed)
        self.log_info(f"轨外之境完成, 已挑战站点: {completed}")
        if completed and self.config.get(self.CONF_CLAIM_REWARD, False):
            self.claim_rewards_after_run(route)
        return True

    def claim_rewards_after_run(self, route: str):
        """打完站后回到路线图再查一次满星奖励, 失败不影响任务成功。"""
        try:
            self.ensure_route_panel(route)
            self.select_route(route)
            self.claim_rewards_if_full(route)
            self.close_route_panel()
        except Exception as e:
            self.log_warning(f"收尾检查满星奖励失败: {e}")

    def finish_info(self, completed):
        """收尾: 异常中止时若仍被困在站点内, 走 ESC 菜单退出到站台。"""
        try:
            if self.read_wave() is not None or self.read_station_line():
                self.log_warning("任务中止时仍在站点内, 尝试 ESC 菜单退出")
                self.esc_exit_station()
        except Exception as e:
            self.log_warning(f"收尾退出站点失败 (可手动退出): {e}")

    def esc_exit_station(self) -> bool:
        """站内 ESC 菜单点[退出]并确认, 连续三次读不到站点 HUD 才算回到站台."""
        for _ in range(4):
            if self.read_wave() is None and not self.read_station_line():
                return True
            self.send_key("esc", after_sleep=1.5)
            exits = self._ocr_region(ESC_QUIT_BOX, "esc_quit", match=re.compile(r"退\s*出"))
            btn = exits[0] if exits else None
            if btn is not None:
                # 菜单项的可点区域是文字上方的圆形图标, 点文字无效
                icon = self.box_of_screen(
                    btn.x / self.width,
                    max(0.0, (btn.y - btn.height * 1.5) / self.height),
                    (btn.x + btn.width) / self.width,
                    btn.y / self.height,
                    name="esc_quit_icon",
                )
                self.operate_click(icon, after_sleep=1.5)
                confirm_box = self.box_of_screen(*CONFIRM_OK_BOX, name="confirm_ok")
                ok = self.find_confirm(confirm_box)
                if ok is None:
                    confirms = self.ocr(
                        box=confirm_box,
                        match=re.compile(r"确\s*认"),
                    )
                    ok = confirms[0] if confirms else None
                if ok is not None:
                    self.operate_click(ok, after_sleep=2.5)
            if all(self.read_wave() is None and not self.read_station_line() for _ in range(3)):
                return True
            self.sleep(0.8)
        self.send_key("esc", after_sleep=1)
        return self.read_wave() is None and not self.read_station_line()

    def validate_config(self, key, value):
        """旧赛季环线名在加载/保存时放行, 由 _migrate_route_config 归一。

        框架按 config_type.options 校验下拉值, 不在列表里的旧名会被重置成默认
        路线; 赛季换名后老配置会因此被悄悄改回节理环线, 这里显式兼容。
        """
        if key == self.CONF_ROUTE and value in LEGACY_SPECIAL_ROUTES:
            return None
        return super().validate_config(key, value)

    def _migrate_route_config(self):
        """把旧配置里的赛季名 (霜寒/云巢/特别路线) 落成「限时环线」。"""
        raw = self.config.get(self.CONF_ROUTE, DEFAULT_ROUTE)
        normalized = normalize_route(raw)
        if normalized != raw:
            self.config[self.CONF_ROUTE] = normalized # type: ignore
            self.log_info(f"路线配置 {raw} 迁移为 {normalized}")

    def resolve_route(self) -> str:
        raw = self.config.get(self.CONF_ROUTE, DEFAULT_ROUTE)
        route = normalize_route(raw)
        if route != raw:
            self.log_info(f"路线配置 {raw} 归一到 {route}")
        return route

    # ── 入口: 大世界 → 探索指南 → 轨外之境页签 ────────────────────────

    def _ocr_region(self, region, name: str, **kwargs):
        return self.ocr(box=self.box_of_screen(*region, name=name), **kwargs)

    def open_rail_realm_page(self):
        """打开 F1 探索指南并切到轨外之境页签。"""

        def action():
            self.ensure_main(in_world=True)
            # 上一次中止可能停在站点/准备页/路线图, 这些状态都会吃掉 F1。
            self.leave_station_if_inside()
            self.leave_station_panels()
            self.open_f1_domain()
            self.sleep(0.5)
            tab = self._ocr_region(
                GUIDE_TAB_BOX, "rail_realm_tab", match=re.compile(".*轨外.*", re.IGNORECASE)
            )
            if tab is None:
                return False
            self.operate_click(tab, after_sleep=1.5)
            return self.wait_route_page()

        if self.retry_on_action(action, self.ensure_main, attempt=2):
            return
        self.log_error("无法打开轨外之境页签", notify=True)
        raise RoundAbort("guide tab")

    def wait_route_page(self):
        """轨外之境页签的特征: 存在环线名称 OCR (节理环线/霜寒环线)。"""
        return self.wait_until(
            lambda: self._ocr_region(ROUTE_LABEL_BOX, "route_labels", match=RE_ROUTE_NAME),
            time_out=8,
            raise_if_not_found=False,
            settle_time=0.3,
        )

    # ── 大地图传送 ───────────────────────────────────────────────────

    def travel_to_platform(self, route: str):
        """点击目标环线的[前往], 在大地图点[传送]到轨外之境站台。"""
        goto = self.find_route_goto(route)
        if goto is None:
            self.log_error(f"未找到 {route} 的[前往]按钮 (可能未解锁或已过期)", notify=True)
            raise RoundAbort("goto button")
        self.operate_click(goto, after_sleep=2)

        if not self.wait_until(
            lambda: self._ocr_region(MAP_TITLE_BOX, "map_title", match=re.compile("轨外之境")),
            time_out=10,
            raise_if_not_found=False,
        ):
            self.log_error("点击[前往]后未出现大地图弹窗", notify=True)
            raise RoundAbort("map popup")

        tp = self.wait_until(
            lambda: self.find_confirm(
                box=self.box_of_screen(*TELEPORT_BTN_BOX, name="teleport_btn")
            ),
            time_out=8,
            raise_if_not_found=False,
        )
        if tp is None:
            self.log_error("大地图上未找到[传送]按钮", notify=True)
            raise RoundAbort("teleport button")
        self.operate_click(tp, after_sleep=3)
        self.log_info("已点击传送, 等待到达轨外之境站台")
        # 传送落地会自动打开路线图面板 (面板盖住世界 HUD), 面板出现才算到位
        if not self.wait_until(
            self.is_route_panel_open,
            time_out=self.LOADING_WAIT_TIMEOUT,
            raise_if_not_found=False,
        ):
            self.log_error("传送后等待进入站台超时", notify=True)
            raise RoundAbort("teleport load")
        self.sleep(1)

    def find_route_goto(self, route: str) -> Box | None:
        """定位目标环线同一行的[前往]按钮。

        页面上两条环线各有一个[前往]; 用环线名 OCR 的 y 中心与按钮 y 中心
        就近匹配。限时环线每赛季改名, 按卡片位置取下方那条, 不匹配具体名字。
        """

        def find():
            labels = self._ocr_region(ROUTE_LABEL_BOX, "route_labels", match=RE_ROUTE_NAME)
            if not labels:
                return None
            if route == ROUTE_DAILY:
                label = next((b for b in labels if "节理" in b.name), None)
            else:
                label = max(labels, key=lambda b: b.center()[1])
            if label is None:
                return None
            box = self.box_of_screen(*GOTO_ROW_BOX, name="goto_buttons")
            buttons = self.find_confirms(box=box, threshold=0.72)
            if not buttons:
                return None
            best = min(buttons, key=lambda b: abs(b.center()[1] - label.center()[1]))
            # 只接受与目标环线名同一行的按钮, 不拿另一行的[前往]顶替
            if abs(best.center()[1] - label.center()[1]) > label.height * 3:
                return None
            return best

        return self.wait_until(find, time_out=6, raise_if_not_found=False, settle_time=0.3)

    # ── 站台: 与幽灵号列车交互打开路线图 ──────────────────────────────

    def ensure_route_panel(self, route: str):
        """退站后在站台恢复路线图, 淡入后重试一次再传送。"""
        if self.is_route_panel_open():
            return
        try:
            self.open_route_panel()
            return
        except RoundAbort:
            self.ensure_main(in_world=True)

        try:
            self.open_route_panel()
        except RoundAbort:
            self.open_rail_realm_page()
            self.travel_to_platform(route)
            self.open_route_panel()

    def open_route_panel(self):
        """走到列车门前按 F, 直到轨外之境路线图面板打开。"""

        def panel_open():
            return bool(
                self._ocr_region(ROUTE_PANEL_TITLE_BOX, "route_title", match=re.compile("轨外之境"))
            )

        if self.wait_until(panel_open, time_out=3, raise_if_not_found=False, settle_time=0.3):
            return
        for attempt in range(4):
            self.log_info("寻找幽灵号列车交互点")
            self.walk_until_interac(direction="w", time_out=6, raise_if_not_found=False)
            if panel_open():
                return
            self.send_interac(handle_claim=False)
            if self.wait_until(panel_open, time_out=5, raise_if_not_found=False):
                return
        self.log_error("无法打开轨外之境路线图 (未找到列车交互点)", notify=True)
        raise RoundAbort("route panel")

    def is_route_panel_open(self) -> bool:
        """路线图面板: 只认右侧站点票号列。

        "轨外之境"标题在探索指南页/准备页都有, 不能作为面板判据; 战斗界面也
        没有票号列, 不会被误判成回路线图。
        """
        if self.is_prep_open():
            return False
        return bool(self.read_visible_station_numbers())

    def select_route(self, route: str):
        """路线图面板切到配置的环线 (面板会记住上次查看的环线)。"""
        card = ROUTE_CARD_POS[route]
        self.operate_click(*card, after_sleep=1.5)

    # ── 满星累计奖励: 模板优先, 入口红点 + 逐项领取 ──────────────────

    def find_reward_entry(self):
        return self.find_one(
            Labels.trackless_reward_entry,
            box=self.box_of_screen(*REWARD_ENTRY_BOX, name="reward_entry"),
            threshold=0.72,
        )

    def is_reward_panel_open(self) -> bool:
        return bool(
            self.ocr(
                box=self.box_of_screen(0.120, 0.120, 0.920, 0.920, name="reward_panel"),
                match=re.compile("累计获得|领取"),
            )
        )

    def open_reward_panel(self) -> bool:
        entry = self.wait_until(
            self.find_reward_entry,
            time_out=5,
            raise_if_not_found=False,
            settle_time=0.3,
        )
        if entry is None:
            self.log_info("路线图没有可领取的满星奖励入口")
            return False
        self.operate_click(entry, after_sleep=1.2)
        if self.wait_until(
            self.is_reward_panel_open,
            time_out=6,
            raise_if_not_found=False,
            settle_time=0.3,
        ):
            return True
        self.log_warning("点击奖励入口后未出现累计奖励面板")
        return False

    def claim_all_rewards(self) -> int:
        """逐项领取累计奖励, 每轮重新匹配按钮; 返回领取次数。"""
        if not self.config.get(self.CONF_CLAIM_REWARD, False):
            return 0
        if not self.open_reward_panel():
            return 0
        claimed = 0
        idle_scrolls = 0
        for _ in range(self.CLAIM_SCROLL_MAX):
            buttons = (
                self.find_feature(
                    Labels.f1_activity_mission,
                    box=self.box_of_screen(*CLAIM_BUTTON_BOX, name="claim_buttons"),
                    threshold=0.72,
                    limit=8,
                )
                or []
            )
            if buttons:
                idle_scrolls = 0
                for button in buttons:
                    self.operate_click(button, after_sleep=0.5)
                    claimed += 1
                continue
            idle_scrolls += 1
            if idle_scrolls >= self.CLAIM_IDLE_SCROLLS:
                break
            self.scroll(*REWARD_SCROLL_POS, -3)
            self.sleep(0.6)
        self.operate_click(*REWARD_CLOSE_POS, after_sleep=1.0)
        if self.is_reward_panel_open():
            self.send_key("esc", after_sleep=1.0)
        self.log_info(f"满星奖励已领取 {claimed} 项")
        return claimed

    def claim_rewards_if_full(self, route: str):
        """路线图已打开时, 满星才尝试领取 (先读票头总星数, 读不出再全表扫描)。"""
        if not self.config.get(self.CONF_CLAIM_REWARD, False):
            return
        station_total = ROUTE_STATION_COUNT[route]
        expected_total = station_total * 3
        total = self.read_star_total(expected_total)
        if total == expected_total:
            self.log_info(f"票头星数 {total}/{expected_total}, 已满星, 直接领取奖励")
            self.claim_all_rewards()
            return
        if total is not None:
            self.log_info(f"票头星数 {total}/{expected_total}, 未满星, 跳过奖励领取")
            return
        if self.find_first_unfull_station(station_total) is not None:
            return
        self.claim_all_rewards()

    def is_prep_open(self) -> bool:
        """站点准备页特征: 右下角[开始挑战]按钮 (路线图同屏也有第N站标题, 不能当依据)。"""
        boxes = self.ocr(box=self.box_of_screen(0.74, 0.84, 0.998, 0.985, name="prep_start"))
        return "开始挑战" in "".join(box.name for box in boxes)

    def close_route_panel(self):
        """关闭路线图/准备页 (右上角 X), 回到站台大世界。"""
        for _ in range(3):
            if not self.is_route_panel_open():
                return
            self.operate_click(*PANEL_CLOSE_POS, after_sleep=1.5)
        self.log_warning("路线图面板可能未关闭")

    def leave_station_panels(self):
        """关掉准备页/路线图, 让 F1 能打开探索指南 (中止后重跑时会残留)。"""
        for _ in range(4):
            if self.is_prep_open():
                self.operate_click(*PANEL_CLOSE_POS, after_sleep=1.2)
            elif self.is_route_panel_open():
                self.operate_click(*PANEL_CLOSE_POS, after_sleep=1.2)
            else:
                return

    # ── 站点票列表: 星数扫描与选站 (见 trackless-realm-notes) ──────────────

    def read_star_total(self, expected_total=None):
        boxes = self._ocr_region(STAR_TOTAL_BOX, "star_total")
        return parse_star_total("".join(box.name for box in boxes), expected_total=expected_total)

    def read_visible_station_numbers(self):
        """站点票列表里可见的站点数字框 {站序: Box}, 仅认票号列并按分辨率缩放行距."""
        boxes = self._ocr_region(STAR_LIST_BOX, "station_tickets")
        return select_ticket_rows(
            boxes,
            self.width * 0.855,
            self.width * 0.905,
            ROUTE_STATION_COUNT[ROUTE_SPECIAL],
            frame_height=self.height,
        )

    def _star_row_counts(self, number_box):
        """站点数字下方三颗星的归一化金色像素数 (按面积比折算回 1080p 等效值)."""
        frame = self.frame
        y = int(number_box.y) + round(STAR_Y_OFFSET * self.height / 1080)
        radius = max(8, round(STAR_PATCH_RADIUS * self.width / 1920))
        area_scale = (1920.0 / (self.width or 1920)) * (1080.0 / (self.height or 1080))
        counts = []
        for ratio in STAR_X_RATIOS:
            x = int(self.width * ratio)
            patch = frame[max(0, y - radius) : y + radius, max(0, x - radius) : x + radius]
            counts.append(count_gold_pixels(patch, scale_factor=area_scale))
        return counts

    def _scroll_station_list_to_top(self):
        top_station = None
        stalled = 0
        for _ in range(8):
            self.scroll_relative(0.92, 0.55, 20)
            self.sleep(1.0)
            visible = self.read_visible_station_numbers()
            current_top = min(visible) if visible else None
            if current_top == 1:
                break
            if current_top is None:
                stalled += 1
                if stalled >= 3:
                    break
                continue
            if current_top == top_station:
                stalled += 1
                if stalled >= 2:
                    break
            else:
                stalled = 0
                top_station = current_top
        self.sleep(1.0)

    def scan_station_stars(self, station_total: int, stop_at_unfull: bool = False):
        """滚到票列表顶部后逐屏读星, 返回 ({站序: [三星像素数]}, 提前判定站号)."""
        scan = {}
        list_box = self.box_of_screen(*STAR_LIST_BOX)
        top = list_box.y + list_box.height * 0.10
        bottom = list_box.y + list_box.height * 0.90
        self._scroll_station_list_to_top()
        top_margin = round(20 * self.height / 1080)
        margin = round(STAR_EDGE_MARGIN * self.height / 1080)
        early_station = None
        for _ in range(STAR_SCAN_MAX_STEPS):
            for _read in range(2):
                for station, box in self.read_visible_station_numbers().items():
                    star_y = box.y + round(STAR_Y_OFFSET * self.height / 1080)
                    if not (top + top_margin <= star_y <= bottom - margin):
                        continue
                    counts = self._star_row_counts(box)
                    previous = scan.get(station)
                    scan[station] = (
                        [max(old, new) for old, new in zip(previous, counts)]
                        if previous
                        else counts
                    )
                self.sleep(0.4)
            if stop_at_unfull:
                early_station = first_unfull_in_scanned_prefix(scan, station_total)
                if early_station is not None:
                    break
            if len(scan) >= station_total:
                break
            self.scroll_relative(0.92, 0.55, STAR_SCAN_SCROLL)
            self.sleep(1.0)
        return scan, early_station

    def find_first_unfull_station(self, station_total: int):
        scan, early_station = self.scan_station_stars(station_total, stop_at_unfull=True)
        if early_station is not None:
            self.log_info(f"站点星数(扫描到第{early_station}站): {scan}; 从第{early_station}站开始")
            return early_station
        station = first_unfull_station(scan, station_total)
        if station is not None:
            self.log_info(f"站点星数: {scan}; 从第{station}站开始")
            return station
        expected_total = station_total * 3
        # 扫描不完整时若顶部连续站确认满星, 直接从 k+1 站继续 (见 trackless-realm-notes).
        verified = verified_full_prefix(scan, station_total)
        if verified >= station_total:
            self.log_info(f"全部 {station_total} 站满星, 本次无需挑战")
            return None
        if verified > 0:
            self.log_warning(
                f"星数扫描不完整 ({len(scan)}/{station_total} 站), "
                f"第 1~{verified} 站已确认满星, 从第{verified + 1}站开始"
            )
            return verified + 1
        total = self.read_star_total(expected_total)
        if total is not None and total < expected_total:
            # 星数按站序连续获得, 总星数整除 3 后 +1; 与扫描已确认的满星数
            # 交叉核对, OCR 兜底不应小于扫描事实。
            scanned_full = sum(
                1
                for counts in scan.values()
                if len(counts) == 3
                for count in counts
                if count >= STAR_MIN_GOLD_PIXELS
            )
            if total < scanned_full:
                self.log_warning(
                    f"总星数 OCR ({total}) 小于扫描已确认满星数 ({scanned_full}), 不可信"
                )
                total = None
        if total is not None and total < expected_total:
            fallback = total // 3 + 1
            self.log_warning(
                f"星数扫描不完整 ({len(scan)}/{station_total} 站), 按总星数 {total} "
                f"从第{fallback}站开始"
            )
            return min(fallback, station_total)
        if total is not None:
            return None
        fallback = int(self.config.get(self.CONF_START_STATION, 1) or 1)
        self.log_warning(f"无法读取站点星数, 回退到配置起始站序 {fallback}")
        return fallback

    def select_floor(self, station: int) -> bool:
        """按可见站号向目标滚动, 视野重复时提前回退。"""
        visits = {}
        scale_h = self.height / 1080.0
        for _ in range(STAR_SCAN_MAX_STEPS):
            numbers = self.read_visible_station_numbers()
            box = numbers.get(station)
            if box is not None:
                click_rx = (box.x + box.width / 2) / self.width
                for offset in (round(70 * scale_h), round(40 * scale_h), int(box.height / 2)):
                    click_ry = min(0.99, (box.y + offset) / self.height)
                    self.operate_click(click_rx, click_ry, after_sleep=1.2)
                    if self.wait_until(
                        self.is_prep_open,
                        time_out=6,
                        raise_if_not_found=False,
                        settle_time=0.3,
                    ):
                        return True
                return False
            visible = tuple(sorted(numbers))
            visits[visible] = visits.get(visible, 0) + 1
            if visits[visible] >= 3:
                break
            upward = not visible or station < visible[0]
            self.scroll_relative(0.92, 0.55, 20 if upward else STAR_SCAN_SCROLL - 2)
            self.sleep(0.9)
        return False

    # ── 预设编队: 进入编队界面, 上下行各套一支队伍并核验头像 ───────────

    def is_character_ui_open(self) -> bool:
        return bool(
            self._ocr_region(
                CHAR_UI_MARK_BOX, "char_ui_tabs", match=re.compile("预设编队|角色列表")
            )
        )

    def open_character_ui(self) -> bool:
        """点准备页编队头像进入角色界面 (已打开则直接返回)。

        点头像会摘掉该位角色, 由后续预设回填; 只点一次同一位置, 不点另一行。
        """
        if self.is_character_ui_open():
            return True
        x = round(FORMATION_AVATAR_X[0] * self.width / 1920)
        y = round(FORMATION_AVATAR_Y["上行线"] * self.height / 1080)
        for _attempt in range(2):
            self.operate_click(x, y, after_sleep=1.0)
            # 界面淡入/切换有延迟, 轮询而不是立刻补点另一行。
            for _ in range(8):
                if self.is_character_ui_open():
                    return True
                self.sleep(0.4)
        return False

    def open_preset_tab(self) -> bool:
        for _ in range(3):
            tabs = self.ocr(
                box=self.box_of_screen(0.14, 0.09, 0.32, 0.20, name="preset_tab"),
                match=re.compile("预设编队"),
            )
            if tabs:
                self.operate_click(tabs[0], after_sleep=1.0)
                return True
            self.sleep(0.6)
        return False

    def close_character_ui(self) -> bool:
        """关掉编队界面并确认回到准备页。

        页签 OCR 在淡出期间仍命中, 每次点击后以[开始挑战]是否出现为准。
        """
        x = round(CHAR_UI_CLOSE[0] * self.width)
        y = round(CHAR_UI_CLOSE[1] * self.height)
        for _ in range(3):
            if self.is_prep_open():
                return True
            if not self.is_character_ui_open():
                break
            self.operate_click(x, y, after_sleep=1.0)
            if self.wait_until(
                self.is_prep_open, time_out=3, raise_if_not_found=False, settle_time=0.2
            ):
                return True
        return self.is_prep_open()

    def _avatar_crop(self, center_x, center_y, radius=AVATAR_CROP_RADIUS):
        frame = self.frame
        cx = round(center_x * self.width / 1920)
        cy = round(center_y * self.height / 1080)
        radius = max(16, round(radius * self.width / 1920))
        return frame[max(0, cy - radius) : cy + radius, max(0, cx - radius) : cx + radius]

    def read_preset_avatar_hists(self, team: int, avatar_y: float | None = None):
        if avatar_y is None:
            avatar_y = PRESET_AVATAR_Y[team]
        return [avatar_histogram(self._avatar_crop(x, avatar_y)) for x in PRESET_AVATAR_X]

    def read_formation_avatar_hists(self, line: str):
        y = FORMATION_AVATAR_Y[line]
        return [avatar_histogram(self._avatar_crop(x, y)) for x in FORMATION_AVATAR_X]

    def _read_formation_without_hover(self, read, line: str, preset_y: float | None = None):
        """首站取样时，如果鼠标压着待比对的头像，暂移到顶部空白处（不点击）。"""
        from win32api import GetCursorPos

        from src.interaction.NTEInteraction import NTEInteraction

        interaction = self.executor.interaction

        def read_fresh():
            self.next_frame()
            return read()

        if not isinstance(interaction, NTEInteraction):
            return read_fresh()
        cursor_x, cursor_y = GetCursorPos()
        origin_x, origin_y = interaction.capture.get_abs_cords(0, 0)
        x = (cursor_x - origin_x) * 1920 / self.width
        y = (cursor_y - origin_y) * 1080 / self.height

        def over_row(xs, row_y):
            return abs(y - row_y) <= FORMATION_SLOT_RADIUS and any(
                abs(x - center) <= FORMATION_SLOT_RADIUS for center in xs
            )

        if not (
            over_row(FORMATION_AVATAR_X, FORMATION_AVATAR_Y[line])
            or (preset_y is not None and over_row(PRESET_AVATAR_X, preset_y))
        ):
            return read_fresh()

        def park_and_read():
            park = interaction.capture.get_abs_cords(
                round(self.width * 0.5), round(self.height * 0.035)
            )
            interaction._cursor_sync.set_cursor_pos(park)
            self.sleep(0.18)
            return read_fresh()

        return self.operate(park_and_read, restore_cursor=True)

    def verify_formation(self, line: str, team: int, avatar_y: float | None = None):
        """逐位比对头像, 成功时保留同一干净帧的预设基准。"""
        if avatar_y is None:
            avatar_y = PRESET_AVATAR_Y[team]

        def compare():
            baseline = self.read_preset_avatar_hists(team, avatar_y=avatar_y)
            matched, scores = compare_avatar_series(
                baseline, self.read_formation_avatar_hists(line)
            )
            if matched:
                self._preset_baselines.setdefault((line, team), baseline)
            return matched, scores

        return self._read_formation_without_hover(compare, line, avatar_y)

    def _preset_list_at_top(self) -> bool:
        frame = self.frame
        if frame is None:
            return False
        height, width = frame.shape[:2]
        x1, y1, x2, y2 = PRESET_SCROLL_TOP_BOX
        strip = frame[
            round(y1 * height / 1080):round(y2 * height / 1080),
            round(x1 * width / 1920):round(x2 * width / 1920),
            :3,
        ]
        if not strip.size:
            return False
        low = strip.min(axis=2)
        neutral = (low >= 145) & (strip.max(axis=2) - low <= 15)
        # 多列几乎从头到底都是亮灰才算滑块，排除零星高光。
        return bool((neutral.mean(axis=0) >= 0.9).mean() >= 0.28)

    def ensure_preset_row_visible(self, team: int, *, baseline=None) -> float | None:
        """首次按列表顺序定位满员预设, 后续按四人头像查找重排后的预设。"""
        if not PRESET_MIN_TEAM <= team <= PRESET_MAX_TEAM:
            return None
        y = PRESET_AVATAR_Y.get(team)

        def full_row(row_y):
            return all(
                formation_slot_has_avatar(self._avatar_crop(x, row_y, FORMATION_SLOT_RADIUS))
                for x in PRESET_AVATAR_X
            )

        def matches(row_y):
            if not full_row(row_y):
                return False
            if baseline is None:
                return True
            row_hists = self.read_preset_avatar_hists(team, avatar_y=row_y)
            return compare_avatar_series(baseline, row_hists)[0]

        for attempt in range(PRESET_SCROLL_TOP_RETRIES + 1):
            self.next_frame()
            if self._preset_list_at_top():
                if y is not None and matches(y):
                    return y
                if y is None or baseline is not None:
                    break
            elif attempt < PRESET_SCROLL_TOP_RETRIES:
                self.scroll_relative(*PRESET_LIST_SCROLL_POS, 10)
            if attempt < PRESET_SCROLL_TOP_RETRIES:
                self.sleep(0.45)
        else:
            return None

        previous = None
        unchanged = 0
        offset = 0.0
        seen: list[float] = []
        top, bottom = PRESET_SCROLL_VIEW_Y
        for step in range(PRESET_SCROLL_DOWN_LIMIT + 1):
            if step:
                self.scroll_relative(*PRESET_LIST_SCROLL_POS, -2)
                self.sleep(0.45)
                self.next_frame()
            frame = self.frame
            height, width = frame.shape[:2]
            avatars = frame[
                round(height * top):round(height * bottom),
                round(width * 0.025):round(width * 0.30),
                :3,
            ]
            current = cv.resize(avatars, (96, 128), interpolation=cv.INTER_AREA)
            if previous is not None and cv.absdiff(previous, current).mean() < 1.0:
                unchanged += 1
            else:
                unchanged = 0
            if baseline is None and previous is not None:
                delta = _preset_scroll_delta(previous, current)
                if delta is None:
                    return None
                offset += delta
            previous = current

            for full, samples in groupby(range(*PRESET_ROW_SCAN_Y_RANGE), key=full_row):
                if not full:
                    continue
                rows = list(samples)
                row_y = round((rows[0] + rows[-1]) / 2)
                if not matches(row_y):
                    continue
                if baseline is not None:
                    return row_y
                # 在列表坐标中去重, 点击仍使用当前屏幕的行中心。
                list_y = row_y + offset
                if any(abs(list_y - prior) <= PRESET_ROW_DEDUP_PX for prior in seen):
                    continue
                seen.append(list_y)
                if step and len(seen) == team:
                    return row_y
            if step == 0 and baseline is None and y is None and len(seen) != len(PRESET_AVATAR_Y):
                return None
            if unchanged >= 2:
                break
        return None

    def apply_preset_line(self, line: str, team: int) -> bool:
        """无条件套用一次预设队伍再核验。

        进界面时点编队头像会把该位角色摘下, 只有再套用预设才能回填; 因此这里
        不做「已匹配就跳过」, 保证退出编辑界面时四个位置都是预设角色。
        首次按顶部槽位选取, 后续按首站基准定位。
        """
        hit_x = round(FORMATION_ROW_HIT[line][0] * self.width / 1920)
        hit_y = round(FORMATION_ROW_HIT[line][1] * self.height / 1080)
        avatar_x = round(PRESET_AVATAR_X[0] * self.width / 1920)
        matched = False
        scores = []
        for attempt in range(self.PRESET_VERIFY_RETRIES):
            self.log_info(f"{line} 套用预设队伍{team} (第{attempt + 1}次)")
            self.operate_click(hit_x, hit_y, after_sleep=0.7)
            avatar_y_1080 = self.ensure_preset_row_visible(
                team, baseline=self._preset_baseline(line, team)
            )
            if avatar_y_1080 is None:
                self.log_error(
                    f"{line} 无法确认预设编队第{team}项：请检查列表是否回到顶部、队伍是否存满 4 人",
                    notify=True,
                )
                return False
            avatar_y = round(avatar_y_1080 * self.height / 1080)
            self.operate_click(avatar_x, avatar_y, after_sleep=1.4)
            matched, scores = self.verify_formation(line, team, avatar_y=avatar_y_1080)
            if not matched:
                self.sleep(1.5)
                matched, scores = self.verify_formation(line, team, avatar_y=avatar_y_1080)
            if matched:
                break
        if matched:
            self.log_info(f"{line} 已套用预设队伍{team} (头像相似度 {scores})")
        else:
            self.log_error(f"{line} 套用预设队伍{team}后头像核验不一致: {scores}", notify=True)
        return matched

    def _preset_baseline(self, line: str, team: int):
        return getattr(self, "_preset_baselines", {}).get((line, team))

    def verify_persisted_line(self, line: str, team: int) -> bool:
        """关掉编队界面后，以准备页真实编队对照首站的预设基准。"""
        baseline = self._preset_baseline(line, team)
        if baseline is None:
            self.log_error(f"{line} 缺少预设队伍{team}的头像基准", notify=True)
            return False
        matched, scores = False, []
        for _ in range(self.FORMATION_CHECKS):
            matched, scores = compare_avatar_series(
                baseline, self._read_formation_without_hover(
                    lambda: self.read_formation_avatar_hists(line), line
                )
            )
            if matched:
                break
            self.sleep(self.FORMATION_SETTLE)
        if not matched:
            self.log_error(f"{line} 准备页编队与预设队伍{team}不一致: {scores}", notify=True)
            return False
        return True

    def _preset_team(self, line: str) -> int:
        key, default = {
            "上行线": (self.CONF_UPPER_TEAM, DEFAULT_UPPER_TEAM),
            "下行线": (self.CONF_LOWER_TEAM, DEFAULT_LOWER_TEAM),
        }[line]
        value = self.config.get(key, default)
        if value is None or value == "":
            return default
        return max(PRESET_MIN_TEAM, min(PRESET_MAX_TEAM, int(value)))

    def _line_matches_preset(self, line: str) -> bool:
        baseline = self._preset_baseline(line, self._preset_team(line))
        y = FORMATION_AVATAR_Y[line]
        if baseline is None or not all(
            formation_slot_has_avatar(self._avatar_crop(x, y, FORMATION_SLOT_RADIUS))
            for x in FORMATION_AVATAR_X
        ):
            return False
        matched, _ = compare_avatar_series(baseline, self.read_formation_avatar_hists(line))
        return matched

    def verify_followup_formation(self, station: int) -> bool:
        """在准备页逐位核验, 仅重套不一致的行线。"""
        for attempt in range(self.FORMATION_CHECKS):
            self.next_frame()
            if self.is_prep_open() and self.frame is not None:
                changed = tuple(
                    line for line in FORMATION_AVATAR_Y if not self._line_matches_preset(line)
                )
                if not changed:
                    self.log_info(f"第{station}站上下行均与预设一致, 直接开始挑战")
                    return True
                if attempt + 1 == self.FORMATION_CHECKS:
                    self.log_info(f"第{station}站重新套用预设: {'、'.join(changed)}")
                    if self.ensure_preset_formation(lines=changed):
                        return True
                    break
            if attempt + 1 < self.FORMATION_CHECKS:
                self.sleep(self.FORMATION_SETTLE)
        self.log_error(f"第{station}站准备页预设编队核验未通过", notify=True)
        return False

    def ensure_preset_formation(self, *, lines: tuple[str, ...] = ("上行线", "下行线")) -> bool:
        """套用指定半场预设, 在关闭编队界面后核验。"""
        if not lines or any(line not in FORMATION_AVATAR_Y for line in lines):
            raise ValueError("至少指定一条行线, 仅支持上行线和下行线")
        teams = [(line, self._preset_team(line)) for line in lines]
        if not self.open_character_ui():
            self.log_error("无法打开角色编队界面, 跳过预设编队", notify=True)
            return False
        try:
            if not self.open_preset_tab():
                self.log_error("未找到[预设编队]页签", notify=True)
                return False
            applied = [self.apply_preset_line(line, team) for line, team in teams]
            if not all(applied):
                return False
        finally:
            if not self.close_character_ui():
                self.log_warning("角色编队界面可能未关闭")

        return all(self.verify_persisted_line(line, team) for line, team in teams)

    # ── 单站流程 ─────────────────────────────────────────────────────

    def run_station(self, route: str, station: int, first: bool):
        """挑战单个站点: 开始挑战 → 战斗 → 清站后交回控制权。

        first=True 时当前在路线图面板 (点站点票进准备页); 否则准备页已由
        NPC「去下一站」打开。
        """
        self.log_info(f"进入 {route} 第{station}站")
        if first and not self.select_floor(station):
            self.log_warning(f"票列表未找到第{station}站, 改用地图节点")
            if not self.goto_station_node(route, station):
                self.log_error(
                    f"点击第{station}站票/节点后未打开准备页: {MSG_NO_CONFIG}",
                    notify=True,
                )
                raise RoundAbort("station ticket")
        self.start_station(station, route, first=first)
        self.fight_station()

    def _reset_combat_state(self, clear_chars: bool = True):
        """重置战斗状态, 避免异常中止后残留入战标记或旧队伍污染后续站点。"""
        self.reset_to_false()
        if clear_chars:
            self.chars = []

    def _abort_unknown_team(self):
        message = "轨外之境未识别到任何角色, 请先在角色中心录入角色特征或配置固定队伍"
        self.log_error(message, notify=True)
        raise RoundAbort(message)

    @staticmethod
    def _has_usable_fixed_slot(manager: CustomCharManager, characters: dict) -> bool:
        fixed = manager.get_fixed_team()
        if not fixed["enabled"]:
            return False
        for slot in fixed["slots"]:
            if char_id := slot.get("char_id"):
                if char_id in characters:
                    return True
                continue
            impl_id = slot.get("impl_id")
            if impl_id and (
                get_char_implementation_class(impl_id) or manager.is_custom_combo_exist(impl_id)
            ):
                return True
        return False

    def start_station(self, station: int, route: str = ROUTE_SPECIAL, *, first: bool = True):
        """首站套队、后续站确认预设一致后, 点击开始挑战并等待载入。"""
        manager = CustomCharManager()
        characters = manager.get_all_characters()
        has_features = any(char["feature_ids"] for char in characters.values())
        if not has_features and not self._has_usable_fixed_slot(manager, characters):
            self._abort_unknown_team()
        if route == ROUTE_SPECIAL:
            if first:
                if not self.ensure_preset_formation():
                    self.log_error("预设编队核验未通过, 停止本次挑战", notify=True)
                    raise RoundAbort("preset formation")
            elif not self.verify_followup_formation(station):
                raise RoundAbort("preset formation")
        if not self.click_start_challenge():
            self.log_error(MSG_NO_CONFIG, notify=True)
            raise RoundAbort("start challenge")
        self.log_info(f"已点击开始挑战, 等待第{station}站载入")
        timer = self.clock.timer(timeout=self.LOADING_WAIT_TIMEOUT)
        while not timer.expired():
            if self.handle_confirm_dialog():
                continue
            if self.read_wave() is not None or bool(self.read_station_line()):
                self.sleep(1)
                self.handle_buff_popup()
                return
            if self.handle_buff_popup():
                continue
            self.sleep(1)
        self.log_error("进入站点后等待超时 (未出现战斗 HUD)", notify=True)
        raise RoundAbort("station load")

    def goto_station_node(self, route: str, station: int) -> bool:
        pos = ROUTE_NODE_POS[route].get(station)
        if pos is None:
            self.log_error(f"{route} 没有第{station}站的节点标定", notify=True)
            raise RoundAbort("node pos")
        x, y = pos
        self.operate_click(x, y, after_sleep=1.5)
        return bool(
            self.wait_until(
                self.is_prep_open,
                time_out=8,
                raise_if_not_found=False,
                settle_time=0.3,
            )
        )

    def click_start_challenge(self) -> bool:
        btn = self.wait_until(
            lambda: self.find_confirm(
                box=self.box_of_screen(0.78, 0.855, 0.99, 0.975, name="start_btn")
            ),
            time_out=8,
            raise_if_not_found=False,
        )
        if btn is None:
            return False
        self.operate_click(btn, after_sleep=2)
        return True

    def _check_retarget_transition(self):
        if self._watch_line_switch:
            self._check_lower_handoff()
            return
        if self._line_poll_timer is not None and not self._line_poll_timer.expired():
            return
        self._line_poll_timer = self.clock.timer(timeout=0.3)
        if self.is_in_team():
            return
        with self.skip_sleep_checks() as skip:
            skip.check_combat = True
            if not self._record_dialog_visible():
                return
            self.sleep(0.15)
            self.next_frame()
            if not self.is_in_team() and self._record_dialog_visible():
                raise NotInCombatException("索敌期间确认成绩弹窗, 结束当前战斗")

    def in_combat(self):
        self._check_lower_handoff()
        return super().in_combat()

    def _check_lower_handoff(self):
        # 检查必须在通用战斗判定之前; 锁敌成功可能让交战状态跨半场保持为真。
        if self._watch_line_switch:
            if not self._lower_handoff and (
                self._line_poll_timer is None or self._line_poll_timer.expired()
            ):
                self._line_poll_timer = self.clock.timer(timeout=0.3)
                with self.skip_sleep_checks() as skip:
                    skip.check_combat = True
                    if self.read_station_line(strict=True) == "下行线":
                        # 候选出现时先暂停旧出招, 再用新画面复核, 避免一帧 OCR 误判。
                        self.sleep(0.3)
                        self.next_frame()
                        self._lower_handoff = self.read_station_line(strict=True) == "下行线"
            if self._lower_handoff:
                # 走 combat_once 的正常收尾路径, 先保留旧角色供 combat_end 清理。
                self.raise_not_in_combat("检测到下行线, 结束旧战斗并重新识别队伍")

    def switch_other_char(self, current_char):
        if self._lower_handoff or not self.is_in_team():
            self.log_info("半场交接或队伍界面不可见, 跳过战后切人")
            return
        return super().switch_other_char(current_char)

    def combat_end(self):
        super().combat_end()
        if exception() is None and not self._lower_handoff and not self.is_in_team():
            self.handle_confirm_dialog()

    def find_enemy_direction(self) -> str | None:
        return enemy_direction(self.frame)

    def _tap_station_direction(self, key: str, seconds: float) -> bool:
        """短按方向键，只发游戏窗口消息；停止任务时也要松键。"""
        interaction = self.executor.interaction
        key = self.validate_key(key)
        self.executor.reset_scene()
        if interaction.send_key_down(key, activate=False) is False:
            return False
        try:
            self.sleep(seconds)
        finally:
            interaction.send_key_up(key)
        return True

    def _middle_click_background(self, down_time=0.02) -> bool:
        """仅供轨外之境回中：给游戏窗口发中键消息，不激活窗口或移动鼠标。"""
        import win32api
        import win32con

        interaction = self.executor.interaction
        with interaction._input_lock:
            x = round(interaction.capture.width * 0.5)
            y = round(interaction.capture.height * 0.5)
            pos = win32api.MAKELONG(x, y)
            hwnd = interaction.hwnd
            if not interaction.post(win32con.WM_MBUTTONDOWN, win32con.MK_MBUTTON, pos, hwnd=hwnd):
                return False
            try:
                sleep_input(down_time)
            finally:
                released = interaction.post(win32con.WM_MBUTTONUP, 0, pos, hwnd=hwnd)
            return released

    def middle_click(self, *args, **kwargs):
        # 常规回中（包括 MovementMixin 的恢复路径）不用会移动真实鼠标的 click。
        if args or kwargs.keys() - {"after_sleep"}:
            return super().middle_click(*args, **kwargs)
        self.executor.reset_scene()
        posted = self._middle_click_background()
        if posted and (after_sleep := kwargs.get("after_sleep", 0)) > 0:
            self.sleep(after_sleep)
        return posted

    def _turn_to_enemy(self, key: str):
        if self._tap_station_direction(key, self.NPC_LOOK_STEP_SECONDS):
            self.middle_click(after_sleep=0.3)

    def target_enemy(self, wait=True, lv=True, turn=False):
        if not wait or not turn:
            return super().target_enemy(wait=wait, lv=lv, turn=turn)
        if not self.is_in_team():
            if self._watch_line_switch:
                self.log_info("上行索敌时队伍界面不可见, 原地复核转场")
                return self._recheck_upper_target(lv, hidden=True)
        elif not self.has_health_bar() and not self.find_lv():
            if key := self.find_enemy_direction():
                self._turn_to_enemy(key)
                turn = False
            elif self._watch_line_switch:
                wave = self.read_wave()
                if wave and wave[0] == wave[1] > 0:
                    self.log_info("上行末波无敌人指示, 原地复核转场")
                    return self._recheck_upper_target(lv)
        return super().target_enemy(wait=wait, lv=lv, turn=turn)

    def _recheck_upper_target(self, lv: bool, *, hidden: bool = False) -> bool:
        timer = self.clock.timer(timeout=self.target_enemy_time_out)
        hud_loss = None
        blank_frame = False
        while not timer.expired():
            self.next_frame()
            self._check_lower_handoff()
            if self.is_in_team():
                hud_loss = None
                blank_frame = False
                if self.is_boss() or self.combat_detect(lv=lv):
                    return True
                if (key := self.find_enemy_direction()) and not timer.expired():
                    self._turn_to_enemy(key)
                    return bool(super().target_enemy(wait=True, lv=lv, turn=False))
                if hidden:
                    wave = self.read_wave()
                    if wave and wave[0] < wave[1]:
                        return bool(super().target_enemy(wait=True, lv=lv, turn=True))
                    hidden = wave is None
            elif not hidden:
                if hud_loss is None:
                    hud_loss = self.clock.timer(timeout=0.5)
                    self.log_info("上行末波复核期间队伍界面消失")
                elif hud_loss.expired():
                    absent = self._station_hud_absent()
                    if absent and blank_frame:
                        raise NotInCombatException("上行末波连续两帧站点与队伍界面消失, 提前复核")
                    blank_frame = absent
            self.sleep(0.1)
        if hud_loss is not None and hud_loss.expired():
            self.next_frame()
            if not self.is_in_team() and self._station_hud_absent():
                raise NotInCombatException("上行末波后站点与队伍界面消失, 回到站点复核")
        return False

    def _station_hud_absent(self) -> bool:
        if self.read_station_line() is not None:
            return False
        wave, invalid = self._read_wave_sample()
        return wave is None and not invalid

    @contextmanager
    def _station_sleep_checks(self):
        """MCP 脚本代跑时让宿主在执行器线程轮询战斗检查。"""
        job = self.executor.current_job
        host = self.executor.current_task
        if job is None or job.name != "mcp:run_code" or host is None or host is self:
            yield
            return
        previous = host.sleep_check, host.sleep_check_interval
        host.sleep_check, host.sleep_check_interval = self.sleep_check, self.sleep_check_interval
        try:
            yield
        finally:
            host.sleep_check, host.sleep_check_interval = previous

    def _fight_station_line(self, requires_lower: bool, seen_lines: list[str]) -> bool:
        """执行一次交战, 返回是否需等待下行线重新入战。"""
        if not any(char.char_id != "unknown" for char in self.chars):
            self._abort_unknown_team()
        # 只在限时环线上行（或半场尚未读出）交战期间监视转场。
        self._watch_line_switch = requires_lower and "下行线" not in seen_lines
        self._line_poll_timer = None
        try:
            with self._station_sleep_checks():
                self.combat_once(
                    wait_combat_time=30,
                    max_combat_time=self.COMBAT_MAX_TIME,
                    raise_if_not_found=False,
                )
        finally:
            self._watch_line_switch = False
        if not self._lower_handoff:
            return False
        self._lower_handoff = False
        self._reset_combat_state()
        seen_lines.append("下行线")
        self.info_set("当前半场", "下行线")
        self.log_info("进入半场: 下行线（重新识别队伍）")
        return True

    def _retarget_station_enemy(self, key: str, attempts: int) -> int:
        if not self.is_in_team():
            self.sleep(0.3)
            return attempts
        if attempts >= self.TRIGGER_SWEEP_ATTEMPTS * 2:
            raise RoundAbort("enemy indicator retarget timeout")
        self._turn_to_enemy(key)
        return attempts + 1

    def _wait_upper_engagement(self) -> bool:
        timer = self.clock.timer(timeout=2)
        while not timer.expired():
            self.sleep(min(0.25, timer.remaining()))
            if not timer.expired() and self.in_combat():
                self.log_info(f"上行入战复核命中, 耗时 {timer.elapsed():.3f}s")
                return True
        self.log_info(f"上行入战复核超时, 耗时 {timer.elapsed():.3f}s")
        return False

    def fight_station(self):
        """站点战斗: 交战一律交给战斗模块 (combat_once), 任务只做站点编排."""
        self._reset_combat_state(clear_chars=False)
        timer = self.clock.timer(timeout=self.STATION_MAX_SECONDS)
        seen_lines = []
        requires_lower = self.resolve_route() == ROUTE_SPECIAL
        sweep_since_combat = 0
        retarget_attempts = 0
        cleared_timer = None
        awaiting_lower_combat = False
        first_engagement = True
        try:
            while not timer.expired():
                if self.handle_buff_popup() or self.handle_confirm_dialog():
                    continue
                if self.is_route_panel_open():
                    message = "未确认清站就返回路线图, 停止挑战"
                    self.log_error(message, notify=True)
                    raise RoundAbort(message)
                line = self.read_station_line(strict=awaiting_lower_combat)
                if awaiting_lower_combat and line != "下行线":
                    self.sleep(0.5)
                    continue
                if line and line not in seen_lines:
                    seen_lines.append(line)
                    self.info_set("当前半场", line)
                    self.log_info(f"进入半场: {line}")
                wave, invalid_wave = self._read_wave_sample()
                if wave is not None:
                    self.info_set("怪物波次", f"{wave[0]}/{wave[1]}")
                engaged = self.in_combat()
                full_wave = wave is not None and wave[0] == wave[1] > 0
                if not engaged and wave is not None and wave[0] > 0:
                    key = self.find_enemy_direction()
                    if key is not None:
                        cleared_timer = None
                        retarget_attempts = self._retarget_station_enemy(key, retarget_attempts)
                        continue
                    if first_engagement and line == "上行线" and full_wave:
                        engaged = self._wait_upper_engagement()
                        if not engaged:
                            continue
                if engaged:
                    first_engagement = False
                    cleared_timer = None
                    sweep_since_combat = retarget_attempts = 0
                    awaiting_lower_combat = self._fight_station_line(requires_lower, seen_lines)
                    self.sleep(1)
                    continue
                can_clear = (
                    not awaiting_lower_combat
                    and line != "上行线"
                    and (not requires_lower or "下行线" in seen_lines)
                )
                if not can_clear or (wave is not None and wave[0] < wave[1]):
                    cleared_timer = None

                if (
                    cleared_timer is not None
                    and wave is None
                    and self.find_enemy_direction() is not None
                ):
                    cleared_timer = None

                if full_wave:
                    if not can_clear:
                        self.sleep(2)
                        continue
                    if cleared_timer is None:
                        cleared_timer = self.clock.timer(timeout=self.CLEARED_IDLE_CHECKS * 2)

                if cleared_timer is not None:
                    if cleared_timer.expired():
                        self.log_info("波次已全部清空且脱战, 本站战斗结束")
                        return
                    if wave is not None:
                        self.sleep(2)
                        continue
                if invalid_wave or cleared_timer is not None:
                    self.sleep(0.5)
                    self.next_frame()
                    continue
                if self.walk_to_trigger():
                    sweep_since_combat = 0
                else:
                    sweep_since_combat += 1
                    if sweep_since_combat >= self.TRIGGER_SWEEP_ATTEMPTS * 2:
                        self.log_error("多轮扫掠仍未触发战斗, 站点状态未知", notify=True)
                        raise RoundAbort("trigger sweep")
                self.sleep(0.5)
            self.log_error(f"站点战斗超过 {self.STATION_MAX_SECONDS}s 未结束", notify=True)
            raise RoundAbort("station timeout")
        finally:
            self._watch_line_switch = False
            self._lower_handoff = False
            self._line_poll_timer = None
            self._reset_combat_state()

    def _station_interact_boxes(self) -> tuple[Box, ...]:
        prompts = self.find_interac()
        if not isinstance(prompts, (list, tuple)):
            return ()
        return tuple(prompt for prompt in prompts if isinstance(prompt, Box))

    def _is_interact_prompt_box(self, box: Box, prompts: tuple[Box, ...]) -> bool:
        x, y = box.center()
        for icon in prompts:
            ix, iy = icon.center()
            if (
                x > ix
                and box.x <= icon.x + max(icon.width * 6, self.width * 0.22)
                and abs(y - iy) <= max(icon.height, box.height) * 1.5
            ):
                return True
        return False

    def find_station_npc(self):
        """OCR 站内乘务员浮游小姐的名字标牌, 返回其 Box 或 None。"""
        names = self._ocr_region(NPC_SEEK_BOX, "npc_seek", match=RE_NPC_NAME)
        if not names:
            return None
        prompts = self._station_interact_boxes()
        return next((box for box in names if not self._is_interact_prompt_box(box, prompts)), None)

    def find_station_door(self):
        """识别下一站青色拱门, 名字牌还不可见时也能导航。"""
        prompts = None

        def is_world_door(candidate):
            nonlocal prompts
            if candidate is None:
                return False
            if prompts is None:
                prompts = self._station_interact_boxes()
            return not any(
                candidate.x < icon.x + icon.width
                and icon.x < candidate.x + candidate.width
                and candidate.y < icon.y + icon.height
                and icon.y < candidate.y + candidate.height
                for icon in prompts
            )

        door_box = self.box_of_screen(*DOOR_SCAN_BOX, name="station_door")
        door = self.find_one(Labels.trackless_station_door, box=door_box, threshold=0.72)
        if is_world_door(door):
            return door
        door = self.find_one(
            Labels.trackless_station_door_left,
            box=self.box_of_screen(*LEFT_DOOR_SCAN_BOX, name="station_door_left"),
            threshold=0.78,
        )
        if is_world_door(door):
            return door
        # 紧裁片的较小尺寸也用于中间和右侧，不降低原模板阈值。
        for template in _station_door_detail_templates(self.height):
            door = self.find_one(
                Labels.trackless_station_door_left,
                box=door_box,
                template=template,
                threshold=0.76,
            )
            if is_world_door(door):
                return door
        return None

    def find_nav_marker(self):
        """站内波次触发点的青色圆环导航标记。"""
        return self._find_nav_marker_in(NAV_MARKER_BOX)

    def _find_nav_marker_in(self, bounds):
        return self.find_one(
            Labels.trackless_nav_marker,
            box=self.box_of_screen(*bounds, name="nav_marker"),
            threshold=0.62,
        )

    def walk_to_trigger(self) -> bool:
        """走向波次触发点: 优先追踪青色导航标记, 无标记时重居中后直走。

        恢复导航后继续跟踪, 遇敌、满波次或波次读数异常时交回站点循环。
        """
        wave_timer = None
        wave_stop = False

        def wave_needs_recheck(*, blind=False):
            nonlocal wave_timer, wave_stop
            if not wave_stop and (wave_timer is None or wave_timer.expired()):
                wave_timer = self.clock.timer(timeout=0.7)
                wave, invalid = self._read_wave_sample()
                if invalid:
                    self.log_info("寻路波次分数非法, 停步复核")
                    wave_stop = True
                elif wave is not None and wave[0] == wave[1] > 0:
                    if blind:
                        digits = self._read_wave_digits()
                        self.log_info(f"直走满波候选 {wave}, 数字区 {digits}")
                        if digits is None:
                            self.next_frame()
                            if (
                                self.in_combat()
                                or self.is_route_panel_open()
                                or self.find_enemy_direction() is not None
                            ):
                                return True
                            digits, invalid = self._read_wave_sample()
                            self.log_info(f"直走新帧波次 {digits}, 非法={invalid}")
                            if digits is None and not invalid:
                                digits = self._read_wave_digits()
                                self.log_info(f"直走新帧数字区 {digits}")
                        if digits == (0, wave[1]):
                            self.log_info("直走确认零波, 保持前进")
                            return False
                    wave_stop = True
            return wave_stop

        def should_stop(*, blind=False):
            if self.in_combat():
                reason = "入战"
            elif self.is_route_panel_open():
                reason = "路线面板"
            elif self.find_enemy_direction() is not None:
                reason = "敌人方向"
            elif wave_needs_recheck(blind=blind):
                reason = "波次复核"
            else:
                return False
            self.log_info(f"停止寻路: {reason}")
            return True

        for attempt in range(self.TRIGGER_SWEEP_ATTEMPTS):
            if self.in_combat() or self.is_route_panel_open() or wave_needs_recheck():
                return True
            if self.read_npc_dialog()[0] is not None:
                return True
            self.log_round_info(f"走向波次触发点 (第 {attempt + 1} 次尝试)")
            if self._approach_trigger(should_stop, wave_needs_recheck):
                return True
            if self.in_combat() or self.is_route_panel_open():
                return True
            self.sleep(self.NPC_LOOK_SETTLE)
        return False

    def _calc_walk_direction(self, last_target, last_direction, y_offset, x_threshold, centered):
        if not isinstance(last_target, _TriggerTarget):
            return super()._calc_walk_direction(
                last_target, last_direction, y_offset, x_threshold, centered
            )
        if last_target.paused:
            return None, False
        marker = last_target.marker
        x, y = marker.center()
        dx, dy = x / self.width - 0.5, y / self.height - 0.5
        edge = dx * dx + dy * dy >= 0.35 ** 2
        if edge and abs(dy) > abs(dx):
            direction = "s" if dy > 0 else "w"
            centered = False
        else:
            direction, centered = super()._calc_walk_direction(
                marker, last_direction, y_offset, x_threshold, centered
            )
        if direction != last_direction:
            kind = "边缘" if edge else "场内"
            reverse = (last_direction, direction) in (("a", "d"), ("d", "a"))
            action = "反转停步" if reverse else "移动"
            self.log_info(
                f"触发点{kind}{action} ({dx + 0.5:.3f},{dy + 0.5:.3f}) "
                f"{last_direction or '-'}->{direction}"
            )
            if reverse:
                last_target.paused = True
                return None, False
        return direction, centered

    def _approach_trigger(self, should_stop, wave_needs_recheck) -> bool:
        budget = self.clock.timer(timeout=self.TRIGGER_WALK_TIMEOUT)
        marker = self.find_nav_marker()
        if budget.expired():
            return False
        if marker is None:
            self.middle_click(after_sleep=0.2)
            if wave_needs_recheck():
                return True

            def scan_forward():
                nonlocal marker
                if should_stop(blind=True):
                    return True
                marker = self.find_nav_marker()
                return marker is not None

            self.send_key_down("w")
            try:
                self.send_key("lshift")
                stopped = self.wait_until(
                    scan_forward, time_out=budget.remaining(), raise_if_not_found=False
                )
            finally:
                self.send_key_up("w")
            if marker is None:
                self.log_info(f"直走未找到导航标记, 耗时 {budget.elapsed():.3f}s")
                return bool(stopped)
            self.log_info(f"直走恢复导航标记, 继续跟踪, 耗时 {budget.elapsed():.3f}s")

        if budget.expired():
            return False
        misses = 0
        recoveries = 0
        interrupted = False

        def track_marker():
            nonlocal marker, misses, recoveries
            if marker is not None:
                x, y = marker.center()
                x, y = x / self.width, y / self.height
                left, top, right, bottom = NAV_MARKER_BOX
                bounds = (
                    max(left, x - 0.12),
                    max(top, y - 0.16),
                    min(right, x + 0.12),
                    min(bottom, y + 0.16),
                )
                marker = self._find_nav_marker_in(bounds)
            if marker is None:
                marker = self.find_nav_marker()
                if marker is None:
                    misses += 1
                else:
                    recoveries += 1
                    misses = 0
            return _TriggerTarget(marker) if marker is not None else None

        def stop_tracking():
            nonlocal interrupted
            interrupted = interrupted or should_stop()
            return interrupted or misses >= 2 or budget.expired()

        reached = self.walk_to_box(
            track_marker,
            time_out=budget.remaining(),
            end_condition=stop_tracking,
            x_threshold=0.08,
        )
        if interrupted:
            reason = "站点信号"
        elif misses >= 2:
            reason = "连续丢标"
        elif budget.expired():
            reason = "超时"
        else:
            reason = "跟踪结束"
        self.log_info(
            f"导航跟踪{reason}, 连续丢标={misses}, 全区找回={recoveries}, "
            f"耗时 {budget.elapsed():.3f}s"
        )
        return interrupted or (bool(reached) and misses < 2 and not budget.expired())

    # ── 清站后: NPC 对话推进 / 结束行程 ──────────────────────────────

    NPC_DIALOG_BOX = (0.630, 0.545, 0.950, 0.800)
    RE_NPC_NEXT = re.compile("去下一站")
    RE_NPC_END = re.compile("结束行程")
    POST_STATION_TIMEOUT = 180

    def read_npc_dialog(self):
        """清站对话选项: 返回 (去下一站 box, 结束行程 box)。"""
        boxes = self.ocr(
            box=self.box_of_screen(*self.NPC_DIALOG_BOX, name="npc_dialog"),
        )
        text = "".join(b.name for b in boxes)
        nxt = next((b for b in boxes if self.RE_NPC_NEXT.search(b.name)), None)
        end = next((b for b in boxes if self.RE_NPC_END.search(b.name)), None)
        if nxt is None and end is None and not re.search("再次游览", text):
            return None, None
        return nxt, end

    def _track_station_door(self, should_stop):
        """逐帧更新门标, 锁定后只允许沿上一目标补走一帧。"""
        timer = self.clock.timer(timeout=self.NPC_DOOR_TRACK_SECONDS)
        door = None
        missed = False
        stopped = False

        def refresh_or_stop():
            nonlocal door, missed, stopped
            if stopped or timer.expired() or should_stop():
                stopped = True
            elif (target := self.find_station_door()) is not None:
                door = target
                missed = False
            elif door is None or missed:
                stopped = True
            else:
                missed = True
            return stopped or timer.expired()

        self.walk_to_box(
            lambda: door,
            time_out=self.NPC_DOOR_TRACK_SECONDS,
            end_condition=refresh_or_stop,
            x_threshold=0.10,
        )

    def _sweep_station_view(self, should_stop, directions) -> bool:
        """用后台方向键和中键做一轮有限扫描，不动真实鼠标。"""
        for direction in directions:
            self.executor.check_enabled(check_pause=False)
            if not self._tap_station_direction(direction, self.NPC_LOOK_STEP_SECONDS):
                return False
            if not self.middle_click(after_sleep=self.NPC_LOOK_SETTLE):
                return False
            self.next_frame()
            if should_stop():
                return True
        return False

    def _scan_after_station_clear(self):
        """每站清完先扫一次；已能交互或已打开界面时不额外走位。"""
        def should_stop():
            return (
                self.is_prep_open()
                or self.is_route_panel_open()
                or self.read_npc_dialog() != (None, None)
                or bool(self.find_interac())
                or self._find_station_target()[1] is not None
            )

        self.executor.check_enabled(check_pause=False)
        self.next_frame()
        if should_stop():
            return
        self.log_info("清站后向右短移回中, 扫描下一站门标")
        self._sweep_station_view(should_stop, self.NPC_LOOK_DIRECTIONS)

    def _find_station_target(self):
        door = self.find_station_door()
        if door is not None:
            return "door", door
        return "npc", self.find_station_npc()

    def _approach_station_target(
        self, target, position, last_target, last_direction, *, interaction_timed_out=False
    ):
        kind, x, y = position
        if kind == "door":
            if last_target is None or last_target[0] != kind:
                self.log_info(f"识别到下一站门标, 开始跟踪 ({x:.0f}, {y:.0f})")
            cooldown = (
                self.clock.timer(timeout=self.NPC_APPROACH_STEP_SECONDS)
                if interaction_timed_out
                else None
            )
            self._track_station_door(
                lambda: (
                    self.is_prep_open()
                    or self.is_route_panel_open()
                    or ((cooldown is None or cooldown.expired()) and self.find_interac())
                    or self.read_npc_dialog() != (None, None)
                )
            )
            return True, None
        direction, _ = self._calc_walk_direction(target, last_direction, 0.05, 0.07, False)
        return self._tap_station_direction(direction, self.NPC_APPROACH_STEP_SECONDS), direction

    def _same_station_target(self, previous, current) -> bool:
        kind, x, y = current
        tolerance = max(1, self.width * 0.004)
        return (
            previous is not None
            and previous[0] == kind
            and abs(x - previous[1]) <= tolerance
            and abs(y - previous[2]) <= tolerance
        )

    def seek_npc_interact(self) -> bool:
        """短步靠近浮游小姐, 无进展时用后台短移和中键回中探测。"""
        last_target = None
        last_direction = None
        stalled_steps = 0
        sweeps = 0
        interact_failures = 0

        def next_ui_open():
            return self.is_prep_open() or self.is_route_panel_open()

        def dialog_open():
            return self.read_npc_dialog() != (None, None)

        for _ in range(self.NPC_SEEK_ATTEMPTS):
            self.executor.check_enabled(check_pause=False)
            if next_ui_open():
                return False
            if dialog_open():
                return True

            interaction_timed_out = False
            if self.find_interac():
                for attempts, timeout in enumerate((1.5, 1.0), start=1):
                    self.executor.check_enabled(check_pause=False)
                    self.send_interac(handle_claim=False)
                    if self.wait_until(
                        lambda: next_ui_open() or dialog_open(),
                        time_out=timeout,
                        raise_if_not_found=False,
                        settle_time=0.2,
                    ):
                        return not next_ui_open()
                interact_failures += 1
                interaction_timed_out = True

            kind, target = self._find_station_target()
            if interaction_timed_out:
                location = f"{kind}{target.center()}" if target is not None else "未找到"
                self.log_info(
                    f"交互无响应, 尝试={attempts}, 失败轮数={interact_failures}, 目标={location}"
                )
            if target is not None:
                position = (kind, *target.center())
                same = self._same_station_target(last_target, position)
                stalled_steps = stalled_steps + 1 if same else 0
                if stalled_steps < self.NPC_STALLED_STEPS:
                    moved, last_direction = self._approach_station_target(
                        target,
                        position,
                        last_target,
                        last_direction,
                        interaction_timed_out=interaction_timed_out,
                    )
                    if not moved:
                        return False
                    self.next_frame()
                    last_target = position
                    continue

            if sweeps >= self.NPC_MAX_SWEEPS:
                return False
            sweeps += 1
            self.log_info("浮游小姐寻路未推进, 短移重居中搜索")
            if not self._sweep_station_view(
                lambda: (
                    next_ui_open()
                    or dialog_open()
                    or (not interaction_timed_out and self.find_interac())
                    or self._find_station_target()[1] is not None
                ),
                self.NPC_LOOK_DIRECTIONS,
            ):
                return False
            if next_ui_open():
                return False
            if dialog_open():
                return True

            last_target = None
            last_direction = None
            stalled_steps = 0
        return False

    def _verify_next_station(self, station: int) -> bool:
        for _ in range(3):
            boxes = self.ocr(box=self.box_of_screen(0.04, 0.20, 0.28, 0.30, name="prep_station"))
            number = re.search(r"\d+", "".join(box.name for box in boxes))
            if number and int(number.group()) == station:
                self.log_info(f"已核对第{station}站准备页")
                return True
            self.sleep(0.4)
        self.log_warning(f"准备页未匹配第{station}站, 返回路线图")
        self.send_key("esc", after_sleep=1.5)
        return False

    def _click_next_station(self, nxt: Box, next_station: int) -> bool:
        self.log_info("NPC 对话: 点击[去下一站]")
        self.operate_click(nxt, after_sleep=3)
        return self.wait_until(
            self.is_prep_open,
            time_out=self.LOADING_WAIT_TIMEOUT,
            raise_if_not_found=False,
        ) and self._verify_next_station(next_station)

    def advance_station(self, route: str, next_station: int) -> bool:
        """清站后前往下一站: 优先 NPC 对话[去下一站], 兜底走路线图点节点."""
        self.log_info(f"前往第{next_station}站")
        timer = self.clock.timer(timeout=self.POST_STATION_TIMEOUT)
        end_only = 0
        seek_failures = 0
        map_fallback_used = False
        while not timer.expired():
            # 本循环只有 OCR/模板识别, 不会经过 sleep 的停止检查; 必须显式检查,
            # 否则用户停止任务后还会继续 OCR 下去。
            self.executor.check_enabled(check_pause=False)
            if self.is_prep_open():
                if self._verify_next_station(next_station):
                    return True
                continue
            if self.is_route_panel_open():
                if self.advance_via_route_map(route, next_station):
                    return True
                break
            nxt, end = self.read_npc_dialog()
            if nxt is not None:
                end_only = 0
                if self._click_next_station(nxt, next_station):
                    return True
                continue
            if end is not None:
                # 对话在屏但[去下一站]缺读: 可能是 OCR 瞬时误读, 连续两次
                # 确认后才判定 (单帧缺读就结束会把正常行程提前收尾)。
                end_only += 1
                if end_only >= 2:
                    self.log_info("NPC 对话无[去下一站], 判定路线无可继续站点, 结束行程")
                    self.exit_run()
                    return False
                self.sleep(0.8)
                continue
            end_only = 0
            if self.handle_buff_popup() or self.handle_confirm_dialog():
                continue
            if self.seek_npc_interact():
                continue
            seek_failures += 1
            if not map_fallback_used and seek_failures >= self.NPC_SEEK_FAILURES_BEFORE_MAP:
                # 名字与门标记连续不可见时退回路线图直选下一站 (见 trackless-realm-notes).
                map_fallback_used = True
                self.log_warning("多次找不到浮游小姐, 改用路线图直选下一站")
                if self.advance_via_route_map(route, next_station):
                    return True
        self.log_error(f"等待进入第{next_station}站超时", notify=True)
        raise RoundAbort("advance station")

    def advance_via_route_map(self, route: str, next_station: int) -> bool:
        """优先复用退出后的路线图, 失败时再走完整入口。"""
        try:
            if self.is_route_panel_open() or (
                self.esc_exit_station()
                and self.wait_until(
                    self.is_route_panel_open, time_out=8, raise_if_not_found=False
                )
            ):
                self.select_route(route)
                if self.goto_station_node(route, next_station) and self._verify_next_station(
                    next_station
                ):
                    return True
            self.open_rail_realm_page()
            self.travel_to_platform(route)
            self.open_route_panel()
            self.select_route(route)
            return (
                self.select_floor(next_station) or self.goto_station_node(route, next_station)
            ) and self._verify_next_station(next_station)
        except TaskDisabledException:
            raise
        except Exception as e:
            self.log_warning(f"路线图兜底推进失败: {e}")
            return False

    def _esc_quit_station(self) -> bool:
        """ESC 退出站点并清理可能残留的路线图/准备页面板."""
        if self.esc_exit_station():
            self.leave_station_panels()
            return True
        return False

    def leave_station_if_inside(self):
        """重跑时可能还停在站点里 (含清完但没结算): 先退出站点再走入口."""
        if self.read_wave() is None and not self.read_station_line():
            return
        self.log_info("检测到仍在站点内, 先退出当前站点")
        if self._esc_quit_station():
            self.log_info("已退出站点")
        else:
            self.log_warning("未能退出站点, 继续尝试入口流程")

    def exit_run(self):
        """清站后结束本次行程, 回到站台大世界."""
        timer = self.clock.timer(timeout=self.POST_STATION_TIMEOUT)
        esc_timer = self.clock.timer(timeout=45)
        end_requested = False
        exit_pending = None
        while not timer.expired():
            self.executor.check_enabled(check_pause=False)
            if self.is_prep_open():
                self.operate_click(*PANEL_CLOSE_POS, after_sleep=1.5)
                continue
            if self.is_route_panel_open():
                self.close_route_panel()
                if not self.is_route_panel_open():
                    self.log_info("已结束行程, 回到站台")
                    return
                continue
            pending = exit_pending is not None and not exit_pending.expired()
            _nxt, end = self.read_npc_dialog()
            if end is not None:
                if pending:
                    self.sleep(0.5)
                    continue
                self.log_info("NPC 对话: 点击[结束行程]")
                self.operate_click(end, down_time=0.08, after_sleep=1)
                exit_pending = self.clock.timer(timeout=12)
                end_requested = True
                continue
            if self.handle_buff_popup() or self.handle_confirm_dialog():
                continue
            in_station = self.read_wave() is not None or bool(self.read_station_line())
            if not in_station and self.is_route_panel_open() is False and bool(self.is_in_team()):
                self.log_info("已结束行程, 回到站台")
                return
            if end_requested and (not in_station or pending):
                self.sleep(0.5)
                continue
            if esc_timer.expired():
                self.log_warning("结束行程未出现对话, 改用 ESC 菜单退出")
                if not self.esc_exit_station():
                    raise RoundAbort("station exit failed")
                end_requested = True
                continue
            self.seek_npc_interact()
        self.log_warning("结束行程等待超时, 保持当前状态交由收尾处理")

    # ── 站内小工具 ───────────────────────────────────────────────────

    def read_station_timer(self) -> str | None:
        """读取站点 HUD 倒计时, 返回 MM:SS 或 None。"""
        boxes = self._ocr_region(TIMER_BOX, "station_timer")
        match = self.RE_TIMER.search("".join(box.name for box in boxes))
        if not match:
            return None
        return f"{int(match[1]):02d}:{match[2]}"

    def read_station_line(self, *, strict: bool = False) -> str | None:
        """识别站名 HUD 行线 (上行线/下行线); 节理环线无行线后缀返回 None。"""
        boxes = self.ocr(
            box=self.box_of_screen(*STATION_TITLE_BOX, name="station_title"),
        )
        if not boxes:
            return None
        # 不用 match 预过滤: 掉字误读 (下行线 -> 下线) 会被整条滤空
        text = "".join(b.name for b in boxes)
        if strict and ("上" in text or not re.search(r"下\s*[行线]", text)):
            return None
        return parse_station_line_text(text)

    def _read_wave_sample(self):
        """返回 (波次, 非法分数待重读)，区别于界面还没显示波次。"""
        boxes = self.ocr(
            box=self.box_of_screen(*WAVE_BOX, name="wave_counter"),
        )
        text = "".join(b.name for b in boxes)
        wave = parse_wave_text(text)
        if wave is not None or RE_WAVE.search(text.replace(" ", "")) is None:
            return wave, False
        # 如 12/2：缩小到纯数字区域再识别，不猜测或截断已完成波数。
        wave = self._read_wave_digits()
        return wave, wave is None

    def _read_wave_digits(self):
        digits = self._ocr_region(WAVE_NUMBER_BOX, "wave_number")
        return parse_wave_text("".join(b.name for b in digits))

    def read_wave(self):
        """识别波次计数 (N/M), 返回 (n, m) 或 None。"""
        return self._read_wave_sample()[0]

    def _record_dialog_visible(self) -> bool:
        return bool(
            self.ocr(
                box=self.box_of_screen(0.30, 0.16, 0.70, 0.28, name="record_dialog"),
                match=re.compile("确认记录|挑战成绩"),
            )
        )

    def _record_confirm_button(self):
        box = self.box_of_screen(*RECORD_CONFIRM_OK_BOX, name="record_confirm_ok")
        button = self.find_confirm(box)
        if button is not None:
            return button
        matches = self.ocr(box=box, match=re.compile(r"确\s*认"))
        return matches[0] if matches else None

    def handle_confirm_dialog(self) -> bool:
        """确认成绩弹窗关闭, 恢复输入后重新定位按钮。"""
        if not self._record_dialog_visible():
            self._confirm_dialog_stuck = 0
            return False
        for attempt in range(2):
            button = self._record_confirm_button()
            if button is None:
                self._confirm_dialog_stuck += 1
                if self._confirm_dialog_stuck > 3:
                    self._reset_confirm_dialog()
                else:
                    self.log_warning("确认弹窗未找到[确认]按钮")
                    self.sleep(0.25)
                return True
            self.log_info("检测到覆盖成绩确认弹窗, 点击[确认]")
            self.operate_click(button, down_time=0.08, after_sleep=0.25)
            if self.wait_until(
                lambda: not self._record_dialog_visible(),
                time_out=1.5,
                settle_time=0.2,
                raise_if_not_found=False,
            ):
                self._confirm_dialog_stuck = 0
                return True
            self.next_frame()
            if attempt or not self._record_dialog_visible():
                break
            self._reset_confirm_dialog()
            self.next_frame()
            if not self._record_dialog_visible():
                break
        return True

    def _reset_confirm_dialog(self):
        self.log_warning("成绩弹窗未关闭, 用 ESC 菜单重置输入状态")
        self.send_key("esc", after_sleep=1.5)
        cont = self.ocr(
            box=self.box_of_screen(0.14, 0.53, 0.36, 0.67, name="esc_continue"),
            match=re.compile("继续挑战"),
        )
        if cont:
            btn = cont[0]
            icon = self.box_of_screen(
                btn.x / self.width,
                max(0.0, (btn.y - btn.height * 1.5) / self.height),
                (btn.x + btn.width) / self.width,
                btn.y / self.height,
                name="esc_continue_icon",
            )
            self.operate_click(icon, after_sleep=2)
        self._confirm_dialog_stuck = 0

    def handle_buff_popup(self) -> bool:
        """进站 buff 介绍弹窗 (点击空白区域关闭); 出现时点空白角落关掉。"""
        found = self._ocr_region(BUFF_POPUP_BOX, "buff_popup", match=re.compile("空白区域"))
        if not found:
            return False
        self.log_info("检测到 buff 介绍弹窗, 点击空白区域关闭")
        self.operate_click(*BLANK_CLICK_POS, after_sleep=1)
        return True
