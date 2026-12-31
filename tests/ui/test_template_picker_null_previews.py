"""Отдельный дефект каталога: допустимое отсутствие превью не разрушает UI."""
import json
from urllib.parse import urlsplit,parse_qs
import pytest
from playwright.sync_api import expect

pytestmark = [pytest.mark.ui, pytest.mark.stage_delta]


@pytest.mark.concurrent_safe("readonly")
def test_private_template_null_previews_keeps_picker_usable(authed_page,ui_base_url,qa_artifact_dir):
    """Контрактный UI-тест: данные подменены только у read-only GET, мутаций нет."""
    page=authed_page
    observed={'catalog':False,'preview':False,'page_errors':[]}
    template={'id':1413,'web_id':18122,'name':'QA NULL PREVIEWS','cover':'static/wait.gif','shared':False}
    def catalogue(route):
        if parse_qs(urlsplit(route.request.url).query).get('title')==['my']:
            observed['catalog']=True
            route.fulfill(json={'success':True,'data':[template],'pagination':{
                'current_page':1,'page_size':10,'total_pages':1,'total_items':1,
                'has_next':False,'has_previous':False}})
        else:
            route.continue_()
    def preview(route):
        observed['preview']=True
        route.fulfill(json={'success':True,'data':{'id':1413,'template_id':1413,
            'web_id':18122,'title':'QA NULL PREVIEWS','cover':'static/wait.gif',
            'href':'/dashboard/edit_pres?presentation_id=18122','slide_covers':None}})
    page.route('**/api/v1/dashboard/templates?*',catalogue)
    page.route('**/api/v3/animated-powerpoint-template?*',preview)
    page.on('pageerror',lambda e:observed['page_errors'].append(str(e)))
    try:
        page.goto(f'{ui_base_url}/dashboard/presentations',wait_until='load',timeout=90000)
        page.wait_for_load_state('networkidle',timeout=30000)
        with page.expect_response(lambda r:'/api/v3/animated-powerpoint-template?' in r.url,timeout=30000):
            page.get_by_role('button',name='Выбрать шаблон Создать презентацию из шаблона',exact=True).click()
        assert observed['catalog'] and observed['preview'], 'Контрактные ответы не использованы'
        page.evaluate('() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))')
        assert not observed['page_errors'], 'Пустой набор превью вызвал исключение страницы'
        page.get_by_role('radio',name='Готовые шаблоны',exact=True).click(timeout=10000)
        expect(page.get_by_text('Application error:',exact=False)).not_to_be_visible()
        assert not observed['page_errors'], 'Пустой набор превью вызвал исключение страницы'
    finally:
        qa_artifact_dir.mkdir(parents=True,exist_ok=True)
        (qa_artifact_dir/'result.json').write_text(json.dumps(observed,ensure_ascii=False,indent=2))
        page.screenshot(path=str(qa_artifact_dir/'last.png'))
