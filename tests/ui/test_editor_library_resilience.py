"""Дополнительные пользовательские проверки библиотеки: отдельный результат на каждый сценарий."""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

import httpx
import pytest
import yaml
from PIL import Image
from playwright.sync_api import expect

from tests.ui.test_editor_library_folders import (
    _open_library, _create_folder, _library_controls,
    _headers, _wait_for_library_tree,
)
from tests.ui.editor_content_helpers import (click_content_tool, click_menu_item_by_text, create_disposable_presentation, delete_presentation, wait_for_presentation_json)
from tests.ui.test_editor_library_folders import _persisted_remote_images
from utils.auth import login_access_token
from clients.api_client import APIClient
from tests.ui.conftest import build_role_auth_storage_state, RoleCredentialSpec

CATALOG = yaml.safe_load((Path(__file__).parent / 'catalogs/editor_library_resilience.yaml').read_text(encoding='utf-8'))
CASES = CATALOG['scenarios']


@pytest.fixture
def resilience_api_client():
    # Повторяется только установление соединения, до передачи запроса.
    with APIClient(transport=httpx.HTTPTransport(retries=2)) as client:
        yield client


@pytest.fixture
def content_auth_token(resilience_api_client):
    return login_access_token(resilience_api_client,email_variable='QA_CONTENT_EMAIL',password_variable='QA_CONTENT_PASSWORD',role_label='Свежая авторизация библиотеки',on_missing='fail')


@pytest.fixture
def library_api_session(resilience_api_client, content_auth_token):
    from tests.ui.test_editor_library_folders import _LibraryApiSession
    return _LibraryApiSession(resilience_api_client,content_auth_token)


@pytest.fixture
def content_auth_storage_state(browser,browser_name,tmp_path_factory):
    path=build_role_auth_storage_state(browser,browser_name,tmp_path_factory,
        role_spec=RoleCredentialSpec('CONTENT_ACCOUNT','QA_CONTENT_EMAIL','QA_CONTENT_PASSWORD',1),directory_name='library_case_auth')
    try:
        yield path
    finally:
        Path(path).unlink(missing_ok=True)


def _bytes(kind, color='orange'):
    if kind == 'SVG':
        return ('<svg xmlns="http://www.w3.org/2000/svg" width="40" height="40">'  # nosecrets: стандартное пространство имён SVG W3C
                f'<rect width="40" height="40" fill="{color}"/></svg>').encode()
    out = io.BytesIO()
    Image.new('RGB', (40, 40), color).save(out, format=kind)
    return out.getvalue()


def _files(node):
    result = list(node.get('files', []))
    for key, value in node.items():
        if key.startswith('dir-') and isinstance(value, dict):
            result.extend(_files(value))
    return result


