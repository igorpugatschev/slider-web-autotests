"""Сквозные olddev-проверки PPTX import/export для Bitrix 28340."""

from __future__ import annotations

import base64
from copy import deepcopy
from io import BytesIO
import json
import time
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile

import allure
import pytest
from PIL import Image
from playwright.sync_api import Page, expect
from pptx import Presentation
from pptx.oxml.ns import nsmap
from pptx.util import Inches

from tests.ui.editor_content_helpers import (
    create_disposable_presentation,
    delete_presentation,
    get_presentation_json,
    set_presentation_json,
)
from tests.ui.editor_regression_helpers import (
    assert_editor_runtime_identity,
    open_owned_editor,
    presentation_is_absent,
)
from tests.test_pptx_import_fidelity import (
    _build_table_and_layers_pptx,
    _convert_pptx,
)
from tests.ui.test_editor_format_painter import (
    _format_painter_presentation_json,
    _shape_item,
    _text_item,
)
from utils.test_layer_contracts import ExpectedStageDefect


OOXML_NS = nsmap("p", "a")
PML_NS = OOXML_NS["p"]
DML_NS = OOXML_NS["a"]
SVG_NS = "http" + "://www.w3.org/2000/svg"
PROBE_COLOR = "4477CC"
DIAMOND_START_COLOR = "1A7BC4"
DIAMOND_END_COLOR = "E35D09"
DIAMOND_START_ALPHA = 0.73
DIAMOND_END_ALPHA = 0.41
SHAPE_ID = 2_834_001
GRADIENT_ID = 2_834_002
LOGO_ID = 2_834_100
FULL_BLOCK_LINK_ID = 2_834_300
INLINE_LINK_ID = 2_834_301
FULL_BLOCK_URL = "https://example.com/t28340/full-block"
INLINE_URL = "https://example.com/t28340/inline"
NUMERATION_ID = 2_834_400
FONT_WEIGHT_BASE_ID = 2_834_500
CLOSED_CURVE_ID = 2_834_600


class EditorGlobalBrandingExportStageDefect(ExpectedStageDefect):
    """27898: global logo persists, but is absent from render and PPTX."""


def _walk_items(items: list[dict]):
    """Обойти элементы слайда и вложенные контейнеры групп."""
    for item in items:
        yield item
        children = item.get("shape_container") or []
        yield from _walk_items(children)


def _image_data_uri(image_format: str) -> str:
    if image_format == "svg":
        payload = (
            f'<svg xmlns="{SVG_NS}" width="4" height="2">'
            '<rect width="4" height="2" fill="#4477CC"/></svg>'
        ).encode()
        return "data:image/svg+xml;base64," + base64.b64encode(payload).decode()

    image = Image.new("RGB", (4, 2), (68, 119, 204))
    buffer = BytesIO()
    image.save(buffer, format="PNG" if image_format == "png" else "JPEG")
    mime = "image/png" if image_format == "png" else "image/jpeg"
    return f"data:{mime};base64," + base64.b64encode(buffer.getvalue()).decode()


def _branding_logo_presentation(image_format: str, scope: str) -> dict:
    payload = _format_painter_presentation_json()
    logo = {
        "id": LOGO_ID,
        "type": "branding",
        "brandingSubtype": "logo",
        "brandingScope": scope,
        "media": _image_data_uri(image_format),
        "mediaNaturalWidth": 400,
        "mediaNaturalHeight": 200,
        "position": "bottom-left",
        "marginVertical": 72,
        "marginHorizontal": 48,
        "sizePercent": 65,
        "slideId": 1,
        "top": 760,
        "left": 48,
        "width": 400,
        "height": 200,
        "angle": 0,
        "transform": "rotate(0deg)",
        "opacity": 1,
        "zIndex": 1,
        "resize": {"sides": "all", "type": "proportional"},
        "shadow": {"type": "none", "value": "unset", "opacity": 0},
        "options": [],
    }
    payload["slides"][0]["items"] = [logo]
    payload["slides"][0]["itemCount"] = 1
    payload["slides"][0]["maxLayer"] = 1
    payload["maxId"] = LOGO_ID
    payload["branding"] = {
        "logotype": {
            "align": "bottom-left",
            "margin": {"vertical": 72, "horizontal": 48},
            "scale": 65,
            "scope": scope,
        }
    }
    payload["title"] = f"T28340 branding {image_format} {scope}"
    return payload


def _assert_branding_package(path: Path, image_format: str) -> None:
    with ZipFile(path) as package:
        names = package.namelist()
        tag_payload = b"\n".join(
            package.read(name) for name in names if name.startswith("ppt/tags/")
        )
        media_names = [name.lower() for name in names if name.startswith("ppt/media/")]
    assert b"SLIDER_AI_WEB_BRANDING_LOGOTYPE" in tag_payload
    expected_suffixes = {
        "png": (".png",),
        "jpeg": (".jpg", ".jpeg"),
        "svg": (".svg",),
    }[image_format]
    assert any(name.endswith(expected_suffixes) for name in media_names), media_names


def _group_roundtrip_presentation() -> dict:
    payload = _format_painter_presentation_json()
    group_id = 2_834_200
    back = _shape_item(
        id=group_id + 1,
        slideId=1,
        value="T28340-GROUP-BACK",
        top=10,
        left=10,
        width=300,
        height=180,
        zIndex=1,
        parentId=group_id,
        groupId=group_id,
        backgroundColor="#4477CC",
    )
    front = _text_item(
        id=group_id + 2,
        slideId=1,
        value="T28340-GROUP-FRONT",
        top=70,
        left=90,
        width=260,
        height=70,
        zIndex=2,
        parentId=group_id,
        groupId=group_id,
    )
    group = _shape_item(
        id=group_id,
        type="msoGroup",
        shapeType="msoGroup",
        slideId=1,
        value="",
        top=240,
        left=320,
        width=400,
        height=240,
        zIndex=1,
        isHidden=True,
        isLock=True,
        shape_container=[back, front],
    )
    payload["slides"][0]["items"] = [group]
    payload["slides"][0]["itemCount"] = 1
    payload["slides"][0]["maxLayer"] = 1
    payload["maxId"] = group_id + 2
    payload["title"] = "T28340 group round-trip"
    return payload


