"""Exercise packaged macOS consent, AST repair and optional real-project file recovery offline."""
import hashlib
import json
import os
from pathlib import Path
import plistlib
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import uuid

ROOT=Path(__file__).resolve().parents[1]
APP=Path(sys.argv[1]).resolve() if len(sys.argv)>1 else ROOT/'dist/Learn Code.app'
SNAPSHOT=len(sys.argv)>2 and sys.argv[2]=='--snapshot'
ACTUAL=Path(sys.argv[2]).resolve(strict=True) if len(sys.argv)>2 and not SNAPSHOT else None
CONFIG=r'''
# Run the actual transport code against an executable that cannot reach Codex.
base=Path(os.environ['LC_PICKER'])
HOME=base/'db'
coach.environment=lambda:(str(base/'transport'),{'LC_PICKER':str(base),'HOME':str(base)})
coach.models=lambda:[dict(id='fixture-sol',name='Test Sol',efforts=['low','high']),
                     dict(id='gpt-6-luna',name='Test Luna',efforts=['max'])]
account=lambda a:dict(ready=True,disconnected=False)
codex_account.read_status=lambda:dict(email=None,plan=None,limits={})
if os.environ.get('LC_ACTUAL'):
    real_run=coach.run_map_command
    def injected_timeout(cmd,**kw):
        data=json.loads(kw['input'].splitlines()[-1]) if kw.get('input') else {}
        if (base/'fault').exists() and [f['path'] for f in data.get('files',[])]==['exercise.py']:
            schema=json.loads(Path(cmd[cmd.index('--output-schema')+1]).read_text())
            if 'chapters' in schema['properties']:kw['timeout']=0.45
        return real_run(cmd,**kw)
    coach.run_map_command=injected_timeout
'''
TRANSPORT=r'''#!/usr/bin/python3
from pathlib import Path
import json,os,sys,time
args=sys.argv[1:]
if args==['login','status']:
    print('Logged in using ChatGPT')
    sys.exit()
assert args[0]=='exec' and '--json' in args and '--ignore-user-config' in args
model=args[args.index('--model')+1]
effort=next(x for x in args if x.startswith('model_reasoning_effort=')).split('=',1)[1].strip('"')
assert (model,effort) in (('fixture-sol','high'),('gpt-6-luna','max'))
schema=json.loads(Path(args[args.index('--output-schema')+1]).read_text())['properties']
data=json.loads(sys.stdin.read().splitlines()[-1])
kind=next(k for k in ('order','architecture','modules','chapters') if k in schema)
event=json.dumps([kind,model,effort])+'\n'
base=Path(os.environ['LC_PICKER'])
with (base/'requests').open('ab',buffering=0) as out:out.write(event.encode())
actual=(base/'actual').exists()
paths=[f['path'] for f in data['files']]
if actual or (base/'snapshot').exists():
    with (base/'requests-files').open('ab',buffering=0) as out:
        out.write((json.dumps([kind,model,effort,paths])+'\n').encode())
    if actual and kind=='chapters' and paths==['exercise.py'] and (base/'fault').exists():
        time.sleep(5) # killed by the real coach timeout handler, no start event
if kind=='order':
    result=dict(summary='复核',goal='核对',order=list(range(len(data['chapters']))))
else:
    modules=[]
    chapters=[]
    for f in data['files']:
        rows=[dict(path=f['path'],line=n,anchor=s.strip(),title='定位源码') for n,s in f['rows'] if s.strip()]
        if actual:
            rows=rows[:3]
            for row in rows:row['anchor']=row['anchor'][:60]
        modules.append(dict(title=f['path'],nodes=[dict(rows[0],detail='读取源码',call='')]))
        for row in rows:
            if 'def save_and_advance(' in row['anchor']:
                modules.append(dict(title='保存',nodes=[dict(row,title='保存函数节点',detail='定位保存函数',call='')]))
            if f['path'].endswith(('.ts','.tsx')) and row['anchor'].startswith(('export function ', 'export const ')) and row['line'] != rows[0]['line']:
                modules[-1]['nodes'].append(dict(row,title='类型源码函数',detail='定位类型函数',call=''))
        chapters.append(dict(title=f['path'],goal='核对步骤',steps=[dict(s,why='验证输入',explain='观察输出',
            question='是否输出？',answer='是',distractor='否',hint='检查打印',reason='已有打印语句') for s in rows]))
    arch=dict(summary='功能',modules=modules)
    course=dict(summary='路线',goal='阅读',chapters=chapters)
    if kind=='chapters' and paths==['module5.py'] and (base/'snapshot-fault').exists():
        chapters[0]['steps'][0]['anchor']='deliberately invalid source anchor'
    result=dict(architecture=arch,course=course) if kind=='architecture' else arch if kind=='modules' else course
Path(args[args.index('--output-last-message')+1]).write_text(json.dumps(result,ensure_ascii=False))
'''
DRIVER=r'''
let base=URL(fileURLWithPath:ProcessInfo.processInfo.environment["LC_PICKER"]!)
let started=Date()
var picks=0
var layoutStarted=false
var dirtyClosePrompts=0
func keepEditing(_ a:NSAlert)->NSApplication.ModalResponse {
    precondition(a.buttons.map( { $0.title } )==["继续编辑","放弃并退出"])
    dirtyClosePrompts+=1
    return .alertFirstButtonReturn
}
let js="""
(()=>{
 const el=id=>document.getElementById(id)
 if(!document.body?.classList.contains('startup-ready')||busy)return 'waiting'
 const check=(cond,info)=>{if(!cond)throw Error(info+' · '+el('toast')?.textContent)}
 const select=(id,value)=>{
    const s=el(id)
    check(s?.matches('select'),'missing '+id)
    s.value=value
    check(s.value===value,'missing option '+value)
    s.dispatchEvent(new Event('change'))
 }
 const options=()=>[...el('mapEffort').options].map(o=>o.value).join(',')
 const onlyMapAction=()=>{
    check(!el('mapSource').hidden&&!el('sourceEdit').disabled,'source preview did not stay usable')
    check(!el('sourceImpact')&&![...el('mapSource').querySelectorAll('button')].some(n=>n.textContent==='看影响'),'legacy source toolbar impact control remains')
    check(el('mapDetails').querySelectorAll('.mapImpactAction').length===1,'expected one map impact action')
 }
 switch(window.stage||0){
 case 0:
    check([...document.querySelectorAll('header nav button')].map(n=>n.textContent).join('|')==='项目导图|学习记录','primary nav was not reduced to two entries')
    check(el('projectMap').getAttribute('aria-current')==='page'&&el('mapOpen')&&!el('mapWorkbench'),'cold start did not enter the project map welcome screen')
    window.stage=1;el('mapOpen').click();break
 case 1:
    check(el('modal').open&&el('mapModel'),'no initial model dialog')
    select('mapModel','gpt-6-luna')
    check(options()==='max','Luna supported strengths')
    el('cancel').click()
    window.stage=2;el('atlasRoute').click();break
 case 2:
    check(el('modal').open,'no dialog after cancel')
    select('mapModel','fixture-sol')
    check(options()==='low,high','Sol supported strengths')
    select('mapEffort','high')
    window.stage=3;el('ok').click();break
 case 3:{
    check(el('routeDone')&&el('regenerateMap'),'selected model did not generate')
    check(!el('wideMap')&&el('zoomIn')&&el('fitMap'),'removed expand action or retained zoom mismatch')
    check(!el('mapProjectMenu').open&&!el('coverageStatus')&&el('mapProjectMenu').contains(el('reloadMap'))&&
      el('mapProjectMenu').contains(el('mapCoverage'))&&!el('mapWorkbench'),'workbench or healthy index/scan control escaped project menu')
    check(!el('mapLayout')&&!el('compareCode')&&!el('openTeacher')&&el('sourcePos').closest('.sourceHead'),'obsolete manual setup or duplicate source controls remained')
    el('mapProjectSummary').click()
    check(el('mapProjectMenu').open,'native project menu did not open')
    el('mapProjectSummary').click()
    const box=id=>el(id).getBoundingClientRect()
    check(el('mapPair').classList.contains('tripleLayout')&&el('assistant').parentNode===el('desk')&&
       box('graph').right<=box('mapStudy').left&&box('mapStudy').right<=box('assistant').left+1,
       'default triple layout must show left map, centered source, right Codex')
    check(el('mapStudy').contains(el('routeDone'))&&box('routeNext').bottom<=box('mapStudy').bottom,'route actions not in the study panel')
    const sidebar=document.querySelector('aside')
    check(sidebar.offsetWidth>170&&sidebar.getBoundingClientRect().right<=box('graph').left+1,'wide launch did not show default file sidebar')
    check(el('mapFilesPane').contains(el('collapse-files'))&&el('graph').contains(el('collapse-graph'))&&
      el('mapStudySource').contains(el('collapse-source'))&&el('assistant').contains(el('collapse-codex'))&&
      !el('mapPanel')&&!el('mapChat'),'controls are not local to all four headers')
    el('collapse-files').click()
    check(sidebar.offsetWidth===0,'file sidebar did not close after explicit toggle')
    const cards=[el('mapCoach'),el('mapCoach').querySelector('.teachNote'),el('stepQuiz'),el('mapStepTip')]
    check(cards.every(n=>n&&n.getClientRects().length),'learning cards not visible in Explain')
    check(el('mapCoach').textContent.includes('从一个任务开始')&&el('mapCoach').textContent.includes('为什么读这里')&&el('stepQuiz').textContent.includes('试一试'),'wrong learning-route fixture')
    el('modify').click()
    check(mode==='propose'&&cards.every(n=>n.getClientRects().length===0),'learning cards leaked into Edit')
    check(el('mapStudy').contains(el('routeNext'))&&!el('routeNext').hidden,'Edit unexpectedly removed source navigation')
    el('explain').click()
    check(mode==='ask'&&cards.every(n=>n.getClientRects().length),'returning to Explain did not restore learning cards')
    el('prompt').value='本地原生布局验证'
    el('collapse-codex').click()
    check(!el('rail-codex').hidden&&el('assistant').hidden&&!el('graph').hidden&&!el('mapStudySource').hidden,'Codex control affected another pane')
    el('expand-codex').click()
    check(el('rail-codex').hidden&&!el('assistant').hidden,'Codex rail did not restore only its own pane')
    el('collapse-graph').click()
    check(el('graph').hidden&&!el('rail-graph').hidden&&!el('assistant').hidden&&!el('mapStudySource').hidden,'graph collapse affected another pane')
    el('expand-graph').click()
    check(!el('graph').hidden,'graph rail did not restore')
    check(el('prompt').value==='本地原生布局验证','Codex toggle lost draft')
    window.stage=50;return 'layout-narrow'
 }
 case 50:
    if(innerWidth>1000||el('mapPair').classList.contains('tripleLayout'))return 'waiting for narrow dual layout'
    el('mapTabCodex').click()
    check(el('mapCoach').textContent.includes('为什么读这里'),'Codex tab did not open current step explanation')
    check(!el('mapStudyCodex').hidden&&el('mapStudySource').hidden&&el('assistant').parentNode===el('mapStudyCodex'),'Codex tab did not take the narrow study pane')
    check(el('prompt').value==='本地原生布局验证','narrow fallback lost Codex draft')
    el('routeNext').click()
    check(!el('mapStudySource').hidden&&el('mapStudyCodex').hidden&&!el('mapSource').hidden,'next step did not reveal source')
    window.stage=51;return 'layout-wide'
 case 51:
    if(innerWidth<1100||!el('mapPair').classList.contains('tripleLayout'))return 'waiting for wide three-pane layout'
    check(!el('mapStudySource').hidden&&el('assistant').parentNode===el('desk'),'automatic wide return did not restore both panes')
    check(el('prompt').value==='本地原生布局验证','widening lost draft')
    check(document.querySelector('aside').offsetWidth===0,'widening reopened explicitly closed file sidebar')
    window.stage=4;el('open').click();break
 case 4:
    check(!el('modal').open&&el('routeDone')&&el('mapPair').classList.contains('tripleLayout'),'reopen asked to generate or used stale manual dual')
    check(document.querySelector('aside').offsetWidth===0,'project reopen discarded saved CPU-local sidebar preference')
    window.stage=5;el('regenerateMap').click();break
 case 5:
    check(el('modal').open&&el('mapModel').value==='fixture-sol'&&el('mapEffort').value==='high','cached model preference')
    select('mapModel','gpt-6-luna');el('cancel').click()
    check(!el('modal').open&&el('routeDone'),'cancel erased cached route')
    window.stage=6;el('regenerateMap').click();break
 case 6:
    check(el('modal').open,'no regeneration dialog')
    select('mapModel','gpt-6-luna')
    check(el('mapEffort').value==='max','Luna strength')
    window.stage=7;el('ok').click();break
 case 7:
    check(el('routeDone')&&!el('modal').open,'regeneration not displayed')
    window.stage=8;el('open').click();break
 case 8:
    check(el('modal').open&&el('mapCoverage').textContent.includes('2 / 3'),'initial AST coverage')
    select('mapModel','gpt-6-luna')
    window.stage=9;el('ok').click();break
 case 9:
    check(el('routeTitle')?.textContent.includes('Choose input'),'workflow intro did not lead the route')
    check(el('mapLines').querySelectorAll('.currentRange').length>=2,'workflow block not highlighted')
    for(const expected of ['Load records','Keep result']){
        el('routeNext').click()
        check(el('routeTitle')?.textContent.includes(expected),'wrong workflow step: '+expected)
    }
    const routeImpact=el('routeImpact').querySelector('button')
    check(routeImpact?.textContent==='查看改动影响','no title-adjacent route action')
    onlyMapAction()
    el('sourceClose').click()
    check(el('mapSource').hidden&&routeImpact.offsetHeight>0,'route action vanished with source pane')
    window.stage=30;routeImpact.click();break
 case 30:
    check(!el('modal').open&&!el('mapImpactLayer').hidden&&document.querySelector('.impactFocus'),'no visible route impact layer')
    el('mapImpactDetails').click()
    check(el('modal').open&&el('caption').textContent==='改代码前看影响','impact detail dialog not open')
    check(el('body').innerText.includes('Demo.save_and_advance')&&el('body').innerText.includes('跳过同一 try'),'impact evidence')
    const caller=[...document.querySelectorAll('[data-impact-link]')].find(n=>n.textContent.includes('Demo.accept'))
    check(caller,'impact caller missing')
    window.stage=31;caller.click();break
 case 31:
    check(!el('modal').open&&document.querySelector('#mapLines .currentLine').textContent.includes('self.save_and_advance'),'impact link did not locate caller')
    el('features').click()
    const node=[...document.querySelectorAll('.feature')].find(n=>n.textContent.includes('保存函数节点'))
    check(node,'no test function map node')
    node.click()
    onlyMapAction()
    el('sourceClose').click()
    const archImpact=el('architectureImpact').querySelector('button')
    check(archImpact?.textContent==='查看改动影响'&&archImpact.offsetHeight>0,'no map node action with source closed')
    window.stage=32;archImpact.click();break
 case 32:
    check(!el('modal').open&&el('mapImpactLayer').innerText.includes('Demo.save_and_advance'),'wrong architecture target')
    el('mapImpactClear').click()
    check(el('mapImpactLayer').hidden&&!document.querySelector('.impactFocus'),'clear did not remove layer')
    const top=[...document.querySelectorAll('.feature')].find(n=>n.dataset.mapFile==='main.py'&&n.textContent.includes('定位源码'))
    check(top,'no test unbound map node')
    top.click()
    check(!el('architectureImpact').querySelector('button'),'unbound source line offered impact')
    el('atlasRoute').click()
    el('routeNext').click()
    check(el('routeTitle')?.textContent.includes('保存后寻找下一项'),'wrong final workflow step')
    window.stage=10;el('mapCoverage').click();break
 case 10:
    check(el('modal').open&&el('body').innerText.includes('SyntaxError: invalid syntax'),'structured error not shown')
    window.stage=11;document.querySelector('[data-diagnostic]').click();break
 case 11:
    check(el('sourceName').textContent==='scratch.py'&&el('sourcePos').textContent.startsWith('L5:C'),'literal error location')
    window.stage=12;el('mapCoverage').click();break
 case 12:
    window.stage=13;document.querySelector('[data-reindex]').click();break
 case 13:
    check(el('parseRetryNote')?.textContent.includes('仍未通过解析'),'failed retry did not refresh')
    return 'repair'
 case 14:
    window.stage=15;document.querySelector('[data-reindex]').click();break
 case 15:
    check(el('parseRetryNote')?.textContent.includes('已通过解析'),'repaired file was not indexed')
    check(el('mapCoverage').textContent.includes('3 / 3'),'coverage not updated')
    check(el('coverageStatus').textContent.includes('现有导图尚未更新'),'old map update not marked')
    el('close').click()
    check(el('routeDone'),'previous route was lost')
    window.stage=16;el('open').click();break
 case 16:
    check(el('modal').open&&el('mapModel'),'no JavaScript project model dialog')
    select('mapModel','fixture-sol');select('mapEffort','high')
    window.stage=17;el('ok').click();break
 case 17:{
    check(el('routeDone'),'JavaScript route missing')
    let button
    for(let i=0;i<16;i++){
        button=el('routeImpact').querySelector('button')
        if(button&&el('routeTitle').textContent.includes('a-writer.mjs'))break
        el('routeNext').click()
    }
    check(button&&el('routeTitle').textContent.includes('a-writer.mjs'),'no JavaScript route action')
    onlyMapAction()
    el('sourceClose').click()
    check(el('mapSource').hidden&&button.offsetHeight>0,'JavaScript route action not visible without source')
    window.stage=18;button.click();break
 }
 case 18:{
    check(!el('mapImpactLayer').hidden&&el('mapImpactLayer').innerText.includes('confirmRow'),'JavaScript graph impact missing')
    el('mapImpactDetails').click()
    const text=el('body').innerText
    check(el('modal').open&&text.includes('writeRow')&&text.includes('JavaScript')&&text.includes('文件写入调用')&&text.includes('条件：'),'missing JavaScript evidence')
    check(!text.includes('shadowed ·'),'shadowed binding falsely linked')
    const link=[...document.querySelectorAll('[data-impact-link]')].find(n=>n.textContent.includes('confirmRow'))
    check(link,'no cross-file JavaScript caller link')
    window.stage=19;link.click();break
 }
 case 19:{
    check(!el('modal').open&&el('sourceName').textContent==='b-caller.mjs'&&
      document.querySelector('#mapLines .currentLine').textContent.includes('return persist(value)'),'wrong JavaScript caller line')
    el('features').click()
    const node=[...document.querySelectorAll('.feature')].find(n=>n.dataset.mapFile==='a-writer.mjs')
    check(node,'no JavaScript architecture node')
    node.click()
    onlyMapAction()
    el('sourceClose').click()
    const button=el('architectureImpact').querySelector('button')
    check(button?.offsetHeight>0,'no JavaScript architecture action')
    window.stage=20;button.click();break
 }
 case 20:
    check(!el('modal').open&&el('mapImpactLayer').innerText.includes('writeRow'),'JavaScript architecture action opened wrong target')
    window.stage=40;el('open').click();break
 case 40:
    check(el('modal').open&&el('mapModel'),'no TypeScript project model dialog')
    select('mapModel','fixture-sol');select('mapEffort','high')
    window.stage=41;el('ok').click();break
 case 41:{
    el('features').click()
    const node=[...document.querySelectorAll('.feature')].find(n=>n.dataset.mapFile==='a-core.ts'&&n.textContent.includes('类型源码函数'))
    check(node,'no TypeScript function architecture node')
    node.click()
    check(el('architectureImpact').querySelector('button'),'no TypeScript map action')
    window.stage=42;el('architectureImpact').querySelector('button').click();break
 }
 case 42:{
    const panel=el('mapImpactLayer')
    check(!panel.hidden&&!el('modal').open,'TypeScript impact obstructed graph')
    check(panel.innerText.includes('改动影响 · limit')&&panel.innerText.includes('Counter')&&panel.innerText.includes('clamp'),'missing TS upstream or downstream')
    check(document.querySelector('[data-map-file="b-view.tsx"].impactUpstream'),'TSX upstream node not tinted')
    check(document.querySelector('[data-map-file="c-validate.ts"].impactDownstream'),'TS downstream node not tinted')
    check(document.querySelector('[data-impact-edge="in"]')&&document.querySelector('[data-impact-edge="out"]'),'missing verified directional arrows')
    const link=panel.querySelector('[data-role="in"] button')
    check(link,'missing TSX source anchor')
    window.stage=43;link.click();break
 }
 case 43:{
    check(el('sourceName').textContent==='b-view.tsx'&&document.querySelector('#mapLines .currentLine').textContent.includes('limit(props)'),'TSX caller not opened at exact line')
    const node=[...document.querySelectorAll('.feature')].find(n=>n.dataset.mapFile==='b-view.tsx'&&n.textContent.includes('类型源码函数'))
    check(node,'no TSX function node')
    node.click()
    window.stage=44;el('architectureImpact').querySelector('button').click();break
 }
 case 44:
    check(!el('mapImpactLayer').hidden&&el('mapImpactLayer').textContent.includes('Chip（组件引用）'),'JSX reference not separated from calls: '+el('mapImpactLayer').textContent+' · '+el('architectureImpact').textContent+' · '+el('sourcePos').textContent)
    check(el('mapImpactLayer').querySelector('[data-role="unknown"]').innerText.includes('props.callback'),'runtime callback not distinguished')
    check(document.querySelector('[data-impact-edge="out"][stroke-dasharray]'),'JSX reference should be dashed')
    el('mapImpactClear').click()
    check(el('mapImpactLayer').hidden&&!document.querySelector('[data-impact-edge]')&&!document.querySelector('.impactUpstream'),'impact persists after clearing')
    check(el('mapCode').hidden&&el('sourceEdit').textContent==='编辑','initial source must be read-only')
    window.stage=60;el('sourceEdit').click();break
 case 60:
    check(!el('mapCode').hidden&&el('code')===null,'edit did not stay in the actual map source panel')
    window.inlineBase=el('mapCode').value
    window.inlineDraft=window.inlineBase+'\\n/* native inline edit */\\n'
    el('mapCode').value=window.inlineDraft
    el('mapCode').dispatchEvent(new Event('input'))
    el('collapse-source').click()
    check(el('mapStudySource').hidden&&!el('rail-source').hidden&&!el('graph').hidden&&!el('assistant').hidden,'collapsing source changed another pane')
    el('expand-source').click()
    check(!el('mapStudySource').hidden&&el('mapCode').value===window.inlineDraft,'source rail did not restore unsaved edit')
    window.stage=58;return 'guard-inline'
 case 58: return 'guard-inline'
 case 61:{
    const a=[...document.querySelectorAll('.feature')].find(n=>n.dataset.mapFile==='a-core.ts')
    check(a,'second source not found')
    a.click()
    check(el('mapCode').hidden,'switched file should be read-only')
    const b=[...document.querySelectorAll('.feature')].find(n=>n.dataset.mapFile==='b-view.tsx')
    b.click()
    window.stage=62;el('sourceEdit').click();break
 }
 case 62:
    check(!el('mapCode').hidden&&el('mapCode').value===window.inlineDraft,'switching files lost the map draft')
    window.stage=63;el('mapEditSave').click();break
 case 63:
    check(el('mapDiffTitle').textContent==='保存对源码的修改？'&&el('mapDiffBody').textContent.includes('native inline edit'),'no verified local preview')
    el('reject').click()
    check(!el('mapCode').hidden&&el('mapCode').value===window.inlineDraft,'canceling preview lost the draft')
    window.stage=64;el('mapEditSave').click();break
 case 64:
    check(el('mapDiff').open,'no save confirmation')
    window.stage=65;el('accept').click();break
 case 65:
    check(el('mapCode').hidden&&el('sourcePos').textContent.includes('只读')&&el('mapLines').innerText.includes('native inline edit'),'save did not return to updated read-only source')
    check(!el('mapSourceChanged').hidden,'saved source changes did not guard old graph positions')
    window.stage=66;el('sourceEdit').click();break
 case 66:
    el('mapCode').value=window.inlineDraft+'/* conflicting draft */\\n'
    el('mapCode').dispatchEvent(new Event('input'))
    window.stage=67;el('mapEditSave').click();break
 case 67:
    check(el('mapDiff').open,'conflict test failed to open preview')
    return 'external-inline'
 case 68:
    check(el('mapDiffNote').textContent.includes('其他程序修改'),'disk change did not block local write')
    el('reject').click()
    check(el('mapCode').value.includes('conflicting draft')&&el('mapCodeState').textContent.includes('磁盘已变更')&&el('mapEditSave').disabled,'external edit was not protected')
    el('mapEditCancel').click()
    check(el('modal').open&&el('caption').textContent==='放弃未保存的改动？','discard is not explicit')
    window.stage=69;el('ok').click();break
 case 69:
    check(el('mapCode').hidden&&el('mapLines').innerText.includes('external inline source')&&!el('mapLines').innerText.includes('conflicting draft'),'discard did not reopen current disk version')
    window.stage=70;el('sourceEdit').click();break
 case 70:
    check(!el('mapCode').hidden,'map source did not reopen')
    window.workbenchBaseline=el('mapCode').value
    window.workbenchDraft=window.workbenchBaseline+'/* navigation draft */\\n'
    el('mapCode').value=window.workbenchDraft
    el('mapCode').dispatchEvent(new Event('input'))
    el('prompt').value='只保存在导图的提问'
    el('mapProjectSummary').click()
    check(el('mapProjectMenu').open&&!el('mapWorkbench')&&!el('home'),'obsolete independent editor entry is visible')
    el('mapProjectSummary').click()
    window.stage=71;mapCompare('a-core.ts');break
 case 71:{
    if(!document.querySelector('.mapCompareInput'))return 'waiting for comparison'
    window.stage=711;mapCompare('c-validate.ts');break
 }
 case 711:{
    if(document.querySelectorAll('[data-source-group]').length!==3)return 'waiting for third independent group'
    const [main,two,three]=document.querySelectorAll('[data-source-group]')
    check(two.querySelector('.fileTabOpen').title==='a-core.ts'&&three.querySelector('.fileTabOpen').title==='c-validate.ts'&&
      main.querySelector('.fileTabOpen'),'source groups do not own independent tabs')
    const from=main.querySelector('.fileTabOpen'),to=two.querySelector('.sourceGroupBar')
    to.scrollIntoView({block:'center',inline:'center'})
    const rect=to.getBoundingClientRect()
    const transfer=new DataTransfer()
    const drag=(target,type,opts={})=>target.dispatchEvent(new DragEvent(type,
      {bubbles:true,cancelable:true,dataTransfer:transfer,clientX:rect.left+25,clientY:rect.top+10,...opts}))
    drag(from,'dragstart');drag(to,'dragover')
    const hint=el('mapSourceDropHint')
    check(!hint.hidden&&hint.innerText.trim()==='松开移到此组'&&two.classList.contains('sourceGroupDrop')&&
      getComputedStyle(hint).pointerEvents==='none'&&hint.getBoundingClientRect().width>0,'existing target has no rendered move hint: '+JSON.stringify({label:hint.innerText,hidden:hint.hidden,kind:hint.dataset.kind,group:two.className,rect:rect.toJSON(),zone:el('mapGroupWorkspace').getBoundingClientRect().toJSON()}))
    drag(to,'dragover',{altKey:true})
    check(hint.innerText.trim()==='松开复制到此组','Option hover did not update the label')
    drag(from,'dragend')
    check(hint.hidden&&!two.classList.contains('sourceGroupDrop'),'drag end left a hint or highlight behind')
    three.querySelector('[data-group-fold]').click()
    check(three.classList.contains('foldedGroup')&&!two.classList.contains('foldedGroup'),'folding one group affected another')
    three.querySelector('[data-group-fold]').click()
    three.querySelector('[data-group-close]').click()
    check(two.querySelector('[data-open][title="c-validate.ts"]'),'closing a group did not merge its file tab into the adjacent group')
    const right=two.querySelector('.mapCompareInput')
    check(el('graph')&&right.readOnly&&el('mapStudySource').contains(right),'comparison left source pane or opened editable')
    right.focus();right.setSelectionRange(0,8);right.dispatchEvent(new Event('select'))
    check(el('context').textContent.includes('a-core.ts · L1'),'compare selection does not name its own file')
    el('clearMapSelection').click()
    check(el('context').hidden&&!el('takeHint'),'redundant context or hint button remained')
    document.querySelector('[data-compare-close]').click()
    const a=el('mapFileTabs').querySelector('[data-open][title="a-core.ts"]')
    check(a&&main.querySelector('[data-open][title="c-validate.ts"]'),'closing the last comparison lost merged file tabs')
    window.stage=72;a.click();break
 }
 case 72:{
    check(el('sourceName').textContent==='a-core.ts'&&el('mapFileTabs').querySelector('.selected button').title==='a-core.ts','opening a tab did not switch graph source')
    const b=el('mapFileTabs').querySelector('[data-open][title="b-view.tsx"]')
    window.stage=73;b.click();break
 }
 case 73:
    check(el('graph')&&el('prompt').value==='只保存在导图的提问'&&el('mapLines').textContent.includes('navigation draft'),'returning to source tab lost source or question draft')
    window.stage=74;el('sourceEdit').click();break
 case 74:
    check(el('graph')&&el('projectMap').getAttribute('aria-current')==='page'&&el('mapCode').value===window.workbenchDraft,'common editing area unavailable in map')
    el('mapCode').value=window.workbenchBaseline;el('mapCode').dispatchEvent(new Event('input'))
    el('sourceEdit').click()
    window.stage=75
    api('read',{name:'deep_sample.py'}).then(f=>el('graph').previewFailedSource(f.name,1250,f))
    break
 case 75:{
    if(el('sourceName').textContent!=='deep_sample.py'||el('sourceEdit').disabled)return 'waiting for long source'
    const row=el('mapLines').querySelector('.currentLine'),mark=row?.querySelector('.kw')
    check(row?.dataset.line==='1250'&&mark&&el('mapLines').scrollTop>20000,'failed to reveal deep source line')
    window.readView={top:el('mapLines').scrollTop,y:row.getBoundingClientRect().y,x:mark.getBoundingClientRect().x,color:getComputedStyle(mark).color}
    const sel=getSelection()
    sel.setBaseAndExtent(mark.firstChild,0,mark.firstChild,3)
    window.stage=76;el('sourceEdit').click();break
 }
 case 76:{
    const row=el('mapLines').querySelector('.currentLine'),mark=row?.querySelector('.kw'),code=el('mapCode')
    check(!code.hidden&&row?.dataset.line==='1250'&&el('mapLines').scrollTop===window.readView.top&&Math.abs(row.getBoundingClientRect().y-window.readView.y)<1,'native edit jumped away from original row')
    check(getComputedStyle(mark).color===window.readView.color&&Math.abs(code.getBoundingClientRect().x-window.readView.x)<1,'native edit changed syntax or text alignment')
    check(code.value.slice(code.selectionStart,code.selectionEnd)==='def','native edit lost source selection')
    el('sourceEdit').click()
    window.stage=77;break
 }
 case 77:
    check(el('mapCode').hidden&&el('mapLines').scrollTop===window.readView.top&&getSelection().toString()==='def','native read-only toggle lost selection or vertical scroll')
    return 'pass'
 }
 return String(window.stage)
})()
"""
func poll() {
    precondition(Date().timeIntervalSince(started)<34,"test did not complete")
    if let view=mainWindow.view {
        if !layoutStarted {
            layoutStarted=true
            mainWindow.window.setContentSize(NSSize(width:1440,height:900))
        }
        view.evaluateJavaScript(js){ value,error in
            precondition(error==nil,String(describing:error))
            if value as? String=="layout-narrow" {
                mainWindow.window.setContentSize(NSSize(width:900,height:580))
            }
            if value as? String=="layout-wide" {
                mainWindow.window.setContentSize(NSSize(width:1440,height:900))
            }
            if value as? String=="repair" {
                let fixed=base.appendingPathComponent("diagnostic/scratch.py")
                try! "print('repaired')\n".write(to:fixed,atomically:true,encoding:.utf8)
                view.evaluateJavaScript("window.stage=14")
            }
            if value as? String=="guard-inline" {
                if !mainWindow.window.isDocumentEdited || mainWindow.busy {return}
                let file=base.appendingPathComponent("typescript/b-view.tsx")
                let text=try! String(contentsOf:file,encoding:.utf8)
                precondition(!text.contains("native inline edit"))
                mainWindow.window.performClose(nil)
                precondition(dirtyClosePrompts==1 && mainWindow.window.isDocumentEdited)
                view.evaluateJavaScript("window.stage=61")
            }
            if value as? String=="external-inline" {
                let file=base.appendingPathComponent("typescript/b-view.tsx")
                let text=try! String(contentsOf:file,encoding:.utf8)
                precondition(text.contains("native inline edit") && !text.contains("conflicting draft"))
                try! ("/* external inline source */\n"+text).write(to:file,atomically:true,encoding:.utf8)
                view.evaluateJavaScript("window.stage=68;document.getElementById('accept').click()")
            }
            if value as? String=="74" {
                let text=String(repeating:"# padding line for editor verification\n",count:1249) +
                    "def deep_target():\n    return 1\n" + String(repeating:"pass\n",count:60)
                try! text.write(to:base.appendingPathComponent("typescript/deep_sample.py"),atomically:true,encoding:.utf8)
            }
            if value as? String=="pass" && !mainWindow.busy {
                if mainWindow.window.isDocumentEdited {return}
                try! Data().write(to:base.appendingPathComponent("pass"))
                app.terminate(nil)
            }
        }
    }
    DispatchQueue.main.asyncAfter(deadline:.now()+0.12,execute:poll)
}
DispatchQueue.main.asyncAfter(deadline:.now()+0.1,execute:poll)
app.run()
'''

