"""Целостность локальных эталонов не подменяет визуальную проверку Slider."""

import hashlib
import io
import json
from pathlib import Path

import allure
from PIL import Image


FIGMA_BASELINE_DIR = Path(__file__).resolve().parents[1] / "tests/ui/figma_baselines/task_24182_format_painter"


@allure.feature("Framework visual baselines")
@allure.story("FIGMA-24182-SOURCE-01: exact Figma frame exports are immutable")
def test_figma_format_painter_source_manifest() -> None:
    manifest = json.loads((FIGMA_BASELINE_DIR / "manifest.json").read_text())
    assert manifest["file_key"] == "example-figma-file-key"
    assert manifest["parent_node_id"] == "11039:245257"
    assert manifest["frame_count"] == 14
    assert len(manifest["frames"]) == 14
    assert {frame["group"] for frame in manifest["frames"]} == {"shape", "text"}
    assert sum(frame["group"] == "shape" for frame in manifest["frames"]) == 6
    assert sum(frame["group"] == "text" for frame in manifest["frames"]) == 8
    for frame in manifest["frames"]:
        source = FIGMA_BASELINE_DIR / frame["file"]
        assert source.is_file(), f"Figma export missing: {source}"
        content = source.read_bytes()
        assert hashlib.sha256(content).hexdigest() == frame["sha256"], frame
        with Image.open(io.BytesIO(content)) as image:
            assert [image.width, image.height] == frame["dimensions"], frame
