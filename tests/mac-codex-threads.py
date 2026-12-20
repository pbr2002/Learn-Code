"""Offline WKWebView test of a delayed edit, switching projects, and guarded inline review."""
import os
from pathlib import Path
import plistlib
import shutil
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
def invoke(_prompt,payload,schema,*args,**kwargs):
    assert 'edits' in schema['properties']
    if payload['question']==' delayed ':raise AssertionError('not trimmed')
    if payload['question']=='delay me':
        (base/'started').touch()
        for _ in range(160):
            if (base/'release').exists():break
            time.sleep(.04)
    return dict(answer='Native answer: '+payload['question'],edits=[dict(name=f['name'],revised=f['text']+'# reviewed\n',notes=[]) for f in payload['files']])
coach.invoke=invoke
'''
DRIVER = r'''
let base=URL(fileURLWithPath:ProcessInfo.processInfo.environment["LC_CHAT_TEST"]!)
var picks=0
let scenario = """
 const get=id=>document.getElementById(id)
 const fill=text=>{get('prompt').value=text;get('prompt').dispatchEvent(new Event('input'))}
 const clean=()=>{if(document.querySelector('dialog[open]'))throw Error('Unexpected popup')}
 const stage=window.testStage||0
 if(typeof busy==="undefined"||busy)return
 if(stage===0){
   if(!document.body.classList.contains('startup-ready'))return
   window.testStage=1;get('open').click()
 }else if(stage===1){
   if(!get('graph'))return
   if(get('modal').open)get('cancel').click()
   get('modify').click();fill('delay me');get('send').click()
   window.testStage=2
 }else if(stage===2){
   if(!activeCodexRun||!document.querySelector('.codexPending'))return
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
   if(!get('chatTurns').textContent.includes('Native answer: delay me'))throw Error('Missing original result')
   clean()
   document.querySelector('[data-project-edit]').click();window.testStage=6
 }else if(stage===6){
   clean()
   if(!document.querySelector('.codexInlineDiff')?.textContent.includes('# reviewed'))throw Error('Missing inline diff')
   document.querySelector('[data-codex-apply]').click();window.testStage=7
 }else if(stage===7){
   clean()
   if(!get('chatTurns').textContent.includes('已保存'))throw Error('Missing applied result')
   return 'pass'
 }
"""
var checking=false
let started=Date()
Timer.scheduledTimer(withTimeInterval:0.1,repeats:true){ timer in
    guard let view=mainWindow.view,!checking else {return}
    precondition(Date().timeIntervalSince(started)<21)
    checking=true
    view.callAsyncJavaScript(scenario,arguments:[:],in:nil,in:.page){result in
        checking=false
        switch result {
        case .failure(let error):fatalError(String(describing:error))
        case .success(let value):
            if value as? String=="release" {
                try! Data().write(to:base.appendingPathComponent("release"))
            }
            if value as? String=="pass" {
                try! Data().write(to:base.appendingPathComponent("pass"))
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
    subprocess.run([binary],env=dict(os.environ,LC_CHAT_TEST=str(base),HOME=str(base)),timeout=27,check=True)
    assert (base/'pass').exists() and (base/'started').exists()
    assert '# reviewed' in (base/'alpha'/'app.py').read_text()
    assert '# reviewed' not in (base/'beta'/'app.py').read_text()
print('OK: packaged native bridge keeps in-flight edits bound to the original project, no result / review popup, and writes only after inline confirmation.')