class LibraryRun:
    def __init__(self, page, session, base_url, presentation_id, tmp_path, result):
        self.page, self.session, self.base_url = page, session, base_url
        self.presentation_id, self.tmp_path, self.result = presentation_id, tmp_path, result
        self.root = 'qa-library-' + uuid4().hex[:10]
        self.owned_ids = set()
        self.original_bytes = {}
        self.routes = []
        self.contexts = []
        self.owned_presentation = None
        self.inserted = set()
        self.explorer = None
        self.root_created = False
        self.result["owned_root"] = self.root
        self.page.on("pageerror", lambda e: self.log("page-error", error_type=type(e).__name__))
        self.page.on("requestfailed", lambda r: self.log("request-failed", path=urlparse(r.url).path, failure=r.failure))

    def setup(self):
        self.open()
        _create_folder(self.page, self.explorer, self.root).click()
        self.root_created = True
        self.capture_owned()

    def log(self, step, **facts):
        self.result['observations'].append({'step': step, **facts})
        print(self.result['case_id'], step, flush=True)

    def full_tree(self):
        for attempt in range(3):
            try:
                r = self.session.client.get('/api/v3/library/tree', headers=_headers(self.session))
                break
            except (httpx.ConnectTimeout, httpx.ConnectError):
                self.log("read-transport-recovery", attempt=attempt + 1)
                if attempt == 2:
                    raise
        assert r.status_code == 200
        assert r.json().get('success') is True
        return r.json()['data']['tree']

    def tree(self):
        return self.full_tree().get('dir-' + self.root, {})

    def node(self, relative=''):
        node = self.tree()
        for part in filter(None, relative.split('/')):
            node = node.get('dir-' + part, {})
        return node

    def capture_owned(self):
        self.owned_ids.update(str(f['id']) for f in _files(self.tree()))

    def manifest(self):
        def walk(node, prefix=''):
            rows = [('file', str(f['id']), f['name_file'], prefix) for f in node.get('files', [])]
            for k, n in node.items():
                if k.startswith('dir-') and isinstance(n, dict):
                    p = prefix + '/' + k[4:]
                    rows.append(('folder', p))
                    rows.extend(walk(n, p))
            return rows
        return sorted(walk(self.tree()))

    def open(self, path=''):
        if self.explorer is None:
            target=f"{self.base_url}/dashboard/edit_pres?presentation_id={self.presentation_id}"
            if self.page.url != target:
                self.page.goto(target, wait_until="commit", timeout=90000)
            self.page.wait_for_load_state("domcontentloaded", timeout=90000)
            expect(self.page.locator("#initial-loader")).to_be_hidden(timeout=60000)
            expect(self.page.locator("#editorLayer")).to_be_visible(timeout=60000)
            click_content_tool(self.page, "media")
            click_menu_item_by_text(self.page, "Библиотека")
            self.explorer = self.page.locator(".file-explorer")
            expect(self.explorer).to_be_visible(timeout=30000)
        else:
            if self.explorer.is_visible():
                _library_controls(self.explorer).nth(2).click()
                expect(self.explorer).to_be_hidden()
            click_content_tool(self.page, "media")
            click_menu_item_by_text(self.page, "Библиотека")
            self.explorer = self.page.locator(".file-explorer")
            expect(self.explorer).to_be_visible(timeout=30000)
        self.explorer.locator(f'div[alt="{self.root}"]').click() if self.root_created else None
        for name in filter(None, path.split('/')):
            self.explorer.locator(f'div[alt="{name}"]').click()
        return self.explorer

    def folder(self, name, parent=''):
        self.open(parent)
        _create_folder(self.page, self.explorer, name)
        def persisted(node):
            for segment in filter(None,parent.split('/')):
                node=node.get('dir-'+segment,{})
            return 'dir-'+name in node
        self.wait(persisted)
        self.capture_owned()
        self.log('folder-created', path=parent + '/' + name)

    def seed(self, directory, name='sample.png', kind='PNG', color='orange'):
        data = _bytes(kind, color)
        r = self.session.client.post('/api/v1/library/files/upload', data={'dir': self.root + ('/' + directory if directory else '')},
            files={'files': (name, data, 'image/' + ('svg+xml' if kind == 'SVG' else kind.lower()))}, headers=_headers(self.session))
        assert r.status_code == 200 and r.json().get('success') is True
        value = r.json()['data']['results'][0]
        fid = str(value['id_file'])
        self.owned_ids.add(fid)
        self.original_bytes[fid] = data
        _wait_for_library_tree(self.session, lambda t: fid in {str(x['id']) for x in _files(t.get('dir-' + self.root, {}))})
        return fid

    def file(self, fid):
        return next(x for x in _files(self.tree()) if str(x['id']) == fid)

    def rename(self, old, new, kind='folder', path=''):
        self.open(path)
        if kind == 'folder':
            self.page.get_by_role('button', name=old, exact=True).click()
            self.page.get_by_role('button', name='Переименовать', exact=True).click()
        else:
            self.explorer.get_by_text(old, exact=True).click()
        field = self.page.get_by_role('textbox', name='Имя', exact=True)
        field.fill(new)
        field.press('Enter')
        self.log('rename-submitted', kind=kind, original=old, requested=new, parent=path)

    def choice(self, mode):
        expect(self.page.get_by_text('Папка уже существует', exact=True)).to_be_visible(timeout=10000)
        if mode == 'merge':
            self.page.get_by_role('button', name='Объединить папки', exact=True).click()
            return None
        if mode == 'cancel':
            self.page.get_by_role('button', name='Отмена', exact=True).click()
            return None
        button = self.page.get_by_role('button', name=re.compile('^Переименовать в "'))
        label = button.inner_text()
        name = re.fullmatch(r'Переименовать в "(.+)"', label.strip()).group(1)
        button.click()
        return name

    def wait(self, predicate):
        tree = _wait_for_library_tree(self.session, lambda t: predicate(t.get('dir-' + self.root, {})), timeout_seconds=15)
        return tree['dir-' + self.root]

    def ui_upload(self, kinds):
        paths = []
        for i, kind in enumerate(kinds):
            extension = {'PNG':'png','JPEG':'jpg','SVG':'svg'}[kind]
            path = self.tmp_path / f'image-{i}.{extension}'
            path.write_bytes(_bytes(kind, ['orange','blue','green'][i % 3]))
            paths.append(str(path))
        with self.page.expect_file_chooser(timeout=5000) as chooser:
            _library_controls(self.explorer).nth(1).click()
        with self.page.expect_response(lambda r: urlparse(r.url).path == '/api/v1/library/files/upload' and r.request.method == 'POST', timeout=30000) as response:
            chooser.value.set_files(paths)
        r = response.value
        assert r.status == 200 and r.json().get('success') is True
        results = r.json()['data']['results']
        assert len(results) == len(kinds)
        ids = []
        for result, path in zip(results, paths):
            fid = str(result['id_file'])
            self.owned_ids.add(fid)
            self.original_bytes[fid] = Path(path).read_bytes()
            ids.append(fid)
        self.wait(lambda n: set(ids).issubset({str(f['id']) for f in _files(n)}))
        for fid in ids:
            expect(self.explorer.get_by_text(self.file(fid)['name_file'], exact=True)).to_be_visible(timeout=10000)
        self.log('upload-visible-without-reopen', files=len(ids))
        return ids

    def content(self, ids, relative=''):
        if self.owned_presentation is None:
            self.owned_presentation = create_disposable_presentation(self.session.client, self.session.token)
            self.presentation_id = self.owned_presentation
            self.result['owned_presentation_id'] = self.owned_presentation
            self.explorer = None
        for fid in ids:
            self.open(relative)
            item = self.file(fid)
            link = item.get('link') or item.get('src')
            assert link, 'Дерево не содержит ссылку на файл'
            url = link if link.startswith('http') else self.base_url + '/' + link.lstrip('/')
            response = self.session.client.client.get(url)
            assert response.status_code == 200, 'Созданный файл недоступен'
            actual_hash = hashlib.sha256(response.content).hexdigest()
            assert actual_hash == hashlib.sha256(self.original_bytes[fid]).hexdigest(), 'Байты файла изменились'
            candidates = self.explorer.get_by_role('img', name=item['name_file'], exact=True)
            matching = [i for i in range(candidates.count()) if urlparse(candidates.nth(i).get_attribute('src') or '').path == urlparse(url).path]
            assert len(matching) == 1, 'Нет единственной карточки конкретного файла'
            image = candidates.nth(matching[0])
            expect(image).to_be_visible(timeout=10000)
            self.page.wait_for_function('(e) => e.complete && e.naturalWidth > 0',arg=image.element_handle(),timeout=15000)
            if fid not in self.inserted:
                image.click()
                expected_count = len(self.inserted) + 1
                persisted = wait_for_presentation_json(self.page,self.session.client,self.session.token,self.presentation_id,
                    lambda v: len(_persisted_remote_images(v)) == expected_count,description='вставка каждого собственного файла',timeout_ms=30000)
                assert any(urlparse(str(x.get('media',''))).path == urlparse(url).path for x in _persisted_remote_images(persisted)), 'Вставлен другой файл'
                rendered=self.page.locator('#editorLayer [aria-label^="Image:"]')
                expect(rendered.first).to_be_visible(timeout=20000)
                assert rendered.count() >= expected_count
                self.inserted.add(fid)
            self.log('individual-file-visible-and-readable',file_id=fid,sha256=actual_hash)

    def visible_files(self):
        return {str(f['id']) for f in _files(self.tree()) if f['name_file'] != '1_bit.png'}

    def file_paths(self):
        result = {}
        def walk(node,prefix=''):
            for f in node.get('files',[]):
                if f['name_file'] != '1_bit.png': result[str(f['id'])] = prefix
            for key,child in node.items():
                if key.startswith('dir-') and isinstance(child,dict): walk(child,'/'.join(filter(None,[prefix,key[4:]])))
        walk(self.tree())
        return result

    def reload_editor(self):
        self.page.reload(wait_until='domcontentloaded',timeout=90000)
        expect(self.page.locator('#initial-loader')).to_be_hidden(timeout=60000)
        self.explorer = None

    def route_failure(self, endpoint, mode):
        pattern = '**' + endpoint
        observed = []
        def handler(route):
            if route.request.method not in ('POST','PUT'):
                route.continue_(); return
            observed.append({'method':route.request.method,'path':endpoint})
            self.log('failure-request-intercepted',method=route.request.method,path=endpoint,mode=mode)
            if mode == 'lost':
                if endpoint.endswith('/files/upload'):
                    data=(self.tmp_path/'retry.png').read_bytes()
                    request_body=route.request.post_data_buffer or b''
                    self.log('multipart-replay',channel='project-api-client',original_image_bytes_in_browser_body=data in request_body,fixture_sha256=hashlib.sha256(data).hexdigest())
                    response=self.session.client.post(endpoint,data={'dir':self.root},files={'files':('retry.png',data,'image/png')},headers=_headers(self.session))
                    http_status=response.status_code
                else:
                    response=route.fetch()
                    http_status=response.status
                payload=response.json()
                rows=payload.get('data',{}).get('results',[])
                self.log('server-operation-result-before-lost-response',http=http_status,success=payload.get('success'),result_count=len(rows),results=[{key:row.get(key) for key in ('id_file','name_file','file_name','name','dir')} for row in rows],error_type=type(payload.get('error')).__name__)
                if http_status!=200 or payload.get('success') is not True:
                    self.result.setdefault('simulation_errors',[]).append('Операция не завершилась на сервере до моделирования потери ответа')
                    route.abort('connectionreset')
                    return
                if endpoint.endswith('/files/upload'):
                    assert rows, 'Ответ загрузки не содержит созданных файлов'
                    for row in rows:
                        fid=str(row['id_file'])
                        self.owned_ids.add(fid)
                        self.original_bytes[fid]=(self.tmp_path/'retry.png').read_bytes()
                route.abort('connectionreset')
            elif mode == 'abort':
                route.abort('internetdisconnected')
            else:
                route.fulfill(status=500, content_type='application/json', body='{"success":false,"error":"QA simulated server error"}')
        self.page.route(pattern, handler)
        self.routes.append((pattern, handler))
        return observed

    def unroute(self):
        for pattern, handler in self.routes:
            self.page.unroute(pattern, handler)
        self.routes.clear()

    def error_seen(self, required=True):
        try:
            expect(self.page.get_by_text(re.compile('Не удалось|ошибка|error', re.I)).last).to_be_visible(timeout=10000)
            self.log('error-visible')
        except AssertionError:
            if required:
                self.result.setdefault('violations',[]).append('После подтверждённого отказа запроса не наблюдалось требуемое сценарием сообщение об ошибке')
            self.log('error-message-not-observed',required=required)
            if required:
                shot=Path(os.environ.get('SLIDER_QA_EVIDENCE_DIR','test-results/library-resilience'))/self.result['case_id']/'refusal-without-message.png'
                try:
                    self.page.screenshot(path=str(shot),timeout=5000)
                except Exception as exc:
                    self.log('refusal-screenshot-gap',error_type=type(exc).__name__)

    def cleanup(self):
        self.unroute()
        for ctx in self.contexts:
            ctx.close()
        self.page.goto('about:blank', wait_until='commit')
        self.capture_owned()
        errors = []
        if self.owned_presentation is not None:
            result = delete_presentation(self.session.client,self.session.token,self.owned_presentation,owner="library-resilience-content",timeout_seconds=60)
            assert result.status in ("success","already_absent")
        for fid in self.owned_ids:
            r = self.session.client.client.request('DELETE', '/api/library/explorer/source/' + fid, headers=_headers(self.session))
            if r.status_code != 200 or r.json().get('success') is not True:
                if any(str(f['id']) == fid for f in _files(self.tree())):
                    errors.append('file:' + fid)
        if self.root_created:
            r = self.session.client.client.request('DELETE','/api/v1/library/folder',json={'id':'dir:'+self.root},headers=_headers(self.session))
            if 'dir-' + self.root in self.full_tree():
                errors.append('folder:' + self.root)
        self.result['cleanup_errors'] = errors
        assert not errors, 'Не очищены собственные данные: ' + ','.join(errors)