def _linked_text_roundtrip_presentation(link_kind: str) -> dict:
    payload = _format_painter_presentation_json()
    full_block = _text_item(
        id=FULL_BLOCK_LINK_ID,
        value={
            "type": "doc",
            "attrs": {"textType": "main"},
            "content": [
                {
                    "type": "paragraph",
                    "content": [
                        {"type": "text", "text": "T28340-FULL-BLOCK-LINK"}
                    ],
                }
            ],
        },
        link=FULL_BLOCK_URL,
        linkData={"link": FULL_BLOCK_URL, "originalTextColor": "text"},
        color="accent2",
        verticalAlign="middle",
        marginData={
            "marginLeft": 0.31,
            "marginRight": 0.47,
            "marginTop": 0.19,
            "marginBottom": 0.53,
        },
        top=180,
        left=220,
        width=720,
        height=180,
        zIndex=1,
    )
    inline = _text_item(
        id=INLINE_LINK_ID,
        value={
            "type": "doc",
            "attrs": {"textType": "main"},
            "content": [
                {
                    "type": "paragraph",
                    "content": [
                        {"type": "text", "text": "T28340-INLINE-PREFIX "},
                        {
                            "type": "text",
                            "text": "T28340-INLINE-LINK",
                            "marks": [
                                {"type": "link", "attrs": {"href": INLINE_URL}},
                                {
                                    "type": "textStyle",
                                    "attrs": {
                                        "color": "#AA3366",
                                        "fontSize": "28px",
                                        "fontFamily": "Montserrat",
                                    },
                                },
                                {"type": "underline"},
                            ],
                        },
                    ],
                }
            ],
        },
        verticalAlign="bottom",
        marginData={
            "marginLeft": 0.13,
            "marginRight": 0.17,
            "marginTop": 0.23,
            "marginBottom": 0.29,
        },
        top=480,
        left=220,
        width=900,
        height=220,
        zIndex=2,
    )
    item = full_block if link_kind == "full-block" else inline
    payload["slides"][0]["items"] = [item]
    payload["slides"][0]["itemCount"] = 1
    payload["slides"][0]["maxLayer"] = 1
    payload["maxId"] = item["id"]
    payload["title"] = f"T28340 {link_kind} linked text round-trip"
    return payload


def _numeration_roundtrip_presentation() -> dict:
    payload = _format_painter_presentation_json()
    font = {
        "fontFamily": "Montserrat",
        "fontWeight": "700",
        "fontSize": 20,
        "color": "text",
        "textAlign": "right",
    }

    def numeration_item(slide_id: int, item_id: int) -> dict:
        return {
            "id": item_id,
            "type": "branding",
            "brandingSubtype": "numeration",
            "brandingScope": "all",
            "width": 90,
            "height": 36,
            "top": 990,
            "left": 1780,
            "slideId": slide_id,
            "transform": "rotate(0deg)",
            "angle": 0,
            "opacity": 1,
            "zIndex": 9000,
            "shadow": {"type": "none", "opacity": 0, "value": "unset"},
            "resize": {"sides": "side", "type": "ordinary"},
            "value": None,
            "font": deepcopy(font),
        }

    first_slide = payload["slides"][0]
    first_slide["items"] = [numeration_item(1, NUMERATION_ID)]
    first_slide["itemCount"] = 1
    first_slide["maxLayer"] = 9000
    second_slide = deepcopy(first_slide)
    second_slide["id"] = 2
    second_slide["order"] = 2
    second_slide["items"] = [numeration_item(2, NUMERATION_ID + 1)]
    payload["slides"] = [first_slide, second_slide]
    payload["maxId"] = NUMERATION_ID + 1
    payload["branding"] = {
        "numeration": {
            "isEnable": True,
            "isEnableTitle": True,
            "font": deepcopy(font),
        }
    }
    payload["title"] = "T28340 native numeration round-trip"
    return payload


def _opacity_export_presentation() -> dict:
    shape = {
        "id": SHAPE_ID,
        "type": "shape",
        "slideId": 1,
        "shapeType": "square",
        "value": "",
        "top": 180,
        "left": 240,
        "width": 720,
        "height": 360,
        "angle": 0,
        "transform": "rotate(0deg)",
        "opacity": 1,
        "backgroundColorOpacity": 0.5,
        "zIndex": 1,
        "backgroundColor": f"#{PROBE_COLOR}",
        "fontSize": 24,
        "fontWeight": "400",
        "fontFamily": "Montserrat",
        "color": "text",
        "textAlign": "center",
        "verticalAlign": "middle",
        "lineHeight": 1.2,
        "letterSpacing": 0,
        "stroke": {"color": "#112233", "width": 0, "opacity": 1},
        "shadow": {"type": "none", "value": "unset", "opacity": 0.2},
        "options": ["backgroundColor", "border", "opacity"],
        "resize": {"sides": "all", "type": "ordinary"},
        "radius": 0,
        "gradient": {
            "angle": 180,
            "startColor": f"#{PROBE_COLOR}",
            "endColor": f"#{PROBE_COLOR}",
            "startColorOpacity": 1,
            "endColorOpacity": 1,
            "isGradient": False,
        },
        "borderGradient": {
            "angle": 180,
            "startColor": "#112233",
            "endColor": "#112233",
            "startColorOpacity": 1,
            "endColorOpacity": 1,
            "isGradient": False,
        },
    }
    gradient_shape = {
        **shape,
        "id": GRADIENT_ID,
        "left": 1080,
        "opacity": 0.6,
        "backgroundColor": "#112233",
        "backgroundColorOpacity": 1,
        "zIndex": 2,
        "gradient": {
            "angle": 90,
            "startColor": "#112233",
            "endColor": "#445566",
            "startColorOpacity": 0.75,
            "endColorOpacity": 0.5,
            "isGradient": True,
        },
    }
    slide = {
        "id": 1,
        "order": 1,
        "items": [shape, gradient_shape],
        "itemCount": 2,
        "maxLayer": 2,
        "width": 1920,
        "height": 1080,
        "image": None,
        "backgroundColor": "#FFFFFF",
        "bgMode": "color",
        "isModificated": False,
        "isActive": True,
        "isSelected": True,
        "isVisible": True,
    }
    return {
        "title": "T28340 opacity export",
        "device": "qa",
        "mail": "qa",
        "colors": {
            "background": "#FFFFFF",
            "text": "#111111",
            "accent1": f"#{PROBE_COLOR}",
            "accent2": "#112233",
            "transparent": "transparent",
        },
        "slides": [slide],
        "maxId": GRADIENT_ID,
        "slideMaxId": 1,
        "groupedItems": {},
        "scale": 0.44,
        "isTemplate": False,
        "templateList": "[]",
    }


