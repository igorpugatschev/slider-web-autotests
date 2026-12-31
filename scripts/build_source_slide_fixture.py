#!/usr/bin/env python3
"""Сборка PPTX-фикстуры для проверки области видимости исходных слайдов.

Фикстура содержит четыре слайда, у каждого собственный маркер в заголовке и
в теле. Третий слайд дополнительно содержит таблицу: её ячейка должна попасть
в запрос генерации вместе с текстом выбранного слайда, а маркеры остальных
слайдов — не должны.

Запуск: .venv/bin/python scripts/build_source_slide_fixture.py
"""

from __future__ import annotations

from pathlib import Path

from pptx import Presentation
from pptx.util import Inches, Pt

SLIDES = (
    (1, "Источник один", "МАРКЕР-СЛАЙДА-ОДИН уникальный текст для проверки области видимости"),
    (2, "Источник два", "МАРКЕР-СЛАЙДА-ДВА уникальный текст для проверки области видимости"),
    (3, "Источник три", "МАРКЕР-СЛАЙДА-ТРИ уникальный текст для проверки области видимости"),
    (4, "Источник четыре", "МАРКЕР-СЛАЙДА-ЧЕТЫРЕ уникальный текст для проверки области видимости"),
)
TARGET_SLIDE_NUMBER = 3
TARGET_TABLE_CELL = "ТАБЛИЦА-СЛАЙДА-ТРИ"
OUTPUT = Path(__file__).resolve().parents[1] / "data" / "pptx" / "source_slide_scope_fixture.pptx"


def build(output: Path = OUTPUT) -> Path:
    presentation = Presentation()
    title_layout = presentation.slide_layouts[1]

    for _number, title, body in SLIDES:
        slide = presentation.slides.add_slide(title_layout)
        slide.shapes.title.text = title
        text_frame = slide.placeholders[1].text_frame
        text_frame.text = body
        for paragraph in text_frame.paragraphs:
            for run in paragraph.runs:
                run.font.size = Pt(20)

    target = presentation.slides[TARGET_SLIDE_NUMBER - 1]
    table_shape = target.shapes.add_table(
        2, 2, Inches(1), Inches(4), Inches(6), Inches(1.5)
    )
    table = table_shape.table
    table.cell(0, 0).text = "Показатель"
    table.cell(0, 1).text = "Значение"
    table.cell(1, 0).text = "Источник"
    table.cell(1, 1).text = TARGET_TABLE_CELL

    output.parent.mkdir(parents=True, exist_ok=True)
    presentation.save(str(output))
    return output


if __name__ == "__main__":
    path = build()
    print(path)
