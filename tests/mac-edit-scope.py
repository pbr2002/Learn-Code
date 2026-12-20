"""Native Codex approval card: only checked full sources cross the mock boundary."""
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
    if 'optimized_prompt' in schema['properties']:
        assert 'files' not in payload and 'snippet' not in payload
        return dict(kind='proposal',message='确认编辑范围。',optimized_prompt='仅限 monitor/cache/index.vue、modal.js、settings.yml。')
    assert payload['approved_prompt'].startswith('仅限')
    assert payload['files']==[dict(name='monitor/cache/index.vue',text='<template><div>FULL CACHE</div></template>\n')]
    coverage=payload['source_coverage']
    assert coverage['completeFiles']==1
    assert {x['ref'] for x in coverage['missing']}=={'settings.yml','modal.js'}
    (base/'dispatched').write_text('one')
    return dict(answer='只修改具备条件的部分。',edits=[dict(name='monitor/cache/index.vue',notes=[],
        revised='<template><div>PROPOSED CACHE</div></template>\n')],pending_files=[],blocked_items=['缓存 TTL 业务规则未确认，不改 TTL。'])
coach.invoke=invoke
"""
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
 if(get('modal').open)get('cancel').click()
 if(stage===1){
   get('modify').click()
   get('prompt').value='审核 cache、modal.js、settings.yml';get('prompt').dispatchEvent(new Event('input'));get('send').click();window.stage=2
 }else if(stage===2&&!activeCodexRun){
   const picker=one('.codexSourcePlan')
   const checks=all('[data-source-choice]')
   check(picker?.open&&checks.length===2,'No pre-disclosure full source card')
   check(picker.textContent.includes('monitor/cache/index.vue')&&picker.textContent.includes('可能含敏感信息'),'Missing full path or exclusion fact')
   check(!picker.textContent.includes('FULL CACHE'),'Summary leaked body into chat')
   for(const option of checks)option.click()
   check(one('[data-workflow-approve]').disabled,'Empty source set could be approved')
   checks.find(input=>input.getAttribute('aria-label').includes('monitor/cache/index.vue')).click()
   check(!one('[data-workflow-approve]').disabled,'Single confirmed file cannot be sent')
   window.stage=3;return 'before-dispatch'
 }else if(stage===3){
   one('[data-workflow-approve]').click();window.stage=4
 }else if(stage===4&&!activeCodexRun){
   const coverage=one('.codexSourceCoverage')
   const diff=one('[data-project-edit]')
   check(coverage?.textContent.includes('1 个完整文件')&&coverage.textContent.includes('缓存 TTL 业务规则未确认'),'Missing result coverage and focused unresolved rule')
   check(diff&&diff.title.includes('monitor/cache/index.vue')&&!one('[data-codex-apply]'),'Unapproved change unexpectedly written or missing preview')
   diff.click();window.stage=5
 }else if(stage===5){
   if(!one('[data-codex-apply]'))return
   check(one('.codexInlineDiff').textContent.includes('PROPOSED CACHE'),'Complete-file patch was not available to review')
   await bridge;return 'pass'
 }
"""
var checking=false
let started=Date()
Timer.scheduledTimer(withTimeInterval:0.08,repeats:true){ timer in
    guard let view=mainWindow.view,!checking else {return}
    precondition(Date().timeIntervalSince(started)<30)
    checking=true
    view.callAsyncJavaScript(scenario,arguments:[:],in:nil,in:.page){result in
        checking=false
        switch result {
        case .failure(let error):fatalError(String(describing:error))
        case .success(let value):
            if let status=value as? String,["before-dispatch","pass"].contains(status){
                if status=="before-dispatch"{precondition(!FileManager.default.fileExists(atPath:base.appendingPathComponent("dispatched").path))}
                try! Data().write(to:base.appendingPathComponent(status))
                if status=="pass"{timer.invalidate();app.terminate(nil)}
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
    (source/'monitor/cache').mkdir(parents=True)
    (source/'monitor/cache/index.vue').write_text('<template><div>FULL CACHE</div></template>\n')
    (source/'modal.js').write_text('export const modal = 1\n')
    (source/'settings.yml').write_text('password: DEMO\n')
    target=base/'SourceCardFixture.app'
    shutil.copytree(APP,target)
    contents=target/'Contents'
    info=plistlib.loads((contents/'Info.plist').read_bytes())
    info['CFBundleIdentifier']='io.github.pbr2002.CodeTrail.OfflineSourceCardFixture'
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
    assert (base/'before-dispatch').exists() and (base/'pass').exists()
    assert (base/'dispatched').read_text()=='one'
    assert (source/'monitor/cache/index.vue').read_text()=='<template><div>FULL CACHE</div></template>\n'
    assert (source/'modal.js').read_text()=='export const modal = 1\n'
print('OK: native disclosure before execution, only checked full file sent, protected source blocked, honest coverage, no project writes.')
