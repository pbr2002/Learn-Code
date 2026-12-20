// Validated Codex maps. Only numeric geometry and palette constants enter the SVG.
// Names and code are always rendered as text.
let disposeMap=null,mapBookmark=null,previewMapFile=null,saveMapPosition=null,mapSourceRatio=38,mapStudyRatio=40
let mapPaneState=new Set(),mapPaneStateLoaded=false
const mapPaneLabels={files:'文件目录',graph:'导图',source:'源码',codex:'Codex'}
async function readMapFilesPreference(){
  if(mapPaneStateLoaded)return
  try{
    const {collapsed}=await api('get_map_panes')
    mapPaneState=new Set(collapsed)
    mapPaneStateLoaded=true
  }catch{/* The default layout remains usable without local settings. */}
}
function drawGraph(data,projectData,coverageActions){
  const {files,symbols}=buildIndex(data.files)
  const byPath=new Map(files.map(f=>[f.path,f]))
  const snapshot=data.atlas.snapshot
  const previousSources=snapshot?new Map(Object.entries(snapshot.manifest)):null
  const moved=new Set()
  const canJump=name=>!moved.has(name)&&(!snapshot||!!previousSources.get(name)&&previousSources.get(name)===byPath.get(name)?.sha)
  const mapRevision=snapshot?.revision||data.atlas.revision
  const jsCache=new Map(),jsImpactCache=new Map()
  function indexedJS(file){
    if(!jsCache.has(file.path))jsCache.set(file.path,javascriptFlow(file))
    return jsCache.get(file.path)
  }
  const palette={source:'#3164c4',entry:'#097761',test:'#8960ba',config:'#ad6216',doc:'#087d78',other:'#636976',root:'#202532',warn:'#b6433e'}
  const classIcons={
    search:'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0M15 15l6 6',
    folder:'M3 6h7l2 2h9v12H3zM3 10h18',
    source:'M7 6l-5 6 5 6m10-12 5 6-5 6M14 3l-4 18',
    test:'M9 3h6m-5 0v7l-6 9q-1 2 2 2h12q3 0 2-2l-6-9V3M8 14h8',
    config:'M3 8h6m4 0h8M3 16h11m4 0h3M9 5v6m8 2v6',
    doc:'M5 3h10l4 4v14H5zM9 11h6m-6 5h6',
    entry:'M6 4l13 8-13 8z',other:'M4 4h16v16H4z',
    root:'M3 5h7l2 3h9v12H3zM3 10h18',
    panel:'M3 4h18v16H3zM9 4v16',
    closePanel:'M3 4h18v16H3zM9 4v16m8-11l-3 3 3 3',
    graph:'M4 12h6m0 0V6h5m-5 6v6h5M15 3h6v6h-6zM15 15h6v6h-6z',
    chevron:'M7 10l5 5 5-5',
    chat:'M3 4h18v16H3zM15 4v16',
    regenerate:'M12 3l1.6 4.4L18 9l-4.4 1.6L12 15l-1.6-4.4L6 9l4.4-1.6L12 3zm6 10l.8 2.2 2.2.8-2.2.8L18 19l-.8-2.2-2.2-.8 2.2-.8L18 13z',
    fit:'M4 8V5h3m10 0h3v3m0 8v3h-3M7 19H4v-3M9 9h6v6H9z'
  }
  const cover=data.coverage
  const failed=files.filter(f=>f.parseFailed)
  const mark=k=>'<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="'+classIcons[k]+'"/></svg>'
  const entries=runEntries(files,symbols)
  const foundWorkflow=data.atlas.plan?projectWorkflow(files,entries):[]
  const workflow=foundWorkflow.every(s=>canJump(s.file))?foundWorkflow:[]
  const knowledge=mapKnowledge(data,symbols,entries,indexedJS)
  data.report=knowledge.report
  const unfinished=new Set((data.atlas.analysisFailures||[]).map(f=>f.path)).size
  const partial=knowledge.indexed<cover.candidateCount||cover.more||cover.offset||cover.scanLimited||
    (data.atlas.plan&&data.atlas.plan.files<knowledge.indexed)
  const indexSummary='已索引 '+knowledge.indexed+' / '+cover.candidateCount+' 份源码'
  const issues=[
    partial?'部分覆盖'+(data.atlas.plan?' · 主路线可读':''):'',
    unfinished?unfinished+' 份导图分析待重试':'',
    failed.length?failed.length+' 份解析失败':'',
    data.atlas.refreshNeeded?'已更新单文件索引，现有导图尚未更新':'',
  ].filter(Boolean)
  const box=$('graph')
  const control=(id,title,content,classes='')=>'<button id="'+id+'"'+(classes?' class="'+classes+'"':'')+' aria-label="'+title+'" title="'+title+'">'+content+'</button>'
  const tool=(id,title,k,label='')=>control(id,title,mark(k)+(label?'<span class="mapToolLabel">'+label+'</span>':''),'mapTool')
  box.innerHTML='<div class="mapBar"><div class="mapNav">'+
    '<div class="mapViews" role="group" aria-label="导图主视图">'+
    control('features','功能架构','功能架构')+control('atlasRoute','学习路线','学习路线')+
    '</div></div><div class="mapTools" role="group" aria-label="导图工具">'+
    '<div class="mapToolGroup" role="group" aria-label="查找与面板">'+
    tool('atlasSearch','搜索文件、函数和功能','search')+'</div>'+
    (coverageActions.regenerate?'<div class="mapToolGroup" role="group" aria-label="更新导图">'+
      tool('regenerateMap',snapshot?'更新项目导图':'重新生成项目导图','regenerate',snapshot?'更新导图':'重新生成')+'</div>':'')+
    '</div></div>'+
    '<div class="mapSub"><details id="mapProjectMenu"><summary id="mapProjectSummary" aria-label="项目菜单" title="项目菜单">'+
    '<span id="mapName"></span>'+mark('chevron')+'</summary><div class="mapProjectActions">'+
    control('reloadMap','重新扫描本地源码',icon('refresh')+'<span>重新扫描</span><small>仅本机，不调用 Codex</small>')+
    control('mapCoverage','索引详情与分析范围','<span>索引详情与分析范围</span><small>'+esc(indexSummary)+'</small>')+
    '</div></details><small id="mapInfo"></small>'+
    '<span id="coverageSource"'+(!cover.scope&&!cover.only?' hidden':'')+'>'+esc(cover.only?base(cover.only):cover.scope||'整个项目')+'</span></div>'+
    (issues.length?'<div id="coverageStatus"><span>'+esc(issues.join(' · '))+'</span>'+
      control('mapCoverageIssue','查看索引详情和诊断','查看详情')+'</div>':'')+
    (snapshot?'<div id="mapSnapshot"><b>正在查看上次导图</b><span>本机源码已变化，未自动更新。</span>'+
      control('mapChanges','查看源码变动','查看变动（'+(snapshot.changed.length+snapshot.added.length+snapshot.missing.length)+'）')+'</div>':'')+
    '<div id="mapSourceChanged" role="status" hidden>源码已变化，旧位置暂停跳转。可在项目菜单重新扫描。</div>'+
    (coverageActions.needsPlan?'<div id="mapJob" hidden></div>':'')+
    '<div id="mapStage" tabindex="0" aria-label="图形画布，可拖动，用加减键缩放，按 0 适应窗口"><div id="mapWorld"></div>'+
    '<div class="mapZoom">'+control('zoomOut','缩小','−')+control('zoomLabel','恢复原始大小','100%')+control('zoomIn','放大','+')+control('fitMap','适应窗口',mark('fit'))+'</div></div>'+
    '<section id="mapImpactLayer" aria-label="导图改动影响" hidden></section>'
  const stage=$('mapStage'),world=$('mapWorld'),details=$('mapDetails'),impactLayer=$('mapImpactLayer')
  let activeImpact=null
  $('atlasSearch').hidden=!knowledge.groups.size
  const projectMenu=$('mapProjectMenu'),projectSummary=$('mapProjectSummary')
  const openCoverage=()=>{projectMenu.open=false;coverageActions.openCoverage()}
  $('mapCoverage').onclick=openCoverage
  if($('mapCoverageIssue'))$('mapCoverageIssue').onclick=openCoverage
  const dismissProjectMenu=e=>{if(projectMenu.open&&!projectMenu.contains(e.target))projectMenu.open=false}
  document.addEventListener('pointerdown',dismissProjectMenu)
  projectMenu.onkeydown=e=>{
    if(e.key==='Escape'&&projectMenu.open){e.preventDefault();projectMenu.open=false;projectSummary.focus()}
  }
  const locallyChanged=new Set()
  const snapshotChanges=()=>[...new Set([...(snapshot?.changed||[]),...locallyChanged])]
  if(snapshot)$('mapChanges').onclick=()=>{
    const section=(label,paths)=>paths.length?'<details class="indexDetails" open><summary>'+label+'（'+paths.length+
      '）</summary><ul>'+paths.map(path=>'<li><code>'+esc(path)+'</code></li>').join('')+'</ul></details>':''
    modal('上次导图与当前源码','<p>保留上次的功能架构、学习路线和进度。位置只在源码与上次匹配时可跳转。</p>'+
      section('已修改',snapshotChanges())+section('新增或新纳入扫描',snapshot.added)+
      section('已移除或未纳入本次扫描',snapshot.missing),()=>{},'关闭')
    $('cancel').hidden=true
  }
  if(coverageActions.regenerate)$('regenerateMap').onclick=coverageActions.regenerate
  let view=4
  let scale=1,dx=0,dy=0,nodes=[],links=[],labels=[],bounds,drag=null
  // Keep one live source view, one Codex conversation and one learning footer.
  // Switching tabs or layouts only moves the existing assistant element.
  const desk=$('desk'),assistant=$('assistant'),account=$('account'),fileSidebar=desk.querySelector(':scope > aside')
  const accountHome=account.parentNode,accountSlot=$('mapStudyAccount'),conversationMenu=$('codexConversationMenu')
  const pair=$('mapPair'),pane=$('mapSource'),grip=$('mapGrip'),body=$('mapLines'),study=$('mapStudy')
  const sourceTab=$('mapTabSource'),codexTab=$('mapTabCodex')
  const sourcePanel=$('mapStudySource'),codexPanel=$('mapStudyCodex')
  const code=$('mapCode'),editButton=$('sourceEdit'),actions=$('mapCodeActions'),saveEdit=$('mapEditSave')
  let mounted=true,request=0,displayed='',displayedSha='',activeLine=1,activeEnd=1,activeColumn=0,location=null
  let editing='',editConflict=false,liveSource=false,diskText='',paintedText=null,pickedRange=null,readSelection=null
  const sourceSurface=$('mapSourceSurface'),sourceTabs=$('mapFileTabs'),deck=$('mapSourceDeck'),comparePanels=$('mapComparePanels')
  const groupWorkspace=$('mapGroupWorkspace'),primaryTile=$('mapPrimaryGroup'),primary=sourceGroups.get('main')
  const compareEditors=new Map(),openedAt=new Map(),groupGrips=new Map()
  let groupResizeObserver=null
  const groupAxis=()=>groupWorkspace.clientWidth>=539?'row':'column'
  function activeSourceName(){
    const group=sourceGroups.active()
    return group.id==='main'?(pane.hidden?'':displayed):group.active??''
  }
  function focusSourceGroup(id){
    const old=sourceGroups.active().id,group=sourceGroups.focus(id)
    if(!group)return
    if(old!==group.id&&pickedCode)mapClearPick()
    for(const tile of groupWorkspace.querySelectorAll('[data-source-group]'))tile.classList.toggle('activeGroup',tile.dataset.sourceGroup===group.id)
    setFocus(activeSourceName());focusFileTree();attachSourceButton()
  }
  function storePrimaryPosition(){
    if(!displayed)return
    primary.positions.set(displayed,{top:body.scrollTop,left:body.scrollLeft,line:activeLine,end:activeEnd})
  }
  let pickedCode=null
  function focusFileTree(){
    for(const b of $('files')?.querySelectorAll('.file')??[]){
      const on=!!activeSourceName()&&b.title===activeSourceName()
      b.classList.toggle('picked',on)
      if(on)b.setAttribute('aria-current','true')
      else b.removeAttribute('aria-current')
    }
  }
  function showFileTabs(){
    const names=primary.tabs.filter(name=>openFiles.has(name))
    sourceTabs.hidden=!names.length
    sourceTabs.innerHTML=names.map((name,i)=>{
      const t=openFiles.get(name)
      return fileTabMarkup(name,i,!pane.hidden&&displayed===name,t.draft!==t.saved.text)
    }).join('')
    for(const button of sourceTabs.querySelectorAll('[data-open]'))bindDrag(button,names[+button.dataset.open],'main')
    sourceTabs.onclick=e=>{
      const button=e.target.closest('button')
      if(!button||busy||pending)return
      const name=names[+(button.dataset.open??button.dataset.close)]
      if(button.dataset.close!==undefined)closePlaced('main',name)
      else navigate(()=>openGroupFile(primary,name))
    }
    sourceTabs.oncontextmenu=e=>{
      const button=e.target.closest('.fileTab')?.querySelector('[data-open]')
      if(button)tabContext(e,names[+button.dataset.open])
    }
  }
  mapRenderTabs=showFileTabs
  mapCurrentSource=activeSourceName
  primaryTile.addEventListener('pointerdown',()=>{if(sourceGroups.active().id!=='main')focusSourceGroup('main')})
  $('mapFoldPrimary').onclick=()=>foldSourceGroup('main')
  function markSelection(name,side,lo,hi){
    if(Number.isInteger(lo)&&hi>lo){
      const t=openFiles.get(name)
      if(t)pickedCode={name,side,group:side==='primary'?'main':sourceGroups.active().id,lo,hi,text:t.draft,sha:t.saved.sha}
    }else if(pickedCode?.side===side)pickedCode=null
    updateContext()
  }
  mapPick=()=>{
    const p=pickedCode
    if(!p||!project)return null
    const t=openFiles.get(p.name),group=sourceGroups.active()
    if(!t||t.draft!==p.text||t.saved.sha!==p.sha||group.folded||group.id!==p.group||group.active!==p.name||
      (p.side==='primary'?(group.id!=='main'||pane.hidden||displayed!==p.name):!compareEditors.has(group.id)))return null
    return {...p,snippet:p.text.slice(p.lo,p.hi),draft:t.draft!==t.saved.text,workspace:project.workspace}
  }
  mapClearPick=()=>{
    const old=pickedCode;pickedCode=null
    if(old?.side==='primary'&&editing)code.setSelectionRange(code.selectionEnd,code.selectionEnd)
    if(old?.side==='compare'){
      const input=compareEditors.get(old.group)?.input
      if(input)input.setSelectionRange(input.selectionEnd,input.selectionEnd)
    }
    getSelection()?.removeAllRanges()
    updateContext()
  }
  function captureReader(){
    if(!editing&&displayed&&!pane.hidden){
      const selected=selectionOffsets()
      markSelection(displayed,'primary',selected?.[0],selected?.[1])
    }
  }
  function readSelectionChanged(){
    if(editing||pane.hidden)return
    const sel=getSelection()
    if(sel?.anchorNode&&body.contains(sel.anchorNode)&&body.contains(sel.focusNode))captureReader()
  }
  document.addEventListener('selectionchange',readSelectionChanged)
  body.addEventListener('mouseup',captureReader)
  code.onselect=code.onkeyup=code.onmouseup=()=>markSelection(editing,'primary',code.selectionStart,code.selectionEnd)
  function lineAlignment(){
    if(diskText===paintedText)return [activeLine,activeEnd]
    const a=diskText.split('\n'),b=(paintedText??'').split('\n')
    if(a.length===b.length)return [activeLine,activeEnd]
    let start=0,tail=0
    while(start<Math.min(a.length,b.length)&&a[start]===b[start])start++
    while(tail<Math.min(a.length,b.length)-start&&a[a.length-1-tail]===b[b.length-1-tail])tail++
    if(activeEnd<=start)return [activeLine,activeEnd]
    if(activeLine>a.length-tail)return [activeLine+b.length-a.length,activeEnd+b.length-a.length]
    return null
  }
  function paintAnchor(){
    body.querySelectorAll('.currentLine,.currentRange').forEach(r=>r.classList.remove('currentLine','currentRange'))
    pickedRange=lineAlignment()
    if(!pickedRange)return
    const [line,end]=pickedRange
    body.children[line-1]?.classList.add('currentLine')
    for(let i=line;i<end;i++)body.children[i]?.classList.add('currentRange')
  }
  function paintSource(text){
    if(text===paintedText)return
    paintedText=text
    const lines=text.split('\n')
    sourceSurface.style.setProperty('--source-gutter',(17+8*Math.max(3,String(lines.length).length))+'px')
    body.innerHTML=lines.map((value,i)=>'<div class="sourceRow" data-line="'+(i+1)+'"><code>'+syntax(value).slice(0,-1)+'</code></div>').join('')
  }
  function mirrorEditor(){
    if(!editing)return
    body.scrollTop=code.scrollTop;body.scrollLeft=code.scrollLeft
  }
  function mirrorReader(){
    if(!editing)return
    if(Math.abs(code.scrollTop-body.scrollTop)>1)code.scrollTop=body.scrollTop
    if(Math.abs(code.scrollLeft-body.scrollLeft)>1)code.scrollLeft=body.scrollLeft
  }
  code.onscroll=mirrorEditor
  body.onscroll=mirrorReader
  function selectionOffsets(){
    const selection=getSelection()
    if(!selection?.rangeCount||selection.isCollapsed)return null
    function offset(node,index){
      const parent=(node.nodeType===1?node:node.parentElement)?.closest('.sourceRow code')
      if(!parent||!body.contains(parent))return null
      const range=document.createRange()
      range.setStart(parent,0);range.setEnd(node,index)
      const before=paintedText.split('\n').slice(0,Number(parent.parentElement.dataset.line)-1)
      return before.reduce((total,line)=>total+line.length+1,0)+range.toString().length
    }
    const a=offset(selection.anchorNode,selection.anchorOffset),b=offset(selection.focusNode,selection.focusOffset)
    return a===null||b===null?null:[Math.min(a,b),Math.max(a,b),a<=b?'forward':'backward']
  }
  function restoreReaderSelection(start,end,dir){
    if(start===end)return
    const lines=(paintedText??'').split('\n')
    function point(offset){
      let i=0
      while(i<lines.length-1&&offset>lines[i].length)offset-=lines[i++].length+1
      const root=body.children[i]?.querySelector('code')
      if(!root)return null
      const walk=document.createTreeWalker(root,NodeFilter.SHOW_TEXT)
      for(let n=walk.nextNode();n;n=walk.nextNode()){
        if(offset<=n.length)return [n,offset]
        offset-=n.length
      }
      return [root,root.childNodes.length]
    }
    const a=point(dir==='backward'?end:start),b=point(dir==='backward'?start:end)
    if(a&&b)getSelection()?.setBaseAndExtent(...a,...b)
  }
  function sourceStatus(){
    if(!displayed)return
    const draft=openFiles.get(displayed)
    const changed=draft&&draft.saved.text!==draft.draft
    const [line,end]=pickedRange??[activeLine,activeEnd]
    const range=pickedRange?'L'+line+(activeColumn?':C'+activeColumn:'')+(end>line?'–L'+end:''):'原定位待核对'
    const status=range+' · '+(editing?'编辑中':'只读')+(changed?' · 草稿未保存':'')+(editConflict?' · 磁盘已变更':'')
    $('sourcePos').textContent=status
    $('sourcePos').title=(liveSource?'文件浏览 · ':'节点定位 · ')+status+(changed?'':'（已保存版本）')
    pane.dataset.origin=liveSource?'file':'node'
    $('mapCodeState').textContent=editConflict?'磁盘已变更，草稿已保留':changed?'未保存':''
    saveEdit.disabled=!changed||editConflict
  }
  function endEdit(keepSelection=false){
    const selected=editing&&keepSelection?[code.selectionStart,code.selectionEnd,code.selectionDirection]:null
    const top=body.scrollTop,left=body.scrollLeft
    editing='';editConflict=false
    code.hidden=actions.hidden=true;sourceSurface.classList.remove('sourceEditing')
    body.removeAttribute('aria-hidden')
    body.scrollTop=top;body.scrollLeft=left
    if(selected)restoreReaderSelection(...selected)
    editButton.setAttribute('aria-pressed','false')
    editButton.textContent='编辑';editButton.title='在这里编辑源码'
    sourceStatus()
  }
  onMapTabClosed=async name=>{
    if(pickedCode?.name===name)mapClearPick()
    sourceGroups.forget(name)
    if(displayed===name){
      closeSource();displayed='';displayedSha='';paintedText=null
      if(primary.active)await openGroupFile(primary,primary.active,false)
    }
    renderGroups();focusSourceGroup(sourceGroups.active().id)
  }
  function markSourceChanged(name){
    moved.add(name)
    locallyChanged.add(name)
    if(snapshot){
      $('mapSnapshot').querySelector('span').textContent='本机源码已变化，旧位置暂停跳转。'
      const count=new Set([...snapshotChanges(),...snapshot.added,...snapshot.missing]).size
      $('mapChanges').textContent='查看变动（'+count+'）'
    }else $('mapSourceChanged').hidden=false
    if(activeImpact)clearImpact()
    if(architectureFocus&&view===4)describeSelection(architectureFocus)
    else if(view===6&&routeSteps.length)routeStatus()
  }
  const buttons={},rails={}
  const paneKeys=['files','graph','source','codex']
  const primaryPanes=['graph','source','codex']
  function createPaneButton(id,label,glyph){
    const button=document.createElement('button')
    button.type='button';button.id=id;button.title=label;button.setAttribute('aria-label',label)
    button.className='mapPaneControl';button.innerHTML=mark(glyph)
    return button
  }
  for(const [key,glyph] of [['files','folder'],['graph','graph'],['source','source'],['codex','chat']]){
    const label=mapPaneLabels[key]
    const labelSuffix=(key==='codex'?' ':'')+label
    const collapse=createPaneButton('collapse-'+key,'收起'+labelSuffix,'closePanel')
    collapse.setAttribute('aria-controls',({files:'mapFilesPane',graph:'graph',source:'mapStudySource',codex:'assistant'})[key])
    const expand=createPaneButton('expand-'+key,'展开'+labelSuffix,glyph)
    expand.setAttribute('aria-controls',collapse.getAttribute('aria-controls'))
    expand.setAttribute('aria-expanded','false')
    const rail=document.createElement('div')
    rail.id='rail-'+key;rail.className='mapPaneRail';rail.append(expand)
    rails[key]=rail;buttons[key]={collapse,expand}
    collapse.onclick=()=>togglePane(key,false)
    expand.onclick=()=>togglePane(key,true)
  }
  fileSidebar.id='mapFilesPane'
  fileSidebar.querySelector('.section').append(buttons.files.collapse)
  fileSidebar.after(rails.files)
  box.querySelector('.mapTools').append(buttons.graph.collapse)
  box.before(rails.graph);study.before(rails.source)
  desk.append(rails.codex)
  let three=false,studyTab=coverageActions.opening&&codexThread().turns.length&&!mapPaneState.has('codex')?'codex':'source',narrowFiles=false
  let layoutVisibility=null
  let readerScroll=null,chatScroll=null,preservedGraph=null
  const canFitFiles=()=>desk.clientWidth>=1350
  function rememberActiveScroll(){
    if(layoutVisibility?.source&&!sourcePanel.hidden){
      readerScroll={top:body.scrollTop,left:body.scrollLeft}
    }
    if(layoutVisibility?.codex&&!assistant.hidden)chatScroll=$('chat').scrollTop
  }
  function attachSourceButton(){
    const other=sourceGroups.active()
    const groupBar=other.id==='main'?null:compareEditors.get(other.id)?.tile.querySelector('.sourceGroupBar')
    const home=groupBar??(primary.folded?primaryTile.querySelector('.sourceGroupBar'):pane.hidden?$('mapSourceBlank'):$('sourceClose').parentNode)
    const button=buttons.source.collapse
    if(button.parentNode===home)return
    if(groupBar||primary.folded)home.append(button)
    else if(pane.hidden)home.prepend(button)
    else home.insertBefore(button,$('sourceClose'))
  }
  function pushLayout(){
    mapPaneStateLoaded=true
    api('set_map_panes',{collapsed:[...mapPaneState]}).catch(()=>notice('已切换栏位，本机未能保存这项设置。'))
  }
  function needsPane(key){
    const hidden=mapPaneState.has(key)
    if(hidden){mapPaneState.delete(key);pushLayout()}
    if(key==='source'||key==='codex')studyTab=key
    syncLayout()
  }
  function togglePane(key,expand){
    if(expand){
      if(key==='files'&&!canFitFiles())narrowFiles=true
      needsPane(key)
    }else{
      if(primaryPanes.includes(key)&&primaryPanes.filter(k=>!mapPaneState.has(k)).length===1){
        notice('至少留一个主视图。可以先展开另一栏，再收起当前栏。')
        return
      }
      if(key==='graph')preservedGraph={width:stage.clientWidth,height:stage.clientHeight,layout}
      if(key==='files')narrowFiles=false
      if(key!=='files'||canFitFiles()){mapPaneState.add(key);pushLayout()}
      if(key===studyTab&&key!=='files'&&key!=='graph')studyTab=key==='source'?'codex':'source'
      syncLayout()
    }
    const focus=expand?buttons[key].collapse:buttons[key].expand
    if(focus.getClientRects().length)focus.focus({preventScroll:true})
  }
  function syncLayout(){
    const before=layoutVisibility
    rememberActiveScroll()
    const focused=assistant.contains(document.activeElement)?document.activeElement:null
    const width=desk.clientWidth
    const files=!mapPaneState.has('files')&&(canFitFiles()||narrowFiles)
    desk.style.setProperty('--map-files-track',files?'var(--sidebar-width,clamp(180px,17vw,240px))':'28px')
    fileSidebar.hidden=!files
    rails.files.hidden=files
    const chatPossible=!mapPaneState.has('codex'),sourcePossible=!mapPaneState.has('source'),graph=!mapPaneState.has('graph')
    const reserve=files?fileSidebar.offsetWidth:28
    const wide=width-reserve>=1100
    if(three&&!wide&&focused&&chatPossible)studyTab='codex'
    three=wide
    if(studyTab==='source'&&!sourcePossible&&chatPossible)studyTab='codex'
    if(studyTab==='codex'&&!chatPossible&&sourcePossible)studyTab='source'
    const source=sourcePossible&&(wide||studyTab==='source'),codex=chatPossible&&(wide||studyTab==='codex')
    const dest=wide?desk:codexPanel
    const assistantMoved=assistant.parentNode!==dest
    if(assistantMoved)dest.insertBefore(assistant,wide?rails.codex:null)
    if(account.parentNode!==(wide?accountHome:accountSlot))(wide?accountHome:accountSlot).append(account)
    const chatHeader=wide?accountHome:accountSlot
    if(conversationMenu.parentNode!==chatHeader){conversationMenu.open=false;chatHeader.prepend(conversationMenu)}
    if(buttons.codex.collapse.parentNode!==chatHeader)chatHeader.append(buttons.codex.collapse)
    sourcePanel.hidden=!source
    codexPanel.hidden=wide||!codex
    assistant.hidden=!codex
    accountSlot.hidden=wide||!codex
    const showStudy=wide?source:source||codex
    study.hidden=!showStudy
    $('mapStudyHeader').hidden=wide||!showStudy
    for(const [tab,k,active] of [[sourceTab,'source',source],[codexTab,'codex',codex]]){
      tab.hidden=mapPaneState.has(k)
      tab.setAttribute('aria-selected',String(active));tab.tabIndex=active?0:-1
    }
    box.hidden=!graph
    rails.graph.hidden=graph
    rails.source.hidden=!mapPaneState.has('source')
    rails.codex.hidden=!mapPaneState.has('codex')
    grip.hidden=!(graph&&showStudy)
    pair.classList.toggle('graphCollapsed',!graph)
    pair.classList.toggle('tripleLayout',wide)
    desk.classList.toggle('mapDual',!wide)
    desk.style.setProperty('--map-codex-track-resolved',wide&&codex?'var(--map-codex-track)':mapPaneState.has('codex')?'28px':'0px')
    desk.style.setProperty('--map-workspace-track',wide&&!showStudy&&!graph?'56px':'minmax(0,1fr)')
    desk.classList.add('mapPaneLayout')
    attachSourceButton()
    grip.setAttribute('aria-label',wide?'调整导图与源码宽度':'调整导图与学习面板宽度')
    sourceGripValue()
    pair.dataset.layout=wide?'wide':'compact'
    layoutVisibility={files,graph,source,codex}
    setGoalVisibility()
    const restoreSource=source&&!before?.source&&readerScroll
    const restoreChat=codex&&(!before?.codex||assistantMoved)&&chatScroll!==null?{top:chatScroll}:null
    if(restoreSource||restoreChat||assistantMoved&&focused)requestAnimationFrame(()=>{
      if(!mounted)return
      if(restoreSource&&!sourcePanel.hidden){
        body.scrollTop=restoreSource.top;body.scrollLeft=restoreSource.left;mirrorReader()
      }
      if(restoreChat&&!assistant.hidden)$('chat').scrollTop=restoreChat.top
      if(assistantMoved&&focused?.getClientRects().length)focused.focus({preventScroll:true})
    })
  }
  function setGoalVisibility(){
    if(view!==6)return
    const goal=$('routeGoal')
    goal.hidden=!$('routeGoalText').textContent||goal.dataset.duplicate==='true'&&layoutVisibility?.codex
  }
  const adaptLayout=()=>{if(mounted)syncLayout()}
  const layoutObserver=new ResizeObserver(adaptLayout)
  layoutObserver.observe(desk)
  layoutObserver.observe(fileSidebar)
  box.openCodex=()=>{needsPane('codex');$('account').focus()}
  sourceTab.onclick=()=>{studyTab='source';syncLayout()}
  codexTab.onclick=()=>{studyTab='codex';syncLayout()}
  $('mapStudyTabs').onkeydown=e=>{
    if(!['ArrowLeft','ArrowRight','Home','End'].includes(e.key))return
    const visible=[sourceTab,codexTab].filter(tab=>!tab.hidden)
    if(!visible.length)return
    e.preventDefault()
    const next=e.key==='Home'?visible[0]:e.key==='End'?visible.at(-1):visible.find(tab=>tab!==e.target)??visible[0]
    next.click();next.focus()
  }
  function closeSource(){
    request++
    endEdit()
    if(pickedCode?.side==='primary')mapClearPick()
    pane.hidden=true
    attachSourceButton()
    focusFileTree();showFileTabs();updateContext()
    remember()
  }
  function impactTarget(path,line){
    const f=byPath.get(path)
    if(!f||f.parseFailed)return null
    if(isImpactScript(path)){
      if(!jsImpactCache.has(path))jsImpactCache.set(path,javascriptImpact.model(f))
      const target=javascriptImpact.pick(jsImpactCache.get(path),line)
      return target?{name:path,sha:f.sha,line,fn:target.label}:null
    }
    if(!/\.py$/i.test(path))return null
    const span=(f.impactRanges||[]).filter(v=>v.line<=line&&line<=v.end)
      .sort((a,b)=>(a.end-a.line)-(b.end-b.line)||b.line-a.line)[0]
    return span?.name?{name:path,sha:f.sha,line,fn:span.name}:null
  }
  function detailImpact(slot,path,line,fromSnapshot=false){
    const span=moved.has(path)||fromSnapshot&&!canJump(path)?null:impactTarget(path,line)
    if(span){
      const button=document.createElement('button')
      button.type='button';button.className='line mapImpactAction'
      button.textContent='查看改动影响';button.title='查看 '+span.fn+' 的本地静态影响'
      button.onclick=()=>openImpact(span)
      slot.replaceChildren(button)
    }else{
      const hint=document.createElement('span')
      hint.className='mapImpactHint'
      hint.textContent=moved.has(path)||fromSnapshot&&!canJump(path)?'旧图位置已失效，请更新导图':
        !/\.py$/i.test(path)&&!isImpactScript(path)?'改动影响支持 Python、JavaScript 和 TypeScript/TSX 函数':
        byPath.get(path)?.parseFailed||isImpactScript(path)&&jsImpactCache.has(path)&&!jsImpactCache.get(path)?
          '源码未能解析，暂不可查看影响':'此处没有可核对的函数'
      slot.replaceChildren(hint)
    }
  }
  async function preview(name,line=1,end=line,column=0,verified=null,savedNode=false,reveal=true,live=false,target=null){
    const group=target??sourceGroups.active()
    if(group.id!=='main')return openGroupFile(group,name,reveal,{line,end,column,verified,savedNode,live})
    if(!name||!mounted)return
    const token=++request
    if(moved.has(name)&&!live){
      if(displayed!==name)closeSource()
      notice('源码已变化，未跳到旧位置。可从文件栏打开当前源码，或重新扫描。')
      return
    }
    if(savedNode&&snapshot&&!live){
      // Recheck disk even if this file was unchanged when the canvas opened.
      if(canJump(name)){
        try{verified=await api('read',{name})}catch{verified=null}
      }
      if(!mounted||token!==request)return
      if(!verified||verified.sha!==previousSources.get(name)){
        moved.add(name);location=null
        closeSource();setFocus('')
        if(architectureFocus&&view===4)describeSelection(architectureFocus)
        else if(view===6&&routeSteps.length)detailImpact($('routeImpact'),name,line,true)
        notice('此文件无法与上次导图核对，已保留讲解但未跳转源码。')
        return
      }
    }
    if(name!==displayed){
      if(displayed){openedAt.set(displayed,activeLine);storePrimaryPosition()}
      if(pickedCode)mapClearPick()
      if(editing)endEdit()
    }else if(pickedCode?.side==='primary'&&line!==activeLine)mapClearPick()
    if(reveal&&(mapPaneState.has('source')||!three&&studyTab==='codex'))needsPane('source')
    primary.folded=false
    pane.hidden=false
    renderGroupFrame()
    attachSourceButton()
    $('sourceName').textContent=name
    $('sourceName').title=name
    $('sourceAnalyse').hidden=byPath.has(name)||cover.only===name||!(/\.(py|java|kt|kts|ts|tsx|js|jsx|swift|go|mjs|cjs)$/i.test(name))
    editButton.disabled=true
    const source=verified||(!live&&byPath.get(name))
    liveSource=live
    if(displayed!==name||!source||(source.sha&&source.sha!==displayedSha)){
      displayed='';displayedSha='';paintedText=null
      $('sourcePos').textContent=''
      body.textContent='正在读取…'
      try{
        const f=source||await api('read',{name})
        if(!mounted||token!==request)return
        diskText=f.text??f.lines.join('\n')
        displayed=name;displayedSha=f.sha
        const existing=openFiles.get(name)
        if(!existing||existing.draft===existing.saved.text){
          const saved={name,sha:f.sha,text:diskText,crlf:!!f.crlf}
          openFiles.set(name,{saved,draft:saved.text})
        }
        const tab=openFiles.get(name)
        paintSource(tab.draft)
        body.scrollTop=body.scrollLeft=0
      }catch(e){
        if(mounted&&token===request)body.textContent=e.message||'无法读取此文件'
        return
      }
    }
    const lineCount=diskText.split('\n').length
    line=Math.max(1,Math.min(Number(line)||1,lineCount))
    end=Number.isInteger(end)?Math.max(line,Math.min(end,lineCount)):line
    activeLine=line;activeEnd=end;activeColumn=column
    const keep=sourceGroups.active().id
    sourceGroups.show('main',name)
    if(reveal||keep==='main')focusSourceGroup('main')
    else sourceGroups.focus(keep)
    remember();focusFileTree();showFileTabs()
    editButton.disabled=false
    paintAnchor();sourceStatus()
    scrollSourceToSelection()
  }
  function scrollSourceToSelection(){
    const row=body.children[(pickedRange?.[0]??0)-1]
    if(!row||!body.clientHeight)return
    const y=row.offsetTop-body.scrollTop
    if(y<28||y+row.offsetHeight>body.clientHeight-28){
      body.scrollTop=row.offsetTop-body.clientHeight*.36
      mirrorReader()
    }
  }
  box.previewDiagnostic=file=>preview(file.path,file.diagnostic?.line||1,file.diagnostic?.endLine||file.diagnostic?.line||1,
    file.diagnostic?.column||0)
  box.previewFailedSource=(path,line,disk)=>preview(path,line,line,0,disk,false,true,true)
  function currentSource(name,line=1,disk=null){
    location={name,line}
    return preview(name,line,line,0,disk,false,true,true,primary)
  }
  $('sourceClose').onclick=closeSource
  editButton.onpointerdown=()=>{if(!editing)readSelection=selectionOffsets()}
  editButton.onclick=()=>task(async()=>{
    if(editing){endEdit(true);return}
    const selection=readSelection??selectionOffsets()
    readSelection=null
    const name=displayed,token=request
    if(!name||pane.hidden)return
    if([...compareEditors.values()].some(e=>e.name===name&&e.editing)){notice('同一个文件正在另一组编辑，请先在那组结束编辑。');return}
    const disk=await api('read',{name})
    if(!mounted||token!==request)return
    let tab=openFiles.get(name)
    const hasDraft=tab&&tab.draft!==tab.saved.text
    if(disk.sha!==displayedSha){
      markSourceChanged(name)
      await currentSource(name,1,disk)
      if(!hasDraft){notice('磁盘源码已变化，已打开当前版本。请核对后再编辑。');return}
    }
    if(!hasDraft){tab={saved:disk,draft:disk.text};openFiles.set(name,tab)}
    const top=body.scrollTop,left=body.scrollLeft
    editing=name;editConflict=tab.saved.sha!==disk.sha
    code.value=tab.draft;paintSource(tab.draft);paintAnchor()
    code.hidden=actions.hidden=false;sourceSurface.classList.add('sourceEditing');body.setAttribute('aria-hidden','true')
    editButton.setAttribute('aria-pressed','true')
    editButton.textContent='只读';editButton.title='切回只读，保留草稿'
    const rows=code.value.split('\n')
    const row=pickedRange?body.children[pickedRange[0]-1]:null
    const visibleLine=Math.max(1,Math.floor((top-14)/22)+1)
    const line=Math.min(row&&row.offsetTop>=top&&row.offsetTop<top+body.clientHeight?pickedRange[0]:visibleLine,rows.length)
    const start=rows.slice(0,line-1).reduce((n,value)=>n+value.length+1,0)
    code.focus({preventScroll:true})
    code.setSelectionRange(...(selection??[start,start]))
    code.scrollTop=top;code.scrollLeft=left
    mirrorEditor();sourceStatus()
  },'正在核对磁盘源码…')
  code.oninput=()=>{
    const tab=openFiles.get(editing)
    if(!tab)return
    const before=tab.draft!==tab.saved.text
    tab.draft=code.value
    paintSource(tab.draft);paintAnchor();mirrorEditor()
    markSelection(editing,'primary',code.selectionStart,code.selectionEnd)
    setDirty(dirty)
    if(before!==(tab.draft!==tab.saved.text))drawTabs()
    sourceStatus()
  }
  code.onkeydown=e=>{
    if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==='s'){e.preventDefault();saveEdit.click()}
  }
  $('mapEditCancel').onclick=()=>{
    if(busy||!editing)return
    const name=editing,tab=openFiles.get(name)
    if(!tab||tab.draft===tab.saved.text){endEdit();editButton.focus();return}
    modal('放弃未保存的改动？','<p>只放弃 <code>'+esc(name)+'</code> 的草稿，不修改磁盘文件。</p>',
      ()=>task(async()=>{
        const changedOnDisk=editConflict
        tab.draft=tab.saved.text
        setDirty(dirty);drawTabs();endEdit()
        paintSource(diskText);paintAnchor();sourceStatus()
        if(changedOnDisk){
          // Drop the stale baseline after explicit discard; later edits start
          // from disk instead of silently keeping the old, clean tab.
          const disk=await api('read',{name})
          openFiles.set(name,{saved:disk,draft:disk.text})
          if(file?.name===name)file=disk
          await currentSource(name,1,disk)
        }
        editButton.focus()
      }),'放弃改动')
  }
  saveEdit.onclick=()=>task(async()=>{
    const name=editing,tab=openFiles.get(name),owner=project
    if(!name||!tab||tab.draft===tab.saved.text||editConflict)return
    const text=tab.draft,line=code.value.slice(0,code.selectionStart).split('\n').length
    await mapPreview(tab.saved,text,'手动修改','',[],'',{
      line,valid:()=>mounted&&editing===name&&owner===project&&openFiles.get(name)===tab&&tab.draft===text,
      onError:e=>{
        if(!e.message.includes('其他程序修改'))return
        editConflict=true;markSourceChanged(name);sourceStatus()
      }
    })
  },'正在检查修改…')
  mapAcceptFile=async(disk,line=1)=>{
    mapClearPick();markSourceChanged(disk.name)
    if(disk.name===displayed){
      const previouslyActive=sourceGroups.active().id
      endEdit()
      await preview(disk.name,line,line,0,disk,false,previouslyActive==='main',true,primary)
      if(previouslyActive!=='main')focusSourceGroup(previouslyActive)
    }
    for(const group of sourceGroups.groups.slice(1))if(group.active===disk.name)renderWorkGroup(group,true)
    renderGroups()
  }
  function rememberSecondary(group){
    const e=compareEditors.get(group.id)
    if(e?.name)group.positions.set(e.name,{...group.positions.get(e.name),top:e.input.scrollTop,left:e.input.scrollLeft})
  }
  function closePlaced(id,name){
    if(sourceGroups.groups.filter(g=>g.tabs.includes(name)).length<=1)closeFile(name)
    else navigate(()=>removePlacement(id,name))
  }
  async function removePlacement(id,name){
    const group=sourceGroups.get(id)
    if(!group)return
    if(id==='main'&&displayed===name){storePrimaryPosition();closeSource();displayed='';paintedText=null}
    if(id!=='main')rememberSecondary(group)
    sourceGroups.detach(id,name)
    if(id!=='main'&&!group.tabs.length)sourceGroups.close(id)
    if(id==='main'&&group.active)await openGroupFile(group,group.active,false)
    renderGroups();focusSourceGroup(sourceGroups.active().id)
  }
  function closeSourceGroup(id){
    const group=sourceGroups.get(id)
    if(!group||id==='main')return
    rememberSecondary(group)
    sourceGroups.close(id)
    renderGroups();focusSourceGroup(sourceGroups.active().id)
  }
  function foldSourceGroup(id){
    if(id==='main')storePrimaryPosition()
    else rememberSecondary(sourceGroups.get(id))
    if(!sourceGroups.fold(id)){notice('至少保留一个源码分组。');return}
    renderGroups();focusSourceGroup(sourceGroups.active().id)
  }
  function groupStatus(group,where){
    if(!group.active){where.textContent='';return}
    const saved=group.positions.get(group.active)??{}
    const t=openFiles.get(group.active)
    where.textContent=(saved.line?'L'+saved.line+(saved.end>saved.line?'–L'+saved.end:'')+' · ':'')+
      (compareEditors.get(group.id)?.editing?'编辑中':'只读')+(t&&t.saved.text!==t.draft?' · 草稿未保存':'')
  }
  function renderWorkGroup(group,force=false){
    let entry=compareEditors.get(group.id)
    const existing=entry?.tile
    if(entry?.name===group.active&&!force){
      refreshGroupTabs(group,entry)
      return
    }
    if(entry)rememberSecondary(group)
    entry={editing:false,group,name:group.active}
    const tile=document.createElement('section')
    tile.className='mapCompareTile sourceGroup'
    tile.dataset.sourceGroup=group.id
    tile.innerHTML='<div class="sourceGroupBar"><div class="sourceGroupTabs" aria-label="本组源码标签"></div><button type="button" class="sourceGroupButton" data-group-fold>⌃</button><button type="button" class="sourceGroupButton" data-group-close data-compare-close aria-label="关闭此源码分组" title="关闭分组，标签和草稿保留">×</button></div>'+
      '<div class="row compareHead"><small></small><span class="grow"></span><button type="button" data-compare-edit>编辑</button></div>'+
      '<div class="compareSurface"><div class="compareLines" aria-hidden="true"></div><textarea class="mapCompareInput" wrap="off" spellcheck="false" autocapitalize="off" autocorrect="off" readonly></textarea></div>'+
      '<div class="row compareActions" hidden><small role="status"></small><button type="button" data-compare-cancel>取消</button><button type="button" class="primary" data-compare-save>保存…</button></div>'
    const name=entry.name
    const input=tile.querySelector('textarea'),lineView=tile.querySelector('.compareLines'),surface=tile.querySelector('.compareSurface')
    const edit=tile.querySelector('[data-compare-edit]'),actions=tile.querySelector('.compareActions'),save=tile.querySelector('[data-compare-save]')
    const status=actions.querySelector('small'),identity=tile.querySelector('.compareHead small')
    input.setAttribute('aria-label',(name?base(name):'空分组')+' 对照源码')
    entry.tile=tile;entry.input=input;entry.identity=identity;entry.lineView=lineView
    compareEditors.set(group.id,entry)
    if(existing)existing.replaceWith(tile)
    else comparePanels.append(tile)
    let conflict=false,painted=null
    function position(reveal){
      const saved=group.positions.get(name)??{}
      if(reveal&&saved.line){
        const row=lineView.children[saved.line-1]
        if(row){
          input.scrollTop=row.offsetTop-input.clientHeight*.35
          lineView.scrollTop=input.scrollTop
        }
      }else{
        input.scrollTop=saved.top??0;input.scrollLeft=saved.left??0
        lineView.scrollTop=input.scrollTop;lineView.scrollLeft=input.scrollLeft
      }
    }
    function paint(load=false,reveal=false){
      const t=openFiles.get(name)
      if(!t)return
      if(load)input.value=t.draft
      if(t.draft!==painted){
        painted=t.draft
        const lines=painted.split('\\n')
        surface.style.setProperty('--source-gutter',(17+8*Math.max(3,String(lines.length).length))+'px')
        lineView.innerHTML=lines.map((value,i)=>'<div class="sourceRow" data-line="'+(i+1)+'"><code>'+syntax(value).slice(0,-1)+'</code></div>').join('')
      }
      const pos=group.positions.get(name)??{}
      lineView.querySelectorAll('.currentLine,.currentRange').forEach(n=>n.classList.remove('currentLine','currentRange'))
      if(t.draft===t.saved.text&&pos.line){
        lineView.children[pos.line-1]?.classList.add('currentLine')
        for(let i=pos.line;i<(pos.end??pos.line);i++)lineView.children[i]?.classList.add('currentRange')
      }
      if(load||reveal)position(reveal)
      else{lineView.scrollTop=input.scrollTop;lineView.scrollLeft=input.scrollLeft}
      status.textContent=conflict?'外部已修改，草稿保留':t.draft!==t.saved.text?'草稿未保存':''
      status.title=status.textContent
      save.disabled=conflict||t.draft===t.saved.text
      groupStatus(group,identity)
    }
    entry.paint=paint
    function selection(){
      if(compareEditors.get(group.id)!==entry)return
      if(sourceGroups.active().id!==group.id&&input.selectionEnd>input.selectionStart)focusSourceGroup(group.id)
      if(sourceGroups.active().id===group.id)markSelection(name,'compare',input.selectionStart,input.selectionEnd)
    }
    input.onselect=input.onmouseup=input.onkeyup=selection
    input.onscroll=()=>{
      lineView.scrollTop=input.scrollTop;lineView.scrollLeft=input.scrollLeft
      if(compareEditors.get(group.id)===entry)rememberSecondary(group)
    }
    input.oninput=()=>{
      if(!entry.editing)return
      openFiles.get(name).draft=input.value
      setDirty(dirty);paint();refreshGroupTabs(group,entry);showFileTabs();selection()
    }
    input.onkeydown=e=>{
      if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==='s'&&entry.editing){e.preventDefault();save.click()}
    }
    function setEdit(on){
      entry.editing=on;input.readOnly=!on;input.dataset.editing=String(on);actions.hidden=!on
      edit.textContent=on?'只读':'编辑'
      edit.setAttribute('aria-pressed',String(on))
      if(on)input.focus({preventScroll:true})
    }
    edit.onclick=()=>task(async()=>{
      if(entry.editing){setEdit(false);paint();return}
      if(editing===name||[...compareEditors.values()].some(e=>e!==entry&&e.name===name&&e.editing)){
        notice('同一个文件正在另一组编辑，请先在那组结束编辑。');return
      }
      const disk=await api('read',{name}),t=openFiles.get(name)
      if(!mounted||!t||compareEditors.get(group.id)!==entry)return
      if(t.draft===t.saved.text&&disk.sha!==t.saved.sha){
        openFiles.set(name,{saved:disk,draft:disk.text});paint(true);markSourceChanged(name)
        notice('已载入磁盘新版本，请核对后再编辑。');return
      }
      conflict=disk.sha!==t.saved.sha
      focusSourceGroup(group.id);setEdit(true);paint()
    },'正在核对磁盘源码…')
    tile.addEventListener('pointerdown',()=>{if(!group.folded&&sourceGroups.active().id!==group.id)focusSourceGroup(group.id)})
    tile.querySelector('[data-group-fold]').onclick=()=>foldSourceGroup(group.id)
    tile.querySelector('[data-group-close]').onclick=()=>closeSourceGroup(group.id)
    tile.querySelector('[data-compare-cancel]').onclick=()=>{
      if(busy||!entry.editing)return
      const t=openFiles.get(name)
      if(t.draft===t.saved.text){setEdit(false);paint();return}
      modal('放弃未保存的改动？','<p>只放弃 <code>'+esc(name)+'</code> 的编辑草稿。</p>',()=>task(async()=>{
        const disk=conflict?await api('read',{name}):t.saved
        openFiles.set(name,{saved:disk,draft:disk.text})
        conflict=false;setEdit(false);paint(true);setDirty(dirty);renderGroups();mapClearPick()
      }),'放弃改动')
    }
    save.onclick=()=>task(async()=>{
      const t=openFiles.get(name),text=t.draft
      if(!entry.editing||conflict||text===t.saved.text)return
      await mapPreview(t.saved,text,'手动修改','',[],'',{
        valid:()=>mounted&&compareEditors.get(group.id)===entry&&entry.editing&&openFiles.get(name)===t&&t.draft===text,
        onError:e=>{if(e.message.includes('其他程序修改')){conflict=true;paint();markSourceChanged(name)}}
      })
    },'正在检查修改…')
    refreshGroupTabs(group,entry)
    paint(true)
    if(group.positions.get(name)?.line)requestAnimationFrame(()=>{if(compareEditors.get(group.id)===entry)position(true)})
  }
  function refreshGroupTabs(group,entry){
    const names=group.tabs.filter(n=>openFiles.has(n)),root=entry.tile.querySelector('.sourceGroupTabs')
    root.innerHTML=names.map((name,i)=>{
      const tab=openFiles.get(name)
      return fileTabMarkup(name,i,name===group.active,tab.draft!==tab.saved.text)
    }).join('')
    for(const b of root.querySelectorAll('[data-open]'))bindDrag(b,names[+b.dataset.open],group.id)
    root.onclick=e=>{
      const button=e.target.closest('button')
      if(!button||busy||pending)return
      const name=names[+(button.dataset.open??button.dataset.close)]
      if(button.dataset.close!==undefined)closePlaced(group.id,name)
      else navigate(()=>openGroupFile(group,name))
    }
    root.oncontextmenu=e=>{
      const b=e.target.closest('.fileTab')?.querySelector('[data-open]')
      if(b)tabContext(e,names[+b.dataset.open])
    }
  }
  function renderGroupFrame(){
    const groups=sourceGroups.groups
    groupWorkspace.dataset.axis=groupAxis()
    groupWorkspace.classList.toggle('multiSourceGroups',groups.length>1)
    comparePanels.hidden=groups.length===1
    const mainFold=$('mapFoldPrimary')
    mainFold.hidden=groups.length===1
    mainFold.title=primary.folded?'展开主源码组':'收起主源码组'
    mainFold.setAttribute('aria-label',mainFold.title)
    mainFold.textContent=primary.folded?'⌄':'⌃'
    deck.hidden=primary.folded
    for(const group of groups){
      const tile=group.id==='main'?primaryTile:compareEditors.get(group.id)?.tile
      if(!tile)continue
      tile.classList.toggle('activeGroup',group.id===sourceGroups.active().id)
      tile.classList.toggle('foldedGroup',group.folded)
      const size=group.sizes[groupAxis()]
      tile.style.setProperty('--group-size',size?size+'px':'')
      const button=tile.querySelector('[data-group-fold]')
      if(button){button.textContent=group.folded?'⌄':'⌃';button.title=group.folded?'展开此源码组':'收起此源码组';button.setAttribute('aria-label',button.title)}
    }
    for(const [id,grip] of groupGrips)if(!sourceGroups.get(id)){grip.remove();groupGrips.delete(id)}
    for(let i=1;i<groups.length;i++){
      const g=groups[i],tile=compareEditors.get(g.id)?.tile
      if(!tile)continue
      let grip=groupGrips.get(g.id)
      if(!grip){
        grip=document.createElement('div');grip.className='sourceGroupGrip';grip.tabIndex=0
        grip.setAttribute('role','separator');grip.setAttribute('aria-label','调整相邻源码组宽度或高度')
        groupGrips.set(g.id,grip)
        let drag=null
        const measure=()=>{
          const visible=sourceGroups.groups.filter(p=>!p.folded)
          const at=visible.indexOf(g),before=visible[at-1]
          const previous=before?.id==='main'?primaryTile:compareEditors.get(before?.id)?.tile
          const next=compareEditors.get(g.id)?.tile
          const axis=groupAxis(),metric=axis==='row'?'width':'height'
          if(!previous||!next)return null
          const lengths=visible.map(p=>{
            const element=p.id==='main'?primaryTile:compareEditors.get(p.id)?.tile
            return [p,element.getBoundingClientRect()[metric]]
          })
          return {before,after:g,axis,lengths,one:lengths[at-1][1],two:lengths[at][1]}
        }
        const resize=(state,delta)=>{
          const min=state.axis==='row'?220:170
          const size=Math.max(min,Math.min(state.one+state.two-min,state.one+delta))
          // Keep other groups at their measured size instead of letting
          // flex growth redistribute space when a pair is resized.
          for(const [pane,original] of state.lengths)pane.sizes[state.axis]=original
          state.before.sizes[state.axis]=size;state.after.sizes[state.axis]=state.one+state.two-size
          renderGroupFrame()
        }
        grip.onpointerdown=e=>{
          if(e.button||grip.hidden)return
          const current=measure()
          if(!current)return
          e.preventDefault();drag={...current,start:current.axis==='row'?e.clientX:e.clientY,id:e.pointerId}
          grip.setPointerCapture(e.pointerId)
        }
        grip.onpointermove=e=>{if(drag?.id===e.pointerId)resize(drag,(drag.axis==='row'?e.clientX:e.clientY)-drag.start)}
        grip.onpointerup=grip.onpointercancel=grip.onlostpointercapture=()=>{drag=null}
        grip.ondblclick=()=>{
          const current=measure()
          if(!current)return
          for(const pane of sourceGroups.groups)pane.sizes[current.axis]=null
          renderGroupFrame()
        }
        grip.onkeydown=e=>{
          const current=measure(),sign={ArrowLeft:-1,ArrowUp:-1,ArrowRight:1,ArrowDown:1}[e.key]
          if(current&&sign){e.preventDefault();resize(current,sign*16)}
        }
      }
      if(grip.nextElementSibling!==tile)tile.before(grip)
      grip.hidden=g.folded||!groups.slice(0,i).some(p=>!p.folded)
      grip.setAttribute('aria-orientation',groupAxis()==='row'?'vertical':'horizontal')
    }
    attachSourceButton()
  }
  function renderGroups(){
    for(const [id,entry] of compareEditors)if(!sourceGroups.get(id)){entry.tile.remove();compareEditors.delete(id)}
    for(const g of sourceGroups.groups.slice(1))renderWorkGroup(g)
    showFileTabs();renderGroupFrame()
  }
  async function openGroupFile(group,name,reveal=true,options={}){
    if(!mounted||!name||!sourceGroups.get(group.id))return
    if(reveal)needsPane('source')
    const {line,end,column,verified,savedNode,live}=options
    if(group.id==='main'){
      const pos=group.positions.get(name)
      if(reveal){sourceGroups.focus('main');group.folded=false}
      await preview(name,line??pos?.line??1,end??pos?.end??line??1,column??0,verified??null,!!savedNode,reveal,live??!line,primary)
      if(pos&&line===undefined){
        body.scrollTop=pos.top??0;body.scrollLeft=pos.left??0;mirrorReader()
      }
      return
    }
    if(reveal&&pickedCode)mapClearPick()
    if(savedNode&&snapshot){
      const disk=await api('read',{name}).catch(()=>null)
      if(!disk||disk.sha!==previousSources.get(name)){
        markSourceChanged(name)
        notice('源码已变化，未跳到旧位置。可重新扫描或直接打开当前源码。')
        return
      }
    }
    if(moved.has(name)&&line&&!live&&!savedNode){notice('源码已变化，无法跳到旧导图的位置。');return}
    if(!mounted||!sourceGroups.get(group.id))return
    await ensureFile(name)
    if(!mounted||!sourceGroups.get(group.id))return
    const originalGroup=sourceGroups.active().id
    rememberSecondary(group)
    sourceGroups.show(group.id,name)
    if(line)group.positions.set(name,{...group.positions.get(name),line,end:end??line})
    if(!reveal)sourceGroups.focus(originalGroup)
    renderGroups()
    const entry=compareEditors.get(group.id)
    if(line&&entry?.name===name)entry.paint(false,true)
    if(reveal){focusSourceGroup(group.id);entry?.tile.scrollIntoView({block:'nearest',inline:'nearest'})}
  }
  mapCompare=async name=>{
    if(sourceGroups.groups.length>=6)throw Error('源码栏最多六个分组，可先关闭一个分组。')
    await ensureFile(name)
    const group=sourceGroups.add(name)
    if(group)await openGroupFile(group,name)
  }
  const sourceDropHint=$('mapSourceDropHint'),sourceDropLabel=sourceDropHint.firstElementChild
  function dragZone(e){
    const r=groupWorkspace.getBoundingClientRect(),axis=groupAxis()
    const group=sourceGroups.get(e.target.closest('[data-source-group]')?.dataset.sourceGroup)??sourceGroups.active()
    const edge=axis==='row'?e.clientX>=r.right-Math.min(65,r.width*.16):
      (sourceGroups.groups.length===1?e.clientX>=r.right-Math.min(65,r.width*.19):e.clientY>=r.bottom-36)
    return {group,edge,axis,rect:r,valid:!edge||sourceGroups.groups.length<6}
  }
  groupWorkspace.ondragover=e=>{
    if(!draggedName||busy||pending){clearSourceGroupDrag();return}
    e.preventDefault();e.stopPropagation()
    const {group,edge,axis,rect,valid}=dragZone(e)
    e.dataTransfer.dropEffect=valid?(e.altKey?'copy':'move'):'none'
    if(!valid){clearSourceGroupDrag();return}
    const tile=edge?null:group.id==='main'?primaryTile:compareEditors.get(group.id)?.tile
    const previous=groupWorkspace.querySelector('.sourceGroupDrop')
    if(previous!==tile){
      previous?.classList.remove('sourceGroupDrop')
      tile?.classList.add('sourceGroupDrop')
    }
    const from=sourceGroups.get(draggedFrom)
    const label=edge?'松开新增源码分组':
      !from||from===group||e.altKey&&group.tabs.includes(draggedName)?'松开在此组打开':
      e.altKey?'松开复制到此组':'松开移到此组'
    if(label!==sourceDropLabel.textContent)sourceDropLabel.textContent=label
    sourceDropHint.dataset.kind=edge?(axis==='row'?'right':'bottom'):'group'
    if(!edge){
      // Center in the visible part of the target, not in its scrolled-off content.
      const box=tile?.getBoundingClientRect()??rect,panel=sourcePanel.getBoundingClientRect()
      const x=(Math.max(rect.left,box.left)+Math.min(rect.right,box.right))/2-panel.left
      const y=(Math.max(rect.top,box.top)+Math.min(rect.bottom,box.bottom))/2-panel.top
      sourceDropHint.style.setProperty('--source-drop-x',x+'px')
      sourceDropHint.style.setProperty('--source-drop-y',y+'px')
    }
    sourceDropHint.hidden=false
  }
  groupWorkspace.ondragleave=e=>{
    if(groupWorkspace.contains(e.relatedTarget))return
    const r=groupWorkspace.getBoundingClientRect()
    // WebKit can omit relatedTarget when crossing elements in the same pane.
    if(!e.relatedTarget&&e.clientX>r.left&&e.clientX<r.right&&e.clientY>r.top&&e.clientY<r.bottom)return
    clearSourceGroupDrag()
  }
  groupWorkspace.ondrop=e=>{
    if(!draggedName||busy||pending){clearSourceGroupDrag();return}
    e.preventDefault();e.stopPropagation()
    const name=draggedName,from=draggedFrom,copy=e.altKey,{group,edge,valid}=dragZone(e)
    clearDrag()
    if(!valid){notice('源码栏最多六个分组，可先关闭一个分组。');return}
    navigate(async()=>{
      await ensureFile(name)
      const source=sourceGroups.get(from)
      if(source?.id==='main')storePrimaryPosition();else if(source)rememberSecondary(source)
      const next=edge?sourceGroups.add(name):group
      if(!next)return
      sourceGroups.place(next.id,name,from,copy)
      if(source?.id==='main'&&!source.tabs.includes(displayed)){
        closeSource();displayed='';paintedText=null
        if(source.active)await openGroupFile(primary,source.active,false)
      }
      await openGroupFile(next,name)
    })
  }
  groupResizeObserver=new ResizeObserver(()=>{if(mounted)renderGroupFrame()})
  groupResizeObserver.observe(groupWorkspace)
  function clearImpact(){
    activeImpact=null;paintImpactPanel();paintImpactEdges();fit()
  }
  function openImpact(selection){
    return task(()=>showImpactReport(selection),'正在核对本地影响…')
  }
  async function showImpactReport({name,sha,line}){
    const snapshot=await api('function_impact',{name,sha,line})
    if(!mounted)return
    const result=snapshot.rows?javascriptImpact.report(snapshot,name,line):snapshot
    activeImpact={result,line}
    paintImpactPanel()
    paintImpactEdges()
    fit()
  }
  async function openImpactSource(at,closeDetail=false){
    const row=await api('read',{name:at.path})
    if(!mounted)return
    if(row.sha!==at.sha)throw Error('链接位置已变化，请重新扫描后再查看影响。')
    if(closeDetail)$('modal').close()
    location={name:at.path,line:at.line,end:at.end}
    await preview(at.path,at.line,at.end,0,row)
  }
  function paintImpactPanel(){
    const r=activeImpact?.result
    impactLayer.hidden=!r
    if(!r){impactLayer.replaceChildren();return}
    const points=[]
    const chip=(row,label)=>'<button type="button" data-impact-point="'+(points.push(row)-1)+'" title="'+
      esc(row.path+' · L'+row.line)+'">'+esc(label+' · '+base(row.path)+':'+row.line)+'</button>'
    const group=(label,role,rows,total,point,caption)=>'<div class="impactGroup" data-role="'+role+'"><b>'+
      label+' '+total+'</b>'+rows.slice(0,3).map(row=>chip(point(row),caption(row))).join('')+
      (total>Math.min(3,rows.length)?'<span>其余见明细</span>':'')+'</div>'
    const involved=new Map()
    for(const at of [r.function,...r.incoming.map(c=>c.site),...r.outgoing.map(c=>c.target),...r.effects.map(e=>e.site)])
      if(!involved.has(at.path))involved.set(at.path,at)
    impactLayer.innerHTML='<div class="impactLayerHead"><b>改动影响 · '+esc(r.function.name)+'</b>'+
      '<span class="grow"></span><button type="button" id="mapImpactDetails">查看明细</button>'+
      '<button type="button" id="mapImpactClear">清除高亮</button></div>'+
      group('上游','in',r.incoming,r.totals.incoming,c=>c.site,c=>c.name+(c.reference?'（组件引用）':''))+
      group('下游','out',r.outgoing,r.totals.outgoing,c=>c.target,c=>c.name+(c.reference?'（组件引用）':''))+
      group('涉及文件','files',[...involved.values()],involved.size,at=>at,()=> '源码')+
      group('待核实','unknown',r.unknown,r.totals.unknown,c=>c.site,c=>c.name)
    for(const b of impactLayer.querySelectorAll('[data-impact-point]'))
      b.onclick=()=>task(()=>openImpactSource(points[+b.dataset.impactPoint]),'正在打开源码…')
    $('mapImpactDetails').onclick=()=>showImpactDetails(r)
    $('mapImpactClear').onclick=()=>{
      clearImpact()
    }
  }
  function paintImpactEdges(){
    const svg=world.querySelector('svg.mapLines')
    svg?.querySelector('[data-impact-edges]')?.remove()
    const buttons=[...world.querySelectorAll('[data-node]')]
    for(const b of buttons){
      b.classList.remove('impactFocus','impactUpstream','impactDownstream','impactUnverified')
      const n=nodes[+b.dataset.node]
      b.title=n?.hint||[n?.title,n?.sub].filter(Boolean).join(' · ')
    }
    if(!svg||!activeImpact)return
    const {result:r,line}=activeImpact
    const locateAt=at=>at&&byPath.get(at.path)?.sha===at.sha?
      nodes.find(n=>n.file===at.path&&n.line===at.line):null
    const focus=locateAt({...r.function,line})||locateAt(r.function)
    const decorate=(n,role,label)=>{
      if(!n)return
      const b=buttons[n.id]
      if(b&&!b.classList.contains(role)){b.classList.add(role);b.title+=' · '+label}
    }
    decorate(focus,'impactFocus','当前影响分析')
    const edges=[],drawn=new Set()
    const add=(from,to,role,reference)=>{
      if(!from||!to||from===to||edges.length>=24)return
      const key=[from.id,to.id,role,reference].join(':')
      if(drawn.has(key))return
      drawn.add(key)
      const sign=Math.sign(to.x-from.x)||1
      const x=from.x+sign*(from.w/2+2),X=to.x-sign*(to.w/2+3)
      const bend=from.x===to.x?(sign===1?Math.max(x,X)+36:Math.min(x,X)-36):(x+X)/2
      const path=from.x===to.x?'M'+x+' '+from.y+' C'+bend+' '+from.y+' '+bend+' '+to.y+' '+(to.x+sign*(to.w/2+3))+' '+to.y:
        'M'+x+' '+from.y+' C'+bend+' '+from.y+' '+bend+' '+to.y+' '+X+' '+to.y
      edges.push('<path data-impact-edge="'+role+'" d="'+path+'"'+(reference?' stroke-dasharray="5 4"':'')+
        ' marker-end="url(#impact-arrow-'+role+')" />')
    }
    for(const c of r.incoming){
      const n=locateAt(c.caller)||locateAt(c.site)
      decorate(n,'impactUpstream',c.reference?'上游静态组件引用':'已核对上游')
      add(n,focus,'in',c.reference)
    }
    for(const c of r.outgoing){
      const n=locateAt(c.target)
      decorate(n,'impactDownstream',c.reference?'下游静态组件引用':'已核对下游')
      add(focus,n,'out',c.reference)
    }
    for(const c of r.unknown)decorate(locateAt(c.site),'impactUnverified','有待核实调用')
    if(edges.length){
      svg.insertAdjacentHTML('beforeend','<g data-impact-edges><defs>'+
        '<marker id="impact-arrow-in" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="5" markerHeight="5" orient="auto"><path d="M0 0L10 5L0 10z" fill="#1a58bd"/></marker>'+
        '<marker id="impact-arrow-out" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="5" markerHeight="5" orient="auto"><path d="M0 0L10 5L0 10z" fill="#087b5b"/></marker>'+
        '</defs>'+edges.join('')+'</g>')
    }
  }
  function showImpactDetails(result){
    const js=!!result.language
    const links=[]
    const link=(at,label='')=>{
      const index=links.push(at)-1
      const place=at.path+' L'+at.line+(at.end>at.line?'–'+at.end:'')
      return '<button type="button" class="impactLink" data-impact-link="'+index+'" title="'+esc(place)+'">'+
        esc(label?label+' · '+place:place)+'</button>'
    }
    const tag=(s)=>'<small>'+esc(s)+'</small>'
    const list=(title,rows,total,render,open=true)=>{
      if(!rows.length)return ''
      const limit=open?Math.min(6,rows.length):rows.length
      const items=rs=>'<ul>'+rs.map(render).map(s=>'<li>'+s+'</li>').join('')+'</ul>'
      const tail=rows.length>limit?'<details><summary>其余 '+(rows.length-limit)+' 项</summary>'+items(rows.slice(limit))+'</details>':''
      return '<details class="indexDetails"'+(open?' open':'')+'><summary>'+esc(title)+'（'+total+'）</summary>'+
        items(rows.slice(0,limit))+tail+(total>rows.length?tag('仅列出前 '+rows.length+' 项'):'')+'</details>'
    }
    const {function:fn,incoming,outgoing,effects,branches,unknown,parsed,candidateCount,scanLimited,totals}=result
    modal('改代码前看影响',
      '<div class="functionImpact"><p><strong>'+esc(fn.name)+'</strong></p><div>'+link(fn,'函数定义')+'</div>'+
      '<p>已解析 '+parsed+' / '+candidateCount+' 份候选 '+(result.language||'Python')+' 源码'+(scanLimited?'（仅扫描部分项目）':'')+
      '。这是当前磁盘版本的静态证据，不运行代码，不调用模型。</p>'+
      list('关键条件与后续行为',branches,branches.length,v=>esc(v.text)+'<div>'+v.links.map(at=>link(at,at.name)).join(' ')+'</div>')+
      list('可见读写（含直接调用）',effects,totals.effects,e=>'<b>'+esc(e.action)+'</b> '+esc(e.what)+
        (e.via?tag('经 '+e.via+'；仅当该调用发生'):'')+(e.condition?tag(e.condition):'')+
        '<div>'+link(e.site)+(e.evidence?' '+link(e.evidence,'列名依据'):'')+'</div>')+
      (incoming.length?list(js?'已核对的上游调用或组件引用':'谁直接调用它',incoming,totals.incoming,c=>link(c.site,c.name)+tag(c.kind)):
        '<p>当前范围未定位直接调用方，不代表没有调用。</p>')+
      list(js?'已核对的下游调用或组件引用':'它直接调用什么',outgoing,totals.outgoing,c=>'<b>'+esc(c.name)+'</b> '+tag(c.kind)+
        '<div>'+link(c.site,'调用处')+' '+link(c.target,'定义处')+'</div>',false)+
      list('未核实的对象、外部或动态调用',unknown,totals.unknown,c=>link(c.site,c.name)+tag(c.kind),false)+
      '<p class="impactCaution">'+(js?'只核对本地静态关系；JSX 组件引用不是直接调用。动态派发、别名路径、聚合转导出、CommonJS 跨文件调用和实际运行结果仍待验证。':
        '无法确认的运行时分派、间接调用、保存是否成功或是否回滚，仍待运行验证。')+'</p></div>',
      ()=>{},'关闭')
    $('cancel').hidden=true
    for(const b of $('body').querySelectorAll('[data-impact-link]'))
      b.onclick=()=>task(()=>openImpactSource(links[+b.dataset.impactLink],true),'正在打开源码…')
  }
  $('sourceAnalyse').onclick=()=>{if(displayed)coverageActions.only(displayed)}
  pair.style.setProperty('--source-width',mapSourceRatio+'%')
  pair.style.setProperty('--study-width',mapStudyRatio+'%')
  function splitLimits(){
    const available=pair.clientWidth
    const gutter=(grip.hidden?0:Math.max(12,grip.offsetWidth))+(!rails.source.hidden?28:0)
    const minimum=Math.min(200,available*.4)
    const graphFloor=Math.min(265,available*.54)
    pair.style.setProperty('--map-divider-reserve',(graphFloor+gutter)+'px')
    return {available,minimum,maximum:Math.max(minimum,available-graphFloor-gutter)}
  }
  function sourceGripValue(){
    const {available,minimum,maximum}=splitLimits()
    if(!available)return
    const pc=v=>Math.round(v/available*100)
    grip.setAttribute('aria-valuemin',pc(minimum))
    grip.setAttribute('aria-valuemax',pc(maximum))
    grip.setAttribute('aria-valuenow',pc(study.clientWidth))
    grip.setAttribute('aria-valuetext','面板宽 '+study.clientWidth+' 像素')
  }
  function resizeStudy(width){
    const {available,minimum,maximum}=splitLimits()
    if(!available)return
    const ratio=100*Math.max(minimum,Math.min(maximum,width))/available
    if(three)mapSourceRatio=ratio
    else mapStudyRatio=ratio
    pair.style.setProperty(three?'--source-width':'--study-width',ratio+'%')
    sourceGripValue()
  }
  let splitDrag=null
  function finishSplit(){
    splitDrag=null;grip.classList.remove('dragging')
  }
  grip.onpointerdown=e=>{
    if(e.button!==0||grip.hidden)return
    e.preventDefault()
    splitDrag={id:e.pointerId,x:e.clientX,width:study.clientWidth}
    grip.classList.add('dragging')
    grip.setPointerCapture(e.pointerId)
    // Drive from the hit position, not from the left or right side of the
    // separator, so grabbing either edge cannot make the panes jump.
  }
  grip.onpointermove=e=>{
    if(splitDrag?.id===e.pointerId)resizeStudy(splitDrag.width+splitDrag.x-e.clientX)
  }
  grip.onpointerup=grip.onpointercancel=grip.onlostpointercapture=finishSplit
  grip.ondblclick=()=>resizeStudy(pair.clientWidth*(three ? .38 : .40))
  grip.onkeydown=e=>{
    if(!['ArrowRight','ArrowLeft','Home','End'].includes(e.key))return
    e.preventDefault()
    resizeStudy(e.key==='Home'?0:e.key==='End'?pair.clientWidth:
      study.clientWidth+(e.key==='ArrowLeft'?18:-18))
  }
  previewMapFile=name=>openGroupFile(sourceGroups.containing(name),name)
  const pages=new Map(),closed=new Set()
  const node=(x,y,w,h,title,sub,kind,style,action,extra={})=>{
    const n={id:nodes.length,x,y,w,h,title,sub,kind,style,action,...extra}
    nodes.push(n);return n
  }
  const link=(a,b,opts={})=>links.push({a,b,...opts})
  function suggestMapQuestion(){
    const step=view===6?routeSteps[routeIndex]:null
    const route=step&&canJump(step.file)&&(!displayed||pane.hidden||displayed===step.file)?step:null
    const target=route?.file||mapFocus
    const file=target?base(target):''
    const at=file.length<=24&&!/[\x00-\x1f\u202a-\u202e]/.test(file)?file:''
    const prefix=at?at+' ':''
    if(route){
      const line=displayed===target&&!pane.hidden?activeLine:route.line
      const question=line!==route.line?'这行代码会怎样影响后面的结果？':({
        '去重':'哪些列决定是否重复，重复时保留哪一行？','去除缺失值':'哪些数据会被删掉，能举一行例子吗？',
        '按条件筛选':'正好等于边界值的数据会被保留吗？','读取 Excel':'读的是哪张表，表头是哪一行？',
        '转换数值':'遇到文字或空值时会怎样处理？'
      })[route.title]||{
        '输入':'这里读到的值接下来传给了谁？','条件':'条件成立和不成立时，分别会走哪条路？',
        '循环':'每一轮改变了什么，何时退出循环？','输出':'这个输出值从哪里来？',
        '返回':'返回值交给了谁，什么时候会提前结束？','异常':'什么输入会触发异常，程序如何处理？',
        '处理':'这一步处理前后，数据有什么变化？','事件':'什么操作会触发这个回调？',
        '入口':'程序从这里开始，接着会执行什么？','函数':'这个函数接收什么，返回什么？'
      }[route.type]||'能用例子讲讲这一步如何处理数据吗？'
      mapHint=prefix+'第 '+line+' 行，'+question
    }else{
      mapHint=at?at+' 负责什么功能，和哪些模块有关？':'这个项目有哪些主要功能，分别在哪里实现？'
    }
  }
  function setFocus(name){mapFocus=name||'';suggestMapQuestion();updateContext()}
  function transform(){
    remember()
    world.style.transform='translate('+dx+'px,'+dy+'px) scale('+scale+')'
    $('zoomLabel').textContent=Math.round(100*scale)+'%'
  }
  let detailed=false,scrollable=false
  function fit(full=false){
    if(!stage.clientWidth||!bounds)return
    const {left,right,top,bottom}=bounds
    scale=Math.max(.12,Math.min(1.22,(stage.clientWidth-42)/(right-left),(stage.clientHeight-82)/(bottom-top)))
    if(view===6&&compactRoute&&full!==true)scale=Math.max(scale,Math.min(.79,(stage.clientWidth-18)/(right-left)))
    scrollable=detailed&&full!==true&&(scale<.79||view===6&&scale*(bottom-top)>stage.clientHeight-50)
    if(scrollable)scale=view===6||view===4?Math.min(.86,(stage.clientWidth-16)/(right-left)):Math.min(.94,Math.max(.79,(stage.clientWidth-44)/(right-left)))
    dx=stage.clientWidth/2-(left+right)*scale/2
    dy=(stage.clientHeight-40)/2-(top+bottom)*scale/2
    if(scrollable){
      if((bottom-top)*scale>stage.clientHeight-60)dy=18-top*scale
      if((right-left)*scale>stage.clientWidth-15)dx=stage.clientWidth/2-nodes[0].x*scale
    }
    stage.classList.toggle('scrollGraph',scrollable)
    transform()
  }
  function zoom(next,x=stage.clientWidth/2,y=stage.clientHeight/2){
    next=Math.min(2.8,Math.max(.12,next))
    dx=x-(x-dx)*next/scale;dy=y-(y-dy)*next/scale;scale=next;transform()
  }
  function renderCanvas(){
    const all=nodes.concat(labels)
    bounds={left:Math.min(...all.map(n=>n.x-n.w/2)),right:Math.max(...all.map(n=>n.x+n.w/2)),
      top:Math.min(...all.map(n=>n.y-n.h/2)),bottom:Math.max(...all.map(n=>n.y+n.h/2))}
    // The connector in the stacked layout extends left of the topic buttons.
    if(view===6&&compactRoute)bounds.left=Math.min(bounds.left,-192)
    if(view===4&&layout==='stack')bounds.left=Math.min(bounds.left,78)
    const defs=Object.entries(palette).map(([key,c])=>'<marker id="tip-'+key+'" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="5" markerHeight="5" orient="auto"><path d="M0 0L10 5L0 10z" fill="'+c+'"/></marker>').join('')
    const paths=links.map(({a,b,vertical,arrow,dash,kind,path})=>{
      const k=kind||b.kind
      if(!path){
        if(vertical){
          const x=a.x,y=a.y+a.h/2,X=b.x,Y=b.y-b.h/2-2,m=(y+Y)/2
          path='M'+x+' '+y+'C'+x+' '+m+' '+X+' '+m+' '+X+' '+Y
        }else{
          const sign=Math.sign(b.x-a.x)||1
          const x=a.x+sign*a.w/2,X=b.x-sign*(b.w/2+1),m=(x+X)/2
          path='M'+x+' '+a.y+'C'+m+' '+a.y+' '+m+' '+b.y+' '+X+' '+b.y
        }
      }
      return '<path data-link="'+a.id+'-'+b.id+'" d="'+path+'" stroke="'+palette[k]+'" stroke-width="'+(arrow?1.9:2.8)+'" '+(dash?'stroke-dasharray="5 4" ':'')+(arrow?'marker-end="url(#tip-'+k+')"':'')+'/>'
    }).join('')
    const place=n=>'left:'+(n.x-n.w/2)+'px;top:'+(n.y-n.h/2)+'px;width:'+n.w+'px;height:'+n.h+'px;--tone:'+palette[n.kind]
    world.innerHTML='<svg class="mapLines" width="1" height="1" fill="none" aria-hidden="true"><defs>'+defs+'</defs>'+paths+'</svg>'+
      nodes.map(n=>'<button data-node="'+n.id+'" class="mapNode '+n.style+'" style="'+place(n)+'" title="'+esc(n.hint||[n.title,n.sub].filter(Boolean).join(' · '))+'"'+
        (n.file?' data-map-file="'+esc(n.file)+'"':'')+(n.staticType?' data-flow-kind="'+n.staticType+'"':'')+(n.symbol!==undefined?' data-symbol="'+n.symbol+'"':'')+
        (n.chapter!==undefined?' data-chapter="'+n.chapter+'"':'')+
        (n.step!==undefined?' data-step="'+n.step+'"':'')+
        (n.open!==undefined?' aria-expanded="'+n.open+'"':'')+'>'+
        (n.step!==undefined?'<i>'+(n.step+1)+'</i>':'')+
        (n.style==='topic'||n.style==='hub'?mark(n.kind):'')+'<span><b>'+esc(n.title)+'</b>'+(n.sub?'<small>'+esc(n.sub)+'</small>':'')+'</span>'+
        (n.style==='topic'?'<i>'+(n.open?'−':'+')+'</i>':'')+'</button>').join('')+
      labels.map(l=>'<span class="edgeLabel" style="'+place(l)+'">'+esc(l.title)+'</span>').join('')
    for(const b of world.querySelectorAll('[data-node]')){
      const n=nodes[+b.dataset.node]
      b.onclick=()=>{
        if(busy&&!(coverageActions.needsPlan&&view===4))return
        n.action?.(n)
      }
      b.onfocus=()=>{
        if(!b.matches(':focus-visible'))return
        const x=dx+scale*n.x,y=dy+scale*n.y
        if(x<0||y<0||x>stage.clientWidth||y>stage.clientHeight){
          dx=stage.clientWidth/2-scale*n.x;dy=stage.clientHeight/2-scale*n.y;transform()
        }
      }
    }
    paintImpactEdges()
    fit()
  }
  function highlight(n,center=false){
    for(const b of world.querySelectorAll('[data-node]'))b.classList.toggle('selectedNode',+b.dataset.node===n?.id)
    for(const edge of world.querySelectorAll('[data-link]'))edge.classList.toggle('mapHot',edge.dataset.link.split('-').includes(String(n?.id)))
    if(n&&center){
      const x=dx+scale*n.x,y=dy+scale*n.y
      if(x<scale*n.w/2||x>stage.clientWidth-scale*n.w/2||y<scale*n.h/2||y>stage.clientHeight-scale*n.h/2-40){
        dx=stage.clientWidth/2-scale*n.x;dy=(stage.clientHeight-40)/2-scale*n.y;transform()
      }
    }
  }
  const signature=JSON.stringify(files.map(f=>[f.path,f.sha]).sort(([a],[b])=>a.localeCompare(b)))
  const saved=mapBookmark?.project===project&&mapBookmark.bucket===data.atlas.bucket&&
    (mapBookmark.signature===signature||snapshot&&mapBookmark.state?.revision===mapRevision)?mapBookmark:null
  let saveTimer,restoring=true
  const owner=project,workspace=owner.workspace,pos=saved?.state||data.atlas.saved||{}
  const list=k=>Array.isArray(pos[k])?pos[k]:[]
  const pairs=k=>list(k).filter(v=>Array.isArray(v)&&v.length===2)
  let lastState
  const progress=routeProgress(list('done'))
  const previous=new Map(pairs('routeCursors'))
  // Older versions kept a cursor per scope. Only resume an exact source match.
  const legacy=pos.routePath===':project:'?':project:'+(pos.wholeEntry||''):pos.routePath
  let projectCursor=pos.projectCursor||previous.get(legacy)
  const scoped=!!(cover.scope||cover.only||cover.offset)
  function remember(now=false){
    if(!mounted||restoring||coverageActions.needsPlan)return
    clearTimeout(saveTimer)
    const write=()=>{
      if(!mounted||project?.workspace!==workspace)return
      const state={revision:mapRevision,view,layout,scale,dx,dy,width:stage.clientWidth,height:stage.clientHeight,
        source:pane.hidden?'':displayed,line:activeLine,end:activeEnd,closed:[...closed],pages:[...pages],
        done:[...progress],projectCursor,answers:[...answers]}
      lastState=state
      api('map_position',{workspace,bucket:data.atlas.bucket,state}).catch(()=>notice('阅读进度未能保存到本机。'))
    }
    if(now)write()
    else saveTimer=setTimeout(write,350)
  }
  // A search result always opens the exact line, never a separate diagram.
  let architectureFocus=null
  function locate(p){
    if(!byPath.has(p.file)&&!p.savedNode)return
    if(view===6&&(!snapshot||p.savedNode)){
      const i=routeSteps.findIndex(s=>s.file===p.file&&s.line===p.line)
      if(i>=0){goStep(i);return}
    }
    location={name:p.file,line:p.line,end:p.end,savedNode:p.savedNode}
    if(view===4){
      const groups=[...knowledge.groups]
      const exact=groups.flatMap(([,group])=>group).find(n=>n.file===p.file&&n.line===p.line)
      architectureFocus=snapshot&&!p.savedNode?p:{...exact,...p}
      const match=n=>n.file===p.file&&(!exact||n.line===p.line)
      for(const [key,group] of groups){
        const i=group.findIndex(match)
        if(i<0)continue
        if(closed.delete(key)||(pages.get(key)||0)!==Math.floor(i/5)){
          pages.set(key,Math.floor(i/5));paint(4)
        }
        break
      }
      const n=nodes.find(match)
      if(n)highlight(n,true)
      describeSelection(architectureFocus)
    }
    preview(p.file,p.line,p.end,0,null,p.savedNode)
  }
  function describeSelection(p){
    const title=p.title||base(p.file)
    details.innerHTML='<div class="mapDetailsHeader"><strong title="'+esc(title)+'">'+esc(title)+'</strong>'+
      '<span id="architectureImpact"></span></div><p>'+esc(p.detail||p.file)+'</p>'
    detailImpact($('architectureImpact'),p.file,p.line,p.savedNode)
    if(p?.target&&canJump(p.file)&&canJump(p.target.path)){
      const link=document.createElement('button')
      link.textContent='查看 '+p.call+' 定义 · '+base(p.target.path)+' L'+p.target.line
      link.onclick=()=>{
        location={name:p.target.path,line:p.target.line,savedNode:p.savedNode}
        preview(location.name,location.line,location.line,0,null,p.savedNode)
      }
      details.append(link)
    }else if(p?.call)details.append('推测 · '+p.call+' 的目标尚未核实')
  }
  body.onclick=e=>{
    const row=e.target.closest('.sourceRow')
    if(!row||!displayed||editing||diskText!==paintedText||getSelection()?.toString())return
    const line=+row.dataset.line
    if(liveSource){currentSource(displayed,line);return}
    if(view===6){
      const i=routeSteps.findIndex(s=>s.file===displayed&&s.line===line)
      if(i>=0)goStep(i)
      else preview(displayed,line)
      return
    }
    locate({file:displayed,line})
  }
  // Keep both source and graph visible as the split pane changes width.
  const featureLayout=()=>stage.clientWidth<510?'stack':stage.clientWidth<880?'right':'both'
  let layout
  let overview=data.atlas.plan?.overview||''
  let lastModules=''
  box.updateAnalysis=state=>{
    const key=JSON.stringify([state.modules,state.summary])
    if(key===lastModules||!mounted)return
    lastModules=key
    overview=state.summary
    knowledge.setModules(state.modules)
    $('atlasSearch').hidden=!knowledge.groups.size
    paint(4)
  }
  function functional(){
    layout=featureLayout()
    const sections=[...knowledge.groups.entries()].sort((a,b)=>b[1].length-a[1].length)
    $('analysisWaiting')?.remove()
    if(!sections.length){
      bounds=null
      scrollable=false
      const waiting=document.createElement('div')
      waiting.id='analysisWaiting'
      waiting.innerHTML='<small>LEARN CODE　 /　 CODEX</small><strong>功能架构</strong><p id="analysisText"></p>'
      stage.prepend(waiting)
      $('analysisText').textContent=$('mapJob')?.querySelector('[role=status]')?.textContent||'此范围尚无已核验的功能模块。'
      world.replaceChildren()
      details.textContent=scoped?'此范围尚无 Codex 分析。点击「学习路线」返回完整项目。':'等待 Codex 返回已核验的功能架构。'
      $('mapCoach').querySelector('p').textContent='确认源码范围后开始分析。已完成的模块会逐批显示。'
      $('mapStepTip').textContent=''
      return
    }
    const root=node(0,0,197,70,projectData.name,sections.length+' 个主题 · '+sections.reduce((n,[,g])=>n+g.length,0)+' 个节点','root','hub',()=>{
      pages.clear()
      if(closed.size)closed.clear()
      else for(const k of knowledge.groups.keys())closed.add(k)
      paint(4)
    })
    const sides=[[],[]],weights=[0,0]
    const limit=5
    for(const [i,[key,group]] of sections.entries()){
      const sign=layout==='both'&&weights[0]<=weights[1]?0:1
      const open=!closed.has(key),page=pages.get(key)||0
      const leaves=open?group.slice(page*limit,page*limit+limit):[]
      const h=Math.max(1,leaves.length+Number(open&&group.length>limit))*78
      sides[sign].push({key,group,leaves,open,page,h,kind:['source','entry','test','config','doc'][i%5]})
      weights[sign]+=h+32
    }
    if(layout==='stack'){
      root.x=204
      root.y=-(weights[1]-32)/2-52
      root.h=54
    }
    for(const [i,parts] of sides.entries()){
      let y=-(weights[i]-32)/2
      const sign=i?1:-1
      for(const {key,group,leaves,open,page,h,kind} of parts){
        const section=node(sign*202,y+h/2,143,48,key+'  '+group.length,'',kind,'topic',()=>{
          if(open)closed.add(key);else closed.delete(key)
          paint(4)
        },{open})
        if(layout==='stack'){
          const y=section.y
          link(root,section,{path:'M110 '+root.y+' H91 Q78 '+root.y+' 78 '+(root.y+13)+' V'+(y-13)+' Q78 '+y+' 91 '+y+' H131'})
        }else link(root,section)
        for(const [j,p] of leaves.entries()){
          const old=moved.has(p.file)||p.savedNode&&!canJump(p.file)
          const leaf=node(sign*418,y+39+j*78,214,61,p.title,base(p.file)+(old?' · 旧位置':''),kind,'leaf feature',n=>{
            highlight(n);location={name:p.file,line:p.line,end:p.end,savedNode:p.savedNode}
            architectureFocus=p
            describeSelection(p)
            preview(p.file,p.line,p.end,0,null,p.savedNode)
          },{...p,hint:p.file+(old?' · 源码位置已失效':' · L'+p.line)})
          link(section,leaf)
        }
        if(open&&group.length>limit)link(section,node(sign*418,y+h-39,165,38,'下一组  '+(page+1)+' / '+Math.ceil(group.length/limit),'',kind,'more',()=>{
          pages.set(key,(page+1)%Math.ceil(group.length/limit));paint(4)
        }))
        y+=h+32
      }
    }
    detailed=true
    renderCanvas()
    if(architectureFocus){
      highlight(nodes.find(n=>n.file===architectureFocus.file&&n.line===architectureFocus.line))
      describeSelection(architectureFocus)
      return
    }
    if(!pane.hidden){
      const exact=nodes.find(n=>n.file===displayed&&n.line===activeLine)
      highlight(exact||nodes.find(n=>n.file===displayed))
      if(exact){
        architectureFocus=exact
        describeSelection(exact)
        return
      }
    }
    details.innerHTML='<strong>Codex · '+(data.atlas.plan?'功能架构':'阶段结果')+'</strong><p>'+esc(overview)+'</p>'
  }
  function findItem(){
    modal('定位源码','<input type="search" id="atlasQuery" placeholder="搜索文件、函数、类或功能"><div id="atlasResults"></div>',()=>matches[0]&&locate(matches[0]),'打开首项')
    let matches=[]
    const update=()=>{
      const term=$('atlasQuery').value.trim().toLowerCase()
      matches=knowledge.search.filter(p=>(p.title+' '+p.type+' '+p.file).toLowerCase().includes(term)).slice(0,65)
      $('atlasResults').innerHTML=matches.map((p,i)=>'<button data-result="'+i+'">'+esc(p.type+' · '+p.title)+'<small>'+esc(p.file+' L'+p.line)+'</small></button>').join('')||'<p>没有匹配项</p>'
      for(const b of $('atlasResults').children)b.onclick=()=>{if(b.dataset.result){$('modal').close();locate(matches[+b.dataset.result])}}
    }
    $('atlasQuery').oninput=update;$('atlasQuery').focus();update()
  }
  // The route stays on this canvas while its selected source changes.
  let routeSteps=[],routeIndex=0,compactRoute=false,guide=null
  function openRoute(){
    if(scoped)return coverageActions.whole()
    if(view!==6)paint(6)
    else goStep(routeIndex)
  }
  let course,visiblePage=''
  const answers=new Map(pairs('answers'))
  const answerKey=s=>s.key+'|'+JSON.stringify([s.quiz?.question,s.quiz?.yes,s.quiz?.no])
  function routeView(){
    if(!course){
      if(!data.atlas.plan)return
      course=readingCourse({main:[],byPath,groups:knowledge.groups,entries,deps:data.atlas.deps,
        plan:data.atlas.plan,limited:cover.more||cover.scanLimited,workflow,snapshot:previousSources})
      routeSteps=course.steps
    }
    if(!routeSteps.length){
      node(0,0,218,68,'整个项目','暂无可识别的源码','root','origin',()=>{})
      renderCanvas()
      details.textContent='请点击上方的源码覆盖数量，检查纳入分析的文件。'
      return
    }
    guide=course.guide
    $('routeGoal').title=course.summary
    const original=course.chapters.find(c=>c.ai)?.steps[0]
    const cursor=workflow.length&&!progress.size&&!answers.size&&projectCursor===original?.key?null:projectCursor
    const current=resumeStep(routeSteps,progress,cursor)
    compactRoute=stage.clientWidth<510
    visiblePage=''
    details.innerHTML='<div class="routeLesson" aria-live="polite"><div class="mapDetailsHeader">'+
      '<b id="routeTitle"></b><span id="routeImpact"></span></div><small id="routeHelp"></small></div>'+
      '<div class="routeControls"><label><input type="checkbox" id="routeDone">已读</label><span class="grow"></span>'+
      '<button class="line" id="routePrev">← 上一步</button><button class="primary" id="routeNext">下一步 →</button></div>'
    $('routePrev').onclick=()=>goStep(routeIndex-1)
    $('routeNext').onclick=()=>{
      if(routeIndex+1<routeSteps.length){goStep(routeIndex+1);return}
      if($('routeReview')){routeStatus();return}
      const check=document.createElement('div')
      check.id='routeReview'
      const wrong=routeSteps.filter(s=>s.quiz&&answers.get(answerKey(s))==='retry')
      const passed=routeSteps.filter(s=>s.quiz&&answers.get(answerKey(s))==='pass').length
      const questions=routeSteps.filter(s=>s.quiz).length
      if(wrong.length){
        const focus=wrong[0]
        guide={focus,task:focus.quiz.question,answer:focus.quiz.reason}
      }else guide=course.guide
      check.innerHTML='<b>'+(questions?'自测答对 '+passed+' / '+questions+'　':'')+(wrong.length?'回顾易错点 '+wrong.length+' 处':'试着回答')+'</b><p>'+esc(guide.task)+'</p><details><summary>核对思路</summary>'+
        '<p>'+esc(guide.answer)+'</p><button class="line" id="reviewSource">回看 '+esc(base(guide.focus.file))+' 第 '+guide.focus.line+' 行</button></details>'
      details.querySelector('.routeLesson').hidden=true
      details.querySelector('.routeControls label').hidden=true
      details.prepend(check)
      $('reviewSource').onclick=()=>goStep(routeSteps.indexOf(guide.focus))
      $('routeNext').textContent='返回路线'
      $('routePrev').hidden=true
      details.scrollTop=0
    }
    $('routeDone').onchange=e=>{
      const step=routeSteps[routeIndex]
      if(e.target.checked)progress.add(step.key)
      else progress.delete(step.key)
      routeStatus()
      remember(true)
    }
    detailed=true
    goStep(routeSteps.indexOf(current),false)
  }
  // Show the whole syllabus and expand the current chapter. Only layout is
  // paginated; the course itself is never truncated to fit the canvas.
  function drawCourse(){
    const active=routeSteps[routeIndex].chapter,chapters=course.chapters
    const small=routeSteps.length<=6
    const page=Math.floor((routeIndex-chapters[active].start)/6)
    const key=small?'all':active+'-'+page
    if(visiblePage===key)return
    visiblePage=key
    nodes=[];links=[];labels=[]
    const offset=small?0:Math.min(page*6,Math.max(0,chapters[active].steps.length-6))
    const shown=chapters.map((c,i)=>small?c.steps:i===active?c.steps.slice(offset,offset+6):[])
    const stride=compactRoute?64:72
    const heights=shown.map(list=>Math.max(1,list.length)*stride)
    const total=heights.reduce((a,b)=>a+b,0)
    const hx=compactRoute?0:-198
    const root=node(hx,compactRoute?-total/2-34:0,compactRoute?140:128,compactRoute?46:68,'整个项目','已读 0 / '+routeSteps.length,'root','origin routeHub',()=>goStep(routeIndex))
    let y=-total/2
    for(const [i,c] of chapters.entries()){
      const leaves=shown[i],mid=y+heights[i]/2
      const topic=node(compactRoute?-104:-26,mid,compactRoute?137:150,52,c.title,'第 '+(i+1)+' 章','entry','chapterNode',()=>{
        const target=resumeStep(c.steps,progress,null)
        goStep(c.start+c.steps.indexOf(target))
      },{chapter:i,hint:c.goal})
      link(root,topic,compactRoute?{path:'M-66 '+root.y+' H-190 V'+mid+' H-172'}:{})
      for(const [j,s] of leaves.entries()){
        const step=c.start+offset+j
        const kind=['输入','入口','接口','事件'].includes(s.type)?'source':
          ['输出','返回','测试验证'].includes(s.type)?'entry':['条件','循环','异常'].includes(s.type)?'config':'test'
        const sub=base(s.file)+(canJump(s.file)?' · L'+s.line:' · 旧位置')
        const leaf=node(compactRoute?81:178,y+(j+.5)*stride,compactRoute?186:200,compactRoute?54:60,s.title,sub,kind,'routeStep',
          ()=>goStep(step),{file:s.file,line:s.line,step,hint:s.title+' · '+s.file+' L'+s.line})
        link(topic,leaf)
      }
      y+=heights[i]
    }
    renderCanvas()
  }
  function teach(step){
    const c=course.chapters[step.chapter],coach=$('mapCoach')
    const q=step.quiz,id=answerKey(step),answered=answers.get(id)
    const top=routeIndex===0
    const lead=top?course.summary:''
    const caption=top?'从一个任务开始':'第 '+(step.chapter+1)+' 章 · '+c.title
    const extra=top&&course.limited?' 当前仅覆盖已索引的部分。':''
    const scope=top&&data.atlas.plan?.files?'Codex 阅读了 '+data.atlas.plan.files+' 份源码片段 · 本批索引 '+cover.included+' 份源码':''
    const order=q&&((step.line+step.file.length)%2===0?[q.yes,q.no]:[q.no,q.yes])
    const branches=(step.branch||[]).map(a=>'<button class="branchJump" data-jump="'+a.line+'">'+'查看'+a.label+'分支</button>').join('')
    coach.innerHTML='<h3>'+esc(caption)+'</h3>'+(lead?'<p>'+esc(lead+extra)+'</p>':'')+(scope?'<small id="routeCoverage">'+esc(scope)+'</small>':'')+
      '<div class="teachNote"><b>为什么读这里</b><p>'+esc(step.why)+'</p>'+branches+'</div>'+
      (q?'<div id="stepQuiz"><b>试一试</b><p>'+esc(q.question)+'</p><div class="quizOptions">'+
        order.map((v,i)=>'<button class="line" data-choice="'+i+'">'+esc(v)+'</button>').join('')+
        '</div><div id="quizFeedback" aria-live="polite"></div></div>':'')+
      '<p id="mapStepTip">'+esc(step.transition)+'</p>'
    for(const b of coach.querySelectorAll('[data-jump]'))b.onclick=()=>{
      const line=+b.dataset.jump
      location={name:step.file,line,savedNode:!!snapshot};preview(step.file,line,line,0,null,!!snapshot)
    }
    const feedback=state=>{
      const area=$('quizFeedback')
      area.className=state==='pass'?'pass':'retry'
      area.textContent=state==='pass'?'答对了。'+q.reason:'再想一下。'+q.hint
      if(state==='retry'){
        const back=document.createElement('button')
        back.className='branchJump';back.textContent='回看第 '+step.line+' 行'
        back.disabled=!canJump(step.file)
        back.onclick=()=>preview(step.file,step.line,step.end,0,null,!!snapshot)
        area.append(back)
      }
      for(const b of coach.querySelectorAll('[data-choice]')){
        b.classList.toggle('correct',state==='pass'&&order[b.dataset.choice]===q.yes)
        b.classList.toggle('incorrect',state==='retry'&&order[b.dataset.choice]!==q.yes)
        b.disabled=state==='pass'
      }
    }
    if(q&&answered)feedback(answered)
    for(const b of coach.querySelectorAll('[data-choice]'))b.onclick=()=>{
      const state=order[b.dataset.choice]===q.yes?'pass':'retry'
      answers.set(id,state);feedback(state);remember(true)
      $('quizFeedback').scrollIntoView({block:'nearest'})
    }
    if(mode==='ask'&&!$('chatTurns').children.length)$('chat').scrollTop=0
  }
  function routeStatus(){
    const step=routeSteps[routeIndex]
    const count=routeSteps.length,done=routeSteps.filter(s=>progress.has(s.key)).length
    const hub=world.querySelector('.routeHub')
    hub.querySelector('small').textContent=done===count?'全部读完 ✓':'已读 '+done+' / '+count
    for(const b of world.querySelectorAll('[data-chapter]')){
      const i=+b.dataset.chapter,c=course.chapters[i]
      const n=c.steps.filter(s=>progress.has(s.key)).length
      b.classList.toggle('activeChapter',step.chapter===i)
      b.querySelector('small').textContent='第 '+(i+1)+' 章 · '+n+' / '+c.steps.length
    }
    hub.title='定位当前步骤 · 已读 '+done+' / '+count
    for(const b of world.querySelectorAll('[data-step]')){
      const i=+b.dataset.step,learned=progress.has(routeSteps[i].key)
      b.classList.toggle('learned',learned)
      b.setAttribute('aria-current',i===routeIndex?'step':'false')
      b.setAttribute('aria-label','第 '+(i+1)+' 步 '+routeSteps[i].title+(learned?' 已读':''))
    }
    $('routeReview')?.remove()
    details.querySelector('.routeLesson').hidden=false
    details.querySelector('.routeControls label').hidden=false
    $('routeDone').checked=progress.has(step.key)
    const range=step.line+(step.end>step.line?'–'+step.end:'')
    $('routeTitle').textContent=(routeIndex+1)+' / '+count+'　'+step.title+' · '+base(step.file)+(canJump(step.file)?' 第 '+range+' 行':' · 旧位置')
    $('routeTitle').title=$('routeTitle').textContent
    detailImpact($('routeImpact'),step.file,step.line,!!snapshot)
    $('routeHelp').textContent=step.explain||step.help
    const goal=course.chapters[step.chapter].goal||course.goal||''
    $('routeGoalText').textContent=goal
    const compareCopy=text=>String(text??'').replace(/\s+/g,'').replace(/[。！？.!?]+$/,'')
    $('routeGoal').dataset.duplicate=String(compareCopy(goal)===compareCopy(step.why))
    setGoalVisibility()
    teach(step)
    const next=routeSteps[routeIndex+1]
    $('routeNext').textContent=next?'下一步 →':'检查理解 →'
    $('routeNext').title=next?'接下来读「'+next.title+'」':'试着回答一个问题'
    if(next&&next.chapter!==step.chapter)$('routeNext').textContent='下一章 →'
    details.scrollTop=0
    $('routePrev').disabled=routeIndex===0
    $('routePrev').hidden=count===1
  }
  function goStep(i,reveal=true){
    const step=routeSteps[i]
    if(view!==6||!step)return
    routeIndex=i
    projectCursor=step.key
    location={name:step.file,line:step.line,end:step.end,savedNode:!!snapshot}
    preview(step.file,step.line,step.end,0,null,!!snapshot,reveal,false,reveal?null:primary)
    drawCourse()
    highlight(nodes.find(n=>n.step===i),true)
    routeStatus()
    remember(true)
  }
  $('features').onclick=()=>paint(4)
  $('atlasSearch').onclick=findItem
  $('atlasRoute').onclick=openRoute

  function paint(next){
    view=next===6&&data.atlas.plan?6:4
    const learning=view===6
    $('routeGoal').hidden=true
    $('mapCoach').innerHTML='<h3></h3><p></p><p id="mapStepTip"></p>'
    $('features').setAttribute('aria-pressed',String(!learning))
    $('atlasRoute').setAttribute('aria-pressed',String(learning))
    $('mapName').innerHTML=mark('root')+'<b>'+esc(projectData.name)+'</b>'
    $('mapInfo').hidden=learning
    $('mapInfo').textContent=knowledge.groups.size?knowledge.groups.size+' 个主题':''
    box.classList.toggle('readingRoute',learning)
    pair.classList.toggle('readingRoute',learning)
    const coach=$('mapCoach')
    coach.querySelector('h3').textContent=learning?'这次怎么学':'了解项目分工'
    coach.querySelector('p').textContent=learning?'当前项目还没有可用的学习步骤。':'先看项目有哪些功能，再点文件查看源码。'
    $('mapStepTip').textContent=learning?'':'点「学习路线」跟着例子读代码。'
    detailed=false
    nodes=[];links=[];labels=[]
    if(learning)routeView()
    else functional()
    suggestMapQuestion()
    refreshHint()
  }
  $('zoomOut').onclick=()=>zoom(scale/1.22)
  $('zoomIn').onclick=()=>zoom(scale*1.22)
  $('zoomLabel').onclick=()=>zoom(1)
  $('fitMap').onclick=()=>fit(true)

  stage.onpointerdown=e=>{
    if(e.button||e.target.closest('button,.mapZoom'))return
    drag={x:e.clientX-dx,y:e.clientY-dy}
    stage.setPointerCapture(e.pointerId);stage.classList.add('dragging')
  }
  stage.onpointermove=e=>{if(drag){dx=e.clientX-drag.x;dy=e.clientY-drag.y;transform()}}
  stage.onlostpointercapture=()=>{drag=null;stage.classList.remove('dragging')}
  stage.addEventListener('wheel',e=>{
    e.preventDefault()
    if(scrollable&&!e.ctrlKey&&!e.metaKey){
      const clamp=(v,min,max)=>Math.min(max,Math.max(min,v))
      if(scale*(bounds.bottom-bounds.top)>stage.clientHeight-60)
        dy=clamp(dy-e.deltaY,stage.clientHeight-50-scale*bounds.bottom,18-scale*bounds.top)
      if(scale*(bounds.right-bounds.left)>stage.clientWidth-15)
        dx=clamp(dx-e.deltaX,stage.clientWidth-20-scale*bounds.right,20-scale*bounds.left)
      transform();return
    }
    const rect=stage.getBoundingClientRect()
    zoom(scale*Math.exp(-e.deltaY*(e.ctrlKey ? .016 : .002)),e.clientX-rect.left,e.clientY-rect.top)
  },{passive:false})
  pair.onkeydown=e=>{
    if(view!==6||!routeSteps.length||e.altKey||e.metaKey||e.ctrlKey||e.shiftKey||e.target.closest('select,input,textarea,#mapGrip,#mapLines,#mapStudyTabs,#assistant,#mapProjectMenu'))return
    if(['ArrowLeft','ArrowRight'].includes(e.key)){
      e.preventDefault();goStep(routeIndex+(e.key==='ArrowRight'?1:-1))
    }
  }
  stage.onkeydown=e=>{
    if(e.key==='0')fit(true)
    if(e.key==='+'||e.key==='=')zoom(scale*1.2)
    if(e.key==='-')zoom(scale/1.2)
  }
  const observer=new ResizeObserver(()=>{
    if(!mounted||box.hidden)return
    sourceGripValue()
    if(preservedGraph){
      const before=preservedGraph;preservedGraph=null
      if(before.width===stage.clientWidth&&before.height===stage.clientHeight&&before.layout===layout){transform();return}
    }
    if(view===4&&layout!==featureLayout()){
      paint(4)
      return
    }
    if(view===6&&routeSteps.length&&compactRoute!==(stage.clientWidth<510)){
      const review=$('routeReview')?.querySelector('details')
      paint(6)
      if(review&&$('routeNext')){
        $('routeNext').click()
        $('routeReview').querySelector('details').open=review.open
      }
      return
    }
    fit()
    if(view===6&&routeSteps.length)highlight(nodes.find(n=>n.step===routeIndex),true)
  })
  observer.observe(stage)
  saveMapPosition=()=>{remember(true);return lastState}
  disposeMap=()=>{
    clearTimeout(saveTimer);remember(true);mounted=false;previewMapFile=null;saveMapPosition=null;onMapTabClosed=null
    storePrimaryPosition()
    for(const group of sourceGroups.groups.slice(1))rememberSecondary(group)
    groupResizeObserver?.disconnect()
    mapRenderTabs=mapPick=mapClearPick=mapCompare=mapAcceptFile=mapCurrentSource=null
    document.removeEventListener('selectionchange',readSelectionChanged)
    mapBookmark={project:owner,bucket:data.atlas.bucket,signature,state:lastState}
    conversationMenu.open=false;accountHome.prepend(conversationMenu);accountHome.append(account);desk.append(assistant)
    assistant.hidden=false;fileSidebar.hidden=false;fileSidebar.removeAttribute('id')
    for(const key of paneKeys){rails[key].remove();buttons[key].collapse.remove()}
    desk.classList.remove('mapPaneLayout','mapDual')
    for(const key of ['--map-files-track','--map-codex-track-resolved','--map-workspace-track'])desk.style.removeProperty(key)
    observer.disconnect();layoutObserver.disconnect();document.removeEventListener('pointerdown',dismissProjectMenu)
    disposeMap=null
  }
  if(knowledge.groups.size>6&&pos.revision!==mapRevision){
    for(const k of knowledge.groups.keys())closed.add(k)
  }
  const same=pos.revision===mapRevision
  // Map the former runtime views to architecture and retain the source pane.
  const resumeRoute=data.atlas.plan&&(same?pos.view===6:coverageActions.opening)
  const first=!coverageActions.needsPlan&&!scoped&&(coverageActions.forceRoute||resumeRoute)?6:4
  syncLayout()
  if(same){
    for(const k of list('closed'))closed.add(k)
    for(const [k,v] of pairs('pages'))pages.set(k,v)
    if(!coverageActions.needsPlan&&first===4&&pos.source&&byPath.has(pos.source)&&canJump(pos.source)){
      location={name:pos.source,line:pos.line,end:pos.end,savedNode:!!snapshot}
      preview(pos.source,pos.line,pos.end,0,null,!!snapshot,false,false,primary)
    }
  }
  paint(first)
  renderGroups()
  focusSourceGroup(sourceGroups.active().id)
  restoring=false
  remember(true)
  if(same&&view===pos.view&&view!==6&&pos.layout===layout&&pos.scale>0&&[pos.scale,pos.dx,pos.dy].every(Number.isFinite)){
    requestAnimationFrame(()=>requestAnimationFrame(()=>{
      if(mounted&&view===pos.view&&pos.width===stage.clientWidth&&pos.height===stage.clientHeight){
        scale=pos.scale;dx=pos.dx;dy=pos.dy;transform()
      }
    }))
  }
}
