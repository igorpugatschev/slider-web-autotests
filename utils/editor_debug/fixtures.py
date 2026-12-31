"""Рецепты для пустого одноразового документа и повторного использования локального GET."""
from copy import deepcopy
import json
from pathlib import Path

from utils.editor_debug.diff import _index, compare
from utils.editor_debug.panel import DebugPanel, local_file, require_draft


RECIPES = {
    "text": ("converter", "Create Text"),
    "shapes": ("converter", "Create Shapes"),
    "mixed": ("templates", "Add all items to current slide"),
    "charts": ("chart", "Create all"),
    "broken": ("templates", "Broken chains (1 connection to another slide + 1 connection to non-exist item)"),
    "templates": ("templates", "Create and fill random text all templates"),
}


def overlap(api: dict) -> dict:
    """Три перекрывающихся фигуры из реальных образцов конвертера."""
    result = deepcopy(api)
    slide, = result["slides"]
    shapes = [item for item in slide["items"] if item["type"] == "shape"]
    if len(shapes) < 3:
        raise ValueError("Нужны три фигуры Create Shapes")
    slide.update(items=shapes[:3], itemCount=3, maxLayer=3, layerNumberCounters={"shape": 3})
    for n, item in enumerate(slide["items"], 1):
        item.update(left=200 + n * 70, top=160 + n * 60, width=380, height=300, zIndex=n, layerNumber=n)
    return result


def _generate(panel, name):
    section, command = RECIPES[name]
    slide, = panel.snapshot()["slides"]
    if slide["items"]:
        raise ValueError("Нужен пустой слайд")
    panel.open(section)
    panel.button(command).click()
    result = panel.snapshot()
    validate_recipe(name, result)
    return result


def validate_recipe(name, result):
    slides = result["slides"]
    types = {i["type"] for slide in slides for i in slide["items"]}
    required = {"text": {"text"}, "shapes": {"shape", "text"}, "charts": {"chart"},
                "mixed": {"image", "table", "text", "shape", "chart"}, "broken": {"text"}}
    if not types or not required.get(name, set()) <= types:
        raise RuntimeError(f"{name}: неполный состав объектов: {types}")
    if name == "broken" and len(slides) != 3:
        raise RuntimeError("Не созданы два слайда со связями")


_DELETE = object()


def modify_fixture(api: dict, slide_id: int, item_id: int, field: str, *, value=_DELETE) -> dict:
    """Изменить существующее поле в копии. Без value удалить, с None записать null."""
    parts = field.split(".")
    if not all(parts) or parts[0] in {"id", "slideId"}:
        raise ValueError(f"Недопустимый путь: {field!r}")
    if type(slide_id) is not int or type(item_id) is not int:
        raise ValueError("Нужны целочисленные ID слайда и объекта")
    result = deepcopy(api)
    slide = _index(result["slides"])[slide_id]
    parent = _index(slide["items"])[item_id]
    for key in parts[:-1]:
        parent = parent[key]
    key = parts[-1]
    if not isinstance(parent, dict) or key not in parent:
        raise KeyError(field)
    if value is _DELETE:
        del parent[key]
    else:
        parent[key] = deepcopy(value)
    return result


def legacy_fixture(name: str) -> dict:
    """Собрать синтетический вариант из каталога без изменения эталона."""
    root = Path(__file__).resolve().parents[2]
    catalog = json.loads((root / "config/editor_debug_capabilities.json").read_text(encoding="utf-8"))
    recipe = catalog["variants"][name]
    path = root / catalog["fixtures_dir"] / (recipe["source"] + ".json")
    return modify_fixture(json.loads(path.read_text(encoding="utf-8"))["api"], **recipe["change"])


def prepare(panel: DebugPanel, name: str) -> dict:
    require_draft(panel.page.url)
    try:
        if name.startswith("legacy-"):
            source = legacy_fixture(name)
            loaded = panel.restore(source)
            if any(c.field == "stroke" for c in compare(source, loaded)):
                raise RuntimeError(f"{name}: при загрузке изменился stroke; проверьте предусловие")
            return loaded
        if name == "overlap":
            return panel.restore(overlap(_generate(panel, "shapes")))
        return _generate(panel, name)
    finally:
        panel.close()


def save_fixture(api: dict, path: Path):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(local_file(api), stream, ensure_ascii=False)
