"""28930: список семейств, начертания и копирование оформления текста."""
import json
import os
from pathlib import Path

import pytest
from playwright.sync_api import expect

from tests.ui.editor_content_helpers import create_disposable_presentation, get_presentation_json
from tests.ui.test_editor_custom_fonts import _open_style_settings, _select_style, STYLE_MAIN
from tests.ui.test_editor_user_fonts import _font_catalog

REPORT = Path(os.environ.get('QA_28930_REPORT','.reports/font-variants'))
from utils.test_layer_contracts import ExpectedStageDefect

class FontPainterBlockNotApplied(ExpectedStageDefect):
    """Кисть скопировала оформление, но не применила его к рамке блока."""

class LegacyUnusedFontsRequested(ExpectedStageDefect):
    """Исторический список вызывает загрузку неиспользуемых шрифтов."""

class ColdFontSettingsNull(ExpectedStageDefect):
    """Настройки читают length неинициализированного каталога пользователя."""

@pytest.fixture
def browser_context_args(browser_context_args):
    if os.environ.get('QA_FONT_VIDEO')=='1':
        return {**browser_context_args,'record_video_dir':str(REPORT/'videos'),'record_video_size':{'width':1440,'height':900}}
    return browser_context_args


@pytest.fixture(scope='session')
def browser_type_launch_args(browser_type_launch_args):
    executable = os.environ.get('SLIDER_QA_CHROMIUM_EXECUTABLE')
    return {**browser_type_launch_args, **({'executable_path':executable} if executable else {})}

from tests.ui.editor_content_helpers import set_presentation_json, wait_for_presentation_json, open_editor
from tests.ui.helpers.presentation_fixtures import _format_painter_presentation_json, _text_item
from tests.ui.test_editor_format_painter import (
    _build_pm_with_segments, _persisted_item, _select_text_block_frame,
    _click_visible_brush_button, _select_text_range, _text_item_leaves, _drag_select_text_range,
    editor_format_painter_presentation,
)

COPY_CASES=[('whole-italic','whole','400','italic'),('whole-bolditalic','whole','700','italic'),
            ('whole-regular','whole','400','normal'),('range-italic','range','400','italic'),
            ('range-bolditalic','range','700','italic'),('range-regular','range','400','normal')]

def _variant_payload():
    payload=_format_painter_presentation_json()
    for font in payload['fonts'].values():
        font.update(fontFamily='Arial',fontStyle='normal')
    items=[]
    for index,(name,scope,weight,style) in enumerate(COPY_CASES):
        source_id=3000+index*2
        for is_target in (False,True):
            target_weight='700' if weight=='400' else '400'
            item=_text_item(id=source_id+int(is_target),fontFamily='Arial',fontSize=26,
                fontWeight=target_weight if is_target else weight,
                fontStyle=('italic' if style=='normal' else 'normal') if is_target else style,
                value=_build_pm_with_segments([('alpha beta gamma delta' if is_target else 'source text sample',[])]),
                top=80+index*150,left=950 if is_target else 120,width=650,height=100,zIndex=len(items)+1)
            items.append(item)
    payload['slides'][0].update(items=items,itemCount=len(items),maxLayer=len(items))
    payload['maxId']=max(item['id'] for item in items)+1
    return payload

def _leaf_effective(item,needle):
    found=[]
    for text,marks,attrs in _text_item_leaves(item['value']):
        attrs=attrs.get('textStyle',{})
        if needle in text:
            found.append({'text':text,'style':attrs.get('fontStyle') or ('italic' if 'italic' in marks else item.get('fontStyle','normal')),
                'weight':str(attrs.get('fontWeight') or ('700' if 'bold' in marks else item.get('fontWeight','400')))})
    return found

@pytest.mark.ui
@pytest.mark.xfail(condition=os.environ.get('QA_COPY_SCOPE')!='range' and os.environ.get('QA_FONT_WHOLE_APPLY','frame')=='frame',strict=True,raises=FontPainterBlockNotApplied,reason='BUG-24182-FORMAT-PAINTER-BLOCK-APPLY-NOOP: включён в scope 28930')
def test_font_variant_copy_whole_and_range(authed_page,ui_base_url,api_client,auth_token):
    page=authed_page
    REPORT.mkdir(parents=True,exist_ok=True)
    presentation_id=int(os.environ['QA_VARIANT_PRESENTATION_ID']) if os.environ.get('QA_VARIANT_PRESENTATION_ID') else create_disposable_presentation(api_client,auth_token)
    payload=_variant_payload()
    set_presentation_json(api_client,auth_token,presentation_id,payload)
    prepared=get_presentation_json(api_client,auth_token,presentation_id)
    assert prepared['slides'][0]['items']==payload['slides'][0]['items'], 'Не сохранилась подготовка фикстуры'
    REPORT.joinpath('copy-id.txt').write_text(str(presentation_id))
    events,errors=[],[]
    page.on('response',lambda r: events.append({'path':r.url.split('?')[0],'status':r.status}) if r.status>=400 else None)
    page.on('console',lambda m: errors.append(m.text) if m.type=='error' else None)
    results=[]
    try:
        open_editor(page,f'{ui_base_url}/dashboard/edit_pres?presentation_id={presentation_id}')
        expect(page.locator('#editorLayer [data-type="text"][data-id="3000"]')).to_be_visible(timeout=60000)
        expect(page.locator('#editorLayer [data-cur-board="current"]')).to_be_in_viewport(ratio=0.99,timeout=30000)
        REPORT.joinpath('copy-dom.html').write_text(page.locator('#editorLayer').evaluate('(n)=>n.outerHTML'))
        for index,(name,scope,weight,style) in enumerate(COPY_CASES):
            if os.environ.get('QA_COPY_SCOPE') and scope!=os.environ['QA_COPY_SCOPE']: continue
            if os.environ.get('QA_COPY_CASES') and name not in os.environ['QA_COPY_CASES'].split(','):continue
            source_id=3000+index*2; target_id=source_id+1
            try:
                page.keyboard.press('Escape')
                if scope=='range':
                    _drag_select_text_range(page,source_id,start=7,length=4)
                    assert page.evaluate('() => window.getSelection()?.toString()')=='text'
                    page.keyboard.press(os.environ.get('QA_FONT_COPY_MODIFIER','Control')+'+Alt+C')
                    from tests.ui.test_editor_format_painter import _format_painter_snapshot
                    copied=_format_painter_snapshot(page)
                    REPORT.joinpath(name+'-copied.json').write_text(json.dumps(copied,ensure_ascii=False))
                    assert copied['copied']['itemId']==source_id and copied['copied']['marks'], copied
                    _drag_select_text_range(page,target_id,start=6,length=10)
                    assert page.evaluate('() => window.getSelection()?.toString()')=='beta gamma'
                    before=_format_painter_snapshot(page)
                    assert before['selectedItemIds']==[target_id], before
                    REPORT.joinpath(name+'-before-paste.json').write_text(json.dumps(before,ensure_ascii=False))
                    page.keyboard.press(os.environ.get('QA_FONT_COPY_MODIFIER','Control')+'+Alt+V')
                else:
                    whole_apply=os.environ.get('QA_FONT_WHOLE_APPLY','frame')
                    assert whole_apply in {'frame','keyboard','marquee'}
                    # Общий hotkey использует mod: Command на macOS, Control на остальных ОС.
                    whole_modifier=os.environ.get('QA_FONT_COPY_MODIFIER') or (
                        'Meta' if page.evaluate('() => /Mac/i.test(navigator.platform)') else 'Control')
                    _select_text_block_frame(page,source_id)
                    if whole_apply=='keyboard':
                        page.keyboard.press(whole_modifier+'+Alt+C')
                    else:
                        _click_visible_brush_button(page)
                    from tests.ui.test_editor_format_painter import _format_painter_snapshot
                    REPORT.joinpath(name+'-copied.json').write_text(json.dumps(_format_painter_snapshot(page),ensure_ascii=False))
                    if whole_apply=='marquee':
                        target=page.locator(f'#editorLayer #item_parent[data-id="{target_id}"]')
                        box=target.bounding_box();assert box
                        page.mouse.move(box['x']-5,box['y']-5)
                        page.mouse.down()
                        page.mouse.move(box['x']+box['width']+5,box['y']+box['height']+5,steps=12)
                        page.mouse.up()
                    else:
                        _select_text_block_frame(page,target_id)
                        if whole_apply=='keyboard':
                            page.keyboard.press(whole_modifier+'+Alt+V')
                    REPORT.joinpath(name+'-applied.json').write_text(json.dumps(_format_painter_snapshot(page),ensure_ascii=False))
                expected_text='beta gamma' if scope=='range' else 'alpha beta gamma delta'
                def matches(value):
                    target=_persisted_item(value,target_id)
                    leaves=_leaf_effective(target,expected_text)
                    return bool(leaves) and all(row['style']==style and row['weight']==weight for row in leaves)
                actual=wait_for_presentation_json(page,api_client,auth_token,presentation_id,matches,
                    description=f'{name}: ожидаемое начертание сохранено',timeout_ms=20000)
                target=_persisted_item(actual,target_id)
                if scope=='whole':
                    original=_persisted_item(payload,target_id)
                    page.keyboard.press('Escape')
                    page.get_by_role('button',name='Undo action',exact=True).click()
                    wait_for_presentation_json(page,api_client,auth_token,presentation_id,
                        lambda p:bool(_leaf_effective(_persisted_item(p,target_id),expected_text)) and
                        all(r['style']==original['fontStyle'] and r['weight']==original['fontWeight']
                            for r in _leaf_effective(_persisted_item(p,target_id),expected_text)),
                        description=name+': Undo возвращает исходное начертание',timeout_ms=20000)
                    page.get_by_role('button',name='Redo action',exact=True).click()
                    wait_for_presentation_json(page,api_client,auth_token,presentation_id,matches,
                        description=name+': Redo возвращает скопированное начертание',timeout_ms=20000)
                    REPORT.joinpath(name+'-history.json').write_text(json.dumps({'undo':'PASS','redo':'PASS'}))
                if scope=='range':
                    outside=_leaf_effective(target,'alpha ')+_leaf_effective(target,' delta')
                    original=_persisted_item(payload,target_id)
                    assert outside and all(r['style']==original['fontStyle'] and r['weight']==original['fontWeight'] for r in outside),outside
                results.append({'case':name,'status':'PASS','target_id':target_id})
            except Exception as error:
                results.append({'case':name,'status':'FAIL','target_id':target_id,'error':str(error)[:1800]})
            REPORT.joinpath(name+'-actual.json').write_text(json.dumps(get_presentation_json(api_client,auth_token,presentation_id),ensure_ascii=False))
            page.keyboard.press('Escape')
            REPORT.joinpath('copy-results.json').write_text(json.dumps(results,ensure_ascii=False))
            print(f'COPY {name}: {results[-1]["status"]}',flush=True)
        if any(row['case']=='range-regular' and row['status']=='PASS' for row in results):
            page.keyboard.press('Escape')
            page.get_by_role('button',name='Undo action',exact=True).click()
            wait_for_presentation_json(page,api_client,auth_token,presentation_id,
                lambda p:any(r['style']=='italic' and r['weight']=='700' for r in _leaf_effective(_persisted_item(p,3011),'beta gamma')),
                description='Undo копирования диапазона',timeout_ms=20000)
            page.get_by_role('button',name='Redo action',exact=True).click()
            wait_for_presentation_json(page,api_client,auth_token,presentation_id,
                lambda p:any(r['style']=='normal' and r['weight']=='400' for r in _leaf_effective(_persisted_item(p,3011),'beta gamma')),
                description='Redo копирования диапазона',timeout_ms=20000)
            REPORT.joinpath('copy-history.json').write_text(json.dumps({'status':'PASS','undo':'PASS','redo':'PASS'}))
        saved=get_presentation_json(api_client,auth_token,presentation_id)
        REPORT.joinpath('copy-saved.json').write_text(json.dumps(saved,ensure_ascii=False))
        page.reload(wait_until='domcontentloaded')
        expect(page.locator('#editorLayer [data-cur-board="current"]')).to_be_in_viewport(ratio=0.99,timeout=30000)
        assert get_presentation_json(api_client,auth_token,presentation_id)['slides'][0]['items']==saved['slides'][0]['items']
        page.screenshot(path=str(REPORT/'copy-reopened.png'),timeout=60000)
        failures=[r for r in results if r['status']=='FAIL']
        if failures and all(r['case'].startswith('whole-') and r['error'].startswith('Presentation JSON') for r in failures):raise FontPainterBlockNotApplied(str(failures))
        assert not failures,failures
    finally:
        REPORT.joinpath('copy-errors.json').write_text(json.dumps({'errors':errors,'network':events},ensure_ascii=False))
        REPORT.joinpath('copy-last-ui.txt').write_text(page.locator('body').inner_text())
        REPORT.joinpath('copy-controls.json').write_text(json.dumps(page.locator('#editContent, [role="menuitem"], [title]').evaluate_all('nodes=>nodes.map(n=>({title:n.getAttribute("title"),text:n.innerText,html:n.outerHTML.slice(0,7000)}))'),ensure_ascii=False))
        page.screenshot(path=str(REPORT/'copy-last.png'),timeout=60000)

