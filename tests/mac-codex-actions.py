"""Native WKWebView→Swift→Python stop/retry, conversations and selective saves (offline)."""
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import tempfile
import time

ROOT=Path(__file__).resolve().parents[1]
APP=Path(sys.argv[1]).resolve()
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
    return real_run_action(q)
run=compatibility_action

def delayed(name,progress):
    program="""
import json,os,subprocess,sys,time
from pathlib import Path
child=subprocess.Popen([sys.executable,'-c','import time;time.sleep(25)'])
Path(sys.argv[1]).write_text(str(os.getpid())+' '+str(child.pid))
print(json.dumps({'type':'turn.started'}),flush=True)
time.sleep(25)
"""
    coach.run_chat_command([sys.executable,'-c',program,str(base/name)],input=b'',timeout=24,
                           cwd=base,env=os.environ,progress=progress)
    raise AssertionError('This transport should have been stopped')
def invoke(prompt,payload,schema,*args,**kwargs):
    progress=kwargs['progress']
    progress('connecting')
    time.sleep(.06)
    progress('waiting')
    wire=payload['user_workflow']
    assert wire.count(coach.WORKFLOW_PREFIX)==1
    question=wire[len(coach.WORKFLOW_PREFIX):]
    if 'optimized_prompt' in schema['properties']:
        assert 'files' not in payload and 'snippet' not in payload
        if question=='Stop once':
            if not (base/'opt-pids').exists():delayed('opt-pids',progress)
            progress('running')
            return dict(kind='proposal',message='满意吗？',optimized_prompt='Update available modules.')
        if question=='Other independent task':
            assert not payload.get('prior_questions') and not payload.get('prior_requirements')
            mark=base/'failure-tried'
            if not mark.exists():
                mark.touch()
                raise ValueError('Fixture transport error')
            return dict(kind='proposal',message='满意吗？',optimized_prompt='Other independent proposal.')
        raise AssertionError('Unexpected optimization request')
    assert question=='满意，执行'
    assert 'approved_prompt' in payload and payload['approved_prompt']=='Update available modules.'
    if not (base/'execution-pids').exists():delayed('execution-pids',progress)
    progress('running')
    progress('validating')
    return dict(answer='Confirmed three edits, no actual tests run',edits=[
        dict(name=f['name'],revised=f['text']+'# selected update\n',notes=[]) for f in payload['files']])
