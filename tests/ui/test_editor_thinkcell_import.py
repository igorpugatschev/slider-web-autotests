"""Редактирование импортированного waterfall пользовательским вводом."""
import json
import math
import re
import time
from pathlib import Path
from hashlib import sha256
import xml.etree.ElementTree as ET
from zipfile import ZipFile
from urllib.parse import parse_qs, urlsplit

import pytest
from playwright.sync_api import expect
from tests.ui.conftest import build_role_auth_storage_state
from utils.auth import login_access_token
from utils.test_layer_contracts import ExpectedStageDefect

from tests.test_thinkcell_import import (
    thinkcell_source, thinkcell_core_source, thinkcell_extended_source, native_chart_control_source, RelativeScalarLost,
)
from tests.ui.editor_content_helpers import (
    get_presentation_json, delete_presentation,
)
from tests.ui.editor_regression_helpers import open_owned_editor, presentation_is_absent
from tests.ui.helpers.chart_snapshot import chart_controller_snapshot


class ValueBreakThicknessLost(ExpectedStageDefect):
    """Исходная толщина 9 заменена адаптивной толщиной около 4.56."""


class CategoryOrderReversedTwice(ExpectedStageDefect):
    """Обратная последовательность категорий снова стала прямой."""


class VerticalCategoryRotationLost(ExpectedStageDefect):
    """Исходная категория vert270 отрисована горизонтально."""


class ZeroWaterfallScaleInvalid(ExpectedStageDefect):
    """Нулевая дельта приводит к нечисловой геометрии соединителей."""


class ExternalLegendNameStale(ExpectedStageDefect):
    """Диаграмма сохранила новое имя ряда, внешняя легенда оставила исходное."""


class HoverValueMissing(ExpectedStageDefect):
    """Сегмент распознан при наведении, но значение не показано."""


class LegendColorLostOnBlur(ExpectedStageDefect):
    """Быстрое снятие фокуса теряет выбранный цвет легенды."""


class WaterfallConnectorDuplicated(ExpectedStageDefect):
    """Пользовательский соединитель waterfall отрисован дважды."""


@pytest.fixture
def auth_token(api_client, primary_ui_role):
    """Свежий API-сеанс для каждого долгого сценария импорта и его cleanup."""
    return login_access_token(
        api_client,
        email_variable=primary_ui_role.email_variable,
        password_variable=primary_ui_role.password_variable,
        role_label=primary_ui_role.role_label,
        on_missing="skip",
    )


@pytest.fixture
def auth_storage_state(browser, browser_name, tmp_path_factory, primary_ui_role):
    """Не переносить срок жизни авторизации предыдущего теста в новый context."""
    path = Path(build_role_auth_storage_state(
        browser, browser_name, tmp_path_factory,
        role_spec=primary_ui_role, directory_name='thinkcell_fresh_auth',
    ))
    try:
        yield str(path)
    finally:
        path.unlink(missing_ok=True)


@pytest.mark.parametrize('replacement', [9, 0, -3, 0.01], ids=['positive', 'zero', 'negative', 'fraction'])
def test_imported_waterfall_edit_survives_reload(
    authed_page, api_client, auth_token, ui_base_url, thinkcell_source, replacement,
):
    pid = None
    try:
        with authed_page.expect_response(
            lambda response: '/api/v1/dashboard/presentation' in response.url
            and response.request.method == 'GET',
        ):
            authed_page.goto(ui_base_url + '/dashboard/presentations', wait_until='domcontentloaded')
        authed_page.get_by_role('button').filter(has_text='Импорт презентации').last.click()
        dialog = authed_page.get_by_role('dialog')
        expect(dialog).to_be_visible()
        dialog.locator('input[type="file"]').set_input_files(thinkcell_source)
        authed_page.wait_for_url(re.compile(r'presentation_id=[1-9]\d*'), timeout=60000)
        pid = int(parse_qs(urlsplit(authed_page.url).query)['presentation_id'][0])
        payload = get_presentation_json(api_client, auth_token, pid)
        charts = [item for item in payload['slides'][0]['items'] if item.get('type') == 'chart']
        assert sorted(item['chartType'] for item in charts) == ['bar', 'waterfall']
        target = next(item for item in charts if item['chartType'] == 'waterfall')
        for chart in charts:
            expect(authed_page.locator(f'#editorLayer #item_parent[data-id="{chart["id"]}"]')).to_be_visible(timeout=30000)
        authed_page.reload(wait_until='domcontentloaded')
        saved = get_presentation_json(api_client, auth_token, pid)
        actual = {item['id']: item for item in saved['slides'][0]['items']}
        for chart in charts:
            assert json.loads(actual[chart['id']]['chartData']) == json.loads(chart['chartData'])
        parent = authed_page.locator(f'#editorLayer #item_parent[data-id="{target["id"]}"]')
        expect(parent).to_be_visible(timeout=30000)
        parent.click()
        authed_page.get_by_text('Данные', exact=True).click()
        row = authed_page.get_by_role('row').filter(has_text='Series 1')
        expect(row).to_have_count(1)
        cell = row.get_by_role('cell').nth(2)
        expect(cell).to_have_text('4')
        canvas = parent.locator('canvas')
        expect(canvas).to_have_count(1)
        before_pixels = canvas.evaluate('(canvas) => canvas.toDataURL()')
        cell.dblclick()
        authed_page.keyboard.press('ControlOrMeta+A')
        authed_page.keyboard.insert_text(str(replacement))
        authed_page.keyboard.press('Enter')
        expect(cell).to_have_text(str(replacement))
        # Таблица передаёт значения графику отложенно. Ждём его отрисовку,
        # а не только уже изменённый текст ячейки; состояние приложения не меняем.
        authed_page.wait_for_function(
            '({id, before}) => { const canvas = document.querySelector(`#editorLayer #item_parent[data-id="${id}"] canvas`); return !!canvas && canvas.toDataURL() !== before; }',
            arg={'id': target['id'], 'before': before_pixels}, timeout=10000,
        )
        # Завершить режим таблицы реальным внешним кликом перед сохранением.
        authed_page.locator('#editorLayer').click(position={'x': 15, 'y': 15})
        expect(authed_page.locator('.jss_textarea')).to_have_count(0)
        back = authed_page.get_by_role('button').first
        back.hover()
        expect(authed_page.get_by_text('Назад', exact=True)).to_be_visible()
        with authed_page.expect_response(
            lambda response: response.url.split('?')[0].endswith('/api/slider_web/export')
            and response.request.method == 'POST', timeout=30000,
        ) as save:
            back.click()
        assert save.value.status == 200, 'Сервер отклонил сохранение'
        deadline = time.monotonic() + 30
        while True:
            saved = get_presentation_json(api_client, auth_token, pid)
            item = next(x for x in saved['slides'][0]['items'] if x['id'] == target['id'])
            value = json.loads(item['chartData'])['datasets'][0]['values'][0]
            if value == replacement or time.monotonic() >= deadline:
                break
            # Интервал опроса с обработкой событий sync Playwright, не критерий успеха.
            authed_page.wait_for_timeout(500)
        assert value == replacement, 'Пользовательское значение не сохранилось'
        # Кнопка «Назад» сохраняет и выходит: повторно открываем тот же документ.
        open_owned_editor(authed_page, ui_base_url, pid)
        expect(parent).to_be_visible(timeout=30000)
        saved = get_presentation_json(api_client, auth_token, pid)
        item = next(x for x in saved['slides'][0]['items'] if x['id'] == target['id'])
        assert json.loads(item['chartData'])['datasets'][0]['values'][0] == replacement
    finally:
        if pid is not None:
            delete_presentation(api_client, auth_token, pid, owner='thinkcell-import-regression')
            assert presentation_is_absent(api_client, auth_token, pid)


def _import_owned_pptx(authed_page, api_client, auth_token, ui_base_url, source):
    """Каждый UI-сценарий получает отдельную презентацию из настоящего PPTX."""
    pid = None
    try:
        with authed_page.expect_response(lambda r: '/api/v1/dashboard/presentation' in r.url and r.request.method == 'GET'):
            authed_page.goto(ui_base_url + '/dashboard/presentations', wait_until='domcontentloaded')
        authed_page.get_by_role('button').filter(has_text='Импорт презентации').last.click()
        dialog = authed_page.get_by_role('dialog')
        expect(dialog).to_be_visible()
        dialog.locator('input[type="file"]').set_input_files(source)
        authed_page.wait_for_url(re.compile(r'presentation_id=[1-9]\d*'), timeout=90000)
        pid = int(parse_qs(urlsplit(authed_page.url).query)['presentation_id'][0])
        yield pid, get_presentation_json(api_client, auth_token, pid)
    finally:
        if pid is not None:
            delete_presentation(api_client, auth_token, pid, owner='thinkcell-core-ui')
            assert presentation_is_absent(api_client, auth_token, pid)


@pytest.fixture
def imported_core(authed_page, api_client, auth_token, ui_base_url, thinkcell_core_source):
    yield from _import_owned_pptx(authed_page, api_client, auth_token, ui_base_url, thinkcell_core_source)


@pytest.fixture
def imported_extended(authed_page, api_client, auth_token, ui_base_url, thinkcell_extended_source):
    yield from _import_owned_pptx(authed_page, api_client, auth_token, ui_base_url, thinkcell_extended_source)


def _save_and_reopen_import(page, api_client, auth_token, ui_base_url, pid):
    page.locator('#editorLayer').click(position={'x': 15, 'y': 15})
    # У кнопки нет accessible name; SVG стрелки подтверждён DOM и подсказкой ниже.
    back = page.get_by_role('button').filter(has=page.locator('svg[viewBox="0 0 7 14"]'))
    expect(back).to_have_count(1)
    with page.expect_response(lambda r: r.url.split('?')[0].endswith('/api/slider_web/export')
                              and r.request.method == 'POST') as saved:
        back.click()
    assert saved.value.status == 200
    page.wait_for_url(lambda url: '/dashboard/edit_pres' not in url, wait_until='domcontentloaded')
    open_owned_editor(page, ui_base_url, pid)
    return get_presentation_json(api_client, auth_token, pid)


@pytest.fixture
def imported_native(authed_page, api_client, auth_token, ui_base_url, native_chart_control_source):
    yield from _import_owned_pptx(authed_page, api_client, auth_token, ui_base_url, native_chart_control_source)


def test_native_chart_geometry_survives_editor_data_mode_and_reload(
    authed_page, api_client, auth_token, ui_base_url, imported_native,
):
    """C43b: обычные диаграммы не меняют размер после открытия данных и сохранения."""
    page = authed_page
    pid, payload = imported_native
    slide, = payload['slides']
    charts = sorted([c for c in slide['items'] if c.get('type') == 'chart'
                     and c.get('chartType') != 'legend'], key=lambda c: c['left'])
    assert len(charts) == 2
    _show_imported_slide(page, slide)
    boxes = []
    for chart in charts:
        parent = page.locator(f'#editorLayer #item_parent[data-id="{chart["id"]}"]')
        expect(parent).to_be_visible()
        boxes.append(parent.bounding_box())
    scale = boxes[1]['width'] / charts[1]['width']
    assert scale > 0
    for chart, box in zip(charts, boxes, strict=True):
        assert box['width'] == pytest.approx(chart['width'] * scale, abs=2)
        assert box['height'] == pytest.approx(chart['height'] * scale, abs=2)
    page.locator(f'#editorLayer #item_parent[data-id="{charts[1]["id"]}"]').click()
    page.get_by_text('Данные', exact=True).click()
    expect(page.locator('.jss_textarea')).to_have_count(1)
    saved = _save_and_reopen_import(page, api_client, auth_token, ui_base_url, pid)
    _show_imported_slide(page, saved['slides'][0])
    actual = {c['id']: c for c in saved['slides'][0]['items']}
    for chart in charts:
        for field in ['left', 'top', 'width', 'height']:
            assert actual[chart['id']][field] == pytest.approx(chart[field], abs=0.01)
        expect(page.locator(f'#editorLayer #item_parent[data-id="{chart["id"]}"]')).to_be_visible()


@pytest.mark.xfail(strict=True, raises=ValueBreakThicknessLost,
                   reason='BUG-27674-VALUE-BREAK-THICKNESS-LOST')
def test_imported_value_break_preserves_source_band_thickness(
    authed_page, imported_core, thinkcell_core_source,
):
    """C37: сравнить одинаковую толщину полосы, а не bbox с базовой линией."""
    ns = {'p': 'http://schemas.openxmlformats.org/presentationml/2006/main',  # nosecrets: стандарт XML, не сервер
          'a': 'http://schemas.openxmlformats.org/drawingml/2006/main'}  # nosecrets: стандарт XML, не сервер
    with ZipFile(thinkcell_core_source) as pptx:
        slide_xml = ET.fromstring(pptx.read('ppt/slides/slide10.xml'))
    source, = [s for s in slide_xml.findall('.//p:sp', ns)
               if s.find('p:nvSpPr/p:cNvPr', ns).get('id') == '290']
    path, = source.findall('p:spPr/a:custGeom/a:pathLst/a:path', ns)
    sections = {}
    for point in path.findall('.//a:pt', ns):
        sections.setdefault(int(point.get('x')), set()).add(int(point.get('y')))
    assert len(sections) > 20 and all(len(ys) == 2 for ys in sections.values())
    thicknesses = {max(ys) - min(ys) for ys in sections.values()}
    assert thicknesses == {57150}, 'Изменилась толщина исходного контура разрыва'
    extent = source.find('p:spPr/a:xfrm/a:ext', ns)
    # Нижняя и верхняя границы при одинаковом x отстоят на 57150 EMU.
    # В import model одна точка PowerPoint соответствует двум canvas units.
    expected = thicknesses.pop() * int(extent.get('cy')) / int(path.get('h')) / 12700 * 2
    _, payload = imported_core
    slide = payload['slides'][9]
    target, = [c for c in slide['items'] if c.get('chartType') == 'mekko']
    _show_imported_slide(authed_page, slide)
    parent = authed_page.locator(f'#editorLayer #item_parent[data-id="{target["id"]}"]')
    parent.dblclick()
    expect(parent.locator('.selected_item')).to_have_count(1)
    actual = parent.locator('canvas').evaluate('''canvas=>{
        let f=canvas.parentElement[Object.keys(canvas.parentElement).find(k=>k.startsWith('__reactFiber$'))];
        for(let n=0;f&&n<15;n++,f=f.return)for(let h=f.memoizedState,i=0;h&&i<25;h=h.next,i++){
            const cc=h.memoizedState?.current?.editor?.chartController;
            if(!cc)continue;
            const chart=cc.currentChart;
            const breaks=chart.$annotations.elements.filter(e=>e.options.type==='scaleBreak');
            if(breaks.length!==1)throw Error('Неоднозначный разрыв оси');
            const e=breaks[0];
            return {width:chart.width,height:chart.height,visible:!e.skip&&e.options.display,
                horizontal:e.options.drawHorizontal,thickness:e.options.height*e.scaleFactor};
        }throw Error('Нет пассивного chart reference');
    }''')
    assert actual['visible'] and actual['horizontal']
    assert actual['width'] == pytest.approx(target['width'], abs=1)
    assert actual['height'] == pytest.approx(target['height'], abs=1)
    if expected == pytest.approx(9) and actual['thickness'] == pytest.approx(4.562339, abs=0.01):
        raise ValueBreakThicknessLost('Исходная полоса 9 отрисована толщиной 4.562339')
    assert actual['thickness'] == pytest.approx(expected, abs=1), {
        'expected_source_band': expected, 'rendered_band': actual['thickness'],
    }


def _rendered_chart_details(parent, axis='x'):
    """Только наблюдение: завершённая отрисовка текста и точек, без SDK setters."""
    deadline = time.monotonic() + 10
    while True:
        result = parent.locator('canvas').evaluate('''(canvas,axis)=>{
            let f=canvas.parentElement[Object.keys(canvas.parentElement).find(k=>k.startsWith('__reactFiber$'))];
            for(let n=0;f&&n<15;n++,f=f.return)for(let h=f.memoizedState,i=0;h&&i<25;h=h.next,i++){
                const cc=h.memoizedState?.current?.editor?.chartController;
                if(!cc)continue;
                const ch=cc.currentChart;
                return {width:ch.width,height:ch.height,scale:cc.scaleFactor,
                    animation:ch.options.animation!==false,labels:ch.scales[axis]._labelItems,
                    area:ch.chartArea,axes:Object.fromEntries(Object.entries(ch.scales).map(([id,s])=>[id,{
                        left:s.left,top:s.top,right:s.right,bottom:s.bottom,position:s.options.position,
                        display:s.options.display}])),
                    points:ch.data.datasets.map((d,i)=>ch.getDatasetMeta(i).data.map(p=>({
                        x:p.x,y:p.y,skip:p.skip,radius:p.options?.radius,style:p.options?.pointStyle})))};
            }throw Error('Нет пассивного chart reference');
        }''', axis)
        if not result['animation'] and result['labels']:
            return result
        assert time.monotonic() < deadline, 'Подписи диаграммы не завершили отрисовку'
        parent.page.wait_for_timeout(100)