from utils.ui_runtime import RoleCredentialSpec

@pytest.fixture(scope='session')
def primary_ui_role(primary_ui_role):
    prefix=os.environ.get('QA_FONT_CREDENTIAL_PREFIX')
    if not prefix:
        return primary_ui_role
    assert prefix in {'VALID','SECOND','THIRD'}
    return RoleCredentialSpec('FONT_QA_ACCOUNT',prefix+'_EMAIL',prefix+'_PASSWORD',1)

def _select_font_text_range(page, item_id, *, start, length):
    """Нативное выделение без платформенно неоднозначного Home."""
    from tests.ui.test_editor_format_painter import _focus_text_item
    editor = page.locator(f'#editorLayer [role="textbox"][data-text-id="{item_id}"]').first
    if start == 0 and length == len(editor.inner_text()) and length > 0:
        _focus_text_item(page, item_id)
        page.keyboard.press('ControlOrMeta+A')
    elif length > 0:
        _drag_select_text_range(page, item_id, start=start, length=length)
    else:
        _select_text_range(page, item_id, start=start, length=length)
    diagnostic = page.evaluate('() => ({text:window.getSelection()?.toString(), anchor:window.getSelection()?.anchorOffset, focus:window.getSelection()?.focusOffset, active:document.activeElement?.outerHTML?.slice(0,1600)})')
    REPORT.joinpath(f'range-{item_id}-{start}-{length}.json').write_text(json.dumps(diagnostic,ensure_ascii=False))
    page.wait_for_function('length => (window.getSelection()?.toString() || "").length === length', arg=length, timeout=10000)


@pytest.mark.ui
def test_font_toolbar_inheritance_and_inline(authed_page,ui_base_url,api_client,auth_token):
    """Быстрое меню отражает эффективное начертание, включая явное снятие."""
    page=authed_page
    REPORT.mkdir(parents=True,exist_ok=True)
    pres=create_disposable_presentation(api_client,auth_token)
    payload=_variant_payload()
    items=payload['slides'][0]['items'][:4]
    for index,item in enumerate(items):
        item.update(left=200,top=100+index*180,fontStyle='italic',fontWeight='700')
        item['value']=_build_pm_with_segments([('alpha beta gamma delta',[])])
    items[1]['value']=_build_pm_with_segments([('alpha ',[]),('beta gamma',[{'type':'textStyle','attrs':{'fontStyle':'normal','fontWeight':'400'}}]),(' delta',[])])
    items[2].update(fontStyle='normal',fontWeight='400')
    payload['slides'][0].update(items=items,itemCount=4)
    payload['customFontFamilies']=[]
    set_presentation_json(api_client,auth_token,pres,payload)
    REPORT.joinpath('toolbar-id.txt').write_text(str(pres))
    results=[]
    open_editor(page,f'{ui_base_url}/dashboard/edit_pres?presentation_id={pres}')
    expect(page.locator('#editorLayer [data-cur-board="current"]')).to_be_in_viewport(ratio=0.99,timeout=30000)
    for name,item_id,start,length,bold,italic in [
        ('inherited-frame',3000,None,None,True,True),
        ('inherited-range',3000,6,10,True,True),
        ('inline-normal-range',3001,6,10,False,False),
        ('normal-frame',3002,None,None,False,False),
        ('inherited-full',3003,0,22,True,True),
        ('inherited-caret',3000,6,0,True,True),
        ('mixed-selection',3001,0,22,False,False),
    ]:
        if os.environ.get('QA_TOOLBAR_HISTORY_ONLY') == '1': continue
        if os.environ.get('QA_TOOLBAR_CASES') and name not in os.environ['QA_TOOLBAR_CASES'].split(','): continue
        page.keyboard.press('Escape')
        if start is None: _select_text_block_frame(page,item_id)
        else: _select_font_text_range(page,item_id,start=start,length=length)
        page.get_by_role('menuitem',name='Text style',exact=True).filter(visible=True).click()
        actual={key:page.get_by_role('menuitemcheckbox',name=key,exact=True).get_attribute('aria-checked') for key in ('Жирный','Курсив')}
        expected={'Жирный':str(bold).lower(),'Курсив':str(italic).lower()}
        results.append({'case':name,'actual':actual,'expected':expected,'status':'PASS' if actual==expected else 'FAIL'})
        REPORT.joinpath('toolbar-results.json').write_text(json.dumps(results,ensure_ascii=False))
        page.screenshot(path=str(REPORT/(name+'.png')))
        page.get_by_role('menuitem',name='Text style',exact=True).filter(visible=True).click()
    if os.environ.get('QA_TOOLBAR_CASES') and os.environ.get('QA_TOOLBAR_INCLUDE_HISTORY') != '1':
        assert all(r['status']=='PASS' for r in results),results
        return
    # Изменение всего текста, Undo/Redo и повторное открытие.
    page.keyboard.press('Escape')
    _select_font_text_range(page,3003,start=0,length=22)
    page.get_by_role('menuitem',name='Text style',exact=True).filter(visible=True).click()
    page.get_by_role('menuitemcheckbox',name='Курсив',exact=True).click()
    changed=wait_for_presentation_json(page,api_client,auth_token,pres,
        lambda p: bool(_leaf_effective(_persisted_item(p,3003),'alpha beta gamma delta')) and all(x['style']=='normal' for x in _leaf_effective(_persisted_item(p,3003),'alpha beta gamma delta')),
        description='Снятие курсива сохранено',timeout_ms=20000)
    page.keyboard.press('Escape')
    page.get_by_role('button',name='Undo action',exact=True).click()
    wait_for_presentation_json(page,api_client,auth_token,pres,
        lambda p: any(x['style']=='italic' for x in _leaf_effective(_persisted_item(p,3003),'alpha beta gamma delta')),description='Undo курсива',timeout_ms=20000)
    page.get_by_role('button',name='Redo action',exact=True).click()
    wait_for_presentation_json(page,api_client,auth_token,pres,
        lambda p: any(x['style']=='normal' for x in _leaf_effective(_persisted_item(p,3003),'alpha beta gamma delta')),description='Redo курсива',timeout_ms=20000)
    page.reload(wait_until='domcontentloaded')
    expect(page.locator('#editorLayer [data-cur-board="current"]')).to_be_in_viewport(ratio=0.99,timeout=30000)
    assert all(x['style']=='normal' for x in _leaf_effective(_persisted_item(get_presentation_json(api_client,auth_token,pres),3003),'alpha beta gamma delta'))
    results.append({'case':'toggle-undo-redo-reopen','status':'PASS'})
    REPORT.joinpath('toolbar-results.json').write_text(json.dumps(results,ensure_ascii=False))
    assert all(r['status']=='PASS' for r in results),results

