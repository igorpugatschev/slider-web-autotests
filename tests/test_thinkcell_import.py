"""Импорт настоящего think-cell: базовый исходник waterfall и stacked bar."""
from hashlib import sha256
from pathlib import Path
import json
from copy import deepcopy
from collections import Counter

import pytest

from tests.test_pptx_import_fidelity import _convert_pptx
from utils.test_layer_contracts import ExpectedStageDefect


@pytest.fixture
def thinkcell_source():
    source = Path(__file__).resolve().parents[1] / 'data/pptx/thinkcell/official-template.pptx'
    assert sha256(source.read_bytes()).hexdigest() == 'cd2ca9d149dcce44ed60e1addc2618003cb016455ca18d734a870b47575c0213'
    return source


@pytest.fixture
def thinkcell_payload(api_client, auth_token, thinkcell_source):
    return _convert_pptx(api_client, auth_token, thinkcell_source)


@pytest.fixture
def native_chart_control_source():
    source = Path(__file__).resolve().parents[1] / 'data/pptx/thinkcell/native-chart-control.pptx'
    assert sha256(source.read_bytes()).hexdigest() == '8880b7b6f2b8827403b054308513e70410f4d3be16f8120b0b8a781f44d2b6c2'
    return source


def test_native_pptx_chart_geometry_is_not_rescaled(api_client, auth_token, native_chart_control_source):
    """C43b: неизменённые native chart XML исходного slide34 oversized.pptx."""
    payload = _convert_pptx(api_client, auth_token, native_chart_control_source)
    slide, = payload['slides']
    charts = sorted(_native_charts(slide), key=lambda c: c['left'])
    assert len(charts) == 2
    source_bounds = [
        (304067, 2908224, 3995371, 2331992),
        (5410198, 1522603, 5284624, 2983465),
    ]
    # Doughnut без подписей: converter центрирует круг, вычитая15pt из диаметра.
    x, y, width, height = source_bounds[0]
    diameter = min(width, height) - 15 * 12700
    source_bounds[0] = (x + (width - diameter) / 2, y + (height - diameter) / 2,
                        diameter, diameter)
    for chart, bounds in zip(charts, source_bounds, strict=True):
        for field, value, dimension, source_dimension in zip(
            ['left', 'top', 'width', 'height'], bounds,
            ['width', 'height', 'width', 'height'],
            [12192000, 6858000, 12192000, 6858000], strict=True,
        ):
            assert chart[field] / slide[dimension] == pytest.approx(value / source_dimension, abs=0.0002)


def test_thinkcell_import_creates_native_charts(thinkcell_payload):
    assert len(thinkcell_payload['slides']) == 1
    charts = [item for item in thinkcell_payload['slides'][0]['items'] if item.get('type') == 'chart']
    assert sorted(item['chartType'] for item in charts) == ['bar', 'waterfall']


@pytest.fixture(scope='module')
def thinkcell_core_source():
    source = Path(__file__).resolve().parents[1] / 'data/pptx/thinkcell/thinkcell-regression-core.pptx'
    assert sha256(source.read_bytes()).hexdigest() == '41d121f64ff4b96ea3c5d4903c7ec5e4b9d769b880c75b6986962dfb534467e0'
    return source


@pytest.fixture(scope='module')
def _thinkcell_core_import(api_client, auth_token, thinkcell_core_source):
    # Только чтение: helper завершает conversion job до передачи результата.
    return _convert_pptx(api_client, auth_token, thinkcell_core_source)


@pytest.fixture
def thinkcell_core_payload(_thinkcell_core_import):
    return deepcopy(_thinkcell_core_import)


def _native_charts(slide):
    return [item for item in slide['items']
            if item.get('type') == 'chart' and item.get('chartType') != 'legend']


def test_thinkcell_core_supported_chart_counts(thinkcell_core_payload):
    """Количество CSequenceChartSE в исходном OLE, без отдельных объектов легенд."""
    slides = thinkcell_core_payload['slides']
    assert len(slides) == 12
    expected = {1: 6, 2: 4, 3: 4, 4: 5, 5: 6, 8: 9, 9: 3, 10: 6, 12: 10}
    actual = {number: len(_native_charts(slides[number - 1])) for number in expected}
    assert actual == expected


def test_thinkcell_core_preserves_absolute_series_values(thinkcell_core_payload):
    """Значения взяты из CSequenceChartDataScalar, а не из результата конвертера."""
    expected = [[3.5, 5.3, 4.1], [5.1, 3.9, 7.2], [14.9, 21.8, 35.1]]
    charts = [item for item in _native_charts(thinkcell_core_payload['slides'][0])
              if item['chartType'] in {'bar', 'groupedBar', 'line', 'area'}]
    assert len(charts) == 5
    for chart in charts:
        datasets = json.loads(chart['chartData'])['datasets']
        assert [dataset['values'] for dataset in datasets] == expected, chart['chartType']


def test_thinkcell_core_legend_does_not_drop_line_and_area_charts(thinkcell_core_payload):
    """Регресс: исключение при оформлении легенды не должно терять все восемь диаграмм."""
    charts = _native_charts(thinkcell_core_payload['slides'][6])
    assert len(charts) == 8, 'Слайд 7: ожидаются шесть линейных и две площадные диаграммы'
    assert sorted(chart['chartType'] for chart in charts) == ['area', 'area'] + ['line'] * 6


def test_thinkcell_line_marker_shape_and_radius(thinkcell_core_payload):
    """C40: core7/OLE8/chart8 — circle, 7 pt, без локальных overrides."""
    expected = [[4.1, 5.3, 3.2, None, 10, 10], [5.1, 2.4, 2, 3.5, 5, 5]]
    charts = [json.loads(c['chartData'])
              for c in _native_charts(thinkcell_core_payload['slides'][6])
              if c['chartType'] == 'line' and c['left'] > 300 and c['top'] < 300]
    matching = [d for d in charts if [s['values'] for s in d['datasets']] == expected]
    assert len(matching) == 1
    for dataset in matching[0]['datasets']:
        assert dataset['options']['pointStyle'] == ['circle'] * 6
        # Диаметр 7 pt → радиус: 7 / 2 * 96 / 72 * SIZE_SCALE(2).
        assert dataset['options']['pointRadius'] == pytest.approx([28 / 3] * 6)


