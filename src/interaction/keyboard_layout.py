import win32api

MAPVK_VSC_TO_VK_EX = 3
# Each US QWERTY row has consecutive Windows Scan 1 make codes.
QWERTY_SCAN_CODES = {
    key: scan
    for start, row in (
        (0x02, "1234567890"),
        (0x10, "qwertyuiop"),
        (0x1E, "asdfghjkl"),
        (0x2C, "zxcvbnm"),
    )
    for scan, key in enumerate(row, start)
}


def qwerty_physical_vk(key) -> int | None:
    """Return the current layout's virtual key at a US QWERTY position."""
    scan = QWERTY_SCAN_CODES.get(str(key).lower())
    if scan is None:
        return None
    return win32api.MapVirtualKey(scan, MAPVK_VSC_TO_VK_EX) or None