def test_imported_custom_category_text_renders_after_reload(authed_page, imported_core):
    """C20: исходный prefix только у 2025; переносы строк не считаются потерей текста."""
    page = authed_page
    _, payload = imported_core
    slide = payload['slides'][11]
    target = min([c for c in slide['items'] if c.get('chartType') == 'bar'], key=lambda c: c['left'])
    for reload in (False, True):
        if reload:
            page.reload(wait_until='domcontentloaded')
        _show_imported_slide(page, slide)
        parent = page.locator(f'#editorLayer #item_parent[data-id="{target["id"]}"]')
        parent.dblclick()
        result = _rendered_chart_details(parent)
        texts = [''.join(label['label']) for label in result['labels']]
        assert texts == ['2024', 'egibobwg2025', '2026']


def test_imported_mekko_axis_fonts_are_rendered(authed_page, imported_core):
    """C12: исходные category labels 14 pt, шесть Mekko обеих ориентаций."""
    page = authed_page
    _, payload = imported_core
    slide = payload['slides'][9]
    charts = [c for c in slide['items'] if c.get('chartType') in ('mekko', 'mekkoNonPercent')]
    assert len(charts) == 6
    _show_imported_slide(page, slide)
    for target in charts:
        parent = page.locator(f'#editorLayer #item_parent[data-id="{target["id"]}"]')
        parent.dblclick()
        data = json.loads(target['chartData'])
        result = _rendered_chart_details(parent, data['chartOptions']['indexAxis'])
        assert len(result['labels']) == len(data['dataLabels'])
        assert result['scale'] > 0
        for label in result['labels']:
            font = label['font']
            assert font['size'] / result['scale'] == pytest.approx(28)
            assert font['family'] == 'Arial'
            assert font['style'] == 'normal' and str(font['weight']) == '400'
            assert ''.join(label['label'])
            assert all(math.isfinite(v) for v in label['options']['translation'])


def test_imported_line_marker_radius_is_rendered(authed_page, imported_core):
    """C40: core7/chart8, circle 7 pt; None — отсутствующая точка, не ноль."""
    page = authed_page
    _, payload = imported_core
    slide = payload['slides'][6]
    values = [[4.1, 5.3, 3.2, None, 10, 10], [5.1, 2.4, 2, 3.5, 5, 5]]
    target, = [c for c in slide['items'] if c.get('chartType') == 'line'
               and c['left'] > 300 and c['top'] < 300
               and [s['values'] for s in json.loads(c['chartData'])['datasets']] == values]
    _show_imported_slide(page, slide)
    parent = page.locator(f'#editorLayer #item_parent[data-id="{target["id"]}"]')
    parent.dblclick()
    result = _rendered_chart_details(parent)
    assert len(result['points']) == 2 and result['scale'] > 0
    for row, points in zip(values, result['points'], strict=True):
        assert len(points) == len(row)
        for value, point in zip(row, points, strict=True):
            if value is None:
                assert point['skip'] is True
                continue
            assert point['skip'] is False
            assert math.isfinite(point['x']) and math.isfinite(point['y'])
            assert point['style'] == 'circle'
            assert point['radius'] / result['scale'] == pytest.approx(28 / 3)


def test_imported_three_decimal_labels_render_after_reload(authed_page, imported_core):
    """C17: два исходных chart8/9, 18 подписей каждого; разделитель — отдельный oracle."""
    page = authed_page
    _, payload = imported_core
    slide = payload['slides'][11]
    bars = [c for c in slide['items'] if c.get('chartType') == 'bar']
    assert len(bars) == 5
    for reload in (False, True):
        if reload:
            page.reload(wait_until='domcontentloaded')
        _show_imported_slide(page, slide)
        for target in bars[1:3]:
            parent = page.locator(f'#editorLayer #item_parent[data-id="{target["id"]}"]')
            parent.dblclick()
            _rendered_chart_details(parent)
            labels = parent.locator('canvas').evaluate('''canvas=>{
                let f=canvas.parentElement[Object.keys(canvas.parentElement).find(k=>k.startsWith('__reactFiber$'))];
                for(let n=0;f&&n<15;n++,f=f.return)for(let h=f.memoizedState,i=0;h&&i<25;h=h.next,i++){
                    const cc=h.memoizedState?.current?.editor?.chartController;
                    if(!cc)continue;
                    return cc.currentChart.$datalabels._labels.map(l=>l.getModel()).filter(m=>m?.display)
                        .map(m=>m.lines.join(''));
                }throw Error('Нет пассивного chart reference');
            }''')
            assert len(labels) == 18
            assert all(re.fullmatch(r'[-+]?\d+[,.]\d{3}', label) for label in labels), labels
            assert any(label.endswith(('000',)) for label in labels), 'Нет контрольного целого значения'


def _imported_bar_fill_pixels(parent, dataset_index, category_index):
    """Чтение пикселя внутри заливки, не подмена Canvas или обработчика Editor."""
    return parent.locator('canvas').evaluate('''(canvas, indexes)=>{
        let f=canvas.parentElement[Object.keys(canvas.parentElement).find(k=>k.startsWith('__reactFiber$'))];
        for(let n=0;f&&n<15;n++,f=f.return)for(let h=f.memoizedState,i=0;h&&i<25;h=h.next,i++){
            const c=h.memoizedState?.current?.editor?.chartController?.currentChart;
            if(!c||c.canvas!==canvas)continue;
            const bar=c.getDatasetMeta(indexes[0]).data[indexes[1]];
            const x=bar.horizontal?bar.base+(bar.x-bar.base)*0.18:bar.x;
            const y=bar.horizontal?bar.y:bar.base+(bar.y-bar.base)*0.18;
            const dpr=c.currentDevicePixelRatio;
            return {x,y,width:bar.width,height:bar.height,skip:!!bar.skip,
                pixels:[...canvas.getContext('2d').getImageData(Math.round(x*dpr),Math.round(y*dpr),1,1).data]};
        }throw Error('Недоступен Canvas импортированной диаграммы');
    }''', [dataset_index, category_index])


def test_imported_waterfall_segment_colors_survive_reload(authed_page, imported_extended):
    """ФТ.5: роли столбцов и преобразование bg2; RGB из исходной theme1.xml."""
    _, payload = imported_extended
    cases = [(61, 0, 1, [21, 96, 130, 255]),
             (16, 0, 1, [78, 167, 46, 255]),
             (16, 1, 1, [232, 232, 232, 255]),
             (16, 2, 5, [21, 96, 130, 255])]
    observed, expected = [], []
    for phase in ['initial', 'reload']:
        if phase == 'reload':
            authed_page.reload(wait_until='domcontentloaded')
        for number, dataset_index, category_index, rgba in cases:
            slide = payload['slides'][number - 1]
            charts = [c for c in slide['items'] if c.get('chartType') == 'waterfall']
            if number == 61:
                charts = [c for c in charts if json.loads(c['chartData'])['datasets'][0]['values'][0] == 4]
            chart, = charts
            _show_imported_slide(authed_page, slide)
            parent = authed_page.locator(f'#editorLayer #item_parent[data-id="{chart["id"]}"]')
            expect(parent).to_be_visible()
            parent.dblclick()
            expect(parent.locator('.selected_item')).to_have_count(1)
            result = _wait_imported_point_stable(
                authed_page, lambda: _imported_bar_fill_pixels(parent, dataset_index, category_index),
            )
            assert not result['skip'] and result['width'] > 0 and result['height'] > 0
            observed.append((phase, number, dataset_index, category_index, result['pixels']))
            expected.append((phase, number, dataset_index, category_index, rgba))
            authed_page.locator('#editorLayer').click(position={'x': 15, 'y': 15})
    assert observed == expected


@pytest.mark.parametrize('dimension', ['row', 'column'])
def test_imported_data_hide_show_preserves_values_after_reload(
    authed_page, imported_core, api_client, auth_token, ui_base_url, dimension,
):
    """M28344d/e: скрытие не удаляет данные; hide/show сохраняются независимо."""
    page = authed_page
    pid, original = imported_core
    slide = original['slides'][2]
    chart, = [c for c in slide['items'] if c.get('chartType') == 'groupedBar']
    source = json.loads(chart['chartData'])

    def open_data():
        _show_imported_slide(page, slide)
        page.locator(f'#editorLayer #item_parent[data-id="{chart["id"]}"]').click()
        page.get_by_text('Данные', exact=True).click()

    def assert_values(saved):
        item = next(c for c in saved['slides'][2]['items'] if c['id'] == chart['id'])
        actual = json.loads(item['chartData'])
        assert actual['dataLabels'] == source['dataLabels']
        assert [(d['label'], d['values']) for d in actual['datasets']] == [
            (d['label'], d['values']) for d in source['datasets']
        ]

    open_data()
    cell = page.locator('td[data-x="1"][data-y="1"]')
    other = page.locator('td[data-x="1"][data-y="2"]' if dimension == 'row'
                         else 'td[data-x="2"][data-y="1"]')
    expect(cell).to_have_count(1)
    expect(cell).to_be_visible()
    expect(cell).to_have_text('2.3')
    if dimension == 'row':
        page.get_by_role('row').filter(has_text='Ряд 1').get_by_role('cell').first.click(button='right')
    else:
        page.get_by_role('row').first.get_by_text('B', exact=True).click(button='right')
    noun = 'строки' if dimension == 'row' else 'столбцы'
    page.get_by_text(f'Скрыть выбранные {noun}', exact=True).click()
    for reopened in (False, True):
        if reopened:
            assert_values(_save_and_reopen_import(page, api_client, auth_token, ui_base_url, pid))
            open_data()
        expect(cell).to_have_count(1)
        expect(cell).to_be_hidden()
        expect(cell).to_have_text('2.3')
        expect(other).to_be_visible()
    if dimension == 'row':
        page.get_by_role('row').filter(has_text='Ряд 2').get_by_role('cell').first.click(button='right')
    else:
        page.get_by_role('row').first.get_by_text('C', exact=True).click(button='right')
    page.get_by_text(f'Показать скрытые {noun}', exact=True).click()
    expect(cell).to_be_visible()
    expect(cell).to_have_text('2.3')
    assert_values(_save_and_reopen_import(page, api_client, auth_token, ui_base_url, pid))
    open_data()
    expect(cell).to_be_visible()
    expect(cell).to_have_text('2.3')
    expect(other).to_be_visible()


def test_imported_data_cell_color_and_reset_survive_reload(
    authed_page, imported_core, api_client, auth_token, ui_base_url,
):
    """M28344f: заливка и сброс ячейки сохраняются, не меняя соседей и данные."""
    page = authed_page
    pid, original = imported_core
    slide = original['slides'][2]
    chart, = [c for c in slide['items'] if c.get('chartType') == 'groupedBar']
    source = json.loads(chart['chartData'])

    def open_data():
        _show_imported_slide(page, slide)
        page.locator(f'#editorLayer #item_parent[data-id="{chart["id"]}"]').click()
        page.get_by_text('Данные', exact=True).click()

    open_data()
    cell = page.locator('td[data-x="1"][data-y="1"]')
    other = page.locator('td[data-x="2"][data-y="1"]')
    clear = 'rgba(0, 0, 0, 0)'
    expect(cell).to_have_css('background-color', clear)
    # Акцент 3 исходной темы PPTX: #196B24, независимо от модели Editor.
    for command, color in [('Акцент 3', 'rgb(25, 107, 36)'), ('Сбросить', clear)]:
        cell.click(button='right')
        page.get_by_text('Цвет заливки', exact=True).hover()
        page.get_by_text(command, exact=True).click()
        expect(cell).to_have_css('background-color', color)
        expect(other).to_have_css('background-color', clear)
        saved = _save_and_reopen_import(page, api_client, auth_token, ui_base_url, pid)
        item = next(c for c in saved['slides'][2]['items'] if c['id'] == chart['id'])
        actual = json.loads(item['chartData'])
        assert actual['dataLabels'] == source['dataLabels']
        assert [(d['label'], d['values']) for d in actual['datasets']] == [
            (d['label'], d['values']) for d in source['datasets']
        ]
        open_data()
        expect(cell).to_have_css('background-color', color)
        expect(other).to_have_css('background-color', clear)
        expect(cell).to_have_text('2.3')
        expect(other).to_have_text('3.4')


def test_imported_line_style_menu_uses_points_after_reload(authed_page, imported_core):
    """M28344c: все числовые варианты стиля линии имеют единицу pt, включая дробные."""
    page = authed_page
    _, payload = imported_core
    slide = payload['slides'][2]
    chart, = [c for c in slide['items'] if c.get('chartType') == 'line']
    parent = page.locator(f'#editorLayer #item_parent[data-id="{chart["id"]}"]')

    def point_position():
        return parent.locator('canvas').evaluate('''canvas=>{
            let f=canvas.parentElement[Object.keys(canvas.parentElement).find(k=>k.startsWith('__reactFiber$'))];
            for(let n=0;f&&n<15;n++,f=f.return)for(let h=f.memoizedState,i=0;h&&i<25;h=h.next,i++){
                const c=h.memoizedState?.current?.editor?.chartController?.currentChart;
                if(!c||c.canvas!==canvas)continue;
                const p=c.getDatasetMeta(0).data[1],b=canvas.getBoundingClientRect();
                return {x:b.x+p.x*b.width/c.width,y:b.y+p.y*b.height/c.height};
            }throw Error('Нет координат импортированной линии');
        }''')

    for reopened in (False, True):
        if reopened:
            page.reload(wait_until='domcontentloaded')
        _show_imported_slide(page, slide)
        parent.dblclick()
        point = _wait_imported_point_stable(page, point_position)
        page.mouse.click(point['x'], point['y'])
        page.get_by_text('Стиль линии', exact=True).click()
        choices = page.locator('.menu-option_name:visible').filter(has_text=re.compile(r'^[+-]?\d'))
        expect(choices.first).to_be_visible()
        labels = choices.all_text_contents()
        assert labels and all(re.fullmatch(r'\d+(?:[.,]\d+)? pt', label.strip()) for label in labels), labels
        assert any(re.match(r'\d+[.,]\d+ pt', label.strip()) for label in labels), labels


_IMPORTED_BAR_INTERACTION_SNAPSHOT_JS = """
        if(!cc.currentChart)continue;
        const c=cc.currentChart,bar=c.getDatasetMeta(0).data[0],b=element.getBoundingClientRect();
        const x=bar.horizontal?bar.base+(bar.x-bar.base)*0.18:bar.x;
        const y=bar.horizontal?bar.y:bar.base+(bar.y-bar.base)*0.18;
        return {x:b.x+x*b.width/c.width,
            y:b.y+y*b.height/c.height,
            selected:c.$selection.selection.getItems().map(s=>({type:s.type,
                datasetIndex:s.item.$context?.datasetIndex,
                dataIndex:s.item.$context?.dataIndex}))};
        """


def _imported_bar_interaction_snapshot(parent):
    return chart_controller_snapshot(parent.locator('canvas'), _IMPORTED_BAR_INTERACTION_SNAPSHOT_JS,
        message='Недоступна пассивная геометрия импортированного столбца')


def _wait_imported_point_stable(page, read_snapshot):
    deadline = time.monotonic() + 5
    previous = read_snapshot()
    stable_frames = 0
    while time.monotonic() < deadline:
        page.evaluate('()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))')
        current = read_snapshot()
        if all(abs(current[k] - previous[k]) < 0.01 for k in ('x', 'y')):
            stable_frames += 1
            if stable_frames >= 3:
                return current
        else:
            stable_frames = 0
        previous = current
    raise AssertionError('Координаты импортированной диаграммы не стабилизировались')


@pytest.mark.parametrize('click_count', [1, 2], ids=['whole-series', 'single-column'])
def test_imported_chart_click_selects_series_then_single_column(
    authed_page, imported_core, click_count,
):
    """ФТ.7: первый клик выбирает ряд, повторный — отдельное значение."""
    _, payload = imported_core
    slide = payload['slides'][2]
    chart, = [c for c in slide['items'] if c.get('chartType') == 'groupedBar']
    _show_imported_slide(authed_page, slide)
    parent = authed_page.locator(f'#editorLayer #item_parent[data-id="{chart["id"]}"]')
    expect(parent).to_be_visible()
    parent.dblclick()
    expect(parent.locator('.selected_item')).to_have_count(1)
    for _ in range(click_count):
        point = _wait_imported_point_stable(
            authed_page, lambda: _imported_bar_interaction_snapshot(parent),
        )
        authed_page.mouse.click(point['x'], point['y'])
        authed_page.evaluate('()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))')
    expected = [0, 1, 2] if click_count == 1 else [0]
    assert _imported_bar_interaction_snapshot(parent)['selected'] == [
        {'type': 'element', 'datasetIndex': 0, 'dataIndex': index} for index in expected
    ]