@pytest.mark.ui
def test_font_settings_clean_document(authed_page,ui_base_url,api_client,auth_token):
    page=authed_page
    REPORT.mkdir(parents=True,exist_ok=True)
    pres=create_disposable_presentation(api_client,auth_token)
    payload=_variant_payload()
    payload['customFontFamilies']=[]
    set_presentation_json(api_client,auth_token,pres,payload)
    REPORT.joinpath('clean-id.txt').write_text(str(pres))
    errors=[]
    page.on('pageerror',lambda e:errors.append(str(e)))
    page.on('console',lambda m:errors.append(m.text) if m.type=='error' else None)
    try:
        _open_style_settings(page,ui_base_url,pres)
        trigger=page.locator('[title="Стили"] [class*="selectTrigger"]').first
        trigger.click();page.get_by_title(STYLE_MAIN,exact=True).last.click()
        try:
            expect(page.locator('[title="Текст"]')).to_be_visible(timeout=15000)
        except AssertionError:
            if any('Cannot read properties of null' in e for e in errors):raise ColdFontSettingsNull(str(errors))
            raise
        section=page.locator('[title="Текст"]').first
        REPORT.joinpath('clean-main.html').write_text(section.evaluate('(n)=>n.outerHTML'))
        section.locator('[class*="selectTrigger"]').first.click()
        REPORT.joinpath('clean-families.txt').write_text(page.locator('body').inner_text())
        REPORT.joinpath('clean-families.html').write_text(page.locator('body').evaluate('(n)=>n.outerHTML'))
        page.screenshot(path=str(REPORT/'clean-families.png'))
    finally:
        REPORT.joinpath('clean-errors.json').write_text(json.dumps(errors,ensure_ascii=False))
        REPORT.joinpath('clean-last.txt').write_text(page.locator('body').inner_text())
        page.screenshot(path=str(REPORT/'clean-last.png'))

@pytest.mark.ui
def test_font_real_template_controls(authed_page,ui_base_url,api_client,auth_token):
    """Копии текущего Medical и старого Lemon; исходные шаблоны не изменяются."""
    page=authed_page
    REPORT.mkdir(parents=True,exist_ok=True)
    results=[]
    family_lists={}
    originals={}
    requests=[]
    page.on('request',lambda r:requests.append(r.url.split('?')[0]) if r.resource_type=='font' or any(x in r.url for x in ('.ttf','.otf','.woff')) else None)
    for name,template_id in [('old-lemon',3580),('new-medical',14691)]:
        original=get_presentation_json(api_client,auth_token,template_id)
        originals[name]=original
        REPORT.joinpath(name+'-source.json').write_text(json.dumps(original,ensure_ascii=False))
        pres=int(os.environ['QA_REAL_OLD_ID' if name=='old-lemon' else 'QA_REAL_NEW_ID']) if os.environ.get('QA_REAL_OLD_ID' if name=='old-lemon' else 'QA_REAL_NEW_ID') else create_disposable_presentation(api_client,auth_token)
        prepared=json.loads(json.dumps(original))
        prepared['isTemplate']=False
        prepared['title']='QA 28930 '+name
        set_presentation_json(api_client,auth_token,pres,prepared)
        assert len(get_presentation_json(api_client,auth_token,pres)['slides'])==len(prepared['slides'])
        REPORT.joinpath(name+'-id.txt').write_text(str(pres))
        errors=[]
        page.on('console',lambda m:errors.append(m.text) if m.type=='error' else None)
        try:
            open_editor(page,f'{ui_base_url}/dashboard/edit_pres?presentation_id={pres}')
            expect(page.locator('#editorLayer [data-cur-board="current"]')).to_be_in_viewport(ratio=0.99,timeout=30000)
            text=page.locator('#editorLayer #item_parent[data-type="text"]').filter(visible=True).first
            expect(text).to_be_visible(timeout=20000)
            item_id=int(text.get_attribute('data-id'))
            _select_text_block_frame(page,item_id)
            page.locator('[role="toolbar"][aria-label="Text toolbar"] [class*="right_button"]').click()
            expect(page.locator('.dropdown-side-menu').first).to_be_visible(timeout=15000)
            REPORT.joinpath(name+'-sidebar.txt').write_text(page.locator('body').inner_text())
            REPORT.joinpath(name+'-sidebar.html').write_text(page.locator('body').evaluate('(n)=>n.outerHTML'))
            page.screenshot(path=str(REPORT/(name+'-sidebar.png')))
            family=page.locator('.dropdown-side-menu [title="Шрифт"] [class*="selectTrigger"]').first
            family.click()
            picker=page.locator('[class*="dropdownList"]').filter(visible=True).first
            expect(picker).to_be_visible(timeout=20000)
            REPORT.joinpath(name+'-cold-families.txt').write_text(picker.inner_text())
            expect(picker.get_by_title('Roboto Condensed',exact=True)).to_be_visible(timeout=60000)
            page.evaluate('() => document.fonts.ready.then(()=>true)')
            family_lists[name]=picker.locator('[title]').evaluate_all('ns=>ns.map(n=>n.title.replaceAll(String.fromCharCode(34),""))')
            REPORT.joinpath(name+'-families.txt').write_text(picker.inner_text())
            REPORT.joinpath(name+'-families.html').write_text(picker.evaluate('(n)=>n.outerHTML'))
            page.screenshot(path=str(REPORT/(name+'-families.png')))
            family.click()
            # Обычный пользовательский путь к настройкам после просмотра шрифта.
            _open_style_settings(page,ui_base_url,pres)
            trigger=page.locator('[title="Стили"] [class*="selectTrigger"]').first
            trigger.click()
            page.get_by_title(STYLE_MAIN,exact=True).last.click()
            expect(page.locator('[title="Текст"]')).to_be_visible(timeout=15000)
            REPORT.joinpath(name+'-global-main.html').write_text(page.locator('.setting-page').evaluate('(n)=>n.outerHTML'))
            results.append({'case':name,'presentation_id':pres,'status':'REACHED_SIDEBAR'})
        except Exception as e:
            REPORT.joinpath(name+'-failed.txt').write_text(page.locator('body').inner_text())
            REPORT.joinpath(name+'-failed.html').write_text(page.locator('body').evaluate('(n)=>n.outerHTML'))
            page.screenshot(path=str(REPORT/(name+'-failed.png')))
            results.append({'case':name,'presentation_id':pres,'status':'FAIL','error':str(e)[:2000]})
        REPORT.joinpath(name+'-errors.json').write_text(json.dumps(errors,ensure_ascii=False))
        REPORT.joinpath('real-template-results.json').write_text(json.dumps(results,ensure_ascii=False))
    REPORT.joinpath('real-font-requests.json').write_text(json.dumps(requests,ensure_ascii=False))
    assert all(r['status']=='REACHED_SIDEBAR' for r in results),results
    for name,values in family_lists.items():
        assert len(values)==len(set(values)),f'{name}: дублирование семейств'
    used=set()
    def visit(value):
        if isinstance(value,dict):
            if isinstance(value.get('fontFamily'),str):used.add(value['fontFamily'].strip('"'))
            for k,v in value.items():
                if k!='customFontFamilies':visit(v)
        elif isinstance(value,list):
            for v in value:visit(v)
    visit(originals['old-lemon'])
    user=set(_font_catalog(api_client,auth_token))
    legacy_names={font['name'] for font in originals['old-lemon'].get('customFontFamilies',[])}
    unexpected=(set(family_lists['old-lemon'])&legacy_names)-set(family_lists['new-medical'])-used-user
    REPORT.joinpath('family-contract.json').write_text(json.dumps({'old':family_lists['old-lemon'],'new':family_lists['new-medical'],'used_old':sorted(used),'user':sorted(user),'unexpected':sorted(unexpected)},ensure_ascii=False))
    from urllib.parse import unquote
    unused_urls={unquote(ui_base_url+font['url']) for font in originals['old-lemon'].get('customFontFamilies',[]) if font['name'] not in used|user and font.get('url','').startswith('/')}
    unused_requested=sorted({unquote(url) for url in requests}&unused_urls)
    REPORT.joinpath('unused-font-downloads.json').write_text(json.dumps(unused_requested,ensure_ascii=False))
    if unexpected or unused_requested:raise LegacyUnusedFontsRequested(str({'unexpected_families':sorted(unexpected),'unused_downloads':unused_requested}))



