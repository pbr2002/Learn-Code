"""Native desktop test using the actual NDJSON Codex CLI subprocess path, with a fake executable."""
import json
import os
from pathlib import Path
import plistlib
import shutil
import sqlite3
import subprocess
import sys
import tempfile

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

coach.environment=lambda:(str(base/'fake-codex'),os.environ)
'''
FAKE = r'''#!/usr/bin/python3
import json,os,sys,time
from pathlib import Path
args=sys.argv[1:]
if args==['login','status']:
    print('Logged in using ChatGPT')
    raise SystemExit(0)
assert args[:2]==['exec','--json']
assert '--ignore-user-config' in args and '--sandbox' in args and 'read-only' in args
assert all(a in args for a in ['shell_tool','unified_exec','apps','web_search="disabled"'])
base=Path(os.environ['LC_CHAT_TEST'])
result=Path(args[args.index('--output-last-message')+1])
payload=json.loads(sys.stdin.read().splitlines()[-1])
def emit(kind,**kwargs):
    print(json.dumps(dict(type=kind,**kwargs)),flush=True)
def await_marker(name):
    for _ in range(600):
        if (base/name).exists():return
        time.sleep(.04)
    raise RuntimeError(name)
emit('item.completed',item=dict(type='command_execution',status='completed',command='cat before.py'))
emit('turn.started')
emit('item.updated',item=dict(type='reasoning',text='PRIVATE_REASONING_RAW',activity='read_finished'))
emit('item.completed',item=dict(type='reasoning',text='PRIVATE_REASONING_SUMMARY',
                                status='completed',command='cat counterfeit.py'))
emit('item.completed',item=dict(type='agent_message',text='PRIVATE_UNVALIDATED_REPLY'))
if 'approved_prompt' not in payload:
    assert 'files' not in payload and 'snippet' not in payload
    await_marker('release-optimization')
    answer=dict(kind='proposal',message='满意吗？',optimized_prompt='请检查 app.py。')
else:
    assert payload['approved_prompt']=='请检查 app.py。'
    emit('item.started',item=dict(type='command_execution',status='in_progress',command='cat private-path.py'))
    await_marker('release-tool')
    emit('item.completed',item=dict(type='command_execution',status='completed',command='cat private-path.py',
                                    aggregated_output='PRIVATE_COMMAND_OUTPUT'))
    emit('item.started',item=dict(type='mcp_tool_call',status='in_progress',server='PRIVATE_SERVER',
                                  tool='PRIVATE_TOOL',arguments={'secret':'PRIVATE_ARGUMENT'}))
    emit('item.updated',item=dict(type='mcp_tool_call',status='in_progress',progress='PRIVATE_TOOL_PROGRESS'))
    emit('item.completed',item=dict(type='mcp_tool_call',status='failed',error={'message':'PRIVATE_TOOL_ERROR'}))
    emit('item.completed',item=dict(type='reasoning',status='completed',text='PRIVATE_TRAILING_REASONING'))
    answer=dict(answer='Validated public reply',edits=[])
