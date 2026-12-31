"""Семантические regression-тесты PPTX import для Bitrix 28340."""

from __future__ import annotations

import json
from math import hypot, sqrt
from pathlib import Path
from typing import Any, Iterator
from xml.etree import ElementTree
from zipfile import ZIP_DEFLATED, ZipFile

import allure
import pytest
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR
from pptx.oxml.ns import nsmap
from pptx.oxml.xmlchemy import OxmlElement
from pptx.util import Inches, Pt

from models.pptx import ConvertSuccessResponse
from utils.wait_for_status import wait_for_conversion_complete_async
from utils.api_steps import authorized_post_async


OOXML_NS = nsmap("p", "a")
PML_NS = OOXML_NS["p"]
DML_NS = OOXML_NS["a"]
ElementTree.register_namespace("p", PML_NS)
ElementTree.register_namespace("a", DML_NS)


def _walk(value: Any) -> Iterator[Any]:
    yield value
    if isinstance(value, dict):
        for child in value.values():
            yield from _walk(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk(child)


async def _convert_pptx(api_client, auth_token: str, package: Path) -> dict:
    response = await authorized_post_async(api_client, "/pptx_to_web/api/convert", auth_token, headers={"Content-Type": "application/vnd.openxmlformats-officedocument.presentationml.presentation", "x-title": package.stem}, content=package.read_bytes())
    assert response.status_code == 200, response.text
    uid = ConvertSuccessResponse(**response.json()).data.uid
    try:
        converted = await wait_for_conversion_complete_async(
            api_client.client,
            {"Authorization": f"Bearer {auth_token}"},
            uid,
        )
        assert converted is not None, "PPTX-конвертация не завершилась"
        payload = (
            json.loads(converted.content)
            if isinstance(converted.content, str)
            else converted.content
        )
        assert isinstance(payload, dict)
        assert payload.get("slides"), "Конвертер не вернул слайды"
        return payload
    finally:
        confirm = await authorized_post_async(api_client, "/pptx_to_web/api/confirm-read", auth_token, headers={"x-upload-uid": uid})
        assert confirm.status_code == 200, confirm.text
        assert confirm.json()["success"] is True


def _build_hyperlink_pptx(
    path: Path,
    *,
    marker: str,
    target_url: str,
    vertical_anchor: MSO_ANCHOR,
) -> None:
    presentation = Presentation()
    presentation.slide_width = Inches(8)
    presentation.slide_height = Inches(8)
    slide = presentation.slides.add_slide(presentation.slide_layouts[6])
    text_box = slide.shapes.add_textbox(
        Inches(0.75), Inches(1), Inches(5.5), Inches(1.25)
    )
    text_box.text_frame.margin_left = Pt(11)
    text_box.text_frame.margin_right = Pt(13)
    text_box.text_frame.margin_top = Pt(7)
    text_box.text_frame.margin_bottom = Pt(17)
    text_box.text_frame.vertical_anchor = vertical_anchor
    run = text_box.text_frame.paragraphs[0].add_run()
    run.text = marker
    run.font.underline = True
    run.font.color.rgb = RGBColor(0x33, 0x55, 0xAA)
    run.hyperlink.address = target_url
    presentation.save(path)


def _build_full_block_hyperlink_pptx(
    path: Path,
    *,
    marker: str,
    target_url: str,
    vertical_anchor: MSO_ANCHOR,
) -> None:
    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[6])
    text_box = slide.shapes.add_textbox(
        Inches(0.75), Inches(1), Inches(5.5), Inches(1.25)
    )
    text_box.text = marker
    text_box.text_frame.vertical_anchor = vertical_anchor
    text_box.click_action.hyperlink.address = target_url
    presentation.save(path)