def test_imported_external_legend_font_and_geometry_survive_reload(authed_page, imported_core):
    """C42: фактический текст легенды 14pt→28, без второго масштабирования после reload."""
    page = authed_page
    _, payload = imported_core
    before = {}
    for reload in (False, True):
        if reload:
            page.reload(wait_until='domcontentloaded')
        for index, expected_counts in [(2, [2]), (4, [3]), (9, [3, 3, 3, 4])]:
            slide = payload['slides'][index]
            legends = [c for c in slide['items'] if c.get('chartType') == 'legend']
            _show_imported_slide(page, slide)
            counts = []
            for target in legends:
                parent = page.locator(f'#editorLayer #item_parent[data-id="{target["id"]}"]')
                expect(parent).to_be_visible()
                rows = parent.evaluate('''p=>Array.from(p.querySelectorAll('span'))
                    .filter(e=>e.children.length===0&&e.textContent.trim()).map(e=>({
                        text:e.textContent,font:parseFloat(getComputedStyle(e).fontSize),
                        width:e.getBoundingClientRect().width,height:e.getBoundingClientRect().height,
                        display:getComputedStyle(e).display,visibility:getComputedStyle(e).visibility}))''')
                counts.append(len(rows))
                assert rows
                for row in rows:
                    assert row['font'] == pytest.approx(28)
                    assert row['width'] > 0 and row['height'] > 0
                    assert row['display'] != 'none' and row['visibility'] == 'visible'
                if reload:
                    old = before[target['id']]
                    assert [r['text'] for r in rows] == [r['text'] for r in old]
                    for actual, previous in zip(rows, old, strict=True):
                        assert actual['width'] == pytest.approx(previous['width'], abs=1)
                        assert actual['height'] == pytest.approx(previous['height'], abs=1)
                else:
                    before[target['id']] = rows
            assert sorted(counts) == expected_counts


def test_imported_legend_source_style_and_position_survive_reload(authed_page, imported_core):
    """Core3/OLE4: видимые прямоугольники, исходные цвета/Arial и позиции маркеров."""
    _, payload = imported_core
    slide = payload['slides'][2]
    legend, = [c for c in slide['items'] if c.get('chartType') == 'legend']
    source_markers = [
        ('Ряд 1', 'rgb(21, 96, 130)', 7177 / 4, 2265 / 4),
        ('Ряд 2', 'rgb(233, 113, 50)', 7177 / 4, 2425 / 4),
    ]
    for after_reload in [False, True]:
        if after_reload:
            authed_page.reload(wait_until='domcontentloaded')
        _show_imported_slide(authed_page, slide)
        parent = authed_page.locator(f'#editorLayer #item_parent[data-id="{legend["id"]}"]')
        expect(parent).to_be_visible()
        expect(parent.locator('.legend_item')).to_have_count(2)
        box = parent.bounding_box()
        assert box and box['width'] > 0
        scale = box['width'] / legend['width']
        for name, color, source_x, source_y in source_markers:
            row = parent.locator('.legend_item').filter(
                has=authed_page.get_by_text(name, exact=True))
            expect(row).to_have_count(1)
            expect(row.get_by_text(name, exact=True)).to_have_css('font-family', 'Arial')
            expect(row.get_by_text(name, exact=True)).to_have_css('font-size', '28px')
            marker = row.locator('svg > rect')
            expect(marker).to_have_count(1)
            expect(marker).to_be_visible()
            colors = row.locator('svg stop').evaluate_all(
                'nodes => nodes.map(node => getComputedStyle(node).stopColor)')
            assert colors == [color, color], f'{name}: цвет маркера отличается от PPTX'
            marker_box = marker.bounding_box()
            assert marker_box and marker_box['width'] > 0 and marker_box['height'] > 0
            actual_x = legend['left'] + (marker_box['x'] - box['x']) / scale
            actual_y = legend['top'] + (marker_box['y'] - box['y']) / scale
            # 4 canvas units = 2pt; учитывает line box и border UI, не заменяет
            # исходное положение текущими координатами импортированного объекта.
            assert actual_x == pytest.approx(source_x, abs=4)
            assert actual_y == pytest.approx(source_y, abs=4)


@pytest.mark.parametrize('destination_index', [2, 5], ids=['same-slide', 'other-slide'])
def test_imported_chart_and_legend_copy_preserves_pair(
    authed_page, imported_core, api_client, auth_token, ui_base_url, destination_index,
):
    """M24254c/f: копирование пары и изоляция числового редактирования."""
    page = authed_page
    page.context.grant_permissions(['clipboard-read', 'clipboard-write'])
    pid, original = imported_core
    slide = original['slides'][2]
    chart, = [c for c in slide['items'] if c.get('chartType') == 'groupedBar']
    source = json.loads(chart['chartData'])
    external_id = source['contexts']['legend']['externalId']
    legend, = [c for c in slide['items'] if c.get('chartType') == 'legend'
               and json.loads(c['chartData'])['id'] == external_id]
    _show_imported_slide(page, slide)
    page.locator(f'#editorLayer #item_parent[data-id="{chart["id"]}"]').click()
    page.locator(f'#editorLayer #item_parent[data-id="{legend["id"]}"]').click(modifiers=['Shift'])
    page.keyboard.press('ControlOrMeta+c')
    page.wait_for_function('async id=>(await navigator.clipboard.readText()).includes(id)', arg=external_id)
    destination = original['slides'][destination_index]
    destination_ids = {c['id'] for c in destination['items']}
    if destination_index != 2:
        _show_imported_slide(page, destination)
    count = page.locator('#editorLayer #item_parent').count()
    page.keyboard.press('ControlOrMeta+v')
    expect(page.locator('#editorLayer #item_parent')).to_have_count(count + 2)
    saved = _save_and_reopen_import(page, api_client, auth_token, ui_base_url, pid)
    copies = [c for c in saved['slides'][destination_index]['items'] if c['id'] not in destination_ids]
    assert len(copies) == 2
    clone, = [c for c in copies if c.get('chartType') == chart['chartType']]
    copied_legend, = [c for c in copies if c.get('chartType') == 'legend']
    link = json.loads(copied_legend['chartData'])['id']
    assert json.loads(clone['chartData'])['contexts']['legend']['externalId'] == link
    assert json.loads(clone['chartData'])['datasets'] == source['datasets']
    _show_imported_slide(page, saved['slides'][destination_index])
    target = page.locator(f'#editorLayer #item_parent[data-id="{clone["id"]}"]')
    point = target.evaluate('''e=>{
        const b=e.getBoundingClientRect();
        for(const dx of [b.width-2,2,b.width/2])for(const dy of [b.height-2,2,b.height/2]){
            const x=b.x+dx,y=b.y+dy,hit=document.elementFromPoint(x,y);
            if(hit===e||e.contains(hit))return {x,y};
        }throw Error('Нет доступной для мыши области копии');
    }''')
    page.mouse.click(point['x'], point['y'])
    page.get_by_text('Данные', exact=True).click()
    page.locator('td[data-x="1"][data-y="1"]').dblclick()
    page.keyboard.press('ControlOrMeta+a')
    page.keyboard.insert_text('6.25')
    page.keyboard.press('Enter')
    updated = _save_and_reopen_import(page, api_client, auth_token, ui_base_url, pid)
    for index, item_id in [(2, chart['id']), (destination_index, clone['id'])]:
        item = next(c for c in updated['slides'][index]['items'] if c['id'] == item_id)
        data = json.loads(item['chartData'])
        expected = [(d['label'], list(d['values'])) for d in source['datasets']]
        if item_id == clone['id']:
            expected[0][1][0] = 6.25
        assert [(d['label'], d['values']) for d in data['datasets']] == expected
        assert data['dataLabels'] == source['dataLabels']
        assert data['contexts']['legend']['externalId'] == (link if item_id == clone['id'] else external_id)
    expected_names = [''.join(x['text']) for x in json.loads(legend['chartData'])['labels']]
    for index, legend_id in [(2, legend['id']), (destination_index, copied_legend['id'])]:
        item = next(c for c in updated['slides'][index]['items'] if c['id'] == legend_id)
        assert [''.join(x['text']) for x in json.loads(item['chartData'])['labels']] == expected_names
        _show_imported_slide(page, updated['slides'][index])
        rows = page.locator(f'#editorLayer #item_parent[data-id="{legend_id}"] .legend_item')
        expect(rows).to_have_count(len(expected_names))
        for row_index, name in enumerate(expected_names):
            row = rows.nth(row_index)
            expect(row).to_be_visible()
            expect(row).to_contain_text(name)
            bounds = row.bounding_box()
            assert bounds and bounds['width'] > 0 and bounds['height'] > 0


def test_imported_chart_copy_keeps_same_slide_legend_link(
    authed_page, imported_core, api_client, auth_token, ui_base_url,
):
    """M24254c: copy/paste сохраняет общую легенду, но не связывает числовые данные."""
    page = authed_page
    page.context.grant_permissions(['clipboard-read', 'clipboard-write'])
    pid, original = imported_core
    slide = original['slides'][2]
    chart, = [c for c in slide['items'] if c.get('chartType') == 'groupedBar']
    source = json.loads(chart['chartData'])
    external_id = source['contexts']['legend']['externalId']
    source_ids = {c['id'] for c in slide['items']}
    _show_imported_slide(page, slide)
    count = page.locator('#editorLayer #item_parent').count()
    page.locator(f'#editorLayer #item_parent[data-id="{chart["id"]}"]').click()
    page.keyboard.press('ControlOrMeta+c')
    page.wait_for_function(
        'async expected=>{try{return (await navigator.clipboard.readText()).includes(expected)}catch{return false}}',
        arg=external_id, timeout=10000,
    )
    page.keyboard.press('ControlOrMeta+v')
    expect(page.locator('#editorLayer #item_parent')).to_have_count(count + 1)
    saved = _save_and_reopen_import(page, api_client, auth_token, ui_base_url, pid)
    copies = [c for c in saved['slides'][2]['items'] if c['id'] not in source_ids]
    assert len(copies) == 1
    clone = copies[0]
    assert clone['chartType'] == chart['chartType']
    cloned_data = json.loads(clone['chartData'])
    assert cloned_data['contexts']['legend']['externalId'] == external_id
    assert cloned_data['datasets'] == source['datasets']
    _show_imported_slide(page, saved['slides'][2])
    target = page.locator(f'#editorLayer #item_parent[data-id="{clone["id"]}"]')
    point = target.evaluate('''e=>{
        const b=e.getBoundingClientRect();
        for(const dx of [b.width-2,2,b.width/2])for(const dy of [b.height-2,2,b.height/2]){
            const x=b.x+dx,y=b.y+dy,hit=document.elementFromPoint(x,y);
            if(hit===e||e.contains(hit))return {x,y};
        }throw Error('Нет доступной для мыши области копии');
    }''')
    page.mouse.click(point['x'], point['y'])
    page.get_by_text('Данные', exact=True).click()
    cell = page.locator('td[data-x="1"][data-y="1"]')
    cell.dblclick()
    page.keyboard.press('ControlOrMeta+a')
    page.keyboard.insert_text('6.25')
    page.keyboard.press('Enter')
    updated = _save_and_reopen_import(page, api_client, auth_token, ui_base_url, pid)
    items = updated['slides'][2]['items']
    for target_id in (chart['id'], clone['id']):
        data = json.loads(next(c for c in items if c['id'] == target_id)['chartData'])
        assert data['contexts']['legend']['externalId'] == external_id
        expected = json.loads(json.dumps(source['datasets']))
        if target_id == clone['id']:
            expected[0]['values'][0] = 6.25
        # Отсутствующие форматы: [] и [None ...] до длины ряда эквивалентны.
        for datasets in (data['datasets'], expected):
            for dataset in datasets:
                formats = dataset.get('formats', [])
                dataset['formats'] = formats + [None] * (len(dataset['values']) - len(formats))
        assert data['datasets'] == expected
        assert data['dataLabels'] == source['dataLabels']
    legends = [c for c in items if c.get('chartType') == 'legend'
               and json.loads(c['chartData'])['id'] == external_id]
    assert len(legends) == 1


def test_imported_chart_detach_legend_preserves_link_after_reload(
    authed_page, imported_core, api_client, auth_token, ui_base_url,
):
    """M24254b: открепление создаёт отдельный связанный объект, а не unlink."""
    page = authed_page
    pid, original = imported_core
    slide = original['slides'][2]
    chart, = [c for c in slide['items'] if c.get('chartType') == 'bar']
    source = json.loads(chart['chartData'])
    assert not source.get('contexts', {}).get('legend', {}).get('externalId')
    _show_imported_slide(page, slide)
    parent = page.locator(f'#editorLayer #item_parent[data-id="{chart["id"]}"]')
    parent.dblclick()

    def coordinates(region):
        return parent.locator('canvas').evaluate('''(canvas,region)=>{
            let f=canvas.parentElement[Object.keys(canvas.parentElement).find(k=>k.startsWith('__reactFiber$'))];
            for(let n=0;f&&n<15;n++,f=f.return)for(let h=f.memoizedState,i=0;h&&i<25;h=h.next,i++){
                const c=h.memoizedState?.current?.editor?.chartController?.currentChart;
                if(c?.canvas!==canvas)continue;
                const b=canvas.getBoundingClientRect(),a=region==='legend'?c.legend:c.chartArea;
                const y=region==='legend'?a.top+a.height/2:a.top+4;
                return {x:b.x+(a.left+4)*b.width/c.width,y:b.y+y*b.height/c.height};
            }throw Error('Нет координат области диаграммы');
        }''', region)

    point = coordinates('plot')
    page.mouse.click(point['x'], point['y'], button='right')
    buttons = page.locator('.radial-menu .menu-option_content:visible')
    expect(buttons.first).to_be_visible()
    for i in range(buttons.count()):
        buttons.nth(i).hover()
        try:
            expect(page.locator('.tippy-box:not([hidden])').filter(
                has_text='Показать легенду',
            )).to_be_visible(timeout=800)
        except AssertionError:
            continue
        buttons.nth(i).click()
        break
    else:
        raise AssertionError('Нет кнопки с подсказкой «Показать легенду»')
    # Свободная область легенды, не маркер: маркер открывает только цвет.
    point = coordinates('legend')
    page.mouse.click(point['x'], point['y'])
    page.get_by_text('Открепить легенду', exact=True).click()
    saved = _save_and_reopen_import(page, api_client, auth_token, ui_base_url, pid)
    items = saved['slides'][2]['items']
    current = next(c for c in items if c['id'] == chart['id'])
    actual = json.loads(current['chartData'])
    context = actual['contexts']['legend']
    assert context['detached'] is True
    legends = [c for c in items if c.get('chartType') == 'legend']
    assert len(legends) == sum(c.get('chartType') == 'legend' for c in slide['items']) + 1
    linked = [c for c in legends if json.loads(c['chartData'])['id'] == context['externalId']]
    assert len(linked) == 1
    assert actual['dataLabels'] == source['dataLabels']
    assert [(d['label'], d['values']) for d in actual['datasets']] == [
        (d['label'], d['values']) for d in source['datasets']
    ]
    labels = json.loads(linked[0]['chartData'])['labels']
    expected = [d['label'] for d in source['datasets']]
    assert [''.join(x['text']) for x in labels] == expected
    _show_imported_slide(page, saved['slides'][2])
    rows = page.locator(f'#editorLayer #item_parent[data-id="{linked[0]["id"]}"] .legend_item')
    expect(rows).to_have_count(len(expected))
    for index, name in enumerate(expected):
        expect(rows.nth(index)).to_be_visible()
        expect(rows.nth(index)).to_contain_text(name)


def test_all_imported_external_legends_render_after_reload(authed_page, imported_extended):
    """C31: все внешние легенды исходника, не только выбранные слайды core."""
    _, payload = imported_extended
    checked = 0
    for reload in (False, True):
        if reload:
            authed_page.reload(wait_until='domcontentloaded')
        for slide in payload['slides']:
            legends = [c for c in slide['items'] if c.get('chartType') == 'legend']
            if not legends:
                continue
            _show_imported_slide(authed_page, slide)
            for legend in legends:
                data = json.loads(legend['chartData'])
                parent = authed_page.locator(f'#editorLayer #item_parent[data-id="{legend["id"]}"]')
                expect(parent).to_be_visible()
                rows = parent.locator('.legend_item')
                expect(rows).to_have_count(len(data['labels']))
                for index, label in enumerate(data['labels']):
                    row = rows.nth(index)
                    expect(row).to_be_visible()
                    expect(row).to_contain_text(''.join(label['text']))
                    bounds = row.bounding_box()
                    assert bounds and bounds['width'] > 0 and bounds['height'] > 0
                checked += 1
    assert checked > 0