def test_thinkcell_initial_geometry_matches_source_union(thinkcell_core_payload):
    """C43a: core7/OLE8/chart8, union37 исходных rects = (1952,9,3584,2259)."""
    expected_values = [[4.1, 5.3, 3.2, None, 10, 10], [5.1, 2.4, 2, 3.5, 5, 5]]
    matching = []
    for chart in _native_charts(thinkcell_core_payload['slides'][6]):
        data = json.loads(chart['chartData'])
        if chart['chartType'] != 'line' or [s['values'] for s in data['datasets']] != expected_values:
            continue
        if all(s['options'].get('pointRadius') == pytest.approx([28 / 3] * 6) for s in data['datasets']):
            matching.append(chart)
    chart, = matching
    # OLE units /8 → pt; SIZE_SCALE2. Подписи этой диаграммы не расширяют рамку.
    assert [chart[k] for k in ('left', 'top', 'width', 'height')] == pytest.approx(
        [488, 2.25, 408, 562.5], abs=0.01)


def test_thinkcell_mekko_category_label_fonts(thinkcell_core_payload):
    """C12: все шесть исходных Mekko имеют обычные category labels 14 pt."""
    charts = _native_charts(thinkcell_core_payload['slides'][9])
    assert len(charts) == 6
    for chart in charts:
        data = json.loads(chart['chartData'])
        axis = data['chartOptions']['indexAxis']
        fonts = data['contexts']['scales'][axis]['ticks']['fonts']
        assert len(fonts) == len(data['dataLabels'])
        for font in fonts:
            assert font['size'] == 28
            assert font['style'] == 'normal'
            assert font['weight'] == '400'


@pytest.mark.parametrize('category_count,value_axis_visible', [(5, False), (3, True)])
def test_thinkcell_absolute_mekko_axis_visibility(
    thinkcell_core_payload, category_count, value_axis_visible,
):
    """C13: OLE11 charts15/13/11 скрывают value axis; charts9/8 показывают."""
    charts = [json.loads(c['chartData'])
              for c in _native_charts(thinkcell_core_payload['slides'][9])
              if c['chartType'] == 'mekkoNonPercent'
              and len(json.loads(c['chartData'])['dataLabels']) == category_count]
    assert len(charts) == (3 if category_count == 5 else 2)
    for data in charts:
        index_axis = data['chartOptions']['indexAxis']
        value_axis = 'y' if index_axis == 'x' else 'x'
        assert data['chartOptions']['scales'][index_axis]['display'] is True
        assert data['chartOptions']['scales'][value_axis]['display'] is value_axis_visible


def test_thinkcell_percent_mekko_axis_break_without_border(thinkcell_core_payload):
    """C06: OLE11/chart7 break1483, interval 0..0.55, axisbreakstyle=0."""
    charts = [c for c in _native_charts(thinkcell_core_payload['slides'][9])
              if c['chartType'] == 'mekko']
    assert len(charts) == 1
    breaks = json.loads(charts[0]['chartData'])['scaleBreaks']
    assert len(breaks) == 1
    assert breaks[0]['value'] == pytest.approx(27.5)
    assert breaks[0]['withBorder'] is False


@pytest.mark.parametrize('slide_number,chart_type,count,category_width,bar_width', [
    (1, 'groupedBar', 1, 15 / 19, 1),
    (1, 'bar', 1, 1, 5 / 9),
    (1, '100percent', 1, 1, 5 / 9),
    (2, 'waterfall', 1, 1, 5 / 9),
    (2, 'waterfallDesc', 2, 1, 5 / 9),
])
def test_thinkcell_bar_width_preserves_source_gap(
    thinkcell_core_payload, slide_number, chart_type, count, category_width, bar_width,
):
    """C48: OLE2/3 gap=80; grouped имеет три столбца на категорию, прочие один."""
    charts = [c for c in _native_charts(thinkcell_core_payload['slides'][slide_number - 1])
              if c['chartType'] == chart_type]
    assert len(charts) == count
    for chart in charts:
        options = json.loads(chart['chartData'])['chartOptions']['datasets']['bar']
        assert options['categoryPercentage'] == pytest.approx(category_width)
        assert options['barPercentage'] == pytest.approx(bar_width)


def test_thinkcell_waterfall_preserves_last_category_label(thinkcell_core_payload):
    """C28: OLE3 charts9/8/7 содержат строку «Метка» во всех трёх категориях."""
    charts = [c for c in _native_charts(thinkcell_core_payload['slides'][1])
              if c['chartType'] in {'waterfall', 'waterfallDesc'}]
    assert len(charts) == 3
    for chart in charts:
        assert json.loads(chart['chartData'])['dataLabels'] == ['Метка'] * 3


def test_thinkcell_difference_annotation_preserves_font_and_format(thinkcell_core_payload):
    """C30: core5/OLE6 chart13/12, interval38/295, labels48/305: bold14pt."""
    arrows = [arrow
              for chart in _native_charts(thinkcell_core_payload['slides'][4])
              for arrow in json.loads(chart['chartData']).get('diffArrows', [])
              if arrow['isVertical']]
    assert len(arrows) == 2
    for arrow in arrows:
        assert arrow['label']['font']['size'] == 28
        assert arrow['label']['font']['weight'] == 'bold'
        assert arrow['label']['font']['style'] == 'normal'
        assert arrow['labelType'] == 1
        assert arrow['labelFormat']['accuracy'] == 1
        assert arrow['labelFormat']['multiplier'] == 1


@pytest.mark.parametrize('series_type,expected_count,hidden', [('line', 1, True), ('bar', 2, False)])
def test_thinkcell_composite_label_visibility(thinkcell_core_payload, series_type, expected_count, hidden):
    """C19: core5/OLE6 chart7 + chart24.xml showVal; линия скрыта, столбцы видимы."""
    charts = [c for c in _native_charts(thinkcell_core_payload['slides'][4])
              if c['chartType'] == 'compositeBar']
    assert len(charts) == 1
    datasets = [d for d in json.loads(charts[0]['chartData'])['datasets']
                if d['options']['type'] == series_type]
    assert len(datasets) == expected_count
    for dataset in datasets:
        assert len(dataset['labelsOptions']) == 3
        assert [label.get('isHidden', False) for label in dataset['labelsOptions']] == [hidden] * 3


