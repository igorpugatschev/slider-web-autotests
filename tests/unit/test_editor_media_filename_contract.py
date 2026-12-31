"""Контракт File/Blob: выполняется source exact SHA, ожидания независимы от кода."""
import json
import os
import subprocess
from pathlib import Path
import pytest


@pytest.fixture(scope='module')
def media_mapping():
    # Переносимый default: соседний с AT read-only checkout; env явно переопределяет.
    default_root = Path(__file__).resolve().parents[2].parent / 'slider-web-editor'
    root = Path(os.environ.get('SLIDER_EDITOR_SOURCE_ROOT', str(default_root)))
    sha = os.environ.get('SLIDER_EDITOR_SOURCE_SHA', '')
    if len(sha) != 40 or any(c not in '0123456789abcdef' for c in sha):
        pytest.fail('SLIDER_EDITOR_SOURCE_SHA обязателен: полный 40-hex SHA проверяемого candidate; '
                    'например SLIDER_EDITOR_SOURCE_SHA=fd18e125a1d56b98a31db0a47a9b06c071a01451')
    if not (root / '.git').exists():
        pytest.fail(f'Нет read-only checkout Редактора: {root}; задайте SLIDER_EDITOR_SOURCE_ROOT')
    try:
        source = subprocess.check_output(
            ['git', '-C', str(root), 'show', f'{sha}:src/lib/Images/utils.ts'],
            text=True, stderr=subprocess.PIPE,
        )
    except subprocess.CalledProcessError as exc:
        pytest.fail(f'Git-объект {sha}:src/lib/Images/utils.ts недоступен в {root}: '
                    f'{exc.stderr.strip()}; проверьте SLIDER_EDITOR_SOURCE_SHA')
    # Замкнутый чистый seam: не исполняются импорты store/HTTP или uploadLocalMedia.
    pure = source[source.index('const getExtFromMime ='):source.index('export const uploadLocalMedia =')]
    program = """const {stripTypeScriptTypes}=require('node:module');
const fs=require('node:fs');const input=JSON.parse(fs.readFileSync(0,'utf8'));
const code=stripTypeScriptTypes(input.source).replace('export const ','const ');
const fn=new Function(code+';return createImageFileFromSource')();
const cases=[new File(['X'],'Отчёт.jpg',{type:'image/jpeg'}),new File(['X'],'plain.png'),
new Blob(['X'],{type:'image/jpeg'}),new Blob(['X'],{type:'image/svg+xml'}),
new Blob(['X']),new File(['X'],'   ',{type:'image/png'})];
Promise.all(cases.map(async x=>{const y=fn(x);return {name:y.name,type:y.type,body:await y.text()}}))
.then(x=>console.log(JSON.stringify(x)));"""
    result = subprocess.run(['node', '-e', program], input=json.dumps({'source': pure}),
                            text=True, capture_output=True, check=True)
    return json.loads(result.stdout)


@pytest.mark.parametrize('index,name,mime', [
    (0,'Отчёт.jpg','image/jpeg'), (1,'plain.png','image/png'),
    (2,'image.jpg','image/jpeg'), (3,'image.svg','image/svg+xml'),
    (4,'image.png','image/png'), (5,'image.png','image/png'),
])
def test_file_blob_filename_and_content(media_mapping, index, name, mime):
    assert media_mapping[index] == {'name': name, 'type': mime, 'body': 'X'}
