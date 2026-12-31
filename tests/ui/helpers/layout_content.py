"""Содержимое слайда без состояния выделения и legacy-представлений default."""
from copy import deepcopy


def layout_content(slide):
    """Сохраняет все поля, кроме доказанных служебных различий гидратации."""
    result = deepcopy(slide)
    for key in ("itemCount", "maxLayer", "isSelected", "isActive", "isDragging"):
        result.pop(key, None)
    for item in result["items"]:
        if item.get("type") != "shape":
            continue
        if "options" in item:
            item["options"] = sorted(item["options"])
        if item.get("opacity", 1) == 1 and not item.get("isGradient"):
            item.setdefault("backgroundColorOpacity", 1)
        if not item.get("backgroundImage"):
            item.setdefault("isFilled", False)
    return result