@pytest.mark.xfail(strict=True, raises=ExternalLegendNameStale, reason='BUG-27674-LEGEND-NAME-STALE')
@pytest.mark.parametrize('dataset_index,replacement', [(0, 'Ряд A'), (1, 'Ряд B')], ids=['first-series', 'second-series'])
def test_imported_chart_rename_updates_external_legend(
    authed_page, imported_core, api_client, auth_token, ui_base_url, dataset_index, replacement,
):
    """M24254e: имя ряда связано с внешней легендой через chartData externalId."""
    page = authed_page
    pid, payload = imported_core
    slide = payload['slides'][2]
    chart, = [c for c in slide['items'] if c.get('chartType') == 'groupedBar']
    data = json.loads(chart['chartData'])
    external_id = data['contexts']['legend']['externalId']
    legend, = [c for c in slide['items'] if c.get('chartType') == 'legend'
               and json.loads(c['chartData'])['id'] == external_id]
    expected_names = [d['label'] for d in data['datasets']]
    _show_imported_slide(page, slide)
    page.locator(f'#editorLayer #item_parent[data-id="{chart["id"]}"]').click()
    page.get_by_text('Данные', exact=True).click()
    # Заголовки занимают две строки. Позиция стабильна, имя после ввода меняется.
    cell = page.get_by_role('row').nth(dataset_index + 2).get_by_role('cell').nth(1)
    expect(cell).to_have_text(expected_names[dataset_index])
    cell.dblclick()
    page.keyboard.press('ControlOrMeta+A')
    page.keyboard.insert_text(replacement)
    page.keyboard.press('Enter')
    expect(cell).to_have_text(replacement)
    expected_names[dataset_index] = replacement
    saved = _save_and_reopen_import(page, api_client, auth_token, ui_base_url, pid)
    _show_imported_slide(page, slide)
    actual_items = {c['id']: c for c in saved['slides'][2]['items']}
    actual_chart = json.loads(actual_items[chart['id']]['chartData'])
    actual_legend = json.loads(actual_items[legend['id']]['chartData'])
    assert [d['label'] for d in actual_chart['datasets']] == expected_names
    legend_names = [' '.join(label['text']) for label in actual_legend['labels']]
    if legend_names == [d['label'] for d in data['datasets']]:
        raise ExternalLegendNameStale('После переименования и reload внешняя легенда сохраняет исходные имена')
    assert legend_names == expected_names
    parent = page.locator(f'#editorLayer #item_parent[data-id="{legend["id"]}"]')
    for name in expected_names:
        expect(parent.get_by_text(name, exact=True)).to_be_visible()


@pytest.mark.parametrize('dataset_index', [0, 1], ids=['first-marker', 'second-marker'])
def test_imported_external_legend_color_updates_series_after_reload(
    authed_page, imported_core, api_client, auth_token, ui_base_url, dataset_index, wait_for_sync=True,
):
    """M24254d: UI-маркер действительно изменился до сохранения; связанный ряд тоже меняется."""
    page = authed_page
    pid, payload = imported_core
    slide = payload['slides'][2]
    chart, = [c for c in slide['items'] if c.get('chartType') == 'groupedBar']
    external_id = json.loads(chart['chartData'])['contexts']['legend']['externalId']
    legend, = [c for c in slide['items'] if c.get('chartType') == 'legend'
               and json.loads(c['chartData'])['id'] == external_id]
    _show_imported_slide(page, slide)
    parent = page.locator(f'#editorLayer #item_parent[data-id="{legend["id"]}"]')
    parent.dblclick()
    marker = parent.locator(f'.legend_item[data-index="{dataset_index}"]')
    marker.click()
    page.get_by_text('Цвет', exact=True).click()
    page.get_by_text(f'Цвет {dataset_index + 1}', exact=True).click()
    page.get_by_text('Цвет 3', exact=True).click()
    expect(marker.locator('stop').first).to_have_attribute('stop-color', 'rgb(25, 107, 36)', timeout=10000)
    # Легенда передаёт update с debounce. Ждём связанную модель до blur/Save.
    chart_canvas = page.locator(f'#editorLayer #item_parent[data-id="{chart["id"]}"] canvas')
    deadline = time.monotonic() + 10
    while wait_for_sync:
        linked_color = chart_canvas.evaluate('''(canvas,index)=>{
            let f=canvas.parentElement[Object.keys(canvas.parentElement).find(k=>k.startsWith('__reactFiber$'))];
            for(let n=0;f&&n<15;n++,f=f.return)for(let h=f.memoizedState,i=0;h&&i<25;h=h.next,i++){
                const cc=h.memoizedState?.current?.editor?.chartController;
                if(cc)return JSON.parse(cc.currentChartData.serialize()).datasets[index].colors[0].colors[0].value;
            }throw Error('Нет пассивного chart reference');
        }''', dataset_index)
        if linked_color == 'accent3':
            break
        assert time.monotonic() < deadline, 'Изменение легенды не дошло до связанного ряда'
        page.wait_for_timeout(100)
    saved = _save_and_reopen_import(page, api_client, auth_token, ui_base_url, pid)
    _show_imported_slide(page, slide)
    items = {c['id']: c for c in saved['slides'][2]['items']}
    actual_legend = json.loads(items[legend['id']]['chartData'])
    actual_chart = json.loads(items[chart['id']]['chartData'])
    actual = {
        'legend': actual_legend['labels'][dataset_index]['color']['colors'][0]['value'],
        'series': actual_chart['datasets'][dataset_index]['colors'][0]['colors'][0]['value'],
    }
    other = 1 - dataset_index
    assert actual_legend['labels'][other]['color']['colors'][0]['value'] == f'accent{other + 1}'
    if not wait_for_sync and actual == {'legend': f'accent{dataset_index + 1}', 'series': f'accent{dataset_index + 1}'}:
        raise LegendColorLostOnBlur('Цвет появился в маркере, но быстрый blur вернул исходный цвет после reload')
    assert actual == {'legend': 'accent3', 'series': 'accent3'}
    expect(marker.locator('stop').first).to_have_attribute('stop-color', 'rgb(25, 107, 36)')


@pytest.mark.parametrize('dataset_index', [0, 1], ids=['first-marker', 'second-marker'])
@pytest.mark.xfail(strict=True, raises=LegendColorLostOnBlur, reason='BUG-27674-LEGEND-COLOR-QUICK-BLUR')
def test_imported_legend_color_survives_immediate_blur(
    authed_page, imported_core, api_client, auth_token, ui_base_url, dataset_index,
):
    """Снятие фокуса после видимого выбора цвета не должно отменять изменение."""
    test_imported_external_legend_color_updates_series_after_reload(
        authed_page, imported_core, api_client, auth_token, ui_base_url, dataset_index, False,
    )


_RENDERED_ANNOTATIONS_AND_LABELS_JS = """
        const ch=cc.currentChart;
        return {scale:cc.scaleFactor,
            arrows:ch.$annotations.visibleElements.filter(e=>e.options.type==='diffArrow').map(e=>({
                points:e.linePoints.map(p=>({x:p.x,y:p.y})),font:e.label.options.font,
                content:e.label.content,width:e.label.width,height:e.label.height})),
            labels:ch.data.datasets.map((d,i)=>ch.getDatasetMeta(i).data.map(p=>
                (p.$datalabels||[]).map(l=>({display:!!l.getModel()?.display,
                    lines:l.getModel()?.lines||[]}))))};
        """


def _rendered_annotations_and_labels(parent):
    return chart_controller_snapshot(parent.locator('canvas'), _RENDERED_ANNOTATIONS_AND_LABELS_JS)


@pytest.mark.parametrize('slide_index,chart_type', [(2, 'groupedBar'), (4, 'compositeBar')])
def test_imported_hidden_labels_stay_hidden_after_reload(
    authed_page, api_client, auth_token, ui_base_url, slide_index, chart_type,
):
    """C10/C44: исходные скрытые подписи не появляются после UI-импорта/reload."""
    source = Path(__file__).resolve().parents[2] / 'data/pptx/thinkcell/thinkcell-hidden-labels.pptx'
    assert sha256(source.read_bytes()).hexdigest() == '2fe2ad3b3559115987fb561a44bb6bc35e10bd33f80ff60bfa052d6e020cd3fe'
    lifecycle = _import_owned_pptx(authed_page, api_client, auth_token, ui_base_url, source)
    try:
        _, payload = next(lifecycle)
        slide = payload['slides'][slide_index]
        target, = [c for c in slide['items'] if c.get('chartType') == chart_type]
        for reload in (False, True):
            if reload:
                authed_page.reload(wait_until='domcontentloaded')
            _show_imported_slide(authed_page, slide)
            parent = authed_page.locator(f'#editorLayer #item_parent[data-id="{target["id"]}"]')
            parent.dblclick()
            _rendered_chart_details(parent, 'y' if chart_type == 'groupedBar' else 'x')
            rows = _rendered_annotations_and_labels(parent)['labels']
            if chart_type == 'groupedBar':
                for row in rows[:2]:
                    assert len(row) == 3
                    assert all(not label['display'] for label in row[0])
                    assert all(any(label['display'] and label['lines'] for label in point) for point in row[1:])
            else:
                texts = [''.join(map(str, label['lines'])) for row in rows for point in row
                         for label in point if label['display'] and label['lines']]
                assert '42' not in texts
                assert '20' in texts and '26' in texts
    finally:
        lifecycle.close()


def test_imported_fourth_slide_supported_charts_survive_reopen(
    authed_page, api_client, auth_token, ui_base_url, imported_core,
):
    """C27: пять sequence-диаграмм исходного слайда 4; pie вне текущего scope."""
    pid, payload = imported_core
    slide = payload['slides'][3]
    charts = [c for c in slide['items'] if c.get('type') == 'chart']
    assert sorted(c['chartType'] for c in charts) == ['bar', 'bar', 'bar', 'waterfall', 'waterfall']
    before = {c['id']: json.loads(c['chartData'])['datasets'] for c in charts}
    for reopened in (False, True):
        if reopened:
            _save_and_reopen_import(authed_page, api_client, auth_token, ui_base_url, pid)
        _show_imported_slide(authed_page, slide)
        for chart in charts:
            parent = authed_page.locator(f'#editorLayer #item_parent[data-id="{chart["id"]}"]')
            expect(parent).to_be_visible()
            expect(parent.locator('canvas')).to_have_count(1)
            bounds = parent.bounding_box()
            assert bounds and bounds['width'] > 0 and bounds['height'] > 0
        saved = get_presentation_json(api_client, auth_token, pid)
        after = {c['id']: json.loads(c['chartData'])['datasets']
                 for c in saved['slides'][3]['items'] if c.get('type') == 'chart'}
        assert after == before


def test_imported_composite_label_visibility_is_rendered(authed_page, imported_core):
    """C19: исходные скрытые line и видимые bar проверяются на элементах подписи."""
    page = authed_page
    _, payload = imported_core
    slide = payload['slides'][4]
    target, = [c for c in slide['items'] if c.get('chartType') == 'compositeBar']
    _show_imported_slide(page, slide)
    parent = page.locator(f'#editorLayer #item_parent[data-id="{target["id"]}"]')
    parent.dblclick()
    _rendered_chart_details(parent)
    rows = _rendered_annotations_and_labels(parent)['labels']
    assert len(rows) >= 3
    assert len(rows[0]) == 3
    assert all(not label['display'] for point in rows[0] for label in point)
    for row in rows[1:3]:
        assert len(row) == 3
        for point in row:
            assert any(label['display'] and label['lines'] for label in point)


def test_imported_difference_annotation_font_is_rendered(authed_page, imported_core):
    """C30: core5 label48/305 — bold14pt, процент с одним десятичным знаком."""
    page = authed_page
    _, payload = imported_core
    slide = payload['slides'][4]
    targets = [c for c in slide['items'] if c.get('type') == 'chart'
               and any(a['isVertical'] for a in json.loads(c['chartData']).get('diffArrows', []))]
    assert len(targets) == 2
    _show_imported_slide(page, slide)
    for target in targets:
        parent = page.locator(f'#editorLayer #item_parent[data-id="{target["id"]}"]')
        parent.dblclick()
        _rendered_chart_details(parent)
        snapshot = _rendered_annotations_and_labels(parent)
        arrow, = snapshot['arrows']
        assert arrow['font']['size'] / snapshot['scale'] == pytest.approx(28)
        assert arrow['font']['weight'] == 'bold' and arrow['font']['style'] == 'normal'
        assert re.fullmatch(r'[-+]?\d+[,.]\d%', ''.join(arrow['content']))
        assert arrow['width'] > 0 and arrow['height'] > 0
        assert len(arrow['points']) == 4
        assert all(math.isfinite(p[k]) for p in arrow['points'] for k in ('x', 'y'))


def test_imported_rotated_waterfall_axes_render_on_source_sides(authed_page, imported_core):
    """C15: исходная повёрнутая диаграмма — категории справа, значения сверху."""
    page = authed_page
    _, payload = imported_core
    slide = payload['slides'][1]
    target, = [c for c in slide['items'] if c.get('chartType') == 'waterfallDesc' and c['left'] > 1000]
    _show_imported_slide(page, slide)
    parent = page.locator(f'#editorLayer #item_parent[data-id="{target["id"]}"]')
    parent.dblclick()
    snapshot = _rendered_chart_details(parent, 'y')
    assert snapshot['axes']['x']['position'] == 'top'
    assert snapshot['axes']['y']['position'] == 'right'
    assert snapshot['axes']['x']['bottom'] <= snapshot['area']['top'] + 1
    assert snapshot['axes']['y']['left'] >= snapshot['area']['right'] - 1


def test_imported_waterfall_last_category_is_rendered(authed_page, imported_core):
    """C28: каждая из трёх исходных категорий имеет подпись, включая последнюю."""
    page = authed_page
    _, payload = imported_core
    slide = payload['slides'][1]
    targets = [c for c in slide['items'] if c.get('chartType') in ('waterfall', 'waterfallDesc')]
    assert len(targets) == 3
    _show_imported_slide(page, slide)
    for target in targets:
        parent = page.locator(f'#editorLayer #item_parent[data-id="{target["id"]}"]')
        parent.dblclick()
        axis = json.loads(target['chartData'])['chartOptions']['indexAxis']
        snapshot = _rendered_chart_details(parent, axis)
        assert [''.join(label['label']) for label in snapshot['labels']] == ['Метка'] * 3
        assert all(math.isfinite(v) for v in snapshot['labels'][-1]['options']['translation'])


def test_imported_label_multiplier_and_literal_text_are_rendered(authed_page, imported_core):
    """C18: восемь динамических ×100 и одна статическая подпись390 из shape31."""
    page = authed_page
    _, payload = imported_core
    slide = payload['slides'][11]
    target, = [c for c in slide['items'] if c.get('chartType') == 'bar' and c['left'] < 100]
    _show_imported_slide(page, slide)
    parent = page.locator(f'#editorLayer #item_parent[data-id="{target["id"]}"]')
    parent.dblclick()
    _rendered_chart_details(parent)
    rows = _rendered_annotations_and_labels(parent)['labels']
    assert len(rows) >= 3
    expected = [[350, 530, 410], [510, 390, 720], [1490, 2180, 3510]]
    for actual_row, expected_row in zip(rows[:3], expected, strict=True):
        assert len(actual_row) == 3
        for labels, value in zip(actual_row, expected_row, strict=True):
            label, = [label for label in labels if label['display']]
            # Суффикс reon/(76%)p у3510 проверяется отдельно; здесь числовая строка.
            first_line = re.sub(r'\s', '', label['lines'][0])
            assert first_line == str(value)


_OUTER_LABEL_AND_GAP_GEOMETRY_JS = """
        const ch=cc.currentChart,bar=ch.getDatasetMeta(0).data[2],dl=bar.$datalabels[0];
        return {bar:{x:bar.x,y:bar.y,base:bar.base,horizontal:bar.horizontal},
            label:{visible:dl.visible(),bounds:dl.getHitbox(false).toBoundingRect()},
            parts:Object.values(ch.scales).find(s=>s.type==='mekkoscale')?.parts};
        """


def _outer_label_and_gap_geometry(parent):
    return chart_controller_snapshot(parent.locator('canvas'), _OUTER_LABEL_AND_GAP_GEOMETRY_JS)