emit('turn.completed')
if 'approved_prompt' in payload:await_marker('release-result')
result.write_text(json.dumps(answer))
'''
DRIVER=r'''
let base=URL(fileURLWithPath:ProcessInfo.processInfo.environment["LC_CHAT_TEST"]!)
let scenario = """
 const get=id=>document.getElementById(id),one=s=>document.querySelector(s),all=s=>Array.from(document.querySelectorAll(s))
 const check=(predicate,message)=>{if(!predicate)throw Error(message)}
 const nodes=()=>all('#chatTurns article')
 const steps=(node)=>Array.from(node.querySelectorAll('[data-activity]'),n=>n.dataset.activity)
 const isCurrent=(...wanted)=>JSON.stringify(steps(nodes().at(-1)))===JSON.stringify(wanted)
 const clean=()=>check(!/PRIVATE_|private-path|counterfeit|before.py/.test(get('chatTurns').textContent)&&!one('dialog[open]'),'Raw activity text leaked or unexpected popup')
 const stage=window.stage||0
 if(typeof busy==='undefined'||busy)return
 if(stage===0){
   if(!document.body.classList.contains('startup-ready'))return
   window.stage=1;get('open').click();return
 }
 if(!get('graph'))return
 if(get('modal').open)get('cancel').click()
 clean()
 if(window.reopen){
   if(stage===1){
     check(mode==='propose'&&nodes().length===2,'Original chat did not reopen')
     check(nodes().every(x=>x.querySelector('.codexActivitySummary:not([open])')),'Trace not persisted in collapsed summaries')
     check(nodes().at(-1).querySelector('.codexTraceLabel').textContent==='校验完成，回复已显示','Reopen lost its compact outcome')
     check(isCurrent('preparing','source_context','connecting','waiting','running','read_started','read_finished','tool_started','tool_failed','turn_finished','validating','shown'),'Persisted trace differs from verified events')
     return 'reopen-pass'
   }
   return
 }
 if(stage===1){
   get('modify').click()
   const prompt=get('prompt')
   prompt.value='Native verified timeline';prompt.dispatchEvent(new Event('input'))
   prompt.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true,cancelable:true}))
   window.answer=one('.codexReply')
   const header=one('.codexActivitySummary')
   check(nodes().at(-1).firstElementChild.nextElementSibling===window.answer&&window.answer.firstElementChild===header&&!one('.codexPulse'),'Trace must be the only feedback directly below the user question')
   check(header.hasAttribute('data-empty')&&header.querySelector('summary').getAttribute('aria-disabled')==='true'&&!steps(nodes().at(-1)).length,'Empty fallback claims there are observed steps')
   window.stage=2
 }else if(stage===2){
   if(one('.codexTraceWait')?.textContent!=='暂未收到新的活动回报')return
   check(one('.codexStage').textContent==='Codex 已开始，等待下一条活动…','Silence erased the last actual stage')
   check(isCurrent('text_context','connecting','waiting','running'),'No-tool request contains fake progress: '+JSON.stringify(steps(nodes().at(-1))))
   check(one('.codexReply')===window.answer&&one('.codexElapsed')?.textContent.includes('已等'),'Live activity did not remain in the original reply')
   window.stage=3;return 'release-optimization'
 }else if(stage===3&&!activeCodexRun){
   check(isCurrent('text_context','connecting','waiting','running','turn_finished','validating','shown'),'Initial activity changed or did not finish')
   check(one('.codexActivitySummary:not([open])')&&one('[data-workflow-approve]'),'History not collapsed or missing prompt approval')
   one('[data-workflow-approve]').click();window.stage=4
 }else if(stage===4){
   if(!one('.codexLiveActivity [data-activity="read_started"]'))return
   const last=nodes().at(-1),trace=last.querySelector('.codexTrace')
   check(!trace.open&&last.querySelector('.codexStage').textContent==='Codex 已开始一次文件读取…','Collapsed stage did not follow the actual read event')
   trace.querySelector('summary').click()
   check(trace.open&&trace.querySelector('[aria-current="step"]').dataset.activity==='read_started','Expanded trace lacks the active row')
   check(isCurrent('preparing','source_context','connecting','waiting','running','read_started'),'Read event out of observed order: '+JSON.stringify(steps(nodes().at(-1))))
   get('explain').click()
   check(!one('.codexLiveActivity'),'Live tool activity leaked to the other mode')
   get('modify').click()
   check(one('.codexTrace[open] .codexLiveActivity [data-activity="read_started"]'),'Original activity or expanded state did not survive switching modes')
   window.stage=5;return 'release-tool'
 }else if(stage===5){
   if(!one('.codexLiveActivity [data-activity="turn_finished"]'))return
   check(isCurrent('preparing','source_context','connecting','waiting','running','read_started','read_finished','tool_started','tool_failed','turn_finished'),'Tool result order or lifecycle is wrong: '+JSON.stringify(steps(nodes().at(-1))))
   check(!nodes().at(-1).textContent.includes('Validated public reply'),'Unvalidated response was presented')
   check(nodes().at(-1).querySelector('.codexTrace[open] [aria-current="step"]')?.dataset.activity==='turn_finished','A live step did not update inline while expanded')
   window.stage=6;return 'release-result'
 }else if(stage===6&&!activeCodexRun){
   check(isCurrent('preparing','source_context','connecting','waiting','running','read_started','read_finished','tool_started','tool_failed','turn_finished','validating','shown'),'Incomplete final trace')
   check(nodes().at(-1).textContent.includes('Validated public reply'),'Final public answer missing')
   await bridge
   return 'pass'
 }
"""
var checking=false
let started=Date()
Timer.scheduledTimer(withTimeInterval:0.08,repeats:true){ timer in
    guard let view=mainWindow.view,!checking else {return}
    precondition(Date().timeIntervalSince(started)<32)
    checking=true
    let reopen=ProcessInfo.processInfo.environment["LC_CHAT_REOPEN"] != nil
    view.callAsyncJavaScript((reopen ? "window.reopen=true;\n" : "")+scenario,arguments:[:],in:nil,in:.page){result in
        checking=false
        switch result {
        case .failure(let error):fatalError(String(describing:error))
        case .success(let value):
            if let status=value as? String,["release-optimization","release-tool","release-result","pass","reopen-pass"].contains(status){
                try! Data().write(to:base.appendingPathComponent(status))
                if status=="pass" || status=="reopen-pass" {
                    timer.invalidate()
                    app.terminate(nil)
                }
            }
        }
    }
}
app.run()
'''
with tempfile.TemporaryDirectory() as td:
    base=Path(td)
    project=base/'alpha'
    project.mkdir()
    (project/'app.py').write_text('value = 1\n')
    fake=base/'fake-codex'
    fake.write_text(FAKE)
    fake.chmod(0o700)
    target=base/'ProgressFixture.app'
    shutil.copytree(APP,target)
    contents=target/'Contents'
    info=plistlib.loads((contents/'Info.plist').read_bytes())
    info['CFBundleIdentifier']='io.github.pbr2002.CodeTrail.OfflineProgressFixture'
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
    subprocess.run([binary],env=env,timeout=39,check=True)
    assert (base/'pass').exists()
    assert (project/'app.py').read_text()=='value = 1\n'
    with sqlite3.connect(base/'state'/'lessons.sqlite3') as db:
        state=db.execute("SELECT state FROM codex_threads WHERE mode='propose'").fetchone()[0]
        assert 'PRIVATE_' not in state and 'read_finished' in state
        assert json.loads(state)['turns'][-1]['activity'][-1]=='shown'
    subprocess.run([binary],env=dict(env,LC_CHAT_REOPEN='1'),timeout=39,check=True)
    assert (base/'reopen-pass').exists()
print('OK: native compact real-step header directly after user bubble; expandable timeline updates in place; truthful no-event/silence; no raw data, delayed validation, independent mode routing and saved trace.')