@pytest.mark.ui
def test_font_original_pptx_roundtrip(authed_page,ui_base_url,api_client,auth_token):
    """Контроль исходного вложения: импорт, слайд 11, экспорт и повторное чтение."""
    import re
    from urllib.parse import parse_qs,urlsplit
    from pptx import Presentation
    from tests.ui.test_editor_pptx_fidelity import _export_pptx
    source=Path(os.environ['QA_FONT_ORIGINAL_PPTX'])
    page=authed_page
    REPORT.mkdir(parents=True,exist_ok=True)
    with page.expect_response(lambda r:'/api/v1/dashboard/presentation' in r.url and r.request.method=='GET',timeout=60000):
        page.goto(ui_base_url+'/dashboard/presentations',wait_until='domcontentloaded')
    page.get_by_role('button').filter(has_text='Импорт презентации').last.click()
    dialog=page.get_by_role('dialog')
    REPORT.joinpath('import-start.txt').write_text(page.locator('body').inner_text())
    REPORT.joinpath('import-start.html').write_text(page.locator('body').evaluate('(n)=>n.outerHTML'))
    page.screenshot(path=str(REPORT/'import-start.png'))
    expect(dialog).to_be_visible(timeout=15000)
    dialog.locator('input[type="file"]').set_input_files(str(source))
    page.wait_for_url(re.compile(r'presentation_id=[1-9]\d*'),timeout=150000)
    pres=int(parse_qs(urlsplit(page.url).query)['presentation_id'][0])
    REPORT.joinpath('import-id.txt').write_text(str(pres))
    expect(page.locator('#initial-loader')).to_be_hidden(timeout=60000)
    data=get_presentation_json(api_client,auth_token,pres)
    REPORT.joinpath('imported.json').write_text(json.dumps(data,ensure_ascii=False))
    assert len(data['slides'])==17
    REPORT.joinpath('import-dom.html').write_text(page.locator('body').evaluate('(n)=>n.outerHTML'))
    exported=REPORT/'prosvet-exported.pptx'
    _export_pptx(page,exported,timeout=150000)
    deck=Presentation(str(exported))
    assert len(deck.slides)==17
    def runs(slide):
        result=[]
        for shape in slide.shapes:
            if shape.has_text_frame:
                for para in shape.text_frame.paragraphs:
                    for run in para.runs:
                        result.append({'text':run.text,'font':run.font.name,'bold':run.font.bold,'italic':run.font.italic,'xml':run._r.xml})
        return result
    original=Presentation(str(source))
    REPORT.joinpath('slide11-source-runs.json').write_text(json.dumps(runs(original.slides[10]),ensure_ascii=False))
    REPORT.joinpath('slide11-export-runs.json').write_text(json.dumps(runs(deck.slides[10]),ensure_ascii=False))
    # Структурный контроль не выдаётся за визуальную сверку PowerPoint.
    assert ''.join(x['text'] for x in runs(original.slides[10]))==''.join(x['text'] for x in runs(deck.slides[10]))
    page.reload(wait_until='domcontentloaded')
    expect(page.locator('#initial-loader')).to_be_hidden(timeout=60000)
    assert len(get_presentation_json(api_client,auth_token,pres)['slides'])==17

@pytest.mark.ui
def test_font_uploaded_faces_and_new_text(authed_page,ui_base_url,api_client,auth_token):
    """Четыре реальных TTF образуют одно семейство; Bold Italic сохраняется в новом тексте."""
    import re
    from tests.ui.test_editor_custom_fonts import FONT_ADDED
    from tests.ui.test_editor_user_fonts import _font_ids,_delete_fonts
    from tests.ui.test_editor_text_blocks import _create_text_block
    page=authed_page
    REPORT.mkdir(parents=True,exist_ok=True)
    before=_font_catalog(api_client,auth_token)
    pres=create_disposable_presentation(api_client,auth_token)
    payload=_variant_payload();payload['customFontFamilies']=[]
    set_presentation_json(api_client,auth_token,pres,payload)
    REPORT.joinpath('faces-id.txt').write_text(str(pres))
    try:
        open_editor(page,f'{ui_base_url}/dashboard/edit_pres?presentation_id={pres}')
        expect(page.locator('#editorLayer [data-cur-board="current"]')).to_be_in_viewport(ratio=0.99,timeout=30000)
        _select_text_block_frame(page,3000)
        page.locator('[role="toolbar"][aria-label="Text toolbar"] [class*="right_button"]').click()
        family=page.locator('.dropdown-side-menu [title="Шрифт"] [class*="selectTrigger"]').first
        family.click()
        expect(page.locator('[class*="dropdownList"]').filter(visible=True).first).to_be_visible()
        family.click()
        _open_style_settings(page,ui_base_url,pres)
        trigger=page.locator('[title="Стили"] [class*="selectTrigger"]').first
        trigger.click();page.get_by_title(STYLE_MAIN,exact=True).last.click()
        expect(page.locator('#loadFont')).to_be_attached(timeout=15000)
        for suffix in (() if len(before.get('Liberation Sans',[]))==4 else ('Regular','Bold','Italic','BoldItalic')):
            page.locator('#loadFont').set_input_files(str(Path('data/fonts/positive/liberation-sans')/f'LiberationSans-{suffix}.ttf'))
            expect(page.get_by_text(FONT_ADDED,exact=True)).to_be_visible(timeout=30000)
            page.wait_for_function("() => !document.querySelector('#loadFont')?.disabled")
        catalog=_font_catalog(api_client,auth_token)
        REPORT.joinpath('faces-catalog.json').write_text(json.dumps(catalog,ensure_ascii=False))
        assert len(catalog.get('Liberation Sans',[]))==4,catalog.keys()
        section=page.locator('[title="Текст"]').first
        family=section.locator('[class*="selectTrigger"]').first
        family.click()
        picker=page.locator('[class*="dropdownList"]').filter(visible=True).first
        family_names=picker.locator('[title]').evaluate_all('ns=>ns.map(n=>n.getAttribute("title"))')
        REPORT.joinpath('faces-family-names.json').write_text(json.dumps(family_names,ensure_ascii=False))
        selected=[x for x in family_names if x.strip('"')=='Liberation Sans']
        assert len(selected)==1,family_names
        picker.get_by_title(selected[0],exact=True).click()
        style=section.locator('[class*="selectTrigger"]').nth(1)
        style.click()
        picker=page.locator('[class*="dropdownList"]').filter(visible=True).first
        faces=picker.locator('[title]').evaluate_all('ns=>ns.map(n=>({label:n.title,weight:getComputedStyle(n).fontWeight,style:getComputedStyle(n).fontStyle}))')
        REPORT.joinpath('faces-options.json').write_text(json.dumps(faces,ensure_ascii=False))
        page.screenshot(path=str(REPORT/'faces-options.png'))
        assert {(x['weight'],x['style']) for x in faces}=={('400','normal'),('400','italic'),('700','normal'),('700','italic')},faces
        # Отдельная семья только с Italic: отсутствующий normal не предлагается.
        style.click()
        if 'Lato' not in before:
            page.locator('#loadFont').set_input_files(str(Path('data/fonts/positive/Lato-Italic.ttf')))
            expect(page.get_by_text(FONT_ADDED,exact=True)).to_be_visible(timeout=30000)
        family.click()
        picker=page.locator('[class*="dropdownList"]').filter(visible=True).first
        lato=picker.locator('[title]').filter(has_text='Lato').first
        expect(lato).to_be_visible(timeout=30000)
        lato.click()
        style.click()
        picker=page.locator('[class*="dropdownList"]').filter(visible=True).first
        italic_faces=picker.locator('[title]').evaluate_all('ns=>ns.map(n=>({label:n.title,weight:getComputedStyle(n).fontWeight,style:getComputedStyle(n).fontStyle}))')
        REPORT.joinpath('only-italic-options.json').write_text(json.dumps(italic_faces,ensure_ascii=False))
        assert len(italic_faces)==1 and italic_faces[0]['style']=='italic',italic_faces
        style.click()
        family.click()
        picker=page.locator('[class*="dropdownList"]').filter(visible=True).first
        repeated=picker.locator('[title]').evaluate_all('ns=>ns.map(n=>n.title.replaceAll(String.fromCharCode(34),""))')
        groups=picker.evaluate("root=>{const out={};let group='все шрифты';for(const child of root.children){if(child.className.includes('label_list_variants'))group=child.textContent;else for(const n of child.querySelectorAll('[title]'))(out[group]??=[]).push(n.title);}return out}")
        duplicates=sorted({name for values in groups.values() for name in values if values.count(name)>1})
        REPORT.joinpath('faces-revisited-family-names.json').write_text(json.dumps({'names':repeated,'groups':groups,'duplicates':duplicates},ensure_ascii=False))
        picker.get_by_title(selected[0],exact=True).first.click()
        preview=page.locator('.view-section-setting-page p').first
        face_results=[]
        for face in faces:
            style.click()
            picker=page.locator('[class*="dropdownList"]').filter(visible=True).first
            picker.get_by_title(face['label'],exact=True).click()
            expect(preview).to_have_css('font-style',face['style'])
            expect(preview).to_have_css('font-weight',face['weight'])
            face_results.append({'case':face['label'],'status':'PASS'})
            REPORT.joinpath('face-preview-results.json').write_text(json.dumps(face_results,ensure_ascii=False))
        page.get_by_role('button',name='Сохранить',exact=True).first.click()
        expect(page.get_by_text('Внесенные изменения успешно сохранены',exact=True)).to_be_visible(timeout=30000)
        page.get_by_role('button',name=re.compile('Назад')).first.click()
        expect(page.locator('.setting-page')).to_be_hidden(timeout=30000)
        expect(page.locator('#initial-loader')).to_be_hidden(timeout=30000)
        expect(page.locator('#editorLayer #item_parent[data-id="3000"]')).to_be_visible(timeout=30000)
        item_id=int(_create_text_block(page,'Основной текст','main'))
        page.keyboard.type('Liberation Bold Italic 28930')
        page.keyboard.press('Escape');page.keyboard.press('Escape')
        saved=wait_for_presentation_json(page,api_client,auth_token,pres,
            lambda p: any(x.get('id')==item_id for s in p['slides'] for x in s['items']),description='Новый текст сохранён',timeout_ms=20000)
        item=_persisted_item(saved,item_id)
        REPORT.joinpath('faces-saved.json').write_text(json.dumps(saved,ensure_ascii=False))
        assert (item.get('fontFamily') or saved['fonts']['main']['fontFamily'])=='Liberation Sans' and item.get('fontStyle')=='italic' and str(item.get('fontWeight'))=='700',item
        page.reload(wait_until='domcontentloaded')
        expect(page.locator(f'#editorLayer #item_parent[data-id="{item_id}"]')).to_be_visible(timeout=30000)
        assert _persisted_item(get_presentation_json(api_client,auth_token,pres),item_id).get('fontStyle')=='italic'
        host=page.locator(f'#editorLayer [role="textbox"][data-text-id="{item_id}"] p').first
        expect(host).to_have_css('font-style','italic')
        expect(host).to_have_css('font-weight','700')
        assert 'Liberation Sans' in host.evaluate('(n)=>getComputedStyle(n).fontFamily')
        REPORT.joinpath('faces-lifecycle-result.json').write_text(json.dumps({'status':'PASS','new_item_id':item_id,'family':'Liberation Sans','weight':'700','style':'italic','saved_and_reopened':True}))
        assert not duplicates,f'Повторные семейства после применения: {duplicates}'
    finally:
        REPORT.joinpath('faces-last.txt').write_text(page.locator('body').inner_text())
        REPORT.joinpath('faces-last.html').write_text(page.locator('body').evaluate('(n)=>n.outerHTML'))
        page.screenshot(path=str(REPORT/'faces-last.png'))
        new_ids=_font_ids(_font_catalog(api_client,auth_token))-_font_ids(before)
        REPORT.joinpath('faces-created-ids.json').write_text(json.dumps(sorted(new_ids)))
        # Сохранить собственные шрифты до окончания проверки и воспроизведения дефектов.

