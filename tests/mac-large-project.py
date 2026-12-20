"""Offline B110 scale fixture on installed/native resources: real App Server bridge, fake model transport."""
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
import time

ROOT=Path(__file__).resolve().parents[1]
APP=Path(sys.argv[1]).resolve()
NAMES=['z-product/ui/src/checkout.js','z-product/ui/vue.config.js',
       'z-product/ui/src/views/Stock.vue','z-product/backend/src/CheckoutFlags.java']
BASE_LINES=['export const UNIT = 10; // UNIT_WIRE\n','module.exports = { proxy: "/stock-old" };\n',
            '<template><div>Stock old</div></template>\n','public class CheckoutFlags { boolean LINKED_STOCK_RULE = false; }\n']
NEW_LINES=[s.replace(x,y) for s,x,y in zip(BASE_LINES,['10','stock-old','Stock old','false'],['7','stock-new','Stock ready','true'])]
SIZES=[20_000,10_000,16_000,32_000]
PROMPT=('延续已确认的演示项目修复，从 z-product/ui/src/checkout.js 找到库存、代理和库存页面的相关实现，'
        '继续原范围，项目需要按需搜索、列目录和读源码，不测试、不自行写磁盘。')
MOCK=r"""
base=Path(os.environ['LC_LARGE_TEST']).resolve()
HOME=base/'state'
account=lambda _:dict(ready=True,disconnected=False)
coach.models=lambda:[]
codex_account.read_status=lambda:dict(email=None,plan=None,limits={})
coach.environment=lambda:(str(base/'fake-codex'),dict(os.environ))
# Existing account is mocked by the local App Server; no browser or model.
real_run=run
def fixture_run(q):
    if q.get('action')=='scan':
        ws=project_id(Path(q['root']).resolve())
        with connect() as db:
            if not db.execute("select 1 from codex_threads where workspace=? and mode='propose'",(ws,)).fetchone():
                prompt=(base/'approved-prompt').read_text()
                token='e'*32
                rows=[dict(status='proposal',question=prompt,workflow=dict(id=token,kind='proposal',optimized_prompt=prompt),workflowClosed=True),
                      dict(status='done',question='继续未完成项',approvedWorkflow=token,approvedPrompt=prompt,files=[],edits=[],
                           pendingFiles=['z-product/ui/src/checkout.js'],blockedItems=['未读取 z-product/ui/src/checkout.js 完整源码。'],
                           sourceCoverage=dict(completeFiles=0,truncated=True),reply=dict(answer='合成旧对话：缺少源码。'))]
                db.execute("insert into codex_threads values (?,?,?)",(ws,'propose',json.dumps(dict(draft='',turns=rows),ensure_ascii=False)))
    return real_run(q)
run=fixture_run
def forbidden(*a,**kw):
    (base/'unexpected-optimizer').touch()
    raise AssertionError('Local recovery is not an optimizer call.')
coach.invoke=forbidden
real_read=codex_account._read
def simulated_timeout(proc,request_id,state,deadline,notification=None,observe=None):
    # Accelerate only the first real App Server listen. All request/receipt
    # validation and the original displayed deadline remain unchanged.
    if request_id is None and observe and (base/'runs').exists() and len((base/'runs').read_text().splitlines())==1:
        deadline=min(deadline,time.monotonic()+5)
    return real_read(proc,request_id,state,deadline,notification=notification,observe=observe)
codex_account._read=simulated_timeout
"""
FAKE=r'''
import hashlib,json,sys,time
from pathlib import Path
base=Path(FIXTURE_BASE)
inputs=json.loads((base/'expected.json').read_text())
names=inputs['names']
def send(v):print(json.dumps(v,ensure_ascii=True),flush=True)
def note(method,**p):send(dict(method=method,params=p))
assert sys.argv[1:4]==['app-server','--listen','stdio://']
for line in sys.stdin:
    q=json.loads(line);method=q['method']
    if method=='initialized':continue
    rid=q['id']
    def answer(**out):send(dict(id=rid,result=out))
    if method=='initialize':answer()
    elif method=='account/read':answer(account=dict(type='chatgpt',email='synthetic@example.invalid'))
    elif method=='thread/start':
        cfg=q['params']
        assert cfg['isolatedDynamicTools'] is True and cfg['runtimeWorkspaceRoots']==[] and cfg['environments']==[] and cfg['sandbox']=='read-only'
        assert {t['name'] for t in cfg['dynamicTools']}=={'project_read_file','project_read_files','project_search_sources','project_list_files'}
        answer(thread=dict(id='thread',ephemeral=True,environments=[]),approvalPolicy='never',modelProvider='openai',
               sandbox=dict(type='readOnly',networkAccess=False),runtimeWorkspaceRoots=[],instructionSources=[])
    elif method=='turn/start':
        cfg=q['params']; assert cfg['sandboxPolicy']=={'type':'readOnly','networkAccess':False} and cfg['approvalPolicy']=='never'
        payload=json.loads(cfg['input'][0]['text'].splitlines()[-1])
        assert payload['files']==[] and payload['priority_unread_hints']==[names[0]]
        expected_prompt=hashlib.sha256(payload['approved_prompt'].encode()).hexdigest()
        with (base/'runs').open('a') as f:f.write(expected_prompt+'\n')
        runs=(base/'runs').read_text().splitlines();assert len(set(runs))==1 and len(runs)<=2
        answer(turn={'id':'turn'});note('turn/started',threadId='thread',turn={'id':'turn'})
        def tool(key,name,args):
            send(dict(id=key,method='item/tool/call',params=dict(threadId='thread',turnId='turn',callId=key,namespace=None,tool=name,arguments=args)))
            out=json.loads(sys.stdin.readline())
            assert out['id']==key and out['result']['success'] is True,out
            return json.loads(out['result']['contentItems'][0]['text'])
        started=time.monotonic()
        listed=tool('list','project_list_files',dict(prefix='z-product/backend'))
        assert names[-1] in listed['files'] and listed['nextCursor'] is None,listed
        for i in range(3):
            wide=tool('wide'+str(i),'project_search_sources',dict(query='UNMATCHED_BROAD_TOKEN'))
            assert wide['truncated'],wide
        narrow=tool('scope','project_search_sources',dict(query='LINKED_STOCK_RULE',prefix='z-product/backend'))
        assert [x['path'] for x in narrow['matches']]==[names[-1]],narrow
        fetched=tool('batch','project_read_files',dict(paths=names))
        assert [r['path'] for r in fetched['files']]==names and not fetched['blocked'],fetched
        actual=[hashlib.sha256(row['text'].encode()).hexdigest() for row in fetched['files']]
        assert actual==inputs['original_sha']
        metrics=dict(run=len(runs),elapsed_ms=round((time.monotonic()-started)*1000),
                     discovery_calls=5,scoped_hits=1,read_files=len(actual),
                     tool_calls=6,source_bytes=sum(len(row['text'].encode()) for row in fetched['files']))
        with (base/'metrics').open('a') as out:out.write(json.dumps(metrics)+'\n')
        if len(runs)==1:
            time.sleep(12)
            break
        edited=[]
        for row,src,dst in zip(fetched['files'],inputs['base_lines'],inputs['next_lines']):
            assert row['text'].startswith(src)
            edited.append(dict(name=row['path'],revised=dst+row['text'][len(src):],notes=[]))
        result=dict(answer='合成项目四处修改建议；没有运行测试。',pending_files=[],blocked_items=[],edits=edited)
        note('item/completed',threadId='thread',turnId='turn',item=dict(type='agentMessage',phase='final_answer',text=json.dumps(result)))
        note('turn/completed',threadId='thread',turn=dict(id='turn',status='completed'))
    else:raise RuntimeError(method)
'''
DRIVER=r'''
let base=URL(fileURLWithPath:ProcessInfo.processInfo.environment["LC_LARGE_TEST"]!)
let script="""
 const get=id=>document.getElementById(id),one=s=>document.querySelector(s),all=s=>[...document.querySelectorAll(s)]
 const check=(v,m)=>{if(!v)throw Error(m)}, stage=window.stage||0
 const hours=window.reopen===true
 if(typeof busy==='undefined'||busy)return
 if(stage===0){
   if(!document.body.classList.contains('startup-ready'))return
   window.stage=1;get('open').click();return
 }
 if(!get('graph')||!project?.workspace)return
 if(get('modal').open)get('cancel').click()
 const thread=codexThread('propose'), count=()=>thread.turns.length
 if(stage===1){
   get('modify').click()
   window.stage=2;return
 }
 if(hours){
   if(stage===2){
     const restore=one('[data-codex-preview-selected]')
     if(!restore||restore.disabled)return
     check(restore.textContent.includes('恢复所选差异'),'Group did not reopen')
     restore.click();window.stage=3;return
   }
   if(stage===3){
     const other=one('[data-codex-restore-available]')
     if(!other)return
     const panel=one('[aria-label="所选文件修改预览"]')
     check(panel.textContent.includes('CheckoutFlags.java')&&one('[data-codex-save-selected]').disabled,'Stale Java did not block initial save')
     other.click();window.stage=4;return
   }
   if(stage===4){
     const save=one('[data-codex-save-selected]')
     if(!save||save.disabled)return
     window.stage=5;return 'before-restored-save'
   }
   if(stage===5){
     one('[data-codex-save-selected]').click();window.stage=6;return
   }
   if(stage===6){
     check(get('chatTurns').textContent.includes('已保存：')&&!get('chatTurns').textContent.includes('已保存：z-product/backend'),'Stale module was not separated')
     await bridge;return 'reopen-pass'
   }
   return
 }
 const fill=s=>{get('prompt').value=s;get('prompt').dispatchEvent(new Event('input'))}
 if(stage===2){
   const next=one('[data-codex-continue]')
   if(!next||next.disabled)return
   next.click();window.stage=3
 }else if(stage===3&&!activeCodexRun){
   const confirm=one('[data-workflow-approve]')
   if(!confirm||confirm.disabled)return
   check(get('chatTurns').textContent.includes('按需查阅'),'No inherited local card')
   window.stage=4;return 'before-confirm'
 }else if(stage===4){
   one('[data-workflow-approve]').click();window.stage=5
 }else if(stage===5&&!activeCodexRun){
   let tx=thread.turns.at(-1)
   check(tx.projectTimeout?.files===4&&tx.projectTimeout?.calls===6&&tx.activity.includes('project_sources_delivered'),'No true delivered-source timeout: '+JSON.stringify(tx.projectTimeout))
   // First exercise the current live timeout. No extra child request or turn.
   const n=count();fill('继续');send()
   check(n===count()&&!activeCodexRun&&get('prompt').value==='','Typed Continue resent timed-out action')
   // Then replay the old persisted error shape from a previous release.
   delete tx.projectTimeout
   tx.message='已到 Learn Code 的 3 分钟等待上限：Codex 已开始，但还没有返回完整结果。可以重试。'
   thread.turns.push({question:'继续',status:'error',attempt:'a'.repeat(32),retry:{type:'continue',selection:{}},
    message:'当前对话没有可以安全接续的计划。请说明要继续的那一步。'})
   renderCodexThread()
   const buttons=all('[data-codex-retry]')
   check(buttons.length===1&&buttons[0].textContent.includes('6 分钟'),'Old timeout retry lost behind generic error')
   fill('继续');send()
   check(count()===n+1&&!activeCodexRun&&all('[data-codex-retry]').length===1,'Historical Continue produced another dispatch')
   window.stage=6;return 'before-extended'
 }else if(stage===6){
   one('[data-codex-retry]').click()
   const confirm=one('[data-codex-retry-confirm]'),cancel=one('[data-codex-retry-cancel]')
   check(confirm?.textContent==='确认重试'&&cancel?.textContent==='取消'&&!activeCodexRun,'First retry click dispatched or did not show explicit actions')
   for(const width of [245,390]){
     get('desk').style.setProperty('--codex-width',width+'px')
     const pane=get('assistant').getBoundingClientRect()
     check(pane.width>=240&&pane.width<=390,'Unexpected actual Codex pane width '+pane.width)
     for(const b of [confirm,cancel]){
       const at=b.getBoundingClientRect()
       check(at.width>36&&at.left>=pane.left&&at.right<=pane.right,'Confirmation clipped in narrow pane '+pane.width)
     }
   }
   get('desk').style.setProperty('--codex-width','245px')
   cancel.click()
   check(!activeCodexRun&&!one('[data-codex-retry-confirm]'),'Cancel dispatched or left active confirmation')
   one('[data-codex-retry]').click()
   window.stage=9;return 'before-explicit-retry'
 }else if(stage===9){
   one('[data-codex-retry-confirm]').click();window.stage=7
 }else if(stage===7&&!activeCodexRun){
   const changed=all('[data-project-edit]')
   check(changed.length===4&&get('chatTurns').textContent.includes('4 个完整文件'),'Scaled proposal incomplete: '+get('chatTurns').textContent)
   for(const box of all('[data-codex-pick-edit]'))box.click()
   one('[data-codex-preview-selected]').click();window.stage=8
 }else if(stage===8){
   const control=one('[data-codex-save-selected]')
   if(!control||control.disabled)return
   const panel=one('[aria-label="所选文件修改预览"]')
   check(panel.textContent.includes('未运行测试')&&panel.textContent.includes('没有运行这些改动的组合测试。'),'Falsely represented test status')
   await bridge;return 'review-saved-locally'
 }
"""
var checking=false
let started=Date()
Timer.scheduledTimer(withTimeInterval:0.09,repeats:true){ timer in
    guard let view=mainWindow.view,!checking else{return}
    precondition(Date().timeIntervalSince(started)<80)
    checking=true
    let reopen=ProcessInfo.processInfo.environment["LC_LARGE_REOPEN"] != nil
    view.callAsyncJavaScript((reopen ? "window.reopen=true;\n" : "")+script,arguments:[:],in:nil,in:.page){result in
        checking=false
        switch result{
        case .failure(let error):fatalError(String(describing:error))
        case .success(let value):
            if let status=value as? String{
                let runFile=base.appendingPathComponent("runs")
                if status=="before-confirm"{precondition(!FileManager.default.fileExists(atPath:runFile.path))}
                if status=="before-extended" || status=="before-explicit-retry"{precondition((try! String(contentsOf:runFile,encoding:.utf8)).split(separator:"\n").count==1)}
                try! Data().write(to:base.appendingPathComponent(status))
                if status=="review-saved-locally" || status=="reopen-pass"{timer.invalidate();app.terminate(nil)}
            }
        }
    }
}
app.run()
'''
def digest(data):
    return hashlib.sha256(data).hexdigest()

