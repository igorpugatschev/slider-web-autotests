"""28978: градиенты и обводка фигур в настройках стиля — отмена, сохранение, направление.

Проверяется пользовательский путь: шапка редактора → «Настройки стиля» → секции
«Цвет фигуры» и «Цвет границы фигуры». Каждый шаг — клик или ввод с клавиатуры.
"""
from __future__ import annotations

import math

import pytest
from playwright.sync_api import expect

from tests.ui.test_editor_global_style_settings_order import _open_style_settings
from tests.ui.test_editor_selective_style_settings import _back, _confirm, _header_save

FILL = '[title="Цвет фигуры"]'
BORDER = '[title="Цвет границы фигуры"]'


def _section(page, title: str):
    return page.locator(title)


def _ensure_gradient(page, title: str):
    section = _section(page, title)
    gradient = section.locator('.toggle-option').filter(has_text='Градиент')
    if 'selected' not in (gradient.get_attribute('class') or ''):
        gradient.click()
        expect(section.locator('input')).to_have_count(4 if title == BORDER else 3)


def _values(page, title: str) -> list[str]:
    section = _section(page, title)
    return [section.locator('input').nth(index).input_value()
            for index in range(section.locator('input').count())]


def _fill_number(page, title: str, index: int, value: str):
    field = _section(page, title).locator('input').nth(index)
    field.click(click_count=3)
    page.keyboard.type(value)
    page.keyboard.press('Tab')


def _preview(page) -> dict[str, str]:
    """Атрибуты превью: вектор заливки и transform обводки."""
    return page.evaluate(
        """() => {
            const fill = document.querySelector('#shapePreviewFillGradient');
            const border = document.querySelector('#shapePreviewBorderGradient');
            const rect = document.querySelectorAll('svg rect')[1];
            return {
                fillX1: fill?.getAttribute('x1'), fillY1: fill?.getAttribute('y1'),
                fillX2: fill?.getAttribute('x2'), fillY2: fill?.getAttribute('y2'),
                borderTransform: border?.getAttribute('gradientTransform'),
                rectFill: rect?.getAttribute('fill'), rectStroke: rect?.getAttribute('stroke'),
            };
        }"""
    )


def _angle_of_transform(transform: str | None) -> float:
    if not transform:
        return 0.0
    start = transform.find('rotate(')
    return float(transform[start + 7:].split(')')[0].split(',')[0].strip())


@pytest.mark.ui
def test_shape_gradient_and_stroke_settings_lifecycle(style_case, ui_base_url, probe):
    """AC1/AC3/AC4/AC6: направление, отмена, градиент с первого клика, сохранение."""
    page, pid, directory = style_case['page'], style_case['pid'], style_case['directory']
    _open_style_settings(page, ui_base_url, pid)
    _ensure_gradient(page, FILL)
    _ensure_gradient(page, BORDER)
    _fill_number(page, FILL, 2, '90')
    _fill_number(page, BORDER, 3, '90')
    page.wait_for_timeout(600)

    # AC1: одинаковый угол даёт согласованное направление заливки и обводки.
    preview = _preview(page)
    fill_vector = (float(preview['fillX2'].rstrip('%')) - float(preview['fillX1'].rstrip('%')),
                   float(preview['fillY2'].rstrip('%')) - float(preview['fillY1'].rstrip('%')))
    assert math.isclose(fill_vector[0], 0, abs_tol=0.5), f'заливка не вертикальна: {preview}'
    assert math.isclose(_angle_of_transform(preview['borderTransform']), 0, abs_tol=1), preview
    probe('AC1', preview)

    # AC3: изменённые угол обводки и толщина откатываются кнопкой «Отмена».
    _fill_number(page, BORDER, 3, '60')
    _fill_number(page, BORDER, 0, '4')
    page.wait_for_timeout(400)
    page.locator('.setting-page').get_by_role('button', name='Отмена', exact=True).click()
    page.wait_for_timeout(800)
    restored = _values(page, BORDER)
    assert restored[3] == '90' and restored[0] == '0', f'отмена не вернула значения: {restored}'
    probe('AC3', {'restored': restored})

    # AC4: после отмены градиент включается одним кликом.
    border = _section(page, BORDER)
    border.locator('.toggle-option').filter(has_text='Цвет').click()
    page.wait_for_timeout(400)
    border.locator('.toggle-option').filter(has_text='Градиент').click()
    page.wait_for_timeout(600)
    assert 'url(#shapePreviewBorderGradient)' in (_preview(page)['rectStroke'] or ''), 'градиент не применился с первого клика'
    probe('AC4', _preview(page))

    # AC6: сохранение через подтверждение и повторное открытие настроек.
    _fill_number(page, BORDER, 3, '75')
    _fill_number(page, BORDER, 0, '6')
    page.wait_for_timeout(400)
    saved = _values(page, BORDER)
    _confirm(page, 'changed', directory)
    _back(page, pid)
    page.reload(wait_until='domcontentloaded')
    _open_style_settings(page, ui_base_url, pid)
    reopened = _values(page, BORDER)
    assert reopened == saved, f'после переоткрытия {reopened} вместо {saved}'
    probe('AC6', {'saved': saved, 'reopened': reopened})