def _run_case(h, case, browser):
    cid = case['id'].removeprefix('editor-library-')
    group = case['group']
    if group == 'concurrency':
        pytest.skip('NOT_APPLICABLE: пользователь подтвердил, что совместное изменение библиотеки ещё не реализовано; Команда обменивается только презентациями/шаблонами')
    if group == 'repeat-collision':
        names = ['A','A (1)','B'] + (['A (2)','C'] if cid.endswith('sequence') else [])
        ids = {}
        for name in names: ids[name] = h.seed(name)
        h.rename('B','A')
        new = h.choice('separate')
        assert new not in names
        h.wait(lambda n:'dir-B' not in n and 'dir-'+new in n)
        assert str(h.node(new)['files'][0]['id']) == ids['B']
        if 'C' in names:
            h.rename('C','A'); second = h.choice('separate')
            assert second not in names + [new]
            h.wait(lambda n:'dir-C' not in n and 'dir-'+second in n)
        h.open()
        expected_paths = {fid:(new if name=='B' else second if name=='C' else name) for name,fid in ids.items()}
        assert h.visible_files() == set(ids.values())
        assert h.file_paths() == expected_paths, 'Отдельное переименование смешало папки'
    elif group in ('nested','empty','content'):
        parent = 'P' if group == 'nested' and cid != 'nested-deep-merge' else ''
        def directory(leaf): return '/'.join(filter(None,[parent,leaf]))
        a,b=directory('A'),directory('B')
        ids=[]
        if cid in ('empty-source','empty-both'): h.folder('B')
        else: ids.append(h.seed(b+'/child/deep/leaf' if cid=='nested-deep-merge' else b+'/child' if cid=='merged-nested-content' else b, 'same.svg' if cid=='merged-nested-content' else 'same.png', 'SVG' if cid=='merged-nested-content' else 'PNG', 'blue'))
        if cid in ('empty-target','empty-both'): h.folder('A')
        else: ids.append(h.seed(a+'/child/deep/leaf' if cid=='nested-deep-merge' else a+'/child' if cid=='merged-nested-content' else a,'same.svg' if cid=='merged-nested-content' else 'same.png','SVG' if cid=='merged-nested-content' else 'PNG','orange'))
        if group=='nested':
            outside=h.seed('Q/A','outside.png','PNG','green')
            outside_before=h.node('Q')
        before_paths=h.file_paths()
        destination=directory('C') if cid=='nested-rename' else a
        expected_paths={fid:destination+path[len(b):] if path==b or path.startswith(b+'/') else path for fid,path in before_paths.items()}
        h.rename('B','C' if cid=='nested-rename' else 'A', path=parent)
        if cid=='nested-rename':
            h.wait(lambda n:'dir-B' not in n.get('dir-P',{}) and 'dir-C' in n.get('dir-P',{}))
        else:
            h.choice('merge')
            h.wait(lambda n:'dir-B' not in (n.get('dir-P',{}) if parent else n))
        assert h.visible_files() == set(ids + ([outside] if group=='nested' else [])), 'Состав файлов изменился'
        assert h.file_paths()==expected_paths, 'Операция изменила принадлежность файлов'
        if group=='nested': assert h.node('Q')==outside_before
        if cid=='nested-deep-merge':
            assert set(ids)=={str(f['id']) for f in h.node('A/child/deep/leaf').get('files',[]) if f['name_file']!='1_bit.png'}
            h.content(ids,'A/child/deep/leaf')
        h.open(parent)
        if group=='content':
            destination='A/child' if cid=='merged-nested-content' else 'A'
            h.content(ids,destination)
            h.reload_editor()
            h.content(ids,destination)
        h.open(parent)
        expect(h.explorer.locator('div[alt="C"]' if cid=='nested-rename' else 'div[alt="A"]')).to_be_visible()
        assert h.file_paths()==expected_paths
    elif group=='media':
        if cid=='upload-mixed': ids=h.ui_upload(['PNG','JPEG','SVG'])
        else:
            kind='PNG' if 'png' in cid else 'JPEG'
            ids=h.ui_upload([kind])
            if cid.startswith('rename-'):
                original=h.file(ids[0])['name_file']; h.rename(original,original+'.svg','file')
                h.wait(lambda n:any(str(f['id'])==ids[0] and f['name_file']==original+'.svg' for f in _files(n)))
                expect(h.explorer.get_by_text(original+'.svg',exact=True)).to_be_visible()
        h.content(ids); h.open(); h.content(ids)
    elif group=='names':
        is_folder='folder' in cid
        kind='folder' if is_folder else 'file'
        if is_folder: h.folder('A'); old='A'; fid=None
        else: fid=h.seed(''); old=h.file(fid)['name_file']
        if cid=='name-symbols':
            h.folder('A'); h.rename('A','Отчёт 2026 (тест)'); h.wait(lambda n:'dir-Отчёт 2026 (тест)' in n)
            h.rename(old,'Иллюстрация — 1.svg','file'); h.wait(lambda n:any(f['name_file']=='Иллюстрация — 1.svg' for f in _files(n)))
        elif cid=='name-trim-boundary':
            h.folder('A'); value=' '+'x'*50+' '
            h.rename('A',value); h.wait(lambda n:'dir-'+'x'*50 in n)
            h.rename(old,value,'file'); h.wait(lambda n:any(str(f['id'])==fid and f['name_file'].strip()=='x'*50 for f in _files(n)))
            h.log('file-whitespace-characterized', saved_name=h.file(fid)['name_file'])
        else:
            values=[''] if cid.endswith('empty') else ['   '] if cid.endswith('spaces') else ['a/b','a\\b'] if cid.endswith('path-separators') else ['x'*49,'y'*50,'z'*51]
            for value in values:
                before=h.manifest(); h.rename(old,value,kind)
                if 'boundaries' in cid and len(value)<=50:
                    h.wait(lambda n: 'dir-'+value in n if is_folder else any(str(f['id'])==fid and f['name_file']==value for f in _files(n)))
                    old=value
                else:
                    if len(value)>50: expect(h.page.get_by_text(re.compile('не может быть длиннее 50'))).to_be_visible()
                    if len(value)<=50:
                        expect(h.page.get_by_role('textbox',name='Имя',exact=True)).to_be_hidden(timeout=5000)
                    h.open()
                    assert h.manifest()==before,'Недопустимое имя изменило сохранённые данные'
                h.open()
        h.open(); h.log('name-persistence', manifest=h.manifest())
    elif group=='errors':
        operations = ['upload','merge'] if cid=='error-lost-response' else ['file-rename','folder-rename'] if cid=='error-rename-disconnected' else ['upload' if 'upload' in cid else 'merge' if 'merge' in cid else 'file-rename' if 'file-rename' in cid else 'folder-rename']
        for op in operations:
            ids=[]
            if op=='merge': ids=[h.seed('A',color='orange'),h.seed('B',color='blue')]
            elif op=='file-rename': ids=[h.seed('',name='rename-source.png')]
            elif op=='folder-rename': h.folder('A')
            h.open(); before=h.manifest(); before_ids=h.visible_files()
            endpoint='/api/v1/library/files/upload' if op=='upload' else '/api/v1/library/file' if op=='file-rename' else '/api/v1/library/folder'
            mode='lost' if cid=='error-lost-response' else 'abort' if 'disconnected' in cid else '500'
            observed=h.route_failure(endpoint,mode)
            def action():
                if op=='upload':
                    path=h.tmp_path/'retry.png';path.write_bytes(_bytes('PNG'))
                    with h.page.expect_file_chooser() as chooser: _library_controls(h.explorer).nth(1).click()
                    chooser.value.set_files(str(path))
                elif op=='file-rename': h.rename(h.file(ids[0])['name_file'],'renamed.png','file')
                else:
                    h.rename('B' if op=='merge' else 'A','A' if op=='merge' else 'Renamed')
                    if op=='merge': h.choice('merge')
            if mode=='500':
                with h.page.expect_response(lambda r:urlparse(r.url).path==endpoint and r.request.method in ('POST','PUT'),timeout=30000) as response:
                    action()
                assert response.value.status==500,'Ожидаемый ответ 500 не получен'
                h.log('simulated-response-received',status=500)
            else:
                with h.page.expect_event('requestfailed',predicate=lambda r:urlparse(r.url).path==endpoint,timeout=90000):
                    action()
                h.log('simulated-request-aborted',mode=mode)
            assert observed,'Перехват не сработал'
            assert not h.result.get('simulation_errors'), str(h.result.get('simulation_errors'))
            h.error_seen(required=cid not in ('error-lost-response','error-rename-disconnected'))
            h.unroute()
            if mode != 'lost':
                assert h.manifest()==before, 'Отказ запроса изменил серверное состояние'
                if h.explorer.is_visible():
                    if op=='upload':
                        expect(h.explorer.get_by_role('img',name='retry',exact=True)).to_have_count(0)
                        expect(_library_controls(h.explorer).nth(1)).to_be_visible()
                    elif op=='file-rename':
                        expect(h.explorer.get_by_text(h.file(ids[0])['name_file'],exact=True)).to_be_visible()
                        expect(h.explorer.get_by_text('renamed.png',exact=True)).to_have_count(0)
                    else:
                        expect(h.explorer.locator('div[alt="A"]')).to_be_visible()
                        expect(h.explorer.locator('div[alt="B"]' if op=='merge' else 'div[alt="Renamed"]')).to_have_count(1 if op=='merge' else 0)
                h.log('failed-operation-not-shown-as-saved',operation=op,explorer_visible=h.explorer.is_visible())
            if mode=='lost':
                if op=='merge': h.wait(lambda n:'dir-B' not in n)
                else: h.wait(lambda n:len([f for f in _files(n) if f['name_file']=='retry'])==1)
                h.reload_editor(); h.open()
                assert before_ids.issubset(h.visible_files())
                if op=='merge':
                    assert h.visible_files()==before_ids
                    assert set(ids)=={str(f['id']) for f in h.node('A').get('files',[]) if f['name_file']!='1_bit.png'}
                    for fid in ids:
                        assert hashlib.sha256(h.session.client.client.get(h.file(fid)['link']).content).digest()==hashlib.sha256(h.original_bytes[fid]).digest()
                    expect(h.explorer.locator('div[alt="A"]')).to_be_visible()
                    expect(h.explorer.locator('div[alt="B"]')).to_have_count(0)
                    h.content(ids,'A')
                else:
                    new_ids=h.visible_files()-before_ids
                    assert len(new_ids)==1, 'Потерянный ответ загрузки породил дубли'
                    h.content(sorted(new_ids))
                h.log('lost-response-converged-no-repeat',operation=op)
            else:
                h.reload_editor(); h.open()
                h.log('recovery-through-public-reload',operation=op)
                assert h.manifest()==before,'Отказ запроса изменил серверное состояние'
                action()
                if op=='upload': h.wait(lambda n:len([f for f in _files(n) if f['name_file']=='retry'])==1)
                elif op=='file-rename': h.wait(lambda n:any(f['name_file']=='renamed.png' for f in _files(n)))
                elif op=='merge': h.wait(lambda n:'dir-B' not in n)
                else: h.wait(lambda n:'dir-Renamed' in n and 'dir-A' not in n)
                h.capture_owned(); h.open()
                assert h.visible_files()==before_ids if op!='upload' else len(h.visible_files()-before_ids)==1
                if op=='merge': assert set(ids)=={str(f['id']) for f in h.node('A').get('files',[]) if f['name_file']!='1_bit.png'}
                if op=='upload':
                    for fid in h.visible_files()-before_ids:
                        h.original_bytes[fid]=(h.tmp_path/'retry.png').read_bytes()
                    h.content(sorted(h.visible_files()-before_ids))
                elif op=='file-rename':
                    expect(h.explorer.get_by_text('renamed.png',exact=True)).to_be_visible()
                    expect(h.explorer.get_by_text('rename-source',exact=True)).to_have_count(0)
                    h.content(ids)
                elif op=='folder-rename':
                    expect(h.explorer.locator('div[alt="Renamed"]')).to_be_visible()
                    expect(h.explorer.locator('div[alt="A"]')).to_have_count(0)
                else:
                    expect(h.explorer.locator('div[alt="A"]')).to_be_visible()
                    expect(h.explorer.locator('div[alt="B"]')).to_have_count(0)
                    h.content(ids,'A')
                h.log('failure-and-single-retry-completed',operation=op)
    elif group=='persistence':
        fid=h.seed('A'); second_id=h.seed('B',name='second.png',color='blue'); nested_id=h.seed('A/deep',name='nested.png',color='green'); h.rename('B','A');h.choice('merge');h.wait(lambda n:'dir-B' not in n)
        h.content([fid,second_id],'A'); h.content([nested_id],'A/deep')
        h.rename(h.file(fid)['name_file'],'persisted.svg','file',path='A')
        h.wait(lambda n:any(str(f['id'])==fid and f['name_file']=='persisted.svg' for f in _files(n)))
        before=h.manifest()
        if cid=='persistence-page-reload':
            h.reload_editor();h.open('A')
            expect(h.explorer.get_by_text('persisted.svg',exact=True)).to_be_visible()
            h.content([fid,second_id],'A');h.content([nested_id],'A/deep')
        else:
            ctx=browser.new_context(viewport={'width':1440,'height':900},locale='ru-RU')
            h.contexts.append(ctx);p=ctx.new_page();p.goto(h.base_url+'/auth/login',wait_until='domcontentloaded',timeout=90000)
            p.get_by_role('textbox',name='Электронная почта',exact=True).fill(os.environ['QA_CONTENT_EMAIL'])
            p.get_by_label('Пароль',exact=True).fill(os.environ['QA_CONTENT_PASSWORD'])
            p.get_by_role('button',name='Попробовать',exact=True).click()
            p.wait_for_url(lambda u:'/auth/login' not in u,wait_until='commit',timeout=30000);p.wait_for_load_state('domcontentloaded',timeout=90000)
            explorer,_,_=_open_library(p,h.base_url,h.presentation_id)
            explorer.locator(f'div[alt="{h.root}"]').click();explorer.locator('div[alt="A"]').click()
            expect(explorer.get_by_text('persisted.svg',exact=True)).to_be_visible()
            for own_id in [fid,second_id]:
                img=explorer.get_by_role('img',name=h.file(own_id)['name_file'],exact=True)
                expect(img).to_be_visible()
                p.wait_for_function('(e)=>e.complete && e.naturalWidth>0',arg=img.element_handle(),timeout=15000)
            explorer.locator('div[alt="deep"]').click()
            img=explorer.get_by_role('img',name=h.file(nested_id)['name_file'],exact=True)
            expect(img).to_be_visible()
            p.wait_for_function('(e)=>e.complete && e.naturalWidth>0',arg=img.element_handle(),timeout=15000)
            for own_id in [fid,second_id,nested_id]:
                response=h.session.client.client.get(h.file(own_id)['link'])
                assert response.status_code==200 and response.content==h.original_bytes[own_id]
        assert h.manifest()==before
    else:
        raise AssertionError('Сценарий не реализован: '+cid)
    h.capture_owned()
    h.log('case-completed',persisted_manifest=h.manifest())