def test_thinkcell_rotated_waterfall_axis_positions(thinkcell_core_payload):
    """C15: OLE3 chart9 orient1/valueSign−1, верхняя правая диаграмма."""
    charts = [c for c in _native_charts(thinkcell_core_payload['slides'][1])
              if c['chartType'] == 'waterfallDesc' and c['left'] > 1000]
    assert len(charts) == 1
    data = json.loads(charts[0]['chartData'])
    assert data['chartOptions']['indexAxis'] == 'y'
    assert data['chartOptions']['scales']['y']['position'] == 'right'
    assert data['chartOptions']['scales']['x']['position'] == 'top'
    assert data['chartOptions']['scales']['x']['reverse'] is True


def test_thinkcell_mekko_category_gap_preserves_compressed_width(thinkcell_core_payload):
    """C36: OLE11 chart7 — ширина 82 при nominal 1616*45/98, не ширина маски50."""
    charts = [c for c in _native_charts(thinkcell_core_payload['slides'][9])
              if c['chartType'] == 'mekko']
    assert len(charts) == 1
    gaps = json.loads(charts[0]['chartData'])['annotations']['gap']
    assert len(gaps) == 1
    assert gaps[0]['value'] == 1
    assert gaps[0]['widthMultiplier'] == pytest.approx(82 / ((2060 - 444) * 45 / 98))
    assert gaps[0]['isTransparent'] is False


@pytest.mark.parametrize('index_axis', ['x', 'y'], ids=['vertical', 'horizontal'])
def test_thinkcell_single_value_waterfall_last_label_is_outside(thinkcell_core_payload, index_axis):
    """C26: core2 charts8/9, крайний одиночный бар4; первый total размещается автоматически."""
    charts = [json.loads(c['chartData'])
              for c in _native_charts(thinkcell_core_payload['slides'][1])
              if c['chartType'] == 'waterfallDesc'
              and json.loads(c['chartData'])['chartOptions']['indexAxis'] == index_axis]
    assert len(charts) == 1
    dataset, = charts[0]['datasets']
    assert dataset['values'][-1] == 4
    assert len(dataset['labelsOptions']) == 3
    assert dataset['labelsOptions'][-1]['align'] == 'over'
    assert dataset['labelsOptions'][-1].get('isHidden', False) is False


@pytest.mark.parametrize('chart_type,values,hidden', [
    ('groupedBar', [[2.3, 3.4, 4.6], [4.3, 5.1, 7.2]], False),
    ('line', [[4.1, 5.3, 3.2], [5.1, 2.4, 2]], True),
], ids=['visible-grouped', 'hidden-line-control'])
def test_thinkcell_grouped_label_visibility(thinkcell_core_payload, chart_type, values, hidden):
    """C10 positive grouped + line negative control; скрытый grouped требует fixture."""
    charts = [json.loads(c['chartData']) for c in _native_charts(thinkcell_core_payload['slides'][2])
              if c['chartType'] == chart_type]
    matches = [c for c in charts if [d['values'] for d in c['datasets']] == values]
    assert len(matches) == 1
    for dataset in matches[0]['datasets']:
        assert len(dataset['labelsOptions']) == 3
        assert [p.get('isHidden', False) for p in dataset['labelsOptions']] == [hidden] * 3


def test_thinkcell_hidden_grouped_labels_preserve_values(api_client, auth_token):
    """C10: две подписи удалены в PowerPoint, остальные четыре сохранены."""
    source = Path(__file__).resolve().parents[1] / 'data/pptx/thinkcell/thinkcell-hidden-labels.pptx'
    assert sha256(source.read_bytes()).hexdigest() == '2fe2ad3b3559115987fb561a44bb6bc35e10bd33f80ff60bfa052d6e020cd3fe'
    payload = _convert_pptx(api_client, auth_token, source)
    chart, = [c for c in _native_charts(payload['slides'][2]) if c['chartType'] == 'groupedBar']
    datasets = json.loads(chart['chartData'])['datasets']
    assert [d['values'] for d in datasets] == [[2.3, 3.4, 4.6], [4.3, 5.1, 7.2]]
    for dataset in datasets:
        assert [label.get('isHidden', False) for label in dataset['labelsOptions']] == [True, False, False]


def test_thinkcell_hidden_stacked_total_preserves_segments(api_client, auth_token):
    """C44: итог третьего столбца удалён в PowerPoint, сами ряды сохранены."""
    source = Path(__file__).resolve().parents[1] / 'data/pptx/thinkcell/thinkcell-hidden-labels.pptx'
    assert sha256(source.read_bytes()).hexdigest() == '2fe2ad3b3559115987fb561a44bb6bc35e10bd33f80ff60bfa052d6e020cd3fe'
    payload = _convert_pptx(api_client, auth_token, source)
    chart, = [c for c in _native_charts(payload['slides'][4]) if c['chartType'] == 'compositeBar']
    data = json.loads(chart['chartData'])
    assert [d['values'] for d in data['datasets']] == [[3.5, 5.3, 4.1], [5.1, 3.9, 7.2], [14.9, 21.8, 35.1]]
    labels = data['contexts']['data']['finalsDataset']['labelsOptions']
    assert [label.get('isHidden', False) for label in labels] == [False, False, True]


def test_thinkcell_custom_category_text_is_preserved(thinkcell_core_payload):
    """C20: slide12 shape4 — пользовательский префикс перед полем категории2025."""
    chart, = [c for c in _native_charts(thinkcell_core_payload['slides'][11])
              if c['chartType'] == 'bar' and c['left'] < 100]
    data = json.loads(chart['chartData'])
    assert data['contexts']['scales']['x']['ticks']['templates'] == [
        None, [{'before': 'egibobwg\n', 'after': ''}], None]


