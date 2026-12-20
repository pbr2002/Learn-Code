"""Native desktop, fake official App Server: opt-in, scoped tools, and one batch."""
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
APP=Path(sys.argv[1]).resolve()
MOCK=r"""
base=Path(os.environ['LC_CHAT_TEST']).resolve()
HOME=base/'state'
account=lambda _:dict(ready=True,disconnected=False)
coach.models=lambda:[]
codex_account.read_status=lambda:dict(email=None,plan=None,limits={})
coach.environment=lambda:(str(base/'fake-codex'),dict(os.environ,OPENAI_ACCESS_TOKEN='MUST_NOT_PROPAGATE'))
real_run=subprocess.run
def run_fixture(args,*a,**kw):
    if args and args[0]=='/usr/bin/open':
        assert args[1]=='https://auth.openai.com/oauth/authorize?stub=1'
        (base/'browser-open').write_text('mock only')
        with (base/'browser-calls').open('a') as out:out.write('explicit open\n')
        return subprocess.CompletedProcess(args,0,b'',b'')
    return real_run(args,*a,**kw)
subprocess.run=run_fixture
"""
FAKE=r'''
import json,os,sys,time
from pathlib import Path
base=Path(FIXTURE_BASE)
args=sys.argv[1:]
def send(frame):print(json.dumps(frame,ensure_ascii=True),flush=True)
def notification(method,**params):send(dict(method=method,params=params))
def next_message():return json.loads(sys.stdin.readline())
if args==['login','status']:
    print('Logged in using ChatGPT')
    raise SystemExit(0)
if args[:2]==['exec','--json']:
    body=json.loads(sys.stdin.read().splitlines()[-1])
    if 'approved_prompt' in body:
        (base/'ordinary-execution').touch()
        raise AssertionError('The opted-in project must not fall back after sending.')
    assert 'files' not in body
    send({'type':'turn.completed'})
    result=dict(kind='proposal',message='确认本轮改动。',optimized_prompt='梳理 app.js 及其相关调用方。')
    Path(args[args.index('--output-last-message')+1]).write_text(json.dumps(result))
    raise SystemExit(0)
assert args[:3]==['app-server','--listen','stdio://']
dedicated='--log-dir' in args
if dedicated:
    assert 'OPENAI_ACCESS_TOKEN' not in os.environ
    assert os.environ['HOME']==os.environ['CODEX_HOME']==str(base/'state'/'explain-stream-codex')
    assert all(x in args for x in ['shell_tool','unified_exec','apps','browser_use','web_search="disabled"','sandbox_mode="read-only"'])
    assert Path.cwd()!=(base/'alpha')
dynamic=False
for line in sys.stdin:
    q=json.loads(line);method=q['method']
    if method=='initialized':continue
    rid=q['id']
    def reply(**value):send(dict(id=rid,result=value))
    if method=='initialize':
        opts=q['params'].get('capabilities',{})
        dynamic=bool(opts.get('experimentalApi'))
        if dynamic:assert opts.get('requestAttestation') is False and dedicated
        reply()
    elif method=='account/read':
        email='changed@example.invalid' if (base/'switch-account').exists() and (not dedicated or (base/'account-reconnected').exists()) else 'fixture@example.invalid'
        reply(account=dict(type='chatgpt',email=email) if not dedicated or (base/'signed-in').exists() else None)
    elif method=='account/login/start':
        assert dedicated and not dynamic
        reply(authUrl='https://auth.openai.com/oauth/authorize?stub=1',loginId='mock-sign-in')
        for _ in range(200):
            if (base/'browser-open').exists():break
            time.sleep(.025)
        assert (base/'browser-open').exists()
        (base/'signed-in').touch()
        if (base/'switch-account').exists():(base/'account-reconnected').touch()
        notification('account/login/completed',loginId='mock-sign-in',success=True)
    elif method=='thread/start':
        p=q['params']
        assert dynamic and p['ephemeral'] is True and p['isolatedDynamicTools'] is True
        assert p['approvalPolicy']=='never' and p['sandbox']=='read-only' and p['runtimeWorkspaceRoots']==[] and p['environments']==[]
        assert p['baseInstructions'] and p['developerInstructions']
        assert {t['name'] for t in p['dynamicTools']}=={'project_list_files','project_search_sources','project_read_file','project_read_files'}
        reply(thread=dict(id='thread',ephemeral=True,environments=[]),approvalPolicy='never',modelProvider='openai',
              sandbox=dict(type='readOnly',networkAccess=False),cwd=str(Path.cwd()),runtimeWorkspaceRoots=[],instructionSources=[])
    elif method=='turn/start':
        p=q['params']
        assert p['threadId']=='thread' and p['approvalPolicy']=='never' and p['environments']==[] and p['runtimeWorkspaceRoots']==[]
        assert p['sandboxPolicy']=={'type':'readOnly','networkAccess':False}
        payload=json.loads(p['input'][0]['text'].splitlines()[-1])
        assert payload['files']==[] and 'app.js' in payload['seed_file_hints']
        assert 'zdeep/adapter.js' not in payload['seed_file_hints']
        (base/'dispatched').write_text('one')
        reply(turn=dict(id='turn'));notification('turn/started',threadId='thread',turn={'id':'turn'})
        def tool(id,name,value,turn='turn'):
            send(dict(id=id,method='item/tool/call',params=dict(threadId='thread',turnId=turn,callId=id,namespace=None,tool=name,arguments=value)))
            result=next_message()
            assert result['id']==id
            return result
        assert 'error' in tool('wrong-turn','project_read_file',{'path':'app.js'},turn='stale')
        assert not tool('shell','exec',{'cmd':'whoami'})['result']['success']
        listed=json.loads(tool('list','project_list_files',{})['result']['contentItems'][0]['text'])
        assert 'app.js' in listed['files'] and 'evil.js' not in listed['files']
        hits=json.loads(tool('search','project_search_sources',{'query':'REACHABLE_COUPLED'})['result']['contentItems'][0]['text'])
        assert {hit['path'] for hit in hits['matches']}=={'zdeep/adapter.js'}
        # A burst of discovery reaches its own cap rather than starving the
        # exact-path batch before any source is actually read.
        for i in range(7):
            more=tool('discover'+str(i),'project_list_files',{})['result']
            assert more['success'] is (i<6)
        batch=tool('batch','project_read_files',{'paths':['app.js','evil.js','zdeep/adapter.js','settings.yml','../outside.js']})['result']
        assert batch['success'] and 'PRIVATE_BYTES' not in str(batch)
        decoded=json.loads(batch['contentItems'][0]['text'])
        assert [row['path'] for row in decoded['files']]==['app.js','zdeep/adapter.js']
        assert [row['index'] for row in decoded['blocked']]==[1,3,4]
        assert all(row['complete'] for row in decoded['files'])
        assert 'EXACT MAIN BODY' in decoded['files'][0]['text'] and 'REACHABLE_COUPLED' in decoded['files'][1]['text']
        edits=[dict(name='app.js',revised='// EXACT MAIN BODY NEW\n',notes=[]),
               dict(name='zdeep/adapter.js',revised='// REACHABLE_COUPLED NEW\n',notes=[])]
        answer=dict(answer='已找到额外调用方并合并建议。',edits=edits,pending_files=[],blocked_items=['缺少业务边界，未改该规则。'])
        notification('item/completed',threadId='thread',turnId='turn',item=dict(id='final',type='agentMessage',
                      phase='final_answer',text=json.dumps(answer)))
        notification('turn/completed',threadId='thread',turn=dict(id='turn',status='completed'))
    else:raise RuntimeError(method)
'''
DRIVER=r'''
let base=URL(fileURLWithPath:ProcessInfo.processInfo.environment["LC_CHAT_TEST"]!)
let scenario = """
 const get=id=>document.getElementById(id),one=s=>document.querySelector(s),all=s=>[...document.querySelectorAll(s)]
 const stage=window.stage||0, check=(x,s)=>{if(!x)throw Error(s)}
 if(typeof busy==='undefined'||busy)return
 if(stage===0){
   if(!document.body.classList.contains('startup-ready'))return
   window.stage=1;get('open').click();return
 }
 if(!get('graph'))return
 if(stage===1&&get('modal').open)get('cancel').click()
 check(!get('chatTurns').textContent.includes('PRIVATE_BYTES'),'Protected content reached chat')
 if(stage===1){
   get('modify').click()
   get('prompt').value='核对 app.js 和它的调用方';get('prompt').dispatchEvent(new Event('input'));get('send').click();window.stage=2
 }else if(stage===2&&!activeCodexRun){
   const plan=one('.codexSourcePlan')
   check(plan?.textContent.includes('app.js')&&!plan.textContent.includes('zdeep/adapter.js')&&!one('[data-scope-probe]')&&!get('probeAccount'),
         'Unexpected upfront scope, obsolete mode toggle, or dedicated account button')
   check(one('[data-workflow-approve]').disabled,'Disconnected project could execute')
   one('[data-enable-probe]').click();window.stage=3
 }else if(stage===3&&get('modal').open){
   check(get('caption').textContent.includes('连接 OpenAI 继续项目查阅'),'No login consent')
   get('cancel').click();window.stage=4
   return 'no-open-before-consent'
 }else if(stage===4){
   one('[data-enable-probe]').click();window.stage=5
 }else if(stage===5&&get('modal').open){
   get('ok').click();window.stage=6
 }else if(stage===6){
   check(!one('[data-scope-probe]')&&!one('[data-workflow-approve]').disabled,
         'Connected projects must be approved without a separate mode checkbox')
   window.stage=7;return 'no-turn-before-consent'
 }else if(stage===7){
   one('[data-workflow-preview]').click();window.stage=8
 }else if(stage===8&&!activeCodexRun){
   const error=one('.codexError')?.textContent||''
   check(error.includes('账号与当前 Codex 不一致')&&!projectProbeReady,'Backend did not invalidate cached account state')
   const connect=one('[data-project-reconnect]')
   check(connect&&!one('[data-codex-retry]')&&!one('[data-project-edit]'),'Unsafe dispatch before reconnect or missing inline action')
   connect.click();window.stage=9
 }else if(stage===9&&get('modal').open){
   check(get('body').textContent.includes('确认重试原范围'),'Reconnect lost pending scope')
   get('cancel').click();window.stage=10;return 'reconnect-cancelled'
 }else if(stage===10){
   one('[data-project-reconnect]').click();window.stage=11
 }else if(stage===11&&get('modal').open){
   get('ok').click();window.stage=12
 }else if(stage===12&&projectProbeReady){
   check(!activeCodexRun&&one('[data-codex-retry]')?.textContent.includes('确认重试原范围'),'Reconnect unexpectedly dispatched or lost approval')
   window.stage=13;return 'reconnect-complete'
 }else if(stage===13){
   one('[data-codex-retry]').click();window.stage=14
 }else if(stage===14&&!activeCodexRun){
   check(all('[data-project-edit]').length===2,'Original scope did not produce two guarded diffs')
   check(!one('[data-codex-save-selected]'),'A save was armed on reconnect')
   await bridge;return 'pass'
 }
"""
var checking=false
let started=Date()
Timer.scheduledTimer(withTimeInterval:0.08,repeats:true){ timer in
    guard let view=mainWindow.view,!checking else {return}
    precondition(Date().timeIntervalSince(started)<35)
    checking=true
    view.callAsyncJavaScript(scenario,arguments:[:],in:nil,in:.page){result in
        checking=false
        switch result {
        case .failure(let error):fatalError(String(describing:error))
        case .success(let value):
            if let status=value as? String,["no-open-before-consent","no-turn-before-consent","before-save","reconnect-cancelled","reconnect-complete","pass"].contains(status){
                if status=="no-open-before-consent"{precondition(!FileManager.default.fileExists(atPath:base.appendingPathComponent("browser-open").path))}
                if status=="no-turn-before-consent"{
                   precondition(!FileManager.default.fileExists(atPath:base.appendingPathComponent("dispatched").path))
                   try! Data().write(to:base.appendingPathComponent("switch-account"))
                }
                if status=="before-save"{precondition((try! String(contentsOf:base.appendingPathComponent("alpha/zdeep/adapter.js"),encoding:.utf8))=="// REACHABLE_COUPLED original\n")}
                if status=="reconnect-cancelled" || status=="reconnect-complete"{
                   precondition(!FileManager.default.fileExists(atPath:base.appendingPathComponent("dispatched").path))
                   precondition((try! String(contentsOf:base.appendingPathComponent("browser-calls"),encoding:.utf8)) == (status=="reconnect-cancelled" ? "explicit open\n" : "explicit open\nexplicit open\n"))
                }
                try! Data().write(to:base.appendingPathComponent(status))
                if status=="pass"{timer.invalidate();app.terminate(nil)}
            }
        }
    }
}
app.run()
'''
with tempfile.TemporaryDirectory() as td:
    base=Path(td).resolve()
    project=base/'alpha';project.mkdir()
    (project/'app.js').write_text('// EXACT MAIN BODY original\n')
    (project/'zdeep').mkdir()
    (project/'zdeep/adapter.js').write_text('// REACHABLE_COUPLED original\n')
    (project/'settings.yml').write_text('password: PRIVATE_BYTES\n')
    foreign=base/'outside.js';foreign.write_text('PRIVATE_BYTES')
    (project/'evil.js').symlink_to(foreign)
    for i in range(20):(project/f'a{i:02}.js').write_text('export const source = 1\n')
    fake=base/'fake-codex'
    fake.write_text('#!/usr/bin/python3\n'+FAKE.replace('FIXTURE_BASE',repr(str(base))))
    fake.chmod(0o700)
    target=base/'DynamicProjectFixture.app'
    shutil.copytree(APP,target)
    contents=target/'Contents'
    info=plistlib.loads((contents/'Info.plist').read_bytes())
    info['CFBundleIdentifier']='io.github.pbr2002.CodeTrail.OfflineProjectReconnectFixture'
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
    assert all((base/n).exists() for n in ('pass','no-open-before-consent','no-turn-before-consent'))
    assert not (base/'ordinary-execution').exists() and (base/'dispatched').exists()
    assert (project/'app.js').read_text()=='// EXACT MAIN BODY original\n'
    assert (project/'zdeep/adapter.js').read_text()=='// REACHABLE_COUPLED original\n'
    assert foreign.read_text()=='PRIVATE_BYTES'
print('OK: native account drift blocks dispatch; cancel does not open OAuth, explicit reconnect does not run, and manual retry reuses original scope without writing.')