def test_imported_single_value_label_renders_outside_bar(authed_page, imported_core):
    """C26: крайняя подпись4 находится снаружи положительного столбца обеих ориентаций."""
    page = authed_page
    _, payload = imported_core
    slide = payload['slides'][1]
    targets = [c for c in slide['items'] if c.get('chartType') == 'waterfallDesc']
    assert len(targets) == 2
    _show_imported_slide(page, slide)
    orientations = set()
    for target in targets:
        parent = page.locator(f'#editorLayer #item_parent[data-id="{target["id"]}"]')
        parent.dblclick()
        _rendered_chart_details(parent, json.loads(target['chartData'])['chartOptions']['indexAxis'])
        snapshot = _outer_label_and_gap_geometry(parent)
        bar, label = snapshot['bar'], snapshot['label']
        orientations.add(bar['horizontal'])
        assert label['visible']
        bounds = label['bounds']
        assert all(math.isfinite(v) for v in bounds.values())
        assert bounds['width'] > 0 and bounds['height'] > 0
        axis, extent = ('x', 'width') if bar['horizontal'] else ('y', 'height')
        if bar[axis] < bar['base']:
            assert bounds[axis] + bounds[extent] <= bar[axis] + 1
        else:
            assert bounds[axis] >= bar[axis] - 1
    assert orientations == {False, True}


def test_imported_mekko_gap_category_width_is_rendered(authed_page, imported_core):
    """C36: source OLE11 полные ширины категорий666/82/868, не ширина маски разрыва."""
    page = authed_page
    _, payload = imported_core
    slide = payload['slides'][9]
    target, = [c for c in slide['items'] if c.get('chartType') == 'mekko']
    _show_imported_slide(page, slide)
    parent = page.locator(f'#editorLayer #item_parent[data-id="{target["id"]}"]')
    parent.dblclick()
    _rendered_chart_details(parent)
    parts = _outer_label_and_gap_geometry(parent)['parts']
    assert len(parts) == 3
    widths = [abs(p['endPixel'] - p['startPixel']) for p in parts]
    assert all(math.isfinite(w) and w > 0 for w in widths)
    assert [w / sum(widths) for w in widths] == pytest.approx(
        [666 / 1616, 82 / 1616, 868 / 1616], abs=1 / 1616,
    )


def test_imported_automatically_placed_label_preserves_color(authed_page, imported_core):
    """C38: source label135/shape256 autoPlaced, theme1 accent5=A02B93."""
    page = authed_page
    _, payload = imported_core
    slide = payload['slides'][2]
    target, = [c for c in slide['items'] if c.get('chartType') == 'bar']
    _show_imported_slide(page, slide)
    parent = page.locator(f'#editorLayer #item_parent[data-id="{target["id"]}"]')
    parent.dblclick()
    _rendered_chart_details(parent)
    actual = parent.locator('canvas').evaluate('''canvas=>{
        let f=canvas.parentElement[Object.keys(canvas.parentElement).find(k=>k.startsWith('__reactFiber$'))];
        for(let n=0;f&&n<15;n++,f=f.return)for(let h=f.memoizedState,i=0;h&&i<25;h=h.next,i++){
            const cc=h.memoizedState?.current?.editor?.chartController;
            if(!cc)continue;
            const dl=cc.currentChart.getDatasetMeta(2).data[1].$datalabels[0],m=dl.getModel();
            return {visible:dl.visible(),text:m.lines.join(''),color:m.color,size:m.font.size,
                bounds:dl.getHitbox(false).toBoundingRect()};
        }throw Error('Нет пассивного chart reference');
    }''')
    assert actual['visible'] and actual['text'] == '22'
    assert actual['color'] == 'rgb(160, 43, 147)'
    assert actual['size'] == pytest.approx(28)
    assert all(math.isfinite(v) for v in actual['bounds'].values())


_BAR_WIDTH_GEOMETRY_JS = """
        const ch=cc.currentChart;
        return {bars:ch.getDatasetMeta(0).data.map(b=>({x:b.x,y:b.y,width:b.width,
            height:b.height,horizontal:b.horizontal})),
            series:ch.data.datasets.map((d,i)=>ch.getDatasetMeta(i).data.map(b=>({
                x:b.x,y:b.y,width:b.width,height:b.height,horizontal:b.horizontal}))),
            parts:Object.values(ch.scales).find(s=>s.type==='mekkoscale')?.parts};
        """


def _bar_width_geometry(parent):
    return chart_controller_snapshot(parent.locator('canvas'), _BAR_WIDTH_GEOMETRY_JS)


@pytest.mark.parametrize('reloaded', [False, True], ids=['initial', 'reload'])
def test_imported_bar_widths_are_rendered(authed_page, imported_core, reloaded):
    """C48a: источник задаёт ширину и gap; 6 диаграмм, включая обе ориентации."""
    page = authed_page
    _, payload = imported_core
    if reloaded:
        page.reload(wait_until='domcontentloaded')
    count = 0
    for index, types in [(0, ('bar', '100percent', 'groupedBar')), (1, ('waterfall', 'waterfallDesc'))]:
        slide = payload['slides'][index]
        _show_imported_slide(page, slide)
        for target in [c for c in slide['items'] if c.get('chartType') in types]:
            count += 1
            parent = page.locator(f'#editorLayer #item_parent[data-id="{target["id"]}"]')
            parent.dblclick()
            _rendered_chart_details(parent, json.loads(target['chartData'])['chartOptions']['indexAxis'])
            geometry = _bar_width_geometry(parent)
            bars = geometry['bars']
            assert len(bars) == 3
            axis, width = ('y', 'height') if bars[0]['horizontal'] else ('x', 'width')
            step = abs(bars[1][axis] - bars[0][axis])
            expected = (0.7894736842105263 / 3 if target['chartType'] == 'groupedBar' else 5 / 9)
            assert step > 0
            for bar in bars:
                assert bar[width] == pytest.approx(step * expected, abs=1)
            if index == 0:
                # core chart1/2: overlap=100; chart3: clustered без наложения.
                # Четвёртый runtime-ряд служебный (подписи итогов), не исходные данные.
                source_series = geometry['series'][:3]
                assert len(source_series) == 3
                for category in range(3):
                    segments = sorted((row[category] for row in source_series), key=lambda b: b[axis])
                    if target['chartType'] == 'groupedBar':
                        for left, right in zip(segments, segments[1:]):
                            assert left[axis] + left[width] / 2 <= right[axis] - right[width] / 2 + 1
                    else:
                        assert [b[axis] for b in segments] == pytest.approx([segments[0][axis]] * 3, abs=1)
                        assert [b[width] for b in segments] == pytest.approx([segments[0][width]] * 3, abs=1)
    assert count == 6


def test_imported_mekko_independent_category_widths_are_rendered(authed_page, imported_core):
    """C48b: одинаковые значения категорий4/5 не отменяют заданные ширины120/300."""
    page = authed_page
    _, payload = imported_core
    slide = payload['slides'][9]
    targets = [c for c in slide['items'] if c.get('chartType') == 'mekkoNonPercent'
               and len(json.loads(c['chartData'])['dataLabels']) == 5]
    assert len(targets) == 3
    _show_imported_slide(page, slide)
    for target in targets:
        parent = page.locator(f'#editorLayer #item_parent[data-id="{target["id"]}"]')
        parent.dblclick()
        _rendered_chart_details(parent)
        parts = _bar_width_geometry(parent)['parts']
        assert len(parts) == 5
        widths = [abs(p['endPixel'] - p['startPixel']) for p in parts]
        assert all(w > 0 for w in widths)
        assert [w / sum(widths) for w in widths] == pytest.approx([.2, .3, .08, .12, .3])
        assert widths[4] / widths[3] == pytest.approx(2.5)


def test_imported_difference_arrows_render_at_source_bars(authed_page, imported_extended):
    """C11: extended23 interval31/32 привязаны к конкретным сегментам, не соседям."""
    page = authed_page
    _, payload = imported_extended
    slide = payload['slides'][22]
    target, = [c for c in slide['items'] if c.get('type') == 'chart' and c.get('chartType') != 'legend']
    _show_imported_slide(page, slide)
    parent = page.locator(f'#editorLayer #item_parent[data-id="{target["id"]}"]')
    parent.dblclick()
    _rendered_chart_details(parent)
    result = parent.locator('canvas').evaluate('''canvas=>{
        let f=canvas.parentElement[Object.keys(canvas.parentElement).find(k=>k.startsWith('__reactFiber$'))];
        for(let n=0;f&&n<15;n++,f=f.return)for(let h=f.memoizedState,i=0;h&&i<25;h=h.next,i++){
            const cc=h.memoizedState?.current?.editor?.chartController;
            if(!cc)continue;
            const ch=cc.currentChart;
            return {arrows:ch.$annotations.visibleElements.filter(e=>e.options.type==='diffArrow'&&e.options.isVertical)
                .map(e=>({from:e.options.from,to:e.options.to,points:e.linePoints.map(p=>({x:p.x,y:p.y}))})),
                bars:ch.data.datasets.map((d,i)=>ch.getDatasetMeta(i).data.map(b=>({x:b.x,y:b.y,width:b.width})))};
        }throw Error('Нет пассивного chart reference');
    }''')
    arrows = result['arrows']
    assert {(a['from']['index'], a['from']['datasetIndex']) for a in arrows} == {(4, 1), (5, 2)}
    assert len(arrows) == 2
    for arrow in arrows:
        assert (arrow['to']['index'], arrow['to']['datasetIndex']) == (4, 0)
        assert len(arrow['points']) == 4
        assert all(math.isfinite(p[k]) for p in arrow['points'] for k in ('x', 'y'))
        for key, endpoint in [('from', arrow['points'][0]), ('to', arrow['points'][-1])]:
            anchor = arrow[key]
            bar = result['bars'][anchor['datasetIndex']][anchor['index']]
            assert endpoint['y'] == pytest.approx(bar['y'], abs=1)
            assert bar['x'] - bar['width'] / 2 - 1 <= endpoint['x'] <= bar['x'] + bar['width'] / 2 + 1


@pytest.mark.xfail(strict=True, raises=HoverValueMissing, reason='BUG-27674-HOVER-VALUE-MISSING')
def test_imported_chart_hover_displays_value(authed_page, imported_core):
    """W-FT07b: обычное наведение показывает значение, не только active segment."""
    page = authed_page
    _, payload = imported_core
    slide = payload['slides'][2]
    target, = [c for c in slide['items'] if c.get('chartType') == 'groupedBar']
    assert json.loads(target['chartData'])['datasets'][0]['values'][0] == 2.3
    _show_imported_slide(page, slide)
    parent = page.locator(f'#editorLayer #item_parent[data-id="{target["id"]}"]')
    parent.dblclick()
    canvas = parent.locator('canvas')
    read = '''canvas=>{
        let f=canvas.parentElement[Object.keys(canvas.parentElement).find(k=>k.startsWith('__reactFiber$'))];
        for(let n=0;f&&n<15;n++,f=f.return)for(let h=f.memoizedState,i=0;h&&i<25;h=h.next,i++){
            const cc=h.memoizedState?.current?.editor?.chartController;
            if(!cc)continue;
            const ch=cc.currentChart,b=ch.getDatasetMeta(0).data[0],r=canvas.getBoundingClientRect();
            const horizontal=ch.options.indexAxis==='y';
            return {x:r.x+(horizontal?(b.x+b.base)/2:b.x)*r.width/ch.width,
                y:r.y+(horizontal?b.y:(b.y+b.base)/2)*r.height/ch.height,
                active:ch.getActiveElements().some(e=>e.datasetIndex===0&&e.index===0),
                opacity:ch.tooltip?.opacity??0,
                text:(ch.tooltip?.body??[]).flatMap(b=>b.lines).join(' ')};
        }throw Error('Нет пассивного chart reference');
    }'''
    deadline = time.monotonic() + 10
    previous = None
    while True:
        current = canvas.evaluate(read)
        if previous and all(math.isfinite(current[k]) and abs(current[k]-previous[k]) < 0.1
                            for k in ('x', 'y')):
            break
        assert time.monotonic() < deadline, 'Геометрия столбца не стабилизировалась'
        previous = current
        page.wait_for_timeout(100)
    page.mouse.move(current['x'], current['y'], steps=5)
    deadline = time.monotonic() + 3
    while True:
        current = canvas.evaluate(read)
        if not current['active']:
            # Вход в редактор диаграммы может изменить масштаб контейнера.
            # Повторяем реальное наведение, не выставляем active через SDK.
            page.mouse.move(current['x'], current['y'], steps=3)
        dom_text = ' '.join(page.locator('[role="tooltip"]:visible').all_text_contents())
        visible_text = (current['text'] if current['opacity'] > 0 else '') + ' ' + dom_text
        if re.search(r'(?<!\d)2[,.]3(?!\d)', visible_text):
            break
        if time.monotonic() >= deadline:
            assert current['active'], 'Наведение не достигло целевого сегмента'
            raise HoverValueMissing('ФТ.7: сегмент под курсором, но значение 2.3 не показано в подсказке')
        page.wait_for_timeout(100)


def test_imported_waterfall_horizontal_arrows_preserve_labels(authed_page, imported_extended):
    """W-WF07a/b: extended25 OLE25 gibbet33–36, включая несоседние столбцы."""
    page = authed_page
    _, payload = imported_extended
    slide = payload['slides'][24]
    target, = [c for c in slide['items'] if c.get('chartType') == 'waterfall']
    _show_imported_slide(page, slide)
    parent = page.locator(f'#editorLayer #item_parent[data-id="{target["id"]}"]')
    parent.dblclick()
    _rendered_chart_details(parent)
    arrows = parent.locator('canvas').evaluate('''canvas=>{
        let f=canvas.parentElement[Object.keys(canvas.parentElement).find(k=>k.startsWith('__reactFiber$'))];
        for(let n=0;f&&n<15;n++,f=f.return)for(let h=f.memoizedState,i=0;h&&i<25;h=h.next,i++){
            const cc=h.memoizedState?.current?.editor?.chartController;
            if(!cc)continue;
            return cc.currentChart.$annotations.visibleElements
                .filter(e=>e.options.type==='diffArrow'&&!e.options.isVertical)
                .map(e=>({from:e.options.from.index,to:e.options.to.index,
                    text:e.options.label.content.join(''),display:e.options.label.display,
                    points:e.linePoints.map(p=>({x:p.x,y:p.y}))}));
        }throw Error('Нет пассивного chart reference');
    }''')
    # Независимый oracle: исходные CVariableSource47/73/65/56 из OLE25.
    expected = {(0, 3): '+97,4%', (0, 1): '+31,9%',
                (1, 2): '+49,7%', (2, 3): '+0,0%'}
    assert len(arrows) == len(expected)
    assert {(a['from'], a['to']): a['text'] for a in arrows} == expected
    for arrow in arrows:
        assert arrow['display'] is True
        points = arrow['points']
        assert len(points) == 4
        assert all(math.isfinite(p[k]) for p in points for k in ('x', 'y'))
        assert points[0]['x'] < points[-1]['x']
        assert points[0]['x'] == pytest.approx(points[1]['x'], abs=1)
        assert points[1]['y'] == pytest.approx(points[2]['y'], abs=1)
        assert points[2]['x'] == pytest.approx(points[3]['x'], abs=1)


def test_imported_line_area_category_text_is_rendered(authed_page, imported_core):
    """C41: исходные OLE8 charts7–14; годы проверяются у каждой из восьми диаграмм."""
    page = authed_page
    _, payload = imported_core
    slide = payload['slides'][6]
    lines = sorted([c for c in slide['items'] if c.get('chartType') == 'line'], key=lambda c: c['left'])
    areas = [c for c in slide['items'] if c.get('chartType') == 'area']
    assert len(lines) == 6 and len(areas) == 2
    cases = [(c, 6 if i < 4 else 3) for i, c in enumerate(lines)] + [(c, 3) for c in areas]
    _show_imported_slide(page, slide)
    for target, count in cases:
        parent = page.locator(f'#editorLayer #item_parent[data-id="{target["id"]}"]')
        parent.dblclick()
        result = _rendered_chart_details(parent)
        assert [''.join(label['label']) for label in result['labels']] == [str(2024 + i) for i in range(count)]


