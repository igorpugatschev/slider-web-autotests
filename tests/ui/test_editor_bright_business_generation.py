"""28664: оба пользовательских входа ИИ сохраняют текст Bright business."""
import json
import re
import time
import os
from filelock import FileLock
from utils.ui_runtime import RoleCredentialSpec
from utils.api_steps import authorized_get
from pathlib import Path

import pytest
from playwright.sync_api import expect
from tests.ui.editor_content_helpers import get_presentation_json, delete_presentation, wait_for_presentation_json

pytestmark = [pytest.mark.ui, pytest.mark.ai, pytest.mark.ai_transport]


@pytest.fixture(scope="session")
def primary_ui_role(primary_ui_role):
    prefix = os.environ.get('QA_BRIGHT_ACCOUNT_PREFIX')
    if not prefix:
        return primary_ui_role
    assert prefix in {'VALID','SECOND','THIRD'}
    return RoleCredentialSpec('BRIGHT_TEST_ACCOUNT',prefix+'_EMAIL',prefix+'_PASSWORD',1)


@pytest.fixture(scope="session")
def headed_desktop_slot():
    # Единственный физический desktop не даёт двум окнам одновременно иметь фокус.
    root = Path.home() / '.cache/slider-qa/headed-ai-desktop'
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    with FileLock(root / 'active-window.lock', timeout=2400):
        yield


@pytest.fixture(scope="session")
def browser_type_launch_args(browser_type_launch_args, headed_desktop_slot):
    # Долгая генерация проверяется в видимом несвёрнутом окне.
    return {**browser_type_launch_args, "headless": False}


@pytest.fixture
def ai_budget_ready(api_client, auth_token):
    response = authorized_get(api_client,'/api/tokens',auth_token,params={'mode':'get'})
    assert response.status_code == 200
    amount = response.json().get('data',{}).get('amount',0)
    # Резерв на подготовку и создание обычной структуры8–10слайдов, без картинок.
    assert amount >= 75, f'TEST_DATA_LIMITATION: для полного прогона нужен резерв75токенов, доступно{amount}'
    return amount


def _plain(value):
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "".join(_plain(x) for x in value)
    if isinstance(value, dict):
        return value.get("text", "") if value.get("type") == "text" else _plain(value.get("content", []))
    return ""


def _text_items(value):
    if isinstance(value, dict):
        if value.get("type") == "text" and "value" in value:
            yield value
        else:
            for child in value.values():
                yield from _text_items(child)
    elif isinstance(value, list):
        for child in value:
            yield from _text_items(child)


def _select_bright(page, public_catalog=False):
    if not public_catalog:
        ready = page.get_by_text("Готовые шаблоны", exact=True)
        expect(ready).to_be_visible(timeout=30000)
        ready.click()
    image = page.locator('img[src*="%2F353%2Fcover_img"], img[src*="/353/cover_img"]')
    page.mouse.move(380, 650)
    for _ in range(40):
        if image.count():
            break
        page.mouse.wheel(0, 750)
        page.wait_for_timeout(500)
    expect(image).to_have_count(1, timeout=30000)
    image.scroll_into_view_if_needed()
    expect(image).to_be_visible(timeout=30000)
    if public_catalog:
        card = image.locator('xpath=ancestor::div[.//button[contains(., "Использовать")]][1]')
        card.hover()
        card.get_by_role('button',name='Использовать',exact=True).click()
    else:
        image.click()
    create = page.get_by_text("Создать презентацию", exact=True).filter(visible=True)
    expect(create).to_have_count(1, timeout=30000)
    expect(create).to_have_attribute('href', re.compile(r'presentation_id=3579(?:&|$)'), timeout=30000)
    create.click()


def _install_owned_guard(page, qa_owned_resources, owned, report, result):
    def protect_source(route):
        # Допускаются исключительно создание id_pres=0 и сохранение уже доказанной копии.
        # LoadSlidesStore.setPresentation (stage L410–418) сбрасывает ID шаблона в0.
        try:
            body = route.request.post_data_json or {}
        except Exception:
            route.abort('blockedbyclient'); return
        if str(body.get('mode', '')).lower() == 'get':
            route.continue_(); return
        try:
            target = int(body.get('id_pres', -1))
        except (TypeError, ValueError):
            route.abort('blockedbyclient'); return
        if target == 0 or (target in owned and target != 3579):
            route.continue_()
        else:
            result.setdefault('protected_writes', []).append(target)
            route.abort('blockedbyclient')

    def record_created(response):
        if '/api/rest_presentation' not in response.url or response.request.method != 'POST':
            return
        try:
            body = response.request.post_data_json or {}
            if str(body.get('mode', '')).lower() != 'set' or int(body.get('id_pres', -1)) != 0:
                return
            data = response.json()
            new_id = int(data.get('presentation_id', 0))
            if data.get('success') and new_id > 0 and new_id != 3579 and new_id not in owned:
                qa_owned_resources.created('presentation', new_id); owned.append(new_id)
                (report/'owned-ids.json').write_text(json.dumps(owned))
        except (ValueError, TypeError):
            return
    page.route('**/api/rest_presentation', protect_source)
    page.on('response', record_created)