coach.invoke=invoke
'''
DRIVER=r'''
let base=URL(fileURLWithPath:ProcessInfo.processInfo.environment["LC_CHAT_TEST"]!)
let scenario = """
 const get=id=>document.getElementById(id),all=s=>Array.from(document.querySelectorAll(s)),one=s=>document.querySelector(s)
 const fill=text=>{get('prompt').value=text;get('prompt').dispatchEvent(new Event('input'))}
 const enter=()=>get('prompt').dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true,cancelable:true}))
 const raise=text=>{throw Error(text)}
 const has=text=>get('chatTurns').textContent.includes(text)
 const noPopup=()=>{if(one('dialog[open]'))raise('Unexpected chat popup')}
 const menu=(id=null)=>{
   get('codexConversationMenu').open=true;renderConversationMenu()
   one(id?'[data-conversation="'+id+'"]':'[data-codex-new]').click()
 }
 const stage=window.stage||0
 if(typeof busy==='undefined'||busy)return
 if(stage===0){
   if(!document.body.classList.contains('startup-ready'))return
   window.stage=1;get('open').click();return
 }
 if(!get('graph'))return
 if(get('modal').open)get('cancel').click()
 if(window.reopen){
   if(stage===1){
     if(mode!=='propose'||codexThread().id==='base'||!has('Other independent proposal.')||
       has('Confirmed three edits')||get('prompt').value!=='independent draft')raise('Selected conversation, its draft, or isolated proposal did not reopen')
     menu('base')
     if(!has('Confirmed three edits')||!has('未选文件未写入')||!has('未运行组合测试')||has('Other independent proposal.'))raise('Old conversation or partial-save result lost after real reopen')
     const edited=all('[data-project-edit]')
     if(edited.filter(b=>b.textContent.includes('已保存')).length!==2)raise('Expected exactly two durable saved files')
     await bridge;return 'reopen-pass'
   }
   return
 }
 noPopup()
 if(stage===1){
   get('modify').click();fill('Stop once');enter()
   if(get('prompt').value||!one('[data-codex-stop]'))raise('Missing immediate request-specific stop')
   window.stage=2
 }else if(stage===2){
   if(one('.codexStage')?.textContent!=='Codex 已开始，等待下一条活动…')return
   const unmatched=await api('stop_chat',{chatRequest:'not-the-live-request'})
   if(unmatched?.stopped||!activeCodexRun)raise('Wrong request ID could stop the active request')
   menu()
   window.independent=codexThread().id
   if(codexThread().id==='base'||has('Stop once')||one('[data-codex-stop]'))raise('Pending job leaked into the new conversation')
   get('explain').click()
   if(codexThread().id!=='base'||has('Stop once')||one('[data-codex-stop]'))raise('Edit conversation leaked into explain mode')
   get('modify').click()
   if(codexThread().id!==window.independent)raise('Mode did not restore active conversation')
   menu('base');one('[data-codex-stop]').click();window.stage=3
 }else if(stage===3&&!activeCodexRun){
   if(!has('已停止')||!has('上次进度：Codex 已开始，等待下一条活动')||one('[data-workflow-approve]'))raise('Cancelled job appeared successful')
   one('[data-codex-retry]').click()
   if(all('#chatTurns .user').length!==1)raise('Retry duplicated user text')
   window.stage=4
 }else if(stage===4&&!activeCodexRun){
   if(!has('Update available modules.')||!one('[data-workflow-approve]'))raise('No optimization after retry')
   one('[data-workflow-approve]').click();window.stage=5
 }else if(stage===5){
   if(one('.codexStage')?.textContent!=='Codex 已开始，等待下一条活动…')return
   one('[data-codex-stop]').click();window.stage=6
 }else if(stage===6&&!activeCodexRun){
   if(!one('[data-codex-retry]')||one('[data-workflow-approve]'))raise('Missing execution retry or old approval resurrected')
   one('[data-codex-retry]').click()
   if(all('#chatTurns .user').length!==2)raise('Execution retry duplicated a bubble')
   window.stage=7
 }else if(stage===7&&!activeCodexRun){
   if(!has('Confirmed three edits')||all('[data-project-edit]').length!==3||one('[data-codex-retry]'))raise('Original approved request did not retry correctly')
   const picks=all('[data-codex-pick-edit]')
   for(const b of picks)if(/选择 (app|other)\\.py/.test(b.getAttribute('aria-label')))b.click()
   one('[data-codex-preview-selected]').click()
   window.stage=8
 }else if(stage===8){
   const panel=one('[aria-label="所选文件修改预览"]'),save=one('[data-codex-save-selected]')
   if(!panel||!save||save.disabled)return
   if(!panel.textContent.includes('app.py')||!panel.textContent.includes('other.py')||
      panel.textContent.includes('omit.py')||!panel.textContent.includes('未运行测试'))raise('Preview incorrectly includes omitted file or misstates testing')
   if(all('[data-project-edit]').some(b=>b.textContent.includes('已保存')))raise('Selection or preview wrote files')
   save.click();window.stage=9
 }else if(stage===9){
   if(!has('未选文件未写入')||!has('未运行组合测试')||all('[data-project-edit]').filter(b=>b.textContent.includes('已保存')).length!==2)
      raise('Missing accurate subset report')
   menu(window.independent)
   if(has('Stop once')||has('Confirmed three edits'))raise('Edit result leaked into a second thread')
   fill('Other independent task');enter();window.stage=10
 }else if(stage===10&&!activeCodexRun){
   if(!has('Fixture transport error')||!one('[data-codex-retry]'))raise('Missing actual transport failure')
   one('[data-codex-retry]').click();window.stage=11
 }else if(stage===11&&!activeCodexRun){
   if(!has('Other independent proposal.')||all('#chatTurns .user').length!==1||
      has('Update available modules')||!one('[data-workflow-approve]'))raise('Second thread retry lost context or leaked previous approval')
   fill('independent draft');flushCodexDraft();await bridge;return 'pass'
 }
"""
var checking=false
let started=Date()
Timer.scheduledTimer(withTimeInterval:0.08,repeats:true){ timer in
    guard let view=mainWindow.view,!checking else {return}
    precondition(Date().timeIntervalSince(started)<30)
    checking=true
    let reopen=ProcessInfo.processInfo.environment["LC_CHAT_REOPEN"] != nil
    view.callAsyncJavaScript((reopen ? "window.reopen=true;\n" : "")+scenario,arguments:[:],in:nil,in:.page){result in
        checking=false
        switch result {
        case .failure(let error):fatalError(String(describing:error))
        case .success(let value):
            if let status=value as? String,["pass","reopen-pass"].contains(status){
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
    source=base/'alpha'
    source.mkdir()
    for name in ('app.py','other.py','omit.py'):(source/name).write_text("x = 1\n")
    target=base/'ActionsFixture.app'
    shutil.copytree(APP,target)
    contents=target/'Contents'
    info=plistlib.loads((contents/'Info.plist').read_bytes())
    info['CFBundleIdentifier']='io.github.pbr2002.CodeTrail.OfflineActionsFixture'
    (contents/'Info.plist').write_bytes(plistlib.dumps(info))
    backend=contents/'Resources'/'desk.py'
    code=backend.read_text()
    pos=code.index("if __name__=='__main__':")
    backend.write_text(code[:pos]+MOCK+code[pos:])
    swift=(ROOT/'desktop/main.swift').read_text()
    start=swift.index('            let chooser=NSOpenPanel()')
    end=swift.index('            candidate=chosen',start)
    swift=swift[:start]+'''            let chosen=base.appendingPathComponent("alpha")
'''+swift[end:]
    for old,new in [('window.makeKeyAndOrderFront(nil)','window.orderOut(nil)'),
                    ('NSApp.activate(ignoringOtherApps:true)',''),
                    ('app.setActivationPolicy(.regular)','app.setActivationPolicy(.accessory)'),
                    ('app.run()',DRIVER)]:
        assert swift.count(old)==1,old
        swift=swift.replace(old,new)
    swift_src=base/'main.swift'
    swift_src.write_text(swift)
    binary=contents/'MacOS'/'CodeTrail'
    subprocess.run(['/usr/bin/swiftc',swift_src,'-o',binary],check=True)
    subprocess.run(['/usr/bin/codesign','--force','--sign','-',target],check=True)
    env=dict(os.environ,LC_CHAT_TEST=str(base),HOME=str(base))
    subprocess.run([binary],env=env,timeout=38,check=True)
    assert (base/'pass').exists()
    for name in ('app.py','other.py'):
        assert '# selected update' in (source/name).read_text()
    assert (source/'omit.py').read_text()=='x = 1\n'
    pids=[pid for path in ('opt-pids','execution-pids') for pid in (base/path).read_text().split()]
    for _ in range(24):
        running=[pid for pid in pids if subprocess.run(['/bin/ps','-p',pid,'-o','stat='],capture_output=True,text=True).stdout.strip().startswith(('R','S','I','T'))]
        if not running:break
        time.sleep(.1)
    assert not running,running
    subprocess.run([binary],env=dict(env,LC_CHAT_REOPEN='1'),timeout=38,check=True)
    assert (base/'reopen-pass').exists()
print('OK: native exact-ID stop terminated transports and their children; durable in-place retry, independent conversations, recorded partial save and untouched omitted file verified after separate restart.')