@pytest.mark.ui
def test_library_unicode_file_name_survives_reopen(
    content_authed_page, library_api_session, ui_base_url, tmp_path,
):
    """После переименования и отклонённой правки остаётся та же картинка."""
    page = content_authed_page
    page.goto(f'{ui_base_url}/dashboard/presentations', wait_until='domcontentloaded')
    page.locator('a[href*="edit_pres?presentation_id="]').first.click()
    expect(page.locator('#editorLayer')).to_be_visible(timeout=60000)
    presentation_id = int(parse_qs(urlparse(page.url).query)['presentation_id'][0])
    result = {'case_id': 'library-unicode-file-name', 'observations': []}
    library = LibraryRun(page, library_api_session, ui_base_url, presentation_id, tmp_path, result)
    try:
        library.setup()
        file_id, = library.ui_upload(['PNG'])
        name = 'Фото 😀 café'
        library.rename(library.file(file_id)['name_file'], name, 'file')
        expect(library.explorer.get_by_text(name, exact=True)).to_be_visible()
        library.wait(lambda tree: any(
            str(item['id']) == file_id and item['name_file'] == name for item in _files(tree)
        ))

        # Длиннее 50 при любом из двух способов подсчёта символов.
        library.rename(name, 'я' * 50 + '😀', 'file')
        expect(page.get_by_text(re.compile('не может быть длиннее 50'))).to_be_visible()
        page.reload(wait_until='domcontentloaded')
        library.explorer = None
        library.open()
        expect(library.explorer.get_by_text(name, exact=True)).to_be_visible()
        item = library.file(file_id)
        assert item['name_file'] == name
        image = library.session.client.client.get(item['link'])
        assert image.status_code == 200
        assert image.content == library.original_bytes[file_id]
    finally:
        library.cleanup()