def _await_created_receipt(page, resources, presentation_id):
    """URL может обновиться раньше доставки callback ответа создания."""
    deadline = time.monotonic() + 15
    while ('presentation', str(presentation_id)) not in resources.ids and time.monotonic() < deadline:
        page.wait_for_timeout(100)
    resources.require_owned('presentation', presentation_id)


def _render_slides(page, report, stage):
    slides = page.locator('[role="button"][data-id][data-order]')
    ids = slides.evaluate_all('nodes => nodes.map(n => n.getAttribute("data-id"))')
    results = []
    for order, sid in enumerate(ids):
        page.locator(f'[role="button"][data-id="{sid}"][data-order]').click()
        text = page.locator('#editorLayer [role="textbox"][data-text-id]')
        expect(text.first).to_be_attached(timeout=30000)
        page.evaluate('document.fonts.ready')
        blocks = text.evaluate_all("""nodes => nodes.map(n => {
            const s=getComputedStyle(n), r=n.getBoundingClientRect();
            const range=document.createRange(); range.selectNodeContents(n);
            const glyph=range.getBoundingClientRect();
            return {id:n.getAttribute('data-text-id'), text:n.innerText,
                width:r.width,height:r.height,glyphWidth:glyph.width,glyphHeight:glyph.height,
                display:s.display,visibility:s.visibility,opacity:s.opacity,color:s.color,
                fontSize:s.fontSize};
        })""")
        results.append({"slide_id": sid, "order": order+1, "blocks": blocks})
        page.locator('#editorLayer').screenshot(path=str(report/f'{stage}-slide-{order+1}.png'))
    return results