def test_thinkcell_positioned_label_preserves_source_color(thinkcell_core_payload):
    """C38: OLE4 scalar115→label135; OOXML shape256, accent5, 14pt."""
    chart, = [c for c in _native_charts(thinkcell_core_payload['slides'][2])
              if c['chartType'] == 'bar']
    data = json.loads(chart['chartData'])
    dataset = data['datasets'][2]
    assert dataset['values'][1] == 21.8
    label = dataset['labelsOptions'][1]
    assert label['color']['type'] == 'solid'
    assert [c['value'] for c in label['color']['colors']] == ['accent5', 'accent5']
    assert label['font']['size'] == 28


@pytest.mark.parametrize('row', range(4), ids=['up', 'left', 'right', 'down'])
def test_thinkcell_difference_label_positions(thinkcell_extended_payload, row):
    """C45: slide63/OLE62, 4 направления × 5 исходных положений interval label."""
    charts = _native_charts(thinkcell_extended_payload['slides'][62])
    assert len(charts) == 20
    ordered = sorted(charts, key=lambda c: (c['top'], c['left']))
    group = sorted(ordered[row * 5:(row + 1) * 5], key=lambda c: c['left'])
    expected = (['center', 'end', 'over', 'start', 'under'] if row in [0, 2]
                else ['center', 'start', 'over', 'end', 'under'])
    for chart, align in zip(group, expected, strict=True):
        arrow, = json.loads(chart['chartData'])['diffArrows']
        assert arrow['label'].get('align', 'center') == align
        assert arrow['label'].get('position', 'center') == (
            align if align in ['start', 'end'] else 'center')


def test_thinkcell_label_multiplier_does_not_scale_source_values(thinkcell_core_payload):
    """C18: core12/oleObject13/chart7 задаёт magnitude=-2 для меток и итогов."""
    charts = [c for c in _native_charts(thinkcell_core_payload['slides'][11])
              if c['chartType'] == 'bar' and c['left'] < 100]
    assert len(charts) == 1, 'Исходная верхняя левая гистограмма должна сохраниться'
    data = json.loads(charts[0]['chartData'])
    expected = [[3.5, 5.3, 4.1], [5.1, 3.9, 7.2], [14.9, 21.8, 35.1]]
    assert [d['values'] for d in data['datasets']] == expected
    # OLE scalar1772/source1797 (3.9) имеет magnitude=0, но display вручную
    # заменён на literal «390» (OOXML shape31, label1801). Это metadata,
    # не ожидаемая подпись «3.9». Остальные восемь используют magnitude=-2.
    multipliers = [[100, 100, 100], [100, 1, 100], [100, 100, 100]]
    for dataset, expected_multipliers in zip(data['datasets'], multipliers, strict=True):
        assert len(dataset['labelsOptions']) == 3
        assert [label['multiplier'] for label in dataset['labelsOptions']] == expected_multipliers
    totals = data['contexts']['data']['finalsDataset']['labelsOptions']
    assert len(totals) == 3
    assert [label['multiplier'] for label in totals] == [100] * 3


@pytest.mark.parametrize('chart_type,expected_positions', [
    ('bar', [7.45, 20.9]),
    ('100percentArea', [27.5]),
], ids=['absolute-two-breaks', 'percent-units'])
def test_thinkcell_value_axis_breaks_preserve_position(
    thinkcell_core_payload, chart_type, expected_positions,
):
    """C32/C37: core3 OLE intervals 0..14.9,20..21.8 и 0..0.55.

    Контракт модели помещает разрыв в середину интервала; проценты — в 0..100.
    Геометрическая ширина разрыва этим API-кейсом не проверяется.
    """
    charts = [c for c in _native_charts(thinkcell_core_payload['slides'][2])
              if c['chartType'] == chart_type]
    assert len(charts) == 1
    breaks = json.loads(charts[0]['chartData'])['scaleBreaks']
    assert len(breaks) == len(expected_positions)
    assert sorted(b['value'] for b in breaks) == pytest.approx(expected_positions)
    assert all(b['vScaleID'] == 'y' for b in breaks)
    assert all(b['withBorder'] is True for b in breaks)


@pytest.mark.parametrize('chart_type,count', [
    ('bar', 1), ('100percent', 1), ('groupedBar', 1), ('line', 1), ('area', 2),
])
def test_thinkcell_core_detects_first_slide_types(thinkcell_core_payload, chart_type, count):
    charts = _native_charts(thinkcell_core_payload['slides'][0])
    assert sum(chart['chartType'] == chart_type for chart in charts) == count


def test_thinkcell_percent_preserves_category_totals(thinkcell_core_payload):
    charts = [c for c in _native_charts(thinkcell_core_payload['slides'][0])
              if c['chartType'] == '100percent']
    assert len(charts) == 1
    data = json.loads(charts[0]['chartData'])
    assert data['stacksSum'] == pytest.approx([23.5, 31, 46.4])


def test_thinkcell_percent_normalizes_each_category(thinkcell_core_payload):
    charts = [c for c in _native_charts(thinkcell_core_payload['slides'][0])
              if c['chartType'] == '100percent']
    assert len(charts) == 1
    data = json.loads(charts[0]['chartData'])
    source_rows = [[3.5, 5.3, 4.1], [5.1, 3.9, 7.2], [14.9, 21.8, 35.1]]
    totals = [sum(column) for column in zip(*source_rows)]
    assert len(data['datasets']) == 3
    for source, dataset in zip(source_rows, data['datasets'], strict=True):
        assert dataset['values'] == pytest.approx(
            [value / total * 100 for value, total in zip(source, totals, strict=True)], abs=1e-5)
    for column in zip(*(row['values'] for row in data['datasets'])):
        assert sum(column) == pytest.approx(100, abs=1e-5)


def _mekko_data(payload, chart_type):
    return [json.loads(c['chartData']) for c in _native_charts(payload['slides'][9])
            if c['chartType'] == chart_type]


@pytest.mark.parametrize('chart_type,count', [('mekko', 1), ('mekkoNonPercent', 5)])
def test_thinkcell_mekko_detects_subtypes(thinkcell_core_payload, chart_type, count):
    assert len(_mekko_data(thinkcell_core_payload, chart_type)) == count