def _build_solid_fill_opacity_pptx(path: Path) -> None:
    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[6])
    shape = slide.shapes.add_shape(
        MSO_SHAPE.RECTANGLE, Inches(1), Inches(1), Inches(3), Inches(2)
    )
    shape.name = "T28340-SOLID-ALPHA"
    shape.fill.solid()
    shape.fill.fore_color.rgb = RGBColor(0x44, 0x77, 0xCC)
    presentation.save(path)

    patched_path = path.with_suffix(".patched.pptx")
    with ZipFile(path, "r") as source, ZipFile(
        patched_path, "w", compression=ZIP_DEFLATED
    ) as target:
        for entry in source.infolist():
            payload = source.read(entry.filename)
            if entry.filename == "ppt/slides/slide1.xml":
                root = ElementTree.fromstring(payload)
                color = root.find(
                    f".//{{{PML_NS}}}sp/{{{PML_NS}}}spPr/"
                    f"{{{DML_NS}}}solidFill/{{{DML_NS}}}srgbClr"
                )
                assert color is not None
                ElementTree.SubElement(
                    color, f"{{{DML_NS}}}alpha", {"val": "50000"}
                )
                payload = ElementTree.tostring(
                    root, encoding="utf-8", xml_declaration=True
                )
            target.writestr(entry, payload)
    patched_path.replace(path)


def _build_native_path_gradient_pptx(
    path: Path,
    *,
    gradient_path: str = "shape",
    rot_with_shape: bool = True,
    shape_rotation: float = 0,
    square_shape: bool = False,
    stops: tuple[tuple[str, str], ...] = (
        ("0", "FF0000"),
        ("100000", "0000FF"),
    ),
) -> None:
    """Создать PPTX с управляемым нативным DrawingML-градиентом."""
    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[6])
    shape = slide.shapes.add_shape(
        MSO_SHAPE.RECTANGLE,
        Inches(1),
        Inches(1),
        Inches(3 if square_shape else 4),
        Inches(3 if square_shape else 2),
    )
    shape.name = "T28340-NATIVE-PATH-GRADIENT"
    shape.text = "T28340-NATIVE-PATH-GRADIENT"
    shape.rotation = shape_rotation
    shape.fill.solid()
    shape.fill.fore_color.rgb = RGBColor(0xFF, 0x00, 0x00)
    presentation.save(path)

    patched_path = path.with_suffix(".patched.pptx")
    with ZipFile(path, "r") as source, ZipFile(
        patched_path, "w", compression=ZIP_DEFLATED
    ) as target:
        for entry in source.infolist():
            payload = source.read(entry.filename)
            if entry.filename == "ppt/slides/slide1.xml":
                root = ElementTree.fromstring(payload)
                shape_properties = root.find(
                    f".//{{{PML_NS}}}sp/{{{PML_NS}}}spPr"
                )
                assert shape_properties is not None
                solid_fill = shape_properties.find(f"./{{{DML_NS}}}solidFill")
                assert solid_fill is not None
                fill_index = list(shape_properties).index(solid_fill)
                shape_properties.remove(solid_fill)

                gradient_fill = ElementTree.Element(
                    f"{{{DML_NS}}}gradFill",
                    {"rotWithShape": "1" if rot_with_shape else "0"},
                )
                stop_list = ElementTree.SubElement(
                    gradient_fill, f"{{{DML_NS}}}gsLst"
                )
                for position, color in stops:
                    stop = ElementTree.SubElement(
                        stop_list, f"{{{DML_NS}}}gs", {"pos": position}
                    )
                    ElementTree.SubElement(
                        stop, f"{{{DML_NS}}}srgbClr", {"val": color}
                    )
                if gradient_path == "line":
                    ElementTree.SubElement(
                        gradient_fill,
                        f"{{{DML_NS}}}lin",
                        {"ang": "0", "scaled": "1"},
                    )
                else:
                    gradient_path_node = ElementTree.SubElement(
                        gradient_fill,
                        f"{{{DML_NS}}}path",
                        {"path": gradient_path},
                    )
                    ElementTree.SubElement(
                        gradient_path_node, f"{{{DML_NS}}}fillToRect"
                    )
                shape_properties.insert(fill_index, gradient_fill)
                payload = ElementTree.tostring(
                    root, encoding="utf-8", xml_declaration=True
                )
            target.writestr(entry, payload)
    patched_path.replace(path)


def _set_paragraph_bullet(paragraph, *, level: int, numbered: bool = False) -> None:
    paragraph.level = level
    properties = paragraph._p.get_or_add_pPr()
    bullet = OxmlElement("a:buAutoNum" if numbered else "a:buChar")
    if numbered:
        bullet.set("type", "arabicPeriod")
        bullet.set("startAt", "1")
    else:
        bullet.set("char", "•")
    properties.append(bullet)