RETRY_FLOW=r'''
 switch(window.stage||0){
 case 0: window.stage=1;el('open').click();break
 case 1:
    check(el('modal').open&&el('mapModel'),'no initial model dialog')
    select('mapModel','fixture-sol')
    select('mapEffort','high')
    window.stage=2;el('ok').click();break
 case 2:
    check(el('coverageStatus')?.textContent.includes('1 份导图分析待重试'),'failed file did not surface')
    check(el('routeDone')&&el('routeTitle').textContent.includes('选择文件'),'verified GUI route not retained: '+el('routeTitle')?.textContent)
    window.stage=3;el('mapCoverage').click();break
 case 3:
    check(el('analysisFailures')?.innerText.includes('exercise.py')&&el('analysisFailures').innerText.includes('Codex 响应超时'),
      'timeout was not attributed to the actual file')
    check(!el('analysisFailures').innerText.includes('review_excel_gui.py'),'success incorrectly marked failed')
    window.stage=4;document.querySelector('[data-analysis-source]').click();break
 case 4:
    check(el('sourceName').textContent==='exercise.py'&&el('sourcePos').textContent.startsWith('L1'),'source jump missing')
    window.stage=5;el('open').click();break
 case 5:
    check(!el('modal').open&&el('coverageStatus')?.textContent.includes('1 份导图分析待重试'),'saved partial map lost on reopen')
    el('mapCoverage').click()
    window.stage=6;document.querySelector('[data-analysis-retry]').click();break
 case 6:
    check(el('caption').textContent==='仅重试此文件'&&el('body').innerText.includes('Test Sol')&&
      el('body').innerText.includes('exercise.py')&&!el('body').innerText.includes('review_excel_gui.py'),'incorrect retry consent scope')
    el('cancel').click()
    el('mapCoverage').click()
    window.stage=7;document.querySelector('[data-analysis-retry]').click();break
 case 7:
    check(el('modal').open&&el('ok').textContent==='确认重试','missing single-file confirmation')
    return 'recovery'
 case 8:
    window.stage=9;el('ok').click();break
 case 9:
    check(!el('coverageStatus')?.textContent.includes('待重试')&&el('routeDone'),'single-file retry did not recover')
    check(el('toast').textContent.includes('exercise.py 已补齐，未重跑其他文件'),'missing local recovery outcome')
    el('mapCoverage').click()
    check(!el('analysisFailures'),'old failed-file diagnostic remained')
    return 'pass'
 }
 return String(window.stage)
'''