def test_thinkcell_mekko_percentage_values(thinkcell_core_payload):
    charts = _mekko_data(thinkcell_core_payload, 'mekko')
    assert len(charts) == 1
    assert [d['values'] for d in charts[0]['datasets']] == [[19, 13, 20], [26, 5, 8], [55, 82, 72]]


def test_thinkcell_mekko_percentage_category_extents(thinkcell_core_payload):
    charts = _mekko_data(thinkcell_core_payload, 'mekko')
    assert len(charts) == 1
    assert charts[0]['stacksSum'] == [23, 45, 30]


def test_thinkcell_mekko_absolute_values_and_independent_widths(thinkcell_core_payload):
    # Единственный исходный abs Mekko с тремя категориями и тремя рядами.
    charts = [c for c in _mekko_data(thinkcell_core_payload, 'mekkoNonPercent')
              if len(c['datasets']) == 3 and len(c['datasets'][0]['values']) == 3]
    assert len(charts) == 1
    assert [d['values'] for d in charts[0]['datasets']] == [[98, 64, 69], [31, 32, 59], [21, 24, 32]]
    # Ширины из m_varsrcAbsoluteExtent отличаются от сумм сегментов 150/120/160.
    assert charts[0]['stacksSum'] == [200, 300, 80]


def test_thinkcell_mekko_other_does_not_double_count_hidden_segments(thinkcell_core_payload):
    charts = [c for c in _mekko_data(thinkcell_core_payload, 'mekkoNonPercent')
              if any(d['label'] == 'Другое' for d in c['datasets'])]
    assert len(charts) == 1
    data = charts[0]
    actual = {d['label']: [0 if value is None else value for value in d['values']]
              for d in data['datasets']}
    assert len(data['datasets']) == len(actual) == 4
    assert actual == {'Другое': [31, 64, 0], 'Ряд 1': [98, 0, 69],
                      'Ряд 2': [0, 32, 59], 'Ряд 3': [21, 24, 32]}
    assert [sum(v or 0 for v in column) for column in zip(*actual.values())] == [150, 120, 160]


@pytest.mark.parametrize('chart_type', ['bar', '100percent', 'groupedBar', 'line', 'area'])
def test_thinkcell_category_names_and_series_order(thinkcell_core_payload, chart_type):
    charts = [c for c in _native_charts(thinkcell_core_payload['slides'][0]) if c['chartType'] == chart_type]
    assert charts
    for chart in charts:
        data = json.loads(chart['chartData'])
        assert data['dataLabels'] == ['2024', '2025', '2026']
        assert [d['label'] for d in data['datasets']] == ['Ряд 1', 'Ряд 2', 'Ряд 3']


@pytest.mark.parametrize('chart_type,count,expected', [
    ('waterfall', 1, [4, 3, 'e']), ('waterfallDesc', 2, ['e', 3, 4]),
], ids=['final-total', 'initial-total'])
def test_thinkcell_waterfall_keeps_total_marker(thinkcell_core_payload, chart_type, count, expected):
    charts = [c for c in _native_charts(thinkcell_core_payload['slides'][1]) if c['chartType'] == chart_type]
    assert len(charts) == count
    for chart in charts:
        data = json.loads(chart['chartData'])
        assert len(data['datasets']) == 1
        assert data['datasets'][0]['values'] == expected


def test_thinkcell_mekko_equal_values_can_have_different_widths(thinkcell_core_payload):
    charts = [c for c in _mekko_data(thinkcell_core_payload, 'mekkoNonPercent')
              if len(c['datasets'][0]['values']) == 5]
    assert len(charts) == 3
    for data in charts:
        assert data['stacksSum'] == [200, 300, 80, 120, 300]
        assert [d['values'][3] for d in data['datasets']] == [40, 90, 10]
        assert [d['values'][4] for d in data['datasets']] == [40, 90, 10]


@pytest.mark.parametrize('chart_type,axis,minimum,maximum', [
    ('line', 'y', -2.5, 8), ('bar', 'y', None, 55),
])
def test_thinkcell_preserves_user_axis_limits(thinkcell_core_payload, chart_type, axis, minimum, maximum):
    """Слайд 3: m_fUserMinValue, а не округлённая граница отрисованной шкалы."""
    charts = [c for c in _native_charts(thinkcell_core_payload['slides'][2]) if c['chartType'] == chart_type]
    assert len(charts) == 1
    scale = json.loads(charts[0]['chartData'])['chartOptions']['scales'][axis]
    assert scale.get('min') == minimum
    assert scale.get('max') == maximum


@pytest.mark.parametrize('chart_type,axis,visible', [('groupedBar', 'x', False), ('bar', 'y', True)])
def test_thinkcell_preserves_axis_visibility(thinkcell_core_payload, chart_type, axis, visible):
    """Слайд 3: source axis293 скрыта, axis25 видима."""
    charts = [c for c in _native_charts(thinkcell_core_payload['slides'][2]) if c['chartType'] == chart_type]
    assert len(charts) == 1
    assert json.loads(charts[0]['chartData'])['chartOptions']['scales'][axis]['display'] is visible


@pytest.mark.parametrize('index', [1, 2], ids=['precision-chart8', 'precision-chart9'])
def test_thinkcell_label_decimal_precision(thinkcell_core_payload, index):
    """Слайд 12 charts8/9: m_nDecimalDigits17909=3 во входном OLE."""
    bars = [c for c in _native_charts(thinkcell_core_payload['slides'][11]) if c['chartType'] == 'bar']
    assert len(bars) == 5
    data = json.loads(bars[index]['chartData'])
    for dataset in data['datasets']:
        assert dataset['labelsOptions']
        assert all(label.get('accuracy') == 3 for label in dataset['labelsOptions'])


@pytest.mark.parametrize('slide_number,counts', [(3, [2]), (5, [3]), (10, [3, 3, 3, 4])])
def test_thinkcell_external_legend_entries_and_font_size(thinkcell_core_payload, slide_number, counts):
    """OLE legend labels: 14pt; единицы Editor масштабированы вдвое при импорте."""
    legends = [json.loads(c['chartData']) for c in thinkcell_core_payload['slides'][slide_number-1]['items']
               if c.get('chartType') == 'legend']
    assert sorted(len(c['labels']) for c in legends) == counts
    for legend in legends:
        assert legend['labels']
        assert legend['font']['style']['size'] == 14 * 2