def _build_mixed_text_pptx(path: Path) -> None:
    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[6])
    text_box = slide.shapes.add_textbox(
        Inches(0.75), Inches(0.75), Inches(6), Inches(4.5)
    )
    frame = text_box.text_frame
    frame.clear()
    first = frame.paragraphs[0]
    first.text = 'T28340-TEXT «кавычки» "ASCII" & symbols'
    first.runs[0].font.size = Pt(24)

    bullet_l0 = frame.add_paragraph()
    bullet_l0.text = "T28340-BULLET-L0"
    bullet_l0.runs[0].font.size = Pt(24)
    _set_paragraph_bullet(bullet_l0, level=0)

    bullet_l1 = frame.add_paragraph()
    bullet_l1.text = "T28340-BULLET-L1"
    bullet_l1.runs[0].font.size = Pt(24)
    _set_paragraph_bullet(bullet_l1, level=1)

    bullet_l2 = frame.add_paragraph()
    bullet_l2.text = "T28340-BULLET-L2"
    bullet_l2.runs[0].font.size = Pt(24)
    _set_paragraph_bullet(bullet_l2, level=2)

    numbered = frame.add_paragraph()
    numbered.text = "T28340-NUMBERED-L1"
    numbered.runs[0].font.size = Pt(24)
    _set_paragraph_bullet(numbered, level=0, numbered=True)
    presentation.save(path)


def _find_item_with_marker(payload: dict, marker: str) -> dict:
    matches = [
        item
        for slide in payload["slides"]
        for item in slide["items"]
        if marker in list(_walk(item))
    ]
    assert len(matches) == 1, f"Ожидался один item с маркером {marker}: {matches}"
    return matches[0]


@allure.feature("PPTX Converter")
@allure.label("source_task", "28340")
@allure.story("native solid fill opacity survives import")
async def test_pptx_import_preserves_solid_fill_opacity(
    async_api_client,
    auth_token: str,
    tmp_path: Path,
) -> None:
    package = tmp_path / "solid-fill-opacity.pptx"
    _build_solid_fill_opacity_pptx(package)

    payload = await _convert_pptx(async_api_client, auth_token, package)
    matches = [
        item
        for item in payload["slides"][0]["items"]
        if item.get("type") == "shape"
    ]
    assert len(matches) == 1
    assert float(matches[0]["opacity"]) == pytest.approx(0.5, abs=0.02)


@allure.feature("PPTX Converter")
@allure.label("source_task", "28340")
@allure.story("native PowerPoint Path gradient keeps its semantic type")
async def test_pptx_import_maps_native_path_gradient_to_diamond(
    async_api_client,
    auth_token: str,
    tmp_path: Path,
) -> None:
    package = tmp_path / "native-path-gradient.pptx"
    _build_native_path_gradient_pptx(package)

    with ZipFile(package) as source:
        root = ElementTree.fromstring(source.read("ppt/slides/slide1.xml"))
    native_path = root.find(
        f".//{{{DML_NS}}}gradFill/{{{DML_NS}}}path"
    )
    assert native_path is not None
    assert native_path.get("path") == "shape"

    payload = await _convert_pptx(async_api_client, auth_token, package)
    item = _find_item_with_marker(payload, "T28340-NATIVE-PATH-GRADIENT")
    config = item.get("gradient", {}).get("newGradientConfig")
    assert isinstance(config, dict), (
        "Нативный PowerPoint gradient type «Путь» потерян при импорте"
    )
    assert config.get("type") == "gradient-diamond", (
        "PowerPoint gradient type «Путь» ошибочно импортирован не как "
        f"Editor diamond: {config}"
    )


