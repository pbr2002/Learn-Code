"""Native Change Code timeout, with a shortened local deadline and fake CLI."""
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
DYNAMIC='--dynamic' in sys.argv[2:]
LEGACY='--legacy' in sys.argv[2:]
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
    if os.environ.get('LC_DYNAMIC')!='1' and q.get('action') in ('project_propose_auto','continue_project'):
        q={**q,'chat_workflow_required':False}
    return real_run_action(q)
run=compatibility_action

coach.environment=lambda:(str(base/'fake-codex'),os.environ)
real_chat_command=coach.run_chat_command
def shortened(*a,**kwargs):
    assert kwargs['timeout']==120
    try:return real_chat_command(*a,**{**kwargs,'timeout':.70})
    except coach.ChatDeadline as exc:
        # Accelerate the clock, but keep the production wait limit displayed to the user.
        raise coach.ChatDeadline(exc.cmd,kwargs['timeout'],exc.stage) from None
coach.run_chat_command=shortened
if os.environ.get('LC_DYNAMIC')=='1':
    def fake_project(_home,broker,_prompt,payload,_schema,model,effort,*,progress,extended_wait):
        assert payload['seed_file_hints']==['app.py']
        progress('connecting');progress('waiting');progress('running');progress('project_read')
        broker.call('project_read_files',{'paths':['app.py']})
        progress('project_sources_delivered')
        with (base/'executions').open('a') as out:out.write(('extended' if extended_wait else 'default')+'\n')
        if not extended_wait:
            if os.environ.get('LC_LEGACY')=='1':raise coach.ChatDeadline([],180,'running')
            raise project_probe.ProjectDeadline(180,'running',len(broker.reads),broker.calls)
        progress('turn_finished')
        return dict(answer='生成可审阅差异。',edits=[dict(name='app.py',revised='value = 2\n',notes=[])])
    project_probe.invoke=fake_project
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
    answer=dict(kind='proposal',message='满意吗？',optimized_prompt='请检查 app.py。')
    emit('turn.completed')
    result.write_text(json.dumps(answer))
else:
    with (base/'executions').open('a') as f:f.write('one\n')
    time.sleep(8)

'''
DRIVER=r'''
let base=URL(fileURLWithPath:ProcessInfo.processInfo.environment["LC_CHAT_TEST"]!)
let scenario = """
 const dynamic=%DYNAMIC%,legacy=%LEGACY%;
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
 if(stage===1){
   get('modify').click();const prompt=get('prompt')
   prompt.value='Check local timeout';prompt.dispatchEvent(new Event('input'))
   get('send').click();window.stage=2
 }else if(stage===2&&!activeCodexRun){
   check(one('[data-workflow-approve]'),'No prompt approval')
   one('[data-workflow-approve]').click();window.stage=3
 }else if(stage===3&&!activeCodexRun){
   const error=one('.codexError')?.textContent||''
   check(error.includes(dynamic?'Learn Code 的 3 分钟等待上限':'Learn Code 的 2 分钟等待上限')&&error.includes('Codex 已开始')&&error.includes('没有写入任何文件')&&!error.includes('请检查登录和网络'),'Wrong timeout diagnostic: '+error)
   check(one('[data-codex-retry]')&&!one('[data-project-edit]')&&nodes().length===2,'Unsafe automatic retry or write state')
   check(nodes().at(-1).querySelector('.codexTraceLabel')?.textContent==='已到等待上限'&&steps(nodes().at(-1)).at(-1)==='run_timed_out','Observed timeout missing in compact header or expanded timeline')
   if(!dynamic){await bridge;return 'pass'}
   check(legacy||error.includes('已向本轮交付 1 个完整文件')&&one('[data-activity="project_sources_delivered"]'),'Missing verified delivery metadata')
   check(one('[data-codex-retry]').textContent.includes('最多等 6 分钟'),'Missing explicit extended action')
   window.stage=4;return 'before-extended'
 }else if(stage===4){
   one('[data-codex-retry]').click()
   const confirm=one('[data-codex-retry-confirm]')
   if(confirm){
     check(!activeCodexRun&&confirm.textContent==='确认重试','Timeout must wait for explicit confirmation')
     window.stage=6
   }else window.stage=5 // Backward compatibility when exercising an earlier artifact.
 }else if(stage===6){
   one('[data-codex-retry-confirm]').click();window.stage=5
 }else if(stage===5&&!activeCodexRun){
   check(one('[data-project-edit]')&&nodes().length===2,'No guarded result from extended retry in same conversation')
   await bridge;return 'pass'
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
            if let status=value as? String,["release-optimization","release-tool","release-result","pass","reopen-pass","before-extended"].contains(status){
                if status=="before-extended"{precondition((try! String(contentsOf:base.appendingPathComponent("executions"),encoding:.utf8))=="default\n")}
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
                    ('app.run()',DRIVER.replace('%DYNAMIC%','true' if DYNAMIC else 'false').replace('%LEGACY%','true' if LEGACY else 'false'))]:
        assert swift.count(old)==1,old
        swift=swift.replace(old,new)
    swift_src=base/'main.swift'
    swift_src.write_text(swift)
    binary=contents/'MacOS'/'CodeTrail'
    subprocess.run(['/usr/bin/swiftc',swift_src,'-o',binary],check=True)
    subprocess.run(['/usr/bin/codesign','--force','--sign','-',target],check=True)
    env=dict(os.environ,LC_CHAT_TEST=str(base),LC_DYNAMIC='1' if DYNAMIC else '0',LC_LEGACY='1' if LEGACY else '0',HOME=str(base))
    subprocess.run([binary],env=env,timeout=39,check=True)
    assert (base/'pass').exists()
    assert (project/'app.py').read_text()=='value = 1\n'
    assert (base/'executions').read_text()==('default\nextended\n' if DYNAMIC else 'one\n')
print('OK: native '+('project ('+('legacy' if LEGACY else 'instrumented')+')' if DYNAMIC else 'fixed-source')+' timeout preserves scope, records truthful outcome, and never writes or resends automatically.')
