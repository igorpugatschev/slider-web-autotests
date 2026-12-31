"""29008: независимые примеры контракта нормализации и выбора свойств, без браузера."""
import json
import os
import re
import subprocess
from pathlib import Path

import pytest

EDITOR = Path(os.getenv('SLIDER_EDITOR_SOURCE_ROOT', '/Volumes/SliderCS/slider/slider-web-editor'))
# Принятый stage; для другого окружения требуется явный полный SHA.
SHA = os.getenv('SLIDER_EDITOR_SOURCE_SHA', 'f8353ff5c33b8e26b95dbf72b3c918430b330afa')


@pytest.fixture(scope='module')
def contract_results():
    assert len(SHA) == 40 and all(c in '0123456789abcdef' for c in SHA)
    source = subprocess.check_output(['git','-C',str(EDITOR),'show',f'{SHA}:src/lib/styleSettings/settings.js'],text=True)
    start = source.index('export function normalizeColor(')
    selection = source.index('export function selectSettings(')
    following = re.search(r'\n(?:export )?function \w+\(', source[selection+1:])
    assert following, 'Не найдена граница чистых функций настроек'
    end = selection + 1 + following.start()
    # Исполняются реальные чистые функции candidate. Ожидания заданы ниже независимо.
    body = source[start:end].replace('export function ', 'function ')
    cases = [
        ['color-short', '#abc', ['colors','accent1']],
        ['color-case', '#AABBCC', ['colors','accent1']],
        ['color-rgb', 'rgb(170,187,204)', ['colors','accent1']],
        ['color-alpha', 'rgba(170,187,204,1)', ['colors','accent1']],
        ['color-transparent', 'transparent', ['colors','accent1']],
        ['size-px', '31px', ['fonts','main','fontSize']],
        ['size-string', '31', ['fonts','main','fontSize']],
        ['spacing-decimal', ' 1.5 ', ['fonts','main','letterSpacing']],
        ['weight-normal', 'normal', ['fonts','main','fontWeight']],
        ['weight-bold', 'bold', ['fonts','main','fontWeight']],
    ]
    program = '''const fs=require('fs'); const input=JSON.parse(fs.readFileSync(0,'utf8'));
const lodash=require(input.root+'/node_modules/lodash');
const api=new Function('cloneDeep','isEqual',input.body+';return {normalizeValue,selectSettings}')(
  lodash.cloneDeep,lodash.isEqual);
const out=Object.fromEntries(input.cases.map(([id,value,path])=>[id,api.normalizeValue(value,path)]));
const a={fonts:{main:{fontSize:24,color:'#aabbcc'}}};
const b={fonts:{main:{fontSize:'24px',color:'rgb(170,187,204)'}}};
const c={fonts:{main:{fontSize:31,color:'#aabbcc'}}};
out['equivalent-dirty']=api.selectSettings(a,b);
out['one-property']=api.selectSettings(a,c);
out['return-original']=api.selectSettings(a,a);
out['all-mode']=api.selectSettings(a,c,'all');
console.log(JSON.stringify(out));'''
    result=subprocess.run(['node','-e',program],input=json.dumps({'root':str(EDITOR),'body':body,'cases':cases}),
        capture_output=True,text=True,check=True)
    return json.loads(result.stdout)


@pytest.mark.parametrize('case,expected', [
    ('color-short','#aabbcc'),('color-case','#aabbcc'),('color-rgb','#aabbcc'),
    ('color-alpha','#aabbcc'),('color-transparent','#00000000'),
    ('size-px',31),('size-string',31),('spacing-decimal',1.5),
    ('weight-normal',400),('weight-bold',700),('equivalent-dirty',[]),('return-original',[]),
    ('one-property',[{'path':['fonts','main','fontSize'],'value':31}]),
    ('all-mode',[{'path':['fonts','main','fontSize'],'value':31},{'path':['fonts','main','color'],'value':'#aabbcc'}]),
])
def test_style_settings_contract(contract_results,case,expected):
    assert contract_results[case] == expected


@pytest.fixture(scope='module')
def application_results():
    source = subprocess.check_output(['git','-C',str(EDITOR),'show',f'{SHA}:src/lib/styleSettings/settings.js'],text=True)
    body = source[source.index('export function normalizeColor('):].replace('export function ', 'function ')
    cases = [
        ['fontSize',24,31,77], ['fontFamily','Arial','Roboto','Georgia'],
        ['fontWeight',400,500,700], ['fontStyle','normal','italic','oblique'],
        ['color','#000000','#2468AC','#734219'], ['letterSpacing',0,2,3],
        ['lineHeight',1,1.5,1.7], ['marginLeft',1,5,11],
    ]
    program = '''const fs=require('fs');const input=JSON.parse(fs.readFileSync(0,'utf8'));
const L=require(input.root+'/node_modules/lodash');
const api=new Function('cloneDeep','isEqual','get','set','DEFAULT_TEXT_MARGIN',input.body+';return {selectSettings,prepareItemUpdates}')(L.cloneDeep,L.isEqual,L.get,L.set,{marginLeft:0,marginRight:0,marginTop:0,marginBottom:0});
const out={};
for(const mode of ['changed','all'])for(const [field,oldValue,newValue,customValue]of input.cases){
 const before={fonts:{title:{[field]:oldValue}}},after={fonts:{title:{[field]:newValue}}};
 const path=field.startsWith('margin')?['marginData',field]:[field];
 const inherited={type:'text',textType:'title'},custom={type:'text',textType:'title'};
 L.set(inherited,path,oldValue);L.set(custom,path,customValue);
 const updates=api.prepareItemUpdates([inherited,custom],api.selectSettings(before,after,mode),before);
 out[mode+':'+field]=updates.map(({item,patch})=>L.get({...item,...patch},path));
}
console.log(JSON.stringify(out));'''
    result=subprocess.run(['node','-e',program],input=json.dumps({'root':str(EDITOR),'body':body,'cases':cases}),capture_output=True,text=True,check=True)
    return json.loads(result.stdout)


@pytest.mark.parametrize('mode',['changed','all'])
@pytest.mark.parametrize('field,expected',[
    ('fontSize',[31,77]), ('fontFamily',['Roboto','Georgia']), ('fontWeight',[500,700]),
    ('fontStyle',['italic','oblique']), ('color',['#2468AC','#734219']),
    ('letterSpacing',[2,3]), ('lineHeight',[1.5,1.7]), ('marginLeft',[5,11]),
])
def test_style_applies_inherited_values_and_preserves_custom(application_results,mode,field,expected):
    """Пользовательский контракт приоритета: меняется наследуемое, сохраняется своё."""
    assert application_results[mode+':'+field] == expected