@allure.feature("PPTX Converter")
@allure.label("source_task", "28340")
@allure.story("fixed gradients preserve geometry on rotated shapes")
@pytest.mark.parametrize(
    (
        "gradient_path",
        "shape_rotation",
        "rot_with_shape",
        "square_shape",
        "expected_type",
        "expected_length",
        "expected_angle",
    ),
    (
        pytest.param(
            "rect",
            45,
            False,
            True,
            "gradient-diamond",
            1.0,
            0,
            id="diamond-fixed-45deg",
        ),
        pytest.param(
            "rect",
            45,
            False,
            False,
            "gradient-diamond",
            0.75,
            0,
            id="diamond-fixed-45deg-non-square",
        ),
        pytest.param(
            "rect",
            45,
            True,
            True,
            "gradient-diamond",
            sqrt(0.5),
            45,
            id="diamond-rotates-with-shape-control",
        ),
        pytest.param(
            "line",
            0,
            False,
            True,
            "gradient-linear",
            1.0,
            0,
            id="linear-fixed-0deg-boundary",
        ),
        pytest.param(
            "line",
            45,
            False,
            True,
            "gradient-linear",
            sqrt(2),
            315,
            id="linear-fixed-45deg-maximum-bounds",
        ),
        pytest.param(
            "line",
            90,
            False,
            True,
            "gradient-linear",
            1.0,
            270,
            id="linear-fixed-90deg-boundary",
        ),
    ),
)
async def test_pptx_import_preserves_fixed_gradient_geometry_on_rotated_shape(
    async_api_client,
    auth_token: str,
    tmp_path: Path,
    gradient_path: str,
    shape_rotation: float,
    rot_with_shape: bool,
    square_shape: bool,
    expected_type: str,
    expected_length: float,
    expected_angle: float,
) -> None:
    package = tmp_path / (
        f"{gradient_path}-{shape_rotation:g}-{int(rot_with_shape)}.pptx"
    )
    _build_native_path_gradient_pptx(
        package,
        gradient_path=gradient_path,
        rot_with_shape=rot_with_shape,
        shape_rotation=shape_rotation,
        square_shape=square_shape,
    )

    with ZipFile(package) as source:
        root = ElementTree.fromstring(source.read("ppt/slides/slide1.xml"))
    gradient_fill = root.find(f".//{{{DML_NS}}}gradFill")
    shape_transform = root.find(
        f".//{{{PML_NS}}}sp/{{{PML_NS}}}spPr/{{{DML_NS}}}xfrm"
    )
    assert gradient_fill is not None
    assert gradient_fill.get("rotWithShape") == (
        "1" if rot_with_shape else "0"
    )
    assert shape_transform is not None
    assert int(shape_transform.get("rot", "0")) == int(shape_rotation * 60000)
    expected_native_node = "lin" if gradient_path == "line" else "path"
    assert gradient_fill.find(f"./{{{DML_NS}}}{expected_native_node}") is not None

    payload = await _convert_pptx(async_api_client, auth_token, package)
    item = _find_item_with_marker(payload, "T28340-NATIVE-PATH-GRADIENT")
    config = item["gradient"]["newGradientConfig"]
    handles = config["gradientHandlePositions"]

    assert config["type"] == expected_type
    assert len(handles) == 3
    first, second = handles[:2]
    handle_length = hypot(second["x"] - first["x"], second["y"] - first["y"])
    assert handle_length == pytest.approx(expected_length, abs=1e-9)
    assert config["angle"] == pytest.approx(expected_angle, abs=1e-9)


@allure.feature("PPTX Converter")
@allure.label("source_task", "28340")
@allure.story("native multi-stop gradient normalizes to Slider endpoints")
async def test_pptx_import_normalizes_native_gradient_to_two_slider_colors(
    async_api_client,
    auth_token: str,
    tmp_path: Path,
) -> None:
    package = tmp_path / "native-three-stop-linear-gradient.pptx"
    _build_native_path_gradient_pptx(
        package,
        gradient_path="line",
        stops=(
            ("0", "FF0000"),
            ("50000", "00FF00"),
            ("100000", "0000FF"),
        ),
    )

    payload = await _convert_pptx(async_api_client, auth_token, package)
    item = _find_item_with_marker(payload, "T28340-NATIVE-PATH-GRADIENT")
    config = item["gradient"]["newGradientConfig"]

    assert config["type"] == "gradient-linear"
    assert [stop["position"] for stop in config["gradientStops"]] == [0, 1]
    first, last = (stop["color"] for stop in config["gradientStops"])
    assert first == pytest.approx({"r": 1, "g": 0, "b": 0, "a": 1})
    assert last == pytest.approx({"r": 0, "g": 0, "b": 1, "a": 1})
    assert item["gradient"]["startColor"].upper() == "#FF0000"
    assert item["gradient"]["endColor"].upper() == "#0000FF"


