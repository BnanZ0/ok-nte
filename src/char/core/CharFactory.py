import math
from typing import TYPE_CHECKING

from src.char.BaseChar import BaseChar
from src.char.core.CharRegistry import char_registry

if TYPE_CHECKING:
    import numpy as np

    from src.char.custom.CustomCharManager import CustomCharManager
    from src.combat.BaseCombatTask import BaseCombatTask


def get_char_implementation_class(impl_id: str):
    entry = char_registry.get(impl_id)
    return entry.char_cls if entry else None


def iter_char_implementations():
    return char_registry.get_all()


def get_char_by_id(
    task: "BaseCombatTask",
    index: int,
    char_id: str,
    confidence=1,
    impl_id: str | None = None,
):
    from src.char.custom.CustomChar import CustomChar
    from src.char.custom.CustomCharManager import CustomCharManager

    if not char_id and not impl_id:
        task.log_info(f"No match found for char {index + 1} set as default char")
        return BaseChar(task, index, char_id="unknown", confidence=confidence)

    manager = CustomCharManager()
    char_info = manager.get_character_info_by_id(char_id) if char_id else None
    if impl_id is None:
        impl_id = char_info["impl_id"] if char_info else ""
    char_name = char_info["char_name"] if char_info else manager.get_impl_name(impl_id)

    if impl_id and (char_class := get_char_implementation_class(impl_id)):
        instance = char_class(task, index, char_id=char_id, confidence=confidence)
    elif impl_id and manager.is_custom_combo_exist(impl_id):
        instance = CustomChar(task, index, char_id=char_id, impl_id=impl_id, confidence=confidence)
    else:
        if impl_id:
            task.log_warning(f"Unknown character implementation '{impl_id}', using BaseChar")
            impl_id = ""
        instance = BaseChar(task, index, char_id=char_id or "unknown", confidence=confidence)

    instance.char_name = char_name
    instance.impl_id = impl_id
    return instance


def identify_char(
    task: "BaseCombatTask",
    manager: "CustomCharManager",
    cropped: "np.ndarray",
    old_char: BaseChar | None,
) -> tuple[str, float]:
    """Identify a portrait before choosing any combat implementation."""
    if old_char and old_char.char_id and old_char.confidence > 0.8:
        ok, char_id, sim = manager.match_feature(task, cropped, target_char=old_char.char_id)
        if ok:
            return char_id, sim
    ok, char_id, sim = manager.match_feature(task, cropped)
    return (char_id, sim) if ok else ("", 0.0)


def get_char_feature_by_pos(
    task: "BaseCombatTask", index: int, frame: "np.ndarray", scale_box=1.0
) -> tuple["np.ndarray", int, int]:
    """Crop a portrait from the shared team frame and return it with the screen dimensions."""
    box = task.get_char_box(index)
    if not math.isclose(scale_box, 1.0):
        box = box.scale(scale_box, scale_box)
    return box.crop_frame(frame), task.width, task.height