@pytest.mark.ui
def test_font_adjacent_surfaces_dark_theme(authed_page,ui_base_url,api_client,auth_token):
    """Текст фигуры, список и предпросмотр таблицы при установленной тёмной теме."""
    from tests.ui.helpers.presentation_fixtures import _shape_item
    page=authed_page
    REPORT.mkdir(parents=True,exist_ok=True)
    # Настройка окружения браузера, без вызовов продуктовых stores или команд.
    page.context.add_init_script("localStorage.setItem('theme','dark')")
    payload=_format_painter_presentation_json()
    for font in payload['fonts'].values():font.update(fontFamily='Arial',fontStyle='italic',fontWeight='700')
    plain=_text_item(id=1001,fontFamily='Arial',fontStyle='italic',fontWeight='700',value=_build_pm_with_segments([('DARK MAIN TEXT',[])]),top=80,left=100,width=1000,height=100)
    shape=_shape_item(id=1002,fontFamily='Arial',fontStyle='italic',fontWeight='700',value='DARK SHAPE TEXT',top=300,left=1100,width=600,height=250)
    payload['slides'][0].update(items=[plain,shape],itemCount=2,maxLayer=2)
    payload.update(maxId=1003,customFontFamilies=[])
    pres=create_disposable_presentation(api_client,auth_token)
    set_presentation_json(api_client,auth_token,pres,payload)
    REPORT.joinpath('adjacent-id.txt').write_text(str(pres))
    try:
        open_editor(page,f'{ui_base_url}/dashboard/edit_pres?presentation_id={pres}')
        expect(page.locator('html')).to_have_attribute('data-theme','dark')
        expect(page.locator('#editorLayer [data-cur-board="current"]')).to_be_in_viewport(ratio=0.99,timeout=30000)
        from tests.ui.test_editor_text_blocks import _create_text_block
        _create_text_block(page,'Маркированный список','list_bullet')
        page.keyboard.type('DARK LIST TEXT')
        page.keyboard.press('Escape');page.keyboard.press('Escape')
        observations=[]
        for text in ('DARK MAIN TEXT','DARK SHAPE TEXT','DARK LIST TEXT'):
            element=page.locator('#editorLayer').get_by_text(text,exact=True).filter(visible=True).last
            expect(element).to_be_visible(timeout=20000)
            expect(element).to_have_css('font-style','italic')
            expect(element).to_have_css('font-weight','700')
            observations.append({'case':text,'status':'PASS'})
        _select_text_block_frame(page,1001)
        page.locator('[role="toolbar"][aria-label="Text toolbar"] [class*="right_button"]').click()
        extra=page.locator('.dropdown-side-menu [title="Дополнительные опции"]')
        extra.locator('[class*="buttonHalf"]').click()
        labels=page.locator('.dropdown-side-menu [class*="label_side_menu"]').filter(visible=True)
        assert labels.count()>0
        colors=labels.evaluate_all('ns=>ns.map(n=>({text:n.textContent,color:getComputedStyle(n).color,opacity:getComputedStyle(n).opacity}))')
        assert all(row['opacity']!='0' and row['color'] not in ('transparent','rgba(0, 0, 0, 0)') for row in colors),colors
        REPORT.joinpath('dark-labels.json').write_text(json.dumps(colors,ensure_ascii=False))
        page.screenshot(path=str(REPORT/'dark-options.png'))
        _open_style_settings(page,ui_base_url,pres)
        for selector in ('.view-section-setting-page p','.view-section-setting-page li','.view-section-setting-page td'):
            nodes=page.locator(selector).filter(visible=True)
            assert nodes.count()>0
            actual=nodes.evaluate_all('ns=>ns.map(n=>({style:getComputedStyle(n).fontStyle,weight:getComputedStyle(n).fontWeight}))')
            assert all(row=={'style':'italic','weight':'700'} for row in actual),actual
        observations.append({'case':'global-preview-list-table','status':'PASS'})
        REPORT.joinpath('adjacent-results.json').write_text(json.dumps(observations,ensure_ascii=False))
        page.screenshot(path=str(REPORT/'dark-preview.png'))
    finally:
        REPORT.joinpath('dark-last.txt').write_text(page.locator('body').inner_text())
        REPORT.joinpath('dark-last.html').write_text(page.locator('body').evaluate('(n)=>n.outerHTML'))
        page.screenshot(path=str(REPORT/'dark-last.png'))