def test_imported_composite_uses_rendered_secondary_axis(authed_page, imported_core):
    """C33: line Ряд1 на правой y2, bar Ряд2/3 на левой y; не только persisted binding."""
    page = authed_page
    _, payload = imported_core
    slide = payload['slides'][4]
    target, = [c for c in slide['items'] if c.get('chartType') == 'compositeBar']
    _show_imported_slide(page, slide)
    parent = page.locator(f'#editorLayer #item_parent[data-id="{target["id"]}"]')
    parent.dblclick()
    _rendered_chart_details(parent)
    result = parent.locator('canvas').evaluate('''canvas=>{
        let f=canvas.parentElement[Object.keys(canvas.parentElement).find(k=>k.startsWith('__reactFiber$'))];
        for(let n=0;f&&n<15;n++,f=f.return)for(let h=f.memoizedState,i=0;h&&i<25;h=h.next,i++){
            const cc=h.memoizedState?.current?.editor?.chartController;
            if(!cc)continue;
            const ch=cc.currentChart;
            return {axes:['y','y2'].map(id=>({id,display:ch.scales[id].options.display,
                position:ch.scales[id].options.position,min:ch.scales[id].min,max:ch.scales[id].max})),
                series:ch.data.datasets.map((d,i)=>({origin:d.origin,type:ch.getDatasetMeta(i).type,
                    axis:ch.getDatasetMeta(i).vScale.id,ys:ch.getDatasetMeta(i).data.map(b=>b.y),
                    bases:ch.getDatasetMeta(i).data.map(b=>b.base)})),
                secondaryPixels:[3.5,5.3,4.1].map(v=>ch.scales.y2.getPixelForValue(v)),
                primaryPixels:[[5.1,3.9,7.2],[14.9,21.8,35.1]].map(vs=>vs.map(v=>ch.scales.y.getPixelForValue(v))),
                primaryZero:ch.scales.y.getPixelForValue(0),
                primaryTotals:[20,25.7,42.3].map(v=>ch.scales.y.getPixelForValue(v))};
        }throw Error('Нет пассивного chart reference');
    }''')
    axes = {a['id']: a for a in result['axes']}
    assert axes['y']['display'] and axes['y']['position'] == 'left'
    assert axes['y']['min'] <= 3.9 and axes['y']['max'] >= 35.1
    assert axes['y2']['display'] and axes['y2']['position'] == 'right'
    assert axes['y2']['min'] <= 3.5 and axes['y2']['max'] >= 5.3
    rows = {s['origin']['datasetIndex']: s for s in result['series'] if not s['origin'].get('isSystem')}
    assert set(rows) == {0, 1, 2}
    assert rows[0]['type'] == 'line' and rows[0]['axis'] == 'y2'
    assert rows[0]['ys'] == pytest.approx(result['secondaryPixels'], abs=1)
    for index in (1, 2):
        assert rows[index]['type'] == 'bar' and rows[index]['axis'] == 'y'
        assert all(math.isfinite(y) for y in rows[index]['ys'])
        lengths = [abs(y - base) for y, base in zip(rows[index]['ys'], rows[index]['bases'], strict=True)]
        expected_lengths = [abs(y - result['primaryZero']) for y in result['primaryPixels'][index - 1]]
        assert lengths == pytest.approx(expected_lengths, abs=1)
    # Исходный chart24.xml: grouping=stacked; сравниваем весь составной столбец.
    for point_index, total in enumerate(result['primaryTotals']):
        ends = [rows[i][key][point_index] for i in (1, 2) for key in ('ys', 'bases')]
        assert [min(ends), max(ends)] == pytest.approx(sorted([result['primaryZero'], total]), abs=1)


def test_imported_custom_axis_style_is_rendered(authed_page, imported_extended):
    """C13: OLE42 axis1088 accent2, axis734 weight24; без pixel-perfect всей оси."""
    page = authed_page
    _, payload = imported_extended
    slide = payload['slides'][42]
    charts = [c for c in slide['items'] if c.get('type') == 'chart' and c.get('chartType') != 'legend']
    colored, = [c for c in charts if 1200 < c['left'] < 1300 and 50 < c['top'] < 200]
    weighted, = [c for c in charts if 500 < c['left'] < 800 and 500 < c['top'] < 800]
    _show_imported_slide(page, slide)
    for target, expected_color, expected_width in [(colored, 'rgb(233, 113, 50)', None), (weighted, None, 4)]:
        parent = page.locator(f'#editorLayer #item_parent[data-id="{target["id"]}"]')
        parent.dblclick()
        _rendered_chart_details(parent)
        axes = parent.locator('canvas').evaluate('''canvas=>{
            let f=canvas.parentElement[Object.keys(canvas.parentElement).find(k=>k.startsWith('__reactFiber$'))];
            for(let n=0;f&&n<15;n++,f=f.return)for(let h=f.memoizedState,i=0;h&&i<25;h=h.next,i++){
                const cc=h.memoizedState?.current?.editor?.chartController;
                if(!cc)continue;
                return cc.currentChart.$annotations.visibleElements.filter(e=>e.options.type==='axis')
                    .map(e=>({color:e.options.borderColor,width:e.options.borderWidth}));
            }throw Error('Нет пассивного chart reference');
        }''')
        axis, = axes
        if expected_color:
            assert axis['color'] == expected_color
        if expected_width:
            # Зафиксированная конвертация веса24→3pt→4; не утверждение физического масштаба PPT.
            assert axis['width'] == pytest.approx(expected_width)


@pytest.mark.parametrize('row', range(4), ids=['vertical-up', 'horizontal-left', 'horizontal-right', 'vertical-down'])
def test_imported_difference_label_positions_remain_distinct(authed_page, imported_extended, row):
    """C45: 20 исходных позиций; стороны из text/cxnSp slide63.xml, не из SDK."""
    page = authed_page
    _, payload = imported_extended
    slide = payload['slides'][62]
    charts = sorted([c for c in slide['items'] if c.get('type') == 'chart' and c.get('chartType') != 'legend'],
                    key=lambda c: (c['top'], c['left']))
    assert len(charts) == 20
    _show_imported_slide(page, slide)
    results = []
    for target in sorted(charts[row*5:row*5+5], key=lambda c: c['left']):
        parent = page.locator(f'#editorLayer #item_parent[data-id="{target["id"]}"]')
        parent.dblclick()
        _rendered_chart_details(parent, json.loads(target['chartData'])['chartOptions']['indexAxis'])
        actual = parent.locator('canvas').evaluate('''canvas=>{
            let f=canvas.parentElement[Object.keys(canvas.parentElement).find(k=>k.startsWith('__reactFiber$'))];
            for(let n=0;f&&n<15;n++,f=f.return)for(let h=f.memoizedState,i=0;h&&i<25;h=h.next,i++){
                const cc=h.memoizedState?.current?.editor?.chartController;
                if(!cc)continue;
                const es=cc.currentChart.$annotations.visibleElements.filter(e=>e.options.type==='diffArrow');
                if(es.length!==1)throw Error('Неоднозначная стрелка');
                const e=es[0];return {points:e.linePoints.map(p=>({x:p.x,y:p.y})),
                    label:{x:e.label.centerX,y:e.label.centerY,width:e.label.width,height:e.label.height}};
            }throw Error('Нет пассивного chart reference');
        }''')
        p, q = actual['points'][1:3]
        axis, other = ('y', 'x') if row in (0, 3) else ('x', 'y')
        low, high = sorted((p[axis], q[axis]))
        assert high > low
        label = actual['label']
        results.append((label[axis], low, high, label[other] - p[other]))
    along, low, high, across = results[0]
    assert along == pytest.approx((low + high) / 2, abs=1) and abs(across) <= 1
    signs = []
    for index in (1, 3):
        along, low, high, across = results[index]
        assert along < low or along > high
        assert abs(across) <= 1
        signs.append(-1 if along < low else 1)
    assert signs[0] == -signs[1]
    # PPTX: вертикальные ряды col1 выше, col3 ниже; горизонтальные наоборот.
    assert signs == ([-1, 1] if row in (0, 3) else [1, -1])
    offsets = []
    for index in (2, 4):
        along, low, high, across = results[index]
        assert along == pytest.approx((low + high) / 2, abs=1)
        assert abs(across) > 1
        offsets.append(across)
    assert offsets[0] * offsets[1] < 0
    # PPTX col2 справа/ниже основной линии, col4 слева/выше для всех рядов.
    assert offsets[0] > 0 and offsets[1] < 0


_DIFFERENCE_ARROW_SNAPSHOT_JS = """
        const ch=cc.currentChart,els=ch.$annotations.elements.filter(e=>e.options.type==='diffArrow');
        if(els.length!==1)throw Error('Неоднозначная стрелка разницы');
        const l=els[0].label,r=ch.canvas.getBoundingClientRect();
        return {x:r.x+l.centerX*r.width/ch.width,y:r.y+l.centerY*r.height/ch.height,
                type:cc.currentChartData.diffArrows[0].labelType};
        """


def _difference_arrow_snapshot(parent):
    return chart_controller_snapshot(parent.locator('.selected_item'), _DIFFERENCE_ARROW_SNAPSHOT_JS)


def test_imported_absolute_mekko_difference_types_persist(
    authed_page, api_client, auth_token, ui_base_url, imported_extended,
):
    """C52: все четыре типа существующей стрелки absolute Mekko, save/reload каждого."""
    page = authed_page
    pid, payload = imported_extended
    slide = payload['slides'][56]
    candidates = []
    for chart in slide['items']:
        if chart.get('chartType') != 'mekkoNonPercent':
            continue
        arrows = json.loads(chart['chartData']).get('diffArrows', [])
        if (len(arrows) == 1 and arrows[0]['from'].get('index') == 0
                and arrows[0]['from'].get('datasetIndex') == 0
                and arrows[0]['to'].get('index') == 1
                and arrows[0]['to'].get('datasetIndex') == 1):
            candidates.append(chart)
    assert len(candidates) == 1
    target = candidates[0]
    names = ['Абсолютное значение', '%', 'Абсолютное значение (%)', '% (Абсолютное значение)']
    for type_id in [0, 2, 3, 1]:
        _show_imported_slide(page, slide)
        parent = page.locator(f'#editorLayer #item_parent[data-id="{target["id"]}"]')
        parent.dblclick()
        expect(parent.locator('.selected_item')).to_have_count(1)
        point = _difference_arrow_snapshot(parent)
        page.mouse.move(point['x'], point['y'])
        page.mouse.down()
        page.evaluate('()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))')
        page.mouse.up()
        choice = page.locator('.menu-option_name:visible').filter(has_text=re.compile('^' + re.escape(names[point['type']]) + '$'))
        expect(choice).to_have_count(1)
        choice.click()
        option = page.locator('.menu-option_name:visible').filter(has_text=re.compile('^' + re.escape(names[type_id]) + '$'))
        expect(option).to_have_count(1)
        option.click()
        deadline = time.monotonic() + 5
        while _difference_arrow_snapshot(parent)['type'] != type_id and time.monotonic() < deadline:
            page.wait_for_timeout(50)
        assert _difference_arrow_snapshot(parent)['type'] == type_id
        saved = _save_and_reopen_import(page, api_client, auth_token, ui_base_url, pid)
        item = next(c for c in saved['slides'][56]['items'] if c['id'] == target['id'])
        assert json.loads(item['chartData'])['diffArrows'][0]['labelType'] == type_id


_WATERFALL_CONNECTOR_SNAPSHOT_JS = """
        const ch=cc.currentChart;
        return {values:cc.currentChartData.datasets[0].values,animation:ch.options.animation!==false,
            bars:ch.getDatasetMeta(0).data.map(b=>({x:b.x,y:b.y,base:b.base,width:b.width,raw:b.$context?.raw})),
            lines:ch.$annotations.elements.filter(e=>e.options.type==='barConnector'&&e.options.display)
                .map(e=>({x:e.x,y:e.y,x2:e.x2,y2:e.y2,skip:e.skip,
                    rendered:ch.$annotations.visibleElements?.includes(e),
                    from:e.options.from.index,to:e.options.to.index}))};
        """


def _waterfall_connector_snapshot(parent):
    return chart_controller_snapshot(parent.locator('canvas'), _WATERFALL_CONNECTOR_SNAPSHOT_JS)


@pytest.mark.xfail(strict=True, raises=WaterfallConnectorDuplicated,
                   reason='BUG-27674-WATERFALL-CONNECTOR-DUPLICATED')
def test_imported_waterfall_preserves_source_connector_count(authed_page, imported_core):
    """W-WF02a: OLE3 chart7, connector609/612:0→1 и connector586:1→2."""
    page = authed_page
    _, payload = imported_core
    slide = payload['slides'][1]
    target, = [c for c in slide['items'] if c.get('chartType') == 'waterfall']
    _show_imported_slide(page, slide)
    parent = page.locator(f'#editorLayer #item_parent[data-id="{target["id"]}"]')
    parent.click()
    page.get_by_text('Данные', exact=True).click()
    snapshot = _settled_waterfall_connectors(page, parent)
    _assert_waterfall_connectors_touch_bars(snapshot)
    pairs = sorted((line['from'], line['to']) for line in snapshot['lines'])
    geometry = [(line['x'], line['y'], line['x2'], line['y2']) for line in snapshot['lines']]
    if pairs == [(0, 1), (0, 1), (0, 1), (1, 2)] and len(set(geometry)) == 3:
        raise WaterfallConnectorDuplicated('Три исходные линии стали четырьмя: совпадающая 0→1 добавлена дважды')
    assert pairs == [(0, 1), (0, 1), (1, 2)]


def _settled_waterfall_connectors(page, parent):
    previous, stable = None, 0
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        snapshot = _waterfall_connector_snapshot(parent)
        encoded = json.dumps(snapshot, sort_keys=True)
        stable = stable + 1 if encoded == previous and not snapshot['animation'] else 0
        if stable >= 2:
            return snapshot
        previous = encoded
        page.wait_for_timeout(100)
    raise AssertionError('Геометрия соединителей не стабилизировалась')


def _assert_waterfall_connectors_touch_bars(snapshot):
    assert snapshot['lines'], 'Видимые соединители не должны исчезнуть'
    for line in snapshot['lines']:
        assert line['rendered'] and not line['skip'], line
        assert all(isinstance(line[k], (int, float)) and math.isfinite(line[k])
                   for k in ['x', 'y', 'x2', 'y2']), line
        for index, x, y in [(line['from'], line['x'], line['y']), (line['to'], line['x2'], line['y2'])]:
            bar = snapshot['bars'][index]
            assert abs(abs(x - bar['x']) - bar['width'] / 2) <= 1
            assert min(bar['y'], bar['base']) - 1 <= y <= max(bar['y'], bar['base']) + 1


@pytest.mark.parametrize('replacement', [
    pytest.param(0, marks=pytest.mark.xfail(
        strict=True, raises=ZeroWaterfallScaleInvalid,
        reason='BUG-27674-ZERO-WATERFALL-SCALE')),
    -5,
], ids=['zero', 'negative-total'])
def test_imported_waterfall_connectors_follow_zero_and_sign_change(
    authed_page, api_client, auth_token, ui_base_url, imported_core, replacement,
):
    """C23: пользовательский ввод; соединители остаются на границах соответствующих баров."""
    page = authed_page
    pid, payload = imported_core
    slide = payload['slides'][1]
    target, = [c for c in slide['items'] if c.get('chartType') == 'waterfall']
    _show_imported_slide(page, slide)
    parent = page.locator(f'#editorLayer #item_parent[data-id="{target["id"]}"]')
    parent.click()
    page.get_by_text('Данные', exact=True).click()
    initial = _settled_waterfall_connectors(page, parent)
    _assert_waterfall_connectors_touch_bars(initial)
    initial_connections = sorted((line['from'], line['to']) for line in initial['lines'])
    cell = page.get_by_role('cell').and_(page.locator('[data-x="2"][data-y="1"]'))
    expect(cell).to_have_text('3')
    cell.dblclick()
    page.keyboard.press('ControlOrMeta+A')
    page.keyboard.insert_text(str(replacement))
    page.keyboard.press('Enter')
    expect(cell).to_have_text(str(replacement))
    deadline = time.monotonic() + 10
    while _waterfall_connector_snapshot(parent)['values'][1] != replacement and time.monotonic() < deadline:
        page.wait_for_timeout(50)
    snapshot = _settled_waterfall_connectors(page, parent)
    assert snapshot['values'] == [4, replacement, 'e']
    if replacement == 0 and any(
        line.get('skip') and not line.get('rendered')
        and any(not isinstance(line[k], (int, float)) or not math.isfinite(line[k])
                for k in ['x', 'y', 'x2', 'y2'])
        for line in snapshot['lines']
    ):
        raise ZeroWaterfallScaleInvalid('При [4, 0, e] соединители имеют нечисловые координаты')
    _assert_waterfall_connectors_touch_bars(snapshot)
    assert sorted((line['from'], line['to']) for line in snapshot['lines']) == initial_connections
    saved = _save_and_reopen_import(page, api_client, auth_token, ui_base_url, pid)
    item = next(c for c in saved['slides'][1]['items'] if c['id'] == target['id'])
    assert json.loads(item['chartData'])['datasets'][0]['values'] == [4, replacement, 'e']
    _show_imported_slide(page, saved['slides'][1])
    expect(parent).to_be_visible()
    parent.dblclick()
    reopened = _settled_waterfall_connectors(page, parent)
    assert reopened['values'] == [4, replacement, 'e']
    _assert_waterfall_connectors_touch_bars(reopened)
    assert sorted((line['from'], line['to']) for line in reopened['lines']) == initial_connections


