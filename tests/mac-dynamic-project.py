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
AUTO='--auto' in sys.argv[2:]
STALE='--auto-stale' in sys.argv[2:]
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
        reply(account=dict(type='chatgpt',email='fixture@example.invalid') if not dedicated or (base/'signed-in').exists() else None)
    elif method=='account/login/start':
        assert dedicated and not dynamic
        reply(authUrl='https://auth.openai.com/oauth/authorize?stub=1',loginId='mock-sign-in')
        for _ in range(200):
            if (base/'browser-open').exists():break
            time.sleep(.025)
        assert (base/'browser-open').exists()
        (base/'signed-in').touch()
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
        if (base/'external-editor').exists():
            (base/'alpha/app.js').write_text('// external editor new bytes\n')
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
   const result=get('chatTurns').textContent
   const changes=all('[data-project-edit]')
   check(changes.length===2&&changes.some(row=>row.title.includes('zdeep/adapter.js')),'No discovered file in combined suggestions: '+result)
   check(result.includes('2 个完整文件')&&result.includes('按需查阅')&&result.includes('没有运行项目构建或测试')&&result.includes('缺少业务边界'),'Incorrect read/test/blocker state')
   check(all('[data-activity="project_search"]').length===1&&all('[data-activity="project_read"]').length>=1,'Missing actual tool stages')
   for(const checkBox of all('[data-codex-pick-edit]'))checkBox.click()
   one('[data-codex-preview-selected]').click();window.stage=9
 }else if(stage===9){
   const save=one('[data-codex-save-selected]')
   if(!save||save.disabled)return
   const panel=one('[aria-label="所选文件修改预览"]')
   check(panel.textContent.includes('zdeep/adapter.js')&&panel.textContent.includes('app.js'),'Batch review missing new path')
   window.stage=10;return 'before-save'
 }else if(stage===10){
   one('[data-codex-save-selected]').click();window.stage=11
 }else if(stage===11){
   check(get('chatTurns').textContent.includes('已保存：app.js、zdeep/adapter.js'),'Batch save not confirmed')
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
            if let status=value as? String,["no-open-before-consent","no-turn-before-consent","before-save","pass"].contains(status){
                if status=="no-open-before-consent"{precondition(!FileManager.default.fileExists(atPath:base.appendingPathComponent("browser-open").path))}
                if status=="no-turn-before-consent"{precondition(!FileManager.default.fileExists(atPath:base.appendingPathComponent("dispatched").path))}
                if status=="before-save"{precondition((try! String(contentsOf:base.appendingPathComponent("alpha/zdeep/adapter.js"),encoding:.utf8))=="// REACHABLE_COUPLED original\n")}
                try! Data().write(to:base.appendingPathComponent(status))
                if status=="pass"{timer.invalidate();app.terminate(nil)}
            }
        }
    }
}
app.run()
'''
if AUTO:
    after=DRIVER.index("   for(const checkBox of all('[data-codex-pick-edit]'))")
    done=DRIVER.index('\n }\n'+chr(34)*3,after)
    DRIVER=DRIVER[:after]+r'''   check(!one('[data-codex-save-selected]')&&one('[data-codex-undo-batch]')&&
         all('.codexEditChip').every(row=>row.textContent==='已保存')&&result.includes('未运行测试'),
         'Expected both files automatically saved with receipts; got '+result)
   window.stage=9;return 'automatic-write'
 }else if(stage===9){
   one('[data-project-edit]').click();window.stage=10
 }else if(stage===10){
   const archive=one('[aria-label="对话中的改动记录"]')
   if(!archive?.textContent.includes('EXACT MAIN BODY NEW'))return
   check(archive.textContent.includes('未运行测试'),'No honest test status')
   one('[data-codex-close-record]').click()
   one('[data-codex-undo-batch]').click();window.stage=11
 }else if(stage===11){
   check(all('.codexEditChip').every(row=>row.textContent==='已撤销')&&!one('[data-codex-undo-batch]')&&
         get('chatTurns').textContent.includes('已撤销本次对 2 个文件')&&!one('[data-codex-save-selected]'),
         'Undo or restored history not correctly represented')
   await bridge;return 'pass' '''+DRIVER[done:]
    DRIVER=DRIVER.replace("one('[data-workflow-preview]').click();window.stage=8",
                         "check(one('[data-workflow-approve]').textContent.includes('自动保存')&&one('[data-workflow-preview]'),'Missing clear local save consent or manual alternative');one('[data-workflow-approve]').click();window.stage=8")
    DRIVER=DRIVER.replace('"before-save","pass"','"automatic-write","pass"')
    DRIVER=DRIVER.replace('if status=="before-save"{precondition((try! String(contentsOf:base.appendingPathComponent("alpha/zdeep/adapter.js"),encoding:.utf8))=="// REACHABLE_COUPLED original\\n")}',
                          'if status=="automatic-write"{precondition((try! String(contentsOf:base.appendingPathComponent("alpha/zdeep/adapter.js"),encoding:.utf8))=="// REACHABLE_COUPLED NEW\\n")}')
if STALE:
    after=DRIVER.index("   for(const checkBox of all('[data-codex-pick-edit]'))")
    done=DRIVER.index('\n }\n'+chr(34)*3,after)
    DRIVER=DRIVER[:after]+'''   check(result.includes('未自动保存任何文件')&&!one('[data-codex-undo-batch]')&&
         all('.codexEditChip').every(row=>row.textContent==='查看差异'),'External edit did not hold whole batch: '+result)
   await bridge;return 'pass' '''+DRIVER[done:]
    DRIVER=DRIVER.replace("one('[data-workflow-preview]').click();window.stage=8",
                         "one('[data-workflow-approve]').click();window.stage=8")
with tempfile.TemporaryDirectory() as td:
    base=Path(td).resolve()
    project=base/'alpha';project.mkdir()
    if STALE:(base/'external-editor').touch()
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
    info['CFBundleIdentifier']='io.github.pbr2002.CodeTrail.OfflineDynamicProjectFixture'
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
    if not STALE:assert (base/('automatic-write' if AUTO else 'before-save')).exists()
    assert not (base/'ordinary-execution').exists()
    assert (project/'app.js').read_text()==('// external editor new bytes\n' if STALE else '// EXACT MAIN BODY original\n' if AUTO else '// EXACT MAIN BODY NEW\n')
    assert (project/'zdeep/adapter.js').read_text()==('// REACHABLE_COUPLED original\n' if AUTO or STALE else '// REACHABLE_COUPLED NEW\n')
    assert foreign.read_text()=='PRIVATE_BYTES'
print('OK: native app preserves external disk bytes and holds the whole batch on a stale source.' if STALE else 'OK: native initial Change scope consent directly saves two eligible files; chat receipt is readable and guarded undo restores original bytes.' if AUTO else 'OK: native isolated dynamic List/Search/Read discovers a new project file, protected inputs denied, exact opt-in before dispatch, and the manual-only option writes only on later approval.')