@pytest.mark.ui
def test_font_saved_face_readback(authed_page,ui_base_url,api_client,auth_token):
    """Адресное продолжение проверки сохранённого собственного документа без повторной загрузки шрифтов."""
    if not os.environ.get('QA_FONT_READBACK_ID'):pytest.skip('Нужна собственная сохранённая фикстура QA_FONT_READBACK_ID')
    pres=int(os.environ['QA_FONT_READBACK_ID'])
    page=authed_page
    REPORT.mkdir(parents=True,exist_ok=True)
    data=get_presentation_json(api_client,auth_token,pres)
    items=[i for slide in data['slides'] for i in slide['items'] if 'Liberation Bold Italic 28930' in str(i.get('value',''))]
    assert len(items)==1
    item=items[0]
    assert (item.get('fontFamily') or data['fonts']['main']['fontFamily'])=='Liberation Sans'
    assert item.get('fontStyle')=='italic' and str(item.get('fontWeight'))=='700'
    network=[]
    page.on('response',lambda r:network.append({'url':r.url.split('?')[0],'status':r.status}) if any(x in r.url for x in ('/fonts/','.ttf','.otf','.woff')) else None)
    open_editor(page,f'{ui_base_url}/dashboard/edit_pres?presentation_id={pres}')
    expect(page.locator('#editorLayer [data-cur-board="current"]')).to_be_in_viewport(ratio=0.99,timeout=30000)
    host=page.locator(f'#editorLayer [role="textbox"][data-text-id="{item["id"]}"] p').first
    expect(host).to_have_css('font-style','italic')
    expect(host).to_have_css('font-weight','700')
    assert 'Liberation Sans' in host.evaluate('(n)=>getComputedStyle(n).fontFamily')
    page.evaluate('() => document.fonts.ready.then(()=>true)')
    try:
        page.wait_for_function('() => [...document.fonts].some(f=>f.family.includes("Liberation Sans") && f.weight==="700" && f.style==="italic" && f.status==="loaded")',timeout=60000)
    finally:
        REPORT.joinpath('readback-network.json').write_text(json.dumps(network,ensure_ascii=False))
        REPORT.joinpath('readback-all-faces.json').write_text(json.dumps(page.evaluate('() => [...document.fonts].map(f=>({family:f.family,weight:f.weight,style:f.style,status:f.status}))'),ensure_ascii=False))
        page.screenshot(path=str(REPORT/'readback-final.png'))
    faces=page.evaluate('() => [...document.fonts].filter(f=>f.family.includes("Liberation Sans")).map(f=>({family:f.family,weight:f.weight,style:f.style,status:f.status}))')
    REPORT.joinpath('readback-font-faces.json').write_text(json.dumps(faces,ensure_ascii=False))
    assert any(f['weight']=='700' and f['style']=='italic' and f['status']=='loaded' for f in faces),faces
    REPORT.joinpath('readback-result.json').write_text(json.dumps({'status':'PASS','presentation_id':pres,'item_id':item['id'],'family':'Liberation Sans','style':'italic','weight':'700'}))
    page.screenshot(path=str(REPORT/'readback-bolditalic.png'))
    _open_style_settings(page, ui_base_url, pres)
    trigger = page.locator('[title="Стили"] [class*="selectTrigger"]').first
    trigger.click(); page.get_by_title(STYLE_MAIN, exact=True).last.click()
    section = page.locator('[title="Текст"]').first
    family = section.locator('[class*="selectTrigger"]').first
    family.click()
    picker = page.locator('[class*="dropdownList"]').filter(visible=True).first
    groups = picker.evaluate("root=>{const out={};let group='все шрифты';for(const child of root.children){if(child.className.includes('label_list_variants'))group=child.textContent;else for(const n of child.querySelectorAll('[title]'))(out[group]??=[]).push(n.title);}return out}")
    assert groups and all(len(values) == len(set(values)) for values in groups.values()), groups
    names = picker.locator('[title]').evaluate_all('ns=>ns.map(n=>n.title)')
    liberation = [name for name in names if name.strip('"') == 'Liberation Sans']
    assert liberation, names
    picker.get_by_title(liberation[0], exact=True).last.click()
    style = section.locator('[class*="selectTrigger"]').nth(1)
    style.click()
    picker = page.locator('[class*="dropdownList"]').filter(visible=True).first
    faces = picker.locator('[title]').evaluate_all('ns=>ns.map(n=>({label:n.title,weight:getComputedStyle(n).fontWeight,style:getComputedStyle(n).fontStyle}))')
    assert {(face['weight'], face['style']) for face in faces} == {('400','normal'),('400','italic'),('700','normal'),('700','italic')}, faces
    REPORT.joinpath('readback-catalog-control.json').write_text(json.dumps({'groups':groups,'faces':faces,'status':'PASS'},ensure_ascii=False))
    page.screenshot(path=str(REPORT/'readback-catalog-control.png'))

@pytest.mark.ui
def test_font_original_slide11_rendering(authed_page,ui_base_url,api_client,auth_token):
    """Глифы Arial Bold из слайда 11 совпадают с отрисовкой эталона 700."""
    if not os.environ.get('QA_FONT_IMPORTED_ID'):pytest.skip('Нужна собственная импортированная фикстура QA_FONT_IMPORTED_ID')
    from pptx import Presentation
    source=Path(os.environ['QA_FONT_ORIGINAL_PPTX'])
    pres=int(os.environ['QA_FONT_IMPORTED_ID'])
    data=get_presentation_json(api_client,auth_token,pres)
    page=authed_page
    REPORT.mkdir(parents=True,exist_ok=True)
    open_editor(page,f'{ui_base_url}/dashboard/edit_pres?presentation_id={pres}')
    page.locator('[class*="slidePreview-"]').nth(10).click()
    page.wait_for_function('id=>window.__SLIDER_QA__?.getTextAriaSnapshot?.().slideId===id',arg=data['slides'][10]['id'],timeout=20000)
    expect(page.locator('#editorLayer [data-cur-board="current"]')).to_be_in_viewport(ratio=0.99,timeout=30000)
    actual=page.locator('#editorLayer [data-cur-board="current"]').evaluate('root=>{const rows=[],walker=document.createTreeWalker(root,NodeFilter.SHOW_TEXT);let n;while(n=walker.nextNode()){if(!n.textContent.trim()||n.parentElement.closest("#content-placeholder"))continue;const x=getComputedStyle(n.parentElement);rows.push({text:n.textContent.trim(),weight:x.fontWeight,style:x.fontStyle,color:x.color,family:x.fontFamily,size:x.fontSize,tag:n.parentElement.tagName});}return rows}')
    deck=Presentation(str(source))
    bold_texts={run.text.strip() for shape in deck.slides[10].shapes if shape.has_text_frame for para in shape.text_frame.paragraphs for run in para.runs if run.font.bold is True and run.font.name=='Arial' and run.text.strip()}
    bold_actual=[r for r in actual if r['text'] in bold_texts]
    REPORT.joinpath('slide11-runtime.json').write_text(json.dumps({'source_bold_texts':sorted(bold_texts),'runtime':actual,'matched_bold':bold_actual},ensure_ascii=False))
    page.screenshot(path=str(REPORT/'slide11-rendered.png'))
    assert bold_actual and bold_texts<={r['text'] for r in bold_actual},'Не все исходные жирные фрагменты доступны для сверки'
    # Номинальные 900 могут сопоставляться с тем же статическим Bold, что и 700.
    raster=page.evaluate("rows=>rows.map(r=>{const draw=w=>{const c=document.createElement('canvas');c.width=1200;c.height=200;const x=c.getContext('2d');x.font=`${r.style} ${w} ${r.size} ${r.family}`;x.fillText(r.text,10,100);return x.getImageData(0,0,c.width,c.height).data;};const expected=draw('700'),actual=draw(r.weight);let different=0;for(let i=0;i<expected.length;i++)if(expected[i]!==actual[i])different++;return {...r,different_channels:different};})",bold_actual)
    REPORT.joinpath('slide11-raster-comparison.json').write_text(json.dumps(raster,ensure_ascii=False))
    assert all(row['different_channels']==0 for row in raster),raster