_DIFFERENCE_RENDER_SNAPSHOT_JS = """
        const ch=cc.currentChart,a=ch.$annotations.elements.filter(e=>e.options.type==='diffArrow');
        if(a.length!==1)throw Error('Неоднозначная стрелка');
        const l=a[0].label;
        return {width:ch.width,height:ch.height,animation:ch.options.animation!==false,
            values:cc.currentChartData.datasets.map(d=>d.values),label:cc.currentChartData.diffArrows[0].label,
            labelBounds:{x:l.centerX-l.width/2,y:l.centerY-l.height/2,width:l.width,height:l.height},
            bars:ch.data.datasets.flatMap((d,i)=>ch.getDatasetMeta(i).data.map(b=>({
                x:b.x,y:b.y,base:b.base,width:b.width,height:b.height}))) };
        """


def _difference_render_snapshot(parent):
    return chart_controller_snapshot(parent.locator('canvas'), _DIFFERENCE_RENDER_SNAPSHOT_JS)


def test_imported_zero_difference_with_shifted_label_does_not_crop(
    authed_page, api_client, auth_token, ui_base_url, imported_extended,
):
    """C53: source chart9/slide63 с ручным over; высоты4.1 и31 уравниваются черезUI."""
    page = authed_page
    pid, payload = imported_extended
    slide = payload['slides'][62]
    charts = [c for c in slide['items'] if c.get('type') == 'chart' and c.get('chartType') != 'legend']
    assert len(charts) == 20
    first_row = sorted(charts, key=lambda c: (c['top'], c['left']))[:5]
    target = sorted(first_row, key=lambda c: c['left'])[2]
    arrow, = json.loads(target['chartData'])['diffArrows']
    assert {(arrow[k]['index'], arrow[k]['datasetIndex']) for k in ['from', 'to']} == {(2, 0), (1, 2)}
    assert arrow['label']['align'] == 'over'
    _show_imported_slide(page, slide)
    parent = page.locator(f'#editorLayer #item_parent[data-id="{target["id"]}"]')
    parent.click()
    page.get_by_text('Данные', exact=True).click()
    cell = page.get_by_role('cell').and_(page.locator('[data-x="3"][data-y="1"]'))
    expect(cell).to_have_text('4.1')
    cell.dblclick()
    page.keyboard.press('ControlOrMeta+A')
    page.keyboard.insert_text('31')
    page.keyboard.press('Enter')
    expect(cell).to_have_text('31')
    previous = None
    stable = 0
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        snapshot = _difference_render_snapshot(parent)
        encoded = json.dumps(snapshot, sort_keys=True)
        stable = stable + 1 if encoded == previous and not snapshot['animation'] else 0
        if stable >= 2:
            break
        previous = encoded
        page.wait_for_timeout(100)
    assert stable >= 2
    assert snapshot['values'][0][2] == 31
    assert snapshot['values'][0][2] == sum(d[1] for d in snapshot['values'])
    assert snapshot['label']['align'] == 'over'
    assert snapshot['bars']
    for bar in snapshot['bars']:
        assert all(math.isfinite(v) for v in bar.values()), bar
        assert -1 <= bar['x'] - bar['width'] / 2 <= snapshot['width'] + 1
        assert bar['x'] + bar['width'] / 2 <= snapshot['width'] + 1
        assert -1 <= min(bar['y'], bar['base']) <= max(bar['y'], bar['base']) <= snapshot['height'] + 1
    bounds = snapshot['labelBounds']
    assert all(math.isfinite(v) for v in bounds.values())
    assert bounds['x'] >= -1 and bounds['y'] >= -1
    assert bounds['x'] + bounds['width'] <= snapshot['width'] + 1
    assert bounds['y'] + bounds['height'] <= snapshot['height'] + 1
    saved = _save_and_reopen_import(page, api_client, auth_token, ui_base_url, pid)
    item = next(c for c in saved['slides'][62]['items'] if c['id'] == target['id'])
    data = json.loads(item['chartData'])
    assert data['datasets'][0]['values'][2] == 31
    assert data['diffArrows'][0]['label']['align'] == 'over'
    _show_imported_slide(page, saved['slides'][62])
    expect(parent).to_be_visible()


def test_imported_leader_lines_remain_inside_canvas_during_mount(authed_page, imported_core):
    page = authed_page
    _, payload = imported_core
    slide = payload['slides'][0]
    target, = [c for c in slide['items'] if c.get('chartType') == 'bar']
    _show_imported_slide(page, payload['slides'][1])
    selector = f'#editorLayer #item_parent[data-id="{target["id"]}"] canvas'
    expression = '''(async()=>{
      const frames=[],start=performance.now();let mounted=null;
      while(performance.now()-start<8000){
        await new Promise(requestAnimationFrame);
        const element=document.querySelector(SELECTOR)?.parentElement;
        if(!element)continue;
        let f=element[Object.keys(element).find(k=>k.startsWith('__reactFiber$'))],ch;
        for(let n=0;f&&n<15&&!ch;n++,f=f.return)for(let h=f.memoizedState,i=0;h&&i<25;h=h.next,i++){
          ch=h.memoizedState?.current?.editor?.chartController?.currentChart;
          if(ch)break;
        }
        if(!ch)continue;
        if(mounted===null)mounted=performance.now();
        const lines=(ch.$annotations?.elements||[]).filter(e=>e.options.type==='segmentLegend'&&e.options.drawLine&&e.options.display!==false)
          .map(e=>({x:e.x,y:e.y,x2:e.x2,y2:e.y2,calloutX:e.options.calloutSegmentX,calloutY:e.options.calloutSegmentY}));
        frames.push({width:ch.width,height:ch.height,animation:ch.options.animation!==false,lines});
        if(performance.now()-mounted>2000&&ch.options.animation===false)break;
      }return frames;
    })()'''.replace('SELECTOR', json.dumps(selector))
    cdp = page.context.new_cdp_session(page)
    promise_id = None
    try:
        pending = cdp.send('Runtime.evaluate', {'expression':expression,'awaitPromise':False,'returnByValue':False})
        assert 'exceptionDetails' not in pending, pending
        promise_id = pending['result']['objectId']
        _show_imported_slide(page, slide)
        resolved = cdp.send('Runtime.awaitPromise', {'promiseObjectId':promise_id,'returnByValue':True})
        assert 'exceptionDetails' not in resolved, resolved
        frames = resolved['result']['value']
    finally:
        if promise_id:
            cdp.send('Runtime.releaseObject', {'objectId':promise_id})
        cdp.detach()
    assert frames
    print('ANIMATION_SUMMARY', {'frames':len(frames),'animated':sum(f['animation'] for f in frames),'with_lines':sum(bool(f['lines']) for f in frames)},flush=True)
    assert any(f['animation'] for f in frames), 'Начало анимации не наблюдалось'
    assert frames[-1]['animation'] is False, 'Анимация не завершилась'
    assert any(f['lines'] for f in frames), 'Нет линии выноса: проверка пуста'
    for frame in frames:
        for line in frame['lines']:
            assert all(isinstance(v,(int,float)) and math.isfinite(v) for v in line.values())
            assert all(-1 <= line[k] <= frame['width']+1 for k in ['x','x2','calloutX']), line
            assert all(-1 <= line[k] <= frame['height']+1 for k in ['y','y2','calloutY']), line


_MEKKO_AXIS_SNAPSHOT_JS = """
                const chart = cc.currentChart;
                const axis = chart.options.indexAxis || 'x';
                const scale = chart.scales[axis], label = scale._labelItems?.[0];
                if (!label) return {types:Array.from(chart.options.scales[axis].labelsTypes || []), ready:false};
                const sizes = scale._labelSizes;
                const x = label.options.textAlign === 'center' ? 0 : -sizes.widths[0] / 2;
                const y = sizes.heights[0] / 2 - label.font.lineHeight / 2 + label.textOffset;
                const rotation = label.options.rotation || 0;
                const [ax, ay] = label.options.translation;
                const rect = chart.canvas.getBoundingClientRect();
                const selection = cc.contextMenuController.selectionController.selection;
                return {
                    ready: true,
                    selected: selection?.getItems?.().map(v => v.item.index) || [],
                    selectionTypes: selection?.getItems?.().map(v => v.type) || [],
                    types: Array.from(chart.options.scales[axis].labelsTypes || []),
                    ticks: scale.ticks.map(t => Array.isArray(t.label) ? t.label.join(String.fromCharCode(10)) : String(t.label)),
                    rotations: scale._labelItems.map(l => l.options.rotation || 0),
                    x: rect.x + (ax + x*Math.cos(rotation) - y*Math.sin(rotation))*rect.width/chart.width,
                    y: rect.y + (ax + x*Math.sin(rotation) + y*Math.cos(rotation))*rect.height/chart.height,
                };
        """


def _mekko_axis_snapshot(parent):
    return chart_controller_snapshot(parent.locator('.selected_item'), _MEKKO_AXIS_SNAPSHOT_JS,
        message='Недоступна пассивная геометрия редактируемой диаграммы')


@pytest.mark.parametrize('click_count', [1, 2], ids=['category-axis', 'single-category'])
def test_imported_chart_category_can_be_selected_by_label(
    authed_page, imported_core, click_count,
):
    """ФТ.7: выбор подписей оси и отдельной категории пользовательским кликом."""
    _, payload = imported_core
    slide = payload['slides'][2]
    chart, = [c for c in slide['items'] if c.get('chartType') == 'groupedBar']
    _show_imported_slide(authed_page, slide)
    parent = authed_page.locator(f'#editorLayer #item_parent[data-id="{chart["id"]}"]')
    expect(parent).to_be_visible()
    parent.dblclick()
    expect(parent.locator('.selected_item')).to_have_count(1)
    point = _wait_imported_point_stable(
        authed_page, lambda: _mekko_axis_snapshot(parent),
    )
    for step in range(click_count):
        # Повторный клик в ту же точку, без движения курсора между нажатиями.
        authed_page.mouse.click(point['x'], point['y'])
        expected = [0, 1, 2] if step == 0 else [0]
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            authed_page.evaluate('()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))')
            snapshot = _mekko_axis_snapshot(parent)
            if snapshot['selected'] == expected and snapshot['selectionTypes'] == ['scale'] * len(expected):
                break
        assert snapshot['selected'] == expected
        assert snapshot['selectionTypes'] == ['scale'] * len(expected)
    snapshot = _mekko_axis_snapshot(parent)
    expected = [0, 1, 2] if click_count == 1 else [0]
    assert snapshot['selected'] == expected
    assert snapshot['selectionTypes'] == ['scale'] * len(expected)


@pytest.mark.xfail(strict=True, raises=VerticalCategoryRotationLost,
                   reason='BUG-27674-CATEGORY-ROTATION-LOST')
def test_imported_vertical_category_keeps_source_orientation(authed_page, imported_core):
    """OOXML slide12/shape5: vert270, OLE13 label1734 — категория 2026."""
    page = authed_page
    _, payload = imported_core
    slide = payload['slides'][11]
    charts = [c for c in slide['items'] if c.get('chartType') == 'bar' and c['left'] < 100]
    assert len(charts) == 1
    _show_imported_slide(page, slide)
    parent = page.locator(f'#editorLayer #item_parent[data-id="{charts[0]["id"]}"]')
    expect(parent).to_be_visible()
    parent.dblclick()
    expect(parent.locator('.selected_item')).to_have_count(1)
    snapshot = _mekko_axis_snapshot(parent)
    assert snapshot['ticks'].count('2026') == 1
    rotation = snapshot['rotations'][snapshot['ticks'].index('2026')]
    if math.degrees(rotation) % 360 == pytest.approx(0):
        raise VerticalCategoryRotationLost('Категория 2026: 0 градусов вместо исходных 270')
    assert math.degrees(rotation) % 360 == pytest.approx(270)


@pytest.mark.xfail(strict=True, raises=CategoryOrderReversedTwice,
                   reason='BUG-27674-CATEGORY-DOUBLE-REVERSE')
def test_imported_reversed_categories_render_in_source_order(authed_page, imported_core):
    """C21: OLE5 charts24/25, исходный порядок 2026→2025→2024 уже развёрнут."""
    page = authed_page
    _, payload = imported_core
    slide = payload['slides'][3]
    charts = [c for c in slide['items'] if c.get('chartType') == 'bar' and c['top'] > 500]
    assert len(charts) == 2
    _show_imported_slide(page, slide)
    observed = []
    for chart in charts:
        parent = page.locator(f'#editorLayer #item_parent[data-id="{chart["id"]}"]')
        expect(parent).to_be_visible()
        parent.dblclick()
        expect(parent.locator('.selected_item')).to_have_count(1)
        observed.append(_mekko_axis_snapshot(parent)['ticks'])
        page.locator('#editorLayer').click(position={'x': 15, 'y': 15})
    if observed == [['2024', '2025', '2026']] * 2:
        raise CategoryOrderReversedTwice('Обе диаграммы показывают 2024→2026 вместо 2026→2024')
    assert observed == [['2026', '2025', '2024']] * 2


def test_imported_mekko_axis_label_types_can_be_changed_and_undone(authed_page, imported_core):
    """C50: шесть альтернатив текущему типу подписи, каждый переход и Undo через UI."""
    page = authed_page
    _, payload = imported_core
    slide = payload['slides'][9]
    candidates = [c for c in slide['items'] if c.get('chartType') == 'mekkoNonPercent'
                  and len(json.loads(c['chartData'])['dataLabels']) == 3
                  and len(json.loads(c['chartData'])['datasets']) == 3]
    assert len(candidates) == 1
    _show_imported_slide(page, slide)
    parent = page.locator(f'#editorLayer #item_parent[data-id="{candidates[0]["id"]}"]')
    expect(parent).to_be_visible()
    parent.dblclick()
    expect(parent.locator('.selected_item')).to_have_count(1)
    baseline = _mekko_axis_snapshot(parent)['types']
    assert baseline == [0, 0, 0]
    names = ['Абсолютный экстент', 'Экстент (%)', 'Абсолютный экстент категории',
             'Экстент категории (%)', 'Категории и экстенты', 'Сумма абсолютных значений']
    for type_id, name in enumerate(names, start=1):
        point = _mekko_axis_snapshot(parent)
        deadline = time.monotonic() + 5
        while not point['ready'] and time.monotonic() < deadline:
            page.wait_for_timeout(50)
            point = _mekko_axis_snapshot(parent)
        assert point['ready'], 'Подписи оси должны завершить отрисовку'
        page.mouse.move(point['x'], point['y'])
        page.mouse.down()
        # ChartJS обрабатывает mousedown на кадре; mouseup должен идти после него.
        page.evaluate('() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))')
        page.mouse.up()
        choice = page.locator('.menu-option_name:visible').filter(has_text=re.compile(r'^Категория$'))
        expect(choice).to_have_count(1)
        selected = _mekko_axis_snapshot(parent)['selected']
        assert selected, 'Должна быть выбрана хотя бы одна подпись оси'
        choice.click()
        option = page.locator('.menu-option_name:visible').filter(has_text=re.compile('^' + re.escape(name) + '$'))
        expect(option).to_have_count(1)
        option.click()
        deadline = time.monotonic() + 5
        while _mekko_axis_snapshot(parent)['types'][0] != type_id and time.monotonic() < deadline:
            page.wait_for_timeout(50)
        expected = [type_id if index in selected else value for index, value in enumerate(baseline)]
        assert _mekko_axis_snapshot(parent)['types'] == expected, name
        page.keyboard.press('ControlOrMeta+z')
        deadline = time.monotonic() + 5
        while _mekko_axis_snapshot(parent)['types'] != baseline and time.monotonic() < deadline:
            page.wait_for_timeout(50)
        assert _mekko_axis_snapshot(parent)['types'] == baseline, f'Undo: {name}'


def _show_imported_slide(page, slide):
    thumb = page.locator(f'div[data-id="{slide["id"]}"][data-order]:visible')
    # SlideList/List подгружает страницы через IntersectionObserver sentinel.
    expect(page.locator('#list div[data-order]').first).to_be_visible(timeout=30_000)
    for _ in range(20):
        if thumb.count():
            break
        count = page.locator('#list div[data-order]').count()
        page.locator('#list [data-id="scroll-slides"]').scroll_into_view_if_needed()
        page.wait_for_function(
            '(n)=>document.querySelectorAll("#list div[data-order]").length>n', arg=count,
            timeout=15_000)
    expect(thumb).to_have_count(1)
    thumb.click()
    page.wait_for_function(
        '(id)=>Number(window.__SLIDER_QA__?.getTextAriaSnapshot?.().slideId)===Number(id)', arg=slide['id'])