@pytest.mark.parametrize('property_name', ['colors', 'markers', 'font'])
def test_thinkcell_external_legend_preserves_source_style(thinkcell_core_payload, property_name):
    """Core3/OLE4: legend12, PPTX rect157/158; исходные Arial14pt и accent1/2."""
    legend, = [json.loads(c['chartData']) for c in thinkcell_core_payload['slides'][2]['items']
               if c.get('chartType') == 'legend']
    assert [''.join(label['text']) for label in legend['labels']] == ['Ряд 1', 'Ряд 2']
    if property_name == 'colors':
        assert [[color['value'] for color in label['color']['colors']]
                for label in legend['labels']] == [['accent1'] * 2, ['accent2'] * 2]
        assert all(color['light'] == 0 for label in legend['labels']
                   for color in label['color']['colors'])
    elif property_name == 'markers':
        assert [label['pointStyle'] for label in legend['labels']] == ['rect', 'rect']
    else:
        assert legend['font']['style']['family'] == 'Arial'
        assert legend['font']['style']['size'] == 28


def test_thinkcell_all_external_legends_match_their_chart_series(thinkcell_extended_payload):
    """C31: каждая внешняя легенда всей презентации связана со своими рядами."""
    # Независимый нижний предел: CSequenceChartLegendSE с m_bPlaced=1
    # в закреплённом SHA исходного PPTX. Синтезированные легенды допустимы;
    # проверка связей ниже распространяется и на них.
    source_legend_counts = {
        1: 1, 2: 1, 3: 1, 5: 1, 7: 1, 8: 1, 10: 4,
        14: 2, 15: 1, 16: 1, 17: 1, 19: 4, 20: 1, 27: 2,
        31: 1, 32: 1, 33: 1, 34: 12, 35: 10, 37: 1, 39: 1, 54: 8,
    }
    # Порядок m_clegendentry извлечён независимо из OLE исходника.
    # Мультимножество сохраняет кратность одинаковых легенд, не зависит от
    # сгенерированных Editor id и не допускает замены потерянной легенды другой.
    r2 = ('Ряд 1', 'Ряд 2')
    r3 = ('Ряд 1', 'Ряд 2', 'Ряд 3')
    reverse = ('Ряд 3', 'Ряд 2', 'Ряд 1')
    other = (*r3, 'Другое')
    company = ('Company A', 'Company B', 'Yearly sum')
    source_names = {
        1: [r3], 2: [r3], 3: [r2], 5: [r3], 7: [r2], 8: [('Ряд 2',)],
        10: [r3, r3, reverse, other],
        14: [('Series 1', 'Series 2', 'Series 3')] * 2,
        15: [company], 16: [('BU1', 'BU2', 'Totals')],
        17: [('Product 1', 'Product 2', 'Product 3')],
        19: [company, company, ('Units sold', 'Revenue'), ('Online', 'Offline')],
        20: [company], 27: [r3, r2], 31: [r2], 32: [r2], 33: [r2],
        34: [r2] * 12, 35: [r3] * 4 + [reverse] * 3 + [other] * 3,
        37: [r2], 39: [r3],
        54: [r3] * 6 + [('AРяд 2', 'Ряд 1', 'Ряд 3'), reverse],
    }
    assert {k: len(v) for k, v in source_names.items()} == source_legend_counts
    assert len(thinkcell_extended_payload['slides']) == 64
    checked = 0
    for slide_number, slide in enumerate(thinkcell_extended_payload['slides'], 1):
        items = [c for c in slide['items'] if c.get('type') == 'chart']
        legends = {json.loads(c['chartData'])['id']: json.loads(c['chartData'])
                   for c in items if c.get('chartType') == 'legend'}
        assert len(legends) >= source_legend_counts.get(slide_number, 0), (
            f'Слайд {slide_number}: легенд меньше, чем видимых легенд исходника'
        )
        actual_names = Counter(
            tuple(''.join(label['text']) for label in legend['labels'])
            for legend in legends.values()
        )
        missing_names = Counter(source_names.get(slide_number, [])) - actual_names
        assert not missing_names, f'Слайд {slide_number}: потеряны подписи/порядок легенд {missing_names}'
        linked = set()
        for chart in items:
            if chart.get('chartType') == 'legend':
                continue
            data = json.loads(chart['chartData'])
            options = data.get('contexts', {}).get('legend', {})
            if not options.get('detached'):
                continue
            legend_id = options['externalId']
            assert legend_id in legends, 'Отсутствует внешняя легенда диаграммы'
            legend = legends[legend_id]
            assert legend['labels'], 'Легенда не содержит подписей'
            indexes = []
            for label in legend['labels']:
                index = label['datasetIndex']
                assert 0 <= index < len(data['datasets'])
                assert ''.join(label['text']) == data['datasets'][index]['label']
                indexes.append(index)
            assert len(indexes) == len(set(indexes)), 'Ряд дублируется в легенде'
            linked.add(legend_id)
            checked += 1
        assert linked == set(legends), 'Легенда потеряла связь с диаграммой'
    assert checked > 0, 'Исходник не проверяет внешние легенды'


@pytest.fixture(scope='module')
def thinkcell_extended_source():
    source = Path(__file__).resolve().parents[1] / 'data/pptx/thinkcell/thinkcell-extended-source.pptx'
    assert sha256(source.read_bytes()).hexdigest() == 'a5b2e188f5c3a0511f08ba77bb95da89778a70ec178d358557ed2c480cfcb4fe'
    return source


@pytest.fixture(scope='module')
def _thinkcell_extended_import(api_client, auth_token, thinkcell_extended_source):
    return _convert_pptx(api_client, auth_token, thinkcell_extended_source)


@pytest.fixture
def thinkcell_extended_payload(_thinkcell_extended_import):
    return deepcopy(_thinkcell_extended_import)