with tempfile.TemporaryDirectory() as td:
    start=time.perf_counter()
    base=Path(td).resolve()
    project=base/'project';project.mkdir()
    state=base/'state';state.mkdir(mode=0o700)
    (state/'explain-stream-codex').mkdir(mode=0o700)
    before={}
    for name,line,length in zip(NAMES,BASE_LINES,SIZES):
        filler='<!-- benign synthetic UI line -->\n' if name.endswith('.vue') else '// BENIGN SYNTHETIC SOURCE FILLER\n'
        text=line+filler*((length-len(line))//len(filler))
        path=project/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_text(text)
        before[name]=text
    for module in range(9):
        path=project/f'a{module:02d}-unrelated'/'src';path.mkdir(parents=True)
        for i in range(240):
            (path/f'Unused{i:03d}.java').write_text('class Unrelated {}\n//'+('irrelevant filler '*270)+'\n')
    inventory_bytes=sum(path.stat().st_size for path in project.rglob('*') if path.is_file())
    (base/'approved-prompt').write_text(PROMPT)
    (base/'expected.json').write_text(json.dumps(dict(names=NAMES,base_lines=BASE_LINES,next_lines=NEW_LINES,
              original_sha=[digest(before[n].encode()) for n in NAMES])))
    fake=base/'fake-codex';fake.write_text('#!/usr/bin/python3\n'+FAKE.replace('FIXTURE_BASE',repr(str(base))))
    fake.chmod(0o700)
    target=base/'NativeScaleFixture.app';shutil.copytree(APP,target)
    contents=target/'Contents'
    meta=plistlib.loads((contents/'Info.plist').read_bytes())
    print('artifact:', meta['CFBundleShortVersionString'],meta['CFBundleVersion'],'sources:',2160+len(NAMES),'inventory_bytes:',inventory_bytes,flush=True)
    meta['CFBundleIdentifier']='io.github.pbr2002.CodeTrail.NativeScaleFixture'
    (contents/'Info.plist').write_bytes(plistlib.dumps(meta))
    backend=contents/'Resources'/'desk.py'
    text=backend.read_text();at=text.index("if __name__=='__main__':")
    backend.write_text(text[:at]+MOCK+text[at:])
    swift=(ROOT/'desktop/main.swift').read_text()
    first=swift.index('            let chooser=NSOpenPanel()')
    last=swift.index('            candidate=chosen',first)
    swift=swift[:first]+'            let chosen=base.appendingPathComponent("project")\n'+swift[last:]
    for before_expr,after in [('window.makeKeyAndOrderFront(nil)','window.orderOut(nil)'),
                       ('NSApp.activate(ignoringOtherApps:true)',''),
                       ('app.setActivationPolicy(.regular)','app.setActivationPolicy(.accessory)'),('app.run()',DRIVER)]:
        assert swift.count(before_expr)==1,before_expr
        swift=swift.replace(before_expr,after)
    src=base/'main.swift';src.write_text(swift)
    binary=contents/'MacOS'/'CodeTrail'
    subprocess.run(['/usr/bin/swiftc',src,'-o',binary],check=True)
    subprocess.run(['/usr/bin/codesign','--force','--sign','-',target],check=True)
    env=dict(os.environ,LC_LARGE_TEST=str(base),HOME=str(base))
    subprocess.run([binary],env=env,timeout=88,check=True)
    assert (base/'review-saved-locally').exists() and not (base/'unexpected-optimizer').exists()
    assert all((project/n).read_text()==v for n,v in before.items())
    external=before[NAMES[-1]]+'// external modification after clean close\n'
    (project/NAMES[-1]).write_text(external)
    subprocess.run([binary],env={**env,'LC_LARGE_REOPEN':'1'},timeout=88,check=True)
    assert (base/'reopen-pass').exists() and (base/'before-restored-save').exists()
    assert len((base/'runs').read_text().splitlines())==2
    for name,src,dst in zip(NAMES[:-1],BASE_LINES[:-1],NEW_LINES[:-1]):
        assert (project/name).read_text()==dst+before[name][len(src):],name
    assert (project/NAMES[-1]).read_text()==external
    with sqlite3.connect(base/'state'/'lessons.sqlite3') as db:
        receipts=list(db.execute("select kind,count(*) from codex_edit_receipts group by kind order by kind"))
        assert receipts==[('preview',4),('saved',3)],receipts
        assert db.execute("select count(*) from lessons").fetchone()[0]==0
    metrics=[json.loads(line) for line in (base/'metrics').read_text().splitlines()]
    assert len(metrics)==2
    print('broker metrics:',metrics, 'receipts:',receipts,'total_offline_seconds:',round(time.perf_counter()-start,2))
    print('OK: synthetic multi-module recovery, search reserve, exact manual timeout retry, grouped restart, stale Java preserved; no application project tests.')
