const $=id=>document.getElementById(id)
const esc=s=>String(s??'').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;')
const base=s=>s.split('/').at(-1)
let projectProbeReady=false
const persistentCodexConsent='retain-project-context-v1'
function hasPersistentCodexContext(thread){
  return thread.turns.some(t=>t.status==='done'&&t.sourceCoverage?.persistentCodex===true)
}
const paths={terminal:'M3 6h18v12H3zM7 10l2 2-2 2m5 0h5',chevron:'m7 10 5 5 5-5',file:'M6 3h9l4 4v14H6zM14 3v5h5',folder:'M3 6h7l2 2h9v12H3z M3 10h18',arrow:'M4 12h16m-6-6 6 6-6 6',refresh:'M20 10a8 8 0 1 0 0 5m0-11v6h-6',star:'M12 3q0 9-9 9 9 0 9 9 0-9 9-9-9 0-9-9 M19 2v5 M16 4.5h6',lock:'M5 10h14v11H5z M8 10V7a4 4 0 0 1 8 0v3 M12 14v3',close:'M6 6l12 12M6 18 18 6',book:'M12 20Q9 17 3 18V5q6-1 9 2 3-3 9-2v13q-6-1-9 2V7'}
const icon=k=>'<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="'+paths[k]+'"/></svg>'
document.querySelectorAll('[data-icon]').forEach(e=>e.innerHTML=icon(e.dataset.icon))
let mapRead=null,onMapTabClosed=null,mapRenderTabs=null,mapPick=null,mapClearPick=null,mapCompare=null,mapAcceptFile=null,mapCurrentSource=null
const sourceGroups=createSourceGroups()
let project,file,lesson,steps=[],step=0,hist=[],mode='ask',page='map',pending,busy=false,dirty=false,timer,logged=false
const expandedFolders=new Set(),openFiles=new Map(),rightTabs=new Set()
let nativeDirty=false,rightName=null,contextName=null,gridOpen=false,draggedName=null
let gridPanes=[], codexPane=null, codexSide='left'
const leftCopies=new Set()
let draggedFrom=null,highlightedPane=null
function notice(s){
  $('toast').textContent=s;$('toast').hidden=false
  clearTimeout(timer);timer=setTimeout(()=>$('toast').hidden=true,5200)
}
let activeCodexRun=false
let bridge=Promise.resolve()
function api(action,args={}){
  if(action==='cancel_login'||action==='cancel_map'||action==='stop_chat'||action==='dirty')return sendBridge(action,args)
  const pending=bridge.then(()=>sendBridge(action,args))
  bridge=pending.catch(()=>{})
  return pending
}
async function sendBridge(action,args={}){
  const raw=await window.webkit.messageHandlers.desk.postMessage({...args,action})
  const out=JSON.parse(raw)
  if(out.error)throw Error(out.error)
  return out.data
}
async function task(fn,msg='正在读取…'){
  if(busy)return
  busy=true;$('status').textContent=msg
  syncCodexButtons()
  const current=[...document.querySelectorAll('#code,#rightCode,.gridCode,#mapCode,.mapCompareInput')]
  for(const e of current)e.readOnly=true
  try{await fn()}catch(e){notice(e.message||String(e))}
  finally{
    busy=false;$('status').textContent=''
    for(const e of current)e.readOnly=e.classList.contains('mapCompareInput')&&e.dataset.editing!=='true'
    // Views can render a disabled Codex button during local project opening.
    // Always release the transient task gate after the native work settles.
    syncCodexButtons()
  }
}
function hasDrafts(){return [...openFiles.values()].some(t=>t.draft!==t.saved.text)}
function setDirty(v){
  dirty=v
  const changed=hasDrafts()||!!pending
  if(nativeDirty===changed)return
  nativeDirty=changed;api('dirty',{value:changed}).catch(()=>{})
}
function updateViewText(view,text){
  if(view.value===text)return
  const {scrollTop,scrollLeft,selectionStart,selectionEnd}=view
  view.value=text
  view.setSelectionRange(selectionStart,selectionEnd)
  view.scrollTop=scrollTop;view.scrollLeft=scrollLeft
}
function renderSplit(){
  const right=openFiles.get(rightName),visible=page==='edit'&&!!right
  $('rightEditor').hidden=$('editorSplitGrip').hidden=!visible
  $('editorLayout').classList.toggle('split',visible)
  if(!visible)return
  const e=$('rightCode'),name=rightName
  updateViewText(e,right.draft)
  const save=$('rightSave')
  editorActions(save,right.draft!==right.saved.text)
  bindSecondary(e,name,save,renderSplit)
  wireCodexEditor(e,'right')
}
function leftNames(){return [...openFiles.keys()].filter(n=>!rightTabs.has(n)||leftCopies.has(n))}
async function openAtRight(name,keepLeft=false){
  if(!openFiles.has(name)){
    const saved=await api('read',{name})
    openFiles.set(name,{saved,draft:saved.text})
  }
  const other=leftNames().find(n=>n!==name)
  rightTabs.add(name);rightName=name
  if(page!=='edit'||(!keepLeft&&file?.name===name&&other))await edit(other||name)
  else {drawTabs();renderSplit()}
}
async function copyToLeft(name){
  if(rightTabs.has(name))leftCopies.add(name)
  await edit(name)
}
async function copyToRight(name){
  if(leftNames().includes(name))leftCopies.add(name)
  await openAtRight(name,true)
}
function removeRight(name){
  rightTabs.delete(name)
  if(rightName===name)rightName=[...rightTabs].at(-1)||null
}
function editorActions(save,changed){
  save.hidden=save.parentElement.hidden=!changed
}
function bindSecondary(e,name,save,redraw){
  e.oninput=()=>{
    const t=openFiles.get(name)
    if(!t)return
    t.draft=e.value
    const left=$('code')
    if(file?.name===name&&left&&left.value!==t.draft){
      updateViewText(left,t.draft);left.dispatchEvent(new Event('input'))
    }
    const changed=t.draft!==t.saved.text
    setDirty(dirty);drawTabs();editorActions(save,changed)
    if(gridOpen)for(const pane of $('gridTiles').children){
      for(const label of pane.querySelectorAll('.fileTabOpen'))if(label.title===name)label.querySelector('b').hidden=!changed
      if(pane.dataset.file!==name)continue
      const copy=pane.querySelector('textarea')
      if(copy!==e)updateViewText(copy,t.draft)
      editorActions(pane.querySelector('.gridSave'),changed)
    }
  }
  e.onkeydown=ev=>{
    if(ev.key==='Tab'){
      ev.preventDefault();e.setRangeText('    ',e.selectionStart,e.selectionEnd,'end');e.oninput()
    }
    if(ev.metaKey&&ev.key==='s'){ev.preventDefault();if(!save.hidden)save.click()}
  }
  save.onclick=()=>task(async()=>{
    const t=openFiles.get(name)
    if(!t||t.draft===t.saved.text)return
    const wasGrid=gridOpen
    await preview(t.draft,'手动修改','',[],t.draft,'',t.saved,()=>{
      if(file)editor(openFiles.get(file.name)?.draft??file.text)
      else home()
      if(wasGrid)toggleGrid(true)
      else redraw()
    })
  })
}
async function ensureFile(name){
  if(!openFiles.has(name)){
    const saved=await api('read',{name})
    openFiles.set(name,{saved,draft:saved.text})
  }
}
function paneView(name, editor){
  return {name,top:editor?.scrollTop??0,left:editor?.scrollLeft??0}
}
function newPane(names,active,editor){
  return {tabs:[...new Set([active,...names].filter(Boolean))].map(name=>paneView(name,name===active?editor:null)),active}
}
async function addPane(name){
  const leftBefore=leftNames()
  await ensureFile(name)
  if(!gridOpen&&!rightName){await openAtRight(name,file?.name===name);return}
  if(!gridOpen)gridPanes=[newPane(leftBefore,file?.name,$('code')),newPane([...rightTabs],rightName,$('rightCode'))]
  if(gridPanes.length>=6){notice('最多同时显示六栏，请先关闭一栏。');return}
  const fresh=newPane([],name)
  fresh.weight=gridPanes.reduce((sum,p)=>sum+(p.weight??1),0)/Math.max(1,gridPanes.length)||1
  gridPanes.push(fresh);toggleGrid(true)
  $('gridTiles').scrollLeft=$('gridTiles').scrollWidth
}
async function showPaneFile(index,name){
  const target=gridPanes[index]
  if(!target||target.active===name)return
  await ensureFile(name)
  if(!target.tabs.some(v=>v.name===name))target.tabs.push(paneView(name))
  target.active=name;codexPane=target
  renderGrid();updateContext()
}
let locateTimer
async function locateGridFile(name){
  const tiles=$('gridTiles')
  const matching=gridPanes.flatMap((pane,i)=>pane.tabs.some(v=>v.name===name)?[i]:[])
  const viewport=tiles.getBoundingClientRect()
  const visible=matching.find(i=>{
    const r=tiles.querySelector('[data-pane="'+i+'"]')?.getBoundingClientRect()
    return gridPanes[i].active===name&&r&&r.left>=viewport.left&&r.right<=viewport.right
  })
  const index=visible??matching[0]??0
  await showPaneFile(index,name)
  const tile=tiles.querySelector('[data-pane="'+index+'"]')
  if(!tile)return
  codexPane=gridPanes[index];updateContext()
  const target=tile.getBoundingClientRect()
  if(target.left<viewport.left||target.width>tiles.clientWidth)tiles.scrollLeft+=target.left-viewport.left
  else if(target.right>viewport.right)tiles.scrollLeft+=target.right-viewport.right
  clearTimeout(locateTimer)
  for(const t of tiles.querySelectorAll('.locatedPane'))t.classList.remove('locatedPane')
  void tile.offsetWidth
  tile.classList.add('locatedPane')
  locateTimer=setTimeout(()=>tile.classList.remove('locatedPane'),850)
}
async function closePaneTab(index,name){
  const target=gridPanes[index]
  target.tabs=target.tabs.filter(v=>v.name!==name)
  if(target.tabs.length){
    if(target.active===name)target.active=target.tabs.at(-1).name
    renderGrid()
    return
  }
  gridPanes.splice(index,1)
  if(gridPanes.length>1||gridPanes[0]?.tabs.length>1){renderGrid();return}
  await mergePanes(gridPanes[0]?.active)
}
async function mergePanes(chosen=file?.name??[...openFiles.keys()][0]){
  rightTabs.clear();leftCopies.clear();rightName=null;gridPanes=[]
  toggleGrid(false)
  if(chosen)await edit(chosen)
  else home()
}
function fileTabMarkup(name,index,current,changed,closeLabel='关闭 '+base(name)){
  return '<div class="fileTab '+(current?'selected':'')+'"><button class="fileTabOpen" data-open="'+index+'" title="'+esc(name)+'" '+(current?'aria-current="page"':'')+'><span>'+esc(base(name))+'</span><b aria-label="未保存" '+(changed?'':'hidden')+'>•</b></button><button class="fileTabClose" data-close="'+index+'" aria-label="'+esc(closeLabel)+'">×</button></div>'
}
const paneMinWidth=120
function gridTrackSizes(){
  $('gridTiles').style.gridTemplateColumns=gridPanes.map(p=>'minmax('+paneMinWidth+'px,'+(p.weight??1)+'fr)').join(' 5px ')
}
function createGridGrip(index){
  const grip=document.createElement('div')
  grip.className='gridGrip';grip.tabIndex=0
  grip.setAttribute('role','separator')
  grip.setAttribute('aria-orientation','vertical')
  grip.setAttribute('aria-label','调整第 '+index+' 栏和第 '+(index+1)+' 栏的宽度')
  const widths=()=>[...$('gridTiles').querySelectorAll('.gridTile')].map(e=>e.getBoundingClientRect().width)
  const resize=(sizes,delta)=>{
    const before=sizes[index-1],after=sizes[index]
    const change=Math.max(paneMinWidth-before,Math.min(after-paneMinWidth,delta))
    // Keep the total width of the two neighbors constant so other panes stay put.
    sizes.forEach((w,i)=>{gridPanes[i].weight=i===index-1?w+change:i===index?w-change:w})
    gridTrackSizes()
    grip.setAttribute('aria-valuenow',Math.round(100*(before+change)/(before+after)))
  }
  grip.onpointerdown=e=>{
    if(e.button!==0)return
    e.preventDefault();grip.focus({preventScroll:true});grip.setPointerCapture(e.pointerId)
    const x=e.clientX,sizes=widths()
    grip.onpointermove=ev=>resize(sizes,ev.clientX-x)
  }
  grip.onlostpointercapture=()=>{grip.onpointermove=null}
  grip.onkeydown=e=>{
    if(!['ArrowLeft','ArrowRight'].includes(e.key))return
    e.preventDefault();resize(widths(),e.key==='ArrowLeft'?-16:16)
  }
  return grip
}
function renderGrid(){
  const tiles=$('gridTiles'),merge=$('mergePanes')
  const scroll=tiles.scrollLeft
  for(const tile of tiles.children){
    const view=tile.paneView
    const e=tile.querySelector('textarea')
    if(view&&e.offsetHeight){view.top=e.scrollTop;view.left=e.scrollLeft}
  }
  tiles.replaceChildren()
  gridTrackSizes()
  gridPanes.forEach((pane,index)=>{
    const view=pane.tabs.find(v=>v.name===pane.active)
    if(!view)return
    const {name}=view,t=openFiles.get(name),tile=document.createElement('section')
    tile.className='gridTile';tile.dataset.file=name;tile.dataset.pane=index;tile.paneView=view
    const tabs=pane.tabs.map((v,i)=>{
      const tab=openFiles.get(v.name)
      return fileTabMarkup(v.name,i,v.name===name,tab.draft!==tab.saved.text,'关闭 '+base(v.name)+' 在此分栏的标签')
    }).join('')
    tile.innerHTML='<div class="gridPaneTabs fileTabsStrip" aria-label="第 '+(index+1)+' 栏文件标签">'+tabs+'</div><textarea class="gridCode" aria-label="'+esc(base(name))+' 代码编辑器" spellcheck="false" wrap="off"></textarea><div class="editorActions" hidden><button type="button" class="primary gridSave" hidden>预览修改</button></div>'
    const e=tile.querySelector('textarea'),save=tile.querySelector('.gridSave'),bar=tile.querySelector('.gridPaneTabs')
    for(const label of bar.querySelectorAll('.fileTabOpen')){
      const v=pane.tabs[+label.dataset.open]
      bindDrag(label,v.name,index)
      label.onclick=()=>v.name===pane.active?e.focus():navigate(()=>showPaneFile(index,v.name))
      label.oncontextmenu=ev=>tabContext(ev,v.name)
    }
    for(const close of bar.querySelectorAll('.fileTabClose')){
      const v=pane.tabs[+close.dataset.close]
      close.onclick=()=>navigate(()=>closePaneTab(index,v.name))
    }
    e.value=t.draft;editorActions(save,t.draft!==t.saved.text)
    bindSecondary(e,name,save,renderGrid)
    wireCodexEditor(e,'grid',pane)
    if(index===0)bar.append(merge)
    if(index>0)tiles.append(createGridGrip(index))
    tiles.append(tile)
    const picked=bar.querySelector('.selected')
    if(picked.offsetLeft+picked.offsetWidth>bar.clientWidth)bar.scrollLeft=picked.offsetLeft+picked.offsetWidth-bar.clientWidth
    e.scrollTop=view.top;e.scrollLeft=view.left
    e.onscroll=()=>{view.top=e.scrollTop;view.left=e.scrollLeft}
  })
  tiles.scrollLeft=scroll
}
function toggleGrid(on){
  if(on&&!gridPanes.length)return
  gridOpen=on
  $('editorLayout').hidden=on;$('multiEditor').hidden=!on
  if(on)renderGrid()
  syncCodexButtons()
  updateContext()
}
function bindDrag(node,name,from=null){
  node.draggable=true
  node.ondragstart=e=>{
    if(busy||pending){e.preventDefault();return}
    draggedName=name;draggedFrom=from
    e.dataTransfer.effectAllowed='copyMove'
    e.dataTransfer.setData('application/x-study-code-file',name)
    if(page!=='map')$('dropNewPane').hidden=false
  }
  node.ondragend=clearDrag
}
function highlightDrop(pane,label=''){
  if(highlightedPane!==pane){
    if(highlightedPane){highlightedPane.classList.remove('dropTarget');delete highlightedPane.dataset.dropLabel}
    highlightedPane=pane
  }
  if(pane){pane.dataset.dropLabel=label;pane.classList.add('dropTarget')}
}
function clearDrag(){
  draggedName=null;draggedFrom=null
  $('dropNewPane').hidden=true;$('dropNewPane').classList.remove('hot')
  clearSourceGroupDrag()
  highlightDrop(null)
}
// Shared by native drag end and by the map pane's leave/drop handlers.
function clearSourceGroupDrag(){
  const hint=$('mapSourceDropHint')
  if(hint)hint.hidden=true
  $('mapGroupWorkspace')?.querySelector('.sourceGroupDrop')?.classList.remove('sourceGroupDrop')
}
function paneSource(pane){
  if(pane?.classList.contains('gridTile'))return +pane.dataset.pane
  return pane?.id==='rightEditor'?'right':pane?.id==='leftEditor'?'left':null
}
function paneAt(e){
  return e.target.closest('.gridTile,#rightEditor,#leftEditor')
}
function isEdge(e){
  const r=$('workspace').getBoundingClientRect()
  return e.clientX>=r.right-Math.max(56,Math.min(100,r.width*.22))
}
function setupPaneDrop(){
  const zone=$('workspace')
  zone.ondragover=e=>{
    if(page==='map'||!draggedName||busy)return
    e.preventDefault();e.dataTransfer.dropEffect='move'
    const edge=isEdge(e),pane=paneAt(e)
    const valid=pane&&paneSource(pane)!==draggedFrom
    $('dropNewPane').classList.toggle('hot',edge)
    highlightDrop(!edge&&valid?pane:null,draggedFrom===null?'松开在此栏打开':e.altKey?'松开复制到此栏':'松开移到此栏')
  }
  zone.ondragleave=e=>{
    if(e.relatedTarget&&zone.contains(e.relatedTarget))return
    const r=zone.getBoundingClientRect()
    if(!e.relatedTarget&&e.clientX>r.left&&e.clientX<r.right&&e.clientY>r.top&&e.clientY<r.bottom)return
    $('dropNewPane').classList.remove('hot')
    highlightDrop(null)
  }
  zone.ondrop=e=>{
    if(page==='map'||!draggedName||busy)return
    e.preventDefault()
    const name=draggedName,from=draggedFrom,edge=isEdge(e),pane=paneAt(e),copy=e.altKey
    clearDrag()
    if(edge){navigate(()=>addPane(name));return}
    if(pane?.classList.contains('gridTile')){
      const to=+pane.dataset.pane
      if(to===from)return
      navigate(async()=>{
        const source=gridPanes[from]?.tabs.find(v=>v.name===name)
        if(!copy&&source){
          const destination=gridPanes[to]
          if(!destination.tabs.some(v=>v.name===name))destination.tabs.push(source)
          destination.active=name
          await closePaneTab(from,name)
        }else await showPaneFile(to,name)
      })
    }else if(pane?.id==='rightEditor'&&from!=='right'){
      navigate(async()=>{
        if(copy||from!=='left')return copyToRight(name)
        const left=[...new Set([file?.name,...leftNames()].filter(Boolean))]
        if(left.length===1&&rightName)return mergePanes(name)
        leftCopies.delete(name)
        await openAtRight(name)
      })
    }else if(pane?.id==='leftEditor'&&from!=='left'){
      navigate(async()=>{
        if(copy||from!=='right')return copyToLeft(name)
        if(rightTabs.size===1)return mergePanes(name)
        removeRight(name);leftCopies.delete(name)
        await edit(name)
      })
    }
  }
}
function hideTabMenu(){$('tabContext').hidden=true;contextName=null}
function tabContext(e,name){
  if(!name||busy)return
  e.preventDefault()
  contextName=name
  const menu=$('tabContext');menu.hidden=false
  menu.style.left=Math.max(0,Math.min(e.clientX,innerWidth-menu.offsetWidth-8))+'px'
  menu.style.top=Math.max(0,Math.min(e.clientY,innerHeight-menu.offsetHeight-8))+'px'
  $('openRight').focus()
}
function setupSplitGrip(){
  const grip=$('editorSplitGrip'),layout=$('editorLayout')
  const set=x=>{
    const r=layout.getBoundingClientRect()
    const fraction=Math.min(0.75,Math.max(0.25,(x-r.left)/r.width))
    layout.style.setProperty('--split-left',(fraction*100).toFixed(1)+'%')
    grip.setAttribute('aria-valuenow',Math.round(fraction*100))
  }
  grip.onpointerdown=e=>{
    if(e.button!==0)return
    e.preventDefault();grip.setPointerCapture(e.pointerId)
    grip.onpointermove=m=>set(m.clientX)
  }
  grip.onlostpointercapture=()=>{grip.onpointermove=null}
  grip.onkeydown=e=>{
    if(!['ArrowLeft','ArrowRight','Home','End'].includes(e.key))return
    e.preventDefault()
    const r=layout.getBoundingClientRect(),pos=grip.getBoundingClientRect().left
    set(e.key==='Home'?r.left:e.key==='End'?r.right:pos+(e.key==='ArrowLeft'?-16:16))
  }
}
function drawTabs(){
  $('fileTabs').hidden=$('rightTabs').hidden=true
  if(page==='map')mapRenderTabs?.()
  if(page!=='edit')return
  const active=page==='edit'||page==='preview'?file?.name:null
  const left=leftNames()
  if(active&&!left.includes(active))left.unshift(active)
  function strip(root,names,current,side){
    root.hidden=!names.length
    root.innerHTML=names.map((name,i)=>{
      const t=openFiles.get(name)
      return fileTabMarkup(name,i,name===current,t.draft!==t.saved.text)
    }).join('')
    root.querySelector('.selected')?.scrollIntoView({block:'nearest',inline:'nearest'})
    root.onclick=e=>{
      const b=e.target.closest('button')
      if(!b||busy)return
      const name=names[+(b.dataset.open??b.dataset.close)]
      if(b.dataset.close!==undefined){
        if(!leftCopies.has(name)||!rightTabs.has(name))closeFile(name)
        else navigate(async()=>{
          if(side==='right'){removeRight(name);leftCopies.delete(name);drawTabs();renderSplit();return}
          leftCopies.delete(name)
          if(file?.name!==name){drawTabs();return}
          const next=leftNames()[0]
          if(next)await edit(next)
          else {removeRight(name);await edit(name)}
        })
      }
      else if(page==='map'&&previewMapFile)previewMapFile(name)
      else if(side==='right'){rightName=name;codexSide='right';drawTabs();renderSplit();updateContext()}
      else if(page!=='edit'||file?.name!==name)navigate(()=>edit(name))
    }
    for(const b of root.querySelectorAll('[data-open]'))bindDrag(b,names[+b.dataset.open],side)
    root.oncontextmenu=e=>{
      const b=e.target.closest('.fileTab')?.querySelector('[data-open]')
      if(b)tabContext(e,names[+b.dataset.open])
    }
  }
  strip($('fileTabs'),left,active,'left')
  strip($('rightTabs'),[...rightTabs],rightName,'right')
}
function closeFile(name){
  const t=openFiles.get(name)
  if(!t)return
  const active=file?.name===name && (page==='edit'||page==='preview')
  const remove=async()=>{
    openFiles.delete(name)
    await onMapTabClosed?.(name)
    leftCopies.delete(name)
    for(const p of gridPanes){p.tabs=p.tabs.filter(v=>v.name!==name);if(p.active===name)p.active=p.tabs[0]?.name}
    gridPanes=gridPanes.filter(p=>p.tabs.length)
    if(rightTabs.has(name)){removeRight(name);renderSplit()}
    if(file?.name===name)file=null
    if(active){
      const next=leftNames()[0]??[...openFiles.keys()][0]
      if(next)await edit(next)
      else home()
    }else{setDirty(dirty);drawTabs()}
  }
  if(t.draft!==t.saved.text||(active&&pending))
    modal('关闭未保存的标签？','<p>'+esc(base(name))+' 的未保存编辑或预览会丢失，其他标签不受影响。</p>',()=>task(remove),'放弃并关闭')
  else task(remove)
}
function modal(title,content,fn,label='确定'){
  $('caption').textContent=title
  $('body').innerHTML=content+'<div class="row"><button id="cancel">取消</button><button id="ok" class="primary">'+label+'</button></div>'
  $('cancel').onclick=$('close').onclick=()=>$('modal').close()
  $('ok').onclick=()=>{$('modal').close();fn()}
  $('modal').showModal();$('modal').scrollTop=0
}
function navigate(fn){
  if(busy)return
  if(pending)modal('离开当前预览？','<p>这份预览会丢失，已打开文件中的手动编辑会保留。</p>',()=>task(fn),'放弃并继续')
  else task(fn)
}
function pickNav(active){
  for(const id of ['projectMap','history']){
    const button=$(id)
    button.classList.toggle('picked',id===active)
    if(id===active)button.setAttribute('aria-current','page')
    else button.removeAttribute('aria-current')
  }
}
function show(name){
  if(disposeMap)disposeMap()
  clearTimeout(timer);$('toast').hidden=true
  mapFocus='';mapHint='';recordFocus=''
  resetHint()
  page=name;pending=null;lesson=null;codexSide='left';setDirty(false)
  if(gridOpen)toggleGrid(false)
  $('main').scrollTop=0
  pickNav(name==='history'||name==='lesson'?'history':name==='map'?'projectMap':null)
  $('chatIntro').replaceChildren()
  resetHint();syncCodexButtons()
  setMode(mode);drawTabs();renderSplit()
}
function activeCodeEditor(){
  if(page!=='edit')return null
  if(gridOpen){
    const selected=gridPanes.includes(codexPane)?codexPane:gridPanes[0]
    const tile=$('gridTiles').querySelector('[data-pane="'+gridPanes.indexOf(selected)+'"]')
    if(!tile)return null
    return {e:tile.querySelector('textarea'),tab:openFiles.get(tile.dataset.file)}
  }
  if(codexSide==='right'&&rightName&&!$('rightEditor').hidden)return {e:$('rightCode'),tab:openFiles.get(rightName)}
  return {e:$('code'),tab:openFiles.get(file?.name)}
}
function wireCodexEditor(e,side,pane=null){
  const focus=()=>{codexSide=side;if(pane)codexPane=pane;updateContext()}
  e.onfocus=e.onselect=e.onkeyup=e.onmouseup=focus
}
function syncCodexButtons(){
  $('modify').disabled=page==='preview'
  const current=codexThread().turns.at(-1)
  const working=current?.status==='working',confirming=['preparing','confirming'].includes(current?.status)
  $('send').disabled=busy||activeCodexRun||confirming||(mode==='propose'&&(!project||!canModifyLesson()))||(page==='history'&&mode!=='propose')||page==='preview'||(['home','map'].includes(page)&&!project)
  const label=working?'等回复':confirming?'待确认':'发送'
  $('send').innerHTML=label+(working||confirming?'':(' '+icon('arrow')))
  $('send').setAttribute('aria-label',label)
  $('send').title=working||confirming?label:'Enter 发送；Shift + Enter 换行'
  $('modify').title=page==='preview'?'先处理当前预览':'切换到改代码对话'
  const plan=openWorkflow()||{}
  const sourceCount=pickedSources(plan)
  const awaitingProbe=Boolean(mode==='propose'&&plan.workflow?.source_plan&&!projectProbeReady)
  $('chatTurns').querySelectorAll('[data-workflow-approve],[data-workflow-preview],[data-workflow-new],[data-codex-retry],[data-codex-retry-confirm],[data-codex-retry-cancel],[data-project-reconnect],[data-codex-continue]').forEach(b=>{
    b.disabled=!!(busy||activeCodexRun||confirming||(b.hasAttribute('data-workflow-approve')||b.hasAttribute('data-workflow-preview'))&&(sourceCount?.length===0||awaitingProbe))
  })
}
function setMode(m){
  if(mode!==m){
    flushCodexDraft();resetHint()
    const workspace=project?.workspace
    if(workspace){
      codexSessions.get(workspace).activeMode=m
      api('set_codex_mode',{workspace,mode:m}).catch(()=>notice('未能保存 Codex 对话模式。'))
    }
  }
  mode=m
  if($('codexConversationMenu').open)renderConversationMenu()
  $('composerNotice').textContent=m==='propose'?'先核对差异，再保存 · 使用 Codex 额度':'先确认提示词和源码 · 使用 Codex 额度'
  $('prompt').value=codexThread()?.draft||''
  syncCodexButtons()
  $('explain').classList.toggle('picked',m==='ask')
  $('modify').classList.toggle('picked',m==='propose')
  $('modify').setAttribute('aria-pressed',m==='propose');$('explain').setAttribute('aria-pressed',m==='ask')
  renderCodexThread()
  updateContext()
}
// The suggestion is only a placeholder. Never put it in a request until accepted.
let mapHint='',hintScope='',followUp='',dismissed=false,composing=false,canTakeHint=false
function resetHint(){
  hintScope='';followUp='';dismissed=false
}
function promptContext(){
  if(page==='preview'||(['map','home'].includes(page)&&!project))return ['','']
  if(mode==='propose'){
    if(!project||!canModifyLesson())return ['','']
    const pick=page==='map'?mapPick?.():null
    const target=pick?.name||recordFocus||mapFocus||activeCodeEditor()?.tab?.saved?.name||''
    const name=target?base(target):''
    const label=name.length<=56&&/^[\p{L}\p{N} ._-]+$/u.test(name)?name:''
    const subject=pick?(label?label+' 中选中的代码':'选中的代码'):label
    return [[project.workspace,target,pick?.lo,pick?.hi],subject?
      '看看'+subject+'有没有值得修的地方，直接给出具体改法和原因，先不修改文件。':
      '检查这个项目里最值得修的一个问题，直接给出具体改法和原因，先不修改文件。']
  }
  if(mode!=='ask'||page==='history')return ['','']
  if(page==='map'){
    const sel=mapPick?.()
    return sel?[[sel.name,sel.lo,sel.snippet],'能用一个例子讲讲选中的代码吗？']:[mapFocus,mapHint]
  }
  if(page==='edit'){
    const {e,tab}=activeCodeEditor()||{}
    if(!e||!tab||e.selectionStart===e.selectionEnd||e.selectionEnd-e.selectionStart>12000)return ['','']
    const part=e.value.slice(e.selectionStart,e.selectionEnd)
    if(!part.trim())return ['','']
    const ask=/\b(if|else|when|switch)\b/.test(part)?'能举两个输入，分别走一遍不同的分支吗？':
      /\b(for|while)\b/.test(part)?'能逐轮列出循环里变量的值吗？':
      /\breturn\b/.test(part)?'能举个例子，逐步算出返回值吗？':'能用一个例子讲讲这段代码怎么处理数据吗？'
    return [[tab.saved.name,e.selectionStart,part],ask]
  }
  if(page==='lesson'&&lesson){
    const row=document.querySelector('.selectedRow')
    const ask=row?'这一行里的值是怎么算出来的？':'能举个例子，对比修改前后的结果吗？'
    return [[lesson.id,step,row?.textContent],ask]
  }
  if(page==='home'&&project)return [project.name,'这个项目从哪里启动，第一步做了什么？']
  return ['','']
}
function refreshHint(){
  const [scope,local]=promptContext()
  const key=JSON.stringify([page,mode,scope,local])
  if(key!==hintScope){resetHint();hintScope=key}
  const field=$('prompt')
  const hint=dismissed||composing||field.value?'':followUp||local
  field.placeholder=hint||(mode==='ask'?'输入你的问题…':'用一句话说你想怎么改…')
  field.classList.toggle('hasHint',!!hint)
  canTakeHint=!!hint
}
function takeHint(){
  const field=$('prompt')
  if(composing||field.value||!canTakeHint)return
  field.value=field.placeholder
  field.focus()
  field.setSelectionRange(field.value.length,field.value.length)
  field.dispatchEvent(new Event('input',{bubbles:true}))
}
function updateContext(){
  refreshHint()
  const pick=page==='map'?mapPick?.():null
  const context=$('context')
  $('clearMapSelection').hidden=!pick
  context.removeAttribute('title')
  context.hidden=(page==='map'||page==='projectReview')&&!pick
  if(pick){
    const start=pick.text.slice(0,pick.lo).split('\n').length
    const end=pick.text.slice(0,pick.hi-1).split('\n').length
    context.textContent=(mode==='propose'?'参考：':'')+base(pick.name)+' · L'+start+(end>start?'–L'+end:'')
    context.title=pick.name+(pick.draft?' · 未保存草稿':'')
    return
  }
  if(context.hidden){context.textContent='';return}
  const active=activeCodeEditor(),e=active?.e,name=active?.tab?.saved.name
  const hint=scopeHint()
  if(hint&&(!e||e.selectionStart===e.selectionEnd)){$('context').textContent=hint;return}
  if(project&&mode==='propose'&&(!e||e.selectionEnd===e.selectionStart)){
    $('context').textContent='项目范围 · 下一步确认文件，先预览再写入';return
  }
  if(e&&name){
    $('context').textContent=e.selectionEnd>e.selectionStart?base(name)+' · 将发送选中的 '+(e.selectionEnd-e.selectionStart)+' 个字符':base(name)+' · 先选中要'+(mode==='propose'?'改的':'问的')+'几行代码'
    return
  }
  $('context').textContent=page==='home'?(project?'项目范围 · '+project.name+' · 先确认文件':'请先打开项目'):page==='lesson'?(document.querySelector('.selectedRow')?'只问选中行 · 再点取消':'将发送本步差异 · 点一行可缩小范围'):page==='preview'?'本次建议':'请先打开一份课程'
}
function intro(title,body,questions){
  $('chatIntro').innerHTML='<h3>'+esc(title)+'</h3><p>'+esc(body)+'</p>'+questions.map(t=>'<button class="suggest">'+esc(t)+'</button>').join('')
  $('chatIntro').querySelectorAll('button').forEach(b=>b.onclick=()=>{$('prompt').value=b.textContent;saveCodexDraft();refreshHint();$('prompt').focus()})
}
function home(){
  show('home')
  $('main').innerHTML='<div class="page front"><h1>多文件工作台</h1>'+
    '<p>从左侧文件栏打开源码。打开多个文件后，可拖动标签并排编辑；点击顶部的「项目导图」即可返回。</p></div>'
  intro('一起读项目源码','打开文件后，可以选中代码后提问，或预览代码修改。',[])
}
async function mapOpenSource(name){
  if(page!=='map'||!previewMapFile)await showProjectMap(null,{rescanOnly:true})
  await previewMapFile?.(name)
}
function drawTree(){
  $('refresh').hidden=!project
  if(!project){
    $('tree').innerHTML='<div class="empty">还没有打开文件夹。<p>选择你的代码目录，文件会列在这里。</p><button class="line" id="chooseLeft">'+icon('folder')+' 选择文件夹</button></div>'
    $('chooseLeft').disabled=document.body.classList.contains('starting')
    $('chooseLeft').onclick=choose;return
  }
  $('rootName').textContent=project.name
  $('tree').innerHTML='<input id="filter" placeholder="搜索文件或路径"><div id="files"></div>'
  $('filter').oninput=drawFiles;drawFiles()
}
function drawFiles(){
  if(!project)return
  const query=$('filter').value.trim().toLowerCase()
  const items=project.files.filter(x=>x.toLowerCase().includes(query))
  const root={children:new Map(),files:[]}
  for(const path of items){
    const parts=path.split('/'),name=parts.pop()
    let node=root, key=''
    for(const segment of parts){
      key+=(key?'/':'')+segment
      if(!node.children.has(segment))node.children.set(segment,{key,children:new Map(),files:[]})
      node=node.children.get(segment)
    }
    node.files.push({name,path})
  }
  const buttons=new Map()
  const sorted=(a,b)=>a.localeCompare(b,undefined,{numeric:true,sensitivity:'base'})
  function render(node){
    const dirs=[...node.children].sort(([a],[b])=>sorted(a,b)).map(([name,n])=>
      '<details data-folder="'+esc(n.key)+'" '+(query||expandedFolders.has(n.key)?'open':'')+'><summary title="'+esc(n.key)+'"><span class="chevron" aria-hidden="true">›</span>'+icon('folder')+'<span>'+esc(name)+'</span></summary><div class="branch">'+render(n)+'</div></details>')
    const leaves=node.files.sort((a,b)=>sorted(a.name,b.name)).map(({name,path})=>{
      const i=buttons.size;buttons.set(String(i),path)
      return '<button class="file '+((page==='map'?mapCurrentSource?.():file?.name)===path?'picked':'')+'" data-i="'+i+'" title="'+esc(path)+'"><em>'+esc(name.split('.').at(-1).slice(0,3).toUpperCase())+'</em><span>'+esc(name)+'</span></button>'
    })
    return dirs.join('')+leaves.join('')
  }
  $('files').innerHTML=render(root)+(items.length?'':'<p>没有可显示的源码文件。</p>')+
    (project.files.length>=2500?'<small>仅显示前 2500 个文件，可打开更小的目录。</small>':'')
  for(const d of $('files').querySelectorAll('details'))d.firstElementChild.onclick=(e)=>{
    e.preventDefault()
    d.open=!d.open
    if(query)return
    if(d.open)expandedFolders.add(d.dataset.folder)
    else expandedFolders.delete(d.dataset.folder)
  }
  for(const b of $('files').querySelectorAll('button[data-i]'))bindDrag(b,buttons.get(b.dataset.i))
  $('files').oncontextmenu=e=>{const b=e.target.closest('button[data-i]');if(b)tabContext(e,buttons.get(b.dataset.i))}
  $('files').onclick=e=>{const b=e.target.closest('button[data-i]');if(b)navigate(()=>mapOpenSource(buttons.get(b.dataset.i)))}
}
function configureSidebar(id,variable,minimum,cap,direction){
  const handle=$(id),otherSelector=direction===1?'#assistant':'aside'
  const maximum=()=>{
    const other=document.querySelector(otherSelector).getBoundingClientRect().width
    const reserve=other+(direction===-1&&$('mapPair')?655:300)
    return Math.max(minimum,Math.min(cap,window.innerWidth-reserve))
  }
  const width=()=>Math.round(handle.parentNode.getBoundingClientRect().width)
  const set=(value)=>{
    const n=Math.round(Math.max(minimum,Math.min(maximum(),value)))
    $('desk').style.setProperty(variable,n+'px')
    handle.setAttribute('aria-valuenow',n)
    handle.setAttribute('aria-valuemax',maximum())
  }
  handle.onpointerdown=e=>{
    if(e.button!==0)return
    e.preventDefault()
    const initial=e.clientX, was=width()
    handle.setPointerCapture(e.pointerId)
    handle.onpointermove=m=>set(was+direction*(m.clientX-initial))
  }
  handle.onlostpointercapture=()=>{handle.onpointermove=null}
  handle.onkeydown=e=>{
    if(!['ArrowLeft','ArrowRight','Home','End'].includes(e.key))return
    e.preventDefault()
    set(e.key==='Home'?minimum:e.key==='End'?maximum():width()+direction*(e.key==='ArrowLeft'?-16:16))
  }
  handle.ondblclick=()=>{ $('desk').style.removeProperty(variable);handle.setAttribute('aria-valuenow',width()) }
  window.addEventListener('resize',()=>{
    if($('desk').style.getPropertyValue(variable))set(width())
    else handle.setAttribute('aria-valuenow',width())
  })
  handle.setAttribute('aria-valuenow',width())
  handle.setAttribute('aria-valuemax',maximum())
}
function choose(after,origin){
  const openProject=async()=>{
    flushCodexDraft();saveMapPosition?.()
    const selected=await api('choose',{opening:typeof after!=='function'})
    if(!selected)return
    const {sources,projectMap,...result}=selected
    if(!result.files.length){notice('未找到支持的源码文件。请选一个包含源码的目录。');return}
    runForProject=false;mapRead=null;sourceGroups.reset();project=result;await loadCodexThreads(result.workspace);mode=codexSessions.get(result.workspace)?.activeMode||'ask';file=null;rightName=null;rightTabs.clear();leftCopies.clear();gridPanes=[];openFiles.clear();expandedFolders.clear();drawTree();mapLanding()
    if(typeof after==='function'){
      if(origin)await load(origin.id)
      await after();return
    }
    await showProjectMap(null,{sources,projectMap},true)
  }
  if(busy)return
  if(hasDrafts()||pending)modal('切换项目？','<p>打开另一个项目会关闭当前标签并放弃未保存的编辑。如果取消文件夹选择，当前项目不变。</p>',()=>task(openProject),'继续选择项目')
  else task(openProject)
}
function syntax(s){
  const re=/(\/\/.*|#.*)|("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')|\b(fun|val|var|class|return|if|else|private|public|static|int|void|def|import|from|as|in|for|while|try|catch|throw|async|await|function|let|const|export|true|false|nil|null|new|enum|when|package)\b|\b(\d+)\b/g
  let pos=0,html=''
  for(const m of s.matchAll(re)){
    html+=esc(s.slice(pos,m.index))+'<span class="'+['comment','str','kw','numC'][m.slice(1).findIndex(x=>x!==undefined)]+'">'+esc(m[0])+'</span>'
    pos=m.index+m[0].length
  }
  return html+esc(s.slice(pos))+'\n'
}
async function edit(name,reload=false){
  let tab=openFiles.get(name)
  if(!tab||reload){
    const saved=await api('read',{name})
    tab={saved,draft:saved.text};openFiles.set(name,tab)
  }
  const parents=name.split('/');parents.pop()
  parents.reduce((p,part)=>{const key=p?p+'/'+part:part;expandedFolders.add(key);return key},'')
  file=tab.saved;editor(tab.draft)
}
function editor(text){
  show('edit');drawFiles()
  $('main').innerHTML='<div class="editor"><pre id="gutter"></pre><pre id="syntax" aria-hidden="true"></pre><textarea id="code" aria-label="代码编辑器" wrap="off" spellcheck="false" autocapitalize="off" autocorrect="off"></textarea></div>'+
    '<div class="editorActions" hidden><button class="primary" id="save" hidden>预览修改</button></div>'
  const e=$('code')
  e.value=text
  function sync(){
    $('syntax').scrollTop=e.scrollTop;$('gutter').scrollTop=e.scrollTop;$('syntax').scrollLeft=e.scrollLeft
  }
  function paint(){
    const tab=openFiles.get(file.name),was=tab.draft!==file.text
    tab.draft=e.value
    setDirty(e.value!==file.text)
    if(was!==dirty)drawTabs()
    if(rightName===file.name)renderSplit()
    editorActions($('save'),dirty)
    $('syntax').innerHTML=syntax(e.value)
    $('gutter').textContent=e.value.split('\n').map((_,i)=>i+1).join('\n')+'\n'
    sync();updateContext()
  }
  e.oninput=paint;e.onscroll=sync;wireCodexEditor(e,'left')
  e.onkeydown=ev=>{
    if(ev.key==='Tab'){ev.preventDefault();e.setRangeText('    ',e.selectionStart,e.selectionEnd,'end');paint()}
    if(ev.metaKey&&ev.key==='s'){ev.preventDefault();$('save').click()}
  }
  $('save').onclick=()=>{if(dirty)task(()=>preview(e.value,'手动修改','',[],e.value))}
  paint()
  intro('一起读这个文件','选中几行，点「讲解」问问题。需要改代码时点「改代码」。选中了代码就只改这段；不选就从项目中找相关文件。',['请用一个例子解释这段代码','这段代码的输入和输出是什么？'])
}
function listRows(items){
  return items.map(h=>'<button class="record" data-id="'+h.id+'">'+icon('book')+'<div><span>'+esc(h.title)+'</span><small>'+esc(h.project)+' · '+new Date(h.created*1000).toLocaleDateString('zh-CN')+' · '+(h.done?'已读':'第 '+(h.step+1)+' 步')+'</small></div></button>').join('')||'<p>开始学习后，课程会保留在这里。</p>'
}
function pickHistory(e){const b=e.target.closest('[data-id]');if(b)navigate(()=>load(+b.dataset.id))}
async function refresh(){
  hist=await api('history')
  $('recent').innerHTML=listRows(hist.filter(record=>record.source!=='内置示例').slice(0,8))
  $('recent').onclick=pickHistory
}
async function historyPage(){
  await refresh();show('history')
  $('main').innerHTML='<div class="list"><h2>学习记录 · '+hist.length+'</h2><div id="insights"></div><input id="search" placeholder="按项目或课程名称搜索"><div id="records"></div></div>'
  await studyStats()
  function search(){const s=$('search').value.toLowerCase();$('records').innerHTML=listRows(hist.filter(h=>(h.title+' '+h.project).toLowerCase().includes(s)))}
  $('records').onclick=pickHistory;$('search').oninput=search;search()
  intro('从上次读到的地方继续','打开记录查看差异，点「改代码」可在原项目的最新版本上继续。也可以直接对当前项目提出修改。记录只存在这台电脑上，换电脑前请先备份。',[])
}
function sections(data){
  const records=[]
  for(const f of parsePatch(data.patch).files)for(const block of f.blocks){
    const notes=(data.lessons||[]).filter(n=>n.file===f.path&&(n.line<0?block.before:block.after).some(x=>x.n===Math.abs(n.line)))
    for(const note of notes.length?notes:[null])records.push({block,path:f.path,note})
  }
  return records
}
function compare({block,path,note},codex=false){
  function rows(sign,list){
    return list.map(r=>'<div class="'+(sign==='+'?'after':'before')+(note?.line===(sign==='+'?r.n:-r.n)?' aim':'')+'"><i>'+sign+' '+r.n+'</i><span>'+esc(r.text||' ')+'</span></div>').join('')
  }
  const before=block.before.length?'<small>修改前</small>'+rows('−',block.before):''
  const after=block.after.length?'<small>修改后</small>'+rows('+',block.after):''
  return '<small class="path">'+esc(path)+'</small>'+
    (codex&&before&&after?'<div class="codexComparePair"><div class="codebox">'+before+'</div><div class="codebox">'+after+'</div></div>':
      '<div class="codebox">'+before+after+'</div>')
}
function explanation(s){
  const [title,reason]=describeChange(s.block)
  const n=s.note
  return '<div class="insight"><div class="kicker">'+(n?'重点讲解':'本地阅读提示 · 根据片段推测')+'</div><h3>'+esc(n?.title||title)+'</h3>'+
    (n?'<p><b>原来　</b>'+esc(n.old)+'</p><p><b>现在　</b>'+esc(n.new)+'</p><p><b>例子　</b>'+esc(n.example)+'</p>':'<p>'+esc(reason)+'</p>')+
    '</div>'
}
async function load(id,reviewStep){
  const data=await api('load',{id}),items=sections(data)
  if(Number.isInteger(reviewStep))data.step=reviewStep
  show('lesson');lesson=data;steps=items;step=Math.max(0,Math.min(data.step,steps.length-1))
  syncCodexButtons();renderLesson()
  intro('问这一处改动',lesson.summary||'每次只读一处。遇到不理解的地方，直接问我。',['再简单一点，用例子讲','为什么要这样改？'])
  if(Number.isInteger(reviewStep))document.querySelector('.practice')?.scrollIntoView({block:'center'})
  if(lesson.request)userMsg(lesson.request)
  for(const m of lesson.chat)m.role==='user'?userMsg(m.body):answer(JSON.parse(m.body))
}
function renderLesson(){
  const s=steps[step]
  $('main').innerHTML='<div class="lesson"><div class="kicker">'+esc(lesson.project)+'　/　'+esc(lesson.source)+'　·　'+new Date(lesson.created*1000).toLocaleString('zh-CN')+'</div>'+
    '<h2>'+esc(lesson.title)+'</h2><div class="rail">'+steps.map((v,i)=>'<button data-step="'+i+'" class="'+(i===step?'picked':'')+'">'+(i+1)+'　'+esc(v.note?.title||base(v.path))+'</button>').join('→')+'</div>'+
    compare(s)+explanation(s)+(lesson.skipped?'<small>有 '+lesson.skipped+' 项未包含在差异中。</small>':'')+'</div>'+
    '<div class="row bottom">'+(file?'<button id="backCode">返回代码</button>':'')+'<span class="grow"></span><small>'+(step+1)+' / '+steps.length+'</small><button id="prev" '+(!step?'disabled':'')+'>上一步</button><button id="next" class="primary">'+(step+1<steps.length?'下一步 →':lesson.done?'已读 · 重新学习':'我看懂了')+'</button></div>'
  $('main').scrollTop=0
  addPractice(s)
  const rows=$('main').querySelectorAll('.before,.after')
  for(const row of rows){
    row.title='点一下，只问这一行'
    row.style.cursor='pointer'
    row.onclick=()=>{
      const selected=row.classList.contains('selectedRow')
      for(const other of rows)other.classList.remove('selectedRow')
      if(!selected)row.classList.add('selectedRow')
      updateContext()
    }
  }
  updateContext()
  const rail=document.querySelector('.rail')
  rail.onclick=e=>{const b=e.target.closest('button');if(b)move(+b.dataset.step)}
  rail.querySelector('.picked').scrollIntoView({block:'nearest',inline:'center'})
  if($('backCode'))$('backCode').onclick=()=>navigate(()=>mapOpenSource(file.name))
  $('prev').onclick=()=>move(step-1)
  $('next').onclick=()=>step+1<steps.length?move(step+1):lesson.done?move(0,false):move(step,true)
}
function move(i,done=false){
  task(async()=>{
    await api('progress',{id:lesson.id,step:i,done})
    step=i;lesson.done=done;renderLesson();await refresh()
    if(done)notice('已保存学习进度。可以从「学习记录」重新打开。')
  })
}
function userMsg(text){$('chatIntro').insertAdjacentHTML('beforeend','<p class="user">'+esc(text)+'</p>')}
function answer(a){
  $('chatIntro').insertAdjacentHTML('beforeend',codexAnswerMarkup(a))
  $('chat').scrollTop=$('chat').scrollHeight
}
async function preview(text,source,summary,lessons,original,request='',target=file,onBack=null,onApplied=null){
  const q={name:target.name,sha:target.sha,text,source,summary,lessons,request,title:request||'修改 '+base(target.name)}
  const data=await api('preview',q),items=sections(data)
  show('preview');pending={q,original,data};setDirty(true)
  $('main').innerHTML='<div class="lesson"><div class="kicker">尚未写入 · '+esc(source)+'</div><h2>检查本次修改</h2><p>'+esc(summary||'确认后将更新当前文件，并把修改前后的差异保存在本机。')+'</p>'+
    items.map(s=>'<div class="preview">'+compare(s)+'</div>').join('')+'<section id="impact">正在查找关联测试…</section></div><div class="row bottom"><small>仅修改当前文件</small><span class="grow"></span><button id="reject">返回编辑</button><button id="accept" class="primary">应用修改并学习</button></div>'
  intro('先核对，再应用','尚未运行测试。应用后会把差异、需求和讲解保存在本机。',[])
  $('reject').onclick=()=>{if(!busy){if(onBack)onBack();else editor(original)}}
  const applyChange=()=>task(async()=>{
    const saved=await api('apply',q)
    openFiles.set(saved.file.name,{saved:saved.file,draft:saved.file.text});if(file?.name===saved.file.name)file=saved.file;pending=null;setDirty(false)
    await refresh();if(onApplied)await onApplied(saved);else await load(saved.id)
    notice('已写入文件，课程已保存到本机。')
  },'正在保存…')
  $('accept').onclick=()=>{
    if(busy)return
    if(pending.failed)modal('测试未通过','<p>应用后可能影响现有功能。建议先返回编辑或核对测试预期。</p>',applyChange,'仍然应用')
    else applyChange()
  }
  try{await renderImpact(q,items)}catch(e){$('impact').textContent='分析未完成。'+e.message}
}
async function mapPreview(target,text,source,summary='',notes=[],request='',options={}){
  const q={name:target.name,sha:target.sha,text,source,summary,lessons:notes,request,title:request||'修改 '+base(target.name)}
  const data=await api('preview',q).catch(e=>{options.onError?.(e);throw e})
  const items=sections(data),review={q,data},dialog=$('mapDiff'),owner=project?.workspace
  if(options.valid&&!options.valid())throw Error('草稿已变化，请重新预览。')
  pending=review;setDirty(dirty)
  const close=(returned=false)=>{
    if(pending===review){pending=null;setDirty(dirty)}
    if(dialog.open)dialog.close()
    $('mapDiffBody').replaceChildren()
    if(returned)options.onBack?.()
  }
  $('mapDiffTitle').textContent='保存对源码的修改？'
  $('mapDiffBody').innerHTML='<p>仅更新 <code>'+esc(target.name)+'</code>，确认前不会写入文件。</p>'+
    (summary?'<p>'+esc(summary)+'</p>':'')+items.map(item=>'<div class="preview">'+compare(item)+'</div>').join('')+
    '<section id="impact">正在查找关联测试…</section><p id="mapDiffNote" role="status"></p>'+
    '<div class="row"><button id="reject" type="button">返回编辑</button><button id="accept" type="button" class="primary">确认保存</button></div>'
  $('closeMapDiff').onclick=$('reject').onclick=()=>{if(!busy)close(true)}
  dialog.oncancel=e=>{e.preventDefault();if(!busy)close(true)}
  const save=()=>task(async()=>{
    if(pending!==review||owner!==project?.workspace||options.valid&&!options.valid())throw Error('项目或草稿已变化，请重新预览。')
    let saved
    try{saved=await api('apply',q)}
    catch(e){options.onError?.(e);$('mapDiffNote').textContent=e.message;return}
    openFiles.set(saved.file.name,{saved:saved.file,draft:saved.file.text})
    close()
    await mapAcceptFile?.(saved.file,options.line)
    await refresh().catch(()=>{})
    notice('已保存 '+base(target.name)+'，可在学习记录查看差异。')
    options.onSaved?.(saved)
  },'正在保存本地文件…')
  $('accept').onclick=()=>{
    if(busy)return
    if(review.failed)modal('测试未通过','<p>建议返回编辑并核对测试结果。继续后将写入当前文件。</p>',save,'仍然保存')
    else save()
  }
  dialog.showModal();dialog.scrollTop=0
  try{await renderImpact(q,items)}catch(e){$('impact').textContent='分析未完成。'+e.message}
}
let catalog=[],autoEfforts=[],preferenceQueue=Promise.resolve()
const effortNames={minimal:'极低',low:'低',medium:'中',high:'高',xhigh:'超高',max:'最高',ultra:'Ultra',persistent:'持续推理'}
function option(element,value,label){
  const o=document.createElement('option');o.value=value;o.textContent=label;element.append(o)
}
function fillModelChoices(menu,selected=''){
  menu.replaceChildren();option(menu,'','Codex 自动')
  for(const model of catalog)option(menu,model.id,model.name)
  if(catalog.some(model=>model.id===selected))menu.value=selected
}
function fillEffortChoices(menu,modelId,previous){
  menu.replaceChildren();option(menu,'','默认')
  const available=catalog.find(model=>model.id===modelId)?.efforts||autoEfforts
  for(const effort of available)option(menu,effort,effortNames[effort])
  if(available.includes(previous))menu.value=previous
  menu.title=available.length?'选择推理强度':'本机暂未提供可选强度，将使用 Codex 默认'
}
function efforts(previous=$('effortChoice').value){
  fillEffortChoices($('effortChoice'),$('modelChoice').value,previous)
}
function renderMenuRows(){
  for(const [select,root] of [[$('modelChoice'),$('modelRows')],[$('effortChoice'),$('effortRows')]]){
    const list=[...select.options],focus=document.activeElement?.closest('.menuChoice')
    const prev=focus&&root.contains(focus)?focus.dataset.choice:null
    const y=root.scrollTop
    root.replaceChildren()
    for(const entry of list){
      const b=document.createElement('button'),check=document.createElement('span'),label=document.createElement('span')
      b.type='button';b.className='menuChoice';b.dataset.choice=entry.value
      b.setAttribute('aria-pressed',entry.value===select.value)
      check.className='menuCheck';check.textContent=entry.value===select.value?'✓':''
      check.setAttribute('aria-hidden','true')
      label.textContent=entry.textContent;b.append(check,label)
      b.onclick=()=>{select.value=entry.value;select.dispatchEvent(new Event('change'))}
      root.append(b)
    }
    root.scrollTop=y
    if(prev!==null)[...root.children].find(b=>b.dataset.choice===prev)?.focus({preventScroll:true})
  }
}
function refreshModelCaption(){
  const name=$('modelChoice').selectedOptions[0]?.textContent||'Codex 自动'
  const effort=$('effortChoice').value
  const phrase=name+' · '+(effortNames[effort]||'默认')
  $('modelCaption').textContent=phrase
  $('modelSummary').title=phrase
  $('effortInfo').textContent=effort==='persistent'?'此档位仍只发送一次请求，不会启动后台任务。':''
  renderMenuRows()
}
function rememberModels(){
  refreshModelCaption()
  const payload={model:$('modelChoice').value,effort:$('effortChoice').value}
  preferenceQueue=preferenceQueue.then(async()=>{
    while(busy)await new Promise(resolve=>setTimeout(resolve,40))
    await api('set_model_preferences',payload)
  }).catch(e=>notice('未能记住本次选择：'+(e.message||String(e))))
}
async function configureModels(){
  const result=await api('models')
  catalog=result?.models||[];autoEfforts=result?.auto_efforts||[]
  fillModelChoices($('modelChoice'),result?.saved?.model)
  efforts(result?.saved?.effort||'');refreshModelCaption()
  $('modelChoice').onchange=()=>{efforts();rememberModels()}
  $('effortChoice').onchange=rememberModels
}
function routeNotice(message,button){
  const bar=$('mapJob')||document.createElement('div')
  if(!bar.id){bar.id='mapJob';$('graph').prepend(bar)}
  bar.innerHTML='<span role="status">'+esc(message)+'</span>'+button
  bar.hidden=false
  if($('analysisText'))$('analysisText').textContent=message
}

function mapRetry(opening,options,title,detail,local=false){
  const retryFile=options?.retryFile
  routeNotice(title+'。'+detail,'<button class="line" id="retryMap">'+
    (local?'重新读取导图':retryFile?'仅重试此文件':'检查范围并重试')+'</button>')
  const retry=()=>task(()=>local?readCompletedMap(opening,options):
    retryFile?prepareFailedFile(retryFile,opening):prepareProjectMap(opening,options))
  $('retryMap').onclick=retry
  if($('atlasRoute')&&!options?.regenerate&&!options?.refresh&&!retryFile)$('atlasRoute').onclick=retry
}

async function readCompletedMap(opening,options){
  routeNotice('分析已完成，正在读取本机导图…','')
  try{await showProjectMap(null,null,opening,!options?.retryFile)}
  catch(e){mapRetry(opening,options,'导图已保存，读取失败',e.message||String(e),true)}
}

async function generateProjectMap(proposal,opening,options){
  // Cancel bypasses the request queue. Do not enable it before dispatch.
  await bridge
  routeNotice(options.caption+' · 正在连接 Codex，'+(options.retryFile?'仅重试 '+options.retryFile+'…':'准备分析项目…'),
    '<span id="mapElapsed">已等待 0 秒</span><button class="line" id="cancelMap">取消生成</button>')
  const route=$('atlasRoute'),openRoute=route.onclick
  route.onclick=()=>notice('学习路线正在生成，完成后会自动打开。')
  const cancel=$('cancelMap'),elapsed=$('mapElapsed'),start=Date.now()
  const timer=setInterval(()=>{
    elapsed.textContent='已等待 '+Math.floor((Date.now()-start)/1000)+' 秒'
  },1000)
  cancel.onclick=async()=>{
    cancel.disabled=true
    cancel.textContent='正在取消…'
    try{await api('cancel_map')}
    catch(e){cancel.disabled=false;cancel.textContent='取消生成';notice(e.message||String(e))}
  }
  let result
  try{
    window.mapProgress=state=>{
      if(cancel.disabled)return
      const status=$('mapJob').querySelector('[role=status]')
      status.textContent=[options.caption,state.stage,state.total?state.done+'/'+state.total+' 批次':'',
        state.active?'正在处理：'+state.active:'',state.reused?'本次已复用 '+state.reused+' 批':'',
        state.retry?'重试原因：'+state.retry:''].filter(Boolean).join(' · ')
      if(!options.regenerate&&!options.refresh&&!options.retryFile)$('graph').updateAnalysis?.(state)
      if($('analysisText'))$('analysisText').textContent=status.textContent
    }
    result=await api('map_enhance',{token:proposal.token,approve:true,stream:true,
      regenerate:options.regenerate,...(options.retryFile?{retryFile:options.retryFile}:{}),...options.selection})
    if(result?.cancelled){
      mapRetry(opening,options,options.retryFile?'已取消单文件重试':'已取消生成',
        options.retryFile?'其他文件结果保持不变。':options.refresh?
          '上次导图仍可阅读。选择同一模型和强度后可继续兼容批次。':'选择同一模型和强度后可继续兼容批次。')
      return
    }
    if(!result?.chapters&&!result?.partial)throw Error('Codex 未返回可用章节。')
  }catch(e){
    mapRetry(opening,options,'分析已暂停',e.message||String(e))
    return
  }finally{
    clearInterval(timer);window.mapProgress=null
    if(options.regenerate||options.refresh||options.retryFile)route.onclick=openRoute
  }
  await readCompletedMap(opening,options)
  if(options.retryFile)notice(options.retryFile+(result.retryFailed?' 仍未完成，可查看更新后的失败原因。':' 已补齐，未重跑其他文件。'))
}

function previewExcerpts(files){
  return files.map(f=>'<details><summary>'+esc(f.path)+' · '+f.lines.length+' 行'+'</summary><pre class="sourcePeek">'+
    esc(f.lines.map((line,i)=>(i&&f.numbers[i]!==f.numbers[i-1]+1?'…\n':'')+f.numbers[i]+'  '+line).join('\n'))+'</pre></details>').join('')
}

async function prepareFailedFile(path,opening){
  if(!logged)throw Error('请先打开 Codex 面板并连接账户。')
  const proposal=await api('map_preview',{retryFile:path})
  const selection=proposal.retrySelection
  if(!selection||proposal.files.length!==1||proposal.files[0].path!==path)throw Error('未能核对单文件重试范围。')
  const model=(proposal.models||[]).find(m=>m.id===selection.model)?.name||selection.model||'Codex 自动'
  const caption=model+' · '+(effortNames[selection.effort]||selection.effort||'默认')
  $('modal').close()
  modal('仅重试此文件',
    '<p><b>'+esc(path)+'</b></p><p>沿用失败批次的设置：'+esc(caption)+'。</p>'+
    '<p>仅发送下列文件片段中仍需分析的部分。保留其他结果，不重新分析整个项目。此操作使用 Codex 额度。</p>'+
    previewExcerpts(proposal.files),
    ()=>task(()=>generateProjectMap(proposal,opening,{regenerate:false,retryFile:path,selection,caption}),'正在重试此文件…'),
    '确认重试')
}

async function prepareProjectMap(opening,options={}){
  const regenerate=options.regenerate===true,refresh=options.refresh===true
  if(!logged){
    routeNotice(refresh?'连接 Codex 账户后，点击「更新导图」。':
      regenerate?'连接 Codex 账户后，点击「重新生成」。':'连接 Codex 账户后，点击「学习路线」继续。',
      '<button type="button" id="mapConnectCodex">打开 Codex</button>')
    $('mapConnectCodex').onclick=()=>$('graph').openCodex()
    return
  }
  if(!regenerate&&!refresh)$('atlasRoute').onclick=()=>task(()=>prepareProjectMap(opening,options))
  routeNotice('正在检查可预览的源码片段。','')
  try{
    const proposal=await api('map_preview',{regenerate})
    if(!proposal.files.length){
      routeNotice('没有可发送的源码片段。疑似敏感文件和部分配置会自动跳过。','')
      return
    }
    if(regenerate||refresh)$('mapJob').hidden=true
    else routeNotice('点击「学习路线」选择模型并生成。','')
    const models=proposal.models||[]
    const chat=$('modelChoice').value?{model:$('modelChoice').value,effort:$('effortChoice').value}:null
    const preference=options.selection||proposal.pending||proposal.previous||chat
    modal(refresh?'更新项目导图':regenerate?'重新生成项目导图':'确认发送给 Codex',
      '<div class="mapChoices"><label for="mapModel">模型<select id="mapModel"></select></label>'+
      '<label for="mapEffort">推理强度<select id="mapEffort"></select></label></div>'+
      '<p id="mapChoiceNote" aria-live="polite"></p>'+
      '<p>共 '+proposal.files.length+' 份源码片段'+(regenerate||refresh?'。原导图会在新结果生成成功后替换。':'')+'</p>'+
      ((proposal.partial||proposal.indexed>proposal.files.length)?'<p>本批索引 '+proposal.indexed+' 份源码，导图仅覆盖以下片段。</p>':'')+
      (refresh?'<p>以下是可发送的片段。同一模型与强度只复用源码、依赖和范围均匹配的批次；无法确认依赖、换模型或需要全局复核时，可能会发送更多片段。确认后才使用账号额度。</p>':
        '<p>确认后，Codex 会根据下列片段生成功能架构和学习路线。小项目一次分析，大项目提前分批；失败后可能切换分批或重试，使用账号额度。范围变化时重新确认。</p>')+
      previewExcerpts(proposal.files),
      ()=>{
        const model=$('mapModel'),effort=$('mapEffort')
        const selection={model:model.value,effort:effort.value}
        const caption=model.selectedOptions[0].textContent+' · '+effort.selectedOptions[0].textContent
        task(()=>generateProjectMap(proposal,opening,{regenerate,refresh,selection,caption}),'正在分析项目…')
      },refresh?'确认并更新':'确认并生成')
    const model=$('mapModel'),effort=$('mapEffort')
    for(const item of models)option(model,item.id,item.name)
    option(model,'','Codex 自动')
    if(preference&&(preference.model===''||models.some(item=>item.id===preference.model)))model.value=preference.model
    const resumeHint=()=>{
      const match=proposal.resume&&proposal.pending?.model===model.value&&proposal.pending?.effort===effort.value
      $('ok').textContent=match?'确认并继续':refresh?'确认并更新':'确认并生成'
      $('mapChoiceNote').textContent=match?'可继续同一模型与强度的已完成批次。':
        !models.length?'本机暂无模型列表，只能使用 Codex 默认设置。':
        !model.value||!effort.value?'使用 Codex 默认设置时，不会复用其他次生成的批次。':
        '此选择仅用于本次导图，不改变右侧问答和改代码的设置。'
    }
    const fill=(preferred='')=>{
      const levels=models.find(item=>item.id===model.value)?.efforts||[]
      effort.replaceChildren()
      for(const level of levels)option(effort,level,effortNames[level]||level)
      if(!levels.length)option(effort,'','默认')
      if(levels.includes(preferred))effort.value=preferred
      else if(levels.includes('medium'))effort.value='medium'
      resumeHint()
    }
    model.onchange=()=>fill(effort.value)
    effort.onchange=resumeHint
    fill(preference?.model===model.value?preference.effort:'')
    model.focus()
  }catch(e){
    mapRetry(opening,options,'预览失败',e.message||String(e))
  }
}

function mapLanding(){
  show('map')
  $('main').innerHTML='<div class="page projectMap"><div class="kicker">LEARN CODE / 项目导图</div>'+
    (project?'<h1>'+esc(project.name)+'</h1><p>先读取本机源码。生成导图前，仍需确认发送范围。</p><button id="mapReadAgain" class="line">重新读取导图</button>':
      '<h1>先打开一个项目</h1><p>从功能架构看项目分工，或让 Codex 根据你确认的源码片段生成学习路线。</p><button id="mapOpen" class="primary">打开项目</button>')+'</div>'
  if(project)$('mapReadAgain').onclick=()=>navigate(()=>showProjectMap(null,null,true))
  else {
    $('mapOpen').disabled=document.body.classList.contains('starting')
    $('mapOpen').onclick=()=>choose()
  }
  intro('从项目导图开始','打开项目后，点击「功能架构」或「学习路线」查看源码。',[])
}
async function showProjectMap(settings=null,scanned=null,opening=false,forceRoute=false){
  if(!project){mapLanding();return}
  await readMapFilesPreference()
  const config=settings||((mapRead?.project===project)?mapRead.config:null)||{scope:'',only:'',offset:0,previous:[]}
  const sources=scanned?.sources||await api('sources',{complete:true,scope:config.scope,only:config.only,offset:config.offset,focus:config.focus??file?.name??''})
  const wholeProject=!config.scope&&!config.only&&!config.offset
  const needsPlan=wholeProject&&!sources.atlas.plan
  if(!wholeProject&&!scanned?.localOnly){
    const all=await api('sources',{complete:true})
    const included=new Map(sources.files.map(f=>[f.path,f.sha]))
    const matching=new Set(all.files.filter(f=>included.get(f.path)===f.sha&&
      (!all.atlas.snapshot||all.atlas.snapshot.manifest[f.path]===f.sha)).map(f=>f.path))
    sources.atlas.partial=(all.atlas.plan?.architecture||[]).map(m=>({...m,
      nodes:m.nodes.filter(n=>matching.has(n.path)).map(n=>n.target&&!matching.has(n.target.path)?{...n,target:null}:n)
    })).filter(m=>m.nodes.length)
  }
  const data=scanned?.projectMap||await api('project_map',{scope:config.scope})
  mapRead={project,config:{...config,focus:config.focus??file?.name??''}}
  const selectScope=next=>navigate(()=>showProjectMap(next))
  const coverageDialog=()=>{
    const c=sources.coverage, at=mapRead.config
    const failures=sources.files.filter(f=>f.parseFailed)
    const byFailure=new Map()
    for(const f of sources.atlas.analysisFailures||[]){
      if(!byFailure.has(f.path))byFailure.set(f.path,[])
      byFailure.get(f.path).push(f)
    }
    const unfinished=[...byFailure.entries()]
    const analysisDiagnostics=unfinished.map(([path,rows],i)=>{
      const reasons=rows.map(r=>'<p>'+esc((r.stage==='design'?'功能架构':'学习路线')+'：'+r.reason+
        ' · 片段 L'+r.line+(r.end>r.line?'–L'+r.end:'')+
        (r.batchSize>1?' · 同批 '+r.batchSize+' 份文件，无法认定由此文件引起':'') )+'</p>').join('')
      return '<article><b>'+esc(path)+'</b>'+reasons+
        '<div><button class="line" data-analysis-source="'+i+'">定位源码</button> '+
        '<button class="line" data-analysis-retry="'+i+'">仅重试此文件</button></div></article>'
    }).join('')
    const diagnostics=failures.map((f,i)=>{
      const d=f.diagnostic
      const where=d?.line?' · 第 '+d.line+' 行'+(d.column?'第 '+d.column+' 列':''):''
      return '<article><b>'+esc(f.path+where)+'</b>'+
        '<p>'+esc(d?d.type+': '+d.message:'未能解析此文件。')+'</p>'+
        (d?'<small>'+esc(d.stage+' · 解析器 '+d.parser)+'</small>':'')+
        '<div><button class="line" data-diagnostic="'+i+'">定位源码</button> '+
        '<button class="line" data-reindex="'+i+'">仅重试此文件</button></div></article>'
    }).join('')
    const details=[
      '项目结构会列出当前目录中可读取的文件；代码导图只解析支持的源码，不运行项目。',
      c.only?'单文件分析：'+c.only:c.scope?'当前目录：'+c.scope:'当前范围：整个项目',
      '已索引 '+(c.included-failures.length)+' / '+c.candidateCount+' 份源码。'+
        (failures.length?'未通过解析的文件仍可读，但不用于导图入口或模型分析。':''),
      sources.atlas.refreshNeeded?'单文件索引已更新。现有导图保留；要把新源码纳入路线，请选择更新或重新生成并确认范围。':'',
      c.oversize?'另有 '+c.oversize+' 份源码超过单文件 300 KB 限制，未计入候选。':'',
      c.excluded?'已避开 '+c.excluded+' 份凭据命名、压缩脚本或声明文件。':'',
      c.protected||c.unreadable?'本批另外跳过 '+c.protected+' 份疑含敏感信息的文件及 '+c.unreadable+' 份不可读文件。':'',
      c.more?'当前批次容量已到。可继续下一批，或缩小到相关子目录。分属不同批次的函数不会自动连线。':'',
      c.scanLimited?'这里列出了前 2500 个文件。可直接输入更深的子目录，继续分析。':'',
      '能读到文件，不等于能还原所有分支。解析不了的语法、动态调用和未展开路径会留出提示。'
    ].filter(Boolean)
    const choices=c.folders.map(n=>'<option value="'+esc(n)+'"></option>').join('')
    modal('导图分析范围',details.map(t=>'<p>'+esc(t)+'</p>').join('')+
      '<p id="parseRetryNote" role="status" hidden></p>'+
      (analysisDiagnostics?'<details class="indexDetails" id="analysisFailures" open><summary>导图分析未完成（'+unfinished.length+
        ' 份）</summary><p>'+(sources.atlas.complete||sources.atlas.snapshot?'原导图仍可使用；本次已完成的批次也已保留。新结果全部补齐后才替换原导图。':
          '已完成的结果会保留，可单独重试以下文件。')+'</p>'+analysisDiagnostics+'</details>':'')+
      (diagnostics?'<details class="indexDetails" open><summary>解析诊断（'+failures.length+' 份）</summary>'+diagnostics+'</details>':'')+
      '<details class="indexDetails" id="indexDetails"><summary>索引与调用统计</summary>'+
      sources.report.map(t=>'<p>'+esc(t)+'</p>').join('')+'</details>'+
      '<label for="scopePath">子目录（留空回到整个项目）</label><input id="scopePath" type="text" list="scopeOptions" value="'+esc(c.scope)+'" placeholder="例如 src/components" spellcheck="false"><datalist id="scopeOptions">'+choices+'</datalist>'+
      '<div class="row scopeActions">'+(c.offset?'<button id="scopePrev">上一批</button>':'')+(c.more?'<button id="scopeNext">下一批</button>':'')+(c.only?'<button id="scopeClear">回到目录分析</button>':'')+'</div>',
      ()=>selectScope({scope:$('scopePath').value.trim(),only:'',offset:0,previous:[]}), '分析此目录')
    const step=next=>{$('modal').close();selectScope(next)}
    if($('scopePrev'))$('scopePrev').onclick=()=>step({...at,offset:at.previous.at(-1)||0,previous:at.previous.slice(0,-1)})
    if($('scopeNext'))$('scopeNext').onclick=()=>step({...at,offset:c.end,previous:at.previous.concat(c.offset)})
    if($('scopeClear'))$('scopeClear').onclick=()=>step({...at,only:'',offset:0,previous:[]})
    for(const b of $('body').querySelectorAll('[data-analysis-source]'))b.onclick=()=>task(async()=>{
      const [path,rows]=unfinished[+b.dataset.analysisSource]
      const disk=await api('read',{name:path})
      const unchanged=sources.files.find(f=>f.path===path)?.sha===disk.sha
      $('modal').close()
      await $('graph').previewFailedSource(path,unchanged?rows[0].line:1,disk)
      if(!unchanged)notice('源码已变化，打开了当前版本；原失败片段不再定位。')
    })
    for(const b of $('body').querySelectorAll('[data-analysis-retry]'))b.onclick=()=>
      task(()=>prepareFailedFile(unfinished[+b.dataset.analysisRetry][0],opening))
    for(const b of $('body').querySelectorAll('[data-diagnostic]'))b.onclick=()=>{
      $('modal').close()
      $('graph').previewDiagnostic(failures[+b.dataset.diagnostic])
    }
    for(const b of $('body').querySelectorAll('[data-reindex]'))b.onclick=()=>task(async()=>{
      const before=failures[+b.dataset.reindex],note=$('parseRetryNote')
      b.disabled=true
      note.hidden=false
      note.textContent='正在重新解析 '+before.path+'（仅本机）…'
      try{
        const fresh=await api('reindex_python',{name:before.path})
        const state=saveMapPosition?.()
        if(state)sources.atlas.saved=state
        if(sources.atlas.plan&&before.sha!==fresh.sha){
          const snapshot=sources.atlas.snapshot||{revision:sources.atlas.revision,
            manifest:Object.fromEntries(sources.files.map(f=>[f.path,f.sha])),changed:[],added:[],missing:[]}
          const changed=new Set(snapshot.changed)
          if(Object.hasOwn(snapshot.manifest,fresh.path)){
            if(snapshot.manifest[fresh.path]===fresh.sha)changed.delete(fresh.path)
            else changed.add(fresh.path)
          }
          sources.atlas.snapshot={...snapshot,changed:[...changed].sort()}
          sources.atlas.complete=false
        }
        sources.files=sources.files.map(f=>f.path===fresh.path?fresh:f)
        if(!fresh.parseFailed){
          sources.atlas.singleFileRefresh=true
          if(sources.atlas.plan)sources.atlas.refreshNeeded=true
        }
        $('modal').close()
        await showProjectMap(at,{sources,projectMap:data,localOnly:true})
        $('mapCoverage').click()
        const result=$('parseRetryNote')
        result.hidden=false
        result.textContent=fresh.path+(fresh.parseFailed?' 仍未通过解析，诊断已更新。':' 已通过解析。')+'没有调用 Codex。'
      }catch(e){
        note.textContent='重新解析失败：'+(e.message||String(e))
        if(!$('modal').open)notice(note.textContent)
        b.disabled=false
      }
    },'正在本机解析…')
  }
  show('map')
  $('main').innerHTML='<div id="mapPair"><section id="graph" aria-label="项目导图"></section>'+
    '<div id="mapGrip" role="separator" aria-label="调整导图与学习面板宽度" aria-orientation="vertical" aria-valuemin="26" aria-valuemax="55" aria-valuenow="40" title="拖动调整学习面板宽度；双击恢复默认" tabindex="0"></div>'+
    '<section id="mapStudy" aria-label="学习面板"><div id="mapStudyHeader"><div id="mapStudyTabs" role="tablist" aria-label="学习面板视图">'+
    '<button type="button" id="mapTabSource" role="tab" aria-controls="mapStudySource" aria-selected="true">源码</button>'+
    '<button type="button" id="mapTabCodex" role="tab" aria-controls="mapStudyCodex" aria-selected="false" tabindex="-1" title="查看当前节点讲解与提问">Codex</button></div><div id="mapStudyAccount" hidden></div></div>'+
    '<div id="mapStudySource" role="tabpanel" aria-labelledby="mapTabSource"><div id="mapGroupWorkspace" aria-label="源码分组"><section id="mapPrimaryGroup" data-source-group="main"><div class="sourceGroupBar"><div id="mapFileTabs" aria-label="打开的源码文件" hidden></div><button type="button" id="mapFoldPrimary" class="sourceGroupButton" title="收起第一个源码组" aria-label="收起第一个源码组" hidden>⌃</button></div><div id="mapSourceDeck"><section id="mapSource" aria-label="当前源码" hidden>'+
    '<div class="row sourceHead"><div class="sourceIdentity"><b id="sourceName"></b><small id="sourcePos"></small></div><button id="sourceAnalyse" title="只分析这一份源码" hidden>分析此文件</button><button id="sourceEdit" title="在这里编辑源码" aria-pressed="false">编辑</button><button id="sourceClose" aria-label="关闭对照源码">×</button></div>'+
    '<div id="mapSourceSurface"><div id="mapLines" tabindex="0"></div><textarea id="mapCode" aria-label="导图源码编辑器" wrap="off" spellcheck="false" autocapitalize="off" autocorrect="off" hidden></textarea></div>'+
    '<div class="row" id="mapCodeActions" hidden><span id="mapCodeState" role="status"></span><button id="mapEditCancel" title="取消编辑">取消</button><button id="mapEditSave" class="primary" title="先预览改动，确认后才写入文件">保存…</button></div></section>'+
    '<div id="mapSourceBlank"><b>打开源码</b><p>从文件栏、导图节点或学习步骤打开。拖入文件也可以打开。</p></div></div></section><div id="mapComparePanels" aria-label="其他源码分组" hidden></div></div><div id="mapSourceDropHint" hidden><span></span></div></div>'+
    '<div id="mapStudyCodex" role="tabpanel" aria-labelledby="mapTabCodex" hidden></div>'+
    '<div id="mapStudyFoot"><div id="routeGoal" hidden><span class="goalLabel">本次目标</span><span id="routeGoalText"></span></div>'+
    '<div id="mapDetails"></div></div></section></div>'
  $('chatIntro').innerHTML='<section id="mapCoach"><h3></h3><p></p></section>'
  $('mapCoach').insertAdjacentHTML('beforeend','<p id="mapStepTip"></p>')
  drawGraph(sources,data,{opening,forceRoute,needsPlan,openCoverage:coverageDialog,
    regenerate:wholeProject&&!needsPlan?()=>navigate(()=>prepareProjectMap(opening,
      sources.atlas.snapshot?{refresh:true}:{regenerate:true})):null,
    whole:()=>navigate(()=>showProjectMap({scope:'',only:'',offset:0,previous:[],focus:''},null,false,true)),
    only:name=>selectScope({...mapRead.config,only:name,offset:0,previous:[]})})
  $('reloadMap').onclick=()=>{
    $('mapProjectMenu').open=false
    navigate(()=>showProjectMap(null,{rescanOnly:true}))
  }
  if(needsPlan){
    $('atlasRoute').onclick=()=>task(()=>prepareProjectMap(opening))
    if(sources.atlas.analysisFailures?.length)routeNotice('部分分析未完成。可在「查看详情」中检查失败文件。','')
    else if(scanned?.localOnly||scanned?.rescanOnly)routeNotice('本机索引已更新。点击「学习路线」可核对并确认生成。','')
    else if(forceRoute)mapRetry(opening,undefined,'源码已变化','请重新核对发送范围。')
    else await prepareProjectMap(opening)
  }
}
const codexSessions=new Map()
const chatHex=()=>Array.from(crypto.getRandomValues(new Uint8Array(16)),v=>v.toString(16).padStart(2,'0')).join('')
const newThread=(id='base')=>({id,draft:'',turns:[]})
const newThreadGroup=()=>({selected:'base',threads:[newThread()]})
function codexGroup(kind=mode,workspace=project?.workspace||''){
  if(!codexSessions.has(workspace))codexSessions.set(workspace,{ask:newThreadGroup(),propose:newThreadGroup()})
  return codexSessions.get(workspace)[kind]
}
function codexThread(kind=mode,workspace=project?.workspace||''){
  const group=codexGroup(kind,workspace)
  return group.threads.find(t=>t.id===group.selected)||group.threads[0]
}
async function loadCodexThreads(workspace){
  if(!workspace||codexSessions.has(workspace))return
  try{
    const saved=await api('codex_threads',{workspace})
    const result={activeMode:saved?.active_mode||(saved?.propose?.turns?.length&&!saved?.ask?.turns?.length?'propose':'ask')}
    for(const kind of ['ask','propose']){
      const extra=saved?.extra?.[kind]||{}
      const threads=[{...newThread(),...saved?.[kind],id:'base'},...(extra.threads||[])]
      for(const st of threads)for(const t of st.turns){
        if(t.status==='working'&&t.persistentRun===true){
          t.status='blocked';t.message='重新打开后还不能核对上一轮 Codex 的最终状态。没有自动补写或重复发送；请先核对原对话。'
          appendCodexActivity(t,'run_unconfirmed')
          delete t.retry
        }else if(['working','preparing','confirming'].includes(t.status)){
          if(t.status==='working'&&!t.localAdvice)appendCodexActivity(t,'run_interrupted')
          t.status='error';t.message='上次请求未完成。'+(t.retry?'可在这里重试。':'请重新发送。')
        }
      }
      result[kind]={selected:extra.selected||'base',threads}
    }
    codexSessions.set(workspace,result)
  }catch(error){notice('无法读取本机 Codex 对话：'+error.message)}
}
function saveCodexThread(kind,workspace,thread){
  if(!workspace)return
  const state={draft:thread.draft.slice(0,8000),turns:thread.turns.slice(-100).map(t=>{
    const {live,review,batch,batchPicks,consent,phase,startedAt,activityAt,publicPreview,activityOpen,archive,retryConfirm,...row}=t
    return t.activity?{...row,activity:codexActivityCodes(t)}:row
  })}
  while(state.turns.length>1&&new TextEncoder().encode(JSON.stringify(state)).length>980000)state.turns.shift()
  api('set_codex_thread',{workspace,mode:kind,conversation:thread.id,state}).catch(error=>notice('未能保存本机 Codex 对话：'+error.message))
}
function renderConversationMenu(){
  const group=codexGroup(),box=$('codexConversationList')
  box.innerHTML='<button type="button" data-codex-new>＋ 新对话</button><small>'+(mode==='ask'?'讲解':'改代码')+' · 当前项目</small>'+
    group.threads.slice().reverse().map(t=>{
      const title=(t.turns[0]?.question||t.draft||'新对话').replace(/\s+/g,' ').slice(0,45)
      const label=(t.id===group.selected?'✓ ':'')+title+(t.turns.at(-1)?.status==='working'?' · 进行中':'')
      return '<button type="button" data-conversation="'+t.id+'" title="'+esc(title)+'" '+(t.id===group.selected?'aria-current="true"':'')+'>'+esc(label)+'</button>'
    }).join('')
  box.querySelector('[data-codex-new]').onclick=()=>{
    if(busy)return
    const next=newThread(chatHex());group.threads.push(next)
    saveCodexThread(mode,project?.workspace||'',next)
    selectCodexConversation(next.id)
  }
  box.querySelectorAll('[data-conversation]').forEach(b=>b.onclick=()=>selectCodexConversation(b.dataset.conversation))
}
function selectCodexConversation(id){
  if(busy)return
  const group=codexGroup(),workspace=project?.workspace||''
  if(!group.threads.some(t=>t.id===id))return
  flushCodexDraft();resetHint()
  group.selected=id
  if(workspace)api('set_codex_conversation',{workspace,mode,conversation:id}).catch(()=>notice('未能保存当前 Codex 对话。'))
  $('codexConversationMenu').open=false
  setMode(mode)
  $('prompt').focus()
}
$('codexConversationMenu').addEventListener('toggle',()=>{
  if($('codexConversationMenu').open)renderConversationMenu()
})
document.addEventListener('pointerdown',e=>{
  const menu=$('codexConversationMenu')
  if(menu.open&&!menu.contains(e.target))menu.open=false
})
const draftTimers=new Map()
const codexDraftKey=(kind,workspace,thread)=>workspace+':'+kind+':'+thread.id
function flushCodexDraft(kind=mode,workspace=project?.workspace||''){
  const thread=codexThread(kind,workspace),key=codexDraftKey(kind,workspace,thread)
  if(!draftTimers.has(key))return
  clearTimeout(draftTimers.get(key));draftTimers.delete(key)
  saveCodexThread(kind,workspace,thread)
}
function saveCodexDraft(){
  const kind=mode,workspace=project?.workspace||'',thread=codexThread(),key=codexDraftKey(kind,workspace,thread)
  thread.draft=$('prompt').value
  clearTimeout(draftTimers.get(key))
  draftTimers.set(key,setTimeout(()=>{draftTimers.delete(key);saveCodexThread(kind,workspace,thread)},350))
}
function localAdviceText(text){
  return typeof text==='string'&&text.length<=30&&/^(?:(?:那|所以)[，、, ]*)?(?:现在|接下来)?(?:咋办|怎么办|怎么处理|下一步怎么做|接下来呢|下一步呢)(?:啊|呢|呀|了)?[。？?！! ]*$/.test(text.trim())
}
function advisoryTurn(turn){
  return turn?.localAdvice===true||turn?.status==='clarify'&&localAdviceText(turn.question)
}
function lastProjectWorkTurn(thread){
  return thread.turns.findLast(turn=>!advisoryTurn(turn))
}
function openWorkflow(thread=codexThread(),kind=mode){
  for(let i=thread.turns.length-1;i>=0;i--){
    const turn=thread.turns[i]
    if(kind==='propose'&&advisoryTurn(turn))continue
    if(turn.workflow)return turn.workflowClosed?null:turn
  }
  return null
}
function editSourceHints(){
  const tab=activeCodeEditor()?.tab,pick=page==='map'?mapPick?.():null
  return {focus:pick?.name||recordFocus||mapFocus||tab?.saved?.name||'',
    exclude:[...openFiles.entries()].filter(([,row])=>row.draft!==row.saved.text).map(([name])=>name)}
}
function pickedSources(turn){
  const files=turn.workflow?.source_plan?.files
  if(!Array.isArray(files))return null
  return turn.selectedSources??files.map(row=>row.name)
}
function sourcePlanMarkup(turn){
  const plan=turn.workflow?.source_plan,items=plan?.files
  if(!Array.isArray(items))return ''
  if(plan.error)return '<p class="codexError" role="alert">'+esc(plan.error)+'</p>'
  const names=pickedSources(turn),issues=plan.missing||[],closed=turn.workflowClosed
  const focused=Array.isArray(plan.reconfirmed_edit_candidates)&&plan.reconfirmed_edit_candidates.length>0
  const probe=!closed?'<div class="codexProbeOption">'+(projectProbeReady?
    '<small>'+ (focused?'本次只会读勾选且标记「可提差异」的候选文件，并送给 Codex。':'确认执行后，Codex 会在本项目内按需搜索和读取源码，读取的内容会发送给 Codex。')+'不会运行命令或测试。</small>':
    '<button class="line" type="button" data-enable-probe>连接 OpenAI 以查阅项目</button><small>只需连接一次。登录成功后回到这张卡确认执行，不会自动运行。</small>')+'</div>':''
  const recovery=plan.requires_probe?'<p class="codexNoReplay">'+(plan.coverage_recovery?
    '上一轮没有读完。确认后优先批量读取已定位的未读文件，不扩大修改范围。':
    '不会重发上一轮没有改动的固定清单。确认后只按原计划按需查阅，不扩大修改范围。')+'</p>':''
  const priority=new Set(plan.priority_sources||[])
  const reconfirmed=new Set(plan.reconfirmed_edit_candidates||[])
  return '<details class="codexSourcePlan" '+(!closed&&(!projectProbeReady||plan.requires_probe||issues.length||items.some(row=>row.named))?'open':'')+'>'+
    '<summary>将核对的完整源码 <small data-source-count>'+names.length+' / '+items.length+' 个'+
    (issues.length?' · '+issues.length+' 项未纳入':'')+'</small></summary>'+
    recovery+(reconfirmed.size?'<p>已找回此前采纳的候选修复。本次只读取标记「可提差异」且仍勾选的文件，剩余文件留待另行核对。</p>':'')+
    (focused?'':'<p>这些是优先查阅的线索，不是固定清单。当前项目内的关联源码可按需读取；取消勾选的文件不会发送。</p>')+
    '<div class="codexSourceFiles">'+items.map((row,i)=>'<label><input type="checkbox" data-source-choice="'+i+'" aria-label="发送 '+esc(row.name)+'" '+
      (names.includes(row.name)?'checked ':'')+(closed?'disabled':'')+'><code title="'+esc(row.name)+'">'+esc(row.name)+'</code>'+
      '<small>'+(reconfirmed.has(row.name)?'可提差异 · ':priority.has(row.name)?'优先补读 · ':row.named?'指定 · ':'')+Math.max(1,Math.ceil(row.bytes/1000))+' KB</small></label>').join('')+
    (items.length?'':'<p>没有找到符合范围且可安全发送的完整文件。</p>')+'</div>'+
    (issues.length?'<ul class="codexSourceIssues">'+issues.map(row=>'<li>'+esc(row.ref)+'：'+esc(row.reason)+'</li>').join('')+'</ul>':'')+probe+'</details>'
}
function sourceCoverageMarkup(coverage,blocked){
  if(!coverage||!Number.isInteger(coverage.completeFiles))return ''
  const missed=coverage.missing||[],obstacles=Array.isArray(blocked)?blocked:[]
  return '<details class="codexSourcePlan codexSourceCoverage" '+(missed.length||obstacles.length?'open':'')+'>'+
    '<summary>源码覆盖 <small>'+coverage.completeFiles+' 个完整文件'+(missed.length?' · '+missed.length+' 项未纳入':'')+'</small></summary>'+
    (Number.isInteger(coverage.toolCalls)?'<p>按需查阅 '+coverage.toolCalls+' 次；没有运行项目构建或测试。</p>':'')+
    (coverage.truncated?'<p>只核对本轮覆盖范围，不代表全项目已检查。</p>':'')+
    (missed.length?'<ul class="codexSourceIssues">'+missed.map(row=>'<li>'+esc(row.ref)+'：'+esc(row.reason)+'</li>').join('')+'</ul>':'')+
    (obstacles.length?'<p>仍有待确认：</p><ul>'+obstacles.map(text=>'<li>'+esc(text)+'</li>').join('')+'</ul>':'')+'</details>'
}
function continueText(text){
  return /^(?:(?:好的?|ok|okay|那(?:么)?|接下来|然后|就|请|麻烦你|你|帮我|现在|直接)[，,、 ]*){0,8}(?:继续(?:往下)?(?:做|弄|执行|改|处理)?(?:未完成(?:项|的部分)?|剩下的)?(?:吧|一下)?|接着(?:做|处理)(?:剩下的|未完成的)(?:吧)?|把(?:刚才|上次|上一轮)(?:没做完|还没做完|没完成|还没完成|未完成)的(?:部分|事项)?(?:继续(?:做|改|处理)?|接着(?:做|改|处理)?)(?:吧|一下)?|continue(?: please)?)[。！!. ]*$/i.test(text)
}
function oldContinueAfterTimeout(turn){
  return turn?.status==='error'&&turn.retry?.type==='continue'&&continueText(turn.question||'')&&
    String(turn.message||'').startsWith('当前对话没有可以安全接续的计划。')
}
function timedProjectRetry(turn){
  return turn?.status==='error'&&turn.retry?.type==='execute'&&!!turn.approvedWorkflow&&
    (turn.projectTimeout?.seconds===180||
     !turn.projectTimeout&&String(turn.message||'').startsWith('已到 Learn Code 的 3 分钟等待上限：')||
     turn.extendedWait===true&&turn.projectAuthRequired===true)
}
function guardedProjectRetry(thread){
  let index=thread.turns.length-1
  while(index>=0&&(advisoryTurn(thread.turns[index])||oldContinueAfterTimeout(thread.turns[index])))index--
  const turn=thread.turns[index]
  return timedProjectRetry(turn)&&thread.turns.slice(0,index).some(row=>row.workflow?.id===turn.approvedWorkflow)
    ?turn:null
}
function canAddressRetry(thread,turn,kind=mode){
  return turn===(kind==='propose'?lastProjectWorkTurn(thread):thread.turns.at(-1))||
    kind==='propose'&&guardedProjectRetry(thread)===turn
}
function approvalText(text){
  return /^(?:(?:很)?满意(?:[，, ]*(?:请|可以)?(?:直接|开始)?执行)?|(?:同意|确认|可以|请|开始|直接|按这个)(?:[，, ]*(?:直接|开始))?执行|approve|approved|looks good(?:[, ]+run it)?|run it)[。！!. ]*$/i.test(text)
}
function codexAnswerMarkup(a){
  return '<p>'+esc(a.answer)+'</p>'+(a.steps?.length?'<ol>'+a.steps.map(x=>'<li>'+esc(x)+'</li>').join('')+'</ol>':'')+
    (a.example?'<p>'+esc(a.example)+'</p>':'')+(a.check?'<div class="check">'+esc(a.check)+'</div>':'')
}
let mountedCodexThread=null
function revealCodexLatest(thread,turn=null){
  const chat=$('chat'),root=$('chatTurns')
  const reveal=()=>{
    if(thread!==mountedCodexThread||$('assistant').hidden)return
    const item=turn&&codexReplyRoot(turn)
    // For a long reply show its beginning next to the question, not only its final line.
    if(item&&item.offsetHeight>chat.clientHeight*.75){
      const top=item.getBoundingClientRect().top-chat.getBoundingClientRect().top+chat.scrollTop
      chat.scrollTop=Math.max(0,top-12)
    }else chat.scrollTop=chat.scrollHeight
  }
  reveal();requestAnimationFrame(reveal)
}
const codexActivityText={
  source_scan:'开始在本机核对讲解范围',
  source_consent:'等待确认要发送的源码',
  source_confirmed:'已确认本次发送的源码范围',
  preparing:'开始在本机筛选相关源码',
  source_context:'已核对本次所需的源码材料',
  text_context:'已准备需求与对话文字（未附源码）',
  connecting:'正在核对 Codex 登录状态',
  waiting:'已交给 Codex CLI，等待服务开始',
  running:'Codex 已开始本轮请求',
  read_started:'Codex 已开始一次文件读取',
  read_finished:'Codex 已完成一次文件读取',
  read_failed:'Codex 的一次文件读取未完成',
  tool_started:'Codex 已开始一次工具操作',
  tool_finished:'Codex 已结束一次工具操作',
  tool_failed:'Codex 的一次工具操作未完成',
  turn_finished:'Codex 已结束本轮，正在取回回复',
  validating:'已取得回复，正在校验内容',
  reused_result:'已读取上次生成的提示词（未重新请求）',
  stream_fallback:'流式试点未连接，本次使用普通讲解',
  project_list:'Codex 正在列出符合范围的源码文件',
  project_search:'Codex 正在项目内搜索相关源码',
  project_read:'Codex 正在读取请求的完整源码',
  project_sources_delivered:'已交付完整源码，等待 Codex 返回结果',
  auto_saving:'正在本机校验并保存整批普通源码',
  shown:'校验完成，回复已显示',
  diff_prepared:'已生成本机差异预览',
  files_saved:'文件已保存',
  save_unconfirmed:'未核实本次保存结果',
  save_deferred:'未自动保存，差异可审阅',
  save_undone:'已撤销本次自动保存',
  run_timed_out:'已到等待上限',
  run_stopped:'本轮已停止',
  run_cancelled:'已取消发送',
  run_unconfirmed:'上一轮的最终结果尚未确认',
  run_interrupted:'上次请求未完成',
  run_incomplete:'本轮未完成',
  retry:'已在原消息发起重试'
}
const bridgeActivity=new Set(['preparing','source_context','text_context','connecting','waiting','running',
  'read_started','read_finished','read_failed','tool_started','tool_finished','tool_failed',
  'turn_finished','validating','reused_result','stream_fallback','project_list','project_search','project_read','project_sources_delivered'])
const codexActivityCodes=turn=>Array.isArray(turn.activity)?
  turn.activity.filter(code=>typeof code==='string'&&Object.hasOwn(codexActivityText,code)).slice(-36):[]
function appendCodexActivity(turn,code){
  if(!Object.hasOwn(codexActivityText,code))return false
  const steps=codexActivityCodes(turn)
  if(steps.at(-1)===code)return false
  turn.activity=[...steps,code].slice(-36)
  turn.activityAt=Date.now()
  return true
}
function codexTimedOut(turn){
  return !!turn.projectTimeout||/^已到 Learn Code 的 \d+(?:\.\d+)? (?:分钟|秒)等待上限：/.test(turn.message||'')
}
function codexTraceState(turn,stopping=false){
  const codes=codexActivityCodes(turn),live=['working','preparing'].includes(turn.status)
  const latest=codes.at(-1)
  const awaiting=live&&!stopping&&(!latest||
    ['running','waiting','read_started','read_finished','read_failed','tool_started','tool_finished','tool_failed',
      'turn_finished','project_list','project_search','project_read','project_sources_delivered'].includes(turn.phase)&&
    Date.now()-(turn.activityAt||turn.startedAt)>7500)
  const label=stopping?'正在停止…':live?currentCodexStage(turn)+'…':
    turn.status==='error'&&codexTimedOut(turn)?codexActivityText.run_timed_out:codexActivityText[latest]||''
  return {codes,live,label,wait:awaiting?(latest?'暂未收到新的活动回报':'等候实际活动回报'):'',
    current:live&&!stopping&&turn.phase===latest?latest:'',
    elapsed:live?codexElapsed(turn):''}
}
function activityItems(codes){
  return codes.map(code=>'<li data-activity="'+code+'">'+esc(codexActivityText[code])+'</li>').join('')
}
function activityMarkup(turn,stopping=false){
  if(turn.localAdvice)return ''
  const state=codexTraceState(turn,stopping)
  if(!state.codes.length&&!state.live)return ''
  const open=state.codes.length&&turn.activityOpen
  return '<details class="codexActivitySummary codexTrace" '+(open?'open ':'')+(state.codes.length?'':'data-empty ')+'>'+
    '<summary class="codexTraceHeader'+(state.live?' codexPending':'')+'" '+(state.codes.length?'':'tabindex="-1" aria-disabled="true"')+'>'+
    '<span class="codexTraceGlyph" aria-hidden="true">'+icon('terminal')+'</span>'+
    '<span class="codexTraceCaption"><span class="codexTraceLabel'+(state.live?' codexStage':'')+'"'+(state.live?' role="status"':'')+'>'+esc(state.label)+'</span>'+
    '<small class="codexTraceMeta" '+(!state.wait&&!state.elapsed?'hidden':'')+'>'+
    '<span class="codexTraceWait" '+(!state.wait?'hidden':'')+'>'+esc(state.wait)+'</span>'+
    '<span class="codexElapsed" aria-hidden="true" '+(!state.elapsed?'hidden':'')+'>'+esc(state.elapsed)+'</span></small></span>'+
    '<span class="codexTraceCaret" aria-hidden="true">'+icon('chevron')+'</span></summary>'+
    '<ol class="codexActivity'+(state.live?' codexLiveActivity':'')+'" aria-label="本轮已记录的执行步骤" data-steps="'+state.codes.join(',')+'">'+
    activityItems(state.codes)+'</ol></details>'
}
let codexRequestSerial=0
const chatRequests=new Map()
function currentCodexStage(turn){
  if(turn.status==='preparing')return '正在核对要发送的源码'
  if(turn.phase==='running')return 'Codex 已开始，等待下一条活动'
  const stage=turn.phase||codexActivityCodes(turn).at(-1)
  return Object.hasOwn(codexActivityText,stage)?codexActivityText[stage]:'请求已收到，等待启动'
}
function updateCodexTrace(box,turn,stopping=false){
  const trace=box?.querySelector('.codexActivitySummary')
  if(!trace)return
  const {codes,live,label,wait,elapsed,current}=codexTraceState(turn,stopping)
  const list=trace.querySelector('.codexActivity'),summary=trace.querySelector('summary')
  const chat=$('chat'),atBottom=chat.scrollHeight-chat.scrollTop-chat.clientHeight<45
  const set=(selector,value,hide=false)=>{
    const element=trace.querySelector(selector)
    if(element.textContent!==value)element.textContent=value
    if(hide)element.hidden=!value
  }
  set('.codexTraceLabel',label)
  set('.codexTraceWait',wait,true)
  set('.codexElapsed',elapsed,true)
  trace.querySelector('.codexTraceMeta').hidden=!wait&&!elapsed
  const sequence=codes.join(',')
  if(list.dataset.steps!==sequence){
    list.dataset.steps=sequence
    const previous=[...list.children]
    if(previous.length>codes.length||previous.some((li,i)=>li.dataset.activity!==codes[i]))list.replaceChildren()
    list.insertAdjacentHTML('beforeend',activityItems(codes.slice(list.childElementCount)))
    if(atBottom)chat.scrollTop=chat.scrollHeight
  }
  const latest=list.lastElementChild
  if(latest){
    const mark=live&&current===latest.dataset.activity
    for(const old of list.querySelectorAll('[aria-current="step"]'))if(old!==latest||!mark)old.removeAttribute('aria-current')
    if(mark&&!latest.hasAttribute('aria-current'))latest.setAttribute('aria-current','step')
  }
  trace.toggleAttribute('data-empty',!codes.length)
  if(codes.length){
    summary.removeAttribute('tabindex');summary.removeAttribute('aria-disabled')
  }else{
    summary.setAttribute('tabindex','-1');summary.setAttribute('aria-disabled','true')
  }
}
function codexElapsed(turn){
  const secs=Math.max(0,Math.floor((Date.now()-turn.startedAt)/1000))
  if(!Number.isFinite(secs)||secs<1)return ''
  const elapsed=secs<60?'已等 '+secs+' 秒':'已等 '+Math.floor(secs/60)+' 分 '+secs%60+' 秒'
  return elapsed+(turn.extendedWait?' · 最多 6 分钟':'')
}
function syncCodexComposer(thread=codexThread()){
  const job=[...chatRequests.values()].find(item=>item.kind===mode&&item.thread===thread&&item.turn.status==='working'&&!item.turn.localAdvice)
  const stop=$('stopSend'),send=$('send')
  stop.hidden=!job;send.hidden=!!job
  stop.disabled=!!(job?.stopping||job?.committing)
  stop.toggleAttribute('data-codex-stop',!!job)
  stop.onclick=job?()=>stopCodexTurn(job):null
}
function updateCodexStatus(job){
  if((project?.workspace||'')!==job.workspace||mode!==job.kind||mountedCodexThread!==job.thread||job.turn.status!=='working')return
  syncCodexComposer(job.thread)
  updateCodexTrace(codexReplyRoot(job.turn),job.turn,job.stopping)
}
window.codexProgress=(id,phase)=>{
  const job=chatRequests.get(id)
  if(!job||job.stopping||!bridgeActivity.has(phase)||job.turn.status!=='working')return
  job.turn.phase=phase
  if(appendCodexActivity(job.turn,phase)){
    clearTimeout(job.activityTimer)
    job.activityTimer=setTimeout(()=>saveCodexThread(job.kind,job.workspace,job.thread),400)
  }
  updateCodexStatus(job)
}
window.codexPublicPreview=(id,text)=>{
  const job=chatRequests.get(id)
  if(!job||job.kind!=='ask'||!job.turn.approvedWorkflow||job.stopping||job.turn.status!=='working'||typeof text!=='string')return
  const next=(job.turn.publicPreview||'')+text
  if(next.length>1000)return
  job.turn.publicPreview=next
  if(mountedCodexThread===job.thread){
    const box=codexReplyRoot(job.turn)?.querySelector('.codexPublicPreview')
    if(box){
      const chat=$('chat'),follow=chat.scrollHeight-chat.scrollTop-chat.clientHeight<50
      box.hidden=false
      box.querySelector('p').textContent=next
      if(follow)chat.scrollTop=chat.scrollHeight
    }
  }
}
function renderCodexThread(changed=null,scroll=false,readingAnswer=false){
  const thread=codexThread(),chat=$('chat'),root=$('chatTurns')
  const nearEnd=chat.scrollHeight-chat.scrollTop-chat.clientHeight<50
  syncCodexComposer(thread)
  const switched=mountedCodexThread!==thread
  if(switched){root.replaceChildren();mountedCodexThread=thread}
  $('chatIntro').hidden=mode==='propose'
  if(!thread.turns.length){
    root.innerHTML=mode==='propose'?'<div class="codexEmpty"><h3>改代码</h3><p>'+(project?'发送需求后，先确认优化提示词。执行后的建议和差异也会显示在这里，确认后才写入。':'请先打开项目，再让 Codex 检查或修改源码。')+'</p></div>':''
    return
  }
  if(root.firstElementChild?.classList.contains('codexEmpty'))root.replaceChildren()
  const pendingWorkflow=openWorkflow(thread)
  const guardedRetry=mode==='propose'&&!pendingWorkflow?guardedProjectRetry(thread):null
  for(const [i,t] of thread.turns.entries()){
    let node=root.children[i]
    if(!node){
      node=document.createElement('article');node.className='codexTurn';node.dataset.turn=i
      node.innerHTML='<p class="user">'+esc(t.question)+'</p><div class="codexReply" aria-live="polite"></div>'
      root.append(node)
    }else if(changed&&t!==changed&&!switched&&!node.querySelector('[data-codex-continue]'))continue
    const reply=node.lastElementChild
    const files=t.files?.length?'<details class="codexFiles"><summary>参考文件 · '+t.files.length+'</summary><ul>'+t.files.map(n=>'<li><code>'+esc(n)+'</code></li>').join('')+'</ul></details>':''
    const pending=['working','preparing'].includes(t.status)
    const redirected=!!guardedRetry&&oldContinueAfterTimeout(t)&&thread.turns.indexOf(t)>thread.turns.indexOf(guardedRetry)
    const status=redirected?'<p class="codexNoReplay" role="status">这句「继续」没有发给 Codex。请在原来的超时回复下确认重试。</p>':pending?(t.localAdvice?'<p role="status">正在本机核对上一轮…</p>':''):
      t.status==='error'?'<p class="codexError" role="alert">'+esc(t.message)+'</p>':
      t.status==='stopped'?'<p role="status">已停止，未应用任何修改。</p>':
      t.status==='blocked'?'<p class="codexNoReplay" role="status">'+esc(t.message)+'</p>':
      t.status==='cancelled'?'<p role="status">已取消，未发送源码。</p>':''
    const liveJob=t.status==='working'&&[...chatRequests.values()].find(job=>job.turn===t&&job.thread===thread)
    const retryExtended=mode==='propose'&&timedProjectRetry(t)
    const retryExhausted=t.status==='error'&&t.projectTimeout?.seconds===360
    const canRetry=canAddressRetry(thread,t)&&!redirected&&t.retry&&
      ['error','stopped','cancelled'].includes(t.status)&&!retryExhausted
    const authNeeded=canRetry&&mode==='propose'&&(t.projectAuthRequired||
      String(t.message||'').startsWith('没有连接按需查阅，或当前客户端不支持安全查阅。'))
    const paused=busy||activeCodexRun?' disabled':''
    const runActions=(authNeeded&&!projectProbeReady?'<div class="codexRunActions"><button type="button" data-project-reconnect>重新连接 OpenAI</button><small>连接后仍须手动执行原范围。</small></div>':
      canRetry&&retryExtended&&t.retryConfirm?'<section class="codexRetryConfirm" aria-label="超时重试确认">'+
        '<p>重新请求 Codex，沿用原范围，最多等待 6 分钟。仍须审阅差异并确认保存。</p>'+
        '<div><button type="button" class="primary" data-codex-retry-confirm'+paused+'>确认重试</button>'+
        '<button type="button" data-codex-retry-cancel'+paused+'>取消</button></div></section>':
      canRetry?'<div class="codexRunActions"><button type="button" data-codex-retry'+paused+'>'+
      (retryExtended?'重试（最多等 6 分钟）':authNeeded?'确认重试原范围':'重试')+'</button></div>':'')+
      (retryExhausted?'<small>这次已用完延长等待。若要再试，请将原任务拆成更小的核对范围。</small>':'')+
      (canRetry&&mode==='propose'&&t.retry?.type==='execute'?'<small class="codexRetention">确认重试会将授权源码发送给 Codex，并在这台 Mac 保存会话上下文。</small>':'')+
      (canRetry&&t.lastPhase?'<small>上次进度：'+esc(t.lastPhase)+'</small>':'')
    const restorable=t.live?[]:(t.edits||[]).flatMap((row,i)=>!row.applied&&!row.undone&&row.previewRestorable===true&&row.previewReceipt?[i]:[])
    if(restorable.length&&!t.batchPicks)t.batchPicks=new Set(restorable)
    const multi=t.live&&t.edits?.length>1||restorable.length>0
    const items=t.edits?.length?'<section class="codexEditList" aria-label="本轮建议改动"><div class="codexEditHeading"><b>改动文件</b><small>'+t.edits.length+' 个</small></div>'+
      t.edits.map((row,j)=>{
        const title=base(row.name),folder=row.name.slice(0,row.name.length-title.length).replace(/\/$/,'')
        const chip=row.undone?'已撤销':row.applied?'已保存':t.live?'查看差异':restorable.includes(j)?'可恢复':row.previewReceipt?'历史差异':'填回原需求'
        const detail=row.undone?'已撤销 · 查看历史差异':row.applied?(row.receipt?'已保存 · 查看保存差异':'已保存 · 可在学习记录查看'):
          t.live?'查看差异':row.previewReceipt?'查看未保存的历史差异':'应用需重新生成建议'
        const canOpen=row.applied||row.undone?!!row.receipt:!!(t.live||row.previewReceipt||t.originalRequirement||t.question)
        return '<div class="codexPickEdit">'+(multi&&!row.applied&&!row.undone&&(t.live||restorable.includes(j))?'<input type="checkbox" data-codex-pick-edit="'+j+
          '" aria-label="选择 '+esc(row.name)+'" '+(t.batchPicks?.has(j)?'checked':'')+'>':'')+
          '<button class="record" type="button" data-project-edit="'+j+'" title="'+esc(row.name+' · '+detail)+'" aria-label="'+esc(row.name+' · '+detail)+'" '+(!canOpen?'disabled':'')+
          '>'+icon('file')+'<span class="codexFileLabel"><span>'+esc(title)+'</span>'+(folder?'<small>'+esc(folder)+'</small>':'')+
          '</span><small class="codexEditChip">'+chip+'</small></button></div>'
      }).join('')+
      (multi&&t.edits.some(row=>!row.applied)?'<div class="codexReviewFooter"><small>'+(t.live?'确认前不会写入':'恢复不重新请求 Codex')+'</small><button type="button" data-codex-preview-selected '+(!t.batchPicks?.size?'disabled':'')+'>'+(t.live?'预览所选':'恢复所选差异')+
        (t.batchPicks?.size?' '+t.batchPicks.size+' 个文件':'')+'</button></div>':'')+'</section>':''
    const workflow=t.workflow
    const workflowActions=t===pendingWorkflow
    const coverage=t.sourceCoverage
    const exhaustedProbe=coverage?.projectProbe&&!t.edits?.length
    const mayVerifyUnread=exhaustedProbe&&!coverage.coverageRecovery&&
      (coverage.limitReasons?.some(reason=>['calls','discovery','files','bytes'].includes(reason))||
       coverage.toolCalls===20&&coverage.missing?.some(item=>String(item.reason||'').includes('上限')))
    const mayContinue=mode==='propose'&&t.status==='done'&&t===lastProjectWorkTurn(thread)&&!pendingWorkflow&&
      (mayVerifyUnread||!exhaustedProbe&&Array.isArray(t.pendingFiles)&&t.pendingFiles.length>0)
    const workflowMarkup=!workflow?'':'<div class="codexPromptPlan">'+
      (workflow.kind==='proposal'?'<b>优化后的提示词</b><pre>'+esc(workflow.optimized_prompt)+'</pre>':'<b>需要确认的细节</b>')+
      (workflow.message?'<p>'+esc(workflow.message)+'</p>':'')+
      (mode==='propose'&&workflow.kind==='proposal'?sourcePlanMarkup(t):'')+
      (workflowActions&&mode==='propose'&&workflow.source_plan?
        '<p class="codexRetention">执行或只生成差异时，会将授权源码发送给 Codex，并在这台 Mac 保存本次会话上下文。不与 Codex 桌面端同步。</p>'+
        '<p>执行并自动保存：限本轮校验通过的普通源码。配置、敏感、删除或变化的文件会整批留待审阅。不会自动运行测试。</p>':'')+
      (workflowActions?'<div class="row codexReviewFooter"><small>'+(workflow.kind==='proposal'?'需要调整？直接回复即可。':'直接回复来补充。')+'</small><button type="button" data-workflow-new>新需求</button>'+
        (workflow.kind==='proposal'?'<button class="primary" type="button" data-workflow-approve>'+(mode==='propose'?(workflow.source_plan?'执行并自动保存':'核对原计划的项目范围'):'满意，执行')+'</button>':'')+(mode==='propose'&&workflow.kind==='proposal'&&workflow.source_plan?'<button type="button" data-workflow-preview>只生成差异</button>':'')+'</div>':'')+'</div>'
    const speaker=(!pending||t.localAdvice)?'<div class="codexSpeaker">'+(t.localAdvice?'本机建议':'Codex')+'</div>':''
    reply.innerHTML=activityMarkup(t,liveJob?.stopping)+speaker+status+(pending&&mode==='ask'?'<section class="codexPublicPreview" '+(!t.publicPreview?'hidden':'')+'><small>正在生成讲解</small><p>'+esc(t.publicPreview||'')+'</p></section>':'')+runActions+workflowMarkup+(t.reply?codexAnswerMarkup(t.reply):'')+
      (mode==='propose'&&t.status==='done'&&!t.edits?.length?'<small>未修改任何文件。</small>':'')+items+
      sourceCoverageMarkup(t.sourceCoverage,t.blockedItems)+files+
      (mayContinue?'<button class="line" type="button" data-codex-continue>'+(mayVerifyUnread?'核对未读源码':'继续未完成项')+'</button><small>'+(mayVerifyUnread?'先在本机核对未读路径，不会立即请求 Codex。':'只在当前项目的原授权范围内查阅；不会直接写入。')+'</small>':'')+
      (exhaustedProbe?'<p class="codexNoReplay">'+(mayVerifyUnread?'这一轮到达了查阅上限，部分源码还没读完，没有改动建议。':'这一轮没有改动建议。请先补充仍未确定的条件，不需要反复点继续。')+'</p>':'')+
      (t.message&&t.status==='done'?'<p role="status">'+esc(t.message)+'</p>':'')+
      (t.autoBatch&&!t.autoUndone&&!t.autoUndoBlocked?'<button class="line" type="button" data-codex-undo-batch>撤销本次自动保存</button>':'')+'<div class="codexReview"></div>'
    const detail=reply.querySelector('.codexActivitySummary'),retry=reply.querySelector('[data-codex-retry]')
    if(detail){
      detail.ontoggle=()=>{if(detail.isConnected)t.activityOpen=detail.open}
      detail.querySelector('summary').onclick=event=>{
        if(detail.hasAttribute('data-empty'))event.preventDefault()
        else t.activityOpen=!detail.open
      }
      updateCodexTrace(reply,t,liveJob?.stopping)
    }
    if(liveJob)updateCodexStatus(liveJob)
    if(retry)retry.onclick=()=>{
      if(!retryExtended)return retryCodexTurn(t)
      if(busy||activeCodexRun||thread!==codexThread()||guardedProjectRetry(thread)!==t)return
      t.retryConfirm=true
      renderCodexThread(t)
      codexReplyRoot(t)?.querySelector('[data-codex-retry-confirm]')?.focus()
    }
    const confirmRetry=reply.querySelector('[data-codex-retry-confirm]')
    const cancelRetry=reply.querySelector('[data-codex-retry-cancel]')
    if(confirmRetry)confirmRetry.onclick=()=>{
      if(!t.retryConfirm||guardedProjectRetry(thread)!==t||thread!==codexThread()||busy||activeCodexRun)return
      delete t.retryConfirm
      retryCodexTurn(t,true)
    }
    if(cancelRetry)cancelRetry.onclick=()=>{
      if(busy||activeCodexRun)return
      delete t.retryConfirm
      renderCodexThread(t)
      codexReplyRoot(t)?.querySelector('[data-codex-retry]')?.focus()
    }
    const reconnect=reply.querySelector('[data-project-reconnect]')
    if(reconnect)reconnect.onclick=()=>probeMenu(true)
    const newRequest=reply.querySelector('[data-workflow-new]'),approvePlan=reply.querySelector('[data-workflow-approve]'),previewPlan=reply.querySelector('[data-workflow-preview]')
    for(const button of [newRequest,approvePlan,previewPlan])if(button)button.disabled=!!(busy||activeCodexRun||['preparing','confirming'].includes(thread.turns.at(-1)?.status)||(button===approvePlan||button===previewPlan)&&(pickedSources(t)?.length===0||mode==='propose'&&t.workflow?.source_plan&&!projectProbeReady))
    reply.querySelectorAll('[data-source-choice]').forEach(box=>box.onchange=()=>{
      if(busy||t.workflowClosed){box.checked=!box.checked;return}
      const candidates=workflow.source_plan.files,selected=new Set(pickedSources(t))
      const name=candidates[+box.dataset.sourceChoice].name
      if(box.checked)selected.add(name);else selected.delete(name)
      t.selectedSources=candidates.map(entry=>entry.name).filter(name=>selected.has(name))
      const count=reply.querySelector('[data-source-count]')
      count.textContent=t.selectedSources.length+' / '+candidates.length+' 个'+(workflow.source_plan.missing.length?' · '+workflow.source_plan.missing.length+' 项未纳入':'')
      syncCodexButtons()
      saveCodexThread(mode,project?.workspace||'',thread)
    })
    const enableProbe=reply.querySelector('[data-enable-probe]')
    if(enableProbe)enableProbe.onclick=()=>probeMenu()
    const next=reply.querySelector('[data-codex-continue]')
    if(next)next.onclick=()=>{
      if(thread!==codexThread()||lastProjectWorkTurn(thread)!==t||openWorkflow(thread))return
      send('继续未完成项')
    }
    if(newRequest)newRequest.onclick=()=>{
      if(busy||activeCodexRun||openWorkflow(thread)!==t)return
      t.workflowClosed=true
      markCodexTurn({thread,turn:t,kind:mode,workspace:project?.workspace||''})
      $('prompt').focus()
    }
    const executePlan=autoWrite=>{
      const draft=$('prompt').value.trim()
      if(draft&&!approvalText(draft)){
        notice('输入框还有内容。发送它来完善提示词，或清空后直接执行。')
        $('prompt').focus()
        return
      }
      return approveCodexWorkflow(t,draft||'满意，执行',null,false,autoWrite)
    }
    if(approvePlan)approvePlan.onclick=()=>executePlan(true)
    if(previewPlan)previewPlan.onclick=()=>executePlan(false)
    const undoBatch=reply.querySelector('[data-codex-undo-batch]')
    if(undoBatch)undoBatch.onclick=()=>undoAutoBatch(t,thread,project?.workspace)
    reply.querySelectorAll('[data-project-edit]').forEach(b=>b.onclick=()=>{
      const index=+b.dataset.projectEdit,row=t.edits[index]
      if(row.applied||row.undone)return openCodexArchive(t,index)
      if(t.live)return openCodexReview(t,index)
      if(row.previewRestorable===true&&row.previewReceipt)return openCodexBatch(t,[index])
      if(row.previewReceipt)return openCodexArchive(t,index)
      return restoreRequirementDraft(t)
    })
    reply.querySelectorAll('[data-codex-pick-edit]').forEach(box=>box.onchange=()=>{
      if(busy){box.checked=!box.checked;return}
      t.batchPicks ||= new Set()
      const index=+box.dataset.codexPickEdit
      if(box.checked)t.batchPicks.add(index);else t.batchPicks.delete(index)
      if(t.batch){t.batch=null;codexReviewRoot(t)?.replaceChildren()}
      const button=reply.querySelector('[data-codex-preview-selected]')
      if(button){button.disabled=!t.batchPicks.size;button.textContent=(t.live?'预览所选':'恢复所选差异')+(t.batchPicks.size?' '+t.batchPicks.size+' 个文件':'')}
    })
    const openBatch=reply.querySelector('[data-codex-preview-selected]')
    if(openBatch)openBatch.onclick=()=>openCodexBatch(t)
    if(t.review)renderCodexReview(t)
    if(t.batch)renderCodexBatch(t)
    if(t.archive)renderCodexArchive(t)
    if(t.status==='confirming'&&t.consent)renderCodexConsent(t)
  }
  if(scroll||switched||nearEnd&&(readingAnswer||!changed))revealCodexLatest(thread,readingAnswer?changed:null)
}
function codexReplyRoot(turn){
  const i=codexThread().turns.indexOf(turn)
  return $('chatTurns').querySelector('[data-turn="'+i+'"] .codexReply')
}
function codexReviewRoot(turn){return codexReplyRoot(turn)?.querySelector('.codexReview')}
function markCodexTurn(job,scroll=false,readingAnswer=false){
  const {kind,workspace,thread,turn}=job
  if((project?.workspace||'')===workspace&&mode===kind&&codexThread()===thread){
    syncCodexButtons()
    renderCodexThread(turn,scroll,readingAnswer)
  }
  saveCodexThread(kind,workspace,thread)
}
function startCodexTurn(kind,question,status,localAdvice=false){
  const workspace=project?.workspace||'',thread=codexThread(kind,workspace),scope=hintScope
  const turn={question,status,startedAt:Date.now(),...(localAdvice?{localAdvice:true}:{})},job={kind,workspace,thread,scope,turn}
  turn.attempt=chatHex()
  const draftKey=codexDraftKey(kind,workspace,thread)
  clearTimeout(draftTimers.get(draftKey));draftTimers.delete(draftKey)
  thread.draft=''
  $('prompt').value=''
  thread.turns.push(turn)
  if(status==='working')activeCodexRun=true
  syncCodexButtons();refreshHint()
  if(status==='confirming')renderCodexThread(turn,true)
  else markCodexTurn(job,true)
  return job
}
async function prepareCodexFiles(job,selection,focus){
  const {workspace,turn}=job,question=turn.question
  const exclude=[...openFiles.entries()].filter(([,t])=>t.draft!==t.saved.text).map(([name])=>name)
  const record=recordFocus,args={workspace,question,exclude,focus,...selection,conversation:job.thread.id,...workflowApproval(turn)}
  appendCodexActivity(turn,'source_scan')
  markCodexTurn(job)
  try{
    const data=await api('candidates',args)
    if(data.workspace!==workspace)throw Error('项目已切换，未发送。')
    const rows=data.files
    if(record&&!rows.some(r=>r.name===record))throw Error('记录对应文件无法整份发送。请选中相关代码。')
    if(!rows.length)throw Error('未找到可发送的候选源码。')
    const requested=turn.approvedPrompt||question
    const explicit=rows.find(r=>requested.toLowerCase().includes(base(r.name).toLowerCase()))
    const first=rows.findIndex(r=>r.name===(record||explicit?.name||focus))
    turn.status='confirming'
    appendCodexActivity(turn,'source_consent')
    turn.consent={kind:'files',args,rows,picks:new Set([Math.max(first,0)]),missed:focus&&first<0}
  }catch(e){turn.status='error';turn.message=e.message}
  markCodexTurn(job,true)
}
function renderCodexConsent(turn){
  const root=codexReviewRoot(turn),consent=turn.consent,workspace=project?.workspace||''
  if(!root)return
  const job={kind:'ask',workspace,thread:codexThread(),scope:hintScope,turn}
  const caption=consent.kind==='files'?'确认讲解范围':'确认讲解选区'
  const content=consent.kind==='files'?
    '<p>将发送已确认的提示词、近期讲解对话及勾选文件的完整源码。请核对是否含机密；未保存的文件不在清单中。</p>'+
    (consent.missed?'<p>当前文件未入选，可能过大、含敏感内容或有草稿。</p>':'')+
    '<div class="pickList">'+consent.rows.map((r,i)=>'<div class="candidate"><label><input type="checkbox" data-pick="'+i+'" '+(consent.picks.has(i)?'checked':'')+
      '><span>'+esc(r.name)+'</span><small>'+r.text.length+' 字符</small></label><details><summary>查看原文</summary><pre class="sourcePeek">'+esc(r.text)+'</pre></details></div>').join('')+'</div>':
    '<p>将发送 <code>'+esc(consent.pick.name)+'</code> 的选区、已确认的提示词及近期讲解对话。'+(consent.pick.draft?'这段代码含未保存的编辑。':'')+'</p>'+
    '<details><summary>检查选中源码 · '+consent.pick.snippet.length+' 字符</summary><pre class="sourcePeek">'+esc(consent.pick.snippet)+'</pre></details>'
  root.innerHTML='<div class="codexInlineConfirm"><b>'+caption+'</b>'+content+
    '<div class="row codexReviewFooter"><button type="button" data-codex-withdraw>取消</button><button class="primary" type="button" data-codex-confirm>确认发送</button></div></div>'
  const button=root.querySelector('[data-codex-confirm]')
  const update=()=>{button.disabled=activeCodexRun||(consent.kind==='files'&&!consent.picks.size)}
  update()
  root.querySelectorAll('[data-pick]').forEach(input=>input.onchange=()=>{
    const index=+input.dataset.pick
    if(input.checked)consent.picks.add(index)
    else consent.picks.delete(index)
    update()
  })
  root.querySelector('[data-codex-withdraw]').onclick=()=>{
    turn.status='cancelled';delete turn.consent;appendCodexActivity(turn,'run_cancelled');markCodexTurn(job)
  }
  button.onclick=async()=>{
    if(busy||activeCodexRun||turn.status!=='confirming'||(project?.workspace||'')!==workspace)return
    turn.status='working';turn.startedAt=Date.now();delete turn.consent;activeCodexRun=true
    appendCodexActivity(turn,'source_confirmed')
    markCodexTurn(job,true)
    if(consent.kind==='files'){
      const selected=Object.fromEntries([...consent.picks].map(i=>[consent.rows[i].name,consent.rows[i].sha]))
      return runCodexTurn(job,'project_ask',{...consent.args,selected,source_consent:true},Object.keys(selected))
    }
    const pick=consent.pick
    try{
      const current=await api('read',{name:pick.name})
      const tab=openFiles.get(pick.name)
      if(project?.workspace!==pick.workspace||!tab||current.sha!==pick.sha||tab.draft!==pick.text)throw Error('项目、文件或选区已变化，请重新选择。')
    }catch(e){
      activeCodexRun=false;turn.status='error';turn.message=e.message
      syncCodexButtons();refreshHint();markCodexTurn(job)
      return
    }
    return runCodexTurn(job,'ask',{snippet:pick.snippet,id:0,...consent.selection,...workflowApproval(turn),source_consent:true},[pick.name])
  }
}
function workflowApproval(turn){
  return turn.approvedWorkflow?{approved_workflow:turn.approvedWorkflow,approve_workflow:true,
    workflow_attempt:turn.attempt,retry_workflow:turn.retrying===true}:{}
}
async function stopCodexTurn(job){
  if(!job||job.turn.status!=='working'||job.stopping||job.committing)return
  job.stopping=true
  job.turn.lastPhase=currentCodexStage(job.turn)
  updateCodexStatus(job)
  const button=document.querySelector('[data-codex-stop]')
  if(button)button.disabled=true
  if(!job.sent)return
  try{
    const result=await api('stop_chat',{chatRequest:job.id})
    if(!result?.stopped&&chatRequests.get(job.id)===job){
      job.stopping=false;updateCodexStatus(job);if(button)button.disabled=false
    }
  }catch(e){
    job.stopping=false;updateCodexStatus(job);if(button)button.disabled=false
    notice('无法停止 Codex：'+e.message)
  }
}
function retryCodexTurn(turn,extendedWait=false){
  const thread=codexThread(),kind=mode,workspace=project?.workspace||''
  if(busy||activeCodexRun||!logged||!canAddressRetry(thread,turn,kind)||!turn.retry||
    !['error','stopped','cancelled'].includes(turn.status)||page==='preview')return
  if(turn.retry.type==='continue'){
    turn.attempt=chatHex()
    turn.status='working';turn.startedAt=Date.now();delete turn.phase;delete turn.message;delete turn.projectAuthRequired
    appendCodexActivity(turn,'retry')
    activeCodexRun=true
    return continueCodexJob({kind,workspace,thread,scope:hintScope,turn},turn.retry.selection)
  }
  if(turn.retry.type==='execute'){
    const proposal=thread.turns.find(t=>t.workflow?.id===turn.approvedWorkflow)
    if(!proposal){notice('找不到原来的已确认提示词。');return}
    return approveCodexWorkflow(proposal,turn.question,turn,extendedWait)
  }
  turn.status='working';turn.startedAt=Date.now();delete turn.phase;delete turn.message
  appendCodexActivity(turn,'retry')
  activeCodexRun=true
  return runCodexTurn({kind,workspace,thread,scope:hintScope,turn},'chat_optimize',
    {mode:kind,...turn.retry.selection,...(turn.retry.refine?{refine_workflow:turn.retry.refine}:{})})
}
async function runCodexTurn(job,action,args,files=[]){
  const {kind,workspace,thread,scope,turn}=job,question=turn.question
  const localAdvice=action==='project_advice'
  if(kind==='propose'&&args.persistent_consent===persistentCodexConsent)turn.persistentRun=true
  const history=localAdvice?[]:thread.turns.slice(0,thread.turns.indexOf(turn)).filter(v=>v.status==='done'&&v.reply?.answer).slice(-4).map(v=>({question:(action==='chat_optimize'?v.originalRequirement:v.approvedPrompt)||v.question,answer:action==='chat_optimize'?'':v.reply.answer}))
  const chatRequest=String(++codexRequestSerial)
  job.id=chatRequest;chatRequests.set(chatRequest,job)
  markCodexTurn(job,true)
  const clock=localAdvice?null:setInterval(()=>updateCodexStatus(job),1000)
  try{
    await bridge
    if(job.stopping){turn.status='stopped';return}
    if((project?.workspace||'')!==workspace)throw Error('项目已切换，未发送。')
    if(turn.approvedWorkflow){
      const existing=turn.retrying?thread.turns.find(t=>t.workflow?.id===turn.approvedWorkflow):openWorkflow(thread,kind)
      if(existing?.workflow.id!==turn.approvedWorkflow)throw Error('这份提示词已失效，请打开当前对话重新确认。')
      existing.workflowClosed=true
      saveCodexThread(kind,workspace,thread)
      if(mode===kind&&(project?.workspace||'')===workspace&&codexThread()===thread)renderCodexThread(existing)
    }
    job.sent=true
    const result=await sendBridge(action,{...args,question,...(localAdvice?{}:{history,chatRequest,chat_stream:true}),
      workflow_attempt:turn.attempt,conversation:thread.id,...(workspace?{workspace}:{})})
    if(localAdvice){
      if(typeof result?.answer!=='string')throw Error('本机未能核对上一轮结果。')
      turn.status='advisory';turn.reply={answer:result.answer.slice(0,1600)}
      return
    }
    if(kind==='propose'&&typeof result?.project_pending==='string'){
      turn.status='blocked';turn.message=result.project_pending.slice(0,600)
      appendCodexActivity(turn,'run_unconfirmed')
      delete turn.retry
      return
    }
    if(result?.cancelled===true||job.stopping){turn.lastPhase ||= currentCodexStage(turn);turn.status='stopped';return}
    if(kind==='propose'&&result?.project_connection_required===true){
      projectProbeReady=false
      turn.projectAuthRequired=true
      turn.status='error'
      turn.message='项目查阅未连接，或账号与当前 Codex 不一致。没有发送源码。'
      turn.lastPhase='核对项目查阅账号'
      return
    }
    if(kind==='propose'&&result?.project_timeout){
      const limit=result.project_timeout
      turn.projectTimeout={seconds:limit.seconds,files:limit.files,calls:limit.calls,stage:limit.stage}
      turn.status='error'
      turn.message=String(limit.message||'已到本机等待上限，没有写入任何文件。').slice(0,600)
      turn.lastPhase=currentCodexStage({...turn,status:'working'})
      return
    }
    if(result?.continuation_stop){
      const stopped=result.continuation_stop
      turn.status='blocked'
      turn.message=String(stopped.message||'没有新的可续办事项，未重新请求。').slice(0,2000)
      turn.blockedItems=stopped.blocked_items||[]
      turn.sourceCoverage=stopped.source_coverage||null
      delete turn.retry
      return
    }
    if(action==='chat_optimize'||result?.workflow){
      const draft=result?.workflow
      if(!draft?.id||!['proposal','clarify'].includes(draft.kind))throw Error('Codex 没有返回可用的提示词。')
      const previous=openWorkflow(thread,kind)
      if(previous)previous.workflowClosed=true
      turn.workflow=draft;turn.status=draft.kind
      if(turn.phase!=='reused_result')appendCodexActivity(turn,'shown')
      if(previous&&mode===kind&&(project?.workspace||'')===workspace&&codexThread()===thread)renderCodexThread(previous)
      return
    }
    if(!result||typeof result.answer!=='string'||kind==='propose'&&!Array.isArray(result.edits))throw Error('Codex 没有返回可用的结果。')
    turn.status='done'
    turn.reply={answer:result.answer.slice(0,6000),
      steps:(result.steps||[]).slice(0,8).map(x=>x.slice(0,300)),example:result.example?.slice(0,2000),check:result.check?.slice(0,300),follow_up:result.follow_up?.slice(0,120)}
    turn.files=result.files||files
    if(kind==='propose'){
      turn.live=result.edits
      turn.edits=result.edits.map(v=>({name:v.source.name,applied:false}))
      turn.snapshots=result.snapshots||{}
      turn.pendingFiles=result.pendingFiles||[]
      turn.sourceCoverage=result.sourceCoverage||null
      turn.blockedItems=result.blockedItems||[]
      if(result.continuation){
        const meta=result.continuation
        turn.approvedWorkflow=meta.workflow;turn.approvedPrompt=meta.prompt;turn.originalRequirement=meta.original
        turn.previouslyApplied=meta.applied
        turn.batchPicks=new Set(turn.edits.map((_,i)=>i))
      }
      if(result.autoDeferred){turn.message=result.autoDeferred;appendCodexActivity(turn,'save_deferred')}
      if(result.autoTicket){
        if(!args.auto_write_policy||!turn.edits.every(row=>validCodexEdit(workspace,thread,row.name))||busy){
          turn.message='项目、对话或未保存编辑已变化，未自动写入。差异仍可手动查看。'
          appendCodexActivity(turn,'save_deferred')
        }else{
          job.committing=true
          turn.status='working';turn.phase='auto_saving';appendCodexActivity(turn,'auto_saving')
          markCodexTurn(job);syncCodexComposer(thread)
          await task(async()=>{
            try{
              const data=await api('apply_auto_ticket',{workspace,conversation:thread.id,receipt_attempt:turn.attempt,batch:result.autoTicket})
              if(data.saved.length===turn.edits.length){
                turn.autoBatch=result.autoTicket;turn.live=null
                for(const item of data.saved){
                  const row=turn.edits.find(edit=>edit.name===item.file.name)
                  row.applied=true;row.receipt=item.receipt
                  openFiles.set(item.file.name,{saved:item.file,draft:item.file.text})
                }
                appendCodexActivity(turn,'files_saved')
                turn.message='已自动保存 '+data.saved.length+' 个文件。差异留在本对话；未运行测试。'
                for(const item of data.saved)await mapAcceptFile?.(item.file).catch(()=>{})
              }else{turn.message=data.message||'未自动保存任何文件。请先查看差异。';appendCodexActivity(turn,'save_deferred')}
            }catch(e){
              turn.message='未核到自动保存结果，请先核对文件，不要重复执行：'+e.message
              appendCodexActivity(turn,'save_unconfirmed')
            }finally{
              turn.status='done';delete turn.phase
              await api('dirty',{value:hasDrafts()||!!pending}).catch(()=>{})
            }
          },'正在本机核对并保存…')
        }
      }
    }
  }catch(error){
    turn.lastPhase=currentCodexStage(turn);turn.status='error';turn.message=(error.message||String(error)).slice(0,4000)
  }finally{
    clearInterval(clock);clearTimeout(job.activityTimer);chatRequests.delete(chatRequest);delete turn.publicPreview
    if(!localAdvice){
      if(turn.status==='done'&&!['files_saved','save_deferred','save_unconfirmed'].includes(codexActivityCodes(turn).at(-1)))
        appendCodexActivity(turn,'shown')
      if(turn.status==='stopped')appendCodexActivity(turn,'run_stopped')
      else if(turn.status==='error')appendCodexActivity(turn,codexTimedOut(turn)?'run_timed_out':'run_incomplete')
    }
    activeCodexRun=false;syncCodexButtons();refreshHint()
    if(codexThread().turns.at(-1)?.status==='confirming')renderCodexThread(codexThread().turns.at(-1))
    markCodexTurn(job,false,true)
    if(localAdvice&&(project?.workspace||'')===workspace&&mode===kind&&codexThread()===thread)renderCodexThread()
    if(kind==='ask'&&(project?.workspace||'')===workspace&&mode===kind&&codexThread()===thread&&scope===hintScope&&turn.reply){
      const next=turn.reply.follow_up
      followUp=next&&next!==question&&next!==turn.reply.check?next:''
      dismissed=!followUp&&promptContext()[1]===question
      refreshHint()
    }
  }
}
async function undoAutoBatch(turn,thread,workspace){
  if(busy||activeCodexRun||!turn.autoBatch||turn.autoUndone||!workspace||!turn.edits.length)return
  if(!turn.edits.every(row=>validCodexEdit(workspace,thread,row.name))){
    notice('项目或未保存的编辑已变化；没有撤销。');return
  }
  await task(async()=>{
    try{
      const data=await api('undo_auto_batch',{workspace,conversation:thread.id,receipt_attempt:turn.attempt,batch:turn.autoBatch,approved:true})
      if(data.undone.length!==turn.edits.length){turn.autoUndoBlocked=true;turn.message=data.message;return}
      turn.autoUndone=true
      appendCodexActivity(turn,'save_undone')
      for(const item of data.undone){
        const row=turn.edits.find(edit=>edit.name===item.file.name)
        row.applied=false;row.undone=true
        openFiles.set(item.file.name,{saved:item.file,draft:item.file.text})
      }
      turn.message='已撤销本次对 '+data.undone.length+' 个文件的自动保存；未运行测试。'
      for(const item of data.undone)await mapAcceptFile?.(item.file).catch(()=>{})
    }catch(e){turn.message='无法确认撤销结果：'+e.message}
    finally{markCodexTurn({kind:'propose',workspace,thread,turn})}
  },'正在核对撤销…')
}
function codexTestStatus(row){
  return row.test?.status==='pass'?'关联预览测试通过':row.test?.status==='fail'?'关联预览测试未通过':
    row.test?.status==='unknown'?'关联预览测试未完成':'未运行测试'
}
function editRequest(turn,index,workspace){
  const entry=turn.live[index]
  return {name:entry.source.name,sha:entry.source.sha,text:entry.revised,source:'Codex 项目建议',summary:turn.reply.answer,
    lessons:entry.notes,request:turn.originalRequirement||turn.question,title:turn.originalRequirement||turn.question,workspace,
    conversation:codexThread().id,receipt_attempt:turn.attempt,test_status:turn.edits[index].test?.status}
}
function validCodexEdit(workspace,thread,name){
  return workspace===project?.workspace&&mode==='propose'&&thread===codexThread()&&
    (!openFiles.has(name)||openFiles.get(name).draft===openFiles.get(name).saved.text)
}
function attachPreviewReceipt(row,result){
  if(result.receipt){row.previewReceipt=result.receipt;row.previewRestorable=result.restorable===true}
}
function restoreRequirementDraft(turn){
  if(busy||activeCodexRun)return
  const text=[turn.approvedPrompt,turn.originalRequirement,turn.question].find(v=>v&&v.length<=1000&&!continueText(v)&&!approvalText(v))
  if(!text){notice('原需求无法安全填回。请按这份差异写明要重新确认的要求。');return}
  const input=$('prompt')
  if(input.value.trim()){notice('先处理输入框中已有的草稿。');input.focus();return}
  input.value=text;input.dispatchEvent(new Event('input'));input.focus()
  notice('已填回原需求，尚未发送。')
}
async function openCodexBatch(turn,selected=null){
  if(busy||!project)return
  const workspace=project.workspace,thread=codexThread(),restored=!turn.live
  const indices=[...(selected||turn.batchPicks||[])].sort((a,b)=>a-b)
  const rows=indices.filter(i=>!turn.edits[i].applied).flatMap(index=>{
    const item=turn.edits[index]
    if(restored&&!(item.previewRestorable&&item.previewReceipt))return []
    return [{index,q:restored?{name:item.name,receipt:item.previewReceipt}:editRequest(turn,index,workspace),items:null}]
  })
  if(!rows.length)return
  for(const row of thread.turns){row.review=null;row.batch=null;row.archive=null}
  const scope={workspace,conversation:thread.id,receipt_attempt:turn.attempt,receipts:rows.map(row=>row.q.receipt)}
  const batch={thread,workspace,rows,restored,scope,loading:true,error:'',confirm:false}
  turn.batch=batch
  renderCodexThread()
  await task(async()=>{
    try{
      const checked=rows.filter(row=>validCodexEdit(workspace,thread,row.q.name))
      if(!restored&&checked.length!==rows.length)throw Error('项目或未保存的草稿发生变化，未写入。')
      if(restored){
        const localErrors=rows.filter(row=>!checked.includes(row)).map(row=>({name:row.q.name,message:'有未保存的编辑，先处理该文件。'}))
        const result=checked.length?await api('preview_restored',{...scope,receipts:checked.map(row=>row.q.receipt)}):{previews:[],unavailable:[]}
        for(const row of checked){
          const data=result.previews.find(entry=>entry.id===row.q.receipt)
          if(data)row.items=sections(data)
        }
        batch.unavailable=[...localErrors,...result.unavailable]
        if(batch.unavailable.length)batch.error='有文件无法恢复。未保存任何文件。'
      }else for(const row of rows){
        const result=await api('preview',row.q)
        row.items=sections(result)
        attachPreviewReceipt(turn.edits[row.index],result)
      }
    }catch(e){batch.error=e.message||String(e)}
    finally{
      batch.loading=false
      if(!batch.error&&rows.every(row=>row.items?.length)){appendCodexActivity(turn,'diff_prepared');markCodexTurn({kind:'propose',workspace,thread,turn})}
      else saveCodexThread('propose',workspace,thread)
      renderCodexBatch(turn,true)
    }
  },'')
}
function renderCodexBatch(turn,reveal=false){
  const root=codexReviewRoot(turn),batch=turn.batch
  if(!root||!batch)return
  const {rows,thread,workspace}=batch
  const ready=rows.every(row=>row.items?.length)
  const failed=rows.some(({index})=>['fail','unknown'].includes(turn.edits[index].test?.status))
  root.innerHTML='<section class="codexInlineDiff" aria-label="所选文件修改预览"><h3>所选文件修改预览</h3>'+
    '<p>仅保存下面 '+rows.length+' 个文件。未勾选的文件不会写入。</p>'+
    (batch.error?'<p class="codexError" role="alert">'+esc(batch.error)+'</p>':'')+
    (batch.unavailable?.length?'<ul>'+batch.unavailable.map(item=>'<li>'+esc([item.name,item.message].filter(Boolean).join('：'))+'</li>').join('')+'</ul>':'')+
    rows.map(row=>'<h4>'+esc(row.q.name)+'</h4><small>'+esc(codexTestStatus(turn.edits[row.index]))+'</small>'+
      (row.items?.map(item=>'<div class="preview">'+compare(item,true)+'</div>').join('')||'')).join('')+
    (rows.length>1?'<p><small>没有运行这些改动的组合测试。</small></p>':'')+
    '<div class="row codexInlineActions codexReviewFooter"><button type="button" data-codex-batch-close '+(batch.loading?'disabled':'')+'>取消</button>'+
    (batch.restored&&batch.error&&rows.some(row=>row.items?.length)&&batch.unavailable?.length?
      '<button type="button" data-codex-restore-available>跳过失效文件，重新核对其余</button>':'')+
    (batch.restored&&batch.error?'<button type="button" data-codex-restore-request>填回原需求</button>':'')+
    '<button class="primary" type="button" data-codex-save-selected '+(!ready||batch.loading||batch.error?'disabled':'')+'>'+
    (batch.confirm?'仍然保存所选':failed?'验证未通过或未完成 · 仍要保存':'确认保存所选')+'</button></div>'+
    (batch.confirm?'<p role="alert">至少一个文件的关联测试未通过或未完成，请再次确认。</p>':'')+'</section>'
  root.querySelector('[data-codex-batch-close]').onclick=()=>{if(!busy){turn.batch=null;root.replaceChildren()}}
  const usable=root.querySelector('[data-codex-restore-available]')
  if(usable)usable.onclick=()=>{
    const excluded=new Set(batch.unavailable.map(item=>item.name))
    const indices=rows.filter(row=>row.items?.length&&!excluded.has(row.q.name)).map(row=>row.index)
    if(indices.length&&!busy){turn.batchPicks=new Set(indices);openCodexBatch(turn,indices)}
  }
  const copy=root.querySelector('[data-codex-restore-request]')
  if(copy)copy.onclick=()=>restoreRequirementDraft(turn)
  root.querySelector('[data-codex-save-selected]').onclick=()=>{
    if(busy||!ready||batch.error)return
    if(failed&&!batch.confirm){batch.confirm=true;renderCodexBatch(turn);return}
    task(async()=>{
      try{
        for(const row of rows)if(!validCodexEdit(workspace,thread,row.q.name))throw Error('项目或未保存草稿已变化：'+row.q.name)
        batch.loading=true;renderCodexBatch(turn)
        const result=batch.restored?await api('apply_restored',{...batch.scope,approved:true}):
          await api('apply_selected',{workspace,approved:true,rows:rows.map(row=>row.q)})
        if(batch.restored&&!result.saved.length&&result.error){
          batch.error=result.error;batch.unavailable=result.unavailable||[]
          batch.loading=false;renderCodexBatch(turn,true);return
        }
        const saved=[]
        for(const entry of result.saved){
          const row=rows.find(r=>r.q.name===entry.file.name)
          if(!row)continue
          turn.edits[row.index].applied=true
          turn.edits[row.index].receipt=entry.receipt
          turn.batchPicks?.delete(row.index)
          openFiles.set(entry.file.name,{saved:entry.file,draft:entry.file.text})
          saved.push(entry.file)
        }
        const summary=saved.length?'已保存：'+saved.map(f=>f.name).join('、')+'。':'未保存任何文件。'
        turn.message=summary+(result.error?' 在 '+result.failed+' 停止：'+result.error+'。其余未写入。':' 未选文件未写入。')+
          (rows.length>1?' 未运行组合测试。':'')
        turn.batch=null
        if(saved.length)appendCodexActivity(turn,'files_saved')
        markCodexTurn({thread,kind:'propose',workspace,turn})
        for(const file of saved)await mapAcceptFile?.(file)
        if(saved.length)await refresh().catch(()=>{})
      }catch(e){batch.error=e.message||String(e);batch.loading=false;renderCodexBatch(turn)}
    },'')
  }
  if(reveal)root.scrollIntoView({block:'nearest'})
}
async function openCodexReview(turn,index){
  if(busy||!turn.live||turn.edits[index].applied)return
  const thread=codexThread(),workspace=project?.workspace
  for(const row of thread.turns){row.review=null;row.batch=null;row.archive=null}
  const q=editRequest(turn,index,workspace),name=q.name
  const valid=()=>validCodexEdit(workspace,thread,name)
  const review={q,index,valid,items:null,error:'',test:null,confirm:false,failed:['fail','unknown'].includes(turn.edits[index].test?.status),busy:false}
  turn.review=review;turn.message=''
  renderCodexThread()
  await task(async()=>{
    try{
      if(!valid())throw Error('这个文件有未保存的草稿，请先处理草稿。')
      const result=await api('preview',q)
      review.items=sections(result)
      if(result.receipt)attachPreviewReceipt(turn.edits[index],result)
      if(review.items.length)appendCodexActivity(turn,'diff_prepared')
      markCodexTurn({kind:'propose',workspace,thread,turn})
      const data=await api('sources',{focus:name})
      const {names,callers,tests,needed}=impactSet(data.files,q,review.items)
      const sources=Object.fromEntries(data.files.filter(f=>needed.has(f.path)&&f.path.endsWith('.'+name.split('.').pop())).map(f=>[f.path,f.sha]))
      review.impact={names:[...names],callers:[...callers],tests:[...tests]}
      if(/\.(kt|py)$/.test(name)&&tests.size&&sources[name]&&Object.keys(sources).length<=30&&
          !Object.keys(sources).some(n=>n!==name&&openFiles.has(n)&&openFiles.get(n).draft!==openFiles.get(n).saved.text))review.test=sources
    }catch(e){review.error=e.message||String(e)}
    renderCodexReview(turn,true)
  },'')
}
function renderCodexReview(turn,reveal=false){
  const root=codexReviewRoot(turn),review=turn.review
  if(!root||!review)return
  const {q,items,impact}=review
  root.innerHTML='<section class="codexInlineDiff" aria-label="修改预览"><div class="row codexDiffHeading"><h3>修改预览</h3>'+
    (page==='map'?'<button type="button" data-codex-reveal-source>定位源码</button>':'')+'</div><p><code>'+esc(q.name)+'</code> · 尚未写入</p>'+
    (review.error?'<p class="codexError" role="alert">'+esc(review.error)+'</p>':'')+
    (items?.map(item=>'<div class="preview">'+compare(item,true)+'</div>').join('')||(!items&&!review.error?'<small role="status">正在生成差异…</small>':''))+
    (impact?'<details class="codexFiles"><summary>修改影响 · 本地静态分析</summary><p>涉及函数：'+esc(impact.names.slice(0,10).join('、')||'未识别')+'</p><p>可能影响：'+esc(impact.callers.slice(0,10).join('、')||'未定位')+'</p><p>关联测试：'+esc(impact.tests.slice(0,10).join('、')||'未找到')+'</p></details>':'')+
    (review.test&&!review.approveTest?'<button type="button" data-codex-test>运行关联测试</button>':'')+
    (review.approveTest?'<div class="codexInlineConfirm"><p>只对可信代码运行。测试在临时副本中以当前用户权限执行，可能访问网络或其他文件。不会自动安装依赖。</p><button type="button" data-confirm-test>确认运行</button><button type="button" data-cancel-test>取消</button></div>':'')+
    '<p role="status"><small>'+esc(review.testResult?.summary||codexTestStatus(turn.edits[review.index]))+'</small></p>'+
    (review.testResult?.output?'<pre class="sourcePeek">'+esc(review.testResult.output)+'</pre>':'')+
    '<div class="row codexInlineActions codexReviewFooter"><button type="button" data-codex-close>收起差异</button>'+
    (items?.length?'<button type="button" class="primary" data-codex-apply '+(review.busy?'disabled':'')+'>'+
      (review.confirm?'仍然保存':review.failed?'检查未通过 · 仍要保存':'确认保存')+'</button>':'')+'</div>'+
    (review.confirm?'<p role="alert">相关测试未通过。继续后会写入当前文件。</p>':'')+'</section>'
  const click=(sel,fn)=>{const b=root.querySelector(sel);if(b)b.onclick=fn}
  click('[data-codex-close]',()=>{if(!busy){turn.review=null;root.replaceChildren()}})
  click('[data-codex-reveal-source]',()=>{if(!busy&&review.valid())navigate(()=>mapOpenSource(q.name))})
  click('[data-codex-test]',()=>{if(!busy){review.approveTest=true;renderCodexReview(turn)}})
  click('[data-cancel-test]',()=>{review.approveTest=false;renderCodexReview(turn)})
  click('[data-confirm-test]',()=>task(async()=>{
    review.approveTest=false;review.busy=true;review.testResult={summary:'正在临时副本中检查…'};renderCodexReview(turn)
    try{
      if(!review.valid())throw Error('项目或草稿已变化。')
      const result=await api('check_preview',{name:q.name,sha:q.sha,text:q.text,sources:review.test,approved:true,workspace:q.workspace})
      review.testResult={summary:(result.ok?'通过 · ':'未通过 · ')+result.summary,output:result.output}
      review.failed=!result.ok
      turn.edits[review.index].test={status:result.ok?'pass':'fail'}
    }catch(e){
      review.testResult={summary:'没有完成验证：'+e.message};review.failed=true
      turn.edits[review.index].test={status:'unknown'}
    }finally{
      review.busy=false;renderCodexReview(turn)
      saveCodexThread('propose',q.workspace,codexThread())
    }
  },''))
  click('[data-codex-apply]',()=>{
    if(busy)return
    if(review.failed&&!review.confirm){review.confirm=true;renderCodexReview(turn);return}
    const thread=codexThread(),workspace=q.workspace
    task(async()=>{
      try{
        if(!review.valid())throw Error('项目或草稿已变化，请重新生成建议。')
        review.busy=true;renderCodexReview(turn)
        const saved=await api('apply',{...q,test_status:turn.edits[review.index].test?.status})
        turn.edits[review.index].applied=true;turn.edits[review.index].receipt=saved.receipt
        turn.batchPicks?.delete(review.index);turn.review=null;turn.message='已保存 '+q.name+'，差异留在本对话。 '+codexTestStatus(turn.edits[review.index])+'。'
        openFiles.set(saved.file.name,{saved:saved.file,draft:saved.file.text})
        appendCodexActivity(turn,'files_saved')
        markCodexTurn({thread,kind:'propose',workspace,turn})
        await mapAcceptFile?.(saved.file)
        await refresh().catch(()=>{})
      }catch(e){review.error=e.message;review.busy=false;renderCodexReview(turn)}
    },'')
  })
  if(reveal)root.scrollIntoView({block:'nearest'})
}
async function openCodexArchive(turn,index){
  const row=turn.edits[index]
  const id=row.applied||row.undone?row.receipt:row.previewReceipt
  if(busy||!id||!project)return
  const thread=codexThread(),workspace=project.workspace
  for(const entry of thread.turns){entry.review=null;entry.batch=null;entry.archive=null}
  turn.archive={loading:true,error:'',data:null,row}
  const current=turn.archive
  renderCodexThread()
  await task(async()=>{
    try{
      const data=await api('codex_edit_receipt',{workspace,conversation:thread.id,receipt_attempt:turn.attempt,receipt:id})
      if(project?.workspace!==workspace||thread!==codexThread()||current!==turn.archive)return
      current.data=data;current.items=sections(data)
    }catch(e){current.error=e.message||String(e)}
    finally{current.loading=false;renderCodexArchive(turn,true)}
  },'')
}
function renderCodexArchive(turn,reveal=false){
  const root=codexReviewRoot(turn),archive=turn.archive
  if(!root||!archive)return
  const {data,items,row,error,loading}=archive
  const status=data?.kind==='saved'?codexTestStatus({test:{status:data.testStatus}}):codexTestStatus(row)
  root.innerHTML='<section class="codexInlineDiff" aria-label="对话中的改动记录"><h3>'+(row.undone?'已撤销的差异':row.applied?'已保存的差异':'历史差异')+'</h3>'+
    '<p><code>'+esc(row.name)+'</code> · '+(row.undone?'已恢复原文件；此处只保留历史差异':row.applied?'保存记录（只读）':'当时未写入，重新生成后才能应用')+'</p>'+
    (error?'<p class="codexError" role="alert">'+esc(error)+'</p>':'')+
    (loading?'<small>正在查看本地记录…</small>':'')+
    (items?.map(item=>'<div class="preview">'+compare(item,true)+'</div>').join('')||'')+
    (data?'<p><small>'+esc(status)+'</small></p>':'')+
    '<div class="codexReviewFooter"><button type="button" data-codex-close-record>收起差异</button>'+
    (row.applied||row.undone?'':'<button type="button" data-codex-restore-request>填回原需求</button>')+'</div></section>'
  const copy=root.querySelector('[data-codex-restore-request]')
  if(copy)copy.onclick=()=>restoreRequirementDraft(turn)
  root.querySelector('[data-codex-close-record]').onclick=()=>{if(!busy){turn.archive=null;root.replaceChildren()}}
  if(reveal)root.scrollIntoView({block:'nearest'})
}
function continueCodexJob(job,selection){
  const exclude=[...openFiles.entries()].filter(([,row])=>row.draft!==row.saved.text).map(([name])=>name)
  return runCodexTurn(job,'continue_project',{exclude,...selection,
    ...(hasPersistentCodexContext(job.thread)?{persistent_consent:persistentCodexConsent}:{})})
}
function send(explicit){
  if(busy||activeCodexRun||['preparing','confirming'].includes(codexThread().turns.at(-1)?.status)||(mode==='propose'&&!project)||(page==='history'&&mode!=='propose')||page==='preview')return
  const draft=$('prompt').value.trim()
  if(typeof explicit==='string'&&draft){
    notice('输入框里还有草稿。先发送或清空草稿，再继续上一份计划。');$('prompt').focus();return
  }
  const question=typeof explicit==='string'?explicit:draft
  if(!question){$('prompt').focus();notice('先输入一句问题或修改需求。');return}
  if(mode==='propose'&&project&&localAdviceText(question)){
    const job=startCodexTurn(mode,question,'working',true)
    return runCodexTurn(job,'project_advice',{})
  }
  if(!logged){notice('请先打开 Codex 面板并连接账户。');return}
  if(question.length>1000){notice('每次提问或修改需求最多 1000 个字符。');return}
  const previous=openWorkflow()
  const timeout=mode==='propose'&&!previous&&continueText(question)?guardedProjectRetry(codexThread()):null
  if(timeout){
    $('prompt').value='';saveCodexDraft();refreshHint()
    const reply=codexReplyRoot(timeout)
    reply?.scrollIntoView({block:'nearest'})
    reply?.querySelector('[data-codex-retry],[data-codex-retry-confirm],[data-project-reconnect]')?.focus()
    notice('上次是执行超时，不用重新说明计划。请在原回复下确认重试；没有自动重新发送。')
    return
  }
  if(previous?.workflow?.source_plan?.requires_probe&&continueText(question)){
    $('prompt').value='';saveCodexDraft();refreshHint()
    codexReplyRoot(previous)?.scrollIntoView({block:'nearest'})
    notice('请在现有续办卡确认项目范围；同样的固定清单没有重发。')
    return
  }
  if(previous?.workflow.kind==='proposal'&&approvalText(question)){
    if(mode==='propose'&&previous.workflow.source_plan){
      const reply=codexReplyRoot(previous)
      reply?.scrollIntoView({block:'nearest'})
      reply?.querySelector('[data-workflow-approve]:not(:disabled)')?.focus()
      notice('请选择「执行并自动保存」或「只生成差异」。还没有发送源码。')
      return
    }
    return approveCodexWorkflow(previous,question)
  }
  const selection={model:$('modelChoice').value,effort:$('effortChoice').value,...(mode==='propose'?editSourceHints():{})}
  $('modelMenu').open=false
  const job=startCodexTurn(mode,question,'working')
  if(mode==='propose'&&continueText(question)&&(!previous||previous.workflow.kind==='clarify'&&continueText(previous.question))){
    job.turn.retry={type:'continue',selection}
    return continueCodexJob(job,selection)
  }
  job.turn.retry={type:'optimize',selection,refine:previous?.workflow.id}
  return runCodexTurn(job,'chat_optimize',
    {mode,...selection,...(previous?{refine_workflow:previous.workflow.id}:{})})
}
function approveCodexWorkflow(source,question,reuse=null,extendedWait=false,autoWrite=false){
  const thread=codexThread()
  if(busy||activeCodexRun||!logged||['preparing','confirming'].includes(thread.turns.at(-1)?.status)||
    page==='preview'||(!reuse?source!==openWorkflow():!canAddressRetry(thread,reuse)||source.workflow.id!==reuse.approvedWorkflow)||
    source.workflow.kind!=='proposal')return
  const active=activeCodeEditor(),e=active?.e,tab=active?.tab
  const selected=pickedSources(source)
  if(mode==='propose'&&selected?.length===0){notice('请先确认至少一份要发送的完整源码。');return}
  if(mode==='propose'&&source.workflow?.source_plan&&!projectProbeReady){
    notice('请先在确认卡连接 OpenAI；连接前不会发送源码。');return
  }
  const selection=reuse?.retry.selection||{model:$('modelChoice').value,effort:$('effortChoice').value,
    ...(mode==='propose'&&selected?{source_files:[...selected]}:{})}
  const pick=page==='map'?mapPick?.():null
  $('modelMenu').open=false
  const begin=status=>{
    const workspace=project?.workspace||''
    const job=reuse?{kind:mode,workspace,thread,scope:hintScope,turn:reuse}:startCodexTurn(mode,question,status)
    if(reuse){
      const obsolete=thread.turns.slice(thread.turns.indexOf(reuse)+1).filter(oldContinueAfterTimeout)
      for(const row of obsolete){
        row.status='blocked';row.message='这句「继续」没有发给 Codex；请查看原回复下的重试结果。';delete row.retry
      }
      reuse.status=status;reuse.retrying=true;reuse.startedAt=Date.now();delete reuse.phase;delete reuse.message
      delete reuse.projectTimeout
      delete reuse.projectAuthRequired
      reuse.extendedWait=mode==='propose'&&extendedWait===true
      appendCodexActivity(reuse,'retry')
      if(status==='working')activeCodexRun=true
    }
    job.turn.approvedWorkflow=source.workflow.id
    job.turn.approvedPrompt=source.workflow.optimized_prompt
    job.turn.originalRequirement=source.question
    job.turn.retry={type:'execute',selection}
    markCodexTurn(job,true)
    return job
  }
  if(mode==='propose'){
    if(!project){notice('请先打开项目。');return}
    if(!canModifyLesson()){notice('请先打开这条学习记录所属的项目，再修改源码。');return}
    const focus=pick?.name||recordFocus||mapFocus||tab?.saved?.name||''
    const exclude=[...openFiles.entries()].filter(([,row])=>row.draft!==row.saved.text).map(([name])=>name)
    const context=pick&&!pick.draft?{name:pick.name,snippet:pick.snippet.slice(0,2000)}:null
    const job=begin('working')
    return runCodexTurn(job,'project_propose_auto',{focus,exclude,context,...selection,...workflowApproval(job.turn),
      ...(source.workflow.source_plan?{persistent_consent:persistentCodexConsent}:{}),
      ...(!reuse&&autoWrite===true&&source.workflow.source_plan?{auto_write_policy:'ordinary-source-v1'}:{}),
      ...(job.turn.extendedWait?{project_extended_wait:true}:{})})
  }
  if(pick){
    if(!pick.snippet.trim()||pick.snippet.length>12000){notice('请选一段 1 至 12000 字符的代码。');return}
    const job=begin('confirming')
    job.turn.consent={kind:'snippet',pick,selection}
    appendCodexActivity(job.turn,'source_consent')
    markCodexTurn(job,true)
    return
  }
  if(['map','home'].includes(page)){
    if(!project){notice('请先打开项目。');return}
    const focus=recordFocus||mapFocus||tab?.saved?.name||''
    return prepareCodexFiles(begin('preparing'),selection,focus)
  }
  let snippet=''
  if(page==='edit'){
    if(!e||!tab){notice('请先点进要处理的文件。');return}
    snippet=e.value.slice(e.selectionStart,e.selectionEnd)
  }
  if(page==='lesson'){
    const b=steps[step]?.block
    if(b)snippet=document.querySelector('.selectedRow span')?.textContent||[...b.before.map(r=>'- '+r.text),...b.after.map(r=>'+ '+r.text)].join('\n')
  }
  if(!snippet.trim()||snippet.length>12000){notice('请选一段 1 至 12000 字符的代码。');return}
  const job=begin('working')
  return runCodexTurn(job,'ask',{snippet,id:0,...selection,...workflowApproval(job.turn)})
}
async function account(action='account'){
  const r=await api(action)
  logged=r.ready&&!r.disconnected
  if(logged)try{projectProbeReady=Boolean((await api('probe_status')).enabled)}catch{projectProbeReady=false}
  else projectProbeReady=false
  $('account').textContent=logged?'● ChatGPT 已登录 ▾':r.disconnected?'连接 Codex ▾':'登录 ChatGPT ▾'
  return r
}
let accountDetails=null
function quotaRow(name,d){
  if(!d)return '<div class="quotaRow"><div class="quotaLabel"><b>'+name+'</b><small>暂不可用</small></div></div>'
  const remaining=Math.floor(d.remaining*10)/10
  const reset=d.resets_at?new Intl.DateTimeFormat('zh-CN',{month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit',hourCycle:'h23'}).format(new Date(d.resets_at*1000)):''
  return '<div class="quotaRow"><div class="quotaLabel"><b>'+name+'</b><strong>剩余 '+remaining+'%</strong></div><progress max="100" value="'+remaining+'" aria-label="'+name+'剩余比例"></progress><small>'+(reset?'重置 '+esc(reset):'重置时间未返回')+'</small></div>'
}
function accountLabel(body,loading=false){
  const plan=body?.plan?'<small> · '+esc(body.plan.toUpperCase())+'</small>':''
  return '<p class="accountEmail">'+esc(body?.email||(loading?'正在读取账号…':logged?'账号邮箱暂不可用':'未连接 Codex'))+plan+'</p>'
}
function showAccount(body,loading=false){
  $('accountDetails').innerHTML=accountLabel(body,loading)
}
function showQuota(body,loading=false){
  $('quotaDetails').innerHTML=accountLabel(body,loading)+
    quotaRow('5 小时额度',body?.limits?.['300'])+quotaRow('每周额度',body?.limits?.['10080'])+
    '<small>'+(loading?'正在读取 Codex 额度…':body?'重置时间为本机时间':'未读取到额度，可关闭后重试。')+'</small>'
}
function quotaInline(body){
  const mini=d=>d?Math.floor(d.remaining)+'%':'—'
  const a=mini(body?.limits?.['300']),b=mini(body?.limits?.['10080'])
  const chip=$('quotaChip')
  $('quota5').textContent='5h '+a
  $('quotaWeek').textContent='周 '+b
  chip.title='上：5 小时剩余 '+a+'；下：每周剩余 '+b+'。点击查看重置时间。'
  chip.setAttribute('aria-label','5 小时剩余 '+a+'；每周剩余 '+b+'；查看额度')
}
async function readAccountDetails(){
  accountDetails=await api('account_details')
  quotaInline(accountDetails)
  if($('accountSheet').open)showAccount(accountDetails)
  if($('quotaSheet').open)showQuota(accountDetails)
}
function quotaMenu(){
  if(busy)return
  $('quotaSheet').showModal()
  if(!logged){showQuota(null);return}
  showQuota(accountDetails,!accountDetails)
  task(async()=>{
    try{await readAccountDetails()}
    catch(e){if($('quotaSheet').open)showQuota(null)}
  },'读取 Codex 额度…')
}
function accountMenu(){
  if(busy)return
  if(logged){
    $('accountSheet').showModal()
    showAccount(accountDetails,!accountDetails)
    if(!accountDetails)task(async()=>{try{await readAccountDetails()}catch(e){if($('accountSheet').open)showAccount(null)}},'读取 Codex 账号…')
    return
  }
  modal('连接 Codex','<p>如果这台 Mac 已经登录 Codex，将使用现有会话；否则会在浏览器打开官方登录页。</p><p>连接本身不会发送代码。</p>',()=>task(async()=>{
    const r=await account('login')
    if(r.ready)await readAccountDetails().catch(()=>{})
    notice(r.ready?'Codex 已连接。':'未完成登录，可以再试。')
    if(logged&&project&&page==='map'&&(!$('graph')||$('mapJob')))await showProjectMap()
  },'正在连接 Codex…'),'连接 Codex')
}
document.addEventListener('click',e=>{const route=e.composedPath();if(!route.includes($('modelMenu')))$('modelMenu').open=false})
$('modelMenu').addEventListener('keydown',e=>{
  if(e.key==='Escape'){$('modelMenu').open=false;$('modelSummary').focus()}
})
$('account').onclick=accountMenu
$('quotaChip').onclick=quotaMenu
$('closeAccount').onclick=()=>$('accountSheet').close()
$('closeQuota').onclick=()=>$('quotaSheet').close()
$('accountSheet').onclose=()=>$('accountDetails').replaceChildren()
$('quotaSheet').onclose=()=>$('quotaDetails').replaceChildren()
let cancelRequested=false
$('cancelLogin').onclick=async()=>{
  cancelRequested=true
  $('cancelLogin').disabled=true
  $('status').textContent='正在取消登录…'
  try{await api('cancel_login')}
  catch(e){notice('未能取消，请关闭这个窗口再打开。')}
}
$('switchAccount').onclick=()=>{
  if(busy)return
  $('accountSheet').close()
  modal('切换 Codex 账号？','<p>将在浏览器打开 OpenAI 官方登录页，请在那里选另一个账号。成功后，这台 Mac 上共用这份 Codex 登录的工具也可能切换；不会先退出当前账号。</p>',()=>task(async()=>{
    cancelRequested=false
    $('cancelLogin').hidden=false;$('cancelLogin').disabled=false
    let result
    try{result=await api('switch_account')}
    catch(e){if(!cancelRequested)throw e}
    finally{$('cancelLogin').hidden=true;$('cancelLogin').disabled=false}
    if(cancelRequested||result?.cancelled){notice('已取消登录，未主动退出原账号。');return}
    await account()
    if(logged)await readAccountDetails().catch(()=>{quotaInline(null)})
    else quotaInline(null)
    notice(result.switched?'登录已完成，已重新读取账号和额度。':'未确认切换成功，请核对当前账号。')
  },'请在浏览器选择账号…'),'打开浏览器')
}
$('streamAccount').onclick=async()=>{
  if(busy)return
  let state
  try{state=await api('stream_status')}catch(e){notice('无法读取流式讲解试点状态。');return}
  if(!$('accountSheet').open)return
  $('accountSheet').close()
  if(state.enabled){
    modal('停用流式讲解试点？','<p>讲解会恢复普通模式；不会更改其他应用的账号，也不会删除对话。</p>',()=>task(async()=>{
      await api('stream_disable');notice('已停用。讲解会使用普通模式。')
    },''),'停用试点')
    return
  }
  modal('连接流式讲解试点？','<p>需要在 OpenAI 官方页面单独登录。请使用当前连接 Codex 的同一个 ChatGPT 账号；不会读取或迁移现有登录，也不会改动普通 Codex 账号。</p><p>连接本身不提交模型请求、不发送代码。只在你确认提示词和源码范围后，为「讲解」显示已收到的回复正文。没有新文本时不会模拟进度。「改代码」不受影响。</p>',()=>task(async()=>{
    cancelRequested=false;$('cancelLogin').hidden=false;$('cancelLogin').disabled=false
    try{
      const result=await api('stream_login',{approved:true})
      if(cancelRequested||result.cancelled)notice('已取消试点连接。')
      else notice(result.enabled?'流式讲解试点已连接。':'未完成试点登录，讲解继续使用普通模式。')
    }finally{$('cancelLogin').hidden=true;$('cancelLogin').disabled=false}
  },'等待官方登录…'),'打开官方登录')
}
async function probeMenu(retrying=false){
  if(busy)return
  let state
  try{state=await api('probe_status')}catch(e){notice('无法核对 OpenAI 项目连接。');return}
  if(state.enabled){
    projectProbeReady=true;renderCodexThread();syncCodexButtons()
    return
  }
  modal('连接 OpenAI 继续项目查阅？','<p>请使用与当前 Codex 相同的 ChatGPT 账号。这是官方登录，可复用已经连接的隔离账号；不会更改普通 Codex 登录，也不会把本机源码发到登录页面。</p>'+
    (retrying?'<p>连接后请回到当前对话，确认重试原范围。不会自动发送源码或执行。</p>':
    '<p>登录只是建立连接。回到本项目的确认卡点执行后，Codex 才会按范围搜索及读取源码。不会自动执行、测试或写文件。</p>'),async()=>{
    await task(async()=>{
      cancelRequested=false;$('cancelLogin').hidden=false;$('cancelLogin').disabled=false
      try{
        const result=await api('probe_login',{approved:true})
        projectProbeReady=Boolean(result.enabled)&&!cancelRequested
        notice(projectProbeReady?(retrying?'OpenAI 已连接。请手动确认重试原范围。':'OpenAI 已连接。请核对项目范围，再点确认执行。'):'没有完成同一账号的连接；没有发送项目源码。')
      }finally{$('cancelLogin').hidden=true;$('cancelLogin').disabled=false}
    },'等待官方连接…')
    renderCodexThread();syncCodexButtons()
  },'打开官方登录')
}
$('disconnectAccount').onclick=()=>{
  $('accountSheet').close()
  modal('退出 Codex 账号？','<p>只断开 Learn Code 里的 Codex 账号，不会关闭软件，也不会退出其他应用或删除学习记录。</p>',()=>task(async()=>{
    await account('disconnect');accountDetails=null;quotaInline(null)
    notice('已退出 Learn Code 的 Codex 连接。')
  },'正在退出…'),'退出账号')
}
$('openRight').onclick=()=>{const name=contextName;hideTabMenu();if(name)navigate(async()=>{if(page!=='map')await mapOpenSource(name);await mapCompare?.(name)})}
$('clearMapSelection').onclick=()=>mapClearPick?.()
$('closeSplit').onclick=()=>{rightTabs.clear();leftCopies.clear();rightName=null;drawTabs();renderSplit()}
document.addEventListener('click',e=>{if(!e.composedPath().includes($('tabContext')))hideTabMenu()})
document.addEventListener('keydown',e=>{if(e.key==='Escape')hideTabMenu()})
setupSplitGrip()
$('mergePanes').onclick=()=>navigate(()=>mergePanes())
$('modify').onclick=beginChange
$('explain').onclick=()=>setMode('ask')
$('send').onclick=send
$('prompt').oninput=()=>{saveCodexDraft();refreshHint()}
let lastCompositionEnd=-Infinity
$('prompt').addEventListener('compositionstart',()=>{composing=true;lastCompositionEnd=-Infinity;refreshHint()})
$('prompt').addEventListener('compositionend',()=>{composing=false;lastCompositionEnd=performance.now();refreshHint()})
$('prompt').onkeydown=e=>{
  if(e.isComposing||composing||e.keyCode===229)return
  if(e.key==='Enter'&&!e.shiftKey&&!e.altKey&&!e.ctrlKey){
    // WKWebView can dispatch compositionend just before the same IME-confirming Return.
    if(performance.now()-lastCompositionEnd<65){e.preventDefault();return}
    e.preventDefault()
    if(!e.repeat)send()
    return
  }
  if(e.altKey||e.metaKey||e.ctrlKey||e.shiftKey||!canTakeHint)return
  if(e.key==='Tab'){e.preventDefault();takeHint()}
  if(e.key==='Escape'){e.preventDefault();dismissed=true;refreshHint()}
}
$('open').onclick=choose
$('history').onclick=$('viewAll').onclick=()=>navigate(historyPage)
$('projectMap').onclick=()=>navigate(()=>page==='map'&&$('graph')?null:showProjectMap())
$('refresh').onclick=()=>task(async()=>{project=await api('scan');drawTree()})
drawTree();mapLanding();configureSidebar('sidebarResize','--sidebar-width',170,420,1);configureSidebar('codexResize','--codex-width',225,520,-1)
task(async()=>{
  await refresh()
  await configureModels()
  $('account').textContent='连接 Codex'
  await account()
  if(logged)await readAccountDetails().catch(()=>{})
},'正在启动…').finally(()=>{
  document.body.classList.replace('starting','startup-ready')
  $('workspace').setAttribute('aria-busy','false')
  for(const id of ['open','mapOpen','chooseLeft'])if($(id))$(id).disabled=false
})