@pytest.mark.ui
@pytest.mark.parametrize('case',CASES,ids=[x['id'] for x in CASES])
def test_editor_library_resilience(case, content_authed_page, library_api_session,
    ui_base_url, content_presentation_id, tmp_path, browser):
    result={'case_id':case['id'],'title':case['title'],'status':'RUNNING','observations':[],'cleanup_errors':[]}
    evidence=Path(os.environ.get('SLIDER_QA_EVIDENCE_DIR','test-results/library-resilience'))/case['id']
    evidence.mkdir(parents=True,exist_ok=True)
    h=None
    try:
        if case['group']=='concurrency':
            pytest.skip('NOT_APPLICABLE: совместная библиотека не реализована — прямое уточнение пользователя')
        h=LibraryRun(content_authed_page,library_api_session,ui_base_url,content_presentation_id,tmp_path,result)
        h.setup()
        _run_case(h,case,browser)
        assert not result.get('violations'), '; '.join(result.get('violations',[]))
        result['status']='PASS'
    except pytest.skip.Exception as e:
        result['status']='NOT_APPLICABLE' if str(e).startswith('NOT_APPLICABLE') else 'BLOCKED';result['reason']=str(e);raise
    except BaseException as e:
        result['status']='FAIL';result['error_type']=type(e).__name__;result['reason']=str(e).split('Call log:')[0][:2000];raise
    finally:
        try:
            if h:
                try:
                    content_authed_page.screenshot(path=str(evidence/'final.png'),timeout=5000)
                except Exception as e:
                    result['screenshot_gap']=type(e).__name__
                finally:
                    h.cleanup()
        except BaseException as e:
            result['cleanup_errors'].append(type(e).__name__)
            result['status']='FAIL';raise
        finally:
            (evidence/'runtime.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