def test_thinkcell_mekko_preserves_distinct_category_label_types(thinkcell_extended_payload):
    """C03: extended62/OLE61 chart7, шесть комбинаций исходных OOXML полей."""
    expected = [[98, 64, 69, 69, 69, 69, 69],
                [31, 32, 59, 59, 59, 59, 59],
                [21, 24, 32, 32, 32, 32, 32]]
    charts = [json.loads(c['chartData'])
              for c in _native_charts(thinkcell_extended_payload['slides'][61])
              if c['chartType'] in {'mekko', 'mekkoNonPercent'}]
    matching = [c for c in charts if [d['values'] for d in c['datasets']] == expected]
    assert len(matching) == 1
    data = matching[0]
    axis = data['chartOptions']['indexAxis']
    types = data['chartOptions']['scales'][axis]['labelsTypes']
    assert len(types) == 7
    # Категория; значение; процент; категория+значение; категория+процент; все поля.
    assert types[:6] == [0, 1, 2, 3, 4, 5]


@pytest.mark.parametrize('slide_number,count', [
    (14, 2), (15, 1), (16, 1), (17, 1), (18, 1), (19, 4), (20, 1),
    (21, 2), (22, 2), (23, 1), (24, 1), (25, 1), (26, 2), (27, 2),
    (28, 22), (29, 8), (31, 12), (32, 12), (33, 24), (34, 12), (35, 20),
    (36, 1), (37, 6), (38, 1), (39, 4), (40, 3), (41, 11), (42, 10),
    (43, 9), (44, 7), (45, 4), (46, 6), (47, 3), (48, 9), (49, 4),
    (50, 15), (51, 12), (52, 4), (53, 2), (54, 8), (55, 8), (56, 11),
    (57, 10), (58, 5), (59, 1), (60, 7), (61, 2), (62, 2), (63, 20), (64, 1),
])
def test_thinkcell_extended_preserves_sequence_count(thinkcell_extended_payload, slide_number, count):
    """Независимый inventory CSequenceChartSE; pie/scatter не включены в число sequence."""
    assert len(thinkcell_extended_payload['slides']) == 64
    assert len(_native_charts(thinkcell_extended_payload['slides'][slide_number-1])) == count


@pytest.mark.parametrize('first_value,middle_indexes', [(4, [2]), (-1, [2, 4])])
def test_thinkcell_preserves_intermediate_waterfall_totals(thinkcell_extended_payload, first_value, middle_indexes):
    charts = [json.loads(c['chartData']) for c in _native_charts(thinkcell_extended_payload['slides'][60])]
    targets = [c for c in charts if c['datasets'][0]['values'][0] == first_value]
    assert len(targets) == 1
    values = targets[0]['datasets'][0]['values']
    assert len(values) == 7
    for index in middle_indexes:
        assert values[index] == 'e'


def test_thinkcell_range_chart_preserves_numeric_series(thinkcell_extended_payload):
    """Сохранность данных box/whisker проверяется отдельно от отрисовки интервалов."""
    charts = _native_charts(thinkcell_extended_payload['slides'][17])
    assert len(charts) == 1
    datasets = json.loads(charts[0]['chartData'])['datasets']
    assert [d['label'] for d in datasets] == [
        'Maximum (Whisker)', 'Upper quartile (Box)', 'Median',
        'Lower quartile (Box)', 'Minimum (Whisker)']
    assert all(len(d['values']) == 12 for d in datasets)
    assert [d['values'][0] for d in datasets] == [4100, 3800, 3590, 3380, 3250]
    assert [d['values'][-1] for d in datasets] == [4200, 4000, 3770.5, 3541, 3352]


class RelativeScalarLost(ExpectedStageDefect):
    """Импорт потерял видимый сегмент, заданный относительным значением."""


@pytest.mark.xfail(strict=True, raises=RelativeScalarLost,
                   reason='BUG-27674-RELATIVE-SCALAR-LOST: 12 исчезает, итог 889 становится 877')
def test_thinkcell_relative_scalar_preserves_segment_and_total(thinkcell_core_payload):
    """Рязань: relative .12 × extent100 = 12; независимый cached total = 889."""
    charts = [json.loads(c['chartData']) for c in _native_charts(thinkcell_core_payload['slides'][8])]
    targets = [c for c in charts if 'Рязань' in c['dataLabels']]
    assert len(targets) == 1
    chart = targets[0]
    index = chart['dataLabels'].index('Рязань')
    values = {d['label'].strip(): d['values'][index] for d in chart['datasets']}
    if values == {'Виноград': 277, 'Лимон': None, 'Клубника': 600}:
        raise RelativeScalarLost('Относительное значение Лимон=12 потеряно при импорте')
    assert values == {'Виноград': 277, 'Лимон': 12, 'Клубника': 600}
    assert sum(values.values()) == 889


def test_thinkcell_preserves_theme_palette(thinkcell_core_payload):
    """Из theme1.xml исходного PPTX, не из snapshot результата."""
    colors = thinkcell_core_payload['colors']
    expected = ['#156082', '#E97132', '#196B24', '#0F9ED5', '#A02B93', '#4EA72E']
    assert [colors[f'accent{n}'].upper() for n in range(1, 7)] == expected


def test_thinkcell_other_pattern_is_preserved(thinkcell_core_payload):
    charts = [c for c in _mekko_data(thinkcell_core_payload, 'mekkoNonPercent')
              if any(d['label'] == 'Другое' for d in c['datasets'])]
    assert len(charts) == 1
    other = next(d for d in charts[0]['datasets'] if d['label'] == 'Другое')
    # Pattern21 в PPTX показан диагональной штриховкой сверху-слева вниз-вправо.
    assert all(color['colors'][0].get('pattern') == 'diagonallyDown' for color in other['colors'])


def test_thinkcell_composite_preserves_secondary_axis_binding(thinkcell_core_payload):
    """Core5 chart7: line series0 на secondary, оба bar на primary."""
    charts = [c for c in _native_charts(thinkcell_core_payload['slides'][4]) if c['chartType'] == 'compositeBar']
    assert len(charts) == 1
    data = json.loads(charts[0]['chartData'])
    assert [d['options']['type'] for d in data['datasets']] == ['line', 'bar', 'bar']
    assert [d['values'] for d in data['datasets']] == [
        [3.5, 5.3, 4.1], [5.1, 3.9, 7.2], [14.9, 21.8, 35.1],
    ]
    assert data['contexts']['datasetOptions']['barsIsSecondCompositeScale'] is False
    for axis, position in [('y', 'left'), ('y2', 'right')]:
        assert data['chartOptions']['scales'][axis]['display'] is True
        assert data['chartOptions']['scales'][axis]['position'] == position


