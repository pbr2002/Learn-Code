"""Exercise the packaged WKWebView→Swift→Python→App Server path without network."""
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
MOCK=r'''
base=Path(os.environ['LC_CHAT_TEST']).resolve()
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

coach.environment=lambda:(str(base/'fake-codex'),dict(os.environ,OPENAI_ACCESS_TOKEN='MUST_NOT_PROPAGATE'))
real_run=subprocess.run
def test_run(args,*a,**kw):
    if args and args[0]=='/usr/bin/open':
        assert args[1]=='https://auth.openai.com/oauth/authorize?stub=1'
        with (base/'browser-opens').open('a') as f:f.write('one\n')
        return subprocess.CompletedProcess(args,0,b'',b'')
    return real_run(args,*a,**kw)
subprocess.run=test_run
'''
FAKE=r'''
import json,os,sys,time
from pathlib import Path
base=Path(FIXTURE_BASE)
args=sys.argv[1:]
def transmit(frame):
    print(json.dumps(frame,ensure_ascii=True),flush=True)
def note(method,**params):transmit(dict(method=method,params=params))
def count(name):
    with (base/name).open('a') as f:f.write('one\n')
def wait(name):
    for _ in range(400):
        if (base/name).exists():return
        time.sleep(.04)
    raise RuntimeError(name)
if args==['login','status']:
    print('Logged in using ChatGPT');raise SystemExit(0)
if args[:2]==['exec','--json']:
    body=json.loads(sys.stdin.read().splitlines()[-1])
    if 'approved_prompt' in body:
        assert '改代码' in body['approved_prompt']
        count('plain-modify')
        answer=dict(answer='改代码没有写入。',edits=[])
    else:
        count('prompt-approvals')
        assert 'files' not in body and 'snippet' not in body
        question=body['user_workflow'].split('初始需求：',1)[1]
        answer=dict(kind='proposal',message='满意吗？',optimized_prompt=question+' app.py')
    transmit({'type':'turn.completed'})
    Path(args[args.index('--output-last-message')+1]).write_text(json.dumps(answer))
    raise SystemExit(0)
assert args[:3]==['app-server','--listen','stdio://']
dedicated='--log-dir' in args
if dedicated:
    assert 'OPENAI_ACCESS_TOKEN' not in os.environ
    assert os.environ['HOME']==os.environ['CODEX_HOME']==str(base/'state'/'explain-stream-codex')
    assert all(x in args for x in ['shell_tool','unified_exec','apps','browser_use','web_search="disabled"','sandbox_mode="read-only"'])
    assert Path.cwd()!=(base/'alpha')
for line in sys.stdin:
    q=json.loads(line)
    route=q['method']
    if route=='initialized':continue
    rid=q['id']
    def reply(**result):transmit(dict(id=rid,result=result))
    if route=='initialize':reply()
    elif route=='account/read':
        assert q['params']=={'refreshToken':False}
        reply(account=dict(type='chatgpt',email='fixture@example.invalid') if not dedicated or (base/'signed-in').exists() else None)
    elif route=='account/login/start':
        assert dedicated and q['params']=={'type':'chatgpt'}
        reply(authUrl='https://auth.openai.com/oauth/authorize?stub=1',loginId='mock-oauth')
        wait('browser-opens')
        (base/'signed-in').touch()
        note('account/login/completed',loginId='mock-oauth',success=True)
    elif route=='thread/start':
        start=q['params']
        assert dedicated and {k:start[k] for k in ('ephemeral','sandbox','approvalPolicy','environments','runtimeWorkspaceRoots','isolatedDynamicTools','dynamicTools')}=={
            'ephemeral':True,'sandbox':'read-only','approvalPolicy':'never','environments':[],'runtimeWorkspaceRoots':[],
            'isolatedDynamicTools':True,'dynamicTools':[]}
        assert start.get('baseInstructions') and start.get('developerInstructions')
        reply(thread=dict(id='thread',ephemeral=True,environments=[]),approvalPolicy='never',modelProvider='openai',sandbox=dict(type='readOnly',networkAccess=False),
              cwd=str(Path.cwd()),runtimeWorkspaceRoots=[],instructionSources=[])
    elif route=='turn/start':
        data=q['params']
        assert dedicated and data['threadId']=='thread' and data['approvalPolicy']=='never'
        assert data['sandboxPolicy']=={'type':'readOnly','networkAccess':False}
        assert data['outputSchema']['required'][0]=='answer'
        approved=json.loads(data['input'][0]['text'].splitlines()[-1])
        assert data['input'][0]['text_elements']==[] and '讲解' in approved['approved_prompt']
        assert 'value = 1' in str(approved['files'])
        count('stream-turns')
        reply(turn=dict(id='turn'))
        note('turn/started',threadId='thread',turn={'id':'turn'})
        def item(t,phase,id):
            note('item/started',threadId='thread',turnId='turn',item=dict(type=t,phase=phase,id=id))
        def delta(id,text,turn='turn'):
            note('item/agentMessage/delta',threadId='thread',turnId=turn,itemId=id,delta=text)
        for t,phase,id in [('reasoning','final_answer','private'),('agentMessage','commentary','comment'),('agentMessage',None,'unknown')]:
            item(t,phase,id)
            delta(id,'{"answer":"PRIVATE_NEVER_RENDER。')
        item('agentMessage','final_answer','result')
        delta('result','{"answer":"PRIVATE_WRONG_TURN。','not-mine')
        delta('result','{"ans');delta('result','wer":"第一段先到。')
        if '取消' in approved['approved_prompt']:
            (base/'stopped-pid').write_text(str(os.getpid()))
            time.sleep(30)
        else:
            wait('release')
            delta('result','第二段也到了。","steps":["最终步骤"]}')
            answer=dict(answer='第一段先到。第二段也到了。',steps=['最终步骤'],example='例子',check='问题？',follow_up='')
            note('item/completed',threadId='thread',turnId='turn',item=dict(type='agentMessage',phase='final_answer',id='result',text=json.dumps(answer)))
            note('turn/completed',threadId='thread',turn=dict(id='turn',status='completed'))
    else:raise RuntimeError(route)
'''
DRIVER=r'''
let base=URL(fileURLWithPath:ProcessInfo.processInfo.environment["LC_CHAT_TEST"]!)
let scenario = """
 const get=id=>document.getElementById(id),one=s=>document.querySelector(s)
 const sendLine=line=>{get('prompt').value=line;get('prompt').dispatchEvent(new Event('input'));get('send').click()}
 const check=(x,s)=>{if(!x)throw Error(s)}
 const has=s=>get('chatTurns').textContent.includes(s)
 const stage=window.stage||0
 if(typeof busy==='undefined'||busy)return
 if(stage===0){
   if(!document.body.classList.contains('startup-ready'))return
   window.stage=1;get('open').click();return
 }
 if(!get('graph'))return
 if(stage===1&&get('modal').open)get('cancel').click()
 if(window.reopen){
   if(mode!=='ask')get('explain').click()
   check(has('第二段也到了。')&&!one('.codexPublicPreview')&&!has('PRIVATE_'),'Only final answer should persist')
   check(one('#chatTurns article:last-child .codexTraceLabel')?.textContent==='本轮已停止','Stopped explanation outcome was lost after restart')
   check((await api('stream_status')).enabled,'Opt-in status lost after reopen')
   return 'reopen-pass'
 }
 check(!has('PRIVATE_'),'Unapproved output reached UI')
 const preview=one('.codexPublicPreview:not([hidden]) p')
 if(stage===1){
   get('account').click()
   if(!get('accountSheet').open)return
   window.stage=2
 }else if(stage===2){
   get('streamAccount').click();window.stage=3
 }else if(stage===3&&get('modal').open){
   check(get('caption').textContent.includes('连接流式讲解'),'Missing opt-in')
   get('cancel').click()
   check(!(await api('stream_status')).enabled,'Cancel enabled flow')
   get('account').click();window.stage=4;return 'login-cancelled'
 }else if(stage===4){
   get('streamAccount').click();window.stage=5
 }else if(stage===5&&get('modal').open){
   get('ok').click();window.stage=6
 }else if(stage===6){
   check((await api('stream_status')).enabled,'Mock official OAuth did not enable pilot')
   get('explain').click();sendLine('讲解这段代码');window.stage=7
 }else if(stage===7&&!activeCodexRun){
   check(!preview&&one('[data-workflow-approve]'),'Preview without approved prompt: '+get('chatTurns').textContent)
   one('[data-workflow-approve]').click();window.stage=8
 }else if(stage===8){
   const confirm=one('[data-codex-confirm]')
   if(!confirm||confirm.disabled)return
   check(!preview,'Preview before source consent')
   confirm.click();window.stage=9
 }else if(stage===9&&preview){
   check(preview.textContent==='第一段先到。'&&activeCodexRun&&!has('最终步骤'),'First sentence must render before final result: '+preview.textContent)
   check(one('#chatTurns article:last-child .codexReply > .codexTrace .codexStage')&&one('.codexTraceGlyph svg')&&!one('.codexPulse'),'Explain did not get the same real inline feedback')
   get('modify').click();check(!one('.codexPublicPreview')&&!has('第一段先到。'),'Explain preview leaked to change code')
   get('explain').click();check(one('.codexPublicPreview:not([hidden]) p')?.textContent==='第一段先到。','Explain preview disappeared after toggling mode')
   window.stage=10;return 'release'
 }else if(stage===10&&!activeCodexRun){
   check(!preview&&has('第二段也到了。')&&has('最终步骤'),'Validated final answer did not replace preview')
   sendLine('讲解后取消');window.stage=11
 }else if(stage===11&&!activeCodexRun){
   one('[data-workflow-approve]').click();window.stage=12
 }else if(stage===12){
   const confirm=one('[data-codex-confirm]')
   if(!confirm||confirm.disabled)return
   confirm.click();window.stage=13
 }else if(stage===13&&preview){
   one('[data-codex-stop]').click();window.stage=14
 }else if(stage===14&&!activeCodexRun){
   check(!preview&&has('已停止')&&one('[data-codex-retry]'),'Stop left preview, or missing manual retry')
   check(one('#chatTurns article:last-child .codexTraceLabel')?.textContent==='本轮已停止','Stop not correctly reflected in Explain timeline')
   get('modify').click();sendLine('改代码');window.stage=15
 }else if(stage===15&&!activeCodexRun){
   one('[data-workflow-approve]').click();window.stage=16
 }else if(stage===16&&!activeCodexRun){
   check(!preview&&has('改代码没有写入。'),'Change Code no longer independent')
   get('explain').click();await bridge;return 'pass'
 }
"""
var checking=false
let started=Date()
Timer.scheduledTimer(withTimeInterval:0.09,repeats:true){ timer in
    guard let view=mainWindow.view,!checking else {return}
    precondition(Date().timeIntervalSince(started)<34)
    checking=true
    let reopen=ProcessInfo.processInfo.environment["LC_CHAT_REOPEN"] != nil
    view.callAsyncJavaScript((reopen ? "window.reopen=true;\n" : "")+scenario,arguments:[:],in:nil,in:.page){result in
        checking=false
        switch result {
        case .failure(let error):fatalError(String(describing:error))
        case .success(let value):
            if let status=value as? String,["login-cancelled","release","pass","reopen-pass"].contains(status){
                if status=="login-cancelled"{precondition(!FileManager.default.fileExists(atPath:base.appendingPathComponent("browser-opens").path))}
                try! Data().write(to:base.appendingPathComponent(status))
                if status=="pass" || status=="reopen-pass"{timer.invalidate();app.terminate(nil)}
            }
        }
    }
}
app.run()
'''
with tempfile.TemporaryDirectory() as td:
    base=Path(td).resolve()
    project=base/'alpha';project.mkdir()
    (project/'app.py').write_text('value = 1\n')
    fake=base/'fake-codex'
    fake.write_text('#!/usr/bin/python3\n'+FAKE.replace('FIXTURE_BASE',repr(str(base))))
    fake.chmod(0o700)
    target=base/'ExplainStreamFixture.app'
    shutil.copytree(APP,target)
    contents=target/'Contents'
    info=plistlib.loads((contents/'Info.plist').read_bytes())
    info['CFBundleIdentifier']='io.github.pbr2002.CodeTrail.OfflineExplainStreamFixture'
    (contents/'Info.plist').write_bytes(plistlib.dumps(info))
    backend=contents/'Resources'/'desk.py'
    code=backend.read_text()
    pos=code.index("if __name__=='__main__':")
    backend.write_text(code[:pos]+MOCK+code[pos:])
    swift=(ROOT/'desktop/main.swift').read_text()
    start=swift.index('            let chooser=NSOpenPanel()')
    end=swift.index('            candidate=chosen',start)
    swift=swift[:start]+'            let chosen=base.appendingPathComponent("alpha")\n'+swift[end:]
    for old,new in [('window.makeKeyAndOrderFront(nil)','window.orderOut(nil)'),
                    ('NSApp.activate(ignoringOtherApps:true)',''),
                    ('app.setActivationPolicy(.regular)','app.setActivationPolicy(.accessory)'),
                    ('app.run()',DRIVER)]:
        assert swift.count(old)==1,old
        swift=swift.replace(old,new)
    swift_src=base/'main.swift';swift_src.write_text(swift)
    binary=contents/'MacOS'/'CodeTrail'
    subprocess.run(['/usr/bin/swiftc',swift_src,'-o',binary],check=True)
    subprocess.run(['/usr/bin/codesign','--force','--sign','-',target],check=True)
    env=dict(os.environ,LC_CHAT_TEST=str(base),HOME=str(base))
    subprocess.run([binary],env=env,timeout=40,check=True)
    assert (base/'pass').exists() and (base/'login-cancelled').exists()
    assert (base/'browser-opens').read_text()=='one\n'
    assert (base/'stream-turns').read_text()=='one\none\n'
    assert (base/'plain-modify').read_text()=='one\n'
    assert (project/'app.py').read_text()=='value = 1\n'
    pid=int((base/'stopped-pid').read_text())
    assert not subprocess.run(['/bin/ps','-p',str(pid),'-o','pid='],capture_output=True).stdout
    with sqlite3.connect(base/'state'/'lessons.sqlite3') as db:
        rows=[json.loads(state) for state, in db.execute('SELECT state FROM codex_threads')]
        assert all('publicPreview' not in t and 'PRIVATE_' not in json.dumps(t) for row in rows for t in row['turns'])
    subprocess.run([binary],env=dict(env,LC_CHAT_REOPEN='1'),timeout=40,check=True)
    assert (base/'reopen-pass').exists()
print('OK: native opt-in OAuth mock, approval-gated streamed Explain text before validated final, separately cancellable, Change Code independent, no previews on disk or after reopen.')
