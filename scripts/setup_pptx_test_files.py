"""Генерирует PPTX-файлы для тестов в data/pptx_test_files/.

Заменяет хранение 127MB бинарников в git. Все файлы создаются
на лету перед запуском тестов — локально и в CI.
"""
import os
import shutil
from pathlib import Path

PPTX_DIR = Path(__file__).parent.parent / "data" / "pptx_test_files"


def _ensure_dir():
    PPTX_DIR.mkdir(parents=True, exist_ok=True)


def _make_valid_pptx(path: Path, slides: int = 1, title: str = "Test"):
    """Создаёт валидный PPTX-файл через python-pptx."""
    from pptx import Presentation
    from pptx.util import Inches

    prs = Presentation()
    for i in range(slides):
        slide = prs.slides.add_slide(prs.slide_layouts[5])
        if slide.shapes.title:
            slide.shapes.title.text = f"{title} {i + 1}" if slides > 1 else title
    prs.save(str(path))


def setup():
    _ensure_dir()

    # 1. small.pptx — 1 слайд, ~450KB
    small = PPTX_DIR / "small.pptx"
    if not small.exists():
        _make_valid_pptx(small, title="Small test")
        print(f"  created: {small.name} ({small.stat().st_size / 1024:.0f}KB)")

    # 2. medium.pptx — 20 слайдов, ~9MB
    medium = PPTX_DIR / "medium.pptx"
    if not medium.exists():
        _make_valid_pptx(medium, slides=20, title="Medium test")
        print(f"  created: {medium.name} ({medium.stat().st_size / 1024:.0f}KB)")

    # 3. dummy.pptx — 3 слайда, ~1.3MB
    dummy = PPTX_DIR / "dummy.pptx"
    if not dummy.exists():
        _make_valid_pptx(dummy, slides=3, title="Dummy")
        print(f"  created: {dummy.name} ({dummy.stat().st_size / 1024:.0f}KB)")

    # 4. large.pptx — 100 слайдов, ~49MB
    large = PPTX_DIR / "large.pptx"
    if not large.exists():
        _make_valid_pptx(large, slides=100, title="Large test")
        print(f"  created: {large.name} ({large.stat().st_size / 1024:.0f}KB)")

    # 5. oversized.pptx — 200 слайдов (должен превышать лимит API)
    oversized = PPTX_DIR / "oversized.pptx"
    if not oversized.exists():
        _make_valid_pptx(oversized, slides=200, title="Oversized")
        print(f"  created: {oversized.name} ({oversized.stat().st_size / 1024:.0f}KB)")

    # 6. corrupted_tiny.pptx — невалидный ZIP
    corrupted = PPTX_DIR / "corrupted_tiny.pptx"
    if not corrupted.exists():
        corrupted.write_bytes(b"This is not a valid ZIP/PPTX file")
        print(f"  created: {corrupted.name} ({corrupted.stat().st_size}B)")

    # 7. empty.pptx — 0 байт
    empty = PPTX_DIR / "empty.pptx"
    if not empty.exists():
        empty.write_bytes(b"")
        print(f"  created: {empty.name} ({empty.stat().st_size}B)")

    # 8. fake.pptx — несколько байт, не PPTX
    fake = PPTX_DIR / "fake.pptx"
    if not fake.exists():
        fake.write_bytes(b"<?xml version='1.0'?><fake>not pptx</fake>")
        print(f"  created: {fake.name} ({fake.stat().st_size}B)")

    print("\nAll PPTX test files ready.")


def clean():
    """Удаляет сгенерированные файлы."""
    if PPTX_DIR.exists():
        shutil.rmtree(PPTX_DIR)
        print(f"Removed {PPTX_DIR}")


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "clean":
        clean()
    else:
        setup()