@pytest.mark.ui
def test_font_legacy_dump_reproducer(authed_page,ui_base_url,api_client,auth_token):
    """Очистка исторических шрифтов на собственной копии исходного шаблона."""
    from urllib.parse import unquote
    source_file = os.environ.get('QA_FONT_LEGACY_SOURCE_JSON')
    if not os.environ.get('QA_REAL_OLD_ID') and not source_file:
        pytest.skip('Нужна собственная копия QA_REAL_OLD_ID или исходный QA_FONT_LEGACY_SOURCE_JSON')
    page=authed_page
    REPORT.mkdir(parents=True,exist_ok=True)
    pres=int(os.environ['QA_REAL_OLD_ID']) if os.environ.get('QA_REAL_OLD_ID') else create_disposable_presentation(api_client,auth_token)
    REPORT.joinpath('legacy-id.txt').write_text(str(pres))
    # Каждый браузер получает исходный исторический набор, даже если предыдущий
    # запуск уже сохранил очищенное состояние собственной копии.
    original=json.loads(Path(source_file).read_text()) if source_file else get_presentation_json(api_client,auth_token,3580)
    original=json.loads(json.dumps(original));original['isTemplate']=False
    original['title']='QA 28930 legacy rework'
    set_presentation_json(api_client,auth_token,pres,original)
    source=get_presentation_json(api_client,auth_token,pres)
    legacy=source.get('customFontFamilies',[])
    assert len(legacy)==21,'Контрольная копия Lemon должна содержать исходные 21 историческую запись'
    requested=[]
    page.on('request',lambda r:requested.append(unquote(r.url.split('?')[0])) if '/static/cloud/fonts/' in r.url else None)
    open_editor(page,f'{ui_base_url}/dashboard/edit_pres?presentation_id={pres}')
    expect(page.locator('#editorLayer [data-cur-board="current"]')).to_be_in_viewport(ratio=0.99,timeout=30000)
    text=page.locator('#editorLayer #item_parent[data-type="text"]').filter(visible=True).first
    expect(text).to_be_visible(timeout=20000)
    _select_text_block_frame(page,int(text.get_attribute('data-id')))
    page.locator('[role="toolbar"][aria-label="Text toolbar"] [class*="right_button"]').click()
    family=page.locator('.dropdown-side-menu [title="Шрифт"] [class*="selectTrigger"]').first
    family.click()
    REPORT.joinpath('legacy-cold-requests.json').write_text(json.dumps(requested,ensure_ascii=False))
    family.click()
    _open_style_settings(page,ui_base_url,pres)
    trigger=page.locator('[title="Стили"] [class*="selectTrigger"]').first
    trigger.click();page.get_by_title(STYLE_MAIN,exact=True).last.click()
    section=page.locator('[title="Текст"]').first
    expect(section).to_be_visible(timeout=15000)
    section.locator('[class*="selectTrigger"]').first.click()
    unused_urls={unquote(ui_base_url+font['url']) for font in legacy}
    for _ in range(20):
        if set(requested)&unused_urls:break
        page.wait_for_timeout(250)
    actual=sorted(set(requested)&unused_urls)
    REPORT.joinpath('legacy-repro-requests.json').write_text(json.dumps(actual,ensure_ascii=False))
    REPORT.joinpath('legacy-repro-ui.txt').write_text(page.locator('body').inner_text())
    page.screenshot(path=str(REPORT/'legacy-repro.png'))
    if actual:raise LegacyUnusedFontsRequested(str(actual))

@pytest.mark.ui
def test_font_native_list_export_color(authed_page,ui_base_url,api_client,auth_token):
    """Цвет реального маркированного списка сохраняется в экспортированном PPTX."""
    if not os.environ.get('QA_FONT_DARK_ID'):pytest.skip('Нужна собственная UI-фикстура QA_FONT_DARK_ID')
    from pptx import Presentation
    from zipfile import ZipFile
    from lxml import etree as ET
    from tests.ui.test_editor_pptx_fidelity import _export_pptx
    pres=int(os.environ['QA_FONT_DARK_ID'])
    page=authed_page
    REPORT.mkdir(parents=True,exist_ok=True)
    if os.environ.get('QA_FONT_LIST_FIXTURE_JSON'):
        data=json.loads(Path(os.environ['QA_FONT_LIST_FIXTURE_JSON']).read_text())
        pres=create_disposable_presentation(api_client,auth_token)
        set_presentation_json(api_client,auth_token,pres,data)
        REPORT.joinpath('list-export-id.txt').write_text(str(pres))
    else:data=get_presentation_json(api_client,auth_token,pres)
    from tests.ui.test_editor_format_painter import _focus_text_item
    from tests.ui.test_editor_text_blocks import _create_text_block
    open_editor(page,f'{ui_base_url}/dashboard/edit_pres?presentation_id={pres}')
    lists=[i for slide in data['slides'] for i in slide['items'] if i.get('textType')=='list_bullet']
    if lists:
        item_id=lists[0]['id']
        _focus_text_item(page,item_id)
        page.keyboard.press('ControlOrMeta+A')
    else:item_id=int(_create_text_block(page,'Маркированный список','list_bullet'))
    page.keyboard.type('DARK LIST TEXT')
    page.keyboard.press('Escape');page.keyboard.press('Escape')
    data=wait_for_presentation_json(page,api_client,auth_token,pres,
        lambda p:any('DARK LIST TEXT' in str(i.get('value','')) for slide in p['slides'] for i in slide['items']),
        description='Текст реального списка сохранён до экспорта',timeout_ms=20000)
    item=_persisted_item(data,item_id)
    assert item['textType']=='list_bullet'
    color=item.get('color') or data['fonts']['list_bullet']['color']
    expected=data['colors'].get(color,color).lstrip('#').upper()
    assert len(expected)==6
    node=page.locator('#editorLayer').get_by_text('DARK LIST TEXT',exact=True).filter(visible=True).last
    expected_css='rgb('+', '.join(str(int(expected[i:i+2],16)) for i in (0,2,4))+')'
    expect(node).to_have_css('color',expected_css)
    path=REPORT/'native-list-export.pptx'
    try:
        _export_pptx(page,path)
    finally:
        REPORT.joinpath('list-export-ui.txt').write_text(page.locator('body').inner_text())
        page.screenshot(path=str(REPORT/'list-export-last.png'))
    from pptx.oxml.ns import nsmap
    ns=nsmap('a','p')
    with ZipFile(path) as z:
        themes=[n for n in z.namelist() if n.startswith('ppt/theme/') and n.endswith('.xml')]
        masters=[n for n in z.namelist() if n.startswith('ppt/slideMasters/') and n.endswith('.xml')]
        assert len(themes)==len(masters)==1,'Однослайдовая фикстура должна иметь одну тему и master'
        theme=ET.fromstring(z.read(themes[0]));master=ET.fromstring(z.read(masters[0]))
        palette={ET.QName(n).localname:(n[0].get('val') or n[0].get('lastClr')) for n in theme.xpath('//a:clrScheme/*',namespaces=ns)}
        mapping=master.xpath('//p:clrMap',namespaces=ns)[0].attrib
    observed=[]
    deck=Presentation(str(path))
    for shape in deck.slides[0].shapes:
        if not shape.has_text_frame:continue
        for paragraph in shape.text_frame.paragraphs:
            for run in paragraph.runs:
                if 'DARK LIST TEXT' not in run.text:continue
                fills=run._r.xpath('./a:rPr/a:solidFill/*')
                assert len(fills)==1,'Явный цвет экспортированного текста отсутствует'
                fill=fills[0];value=fill.get('val')
                actual=value if ET.QName(fill).localname=='srgbClr' else palette[mapping.get(value,value)]
                observed.append({'text':run.text,'rgb':actual.upper(),'reference':value})
    REPORT.joinpath('native-list-color-result.json').write_text(json.dumps({'expected_rgb':expected,'observed':observed},ensure_ascii=False))
    assert observed and all(row['rgb']==expected for row in observed),observed