def test_imported_line_and_area_survive_reload(authed_page, api_client, auth_token, imported_core):
    pid, original = imported_core
    _show_imported_slide(authed_page, original['slides'][6])
    charts = [c for c in original['slides'][6]['items'] if c.get('chartType') in {'line', 'area'}]
    assert sorted(c['chartType'] for c in charts) == ['area', 'area'] + ['line'] * 6
    for chart in charts:
        expect(authed_page.locator(f'#editorLayer #item_parent[data-id="{chart["id"]}"]')).to_be_visible()
    authed_page.reload(wait_until='domcontentloaded')
    _show_imported_slide(authed_page, original['slides'][6])
    saved = get_presentation_json(api_client, auth_token, pid)
    for chart in charts:
        actual = next(c for c in saved['slides'][6]['items'] if c['id'] == chart['id'])
        assert json.loads(actual['chartData']) == json.loads(chart['chartData'])
        expect(authed_page.locator(f'#editorLayer #item_parent[data-id="{chart["id"]}"]')).to_be_visible()


def test_imported_chart_layer_selects_exact_object(authed_page, imported_core):
    """C34: выбор каждой native диаграммы через Слои, не соседнего объекта."""
    page = authed_page
    _, payload = imported_core
    slide = payload['slides'][0]
    _show_imported_slide(page, slide)
    page.locator('#editorLayer').click(button='right', position={'x': 10, 'y': 10})
    page.get_by_text('Показать слои', exact=True).click()
    panel = page.locator('[class*="layersMenuWorkingArea"]:visible')
    for target in [c for c in slide['items'] if c.get('chartType') not in (None, 'legend')]:
        title = panel.locator(f'span[title="Диаграмма {target["id"]}"]')
        expect(title).to_have_count(1)
        title.click()
        parent = page.locator(f'#editorLayer #item_parent[data-id="{target["id"]}"]')
        selection = page.locator('#editorLayer .selection')
        expect(selection).to_have_count(1)
        expected_box, selected_box = parent.bounding_box(), selection.bounding_box()
        assert expected_box and selected_box
        assert [selected_box[k] for k in ('x', 'y', 'width', 'height')] == pytest.approx(
            [expected_box[k] for k in ('x', 'y', 'width', 'height')], abs=1)
        parent.dblclick()
        expect(parent.locator('.selected_item')).to_have_count(1)
        expect(page.locator('#editorLayer .selected_item')).to_have_count(1)
        page.locator('#editorLayer').click(position={'x': 10, 'y': 10})


def test_imported_chart_geometry_is_stable_after_reload(authed_page, api_client, auth_token, imported_core):
    """C43a: повторное открытие не масштабирует повторно импортированные диаграммы.

    Проверка стабильности не заменяет сравнение исходного размера с PowerPoint.
    Один импорт, отдельная геометрическая проверка каждого поддержанного объекта.
    """
    pid, original = imported_core
    before = {}
    geometry_fields = ('left', 'top', 'width', 'height', 'angle')
    for slide in original['slides']:
        charts = [c for c in slide['items']
                  if c.get('type') == 'chart' and c.get('chartType') != 'legend']
        if not charts:
            continue
        _show_imported_slide(authed_page, slide)
        for chart in charts:
            parent = authed_page.locator(f'#editorLayer #item_parent[data-id="{chart["id"]}"]')
            expect(parent).to_be_visible()
            box = parent.bounding_box()
            assert box and box['width'] > 0 and box['height'] > 0
            before[chart['id']] = (box['width'], box['height'])
    assert before, 'Импорт должен содержать поддержанные диаграммы'
    authed_page.reload(wait_until='domcontentloaded')
    saved = get_presentation_json(api_client, auth_token, pid)
    for slide_index, slide in enumerate(original['slides']):
        charts = [c for c in slide['items'] if c['id'] in before]
        if not charts:
            continue
        _show_imported_slide(authed_page, slide)
        actual_items = {c['id']: c for c in saved['slides'][slide_index]['items']}
        for chart in charts:
            actual = actual_items[chart['id']]
            assert {k: actual.get(k) for k in geometry_fields} == {
                k: chart.get(k) for k in geometry_fields
            }, f'Изменилась сохранённая геометрия {chart["chartType"]}/{chart["id"]}'
            parent = authed_page.locator(f'#editorLayer #item_parent[data-id="{chart["id"]}"]')
            expect(parent).to_be_visible()
            box = parent.bounding_box()
            assert box
            assert (box['width'], box['height']) == pytest.approx(before[chart['id']], abs=1)


@pytest.mark.parametrize("reload_once", [False, True], ids=["before-reload", "after-reload"])
def test_imported_chart_label_pixels_have_contrast(
    authed_page, imported_core, reload_once: bool,
):
    """Реальные canvas-подписи имеют отличимые от фона пиксели."""
    _, payload = imported_core
    slide = payload["slides"][0]
    chart = next(item for item in slide["items"] if item.get("type") == "chart")
    if reload_once:
        authed_page.reload(wait_until="domcontentloaded")
    _show_imported_slide(authed_page, slide)
    parent = authed_page.locator(f'#editorLayer #item_parent[data-id="{chart["id"]}"]')
    parent.dblclick()
    result = parent.locator("canvas").evaluate("""canvas => {
        let f = canvas.parentElement[Object.keys(canvas.parentElement).find(k => k.startsWith('__reactFiber$'))];
        for (let n = 0; f && n < 15; n++, f = f.return) for (let h = f.memoizedState, i = 0; h && i < 25; h = h.next, i++) {
            const c = h.memoizedState?.current?.editor?.chartController?.currentChart;
            if (!c || c.canvas !== canvas) continue;
            const dpr = c.currentDevicePixelRatio || 1;
            const ctx = canvas.getContext('2d');
            const labels = c.data.datasets.flatMap((dataset, index) => c.getDatasetMeta(index).data.flatMap(point =>
                (point.$datalabels || []).filter(label => label.getModel()?.display).map(label => label.getHitbox(false).toBoundingRect())
            ));
            const contrast = labels.map(box => {
                const cx = Math.max(1, Math.min(canvas.width / dpr - 2, box.x + box.width / 2));
                const cy = Math.max(1, Math.min(canvas.height / dpr - 2, box.y + box.height / 2));
                const a = ctx.getImageData(Math.round(cx * dpr), Math.round(cy * dpr), 1, 1).data;
                const b = ctx.getImageData(Math.round(Math.max(0, (box.x - 3) * dpr)), Math.round(Math.max(0, (box.y - 3) * dpr)), 1, 1).data;
                return Math.abs(a[0]-b[0]) + Math.abs(a[1]-b[1]) + Math.abs(a[2]-b[2]);
            });
            return {labels: labels.length, contrast};
        }
        throw Error('Chart.js canvas runtime недоступен');
    }""")
    assert result["labels"] > 0, "В диаграмме нет видимых подписей для pixel oracle"
    assert max(result["contrast"]) >= 15, f"Подписи не отличаются от локального фона: {result}"


@pytest.mark.parametrize('slide_index,chart_type,original_values,updated_values,widths_expected', [
    (9, 'mekkoNonPercent', [98, 64, 69], [99, 64, 69], [200, 300, 80]),
    (0, 'bar', [3.5, 5.3, 4.1], [3.75, 5.3, 4.1], None),
    (0, 'groupedBar', [3.5, 5.3, 4.1], [3.75, 5.3, 4.1], None),
    (0, 'line', [3.5, 5.3, 4.1], [3.75, 5.3, 4.1], None),
    (0, 'area', [3.5, 5.3, 4.1], [3.75, 5.3, 4.1], None),
], ids=['mekko-widths', 'stacked', 'grouped', 'line', 'area'])
def test_imported_chart_edit_keeps_other_charts(
    authed_page, api_client, auth_token, ui_base_url, imported_core,
    slide_index, chart_type, original_values, updated_values, widths_expected,
):
    pid, original = imported_core
    slide = original['slides'][slide_index]
    targets = [c for c in slide['items'] if c.get('chartType') == chart_type
               and len(json.loads(c['chartData'])['datasets']) == 3
               and len(json.loads(c['chartData'])['dataLabels']) == 3]
    assert len(targets) == (2 if chart_type == 'area' else 1)
    target = targets[0]
    _show_imported_slide(authed_page, slide)
    parent = authed_page.locator(f'#editorLayer #item_parent[data-id="{target["id"]}"]')
    expect(parent).to_be_visible()
    parent.click()
    authed_page.get_by_text('Данные', exact=True).click()
    row = authed_page.get_by_role('row').filter(has_text='Ряд 1')
    expect(row).to_have_count(1)
    cell = row.get_by_role('cell').nth(2)
    expect(cell).to_have_text(str(original_values[0]))
    if widths_expected is not None:
        widths = authed_page.get_by_role('row').filter(has_text='100%=')
        expect(widths).to_have_count(1)
        for column, value in enumerate(widths_expected, start=2):
            expect(widths.get_by_role('cell').nth(column)).to_have_text(str(value))
    before = parent.locator('canvas').evaluate('(c)=>c.toDataURL()')
    cell.dblclick()
    authed_page.keyboard.press('ControlOrMeta+A')
    authed_page.keyboard.insert_text(str(updated_values[0]))
    authed_page.keyboard.press('Enter')
    expect(cell).to_have_text(str(updated_values[0]))
    authed_page.wait_for_function(
        '({id,before})=>{const c=document.querySelector(`#editorLayer #item_parent[data-id="${id}"] canvas`);return c&&c.toDataURL()!==before}',
        arg={'id':target['id'], 'before':before})
    authed_page.locator('#editorLayer').click(position={'x':15, 'y':15})
    expect(authed_page.locator('.jss_textarea')).to_have_count(0)
    back = authed_page.get_by_role('button').first
    back.hover()
    expect(authed_page.get_by_text('Назад', exact=True)).to_be_visible()
    with authed_page.expect_response(lambda r:r.url.split('?')[0].endswith('/api/slider_web/export') and r.request.method=='POST') as save:
        back.click()
    assert save.value.status == 200
    open_owned_editor(authed_page, ui_base_url, pid)
    saved = get_presentation_json(api_client, auth_token, pid)
    changed = next(c for c in saved['slides'][slide_index]['items'] if c['id'] == target['id'])
    data = json.loads(changed['chartData'])
    assert data['datasets'][0]['values'] == updated_values
    if widths_expected is not None:
        assert data['stacksSum'] == widths_expected
    _show_imported_slide(authed_page, saved['slides'][slide_index])
    reopened_parent = authed_page.locator(f'#editorLayer #item_parent[data-id="{target["id"]}"]')
    reopened_parent.click()
    authed_page.get_by_text('Данные', exact=True).click()
    reopened_row = authed_page.get_by_role('row').filter(has_text='Ряд 1')
    expect(reopened_row).to_have_count(1)
    for column, value in enumerate(updated_values, start=2):
        expect(reopened_row.get_by_role('cell').nth(column)).to_have_text(str(value))
    for index, source_slide in enumerate(original['slides']):
        for source_item in source_slide['items']:
            if source_item.get('chartData') and source_item['id'] != target['id']:
                actual = next(c for c in saved['slides'][index]['items'] if c['id'] == source_item['id'])
                actual_data = json.loads(actual['chartData'])
                source_data = json.loads(source_item['chartData'])
                # Editor нормализует theme colors/default style при открытии.
                # Независимость данных проверяем без требования побайтового JSON.
                if source_item.get('chartType') == 'legend':
                    assert [v['text'] for v in actual_data['labels']] == [v['text'] for v in source_data['labels']]
                else:
                    assert actual_data['dataLabels'] == source_data['dataLabels']
                    assert [(v['label'], v['values']) for v in actual_data['datasets']] == [
                        (v['label'], v['values']) for v in source_data['datasets']]


@pytest.mark.parametrize('slide_index,chart_type,expected', [
    (0, '100percent', [23.5, 31, 46.4]), (9, 'mekko', [23, 45, 30]),
], ids=['stacked-percent', 'mekko-percent'])
def test_imported_percent_data_table_shows_totals(authed_page, imported_core, slide_index, chart_type, expected):
    _, original = imported_core
    slide = original['slides'][slide_index]
    targets = [c for c in slide['items'] if c.get('chartType') == chart_type]
    assert len(targets) == 1
    _show_imported_slide(authed_page, slide)
    parent = authed_page.locator(f'#editorLayer #item_parent[data-id="{targets[0]["id"]}"]')
    expect(parent).to_be_visible()
    parent.click()
    authed_page.get_by_text('Данные', exact=True).click()
    row = authed_page.get_by_role('row').filter(has_text='100%=')
    expect(row).to_have_count(1)
    for column, value in enumerate(expected, start=2):
        cell = row.get_by_role('cell').nth(column)
        expect(cell).not_to_be_empty()
        assert float(cell.inner_text().replace(',', '.')) == pytest.approx(value)


@pytest.mark.parametrize('slide_index,chart_type,values,bordered', [
    (2, 'bar', [7.45, 20.9], True),
    (2, '100percentArea', [27.5], True),
    (9, 'mekko', [27.5], False),
    (1, 'waterfall', [1.25], True),
], ids=['two-value-breaks', 'area-break', 'mekko-borderless-break', 'waterfall-break'])
def test_imported_scale_breaks_are_rendered(authed_page, imported_core, slide_index, chart_type, values, bordered):
    """C06/C32/W-WF06: исходные позиции и обводка; толщина отдельно проверяется C37."""
    _, payload = imported_core
    slide = payload['slides'][slide_index]
    target, = [item for item in slide['items'] if item.get('chartType') == chart_type]
    _show_imported_slide(authed_page, slide)
    parent = authed_page.locator(f'#editorLayer #item_parent[data-id="{target["id"]}"]')
    parent.dblclick()
    _rendered_chart_details(parent, json.loads(target['chartData'])['chartOptions']['indexAxis'])
    actual = parent.locator('canvas').evaluate('''canvas => {
        let fiber = canvas.parentElement[Object.keys(canvas.parentElement).find(k => k.startsWith('__reactFiber$'))];
        for (let n=0; fiber && n<15; n++, fiber=fiber.return)
            for (let hook=fiber.memoizedState, i=0; hook && i<25; hook=hook.next, i++) {
                const controller = hook.memoizedState?.current?.editor?.chartController;
                if (!controller) continue;
                return controller.currentChart.$annotations.elements
                    .filter(e => e.options.type === 'scaleBreak').map(e => ({
                        value: e.options.value, visible: !e.skip && e.options.display,
                        bordered: e.options.withBorder, width: e.width,
                        finite: [e.x,e.y,e.width,e.options.height].every(Number.isFinite),
                        thickness: e.options.height
                    }));
            }
        throw Error('Нет chart reference');
    }''')
    assert sorted(row['value'] for row in actual) == pytest.approx(values)
    assert all(row['visible'] and row['finite'] for row in actual)
    assert all(row['bordered'] is bordered for row in actual)
    assert all(row['width'] > 0 and row['thickness'] > 0 for row in actual)


@pytest.mark.xfail(strict=True, raises=RelativeScalarLost,
                   reason='BUG-27674-RELATIVE-SCALAR-LOST: пустая ячейка вместо 12 после импорта и reload')
def test_imported_relative_segment_is_visible_after_reload(authed_page, imported_core):
    """Настоящий импорт через UI; данные не готовятся записью через API."""
    _, original = imported_core
    slide = original['slides'][8]
    targets = [c for c in slide['items'] if c.get('chartData')
               and 'Рязань' in json.loads(c['chartData']).get('dataLabels', [])]
    assert len(targets) == 1
    target = targets[0]
    observed = []
    for reopen in (False, True):
        if reopen:
            authed_page.reload(wait_until='domcontentloaded')
        _show_imported_slide(authed_page, slide)
        parent = authed_page.locator(f'#editorLayer #item_parent[data-id="{target["id"]}"]')
        expect(parent).to_be_visible()
        parent.click()
        authed_page.get_by_text('Данные', exact=True).click()
        row = authed_page.get_by_role('row').filter(has_text='Лимон')
        expect(row).to_have_count(1)
        # В исходном файле Москва, Сургут, Рязань; два первых столбца служебные.
        cell = row.get_by_role('cell').nth(4)
        expect(cell).to_be_visible()
        observed.append(cell.inner_text().strip())
    if observed == ['', '']:
        raise RelativeScalarLost('Видимый в PowerPoint сегмент 12 отсутствует до и после reload')
    assert [float(value.replace(',', '.')) for value in observed] == [12, 12]