@pytest.mark.parametrize('source_index,dataset_index', [(4, 1), (5, 2)])
def test_thinkcell_difference_arrow_preserves_endpoints(thinkcell_extended_payload, source_index, dataset_index):
    """Extended23 OLE interval31/32 → scalarGroup157, не соседняя категория."""
    charts = _native_charts(thinkcell_extended_payload['slides'][22])
    assert len(charts) == 1
    arrows = [a for a in json.loads(charts[0]['chartData'])['diffArrows'] if a['isVertical']]
    assert len(arrows) == 2
    targets = [a for a in arrows if a['from']['index'] == source_index]
    assert len(targets) == 1
    assert targets[0]['from'] == {'index':source_index, 'datasetIndex':dataset_index,
                                 'isTotalBar':False, 'vScaleID':'y'}
    assert targets[0]['to'] == {'index':4, 'datasetIndex':0, 'isTotalBar':False, 'vScaleID':'y'}


@pytest.mark.parametrize('first_value,expected', [
    (4, [4, 3, 'e', 4, -1, -3, 7]), (-1, [-1, 3, 'e', 4, 'e', -3, 'e']),
])
def test_thinkcell_waterfall_preserves_positive_and_negative_deltas(thinkcell_extended_payload, first_value, expected):
    charts = [json.loads(c['chartData']) for c in _native_charts(thinkcell_extended_payload['slides'][60])]
    targets = [c for c in charts if c['datasets'][0]['values'][0] == first_value]
    assert len(targets) == 1
    assert targets[0]['datasets'][0]['values'] == expected


@pytest.mark.parametrize('slide_number,dataset_index,category_index,value,color', [
    (61, 0, 1, 3, 'accent1'),
    (16, 0, 1, -4.2, 'accent6'),
    (16, 2, 5, 'e', 'accent1'),
], ids=['positive-palette', 'negative-custom', 'total-custom'])
def test_thinkcell_waterfall_preserves_segment_colors(
    thinkcell_extended_payload, slide_number, dataset_index, category_index, value, color,
):
    """ФТ.5: OLE60/table21 palette5; OLE16 scalar241 theme10, scalar76 theme5."""
    charts = [json.loads(c['chartData'])
              for c in _native_charts(thinkcell_extended_payload['slides'][slide_number - 1])
              if c.get('chartType') == 'waterfall']
    if slide_number == 61:
        charts = [c for c in charts if c['datasets'][0]['values'][0] == 4]
    chart, = charts
    dataset = chart['datasets'][dataset_index]
    assert dataset['values'][category_index] == value
    assert dataset['colors'][category_index] == {
        'colors': [{'value': color, 'light': 0}, {'value': color, 'light': 0}],
    }


def test_thinkcell_grouped_series_preserve_source_colors(thinkcell_core_payload):
    """Core1 chart3.xml c:ser/c:spPr; порядок по семантике рядов, не по draw order."""
    charts = [c for c in _native_charts(thinkcell_core_payload['slides'][0]) if c['chartType'] == 'groupedBar']
    assert len(charts) == 1
    for dataset, expected in zip(json.loads(charts[0]['chartData'])['datasets'], ['accent1','accent2','accent3'], strict=True):
        assert all(color['colors'][0]['value'] == expected for color in dataset['colors'])


class NumberFormatLost(ExpectedStageDefect):
    """Конвертер не переносит поддержанные Editor свойства числового формата."""


class CompositeColorLost(ExpectedStageDefect):
    """Конвертер подменяет цвет исходного ряда комбинированной диаграммы."""


@pytest.mark.xfail(strict=True, raises=NumberFormatLost, reason='BUG-27674-NUMBER-FORMAT-LOST')
@pytest.mark.parametrize('top_half,sign', [(True, 'parentheses'), (False, 'always')], ids=['parentheses', 'plus'])
def test_thinkcell_waterfall_preserves_number_sign_and_separator(thinkcell_core_payload, top_half, sign):
    """Core12 два правых waterfall: OLE chart15/16, sign2/1 и decimalSymbol='.'."""
    charts = [c for c in _native_charts(thinkcell_core_payload['slides'][11])
              if c['chartType']=='waterfall' and c['left']>700 and (c['top']<300)==top_half]
    assert len(charts) == 1
    labels = json.loads(charts[0]['chartData'])['datasets'][0]['labelsOptions']
    assert labels
    if all(label.get('decimalSeparator') is None and label.get('signFormat') is None for label in labels):
        raise NumberFormatLost('decimalSymbol и signDisplay не перенесены в модель Editor')
    for label in labels:
        assert label.get('decimalSeparator') == '.'
        assert label.get('signFormat') == sign


@pytest.mark.xfail(strict=True, raises=CompositeColorLost, reason='BUG-27674-COMPOSITE-COLOR-LOST')
def test_thinkcell_composite_preserves_source_bar_colors(thinkcell_core_payload):
    """Core5 chart24.xml: bars Ряд2 accent2, Ряд3 accent1 (не общий OLE default)."""
    charts = [c for c in _native_charts(thinkcell_core_payload['slides'][4]) if c['chartType']=='compositeBar']
    assert len(charts) == 1
    datasets = json.loads(charts[0]['chartData'])['datasets']
    bars = {d['label']:d for d in datasets if d['options']['type']=='bar'}
    assert set(bars) == {'Ряд 2','Ряд 3'}
    assert all(c['colors'][0]['value']=='accent2' for c in bars['Ряд 2']['colors'])
    if all(c['colors'][0]['value']=='accent3' for c in bars['Ряд 3']['colors']):
        raise CompositeColorLost('Ряд3: исходный accent1 заменён на accent3')
    assert all(c['colors'][0]['value']=='accent1' for c in bars['Ряд 3']['colors'])