def _font_weight_export_presentation(table_item: dict) -> dict:
    """Собрать три экспортных пути вокруг границы semiBold."""
    payload = _format_painter_presentation_json()
    weights = ("500", "600", "700")
    text_items = [
        _text_item(
            id=FONT_WEIGHT_BASE_ID + index,
            value=f"T28340-TEXT-WEIGHT-{weight}",
            fontWeight=weight,
            top=80 + index * 120,
            left=100,
            width=560,
            height=80,
            zIndex=index + 1,
        )
        for index, weight in enumerate(weights)
    ]
    shape_items = [
        _shape_item(
            id=FONT_WEIGHT_BASE_ID + 10 + index,
            value=f"T28340-SHAPE-WEIGHT-{weight}",
            fontWeight=weight,
            top=80 + index * 150,
            left=850,
            width=620,
            height=110,
            zIndex=10 + index,
        )
        for index, weight in enumerate(weights)
    ]

    table_item = deepcopy(table_item)
    table_item.update(
        {
            "id": FONT_WEIGHT_BASE_ID + 20,
            "slideId": 1,
            "top": 520,
            "left": 100,
            "zIndex": 20,
        }
    )
    chart_data = json.loads(table_item["chartData"])
    values = chart_data["data"]["values"]
    for (row, column), weight in zip(((0, 0), (0, 1), (1, 0)), weights):
        label = values[row][column]["customFormat"]["label"]
        label["templates"][0]["before"] = (
            f"T28340-TABLE-WEIGHT-{weight}\n"
        )
        label.setdefault("font", {})["weight"] = weight
    table_item["chartData"] = json.dumps(chart_data)

    items = [*text_items, *shape_items, table_item]
    payload["slides"][0]["items"] = items
    payload["slides"][0]["itemCount"] = len(items)
    payload["slides"][0]["maxLayer"] = 20
    payload["maxId"] = FONT_WEIGHT_BASE_ID + 20
    payload["title"] = "T28340 font weight export boundary"
    return payload


def _closed_curve_export_presentation() -> dict:
    payload = _format_painter_presentation_json()
    curve = _shape_item(
        id=CLOSED_CURVE_ID,
        shapeType="curve",
        value="T28340-CLOSED-CURVE",
        top=180,
        left=360,
        width=300,
        height=300,
        zIndex=1,
        svgShapeData={
            "pathData": "M0,0 L300,0 L300,300 Z",
            "width": 300,
            "height": 300,
            "figureType": "sharp",
        },
    )
    payload["slides"][0]["items"] = [curve]
    payload["slides"][0]["itemCount"] = 1
    payload["slides"][0]["maxLayer"] = 1
    payload["maxId"] = CLOSED_CURVE_ID
    payload["title"] = "T28340 closed curve export"
    return payload


