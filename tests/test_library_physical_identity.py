"""Backend-контракт хранения: исходное имя, display name и физический ресурс независимы."""
import base64
from pathlib import PurePosixPath
from uuid import UUID, uuid4
from utils.api_steps import authorized_get, authorized_post, authorized_put


PNG = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8A' 'AwMCAO+/p9sAAAAASUVORK5CYII=')


def _files(value):
    if isinstance(value, dict):
        if 'id' in value:
            yield value
        for child in value.values():
            yield from _files(child)
    elif isinstance(value, list):
        for child in value:
            yield from _files(child)


def test_uploaded_resource_identity_survives_display_rename(api_client, auth_token):
    """API layer_reason: bytes/path persistence не зависит от рендеринга Editor."""
    original = f'qa-identity-{uuid4().hex}.png'
    file_id = None
    src = None
    try:
        response = authorized_post(api_client, '/api/v1/library/files/upload', auth_token,
                                   data={'dir':''}, files=[('files',(original,PNG,'image/png'))])
        body = response.json()
        results = (body.get('data') or {}).get('results') or []
        if results:
            file_id, src = results[0].get('id_file'), results[0].get('src')
        assert response.status_code == 200 and body.get('success') is True
        assert len(results) == 1 and file_id and src
        assert results[0]['name'] == original
        tree = authorized_get(api_client, '/api/v3/library/tree', auth_token)
        assert tree.status_code == 200 and tree.json().get('success') is True
        assert any(str(f['id']) == str(file_id) for f in _files(tree.json())), 'ID upload отсутствует в own tree'
        meta = authorized_get(api_client, '/api/v1/library/file/meta', auth_token, params={'src':src})
        assert meta.status_code == 200 and meta.json().get('success') is True
        data = meta.json()['data']
        stored = PurePosixPath(data['href']).name
        assert UUID(stored.rsplit('.',1)[0]).version == 7
        assert stored.endswith('.png') and stored != original
        download = authorized_get(api_client, '/api/v1/library/file/download', auth_token, params={'src':src})
        assert download.status_code == 200 and download.content == PNG
        display = 'renamed-'+uuid4().hex
        renamed = authorized_put(api_client, '/api/v1/library/file', auth_token, json={'id':file_id,'name':display})
        assert renamed.status_code == 200 and renamed.json().get('success') is True
        after = authorized_get(api_client, '/api/v1/library/file/meta', auth_token, params={'src':src}).json()['data']
        assert after['name_file'] == display
        assert after['href'] == data['href'] and after['db_src'] == data['db_src']
        assert authorized_get(api_client, '/api/v1/library/file/download', auth_token, params={'src':src}).content == PNG
    finally:
        if file_id:
            removed = authorized_post(api_client, '/library/del', auth_token, data={'id':str(file_id)})
            assert removed.status_code == 200 and removed.json().get('success') is True, 'Own file cleanup failed'
            absent = authorized_get(api_client, '/api/v1/library/file/meta', auth_token, params={'src':src})
            assert absent.status_code == 404 and absent.json().get('success') is False
