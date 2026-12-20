// Offline end-to-end check: actual packaged desktop HTML and Python/SQLite bridge,
// but no Codex login, model calls, system changes, or access to user projects.
const assert=require('node:assert/strict'),{chromium}=require('playwright')
const fs=require('node:fs'),os=require('node:os'),path=require('node:path'),cp=require('node:child_process')
const {pathToFileURL}=require('node:url')
;(async()=>{
  const tmp=fs.mkdtempSync(path.join(os.tmpdir(),'codex-threads-'))
  const roots=['first','second'].map(name=>path.join(tmp,name))
  const resources=path.resolve(process.env.CT_APP,'Contents/Resources')
  for(const dir of roots){fs.mkdirSync(dir);fs.writeFileSync(path.join(dir,'app.py'),'def greet():\n    return "hi"\n')}
  const b=await chromium.launch({executablePath:process.env.CHROME_BIN,args:['--disable-gpu']})
  try{
    const p=await b.newPage({viewport:{width:1450,height:850}})
    p.setDefaultTimeout(7000)
    let root=roots[0],nextRoot=root,release
    const dispatch=[],errors=[]
    p.on('pageerror',e=>errors.push(e.message))
    const script=[
      'import json,sys,desk','from pathlib import Path','desk.HOME=Path('+JSON.stringify(path.join(tmp,'state'))+')',
      'desk.account=lambda a:dict(ready=True,disconnected=False)',
      'desk.coach.models=lambda:[]',
      'desk.codex_account.read_status=lambda:dict(email=None,plan=None,limits={})',
      'def mock(prompt,payload,schema,*args,**kwargs):\n q=payload["question"]\n prior=" | ".join(v["question"] for v in payload.get("conversation_context",[]))\n if q=="fail me":raise ValueError("模拟超时")\n if "edits" in schema["properties"]:\n  return dict(answer="改代码结果："+q+" "+prior,edits=[dict(name=f["name"],revised=f["text"]+"# local suggestion\\n",notes=[]) for f in payload["files"]])\n return dict(answer="讲解结果："+q+" "+prior,steps=[],example="",check="",follow_up="")',
      'desk.coach.invoke=mock','q=json.load(sys.stdin)',
      'try: print(json.dumps(dict(data=desk.run(q))))\nexcept Exception as e: print(json.dumps(dict(error=str(e))))'
    ].join('\n')
    await p.exposeFunction('bridgeFixture',async q=>{
      if(q.action==='dirty')return '{}'
      dispatch.push(q)
      if(q.action==='choose'){root=nextRoot;q.action='scan'}
      const stamped={...q,root}
      if(q.question==='delayed'&&q.action==='project_propose_auto')await new Promise(resolve=>{release=resolve})
      return cp.execFileSync('/usr/bin/python3',['-E','-s','-B','-c',script],{input:JSON.stringify(stamped),cwd:resources}).toString()
    })
    await p.addInitScript(()=>{window.webkit={messageHandlers:{desk:{postMessage:q=>window.bridgeFixture(q)}}}})
    const ready=()=>p.waitForFunction(()=>!busy)
    const settled=()=>p.waitForFunction(()=>!busy&&!activeCodexRun)
    const noPopup=()=>p.locator('dialog[open]').count().then(n=>assert.equal(n,0))
    async function open(i){
      nextRoot=roots[i];await p.click('#open');await ready()
      if(await p.locator('dialog[open]').count())await p.click('#cancel')
      await p.waitForFunction(()=>Boolean(document.querySelector('#graph')))
    }
    const request=async q=>{await p.fill('#prompt',q);await p.click('#send');await settled()}
    await p.goto(pathToFileURL(path.join(resources,'desk.html')).href);await ready();await open(0)
    await p.fill('#prompt','explain draft')
    await p.click('#modify')
    assert.equal(await p.inputValue('#prompt'),'')
    await p.fill('#prompt','edit draft')
    await p.click('#explain');assert.equal(await p.inputValue('#prompt'),'explain draft')
    await p.click('#modify');assert.equal(await p.inputValue('#prompt'),'edit draft')
    await request('先不用改，给我诊断')
    await noPopup()
    assert.match(await p.innerText('#chatTurns'),/改代码结果：先不用改，给我诊断/)
    assert.match(await p.innerText('#chatTurns'),/未修改任何文件/)
    assert.equal(await p.locator('[data-project-edit]').count(),0)
    await request('please edit')
    assert.deepEqual(dispatch.filter(q=>q.action==='project_propose_auto').at(-1).history.map(x=>x.question),['先不用改，给我诊断'])
    assert.doesNotMatch(fs.readFileSync(path.join(root,'app.py'),'utf8'),/suggestion/)
    await p.click('[data-project-edit]');await ready();await noPopup()
    assert.match(await p.innerText('.codexInlineDiff'),/local suggestion/)
    await p.click('[data-codex-apply]');await ready();await noPopup()
    assert.match(fs.readFileSync(path.join(root,'app.py'),'utf8'),/local suggestion/)
    await request('fail me')
    assert.match(await p.innerText('#chatTurns'),/模拟超时/)
    await p.click('#explain')
    assert.equal(await p.inputValue('#prompt'),'explain draft')
    assert.equal(await p.locator('#chatTurns [data-turn]').count(),0)
    await p.click('#send');await ready()
    assert.match(await p.innerText('#caption'),/确认讲解范围/)
    await p.click('#ok');await settled()
    assert.match(await p.innerText('#chatTurns'),/讲解结果：explain draft/)
    assert.deepEqual(dispatch.find(q=>q.action==='project_ask').history,[])
    await p.click('#modify')
    await p.fill('#prompt','delayed');await p.click('#send')
    await p.waitForSelector('.codexPending')
    for(let i=0;i<30&&!release;i++)await new Promise(r=>setTimeout(r,50))
    assert.equal(typeof release,'function')
    await p.click('#explain');assert.doesNotMatch(await p.innerText('#chatTurns'),/delayed/)
    await open(1)
    await p.click('#modify');assert.equal(await p.locator('#chatTurns [data-turn]').count(),0)
    release();await settled()
    assert.equal(await p.locator('#chatTurns [data-turn]').count(),0)
    await open(0);await p.click('#modify')
    assert.match(await p.innerText('#chatTurns'),/改代码结果：delayed/)
    await p.fill('#prompt','persistent edit draft')
    await p.waitForTimeout(430);await p.evaluate(()=>bridge)
    await p.reload();await ready();await open(0);await p.click('#modify')
    assert.equal(await p.inputValue('#prompt'),'persistent edit draft')
    assert.match(await p.innerText('#chatTurns'),/已保存 · 可在学习记录查看/)
    assert.match(await p.innerText('#chatTurns'),/改代码结果：delayed/)
    assert.equal(await p.locator('[data-project-edit]:enabled').count(),0,'stale proposals must be regenerated after relaunch')
    await p.click('#explain')
    assert.match(await p.innerText('#chatTurns'),/讲解结果：explain draft/)
    assert.doesNotMatch(await p.innerText('#chatTurns'),/please edit|delayed/)
    assert.deepEqual(errors,[])
    console.log('OK: separate drafts, history and request context; read-only, progress, errors, inline review and guarded save; late result routing, project and reload isolation')
  }finally{await b.close();fs.rmSync(tmp,{recursive:true,force:true})}
})().catch(e=>{console.error(e);process.exitCode=1})