def _gradient_matrix_presentation() -> dict:
    payload = _opacity_export_presentation()
    base = payload["slides"][0]["items"][0]
    gradient_types = (
        "gradient-linear",
        "gradient-radial",
        "gradient-angular",
        "gradient-diamond",
    )
    handles_by_type = {
        "gradient-linear": [
            {"x": 0, "y": 0.5},
            {"x": 1, "y": 0.5},
            {"x": 0.5, "y": 0.5},
        ],
        "gradient-radial": [
            {"x": 0.5, "y": 0.5},
            {"x": 0.5, "y": 1.2},
            {"x": 1.2, "y": 0.5},
        ],
        "gradient-angular": [
            {"x": 0.5, "y": 0.5},
            {"x": 1, "y": 0.5},
            {"x": 0.5, "y": 1},
        ],
        "gradient-diamond": [
            {"x": 0.5, "y": 0.5},
            {"x": 0.995, "y": 0.995},
            {"x": 0.005, "y": 0.995},
        ],
    }
    shapes = []
    for index, gradient_type in enumerate(gradient_types):
        config = {
            "type": gradient_type,
            "gradientHandlePositions": handles_by_type[gradient_type],
            "gradientStops": [
                {"position": 0, "color": {"r": 1, "g": 0, "b": 0, "a": 0.8}},
                {"position": 1, "color": {"r": 0, "g": 0, "b": 1, "a": 0.4}},
            ],
            "angle": 0 if gradient_type == "gradient-radial" else 45,
        }
        shapes.append(
            {
                **base,
                "id": SHAPE_ID + index,
                "left": 120 + (index % 2) * 900,
                "top": 120 + (index // 2) * 480,
                "width": 720,
                "height": 300,
                "opacity": 1,
                "zIndex": index + 1,
                "gradient": {
                    "angle": config["angle"],
                    "startColor": "#FF0000",
                    "endColor": "#0000FF",
                    "startColorOpacity": 0.8,
                    "endColorOpacity": 0.4,
                    "isGradient": True,
                    "newGradientConfig": config,
                },
            }
        )
    payload["slides"][0]["items"] = shapes
    payload["slides"][0]["itemCount"] = len(shapes)
    payload["slides"][0]["maxLayer"] = len(shapes)
    payload["maxId"] = SHAPE_ID + len(shapes) - 1
    payload["title"] = "T28340 gradient matrix"
    return payload


def _diamond_gradient_presentation() -> dict:
    payload = _gradient_matrix_presentation()
    diamond = next(
        item
        for item in payload["slides"][0]["items"]
        if item["gradient"]["newGradientConfig"]["type"]
        == "gradient-diamond"
    )
    diamond["id"] = GRADIENT_ID
    diamond["zIndex"] = 1
    diamond["gradient"].update(
        {
            "startColor": f"#{DIAMOND_START_COLOR}",
            "endColor": f"#{DIAMOND_END_COLOR}",
            "startColorOpacity": DIAMOND_START_ALPHA,
            "endColorOpacity": DIAMOND_END_ALPHA,
        }
    )
    diamond["gradient"]["newGradientConfig"]["gradientStops"] = [
        {
            "position": 0,
            "color": {
                "r": 0x1A / 255,
                "g": 0x7B / 255,
                "b": 0xC4 / 255,
                "a": DIAMOND_START_ALPHA,
            },
        },
        {
            "position": 1,
            "color": {
                "r": 0xE3 / 255,
                "g": 0x5D / 255,
                "b": 0x09 / 255,
                "a": DIAMOND_END_ALPHA,
            },
        },
    ]
    payload["slides"][0]["items"] = [diamond]
    payload["slides"][0]["itemCount"] = 1
    payload["slides"][0]["maxLayer"] = 1
    payload["maxId"] = GRADIENT_ID
    payload["title"] = "T28340 diamond gradient native type"
    return payload


def _wait_shape_model(
    api_client,
    auth_token: str,
    presentation_id: int,
    *,
    expected_opacity: float | None = None,
) -> dict:
    deadline = time.monotonic() + 60
    observed: list[dict] = []
    while time.monotonic() < deadline:
        payload = get_presentation_json(api_client, auth_token, presentation_id)
        observed = [
            item
            for slide in payload.get("slides", [])
            for item in slide.get("items", [])
            if item.get("type") == "shape"
            and item.get("backgroundColor", "").lstrip("#").upper() == PROBE_COLOR
        ]
        if len(observed) == 1:
            if expected_opacity is None or abs(
                float(observed[0].get("opacity", -1)) - expected_opacity
            ) <= 0.02:
                return observed[0]
        time.sleep(0.5)
    raise AssertionError(
        "Контрольная фигура не появилась в persistence с ожидаемой opacity: "
        f"{observed}"
    )


def _exported_fill_alpha(path: Path) -> int:
    with ZipFile(path) as package:
        root = ElementTree.fromstring(package.read("ppt/slides/slide1.xml"))
    matches = []
    for color in root.findall(f".//{{{DML_NS}}}srgbClr"):
        if color.get("val", "").upper() != PROBE_COLOR:
            continue
        alpha = color.find(f"./{{{DML_NS}}}alpha")
        matches.append(100000 if alpha is None else int(alpha.get("val", "-1")))
    assert len(matches) == 1, (
        f"В экспортированном PPTX ожидалась одна заливка {PROBE_COLOR}: {matches}"
    )
    return matches[0]


def _exported_gradient_alphas(path: Path) -> dict[str, int]:
    with ZipFile(path) as package:
        root = ElementTree.fromstring(package.read("ppt/slides/slide1.xml"))
    result: dict[str, int] = {}
    for gradient in root.findall(f".//{{{DML_NS}}}gradFill"):
        for color in gradient.findall(
            f"./{{{DML_NS}}}gsLst/{{{DML_NS}}}gs/{{{DML_NS}}}srgbClr"
        ):
            value = color.get("val", "").upper()
            if value not in {"112233", "445566"}:
                continue
            alpha = color.find(f"./{{{DML_NS}}}alpha")
            result[value] = 100000 if alpha is None else int(alpha.get("val", "-1"))
    assert set(result) == {"112233", "445566"}
    return result


def _exported_native_gradient_fills(path: Path) -> list[dict]:
    with ZipFile(path) as package:
        root = ElementTree.fromstring(package.read("ppt/slides/slide1.xml"))
    fills = []
    for gradient_fill in root.findall(f".//{{{DML_NS}}}gradFill"):
        path_node = gradient_fill.find(f"./{{{DML_NS}}}path")
        stops = []
        for stop in gradient_fill.findall(
            f"./{{{DML_NS}}}gsLst/{{{DML_NS}}}gs"
        ):
            color = stop.find(f"./{{{DML_NS}}}srgbClr")
            assert color is not None
            alpha = color.find(f"./{{{DML_NS}}}alpha")
            stops.append(
                {
                    "position": int(stop.get("pos", "-1")),
                    "rgb": color.get("val", "").upper(),
                    "alpha": 100000
                    if alpha is None
                    else int(alpha.get("val", "-1")),
                }
            )
        fills.append(
            {
                "path": None if path_node is None else path_node.get("path"),
                "stops": stops,
            }
        )
    return fills


def _assert_exported_gradient_color_payloads(path: Path) -> None:
    with ZipFile(path) as package:
        root = ElementTree.fromstring(package.read("ppt/slides/slide1.xml"))
        media = {
            name: package.read(name)
            for name in package.namelist()
            if name.startswith("ppt/media/")
        }

    expected_native_stops = [
        {"position": 0, "rgb": "FF0000", "alpha": 80000},
        {"position": 100000, "rgb": "0000FF", "alpha": 40000},
    ]
    native_fills = []
    for gradient_fill in root.findall(f".//{{{DML_NS}}}gradFill"):
        stops = []
        for stop in gradient_fill.findall(
            f"./{{{DML_NS}}}gsLst/{{{DML_NS}}}gs"
        ):
            color = stop.find(f"./{{{DML_NS}}}srgbClr")
            assert color is not None
            alpha = color.find(f"./{{{DML_NS}}}alpha")
            stops.append(
                {
                    "position": int(stop.get("pos", "-1")),
                    "rgb": color.get("val", "").upper(),
                    "alpha": 100000
                    if alpha is None
                    else int(alpha.get("val", "-1")),
                }
            )
        native_fills.append(stops)
    assert native_fills == [expected_native_stops] * 3

    raster_payloads = [
        payload for name, payload in media.items() if name.lower().endswith(".png")
    ]
    for name, payload in media.items():
        if not name.lower().endswith(".svg"):
            continue
        svg = ElementTree.fromstring(payload)
        image_node = svg.find(f".//{{{SVG_NS}}}image")
        assert image_node is not None
        data_uri = next(
            value
            for key, value in image_node.attrib.items()
            if key.endswith("href") and value.startswith("data:image/png;base64,")
        )
        raster_payloads.append(base64.b64decode(data_uri.split(",", 1)[1]))

    assert raster_payloads
    expected_pixels = {(255, 0, 0, 204), (0, 0, 255, 102)}
    for payload in raster_payloads:
        image = Image.open(BytesIO(payload)).convert("RGBA")
        colors = {
            color: count
            for count, color in image.getcolors(maxcolors=image.width * image.height)
        }
        assert all(colors.get(pixel, 0) > 0 for pixel in expected_pixels)


def _export_pptx(page: Page, path: Path, *, timeout: int = 60_000) -> None:
    export_button = page.get_by_test_id("export-btn")
    expect(export_button).to_have_count(1)
    export_button.click(trial=True)
    export_button.click()
    save_pptx = page.get_by_text("Сохранить PPTX", exact=True)
    expect(save_pptx).to_have_count(1)
    with page.expect_download(timeout=timeout) as download_info:
        save_pptx.click()
    download_info.value.save_as(path)


def _assert_native_table_roundtrip(path: Path) -> None:
    presentation = Presentation(str(path))
    assert presentation.slide_width == Inches(8)
    assert presentation.slide_height == Inches(8)
    assert len(presentation.slides) == 2
    tables = [
        shape.table
        for shape in presentation.slides[0].shapes
        if shape.has_table
    ]
    assert len(tables) == 1
    table = tables[0]
    assert len(table.rows) == 2
    assert len(table.columns) == 2
    assert table.cell(0, 0).text.rstrip("\n") == "A1"
    first_run = table.cell(0, 0).text_frame.paragraphs[0].runs[0]
    assert first_run.font.underline
    assert first_run.font.bold
    assert first_run.font.italic
    assert table.cell(1, 0).is_merge_origin
    assert table.cell(1, 0).span_width == 2

    with ZipFile(path) as package:
        root = ElementTree.fromstring(package.read("ppt/slides/slide1.xml"))
    first_cell_properties = root.find(
        f".//{{{DML_NS}}}tbl/{{{DML_NS}}}tr/{{{DML_NS}}}tc/"
        f"{{{DML_NS}}}tcPr"
    )
    assert first_cell_properties is not None
    for side in ("L", "R", "T", "B"):
        line = first_cell_properties.find(f"./{{{DML_NS}}}ln{side}")
        assert line is not None, f"Экспорт потерял границу таблицы ln{side}"
        assert int(line.get("w", "0")) > 0
        color = line.find(
            f"./{{{DML_NS}}}solidFill/{{{DML_NS}}}srgbClr"
        )
        assert color is not None
        assert color.get("val", "").upper() == "AA3300"


def _assert_exported_font_weight_boundary(path: Path) -> None:
    expected = {
        f"T28340-{item_type}-WEIGHT-{weight}": weight == "700"
        for item_type in ("TEXT", "SHAPE", "TABLE")
        for weight in ("500", "600", "700")
    }
    observed: dict[str, bool] = {}
    presentation = Presentation(str(path))
    for shape in presentation.slides[0].shapes:
        text_frames = []
        if shape.has_table:
            text_frames.extend(
                cell.text_frame
                for row in shape.table.rows
                for cell in row.cells
                if not cell.is_spanned
            )
        elif shape.has_text_frame:
            text_frames.append(shape.text_frame)
        for frame in text_frames:
            for paragraph in frame.paragraphs:
                for run in paragraph.runs:
                    for marker in expected:
                        if marker in run.text:
                            assert marker not in observed, (
                                f"Маркер экспортирован повторно: {marker}"
                            )
                            observed[marker] = bool(run.font.bold)

    assert observed == expected


def _assert_exported_closed_curve(path: Path) -> None:
    with ZipFile(path) as package:
        root = ElementTree.fromstring(package.read("ppt/slides/slide1.xml"))
    matching_shapes = [
        shape
        for shape in root.findall(f".//{{{PML_NS}}}sp")
        if "T28340-CLOSED-CURVE"
        in "".join(node.text or "" for node in shape.findall(f".//{{{DML_NS}}}t"))
    ]
    assert len(matching_shapes) == 1
    native_path = matching_shapes[0].find(
        f"./{{{PML_NS}}}spPr/{{{DML_NS}}}custGeom/"
        f"{{{DML_NS}}}pathLst/{{{DML_NS}}}path"
    )
    assert native_path is not None
    command_names = [node.tag.rsplit("}", 1)[-1] for node in native_path]
    assert command_names == ["moveTo", "lnTo", "lnTo", "close"]
    points = []
    for command in native_path[:3]:
        point = command.find(f"./{{{DML_NS}}}pt")
        assert point is not None
        points.append((int(point.get("x", "0")), int(point.get("y", "0"))))
    signed_area_twice = sum(
        x1 * y2 - x2 * y1
        for (x1, y1), (x2, y2) in zip(points, [*points[1:], points[0]])
    )
    assert signed_area_twice > 0, (
        "Экспорт изменил направление обхода замкнутого SVG-контура"
    )


@allure.feature("PPTX Converter and Editor")
@allure.label("source_task", "28340")
@allure.story("branding logo format, tag and layout survive round-trip")
@pytest.mark.parametrize(
    ("image_format", "scope"),
    [
        pytest.param("png", "current", id="png-current"),
        pytest.param("jpeg", "current", id="jpeg-current"),
        pytest.param("svg", "current", id="svg-current"),
        pytest.param(
            "jpeg",
            "all",
            id="jpeg-all",
            marks=pytest.mark.xfail(
                strict=True,
                reason=(
                    "27898: persisted global logo is not attached to the slide "
                    "and is excluded from PPTX export"
                ),
                raises=EditorGlobalBrandingExportStageDefect,
            ),
        ),
        pytest.param(
            "svg",
            "all",
            id="svg-all",
            marks=pytest.mark.xfail(
                strict=True,
                reason=(
                    "27898: persisted global logo is not attached to the slide "
                    "and is excluded from PPTX export"
                ),
                raises=EditorGlobalBrandingExportStageDefect,
            ),
        ),
    ],
)
def test_pptx_branding_logo_roundtrip_preserves_contract(
    authed_page: Page,
    api_client,
    auth_token: str,
    ui_base_url: str,
    tmp_path: Path,
    image_format: str,
    scope: str,
) -> None:
    assert_editor_runtime_identity(authed_page, ui_base_url)
    exported = tmp_path / f"t28340-branding-{image_format}-{scope}.pptx"
    presentation_id = create_disposable_presentation(api_client, auth_token)
    try:
        set_presentation_json(
            api_client,
            auth_token,
            presentation_id,
            _branding_logo_presentation(image_format, scope),
        )
        open_owned_editor(authed_page, ui_base_url, presentation_id)
        logo = authed_page.locator(
            '#editorLayer #board[data-cur-board="current"] '
            "[data-branding-logo]"
        )
        if scope == "current":
            expect(logo).to_have_count(1)
            expect(logo).to_be_visible(timeout=20_000)
        else:
            persisted = get_presentation_json(
                api_client,
                auth_token,
                presentation_id,
            )
            global_logos = [
                item
                for slide in persisted["slides"]
                for item in slide["items"]
                if item.get("type") == "branding"
                and item.get("brandingSubtype") == "logo"
                and item.get("brandingScope") == "all"
            ]
            assert len(global_logos) == 1
            # DOM-visibility global logo проверяет отдельный strict-XFAIL
            # test_editor_hiding_global_branding_layer_affects_only_current_slide.
        _export_pptx(authed_page, exported)
        try:
            _assert_branding_package(exported, image_format)
        except AssertionError as exc:
            if scope == "all" and global_logos:
                raise EditorGlobalBrandingExportStageDefect(
                    "Global logo сохранён в API, но отсутствует в PPTX: "
                    f"format={image_format}, scope={scope}"
                ) from exc
            raise

        converted = _convert_pptx(api_client, auth_token, exported)
        logos = [
            item
            for slide in converted["slides"]
            for item in slide["items"]
            if item.get("type") == "branding"
            and item.get("brandingSubtype") == "logo"
        ]
        assert len(logos) == 1
        imported = logos[0]
        assert imported["brandingScope"] == scope
        assert imported["position"] == "bottom-left"
        assert imported["marginVertical"] == 72
        assert imported["marginHorizontal"] == 48
        assert imported["sizePercent"] == 65
        assert imported["mediaNaturalWidth"] == 4
        assert imported["mediaNaturalHeight"] == 2
        assert imported["media"]
        assert float(imported["width"]) > 0
        assert float(imported["height"]) > 0
    finally:
        cleanup = delete_presentation(
            api_client,
            auth_token,
            presentation_id,
            owner=f"t28340-branding-{image_format}-{scope}",
        )
        assert cleanup.status in {"success", "already_absent"}
        assert presentation_is_absent(api_client, auth_token, presentation_id)


@allure.feature("PPTX Converter and Editor")
@allure.label("source_task", "28340")
@allure.story("native group keeps child order and selection states")
def test_pptx_group_roundtrip_preserves_children_order_hidden_and_locked(
    authed_page: Page,
    api_client,
    auth_token: str,
    ui_base_url: str,
    tmp_path: Path,
) -> None:
    assert_editor_runtime_identity(authed_page, ui_base_url)
    exported = tmp_path / "t28340-group-roundtrip.pptx"
    presentation_id = create_disposable_presentation(api_client, auth_token)
    try:
        set_presentation_json(
            api_client,
            auth_token,
            presentation_id,
            _group_roundtrip_presentation(),
        )
        open_owned_editor(authed_page, ui_base_url, presentation_id)
        _export_pptx(authed_page, exported)

        with ZipFile(exported) as package:
            root = ElementTree.fromstring(package.read("ppt/slides/slide1.xml"))
        groups = root.findall(f".//{{{PML_NS}}}grpSp")
        assert len(groups) == 1
        non_visual = groups[0].find(
            f"./{{{PML_NS}}}nvGrpSpPr/{{{PML_NS}}}cNvPr"
        )
        assert non_visual is not None and non_visual.get("hidden") == "1"
        locks = groups[0].find(
            f"./{{{PML_NS}}}nvGrpSpPr/{{{PML_NS}}}cNvGrpSpPr/"
            f"{{{DML_NS}}}grpSpLocks"
        )
        assert locks is not None

        converted = _convert_pptx(api_client, auth_token, exported)
        imported_groups = [
            item
            for item in converted["slides"][0]["items"]
            if item.get("type") == "msoGroup"
        ]
        assert len(imported_groups) == 1
        imported = imported_groups[0]
        assert imported["isHidden"] is True
        assert imported["isLock"] is True
        children = imported["shape_container"]
        assert [child["zIndex"] for child in children] == sorted(
            child["zIndex"] for child in children
        )
        flattened = list(_walk_items(children))
        serialized_children = json.dumps(flattened, ensure_ascii=False)
        assert "T28340-GROUP-BACK" in serialized_children
        assert "T28340-GROUP-FRONT" in serialized_children
        assert all(child.get("parentId") == imported["id"] for child in children)
    finally:
        cleanup = delete_presentation(
            api_client,
            auth_token,
            presentation_id,
            owner="t28340-group-roundtrip",
        )
        assert cleanup.status in {"success", "already_absent"}
        assert presentation_is_absent(api_client, auth_token, presentation_id)


@allure.feature("PPTX Converter and Editor")
@allure.label("source_task", "28340")
@allure.story("block and inline hyperlinks keep text layout on round-trip")
@pytest.mark.parametrize("link_kind", ["full-block", "inline"])
def test_pptx_linked_text_roundtrip_preserves_links_alignment_and_margins(
    authed_page: Page,
    api_client,
    auth_token: str,
    ui_base_url: str,
    tmp_path: Path,
    link_kind: str,
) -> None:
    assert_editor_runtime_identity(authed_page, ui_base_url)
    runtime_errors: list[str] = []
    authed_page.on("pageerror", lambda error: runtime_errors.append(str(error)))
    authed_page.on(
        "console",
        lambda message: runtime_errors.append(message.text)
        if message.type == "error"
        else None,
    )
    exported = tmp_path / f"t28340-{link_kind}-linked-text-roundtrip.pptx"
    presentation_id = create_disposable_presentation(api_client, auth_token)
    try:
        set_presentation_json(
            api_client,
            auth_token,
            presentation_id,
            _linked_text_roundtrip_presentation(link_kind),
        )
        open_owned_editor(authed_page, ui_base_url, presentation_id)
        expected_id = (
            FULL_BLOCK_LINK_ID if link_kind == "full-block" else INLINE_LINK_ID
        )
        item = authed_page.locator(
            f'#editorLayer #item_parent[data-id="{expected_id}"]'
        )
        expect(item).to_have_count(1)
        expect(item).to_be_visible(timeout=20_000)

        try:
            _export_pptx(authed_page, exported, timeout=20_000)
        except Exception as error:
            pytest.fail(
                f"PPTX export failed: {error}; browser errors={runtime_errors}"
            )
        with ZipFile(exported) as package:
            relationships = b"\n".join(
                package.read(name)
                for name in package.namelist()
                if name.startswith("ppt/slides/_rels/")
            )
        expected_url = FULL_BLOCK_URL if link_kind == "full-block" else INLINE_URL
        assert expected_url.encode() in relationships

        converted = _convert_pptx(api_client, auth_token, exported)
        imported_items = converted["slides"][0]["items"]
        marker = (
            "T28340-FULL-BLOCK-LINK"
            if link_kind == "full-block"
            else "T28340-INLINE-LINK"
        )
        imported = next(
            item
            for item in imported_items
            if marker in json.dumps(item, ensure_ascii=False)
        )
        if link_kind == "full-block":
            assert imported["linkData"]["link"] == FULL_BLOCK_URL
            expected_alignment = "middle"
            expected_margins = {
                "marginLeft": 0.31,
                "marginRight": 0.47,
                "marginTop": 0.19,
                "marginBottom": 0.53,
            }
        else:
            assert INLINE_URL in json.dumps(imported["value"], ensure_ascii=False)
            expected_alignment = "bottom"
            expected_margins = {
                "marginLeft": 0.13,
                "marginRight": 0.17,
                "marginTop": 0.23,
                "marginBottom": 0.29,
            }
        assert imported["verticalAlign"] == expected_alignment
        for side, expected in expected_margins.items():
            assert imported["marginData"][side] == pytest.approx(expected, abs=0.02)
    finally:
        cleanup = delete_presentation(
            api_client,
            auth_token,
            presentation_id,
            owner=f"t28340-{link_kind}-linked-text-roundtrip",
        )
        assert cleanup.status in {"success", "already_absent"}
        assert presentation_is_absent(api_client, auth_token, presentation_id)


@allure.feature("PPTX Converter and Editor")
@allure.label("source_task", "28340")
@allure.story("automatic numeration stays native on two-slide round-trip")
def test_pptx_numeration_roundtrip_preserves_native_fields_on_every_slide(
    authed_page: Page,
    api_client,
    auth_token: str,
    ui_base_url: str,
    tmp_path: Path,
) -> None:
    assert_editor_runtime_identity(authed_page, ui_base_url)
    exported = tmp_path / "t28340-native-numeration-roundtrip.pptx"
    presentation_id = create_disposable_presentation(api_client, auth_token)
    try:
        set_presentation_json(
            api_client,
            auth_token,
            presentation_id,
            _numeration_roundtrip_presentation(),
        )
        open_owned_editor(authed_page, ui_base_url, presentation_id)
        numeration = authed_page.locator(
            '#editorLayer #board[data-cur-board="current"] '
            "[data-branding-numeration]"
        )
        expect(numeration).to_have_count(1)
        expect(numeration).to_contain_text("1", timeout=20_000)

        _export_pptx(authed_page, exported)
        with ZipFile(exported) as package:
            for order in (1, 2):
                root = ElementTree.fromstring(
                    package.read(f"ppt/slides/slide{order}.xml")
                )
                fields = root.findall(f'.//{{{DML_NS}}}fld[@type="slidenum"]')
                assert len(fields) == 1
                text_node = fields[0].find(f"./{{{DML_NS}}}t")
                assert text_node is not None and text_node.text == str(order)
                run_properties = fields[0].find(f"./{{{DML_NS}}}rPr")
                observed_bold = (
                    run_properties is not None
                    and run_properties.get("b", "0").lower() in {"1", "true"}
                )
                assert observed_bold is True, (
                    "Нумерация с глобальным weight=700 должна экспортироваться "
                    f"полужирной: slide={order}"
                )

        converted = _convert_pptx(api_client, auth_token, exported)
        assert len(converted["slides"]) == 2
        assert converted["branding"]["numeration"]["isEnable"] is True
        for slide in converted["slides"]:
            items = [
                item
                for item in slide["items"]
                if item.get("type") == "branding"
                and item.get("brandingSubtype") == "numeration"
            ]
            assert len(items) == 1
    finally:
        cleanup = delete_presentation(
            api_client,
            auth_token,
            presentation_id,
            owner="t28340-native-numeration-roundtrip",
        )
        assert cleanup.status in {"success", "already_absent"}
        assert presentation_is_absent(api_client, auth_token, presentation_id)


@allure.feature("PPTX Converter and Editor")
@allure.label("source_task", "28340")
@allure.story("imported fill opacity and Editor layer opacity multiply on export")
def test_pptx_roundtrip_multiplies_fill_and_layer_opacity(
    authed_page: Page,
    api_client,
    auth_token: str,
    ui_base_url: str,
    tmp_path: Path,
) -> None:
    assert_editor_runtime_identity(authed_page, ui_base_url)
    exported = tmp_path / "t28340-opacity-exported.pptx"
    presentation_id = create_disposable_presentation(api_client, auth_token)
    try:
        set_presentation_json(
            api_client,
            auth_token,
            presentation_id,
            _opacity_export_presentation(),
        )
        open_owned_editor(authed_page, ui_base_url, presentation_id)
        imported = _wait_shape_model(api_client, auth_token, presentation_id)
        assert float(imported["backgroundColorOpacity"]) == pytest.approx(0.5)

        shape = authed_page.locator(
            f'#editorLayer #item_parent[data-id="{imported["id"]}"]'
        )
        expect(shape).to_have_count(1)
        expect(shape).to_be_visible(timeout=20_000)
        shape.click(trial=True)
        shape.click()
        settings_button = authed_page.locator('[class*="right_button"]')
        expect(settings_button).to_have_count(1)
        settings_button.click(trial=True)
        settings_button.click()

        layer_section = authed_page.locator('[title="Прозрачность"]')
        expect(layer_section).to_have_count(1)
        layer_input = layer_section.locator('input[type="number"]')
        expect(layer_input).to_have_count(1)
        layer_input.fill("40")
        layer_input.press("Enter")
        _wait_shape_model(
            api_client,
            auth_token,
            presentation_id,
            expected_opacity=0.6,
        )

        _export_pptx(authed_page, exported)

        assert _exported_fill_alpha(exported) == pytest.approx(30000, abs=100)
        gradient_alphas = _exported_gradient_alphas(exported)
        assert gradient_alphas["112233"] == pytest.approx(45000, abs=100)
        assert gradient_alphas["445566"] == pytest.approx(30000, abs=100)
    finally:
        cleanup = delete_presentation(
            api_client,
            auth_token,
            presentation_id,
            owner="t28340-pptx-roundtrip",
        )
        assert cleanup.status in {"success", "already_absent"}
        assert presentation_is_absent(api_client, auth_token, presentation_id)


@allure.feature("PPTX Converter and Editor")
@allure.label("source_task", "28340")
@allure.story(
    "only font weights heavier than semiBold export as bold"
)
def test_pptx_export_applies_font_weight_boundary_to_text_shape_and_table(
    authed_page: Page,
    api_client,
    auth_token: str,
    ui_base_url: str,
    tmp_path: Path,
) -> None:
    assert_editor_runtime_identity(authed_page, ui_base_url)
    table_source = tmp_path / "t28340-font-weight-table-source.pptx"
    exported = tmp_path / "t28340-font-weight-boundary.pptx"
    _build_table_and_layers_pptx(table_source)
    converted = _convert_pptx(api_client, auth_token, table_source)
    table_items = [
        item
        for item in converted["slides"][0]["items"]
        if item.get("chartType") == "table"
    ]
    assert len(table_items) == 1

    presentation_id = create_disposable_presentation(api_client, auth_token)
    try:
        set_presentation_json(
            api_client,
            auth_token,
            presentation_id,
            _font_weight_export_presentation(table_items[0]),
        )
        open_owned_editor(authed_page, ui_base_url, presentation_id)
        for item_id in (
            FONT_WEIGHT_BASE_ID,
            FONT_WEIGHT_BASE_ID + 10,
            FONT_WEIGHT_BASE_ID + 20,
        ):
            item = authed_page.locator(
                f'#editorLayer #item_parent[data-id="{item_id}"]'
            )
            expect(item).to_have_count(1)
            expect(item).to_be_visible(timeout=20_000)

        _export_pptx(authed_page, exported)
        _assert_exported_font_weight_boundary(exported)
    finally:
        cleanup = delete_presentation(
            api_client,
            auth_token,
            presentation_id,
            owner="t28340-font-weight-boundary",
        )
        assert cleanup.status in {"success", "already_absent"}
        assert presentation_is_absent(api_client, auth_token, presentation_id)


@allure.feature("PPTX Converter and Editor")
@allure.label("source_task", "28340")
@allure.story("closed SVG path keeps closure and direction on export")
def test_pptx_export_preserves_closed_curve_path_direction(
    authed_page: Page,
    api_client,
    auth_token: str,
    ui_base_url: str,
    tmp_path: Path,
) -> None:
    assert_editor_runtime_identity(authed_page, ui_base_url)
    exported = tmp_path / "t28340-closed-curve.pptx"
    presentation_id = create_disposable_presentation(api_client, auth_token)
    try:
        set_presentation_json(
            api_client,
            auth_token,
            presentation_id,
            _closed_curve_export_presentation(),
        )
        open_owned_editor(authed_page, ui_base_url, presentation_id)
        curve = authed_page.locator(
            f'#editorLayer #item_parent[data-id="{CLOSED_CURVE_ID}"]'
        )
        expect(curve).to_have_count(1)
        expect(curve).to_be_visible(timeout=20_000)

        _export_pptx(authed_page, exported)
        _assert_exported_closed_curve(exported)

        converted = _convert_pptx(api_client, auth_token, exported)
        matching_items = [
            item
            for slide in converted["slides"]
            for item in _walk_items(slide["items"])
            if "T28340-CLOSED-CURVE" in str(item.get("value", ""))
        ]
        assert len(matching_items) == 1
        path_data = matching_items[0]["svgShapeData"]["pathData"]
        assert path_data.strip().upper().endswith("Z")
    finally:
        cleanup = delete_presentation(
            api_client,
            auth_token,
            presentation_id,
            owner="t28340-closed-curve",
        )
        assert cleanup.status in {"success", "already_absent"}
        assert presentation_is_absent(api_client, auth_token, presentation_id)


@allure.feature("PPTX Converter and Editor")
@allure.label("source_task", "28340")
@allure.story("native table merge, underline and borders survive round-trip")
def test_pptx_table_roundtrip_preserves_native_structure_and_formatting(
    authed_page: Page,
    api_client,
    auth_token: str,
    ui_base_url: str,
    tmp_path: Path,
) -> None:
    assert_editor_runtime_identity(authed_page, ui_base_url)
    source = tmp_path / "t28340-table-source.pptx"
    exported = tmp_path / "t28340-table-exported.pptx"
    _build_table_and_layers_pptx(source)
    converted = _convert_pptx(api_client, auth_token, source)
    table_items = [
        item
        for item in converted["slides"][0]["items"]
        if item.get("chartType") == "table"
    ]
    assert len(table_items) == 1

    presentation_id = create_disposable_presentation(api_client, auth_token)
    try:
        set_presentation_json(api_client, auth_token, presentation_id, converted)
        open_owned_editor(authed_page, ui_base_url, presentation_id)
        table = authed_page.locator(
            f'#editorLayer #item_parent[data-id="{table_items[0]["id"]}"]'
        )
        expect(table).to_have_count(1)
        expect(table).to_be_visible(timeout=20_000)

        _export_pptx(authed_page, exported)
        _assert_native_table_roundtrip(exported)
    finally:
        cleanup = delete_presentation(
            api_client,
            auth_token,
            presentation_id,
            owner="t28340-table-roundtrip",
        )
        assert cleanup.status in {"success", "already_absent"}
        assert presentation_is_absent(api_client, auth_token, presentation_id)


@allure.feature("PPTX Converter and Editor")
@allure.label("source_task", "28340")
@allure.story("Editor diamond exports as native rectangular gradient")
def test_pptx_export_preserves_diamond_gradient_native_colors(
    authed_page: Page,
    api_client,
    auth_token: str,
    ui_base_url: str,
    tmp_path: Path,
) -> None:
    assert_editor_runtime_identity(authed_page, ui_base_url)
    exported = tmp_path / "t28340-diamond-gradient.pptx"
    presentation_id = create_disposable_presentation(api_client, auth_token)
    try:
        set_presentation_json(
            api_client,
            auth_token,
            presentation_id,
            _diamond_gradient_presentation(),
        )
        open_owned_editor(authed_page, ui_base_url, presentation_id)
        expect(
            authed_page.locator(
                f'#editorLayer #item_parent[data-id="{GRADIENT_ID}"]'
            )
        ).to_be_visible(timeout=20_000)
        _export_pptx(authed_page, exported)

        fills = _exported_native_gradient_fills(exported)
        assert fills == [
            {
                "path": "rect",
                "stops": [
                    {
                        "position": 0,
                        "rgb": DIAMOND_START_COLOR,
                        "alpha": pytest.approx(DIAMOND_START_ALPHA * 100000, abs=1),
                    },
                    {
                        "position": 100000,
                        "rgb": DIAMOND_END_COLOR,
                        "alpha": pytest.approx(DIAMOND_END_ALPHA * 100000, abs=1),
                    },
                ],
            }
        ]
    finally:
        cleanup = delete_presentation(
            api_client,
            auth_token,
            presentation_id,
            owner="t28340-diamond-gradient-colors",
        )
        assert cleanup.status in {"success", "already_absent"}
        assert presentation_is_absent(api_client, auth_token, presentation_id)


@allure.feature("PPTX Converter and Editor")
@allure.label("source_task", "28340")
@allure.story("four two-color Slider gradient types survive round-trip")
def test_pptx_two_color_gradient_types_survive_roundtrip(
    authed_page: Page,
    api_client,
    auth_token: str,
    ui_base_url: str,
    tmp_path: Path,
) -> None:
    assert_editor_runtime_identity(authed_page, ui_base_url)
    exported = tmp_path / "t28340-gradient-matrix.pptx"
    presentation_id = create_disposable_presentation(api_client, auth_token)
    try:
        set_presentation_json(
            api_client,
            auth_token,
            presentation_id,
            _gradient_matrix_presentation(),
        )
        open_owned_editor(authed_page, ui_base_url, presentation_id)
        expect(
            authed_page.locator('#editorLayer #item_parent[data-id^="283400"]')
        ).to_have_count(4, timeout=20_000)
        _export_pptx(authed_page, exported)
        _assert_exported_gradient_color_payloads(exported)

        converted = _convert_pptx(api_client, auth_token, exported)
        gradient_items = [
            item
            for item in converted["slides"][0]["items"]
            if item.get("type") == "shape"
            and item.get("gradient", {}).get("newGradientConfig")
        ]
        by_type = {
            item["gradient"]["newGradientConfig"]["type"]: item
            for item in gradient_items
        }
        assert set(by_type) == {
            "gradient-linear",
            "gradient-radial",
            "gradient-angular",
            "gradient-diamond",
        }
        for item in by_type.values():
            config = item["gradient"]["newGradientConfig"]
            stops = config["gradientStops"]
            assert [stop["position"] for stop in stops] == [0, 1]
            assert {key: stops[0]["color"][key] for key in ("r", "g", "b")} == {
                "r": 1,
                "g": 0,
                "b": 0,
            }
            assert {key: stops[1]["color"][key] for key in ("r", "g", "b")} == {
                "r": 0,
                "g": 0,
                "b": 1,
            }
            assert stops[0]["color"]["a"] == pytest.approx(0.8, abs=0.01)
            assert stops[1]["color"]["a"] == pytest.approx(0.4, abs=0.01)
    finally:
        cleanup = delete_presentation(
            api_client,
            auth_token,
            presentation_id,
            owner="t28340-gradient-roundtrip",
        )
        assert cleanup.status in {"success", "already_absent"}
        assert presentation_is_absent(api_client, auth_token, presentation_id)
