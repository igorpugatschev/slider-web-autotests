"""28930: white-box контракт вариантов на frozen production source."""
import json
import os
from pathlib import Path
import subprocess

import pytest

SHA='ff3127690a7e7026b547bca3992046dd6e0d1d2b'

@pytest.fixture(scope='module')
def production_font_code():
    root=Path(os.environ.get('SLIDER_EDITOR_SOURCE_ROOT','/Volumes/SliderCS/slider/slider-web-editor'))
    paths=['src/lib/Utils/fontUtils.js','src/lib/fonts/fontWeight.ts','src/lib/fonts/fontFaceVariants.ts']
    return {'root':str(root),'files':[subprocess.run(['git','-C',str(root),'show',f'{SHA}:{p}'],capture_output=True,text=True,check=True).stdout for p in paths]}

CASES=[
 ('four-faces',[{'weight':'400','style':'normal'},{'weight':'700','style':'normal'},{'weight':'400','style':'italic'},{'weight':'700','style':'italic'}],['400:normal','400:italic','700:normal','700:italic'],{'weight':'400','style':'normal'}),
 ('duplicate-face',[{'weight':'400'},{'weight':'400'}],['400:normal'],{'weight':'400','style':'normal'}),
 ('only-italic',[{'weight':'400','style':'italic'}],['400:italic'],{'weight':'400','style':'italic'}),
 ('only-bolditalic',[{'weight':'700','style':'italic'}],['700:italic'],{'weight':'700','style':'italic'}),
 ('uppercase-style',[{'weight':'400','style':'ITALIC'}],['400:italic'],{'weight':'400','style':'italic'}),
 ('legacy-bold',[{'weight':'bold'},{'weight':700}],['700:normal'],{'weight':'700','style':'normal'}),
 ('variable-faces',[{'weights':['100','400','900'],'style':'normal'},{'weights':['100','400','900'],'style':'italic'}],['100:normal','100:italic','400:normal','400:italic','900:normal','900:italic'],{'weight':'400','style':'normal'}),
 ('missing-style',[{'weight':'400'}],['400:normal'],{'weight':'400','style':'normal'}),
 ('empty',[],[],{'weight':'400','style':'normal'}),
]

@pytest.mark.parametrize('name,sources,expected,default',CASES,ids=[c[0] for c in CASES])
def test_supported_font_faces_remain_distinct_without_duplicates(production_font_code,name,sources,expected,default):
    bridge=r'''
const fs=require('fs'),vm=require('vm');const input=JSON.parse(fs.readFileSync(0,'utf8'));
const ts=require(input.root+'/node_modules/typescript');
const source=input.files.join('\n').replace(/^import .*$/gm,'').replace(/export\s*\{[\s\S]*?\};?/g,'');
const compiled=ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
const context={exports:{}};vm.runInNewContext(compiled,context,{timeout:1000});
const font={name:'QA family',sources:input.sources};
const variants=context.exports.buildCustomFontFaceVariants(font);
const selected=context.exports.getDefaultFontFaceVariant(font,['400','700']);
process.stdout.write(JSON.stringify({variants,selected,font}));
'''
    data={**production_font_code,'sources':sources}
    result=subprocess.run(['node','-e',bridge],input=json.dumps(data),capture_output=True,text=True,check=True,timeout=20)
    actual=json.loads(result.stdout)
    assert [v['value'] for v in actual['variants']]==expected
    assert len({v['value'] for v in actual['variants']})==len(expected)
    assert actual['selected']==default
    assert actual['font']['sources']==sources
    assert all(v['label'] for v in actual['variants'])
