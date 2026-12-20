"""Packaged native same-thread continuation without real Codex calls."""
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
# Compatibility fixture exercises the low-level fixed-source dispatcher;
# the separately tested native default path uses the isolated fake App Server.
probe_settings=lambda db,q:dict(enabled=True)
real_run_action=run
def compatibility_action(q):
    if q.get('action') in ('project_propose_auto','continue_project'):
        q={**q,'chat_workflow_required':False}
    return real_run_action(q)
run=compatibility_action

def invoke(prompt,payload,schema,*args,**kwargs):
    with (base/'calls').open('a') as f:f.write(('continuation' if 'confirmed_continuation' in payload else 'optimize' if 'optimized_prompt' in schema['properties'] else 'first')+'\n')
    if 'optimized_prompt' in schema['properties']:
        return dict(kind='proposal',message='满意吗？',optimized_prompt='只修改 app.py、other.py、omit.py；然后汇报。')
    if 'confirmed_continuation' not in payload:
        row=next(f for f in payload['files'] if f['name']=='app.py')
        return dict(answer='下一步修改 other.py 和 omit.py。',pending_files=['other.py','omit.py'],
                    edits=[dict(name=row['name'],revised='x = 2\n',notes=[])])
    context=payload['confirmed_continuation']
    assert context['applied']==['app.py'] and context['pending']==['other.py','omit.py']
    app=next(f for f in payload['files'] if f['name']=='app.py')
    assert app['text']=='x = 2\n'
    return dict(answer='两份待办建议已合并。',pending_files=[],edits=[dict(name=name,revised='x = 2\n',notes=[]) for name in context['pending']])
coach.invoke=invoke
"""
DRIVER=r'''
let base=URL(fileURLWithPath:ProcessInfo.processInfo.environment["LC_CHAT_TEST"]!)
let scenario = """
 const get=id=>document.getElementById(id),one=s=>document.querySelector(s),all=s=>Array.from(document.querySelectorAll(s))
 const stage=window.stage||0, check=(x,s)=>{if(!x)throw Error(s)}
 const question=text=>{get('prompt').value=text;get('prompt').dispatchEvent(new Event('input'));get('send').click()}
 const has=text=>get('chatTurns').textContent.includes(text)
 if(typeof busy==='undefined'||busy)return
 if(stage===0){
   if(!document.body.classList.contains('startup-ready'))return
   window.stage=1;get('open').click();return
 }
 if(!get('graph'))return
 if(get('modal').open)get('cancel').click()
 if(window.reopen){
   const thread=codexThread()
   check(mode==='propose'&&has('两份待办建议已合并。')&&thread.turns.at(-1).edits.filter(r=>r.applied).length===2,'Batch history did not survive restart')
   return 'reopen-pass'
 }
 if(stage===1){
   get('modify').click();question('调整这三个文件');window.stage=2
 }else if(stage===2&&!activeCodexRun){
   check(one('[data-workflow-approve]'),'Missing initial approval')
   one('[data-workflow-preview]').click();window.stage=3
 }else if(stage===3&&!activeCodexRun){
   check(all('[data-project-edit]').length===1,'Expected exactly one initial suggestion')
   one('[data-project-edit]').click();window.stage=4
 }else if(stage===4){
   const apply=one('[data-codex-apply]')
   if(!apply||apply.disabled)return
   apply.click();window.stage=5
 }else if(stage===5){
   if(!has('已保存 app.py'))return
   await bridge
   const next=one('[data-codex-continue]')
   check(next&&!next.disabled,'No continue affordance for known pending work')
   next.click();window.stage=6
 }else if(stage===6&&!activeCodexRun){
   check(has('两份待办建议已合并。')&&!one('[data-workflow-approve]'),'Continuation did not reuse the previous plan: '+get('chatTurns').textContent)
   check(codexThread().turns.at(-1).edits.every(e=>!e.applied),'Wrote before confirmation')
   const batch=[...document.querySelectorAll('[data-codex-preview-selected]')].at(-1)
   check(batch&&!batch.disabled&&batch.textContent.includes('2'),'Continuation files not selected in one combined preview')
   batch.click();window.stage=7
 }else if(stage===7){
   const save=one('[data-codex-save-selected]')
   if(!save||save.disabled)return
   const panel=one('[aria-label="所选文件修改预览"]')
   check(panel.textContent.includes('other.py')&&panel.textContent.includes('omit.py')&&!panel.textContent.includes('app.py'),
       'Already saved file reappeared in pending preview')
   window.stage=8;return 'before-confirmation'
 }else if(stage===8){
   one('[data-codex-save-selected]').click();window.stage=9
 }else if(stage===9){
   check(has('已保存：other.py、omit.py')&&has('未运行组合测试'),'Incorrect real save/test status')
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
            if let status=value as? String,["before-confirmation","pass","reopen-pass"].contains(status){
                if status=="before-confirmation" {
                    let file=base.appendingPathComponent("alpha/other.py")
                    precondition((try! String(contentsOf:file,encoding:.utf8))=="x = 1\n")
                }
                try! Data().write(to:base.appendingPathComponent(status))
                if status=="pass" || status=="reopen-pass" {timer.invalidate();app.terminate(nil)}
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
    target=base/'ContinuationFixture.app'
    shutil.copytree(APP,target)
    contents=target/'Contents'
    info=plistlib.loads((contents/'Info.plist').read_bytes())
    info['CFBundleIdentifier']='io.github.pbr2002.CodeTrail.OfflineContinuationFixture'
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
    assert (base/'before-confirmation').exists() and (base/'pass').exists()
    assert (base/'calls').read_text()=='optimize\nfirst\ncontinuation\n'
    for name in ('app.py','other.py','omit.py'):assert (source/name).read_text()=='x = 2\n'
    subprocess.run([binary],env=dict(env,LC_CHAT_REOPEN='1'),timeout=38,check=True)
    assert (base/'reopen-pass').exists()
print('OK: native continuation reuses verified plan and disk save once, consolidates two files, writes only on confirmation, and reopens history.')