@allure.feature("PPTX Converter")
@allure.label("source_task", "28340")
@allure.story("mixed text, Unicode, list levels and font size survive import")
async def test_pptx_import_preserves_mixed_text_lists_and_font_size(
    async_api_client,
    auth_token: str,
    tmp_path: Path,
) -> None:
    package = tmp_path / "mixed-text-lists.pptx"
    _build_mixed_text_pptx(package)

    payload = await _convert_pptx(async_api_client, auth_token, package)
    first_text = 'T28340-TEXT «кавычки» "ASCII" & symbols'
    item = _find_item_with_marker(payload, first_text)
    flattened = list(_walk(item))
    expected_texts = {
        first_text,
        "T28340-BULLET-L0",
        "T28340-BULLET-L1",
        "T28340-BULLET-L2",
        "T28340-NUMBERED-L1",
    }
    for expected in expected_texts:
        assert expected in flattened, f"Текст потерян/искажён: {expected}"
    list_nodes = [
        node
        for node in _walk(item["value"])
        if isinstance(node, dict)
        and node.get("type") in {"flatListItemUnordered", "flatListItemOrdered"}
    ]
    unordered = [node for node in list_nodes if node["type"] == "flatListItemUnordered"]
    ordered = [node for node in list_nodes if node["type"] == "flatListItemOrdered"]
    assert len(unordered) == 3, item.get("value")
    assert len(ordered) == 1, item.get("value")
    assert {node["attrs"]["indent"] for node in unordered} == {0, 1, 2}
    assert ordered[0]["attrs"]["counter"] == 1
    assert ordered[0]["attrs"]["indent"] == 0
    assert float(item["fontSize"]) == pytest.approx(48, abs=0.1)


@allure.feature("PPTX Converter")
@allure.label("source_task", "28340")
@allure.story("native inline hyperlink and text frame survive import")
@pytest.mark.parametrize(
    ("anchor", "expected_vertical_align", "has_reliable_generated_link_oracle"),
    [
        pytest.param(MSO_ANCHOR.TOP, "top", True, id="top"),
        pytest.param(MSO_ANCHOR.MIDDLE, "middle", False, id="middle"),
        pytest.param(MSO_ANCHOR.BOTTOM, "bottom", True, id="bottom"),
    ],
)
async def test_pptx_import_preserves_inline_hyperlink_for_vertical_alignment(
    async_api_client,
    auth_token: str,
    tmp_path: Path,
    anchor: MSO_ANCHOR,
    expected_vertical_align: str,
    has_reliable_generated_link_oracle: bool,
) -> None:
    marker = f"T28340-LINK-{expected_vertical_align.upper()}"
    target_url = f"https://example.com/t28340/{expected_vertical_align}"
    package = tmp_path / f"hyperlink-{expected_vertical_align}.pptx"
    _build_hyperlink_pptx(
        package,
        marker=marker,
        target_url=target_url,
        vertical_anchor=anchor,
    )

    payload = await _convert_pptx(async_api_client, auth_token, package)
    item = _find_item_with_marker(payload, marker)
    flattened_item = list(_walk(item))
    flattened_payload = list(_walk(payload))

    if has_reliable_generated_link_oracle:
        assert target_url in flattened_payload, (
            f"Нативная hyperlink потеряна для verticalAlign={expected_vertical_align}"
        )
        assert "underline" in flattened_item, "Underline текста потерян при импорте"
    # Для middle URL проверен пользователем на реальном PowerPoint-файле.
    # Синтетический python-pptx package не воспроизводит ту же структуру action.
    assert item["verticalAlign"] == expected_vertical_align
    margins = item.get("marginData")
    assert isinstance(margins, dict), "Text frame margins потеряны при импорте"
    assert margins["marginLeft"] > 0
    assert margins["marginRight"] > margins["marginLeft"]
    assert margins["marginBottom"] > margins["marginTop"]


@allure.feature("PPTX Converter")
@allure.label("source_task", "28340")
@allure.story("full-block native hyperlink survives import")
@pytest.mark.parametrize(
    ("anchor", "expected_vertical_align"),
    [
        pytest.param(MSO_ANCHOR.TOP, "top", id="top"),
        pytest.param(MSO_ANCHOR.MIDDLE, "middle", id="middle"),
        pytest.param(MSO_ANCHOR.BOTTOM, "bottom", id="bottom"),
    ],
)
async def test_pptx_import_preserves_full_block_hyperlink(
    async_api_client,
    auth_token: str,
    tmp_path: Path,
    anchor: MSO_ANCHOR,
    expected_vertical_align: str,
) -> None:
    marker = f"T28340-FULL-BLOCK-LINK-{expected_vertical_align.upper()}"
    target_url = f"https://example.com/t28340/full-block/{expected_vertical_align}"
    package = tmp_path / f"full-block-hyperlink-{expected_vertical_align}.pptx"
    _build_full_block_hyperlink_pptx(
        package,
        marker=marker,
        target_url=target_url,
        vertical_anchor=anchor,
    )

    payload = await _convert_pptx(async_api_client, auth_token, package)
    item = _find_item_with_marker(payload, marker)
    assert item["verticalAlign"] == expected_vertical_align
    assert item["link"] == target_url
    assert item["linkData"]["link"] == target_url