SNAPSHOT_FLOW=r'''
 const openNode=name=>{
    const node=[...document.querySelectorAll('.feature')].find(n=>n.dataset.mapFile===name)
    check(node,'missing previous node: '+name)
    node.click()
 }
 switch(window.stage||0){
 case 0: window.stage=1;el('open').click();break
 case 1:
    check(el('modal').open&&el('mapModel'),'initial confirmation missing')
    select('mapModel','fixture-sol');select('mapEffort','high')
    window.stage=2;el('ok').click();break
 case 2:
    check(el('routeDone')&&el('routeTitle').textContent.includes('module0.py'),'opening route missing')
    el('routeDone').click()
    return 'edit-project'
 case 3:
    el('mapProjectSummary').click()
    check(el('mapProjectMenu').open,'rescan menu did not open')
    window.stage=4;el('reloadMap').click();break
 case 4:
    check(!el('modal').open&&el('mapSnapshot'),'rescan did not restore old map without confirmation')
    check(el('routeDone').checked&&el('routeTitle').textContent.includes('module0.py'),'old progress lost')
    el('mapChanges').click()
    check(el('modal').open&&el('body').innerText.includes('已修改')&&el('body').innerText.includes('module5.py'),'change details missing')
    el('close').click()
    el('features').click()
    openNode('module5.py')
    check(el('mapSource').hidden&&el('architectureImpact').textContent.includes('位置已失效'),'changed map node jumped to stale source')
    window.stage=5;openNode('module0.py');break
 case 5:
    if(el('mapSource').hidden)return 'waiting for disk verification'
    check(el('sourceName').textContent==='module0.py'&&el('sourcePos').textContent.startsWith('L1'),'unchanged node refused verified source')
    window.stage=6;el('open').click();break
 case 6:
    check(!el('modal').open&&el('mapSnapshot'),'reopen lost old graph')
    el('atlasRoute').click()
    check(el('routeDone').checked,'reopen lost learning progress')
    window.stage=7;el('regenerateMap').click();break
 case 7:
    check(el('caption').textContent==='更新项目导图'&&el('mapModel').value==='fixture-sol'&&
      el('mapEffort').value==='high','refresh did not suggest compatible model')
    el('cancel').click()
    check(!el('modal').open&&el('routeDone').checked,'cancel lost old route')
    return 'start-fault'
 case 8:
    window.stage=9;el('regenerateMap').click();break
 case 9:
    check(el('modal').open&&el('ok').textContent==='确认并更新','refresh confirmation missing')
    window.stage=10;el('ok').click();break
 case 10:
    check(!el('modal').open&&el('mapSnapshot')&&el('routeDone').checked,'failed refresh replaced map or progress')
    check(el('coverageStatus')?.textContent.includes('1 份导图分析待重试'),'failed new batch not visible')
    el('mapCoverage').click()
    check(el('analysisFailures')?.innerText.includes('module5.py'),'failed batch did not name the edited file')
    el('close').click()
    return 'remove-fault'
 case 11:
    window.stage=12;el('regenerateMap').click();break
 case 12:
    check(el('modal').open&&el('ok').textContent==='确认并继续','compatible refresh was not resumable')
    window.stage=13;el('ok').click();break
 case 13:
    check(!el('mapSnapshot')&&!el('modal').open&&el('routeDone').checked,'recovery left stale map or lost unchanged progress')
    check(!el('coverageStatus')?.textContent.includes('待重试'),'failure remains after recovery')
    return 'pass'
 }
 return String(window.stage)
'''


