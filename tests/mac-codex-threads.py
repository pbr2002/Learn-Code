"""Offline WKWebView test of a delayed edit, switching projects, and guarded inline review."""
import os
from pathlib import Path
import plistlib
import shutil
import hashlib
import json
import sqlite3
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
APP = Path(sys.argv[1]).resolve()
MOCK = r'''
base=Path(os.environ['LC_CHAT_TEST'])
HOME=base/'state'
account=lambda _:dict(ready=True,disconnected=False)
coach.models=lambda:[]
codex_account.read_status=lambda:dict(email=None,plan=None,limits={})
# Compatibility fixture exercises the low-level fixed-source dispatcher;
# the separately tested native default path uses the isolated fake App Server.
probe_settings=lambda db,q:dict(enabled=True)
real_run_action=run
def compatibility_action(q):
    if q.get('action') in ('project_propose_auto','continue_project'):
        q={**q,'chat_workflow_required':False}
    result=real_run_action(q)
    if q.get('action')=='project_propose_auto' and result.get('answer')=='Native answer: approved only':
        root=Path(q['root']).resolve()
        st=root.stat()
        with connect() as db:
            db.execute('INSERT OR REPLACE INTO codex_persistent_threads VALUES (?,?,?,0,?,?)',
                       (q['workspace'],'offline-owner','fixture',f'{st.st_dev}:{st.st_ino}','[]'))
        result.update(sourceCoverage=dict(completeFiles=14,persistentCodex=True,projectProbe=True),
                      blockedItems=['request.js 的运行测试需要单独验证。'])
    return result
project_persistent.verify_optimization_binding=lambda *_:None
run=compatibility_action

def invoke(prompt,payload,schema,*args,**kwargs):
    progress=kwargs.get('progress', lambda _:None)
    progress('connecting');time.sleep(.10)
    progress('waiting');time.sleep(.10)
    progress('running')
    prefix=coach.WORKFLOW_PREFIX
    wire=payload['user_workflow']
    assert wire.startswith(prefix) and wire.count(prefix)==1
    original=wire[len(prefix):]
    if 'optimized_prompt' in schema['properties']:
        assert 'files' not in payload and 'snippet' not in payload and 'conversation_context' not in payload
        if original=='delay me':
            assert payload['mode']=='改代码'
            (base/'started').touch()
            for _ in range(160):
                if (base/'release').exists():break
                time.sleep(.04)
            return dict(kind='clarify',message='Which file?',optimized_prompt='')
        if original=='refine native':
            assert payload['prior_requirements']==['delay me'] and payload['last_draft_or_question']=='Which file?'
            return dict(kind='proposal',message='满意吗？',optimized_prompt='Candidate prompt v1.')
        if original=='不满意，只改 app.py':
            assert payload['prior_requirements']==['delay me','refine native'] and payload['last_draft_or_question']=='Candidate prompt v1.'
            return dict(kind='proposal',message='满意吗？',optimized_prompt='只修改 app.py，Native optimized edit v2.')
        if original=='retain optimized draft':
            return dict(kind='proposal',message='满意吗？',optimized_prompt='Retained pending proposal.')
        assert payload['mode']=='讲解' and original=='explain delay'
        assert not payload.get('prior_questions')
        return dict(kind='proposal',message='满意吗？',optimized_prompt='请解释 app.py 的函数。')
    assert '已通过此应用内的明确确认' in prompt
    assert payload['question']==payload['approved_prompt']
    if payload['approved_prompt']=='请解释 app.py 的函数。':
        assert 'edits' not in schema['properties']
        assert original=='满意，执行'
        assert payload['user_requirements']==['explain delay']
        (base/'ask-started').touch()
        for _ in range(160):
            if (base/'ask-release').exists():break
            time.sleep(.04)
        progress('validating');time.sleep(.22)
        return dict(answer='Native explanation',steps=[],example='',check='',follow_up='')
    assert 'edits' in schema['properties']
    assert original=='满意' and payload['user_requirements']==['delay me','refine native','不满意，只改 app.py']
    assert payload['approved_prompt']=='只修改 app.py，Native optimized edit v2.'
    (base/'edit-executed').touch()
    progress('validating');time.sleep(.22)
    return dict(answer='Native answer: approved only',edits=[dict(name=f['name'],revised=f['text']+'# reviewed\n',notes=[]) for f in payload['files']])
coach.invoke=invoke
'''
DRIVER = r'''
let base=URL(fileURLWithPath:ProcessInfo.processInfo.environment["LC_CHAT_TEST"]!)
var picks=0
let scenario = """
 const get=id=>document.getElementById(id)
 const fill=text=>{get('prompt').value=text;get('prompt').dispatchEvent(new Event('input'))}
 const enter=(options={})=>get('prompt').dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true,cancelable:true,...options}))
 const clean=()=>{if(document.querySelector('dialog[open]'))throw Error('Unexpected popup')}
 const immediate=text=>{
   const request=document.querySelector('#chatTurns article:last-child .user')
   const pend=document.querySelector('#chatTurns article:last-child .codexPending')
   if(get('prompt').value!==''||request?.textContent!==text||!pend)throw Error('Send did not synchronously show progress')
   const chat=get('chat').getBoundingClientRect(), pd=pend.getBoundingClientRect()
   if(pd.top<chat.top||pd.bottom>chat.bottom+1)throw Error('Pending reply is outside the visible conversation')
 }
 const stage=window.testStage||0
 if(window.restartCheck){
   if(typeof busy==="undefined"||busy)return
   if(stage===0){
     if(!document.body.classList.contains('startup-ready'))return
     window.testStage=1;get('open').click()
   }else if(stage===1&&project?.name==='alpha'&&get('graph')){
     if(get('modal').open)get('cancel').click()
     if(mode!=='propose'||get('assistant').hidden)throw Error('Original editing conversation not visibly restored')
     if(get('prompt').value!=='edit draft saved'||!get('chatTurns').textContent.includes('Native answer: approved only'))throw Error('Edit draft or history not restored')
     if(!get('chatTurns').textContent.includes('上次请求未完成')||document.querySelector('.codexPending'))throw Error('Interrupted work was not marked')
     if(!get('chatTurns').textContent.includes('Retained pending proposal.')||!document.querySelector('[data-workflow-approve]'))throw Error('Pending approval was not restored')
     get('explain').click()
     if(get('prompt').value!=='explain draft saved'||!get('chatTurns').textContent.includes('Native explanation')||
        get('chatTurns').textContent.includes('delay me'))throw Error('Explain history or draft not independently restored')
     get('open').click();window.testStage=2
   }else if(stage===2&&project?.name==='beta'&&get('graph')){
     if(get('modal').open)get('cancel').click()
     if(get('prompt').value||get('chatTurns').textContent.includes('Native'))throw Error('History leaked into another project')
     return 'restart-pass'
   }
   return
 }
 if(typeof busy==="undefined"||busy)return
 if(stage===0){
   if(!document.body.classList.contains('startup-ready'))return
   window.testStage=1;get('open').click()
 }else if(stage===1){
   if(!get('graph'))return
   if(get('modal').open)get('cancel').click()
   get('modify').click()
   const prompt=get('prompt'),changeHint=prompt.placeholder
   if(!changeHint.includes('直接给出具体改法和原因，先不修改文件')||prompt.value)throw Error('Missing contextual edit hint')
   prompt.dispatchEvent(new KeyboardEvent('keydown',{key:'Tab',bubbles:true,cancelable:true}))
   if(prompt.value!==changeHint||activeCodexRun)throw Error('Tab must only fill the edit draft')
   fill('delay me')
   get('prompt').dispatchEvent(new CompositionEvent('compositionstart'))
   enter()
   if(activeCodexRun||get('prompt').value!=='delay me')throw Error('IME composition entered a request')
   get('prompt').dispatchEvent(new CompositionEvent('compositionend'))
   enter()
   if(activeCodexRun||get('prompt').value!=='delay me')throw Error('WebKit composition end Return entered a request')
   await new Promise(r=>setTimeout(r,100))
   if(!enter({shiftKey:true})||activeCodexRun)throw Error('Shift+Enter incorrectly sent or was prevented')
   if(enter())throw Error('Return did not dispatch send')
   immediate('delay me')
   enter({repeat:true});send();if(document.querySelectorAll('#chatTurns article').length!==1)throw Error('Duplicate edit send')
   window.testStage=2
 }else if(stage===2){
   if(!activeCodexRun||!document.querySelector('.codexPending'))return
   if(document.querySelector('.codexStage')?.textContent!=='Codex 已开始，等待下一条活动…')return
   clean()
   get('explain').click()
   if(get('chatTurns').textContent.includes('delay me'))throw Error('Mode leaked')
   get('open').click();window.testStage=3
 }else if(stage===3){
   if(project?.name!=='beta'||!get('graph'))return
   if(get('modal').open)get('cancel').click()
   get('modify').click()
   if(get('chatTurns').textContent.includes('delay me'))throw Error('Project leaked')
   window.testStage=4;return 'release'
 }else if(stage===4&&!activeCodexRun){
   if(get('chatTurns').textContent.includes('delay me'))throw Error('Late result leaked')
   get('open').click();window.testStage=5
 }else if(stage===5){
   if(project?.name!=='alpha'||!get('graph'))return
   if(get('modal').open)get('cancel').click()
   get('modify').click()
   if(!get('chatTurns').textContent.includes('Which file?'))throw Error('Missing original clarification')
   if(document.querySelector('[data-project-edit],[data-workflow-approve]'))throw Error('Clarification yielded an execution or approval')
   clean()
   fill('refine native');enter();window.testStage=12
 }else if(stage===12&&!activeCodexRun){
   clean()
   if(!get('chatTurns').textContent.includes('Candidate prompt v1.')||!document.querySelector('[data-workflow-approve]')||document.querySelector('[data-project-edit]'))throw Error('Initial proposal incorrectly executed')
   fill('不满意，只改 app.py');enter();window.testStage=13
 }else if(stage===13&&!activeCodexRun){
   clean()
   if(!get('chatTurns').textContent.includes('Native optimized edit v2.')||document.querySelectorAll('[data-workflow-approve]').length!==1||document.querySelector('[data-project-edit]'))throw Error('New proposal not shown or old one remained active')
   const approve=document.querySelector('[data-workflow-approve]')
   if(document.querySelector('[data-project-retention]')||!approve||approve.disabled||
      !document.querySelector('.codexPromptPlan .codexRetention')?.textContent.includes('在这台 Mac 保存'))throw Error('Persistence disclosure or action missing')
   fill('满意');enter()
   if(activeCodexRun)throw Error('Typed approval silently ran the project')
   approve.click();immediate('满意');window.testStage=14
 }else if(stage===14&&!activeCodexRun){
   if(!get('chatTurns').textContent.includes('Native answer: approved only')||document.querySelector('[data-workflow-approve]'))throw Error('Approval looped back into optimization')
   if(get('chatTurns').textContent.includes('提示词优化专家'))throw Error('Hidden prefix leaked into conversation')
   clean()
   document.querySelector('[data-project-edit]').click();window.testStage=6
 }else if(stage===6){
   clean()
   if(!document.querySelector('.codexInlineDiff')?.textContent.includes('# reviewed'))throw Error('Missing inline diff')
   document.querySelector('[data-codex-apply]').click();window.testStage=7
 }else if(stage===7){
   clean()
   if(!get('chatTurns').textContent.includes('已保存'))throw Error('Missing applied result')
   fill('那咋办');enter();window.testStage=18
 }else if(stage===18&&!activeCodexRun){
   const last=document.querySelector('#chatTurns article:last-child')?.textContent||''
   if(!last.includes('本机建议')||!last.includes('14 个文件')||!last.includes('request.js')||
      !last.includes('没有调用 Codex')||last.includes('需要确认的细节'))throw Error('Local short advice did not use the saved result: '+last)
   get('explain').click();fill('explain delay');enter();immediate('explain delay')
   if(get('chatTurns').textContent.includes('delay me')&&get('chatTurns').querySelector('.user').textContent==='delay me')throw Error('Mixed histories')
   window.testStage=8
 }else if(stage===8&&!activeCodexRun){
   clean()
   const approve=document.querySelector('[data-workflow-approve]')
   if(!approve||document.querySelector('[data-codex-confirm]')||!get('chatTurns').textContent.includes('请解释 app.py 的函数。'))throw Error('Explain did not ask for prompt approval before disclosure')
   approve.click();window.testStage=15
 }else if(stage===15){
   clean()
   const button=document.querySelector('[data-codex-confirm]')
   if(!button)return
   window.answerElement=document.querySelector('#chatTurns article:last-child .codexReply')
   button.click();immediate('满意，执行');window.testStage=11
 }else if(stage===11){
   if(document.querySelector('.codexStage')?.textContent!=='Codex 已开始，等待下一条活动…')return
   if(window.answerElement!==document.querySelector('#chatTurns article:last-child .codexReply'))throw Error('Stage changed the answer element')
   window.testStage=9;return 'ask-release'
 }else if(stage===9&&activeCodexRun){
   if(document.querySelector('.codexStage')?.textContent==='已取得回复，正在校验内容…')window.sawValidation=true
 }else if(stage===9&&!activeCodexRun){
   if(!window.sawValidation)throw Error('Missing actual validation stage')
   clean()
   if(!window.answerElement.isConnected||!window.answerElement.textContent.includes('Native explanation'))throw Error('Pending answer was not updated in place')
   if(document.querySelectorAll('#chatTurns article').length!==2)throw Error('Duplicate answer')
   fill('explain draft saved');get('modify').click();fill('retain optimized draft');enter();window.testStage=16
 }else if(stage===16&&!activeCodexRun){
   if(!get('chatTurns').textContent.includes('Retained pending proposal.')||!document.querySelector('[data-workflow-approve]'))throw Error('Missing pending prompt to restore')
   fill('edit draft saved');flushCodexDraft()
   window.testStage=10;await bridge;return 'pass'
 }
"""
var checking=false
let started=Date()
Timer.scheduledTimer(withTimeInterval:0.1,repeats:true){ timer in
    guard let view=mainWindow.view,!checking else {return}
    precondition(Date().timeIntervalSince(started)<30)
    checking=true
    let restart=ProcessInfo.processInfo.environment["LC_CHAT_REOPEN"] != nil
    view.callAsyncJavaScript((restart ? "window.restartCheck=true;\n" : "")+scenario,arguments:[:],in:nil,in:.page){result in
        checking=false
        switch result {
        case .failure(let error):fatalError(String(describing:error))
        case .success(let value):
            if value as? String=="release" {
                try! Data().write(to:base.appendingPathComponent("release"))
            }
            if value as? String=="ask-release" {
                try! Data().write(to:base.appendingPathComponent("ask-release"))
            }
            if let status=value as? String,["pass","restart-pass"].contains(status) {
                try! Data().write(to:base.appendingPathComponent(status))
                timer.invalidate()
                app.terminate(nil)
            }
        }
    }
}
app.run()
'''
with tempfile.TemporaryDirectory() as td:
    base=Path(td)
    target=base/'Test.app'
    shutil.copytree(APP,target)
    for name in ['alpha','beta']:
        root=base/name;root.mkdir()
        (root/'app.py').write_text("def greet():\n    return 'hi'\n")
    contents=target/'Contents'
    info=plistlib.loads((contents/'Info.plist').read_bytes())
    info['CFBundleIdentifier']='io.github.pbr2002.CodeTrail.OfflineChatFixture'
    (contents/'Info.plist').write_bytes(plistlib.dumps(info))
    backend=contents/'Resources'/'desk.py'
    code=backend.read_text()
    pos=code.index("if __name__=='__main__':")
    backend.write_text(code[:pos]+MOCK+code[pos:])
    swift=(ROOT/'desktop/main.swift').read_text()
    start=swift.index('            let chooser=NSOpenPanel()')
    end=swift.index('            candidate=chosen',start)
    swift=swift[:start]+'''            picks+=1
            let chosen=base.appendingPathComponent(picks==2 ? "beta" : "alpha")
'''+swift[end:]
    for old,new in [('window.makeKeyAndOrderFront(nil)','window.orderOut(nil)'),
                    ('NSApp.activate(ignoringOtherApps:true)',''),
                    ('app.setActivationPolicy(.regular)','app.setActivationPolicy(.accessory)'),
                    ('app.run()',DRIVER)]:
        assert swift.count(old)==1
        swift=swift.replace(old,new)
    source=base/'main.swift';source.write_text(swift)
    binary=contents/'MacOS'/'CodeTrail'
    subprocess.run(['/usr/bin/swiftc',source,'-o',binary],check=True)
    subprocess.run(['/usr/bin/codesign','--force','--sign','-',target],check=True)
    subprocess.run([binary],env=dict(os.environ,LC_CHAT_TEST=str(base),HOME=str(base)),timeout=48,check=True)
    assert (base/'pass').exists() and (base/'started').exists() and (base/'ask-started').exists() and (base/'edit-executed').exists()
    assert '# reviewed' in (base/'alpha'/'app.py').read_text()
    assert '# reviewed' not in (base/'beta'/'app.py').read_text()
    workspace=hashlib.sha256(os.fsencode(str((base/'alpha').resolve()))).hexdigest()
    with sqlite3.connect(base/'state'/'lessons.sqlite3') as db:
        saved=json.loads(db.execute("SELECT state FROM codex_threads WHERE workspace=? AND mode='propose'",(workspace,)).fetchone()[0])
        saved['turns'].append(dict(question='interrupted fixture',status='working'))
        db.execute("UPDATE codex_threads SET state=? WHERE workspace=? AND mode='propose'",(json.dumps(saved),workspace))
    subprocess.run([binary],env=dict(os.environ,LC_CHAT_TEST=str(base),LC_CHAT_REOPEN='1',HOME=str(base)),timeout=48,check=True)
    assert (base/'restart-pass').exists()
print('OK: native keyboard/IME, true progress and routed histories; optimization, clarify/refine, approval and independent source/diff approvals; no popups; prompt/history/drafts restored after separate native process.')
