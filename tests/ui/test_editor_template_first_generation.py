import asyncio
import json
import os
import time
import pytest
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from dotenv import dotenv_values
from playwright.async_api import async_playwright, expect

from tests.ui.generation_text import plain

pytestmark = [pytest.mark.ui, pytest.mark.stage_delta]
BASE=os.environ.get('UI_BASE_URL','').rstrip('/')
OUTPUT=Path(os.environ.get('QA_EVIDENCE_DIR','.reports/template-generation'))


async def check(runtime,profile):
    name,role=profile['name'],profile['account']
    kind=profile.get('kind','topic')
    assert kind in {'topic','document_rewrite','verbatim'}
    output=OUTPUT/name
    output.mkdir(parents=True,exist_ok=True)
    credentials=dotenv_values(os.environ.get('QA_CREDENTIALS_ENV','.env'))
    browser=await runtime.chromium.connect_over_cdp(profile['cdp_url'])
    context=await browser.new_context(viewport={'width':1440,'height':1000})
    client=await runtime.request.new_context(base_url=BASE)
    headers={}
    owned=[]
    template_id=None
    result={'browser':name,'version':browser.version,'kind':kind,'network':[],'page_errors':[],'ai_calls':[]}
    inflight=set()
    callbacks=set()

    async def observe(response):
        if not result.get('generation_started'):
            return
        path=urlsplit(response.url).path
        if path.startswith('/ai/'):
            record={'path':path,'status':response.status}
            try:
                body=await response.json()
                record.update(success=body.get('success'),has_error=bool(body.get('error')),has_choices=bool(body.get('choices')))
            except Exception:
                record['body_unavailable']=True
            result['ai_calls'].append(record)
        if path=='/api/rest_presentation' and response.request.method=='POST':
            try:
                payload=response.request.post_data_json
                if str(payload.get('mode','')).upper()!='SET':
                    return
                body=await response.json()
                created=body.get('presentation_id')
                if body.get('success') and created and created!=template_id and created not in owned:
                    owned.append(created)
            except Exception:
                result['save_identity_gap']=True

    def schedule(response):
        task=asyncio.create_task(observe(response))
        callbacks.add(task)
        task.add_done_callback(callbacks.discard)
    try:
        response=await client.post('/api/v1/auth/login',data={'email':credentials[role+'_EMAIL'],'password':credentials[role+'_PASSWORD']})
        assert response.status==200
        headers={'Authorization':'Bearer '+(await response.json())['data']['access_token']}
        page=await context.new_page()
        page.on('response',schedule)
        page.on('request',lambda request:inflight.add(request) if urlsplit(request.url).path.startswith('/ai/') else None)
        page.on('requestfinished',lambda request:inflight.discard(request))
        page.on('requestfailed',lambda request:inflight.discard(request))
        page.on('pageerror',lambda error:result['page_errors'].append(str(error)))
        page.on('response',lambda response:result['network'].append({'path':urlsplit(response.url).path,'status':response.status}) if response.status>=400 else None)
        await page.goto(BASE+'/auth/login')
        await page.locator('input[type=email]:visible').fill(credentials[role+'_EMAIL'])
        await page.locator('input[type=password]:visible').fill(credentials[role+'_PASSWORD'])
        await page.locator('input[type=password]:visible').press('Enter')
        await page.wait_for_url('**/dashboard/presentations',timeout=45000)
        await page.get_by_role('button',name='Выбрать шаблон Создать презентацию из шаблона',exact=True).click()
        await expect(page.get_by_role('dialog')).to_be_visible()
        dialog=page.get_by_role('dialog')
        await dialog.get_by_role('radio',name='Готовые шаблоны',exact=True).check()
        selected=dialog.locator('a[href*="presentation_id="]').filter(has_text='Создать презентацию').first
        await expect(selected).to_be_visible(timeout=20000)
        result['selected_template_path']=(await selected.get_attribute('href')).replace(BASE,'')
        template_id=int(parse_qs(urlsplit(await selected.get_attribute('href')).query)['presentation_id'][0])
        result['template_web_id']=template_id
        await selected.click()
        await page.wait_for_url('**/dashboard/edit_pres?**',timeout=30000)
        await expect(page.get_by_test_id('preview-button')).to_be_visible(timeout=30000)
        if await page.locator('#guide-templates').is_visible():
            await page.locator('#guide-templates').get_by_role('button').first.click()
        await page.screenshot(path=str(output/(name+'-template.png')))
        result['editor_body']=(await page.locator('body').inner_text())[-1400:]
        await page.get_by_role('button',name='Создать',exact=True).click()
        result['create_menu']=(await page.locator('body').inner_text())[-1600:]
        await page.get_by_text('Презентацию',exact=True).click()
        await expect(page.locator('textarea#editContent')).to_be_visible(timeout=20000)
        result['ai_form']=(await page.locator('body').inner_text())[-2000:]
        result['entry_ready']=True
        await page.screenshot(path=str(output/(name+'-ai-form.png')))
        result['generation_started']=True
        prompt=profile.get('prompt') or 'Создай презентацию из двух слайдов об устойчивой логистике предприятия: планирование поставок и контроль качества. Используй выбранный шаблон. Не добавляй изображения.'
        facts=['Условная компания QA проверяет каждую поставку до отправки.',
               'Ответственный сотрудник сверяет состав заказа с заявкой.',
               'Партнёр получает согласованный график прибытия груза.',
               'Условная компания QA фиксирует результат контроля качества.',
               'Отклонения передаются координатору для повторной проверки.',
               'Подтверждённая поставка закрывается после согласования с получателем.']
        if kind!='topic':
            if kind=='verbatim':
                sections=[' '.join(facts[:3]),' '.join(facts[3:])]
            else:
                sections=[(' '.join(facts[:3])+' Команда документирует согласование сроков, отслеживает изменения условий перевозки и оценивает полноту данных о заказе. ')*7,
                          (' '.join(facts[3:])+' Контроль качества включает проверку комплектности, регистрацию замечаний и подтверждение устранения обнаруженных отклонений. ')*7]
            source='Слайд 1. Планирование поставок\n'+sections[0]+'\n\nСлайд 2. Контроль качества\n'+sections[1]
            filename='qa-source-'+kind+'.txt'
            await page.locator('#fileInput').set_input_files({'name':filename,'mimeType':'text/plain','buffer':source.encode()})
            await expect(page.get_by_text(filename,exact=True)).to_be_visible(timeout=15000)
            if kind=='verbatim':
                await page.get_by_text('Добавить текст из документа дословно',exact=True).click()
            prompt='Создай ровно два слайда по прикреплённому документу и выбранному шаблону. Только заголовки и связный текст. Не добавляй таблицы, диаграммы и изображения.'
        await page.locator('textarea#editContent:visible').fill(prompt)
        await page.get_by_text('Нет',exact=True).click()
        await page.locator('#guide-create-presentation-btn').click()
        final=page.locator('#guide-create-presentation-final-btn')
        if profile.get('expect_capability_error'):
            deadline=time.monotonic()+180
            while time.monotonic()<deadline:
                cards=page.locator('[class^="structureCard-"], [class^="structureCardSelected-"]')
                if await cards.count()>=2:
                    await cards.last.click()
                    alerts=await page.get_by_role('alert').all_text_contents()
                    if alerts:
                        result['capability_alerts']=alerts
                        await expect(final).to_be_disabled()
                        result['status']='EXPECTED_CAPABILITY_ERROR'
                        await page.screenshot(path=str(output/(name+'-capability-error.png')))
                        return result
                await asyncio.sleep(0.25)
            raise AssertionError('Не получена явная ошибка несовместимого макета')
        await expect(final).to_be_enabled(timeout=180000)
        result['structure_body']=(await page.locator('body').inner_text())[-2500:]
        await page.screenshot(path=str(output/(name+'-structure.png')))
        await final.click()
        await expect(page.get_by_role('button',name='Создать',exact=True)).to_be_enabled(timeout=180000)
        deadline=time.monotonic()+15
        while not owned and time.monotonic()<deadline:
            await asyncio.sleep(0.1)
        assert len(owned)==1,'Не подтверждена identity одной новой презентации'
        generated_id=owned[-1]
        assert generated_id!=template_id,'Генерация не должна изменять библиотечный шаблон'
        result['generated_id']=generated_id
        await page.locator('[class^="header-"] button:has(>svg[viewBox="0 0 7 14"])').click()
        await page.wait_for_url('**/dashboard/presentations',timeout=45000)
        response=await client.post('/api/rest_presentation',headers=headers,data={'mode':'get','id_pres':generated_id})
        stored=(await response.json())['api']
        if isinstance(stored,str):
            stored=json.loads(stored)
        result['slides']=[]
        assert len(stored['slides'])==2,'Число слайдов не соответствует запросу'
        await page.goto(BASE+'/dashboard/edit_pres?presentation_id='+str(generated_id))
        for slide in stored['slides']:
            thumbnail=page.locator(f'#slide-list-container div[data-id="{slide["id"]}"][data-order="{slide["order"]}"]')
            await expect(thumbnail).to_be_visible(timeout=30000)
            await thumbnail.click()
            texts=[item for item in slide['items'] if item.get('type')=='text']
            result['slides'].append({'id':slide['id'],'order':slide['order'],'is_generating':slide.get('isGenerating'),'texts':[{'id':item['id'],'kind':item.get('textType'),'value':item.get('value'),'placeholder':item.get('placeholder'),'is_generating':item.get('isGenerating')} for item in texts]})
            await page.screenshot(path=str(output/(name+'-slide-'+str(slide['order'])+'.png')))
        assert not any(slide.get('isGenerating') or any(item.get('isGenerating') for item in slide['items']) for slide in stored['slides']),'Генерация не завершена'
        text_items=[item for slide in stored['slides'] for item in slide['items'] if item.get('type')=='text']
        result['empty_generated_text_ids']=[item['id'] for item in text_items if not plain(item.get('value')).strip()]
        assert not result['empty_generated_text_ids'],'Авторские непустые текстовые поля стали пустыми'
        if kind=='verbatim':
            combined=' '.join(' '.join(plain(item.get('value')).split()) for item in text_items)
            result['verbatim_missing_facts']=[fact for fact in facts if fact not in combined]
            assert not result['verbatim_missing_facts'],'Дословный режим изменил или потерял исходный текст'
        result['status']='CHARACTERIZATION_COMPLETE'
    except Exception as error:
        result.update(status='UNCLASSIFIED',error_type=type(error).__name__,detail=str(error)[:1000])
        result['ai_inflight']=len(inflight)
        if result.get('empty_generated_text_ids') or result.get('verbatim_missing_facts'):
            result['status']='PRODUCT_BUG'
        if 'page' in locals():
            result['body']=(await page.locator('body').inner_text())[-2200:]
            await page.screenshot(path=str(output/(name+'-error.png')))
            cards=page.locator('[class^="structureCard-"], [class^="structureCardSelected-"]')
            result['structure_diagnostics']=[]
            for index in range(await cards.count()):
                await cards.nth(index).click()
                result['structure_diagnostics'].append({'card':index,'body':(await page.locator('body').inner_text())[-2200:]})
    finally:
        await context.close()
        if callbacks:
            await asyncio.gather(*list(callbacks),return_exceptions=True)
        result['cleanup']=[]
        for identifier in owned:
            assert identifier!=template_id,'Библиотечный шаблон не принадлежит тесту и не подлежит удалению'
            response=await client.delete('/api/v1/dashboard/presentation/'+str(identifier),headers=headers)
            result['cleanup'].append(response.status)
        await browser.close()
        await client.dispose()
    return result


async def main():
    OUTPUT.mkdir(parents=True,exist_ok=True)
    async with async_playwright() as runtime:
        profiles=json.loads(os.environ['QA_BROWSER_PROFILES'])
        credentials=dotenv_values(os.environ.get('QA_CREDENTIALS_ENV','.env'))
        assert len({credentials[profile['account']+'_EMAIL'] for profile in profiles})==len(profiles)
        results=await asyncio.gather(*(check(runtime,profile) for profile in profiles))
    (OUTPUT/'results.json').write_text(json.dumps(results,ensure_ascii=False,indent=2))
    print(json.dumps(results,ensure_ascii=False,indent=2))
    assert all(result['status'] in {'CHARACTERIZATION_COMPLETE','EXPECTED_CAPABILITY_ERROR'} and all(status==200 for status in result['cleanup']) for result in results),'Требуется triage results.json; визуальный oracle оценивается отдельно'


def test_template_first_topic_generation_completes_and_persists():
    assert BASE,'UI_BASE_URL обязателен'
    asyncio.run(main())