@pytest.mark.concurrent_safe("owned")
@pytest.mark.parametrize("entry", ["dashboard", "editor"])
def test_bright_business_ai_text_survives_both_entries(authed_page, ui_base_url,
        api_client, auth_token, qa_owned_resources, qa_artifact_dir, entry, ai_budget_ready):
    """Тема исходного бага; генерация, нумерация, текст и повторное открытие."""
    page = authed_page
    report = qa_artifact_dir
    report.mkdir(parents=True, exist_ok=True)
    result = {"entry": entry, "template_id": 353, "template_presentation_id": 3579, "requested_id": 3759, "prompt": "Автопром России",
              "presentation_id": None, "network_errors": [], "page_errors": [], "checks": []}
    result['browser_user_agent'] = page.evaluate('navigator.userAgent')
    owned = []
    def progress(stage):
        (report/'progress.json').write_text(json.dumps({'entry':entry,'stage':stage,'url':page.url}))
    progress('start')
    _install_owned_guard(page, qa_owned_resources, owned, report, result)
    page.on('pageerror', lambda e: result['page_errors'].append(str(e)))
    page.on('response', lambda r: result['network_errors'].append(
        {'path': r.url.split('?')[0], 'status': r.status}) if r.status >= 400 else None)
    try:
        page.goto(f'{ui_base_url}/dashboard/presentations', wait_until='load', timeout=90000)
        page.wait_for_load_state('networkidle', timeout=30000)
        progress('dashboard-ready')
        if entry == "editor":
            page.get_by_role('link',name='Шаблоны',exact=True).click()
            page.wait_for_url('**/dashboard/templates**',timeout=30000)
            _select_bright(page, public_catalog=True)
            page.wait_for_url('**/dashboard/edit_pres?**', timeout=180000)
            pid = int(re.search(r'presentation_id=(\d+)', page.url).group(1))
            # URL источника допустим до первого save, но никогда не получает ownership.
            if pid != 3579:
                _await_created_receipt(page, qa_owned_resources, pid)
            expect(page.locator('#editorLayer')).to_be_visible(timeout=90000)
            expect(page.locator('#initial-loader')).to_be_hidden(timeout=90000)
            create = page.locator('button#guide-create-presentation[data-modal-type="ai"]')
            expect(create).to_be_enabled(timeout=60000); create.click()
            page.locator('#choose_file_type').get_by_text('Презентацию', exact=True).click()
            ai = page
        else:
            page.get_by_role('button', name='Создать с ИИ Создать презентацию с помощью ИИ', exact=True).click()
            ai = page.locator('iframe[src*="/dashboard/create_ai"]').content_frame
        progress('ai-form-wait')
        prompt = ai.locator('textarea#editContent')
        expect(prompt).to_be_visible(timeout=60000); prompt.fill('Автопром России')
        ai.locator('#guide-create-presentation-picture').get_by_text('Нет', exact=True).click()
        progress('request-structure')
        page.bring_to_front()
        result['structure_window'] = page.evaluate('({visibility:document.visibilityState,focus:document.hasFocus()})')
        assert not ai.get_by_text('Недостаточно токенов Slider для генерации.', exact=False).is_visible(), 'TEST_DATA_LIMITATION: недостаточно токенов Slider'
        ai.locator('#guide-create-presentation-btn').click()
        if entry == 'dashboard':
            choose = ai.get_by_role('button', name='Выбрать шаблон', exact=True)
            expect(choose).to_be_enabled(timeout=300000); choose.click()
            progress('select-template')
            _select_bright(page)
        else:
            generate = page.locator('#guide-create-presentation-final-btn')
            expect(generate).to_be_enabled(timeout=600000); generate.click()
        page.wait_for_url('**/dashboard/edit_pres?**', timeout=240000)
        progress('generation')
        print(f'28664 {entry}: генерация началась', flush=True)
        expect(page.locator('#editorLayer')).to_be_visible(timeout=90000)
        page.bring_to_front()
        result['window_start'] = page.evaluate('({visibility:document.visibilityState,focus:document.hasFocus()})')
        spinners = page.locator('[data-order] [class*="generatingBorderSpinner"]')
        expect(spinners.first).to_be_visible(timeout=60000)
        expect(page.locator('button#guide-create-presentation[data-modal-type="ai"]')).to_be_enabled(timeout=1200000)
        expect(spinners).to_have_count(0, timeout=60000)
        result['window_end'] = page.evaluate('({visibility:document.visibilityState,focus:document.hasFocus()})')
        progress('generation-complete')
        page.wait_for_url(lambda u: bool(re.search(r'presentation_id=(\d+)',str(u))) and re.search(r'presentation_id=(\d+)',str(u)).group(1) != '3579', timeout=120000)
        pid = int(re.search(r'presentation_id=(\d+)', page.url).group(1))
        assert pid != 3579, 'Редактор должен сохранить собственную копию'
        _await_created_receipt(page, qa_owned_resources, pid)
        result['presentation_id'] = pid
        ui_ids = set(page.locator('[role="button"][data-id][data-order]').evaluate_all('ns => ns.map(n => String(n.getAttribute("data-id")))'))
        data = wait_for_presentation_json(page, api_client, auth_token, pid,
            lambda d: {str(s.get('id')) for s in d.get('slides', [])} == ui_ids and all(
                not s.get('isGenerating') for s in d.get('slides', [])),
            description='все завершённые слайды сохранены', timeout_ms=120000)
        (report/'generated.json').write_text(json.dumps(data, ensure_ascii=False))
        before = _render_slides(page, report, 'generated')
        result['generated_render'] = before
        page.reload(wait_until='domcontentloaded')
        expect(page.locator('#editorLayer')).to_be_visible(timeout=90000)
        expect(page.locator('#initial-loader')).to_be_hidden(timeout=90000)
        persisted = get_presentation_json(api_client, auth_token, pid)
        (report/'reopened.json').write_text(json.dumps(persisted, ensure_ascii=False))
        after = _render_slides(page, report, 'reopened')
        result['reopened_render'] = after
        for label, document, rendered in [('generation',data,before), ('reopen',persisted,after)]:
            items = list(_text_items(document.get('slides', [])))
            numbers = [_plain(x['value']).strip() for x in items if re.fullmatch(r'0[1-6]', _plain(x['value']).strip())]
            empty = [x.get('id') for x in items if not _plain(x['value']).strip()]
            hidden = [b for s in rendered for b in s['blocks'] if b['text'].strip() and
                (b['width'] <= 0 or b['height'] <= 0 or b['glyphWidth'] <= 0 or
                 b['display'] == 'none' or b['visibility'] != 'visible' or b['opacity'] == '0')]
            result['checks'].append({'stage':label, 'slides':len(document.get('slides',[])),
                'text_blocks':len(items),'numbers':numbers,'empty':empty,'hidden':hidden})
        assert len(data.get('slides', [])) >= 2, 'Презентация не сгенерирована'
        assert [_plain(x['value']) for x in _text_items(data['slides'])] == [
            _plain(x['value']) for x in _text_items(persisted['slides'])], 'Текст изменился после открытия'
        assert all(x['text_blocks'] and not x['empty'] and not x['hidden'] for x in result['checks']), 'Пустой или невидимый текст'
    finally:
        (report/'last-ui.txt').write_text(page.locator('body').inner_text())
        (report/'dom.html').write_text(page.content())
        (report/'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2))
        try: page.screenshot(path=str(report/'last.png'))
        except Exception: pass
        for pid in owned:
            assert pid != 3579, 'Запрещена очистка исходного шаблона'
            qa_owned_resources.require_owned('presentation',pid)
            delete_presentation(api_client, auth_token, pid, owner=qa_owned_resources.namespace, raise_on_failure=True)


@pytest.mark.concurrent_safe("readonly")
def test_bright_business_account_readiness(authed_page, ui_base_url):
    """Короткая проверка двух изолированных браузеров до дорогой генерации."""
    authed_page.goto(f'{ui_base_url}/dashboard/presentations', wait_until='domcontentloaded')
    expect(authed_page.get_by_role('heading', name='Презентации', exact=True).first).to_be_visible(timeout=60000)
    expect(authed_page.get_by_role('button', name='Создать с ИИ Создать презентацию с помощью ИИ', exact=True)).to_be_enabled(timeout=30000)