@pytest.mark.ui
@pytest.mark.parametrize('multi_use', [False, True], ids=['single-use', 'multi-use'])
def test_font_border_painter_mode_and_geometry(
    authed_page, ui_base_url, api_client, auth_token,
    editor_format_painter_presentation, multi_use,
):
    """Клик по видимой рамке применяет кисть; первичный выбор фиксируется отдельно."""
    from tests.ui.test_editor_format_painter import (
        _double_click_visible_brush_button, _format_painter_snapshot,
    )

    page = authed_page
    pres = editor_format_painter_presentation
    report = REPORT / ('border-multi' if multi_use else 'border-single')
    report.mkdir(parents=True, exist_ok=True)
    payload = _variant_payload()
    set_presentation_json(api_client, auth_token, pres, payload)
    assert get_presentation_json(api_client, auth_token, pres)['slides'][0]['items'] == payload['slides'][0]['items']
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    results = []
    targets = [(3001, 'top'), (3007, 'bottom')] if multi_use else [(3001, 'top'), (3003, 'bottom'), (3005, 'top')]
    # Боковые маркеры ширины перехватывают клики; это отдельный элемент, не Border.
    # Высота текста вычисляется редактором заново; фиксированными остаются позиция и ширина.
    geometry_keys = ('top', 'left', 'width')

    def has_source_face(data, item_id):
        leaves = _leaf_effective(_persisted_item(data, item_id), 'alpha beta gamma delta')
        source = _persisted_item(payload, 3000 if multi_use else item_id - 1)
        return bool(leaves) and all(row['style'] == source['fontStyle'] and row['weight'] == str(source['fontWeight']) for row in leaves)

    try:
        open_editor(page, f'{ui_base_url}/dashboard/edit_pres?presentation_id={pres}')
        expect(page.locator('#editorLayer [data-cur-board="current"]')).to_be_in_viewport(ratio=0.99, timeout=30000)
        for index, (item_id, side) in enumerate(targets):
            case = f'{side}-{item_id}'
            source_id = 3000 if multi_use else item_id - 1
            if not multi_use or index == 0:
                page.keyboard.press('Escape')
                _select_text_block_frame(page, source_id)
                if multi_use:
                    _double_click_visible_brush_button(page)
                else:
                    _click_visible_brush_button(page)
                mode = _format_painter_snapshot(page)['mode']
                assert mode['isFormatPainterMode'] and mode['isFormatPainterMultiMode'] == multi_use, mode
            box = page.locator(f'#editorLayer #item_parent[data-id="{item_id}"]').bounding_box()
            assert box, f'Недоступна рамка {item_id}'
            points = {
                'top': (box['x'] + box['width'] / 2, box['y'] + 2),
                'left': (box['x'] + 2, box['y'] + box['height'] / 2),
                'right': (box['x'] + box['width'] - 2, box['y'] + box['height'] / 2),
                'bottom': (box['x'] + box['width'] / 2, box['y'] + box['height'] - 2),
            }
            page.mouse.click(*points[side])
            initial = _format_painter_snapshot(page)
            before_frame_click = get_presentation_json(api_client, auth_token, pres)
            initial_applied = has_source_face(before_frame_click, item_id)
            (report / f'{case}-first-click.json').write_text(json.dumps({
                'applied': initial_applied, 'snapshot': initial,
            }, ensure_ascii=False))
            if not initial_applied:
                assert initial['selectedItemIds'] == [item_id], initial
                # Теперь рамка действительно видима: проверяется отдельное действие.
                border = page.locator('#editorLayer path[stroke="transparent"][pointer-events="visibleStroke"]').filter(visible=True)
                expect(border).to_have_count(1)
                geometry = border.evaluate("""(node, side) => {
                    const b = node.getBBox();
                    const local = {top:[b.x+b.width/2,b.y], left:[b.x,b.y+b.height/2],
                        right:[b.x+b.width,b.y+b.height/2], bottom:[b.x+b.width/2,b.y+b.height]}[side];
                    const screen = new DOMPoint(...local).matrixTransform(node.getScreenCTM());
                    return {point:[screen.x,screen.y], bounds:{x:b.x,y:b.y,width:b.width,height:b.height},
                        svg:node.parentElement.outerHTML};
                }""", side)
                (report / f'{case}-geometry.json').write_text(json.dumps(geometry))
                point = geometry['point']
                hit = page.evaluate('p => document.elementsFromPoint(...p).slice(0,8).map(n => ({tag:n.tagName, cls:n.getAttribute("class"), stroke:n.getAttribute("stroke")}))', list(point))
                (report / f'{case}-hit.json').write_text(json.dumps(hit))
                page.mouse.click(*point)
            actual = wait_for_presentation_json(
                page, api_client, auth_token, pres,
                lambda data: has_source_face(data, item_id),
                description=f'{side}: начертание сохранено после клика по рамке', timeout_ms=20000,
            )
            target = _persisted_item(actual, item_id)
            original = _persisted_item(payload, item_id)
            assert {key: target.get(key) for key in geometry_keys} == {key: original.get(key) for key in geometry_keys}
            assert ''.join(text for text, _, _ in _text_item_leaves(target['value'])) == 'alpha beta gamma delta'
            mode = _format_painter_snapshot(page)['mode']
            assert mode['isFormatPainterMode'] == multi_use, mode
            results.append({'case': case, 'item_id': item_id, 'status': 'PASS', 'first_click_applied': initial_applied, 'mode': mode})
            (report / 'results.json').write_text(json.dumps(results, ensure_ascii=False))
            print(f'BORDER multi={multi_use} side={side}: PASS', flush=True)

        page.keyboard.press('Escape')
        assert not _format_painter_snapshot(page)['mode']['isFormatPainterMode']
        last_id = targets[-1][0]
        original = _persisted_item(payload, last_id)
        page.get_by_role('button', name='Undo action', exact=True).click()
        wait_for_presentation_json(
            page, api_client, auth_token, pres,
            lambda data: bool(_leaf_effective(_persisted_item(data, last_id), 'alpha beta gamma delta')) and
                all(row['style'] == original['fontStyle'] and row['weight'] == original['fontWeight']
                for row in _leaf_effective(_persisted_item(data, last_id), 'alpha beta gamma delta')),
            description='Undo последнего применения кисти', timeout_ms=20000,
        )
        page.get_by_role('button', name='Redo action', exact=True).click()
        saved = wait_for_presentation_json(page, api_client, auth_token, pres,
            lambda data: all(has_source_face(data, item_id) for item_id, _ in targets),
            description='Redo сохраняет все применения', timeout_ms=20000)
        untouched_ids = {item['id'] for item in payload['slides'][0]['items']} - {item_id for item_id, _ in targets}
        for item_id in untouched_ids:
            observed = _persisted_item(saved, item_id)
            original = _persisted_item(payload, item_id)
            stable_keys = geometry_keys + ('fontFamily', 'fontSize', 'fontWeight', 'fontStyle', 'color')
            assert {key: observed.get(key) for key in stable_keys} == {key: original.get(key) for key in stable_keys}, item_id
            needle = ''.join(text for text, _, _ in _text_item_leaves(original['value']))
            assert ''.join(text for text, _, _ in _text_item_leaves(observed['value'])) == needle, item_id
            assert _leaf_effective(observed, needle) == _leaf_effective(original, needle), item_id
        page.reload(wait_until='domcontentloaded')
        expect(page.locator('#editorLayer [data-cur-board="current"]')).to_be_in_viewport(ratio=0.99, timeout=30000)
        assert get_presentation_json(api_client, auth_token, pres)['slides'][0]['items'] == saved['slides'][0]['items']
        render_failures = []
        typography = []
        for item_id, _ in targets:
            text = page.locator(f'#editorLayer [role="textbox"][data-text-id="{item_id}"]').first
            source = _persisted_item(payload, 3000 if multi_use else item_id - 1)
            expected = {'style':source['fontStyle'], 'weight':str(source['fontWeight'])}
            styles = text.evaluate("""(node, expected) => {
                const walker = document.createTreeWalker(node, NodeFilter.SHOW_TEXT);
                const result = [];
                while (walker.nextNode()) {
                    const value = walker.currentNode.textContent;
                    if (!value.trim()) continue;
                    const css = getComputedStyle(walker.currentNode.parentElement);
                    const pixels = (style, weight) => {
                        const canvas = new OffscreenCanvas(1000, 128);
                        const ctx = canvas.getContext('2d');
                        ctx.font = `${style} ${weight} ${css.fontSize} ${css.fontFamily}`;
                        ctx.textBaseline = 'top'; ctx.fillText(value, 8, 8);
                        return ctx.getImageData(0, 0, 1000, 128).data;
                    };
                    const actual = pixels(css.fontStyle, css.fontWeight);
                    const reference = pixels(expected.style, expected.weight);
                    let different = 0;
                    for (let i=0; i<actual.length; i++) if (actual[i] !== reference[i]) different++;
                    result.push({style:css.fontStyle, weight:css.fontWeight, family:css.fontFamily,
                        differing_channels:different, glyph_equivalent:different === 0});
                }
                return result;
            }""", expected)
            typography.append({'item_id':item_id, 'expected':expected, 'actual':styles})
            if not styles or not all(row['style'] == expected['style'] and row['glyph_equivalent'] for row in styles):
                render_failures.append(typography[-1])
                for result in results:
                    if result['item_id'] == item_id: result.update(status='FAIL', reason='rendered_face_mismatch')
        (report / 'reopened-typography.json').write_text(json.dumps(typography, ensure_ascii=False))
        (report / 'results.json').write_text(json.dumps(results, ensure_ascii=False))
        page.screenshot(path=str(report / 'reopened.png'))
        # Без кисти тот же жест рамки должен по-прежнему перемещать текст.
        _select_text_block_frame(page, 3000)
        box = page.locator('#editorLayer #item_parent[data-id="3000"]').bounding_box()
        assert box
        page.mouse.move(box['x'] + box['width'] / 2, box['y'] + 2)
        page.mouse.down()
        page.mouse.move(box['x'] + box['width'] / 2 + 20, box['y'] + 22, steps=8)
        page.mouse.up()
        wait_for_presentation_json(page, api_client, auth_token, pres,
            lambda data: any(_persisted_item(data, 3000).get(key) != _persisted_item(saved, 3000).get(key) for key in ('left', 'top')),
            description='Обычное перемещение рамкой работает без кисти', timeout_ms=20000)
        assert not errors, errors
        (report / 'summary.json').write_text(json.dumps({'status': 'FAIL' if render_failures else 'PASS', 'multi_use': multi_use,
            'applications': len(targets), 'history': 'PASS', 'reopen_css': 'PASS', 'ordinary_drag': 'PASS', 'render_failures':render_failures}))
        assert not render_failures, render_failures
    finally:
        (report / 'page-errors.json').write_text(json.dumps(errors, ensure_ascii=False))
        (report / 'last-saved.json').write_text(json.dumps(get_presentation_json(api_client, auth_token, pres), ensure_ascii=False))
        page.screenshot(path=str(report / 'last.png'))
        page.goto('about:blank')