with tempfile.TemporaryDirectory() as tmp:
    base=Path(tmp).resolve()
    app=base/'OfflineLearnCode.app'
    shutil.copytree(APP,app)
    contents=app/'Contents'
    plist=contents/'Info.plist'
    values=plistlib.loads(plist.read_bytes())
    values['CFBundleIdentifier']='test.learncode.a'+uuid.uuid4().hex
    plist.write_bytes(plistlib.dumps(values))
    helper=contents/'Resources/desk.py'
    code=helper.read_text()
    marker="if __name__=='__main__':"
    assert code.count(marker)==1
    helper.write_text(code.replace(marker,CONFIG+'\n'+marker))
    tool=base/'transport'
    tool.write_text(TRANSPORT)
    tool.chmod(0o700)
    db_path=base/'db'
    db_path.mkdir()
    with sqlite3.connect(db_path/'lessons.sqlite3') as db:
        db.execute('CREATE TABLE preferences(key TEXT PRIMARY KEY,value TEXT NOT NULL)')
        db.execute("INSERT INTO preferences VALUES ('map_layout_v2','dual')")
    fixture=base/'project'
    fixture.mkdir()
    for i in range(6):(fixture/f'module{i}.py').write_text(f'value={i}\nprint(value)\n')
    diagnostic=base/'diagnostic'
    diagnostic.mkdir()
    shutil.copyfile(ROOT/'tests/fixtures/workflow_gui.py',diagnostic/'main.py')
    (diagnostic/'helper.py').write_text('print("helper")\n')
    (diagnostic/'scratch.py').write_text('pass\n\n\nif True:\n    setup()_logger()\n')
    shutil.copytree(ROOT/'tests/fixtures/js-impact',base/'javascript')
    shutil.copytree(ROOT/'tests/fixtures/ts-impact',base/'typescript')
    driver=DRIVER
    if SNAPSHOT:
        (base/'snapshot').touch()
        first=driver.index(' switch(window.stage||0)')
        last=driver.index('})()\n'+chr(34)*3,first)
        driver=driver[:first]+SNAPSHOT_FLOW+driver[last:]
        driver=driver.replace('            if value as? String=="repair" {',r'''            if value as? String=="edit-project" {
                let changed=base.appendingPathComponent("project/module5.py")
                try! "# shifted source\nvalue=55\nprint(value)\n".write(to:changed,atomically:true,encoding:.utf8)
                view.evaluateJavaScript("window.stage=3")
            }
            if value as? String=="start-fault" {
                let ledger=try! Data(contentsOf:base.appendingPathComponent("requests-files"))
                try! ledger.write(to:base.appendingPathComponent("before-refresh"))
                try! Data().write(to:base.appendingPathComponent("snapshot-fault"))
                view.evaluateJavaScript("window.stage=8")
            }
            if value as? String=="remove-fault" {
                let ledger=try! Data(contentsOf:base.appendingPathComponent("requests-files"))
                try! ledger.write(to:base.appendingPathComponent("before-resume"))
                try! FileManager.default.removeItem(at:base.appendingPathComponent("snapshot-fault"))
                view.evaluateJavaScript("window.stage=11")
            }
            if value as? String=="repair" {''')
    if ACTUAL:
        assert (ACTUAL/'exercise.py').is_file() and (ACTUAL/'review_excel_gui.py').is_file()
        original={p:hashlib.sha256(p.read_bytes()).digest() for p in
                  (ACTUAL/'exercise.py',ACTUAL/'review_excel_gui.py',ACTUAL/'macos/create_icns.py')}
        (base/'actual').touch()
        (base/'fault').touch()
        first=driver.index(' switch(window.stage||0)')
        last=driver.index('})()\n"""',first)
        driver=driver[:first]+RETRY_FLOW+driver[last:]
        driver=driver.replace('            if value as? String=="repair" {','''            if value as? String=="recovery" {
                let ledger=try! Data(contentsOf:base.appendingPathComponent("requests-files"))
                try! ledger.write(to:base.appendingPathComponent("before-recovery"))
                try! FileManager.default.removeItem(at:base.appendingPathComponent("fault"))
                view.evaluateJavaScript("window.stage=8")
            }
            if value as? String=="repair" {''').replace('timeIntervalSince(started)<34','timeIntervalSince(started)<40')
    swift=(ROOT/'desktop/main.swift').read_text()
    start,end=swift.index('            let chooser=NSOpenPanel()'),swift.index('            candidate=chosen')
    swift=swift[:start]+'''            picks+=1
            let chosen=ProcessInfo.processInfo.environment["LC_ACTUAL"].map { URL(fileURLWithPath:$0) }
                ?? base.appendingPathComponent(picks<3 ? "project" : picks==3 ? "diagnostic" : picks==4 ? "javascript" : "typescript")
'''+swift[end:]
    for before,after in [('window.makeKeyAndOrderFront(nil)','window.orderOut(nil)'),
                         ('NSApp.activate(ignoringOtherApps:true)',''),
                         ('app.setActivationPolicy(.regular)','app.setActivationPolicy(.accessory)'),
                         ('a.runModal() != .alertSecondButtonReturn','keepEditing(a) != .alertSecondButtonReturn'),
                         ('app.run()',driver)]:
        assert swift.count(before)==1
        swift=swift.replace(before,after)
    source=base/'main.swift'
    source.write_text(swift)
    binary=contents/'MacOS/CodeTrail'
    subprocess.run(['/usr/bin/swiftc',source,'-o',binary],check=True)
    subprocess.run(['/usr/bin/codesign','--force','--sign','-',app],check=True)
    env=dict(os.environ,LC_PICKER=str(base),HOME=str(base),CODEX_HOME=str(base))
    if ACTUAL:env['LC_ACTUAL']=str(ACTUAL)
    subprocess.run([binary],env=env,timeout=44 if ACTUAL else 37,check=True)
    assert (base/'pass').exists()
    if SNAPSHOT:
        def ledger(name):return [json.loads(s) for s in (base/name).read_text().splitlines()]
        initial,failed,final=map(ledger,('before-refresh','before-resume','requests-files'))
        assert len(initial)==5 and failed[:5]==initial and final[:len(failed)]==failed,(initial,failed,final)
        assert failed[5:]==[['modules','fixture-sol','high',['module5.py']]]+[
            ['chapters','fixture-sol','high',['module5.py']]]*3,failed
        assert final[len(failed):][0]==['chapters','fixture-sol','high',['module5.py']],final
        assert [x[0] for x in final[len(failed):]]==['chapters','order'],final
        print('OK: native re-scan and re-open retained old map/progress; changed location blocked, unchanged verified.')
        print('OK: preview cancellation sent 0; failed update kept old map; resume only re-ran edited course batch and global review.')
        sys.exit(0)
    if ACTUAL:
        def ledger(name):return [json.loads(s) for s in (base/name).read_text().splitlines()]
        sent,before=ledger('requests-files'),ledger('before-recovery')
        assert sent[:len(before)]==before
        recovery=sent[len(before):]
        initial_timeouts=[r for r in before if r==['chapters','fixture-sol','high',['exercise.py']]]
        assert len(initial_timeouts)>=3
        assert recovery and all(r==['chapters','fixture-sol','high',['exercise.py']] for r in recovery),recovery
        assert {p for _,_,_,paths in before for p in paths}=={
            'exercise.py','review_excel_gui.py','macos/create_icns.py'}
        assert all(hashlib.sha256(p.read_bytes()).digest()==sha for p,sha in original.items())
        print(f'OK: actual Video Review checkout, {len(before)} mock requests including {len(initial_timeouts)} real local timeout events; '
              f'confirmed recovery sent {len(recovery)} requests, only exercise.py course. Existing GUI route remained, sources unchanged.')
        sys.exit(0)
    edited=(base/'typescript'/'b-view.tsx').read_text()
    assert edited.startswith('/* external inline source */') and 'native inline edit' in edited and 'conflicting draft' not in edited
    with sqlite3.connect(base/'db'/'lessons.sqlite3') as db:
        assert db.execute("SELECT value FROM preferences WHERE key='map_layout_v2'").fetchone()==('dual',)
        assert db.execute("SELECT value FROM preferences WHERE key='map_files_v1'").fetchone()==('hide',)
        assert db.execute("SELECT count(*) FROM lessons WHERE title='修改 b-view.tsx' AND source='手动修改'").fetchone()==(1,)
    requests=[json.loads(s) for s in (base/'requests').read_text().splitlines()]
    for start,selected in [(0,['fixture-sol','high']),(5,['gpt-6-luna','max'])]:
        block=requests[start:start+5]
        assert sorted(k for k,*_ in block)==['chapters','chapters','modules','modules','order'],requests
        assert all(p==selected for _,*p in block),requests
    assert requests[10:]==[['architecture','gpt-6-luna','max'],['architecture','fixture-sol','high'],
                          ['architecture','fixture-sol','high']],requests
    print('OK: native default map/source/Codex order, legacy dual setting ignored, automatic narrow fallback, live Codex draft and source follow.')
    print('OK: native model dialog, selected CLI pair for 5+5 requests, cached reopen and cancel sent 0.')
    print('OK: native workflow blocks, exact AST diagnostic location and single-file retries sent 0 model requests.')
    print('OK: native map and route impact with source hidden, unsupported-node guard, branch evidence and clickable caller; no model request.')
    print('OK: native JavaScript impact from both views, exact cross-file caller, no mock or real model request for impact.')
    print('OK: native TypeScript/TSX cross-file impact, colored nodes and directional links, exact source jump, dashed JSX references, dynamic call separation and clear.')
    print('OK: native inline editor, real AppKit close guard, file switch restored draft, save preview canceled, explicit atomic save recorded, external change rejected and preserved; no model request.')
    print('OK: native map-first launch, integrated source tabs and comparison, no independent workbench, kept source and Codex drafts, exact selection context.')
    print('OK: native line 1250 preserves syntax markup, selection, code alignment and scroll on both toggles; initial wide directory and persistent manual hide.')
    print('OK: native four pane-local controls and rails; graph, files, Codex and edited source independently recover their live content.')
    print('OK: native three source groups keep independent tabs; folding one preserves others and group close merges instead of discarding.')
    print('OK: native source-group move/copy hover hints render and clear upon drag end.')