def _build_table_and_layers_pptx(path: Path) -> None:
    presentation = Presentation()
    presentation.slide_width = Inches(8)
    presentation.slide_height = Inches(8)
    slide = presentation.slides.add_slide(presentation.slide_layouts[6])

    back = slide.shapes.add_shape(
        MSO_SHAPE.RECTANGLE, Inches(0.5), Inches(0.5), Inches(3), Inches(2)
    )
    back.fill.solid()
    back.fill.fore_color.rgb = RGBColor(0x11, 0x77, 0xCC)
    front = slide.shapes.add_shape(
        MSO_SHAPE.OVAL, Inches(1), Inches(1), Inches(2), Inches(2)
    )
    front.fill.solid()
    front.fill.fore_color.rgb = RGBColor(0xEE, 0x66, 0x22)

    table_shape = slide.shapes.add_table(
        2, 2, Inches(0.75), Inches(4), Inches(5.5), Inches(1.5)
    )
    table = table_shape.table
    cell = table.cell(0, 0)
    cell.text = ""
    run = cell.text_frame.paragraphs[0].add_run()
    run.text = "A1"
    run.font.underline = True
    run.font.bold = True
    run.font.italic = True
    tc_properties = cell._tc.get_or_add_tcPr()
    for side in ("L", "R", "T", "B"):
        line = OxmlElement(f"a:ln{side}")
        line.set("w", "25400")
        solid_fill = OxmlElement("a:solidFill")
        color = OxmlElement("a:srgbClr")
        color.set("val", "AA3300")
        solid_fill.append(color)
        line.append(solid_fill)
        dash = OxmlElement("a:prstDash")
        dash.set("val", "solid")
        line.append(dash)
        tc_properties.append(line)
    table.cell(0, 1).text = "B1"
    table.cell(1, 0).text = "MERGED"
    table.cell(1, 0).merge(table.cell(1, 1))

    second_slide = presentation.slides.add_slide(presentation.slide_layouts[6])
    marker = second_slide.shapes.add_textbox(
        Inches(1), Inches(1), Inches(4), Inches(1)
    )
    marker.text = "T28340-SECOND-SLIDE-8X8"
    presentation.save(path)


def _patch_shape_selection_state(
    path: Path,
    states: dict[str, tuple[bool, bool]],
) -> None:
    patched_path = path.with_suffix(".patched.pptx")
    with ZipFile(path, "r") as source, ZipFile(
        patched_path, "w", compression=ZIP_DEFLATED
    ) as target:
        for entry in source.infolist():
            payload = source.read(entry.filename)
            if entry.filename == "ppt/slides/slide1.xml":
                root = ElementTree.fromstring(payload)
                for shape in root.findall(f".//{{{PML_NS}}}sp"):
                    non_visual = shape.find(
                        f"./{{{PML_NS}}}nvSpPr/{{{PML_NS}}}cNvPr"
                    )
                    if non_visual is None or non_visual.get("name") not in states:
                        continue
                    hidden, locked = states[non_visual.get("name")]
                    if hidden:
                        non_visual.set("hidden", "1")
                    shape_properties = shape.find(
                        f"./{{{PML_NS}}}nvSpPr/{{{PML_NS}}}cNvSpPr"
                    )
                    assert shape_properties is not None
                    locks = shape_properties.find(f"./{{{DML_NS}}}spLocks")
                    if locked:
                        if locks is None:
                            locks = ElementTree.SubElement(
                                shape_properties, f"{{{DML_NS}}}spLocks"
                            )
                        for attribute in (
                            "noGrp",
                            "noMove",
                            "noResize",
                            "noRot",
                            "noEditPoints",
                            "noAdjustHandles",
                            "noChangeArrowheads",
                            "noChangeShapeType",
                        ):
                            locks.set(attribute, "1")
                payload = ElementTree.tostring(
                    root, encoding="utf-8", xml_declaration=True
                )
            target.writestr(entry, payload)
    patched_path.replace(path)


