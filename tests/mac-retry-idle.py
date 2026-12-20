"""Native retry availability on warm project open, local busy gate, and explicit consent."""
import json,os,sys
from pathlib import Path
import plistlib,shutil,subprocess,tempfile
ROOT=Path(__file__).resolve().parents[1]
APP=Path(sys.argv[1]).resolve()
MOCK=r"""
base=Path(os.environ['LC_RETRY_IDLE']).resolve()
HOME=base/'state'
account=lambda _:dict(ready=True,disconnected=False)
coach.models=lambda:[]
codex_account.read_status=lambda:dict(email=None,plan=None,limits={})
probe_settings=lambda db,q:dict(enabled=True)
def forbidden(*a,**kw):
    (base/'unexpected').touch()
    raise AssertionError('No model call should run.')
coach.invoke=forbidden
project_probe.invoke=forbidden
project_persistent.invoke=forbidden
real_run=run
def fixture_run(q):
    if q.get('action')=='read' and q.get('auditSlowRead') is True:
        (base/'read-entered').touch()
        time.sleep(.50)
    if q.get('action')=='scan':
        root=Path(q['root']).resolve(); w=project_id(root)
        tok='b'*32
        attempt='c'*32
        prompt='继续已授权的合成测试任务。'
        with connect() as db:
            if not db.execute("select 1 from codex_threads where workspace=? and mode='propose'",(w,)).fetchone():
                turns=[dict(question='无关早期对话',status='done',reply={'answer':'合成无关对话。'}) for _ in range(23)]
                turns += [dict(status='proposal',question='继续未完成项',workflow=dict(id=tok,kind='proposal',optimized_prompt=prompt),workflowClosed=True),
                          dict(status='error',question='满意，执行',approvedWorkflow=tok,approvedPrompt=prompt,attempt=attempt,
                              message='已到 Learn Code 的 3 分钟等待上限：Codex 已开始，但还没有返回完整结果。没有写入任何文件。可以重试。',
                              lastPhase='Codex 正在读取请求的完整源码',retry=dict(type='execute',selection={}),activity=['preparing','running','project_read']),
                          dict(status='error',question='继续',attempt='d'*32,retry=dict(type='continue',selection={}),
                               message='当前对话没有可以安全接续的计划。请说明要继续的那一步。')]
                db.execute("insert into codex_threads values (?,?,?)",(w,'propose',json.dumps(dict(draft='',turns=turns),ensure_ascii=False)))
                db.execute("insert into codex_prompt_workflows values (?,?,?,?,1)",(w,'propose',tok,json.dumps(dict(prompt=prompt,requirements=[prompt],execution_key=attempt))))
                db.execute("insert into preferences values (?,?)",('codex_mode:'+w,'propose'))
    return real_run(q)
run=fixture_run
"""
DRIVER=r'''
let base=URL(fileURLWithPath:ProcessInfo.processInfo.environment["LC_RETRY_IDLE"]!)
let js="""
 const get=id=>document.getElementById(id),one=s=>document.querySelector(s),all=s=>[...document.querySelectorAll(s)]
 const stage=window.stage||0
 const check=(t,m)=>{if(!t)throw Error(m)}
 if(typeof busy==='undefined'||busy&&![2,4].includes(stage))return
 if(window.auditReopen){
   if(stage===0&&document.body.classList.contains('startup-ready')){window.stage=1;get('open').click()}
   else if(stage===1&&get('graph')&&get('chatTurns').textContent.includes('等待核对的合成任务')){
     if(get('modal').open)get('cancel').click()
     check(get('chatTurns').textContent.includes('重新打开后还不能核对'), 'Reopen advertised replay after an uncertain persistent dispatch')
     check(!one('[data-codex-retry]')&&!activeCodexRun,'Unverified persistent task exposed Retry or launched automatically')
     check(one('#chatTurns article:last-child .codexTraceLabel')?.textContent==='上一轮的最终结果尚未确认','Native restart lost the true uncertain-dispatch status')
     return 'reopen-pass'
   }
   return
 }
 if(stage===0){
   if(!document.body.classList.contains('startup-ready'))return
   get('desk').style.setProperty('--codex-width','390px')
   window.stage=1;get('open').click();return
 }
 if(stage===1){
   if(!get('graph')||!one('[data-codex-retry]'))return
   if(get('modal').open)get('cancel').click()
   check(mode==='propose'&&!activeCodexRun&&get('chatTurns').textContent.includes('这句「继续」没有发给 Codex'),'Warm reopen did not reproduce RuoYi shape')
   const retry=one('[data-codex-retry]')
   check(!busy&&!retry.disabled,'Warm project reopen left retry disabled')
   check(get('assistant').getBoundingClientRect().width===390,'Actual pane width was not 390 px')
   const draft=get('prompt')
   draft.value='那咋办';draft.dispatchEvent(new Event('input'))
   draft.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true,cancelable:true}))
   window.stage=7;return
 }
 if(stage===7){
   if(activeCodexRun)return
   check(get('chatTurns').textContent.includes('本机建议'),'Advisory did not complete locally')
   const retry=one('[data-codex-retry]')
   check(retry&&!retry.disabled,'Short local advice hid the original timeout retry')
   task(()=>api('read',{name:'sample.py',auditSlowRead:true}),'正在本地读取…')
   check(busy&&retry.disabled,'Retry was not safely blocked during local work')
   retry.click()
   check(!one('[data-codex-retry-confirm]')&&!activeCodexRun,'Disabled button produced consent or ran a model')
   window.stage=2;return 'busy-observed'
 }
 if(stage===2){
   const retry=one('[data-codex-retry]')
   if(busy){check(retry.disabled,'Retry re-enabled before the local file read ended');return}
   check(!retry.disabled,'Retry stayed disabled after the local file read')
   retry.click()
   const c=one('[data-codex-retry-confirm]')
   check(c?.textContent==='确认重试'&&!c.disabled&&!activeCodexRun,'First retry click must only open explicit confirmation')
   task(()=>api('read',{name:'sample.py',auditSlowRead:true}),'正在本地读取…')
   check(busy&&c.disabled,'Armed retry confirm was not disabled during local work')
   c.click()
   check(!activeCodexRun,'Disabled Confirm unexpectedly dispatched')
   window.stage=4;return 'confirm-busy-observed'
 }
 if(stage===4){
   const c=one('[data-codex-retry-confirm]')
   if(busy){check(c.disabled,'Armed Confirm re-enabled before busy ended');return}
   check(!c.disabled,'Armed Confirm stayed disabled after busy ended')
   one('[data-codex-retry-cancel]').click()
   check(!one('[data-codex-retry-confirm]')&&!activeCodexRun&&!one('[data-codex-retry]').disabled,'Cancel did not return to available retry')
   const thread=codexThread()
   thread.turns.push({question:'等待核对的合成任务',status:'working',persistentRun:true,
                      retry:{type:'execute',selection:{}},attempt:'e'.repeat(32)})
   saveCodexThread(mode,project.workspace,thread);await bridge
   window.stage=5;return 'pass'
 }
"""
var checking=false
let started=Date()
Timer.scheduledTimer(withTimeInterval:0.08,repeats:true){ timer in
    guard let view=mainWindow.view,!checking else{return}
    precondition(Date().timeIntervalSince(started)<35)
    checking=true
    let restart=ProcessInfo.processInfo.environment["LC_RETRY_REOPEN"] != nil
    view.callAsyncJavaScript((restart ? "window.auditReopen=true;\n" : "")+js,arguments:[:],in:nil,in:.page){result in
        checking=false
        switch result{
        case .failure(let error):fatalError(String(describing:error))
        case .success(let value):
            if let status=value as? String{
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
 project=base/'sample';project.mkdir()
 (project/'sample.py').write_text('value = 1\n')
 app=base/'RetryIdleFixture.app'
 shutil.copytree(APP,app)
 c=app/'Contents'
 info=plistlib.loads((c/'Info.plist').read_bytes())
 assert int(info['CFBundleVersion'])>=111
 info['CFBundleIdentifier']='io.github.pbr2002.CodeTrail.OfflineRetryIdleFixture'
 (c/'Info.plist').write_bytes(plistlib.dumps(info))
 desk=c/'Resources'/'desk.py'
 code=desk.read_text()
 cut=code.index("if __name__=='__main__':")
 desk.write_text(code[:cut]+MOCK+code[cut:])
 swift=(ROOT/'desktop/main.swift').read_text()
 a=swift.index('            let chooser=NSOpenPanel()')
 b=swift.index('            candidate=chosen',a)
 swift=swift[:a]+'            let chosen=base.appendingPathComponent("sample")\n'+swift[b:]
 for old,new in [('window.makeKeyAndOrderFront(nil)','window.orderOut(nil)'),
                 ('NSApp.activate(ignoringOtherApps:true)',''),
                 ('app.setActivationPolicy(.regular)','app.setActivationPolicy(.accessory)'),
                 ('app.run()',DRIVER)]:
    assert swift.count(old)==1,old
    swift=swift.replace(old,new)
 src=base/'main.swift';src.write_text(swift)
 exe=c/'MacOS'/'CodeTrail'
 subprocess.run(['/usr/bin/swiftc',src,'-o',exe],check=True)
 subprocess.run(['/usr/bin/codesign','--force','--sign','-',app],check=True)
 env={**os.environ,'HOME':str(base),'LC_RETRY_IDLE':str(base)}
 subprocess.run([exe],env=env,check=True,timeout=40)
 subprocess.run([exe],env={**env,'LC_RETRY_REOPEN':'1'},check=True,timeout=40)
 assert all((base/name).exists() for name in ('busy-observed','confirm-busy-observed','read-entered','pass','reopen-pass'))
 assert not (base/'unexpected').exists()
 assert (project/'sample.py').read_text()=='value = 1\n'
print('OK: 390 px warm reopen and local advice preserve legacy Retry; local work gates controls; uncertain persistent reopen never offers replay or dispatches.')
