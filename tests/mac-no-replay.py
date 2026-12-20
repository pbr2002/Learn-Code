"""Native local continuation cards, including Build106 dynamic cutoff replay."""
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
APP=Path(sys.argv[1]).resolve()
CUTOFF=sys.argv[2:]==['dynamic-cutoff']
MOCK=r"""
base=Path(os.environ['LC_CHAT_TEST']).resolve()
HOME=base/'state'
account=lambda _:dict(ready=True,disconnected=False)
coach.models=lambda:[]
codex_account.read_status=lambda:dict(email=None,plan=None,limits={})
def forbidden(*args,**kw):
    (base/'UNEXPECTED-CODEX-CALL').touch()
    raise AssertionError('Replay must not call Codex.')
coach.invoke=forbidden
project_probe.invoke=forbidden
probe_settings=lambda db,q:dict(enabled=False)
real_run=run
def seeded_run(q):
    if q.get('action')=='scan' and q.get('root'):
        project=Path(q['root']).resolve()
        ws=project_id(project)
        with connect() as db:
            existing=db.execute("SELECT 1 FROM codex_threads WHERE workspace=? AND mode='propose'",(ws,)).fetchone()
            if not existing:
                token='a'*32
                approved='继续核对之前批准的任务。有业务不确定就单独标注。'
                prior=dict(status='proposal',question='继续',workflow=dict(id=token,kind='proposal',optimized_prompt=approved),workflowClosed=True)
                files=['app.js','home.vue']
                done=dict(status='done',question='继续未完成项',approvedWorkflow=token,approvedPrompt=approved,
                    files=files,edits=[],pendingFiles=files,snapshots={p:read(project,p)['sha'] for p in files},
                    blockedItems=['缺少 monitor/cache/index.vue 完整源码。','顶部导航缺少 TopNav 的完整源码。','业务口径待确认。'],
                    sourceCoverage=dict(completeFiles=2,truncated=True),reply=dict(answer='已静态核对上述 2 个文件，本轮没有改动。'))
                backstory=[]
                if os.environ.get('LC_CUTOFF')=='1':
                    backstory=[
                        dict(status='done',question='有什么运行错误？',reply=dict(answer=
                             '## 运行错误\n| 高 | `monitor/cache/index.vue` | 请求失败后应关闭加载状态 | 卡住 |')),
                        dict(status='done',question='OK，采取你的建议',edits=[])]
                    done['pendingFiles']=[]
                    done['blockedItems']=['代码范围与业务口径仍待确认。']
                    done['sourceCoverage'].update(projectProbe=True,toolCalls=20,missing=[
                        {'ref':'monitor/cache/index.vue','reason':'已达到本轮项目查询上限。'}])
                    done['reply']['answer']='**历史待办源码定位**\n| 导航 | `components/TopNav/index.vue` |'
                db.execute("INSERT INTO codex_threads VALUES (?,?,?)",(ws,'propose',json.dumps(dict(draft='',turns=[*backstory,prior,*[done]*4]))))
    return real_run(q)
run=seeded_run
"""
DRIVER=r'''
let base=URL(fileURLWithPath:ProcessInfo.processInfo.environment["LC_CHAT_TEST"]!)
let scenario = """
 const cutoff = %CUTOFF%;
 const get=id=>document.getElementById(id),one=s=>document.querySelector(s),all=s=>[...document.querySelectorAll(s)]
 const stage=window.stage||0,check=(x,s)=>{if(!x)throw Error(s)}
 if(typeof busy==='undefined'||busy)return
 if(stage===0){
   if(!document.body.classList.contains('startup-ready'))return
   window.stage=1;get('open').click();return
 }
 if(!get('graph'))return
 if(stage===1){
   if(get('modal').open)get('cancel').click()
   get('modify').click()
   const toggle=one('[data-codex-continue]')
   if(!toggle||toggle.disabled)return
   check(toggle.textContent===(cutoff?'核对未读源码':'继续未完成项'),'Wrong continuation affordance')
   toggle.click();window.stage=2
 }else if(stage===2&&!activeCodexRun){
   const card=all('.codexSourcePlan').at(-1),reply=get('chatTurns').textContent
   check(card?.textContent.includes('monitor/cache/index.vue'),'Missing recovered local file: '+reply)
   check(card?.textContent.includes('TopNav/index.vue')&&card.textContent.includes(cutoff?'优先批量读取':'不会重发'),'No local loop guard or component recovery')
   if(cutoff)check(card.textContent.includes('可提差异')&&reply.includes('请求失败后应关闭加载状态'),'Lost earlier explicitly adopted fix')
   check(!one('[data-codex-continue]')&&!one('[data-scope-probe]')&&!get('probeAccount'),'Stale Continue or special mode toggle still active')
   check(one('[data-workflow-approve]').disabled&&one('[data-enable-probe]'),'Disconnected old scope could execute')
   const n=all('#chatTurns article').length
   get('prompt').value='继续未完成项';send()
   check(all('#chatTurns article').length===n&&get('prompt').value==='','Repeated Continue created another turn or blocked the source card with a duplicate draft')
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
            if let status=value as? String,status=="pass"{
                try! Data().write(to:base.appendingPathComponent(status))
                timer.invalidate();app.terminate(nil)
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
    (source/'components/TopNav').mkdir(parents=True)
    (source/'monitor/cache/index.vue').write_text('<template>Cache</template>\n')
    (source/'components/TopNav/index.vue').write_text('<template>Nav</template>\n')
    (source/'app.js').write_text('export const value=1\n')
    (source/'home.vue').write_text('<template>Home</template>\n')
    target=base/'NoReplayFixture.app'
    shutil.copytree(APP,target)
    contents=target/'Contents'
    info=plistlib.loads((contents/'Info.plist').read_bytes())
    info['CFBundleIdentifier']='io.github.pbr2002.CodeTrail.OfflineNoReplayFixture'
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
                    ('app.run()',DRIVER.replace('%CUTOFF%','true' if CUTOFF else 'false'))]:
        assert swift.count(old)==1,old
        swift=swift.replace(old,new)
    swift_src=base/'main.swift'
    swift_src.write_text(swift)
    binary=contents/'MacOS'/'CodeTrail'
    subprocess.run(['/usr/bin/swiftc',swift_src,'-o',binary],check=True)
    subprocess.run(['/usr/bin/codesign','--force','--sign','-',target],check=True)
    env=dict(os.environ,LC_CHAT_TEST=str(base),LC_CUTOFF='1' if CUTOFF else '0',HOME=str(base))
    subprocess.run([binary],env=env,timeout=38,check=True)
    assert (base/'pass').exists()
    assert not (base/'UNEXPECTED-CODEX-CALL').exists()
print('OK: native '+('dynamic budget cutoff' if CUTOFF else 'fixed zero-diff repeat')+' restores one local source card without dispatch, browser or duplicate Continue.')