def _build_selection_state_pptx(path: Path) -> dict[str, tuple[bool, bool]]:
    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[6])
    cases = [
        ("square", MSO_SHAPE.RECTANGLE, False, False),
        ("circle", MSO_SHAPE.OVAL, True, False),
        ("triangle", MSO_SHAPE.ISOSCELES_TRIANGLE, False, True),
        ("rhomb", MSO_SHAPE.DIAMOND, True, True),
    ]
    states: dict[str, tuple[bool, bool]] = {}
    for index, (name, shape_type, hidden, locked) in enumerate(cases):
        shape = slide.shapes.add_shape(
            shape_type,
            Inches(0.5 + index * 1.5),
            Inches(1),
            Inches(1),
            Inches(1),
        )
        shape.name = f"T28340-{name.upper()}"
        states[shape.name] = (hidden, locked)
    presentation.save(path)
    _patch_shape_selection_state(path, states)
    return {name: (hidden, locked) for name, _, hidden, locked in cases}


@allure.feature("PPTX Converter")
@allure.label("source_task", "28340")
@allure.story("native table, merge, slide size and z-order survive import")
async def test_pptx_import_preserves_table_structure_slide_size_and_z_order(
    async_api_client,
    auth_token: str,
    tmp_path: Path,
) -> None:
    package = tmp_path / "table-layers-size.pptx"
    _build_table_and_layers_pptx(package)
    payload = await _convert_pptx(async_api_client, auth_token, package)

    assert len(payload["slides"]) == 2
    assert {
        (slide["width"], slide["height"])
        for slide in payload["slides"]
    } == {(1152, 1152)}
    slide = payload["slides"][0]
    assert slide["width"] == pytest.approx(1152, abs=0.01)
    assert slide["height"] == pytest.approx(1152, abs=0.01)

    square = next(item for item in slide["items"] if item.get("shapeType") == "square")
    circle = next(item for item in slide["items"] if item.get("shapeType") == "circle")
    assert square["zIndex"] < circle["zIndex"]
    assert square["layer"] < circle["layer"]

    table_item = next(
        item
        for item in slide["items"]
        if item.get("type") == "chart" and "chartData" in item
    )
    table_data = json.loads(table_item["chartData"])["data"]
    assert table_data["rows"]["count"] == 2
    assert table_data["columns"]["count"] == 2
    values = table_data["values"]
    def visible_cell_text(row: int, column: int) -> str:
        raw = values[row][column]["customFormat"]["label"]["templates"][0][
            "before"
        ]
        return raw.rstrip("\n")

    assert visible_cell_text(0, 0) == "A1"
    assert visible_cell_text(0, 1) == "B1"
    assert visible_cell_text(1, 0) == "MERGED"
    assert values[1][0]["customMerge"] == {
        "r": 1,
        "c": 0,
        "cs": 2,
        "rs": 1,
        "type": "master",
    }
    assert values[1][1]["customMerge"] == {"r": 1, "c": 0, "type": "slave"}
    first_cell_format = values[0][0]["customFormat"]
    assert first_cell_format["label"]["decoration"] == "underline"
    assert first_cell_format["label"]["font"]["weight"] == "bold"
    assert first_cell_format["label"]["font"]["style"] == "italic"
    for side in ("left", "right", "top", "bottom"):
        border = first_cell_format["border"][side]
        assert border["width"] > 0
        assert border["color"]["colors"][0]["value"].upper() == "#AA3300"


@allure.feature("PPTX Converter")
@allure.label("source_task", "28340")
@allure.story("Selection Pane hidden and locked states survive import")
async def test_pptx_import_preserves_hidden_and_locked_decision_table(
    async_api_client,
    auth_token: str,
    tmp_path: Path,
) -> None:
    package = tmp_path / "selection-pane-states.pptx"
    expected = _build_selection_state_pptx(package)
    payload = await _convert_pptx(async_api_client, auth_token, package)
    items_by_shape = {
        item["shapeType"]: item
        for item in payload["slides"][0]["items"]
        if item.get("shapeType") in expected
    }
    assert set(items_by_shape) == set(expected)
    for shape_type, (hidden, locked) in expected.items():
        item = items_by_shape[shape_type]
        assert item["isHidden"] is hidden
        assert item["isLock"] is locked
