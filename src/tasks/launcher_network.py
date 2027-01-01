"""Optional network handling for the mainland Windows launcher."""

import os
import subprocess
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

CONFIG_NAME = "国服启动器网络"
DIRECT = "启动器直连"
RETRY = "自动重试网络错误 -314"
MAINLAND_EXE = "ntegame.exe"


def start_direct(path: str) -> None:
    # libcurl can consult NO_PROXY even with an explicit proxy. Keep the parent intact.
    excluded = {"http_proxy", "https_proxy", "all_proxy", "ftp_proxy", "no_proxy"}
    env = {k: v for k, v in os.environ.items() if k.lower() not in excluded}
    env["NO_PROXY"] = "*"
    exe = Path(path).absolute()
    subprocess.Popen(
        [str(exe)], cwd=str(exe.parent), env=env,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
    )


@lru_cache(maxsize=1)
def _templates():
    directory = Path(__file__).resolve().parents[2] / "assets" / "launcher_network"
    images = []
    for name in ("code_314.png", "retry.png"):
        try:
            data = np.frombuffer((directory / name).read_bytes(), np.uint8)
            image = cv2.imdecode(data, cv2.IMREAD_GRAYSCALE)
        except (OSError, cv2.error):
            return None
        if image is None:
            return None
        images.append(image)
    return images


def _match(frame, template, x, y, scale, threshold):
    if scale != 1:
        template = cv2.resize(template, None, fx=scale, fy=scale)
    h, w = template.shape
    # Only search within eight pixels of the expected label in the centered dialog.
    left, top = x - 8, y - 8
    roi = frame[top : top + h + 16, left : left + w + 16]
    gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
    scores = cv2.matchTemplate(gray, template, cv2.TM_CCOEFF_NORMED)
    _, score, _, (mx, my) = cv2.minMaxLoc(scores)
    if score >= threshold:
        return left + mx, top + my
    return None


def retry_point(frame: np.ndarray | None) -> tuple[int, int] | None:
    """Locate the Retry text relative to code=-314, never by coordinates alone."""
    if frame is None or frame.ndim != 3 or frame.shape[2] not in (3, 4) or frame.dtype != np.uint8:
        return None
    height, width = frame.shape[:2]
    templates = _templates()
    if not templates or height < 360 or width < 640:
        return None
    code, retry = templates
    # The reference launcher is 1280x720. Qt may keep the dialog at its native size.
    for scale in dict.fromkeys((1.0, min(width / 1280, height / 720))):
        x = width // 2 - round(176 * scale)
        y = height // 2 - round(19 * scale)
        anchor = _match(frame, code, x, y, scale, 0.96)
        if anchor is None:
            continue
        x, y = anchor[0] + round(271 * scale), anchor[1] + round(62 * scale)
        pos = _match(frame, retry, x, y, scale, 0.91)
        if pos is not None:
            return (
                pos[0] + round(retry.shape[1] * scale / 2),
                pos[1] + round(retry.shape[0] * scale / 2),
            )
    return None
