// Match preparation is a draft until the last step. The active desk keeps polling throughout.
async function openGuide(){
 if(!deskState||!sourceReady)return setTimeout(()=>openGuide().catch(e=>error(e.message)),100)
 if(!deskState.guided)return
 const schema=await fetch('/desk/config').then(readJSON)
 const pages={setup:'Match setup',live:'Live match',players:'Players',history:'Reports',models:'AI training',camera:'Cameras',cast:'Broadcast',settings:'Settings'}
 const steps=[
 ['Video source','Select the table, match format and source. Keep the desk open for VDO.Ninja.'],
 ['Check angles','Test the overhead feed. A side camera helps identify the shooter.'],
 ['Table calibration','Check the six pockets, cue and numbered balls. Use the overhead camera for this step.'],
 ['Detection settings','Start with the recommended values. Higher frame rates depend on available hardware.'],
 ['Detect players','Show the players from the side. Switch to manual selection if jerseys are unclear.'],
 ['Player profiles','Choose a profile or enter a name for every slot. Check photos and team order.'],
 ['Confirm identities','Confirm the roster before continuing. Going back to edit players unlocks the draft.'],
 ['Sharks 9-ball','Set the opening shot and review the house rules.'],
 ['Broadcast and labels','Choose graphics and operator overlays. Clean mode also hides the live score strip.'],
 ['Readiness check','Review the source, confirmed players and any checks that still need attention.'],
 ['Arm match','Position the camera over the table. This creates a match and starts its log.'],
 ['Live scoring','Track balls and review uncertain decisions.']
 ]
 const panel=id=>document.querySelector('[data-panel="'+id+'"]')
 const source=$('setup'), toolbar=$('title').closest('.spread')
 const manual=()=>$('mode').selectedIndex===2
 const fields=['model','fps','size','device','angles','confidence','jersey','stance','move_speed','still_speed','window_s','start_frames','settle_s','gone_frames','gone_s','pocket_radius','replay','rotation','accent']
 let page='',step=0,unlocked=0,locked=null,lastHistory='',checked='',points=null,calSource='',diagSource='',lastCheck=null,loading=false
 const read=(key,fallback)=>{try{return JSON.parse(localStorage.getItem('sharks.'+key))??fallback}catch{return fallback}}
 const write=(key,value)=>{try{localStorage.setItem('sharks.'+key,JSON.stringify(value))}catch{error('Cannot save settings in this browser')}}
 const root=document.createElement('div')
 root.id='guide'
 document.querySelector('main').insertBefore(root,toolbar)
 root.innerHTML='<nav id="sections">'+Object.entries(pages).map(([key,title])=>'<button data-page="'+key+'">'+title+'</button>').join('')+'</nav>'+
 '<div id="guided"><div id="context"></div><div class="guideGrid"><div id="progress"></div><div class="guideBody"><section id="focus"><small class="on" id="kicker"></small><h1 id="guideTitle"></h1><p id="intro"></p><div id="content"></div><p class="warn" role="alert" id="warning"></p><div id="guideFooter" class="row spread"><button id="previous">← Back</button><button id="forward" class="primary">Continue →</button></div></section><section id="tool"></section></div></div></div>'
 $('workspace').insertAdjacentHTML('afterend','<article id="monitor"></article><details id="audit"><summary>Operator correction history</summary><div id="corrections"></div></details>')

 $('board').parentElement.insertAdjacentHTML('afterend','<article id="remaining" hidden></article>')
 const remaining=$('remaining')
 $('workspace').before(remaining)
 $('monitor').hidden=$('audit').hidden=true
 const make=(id,html='')=>{const node=document.createElement('div');node.id=id;node.innerHTML=html;return node}
 const card=make('draftSource','<div class="two"><label>Venue<input id="venue" maxlength="80" placeholder="Venue name"></label><label>Table<input id="tableName" maxlength="40" placeholder="Table number"></label></div>')
 const rosterBlock=make('identity'), detect=make('detect'),rules=make('rules')
 const form=Array.from(source.children),start=$('start'),bank=make('guideBank')
 bank.hidden=true;root.append(bank)
 bank.append(card,detect,rosterBlock,rules,start)
 // Keep the original source and profile inputs so tab changes do not clear operator work.
 card.append($('mode').closest('.two'),$('linkBox'),$('feeds'),$('resume'))
 detect.append($('scan').parentElement,$('scantext'),$('autoAssign').parentElement,$('autoAssign').parentElement.nextElementSibling||make('scanNote'),$('samples'),$('detected'))
 rosterBlock.append($('roster'))
 rules.append($('armLabel'),$('armNote'),$('opening').parentElement)
 rules.insertAdjacentHTML('beforeend','<div class="readout"><b>Race to 13 · Winner breaks</b><p>Lowest ball first. On a dry break, four object balls must reach a rail. After a legal break a push-out is available. Fouls give ball in hand. Three consecutive fouls lose the rack. Respot the 9 on a foul or push-out.</p><p>Automatic scoring with uncertain calls marked for operator review. Safeties and misses are separate.</p></div>')
 const oldSetupNotice=make('setupShortcut','<button class="primary" id="prepare">Open match setup</button>')
 source.replaceChildren(form[0],$('feedBusy'),oldSetupNotice)
 source.open=false
 const tuning=make('tuning','<div class="row spread"><b>Inference and tracking</b><button id="defaults">Recommended defaults</button></div><div class="fieldGrid" id="tuneFields"></div><p>Dual runs 960 and 1280. Auto checks switching for VDO.Ninja. Use switched for edited recordings and fixed for a dedicated top camera. Local clips keep up to 180 samples per shot.</p>')
 const settingsBox=make('presetBox','<h2>Venue and table presets</h2><p>Settings save automatically in this browser. Exports exclude viewer links, credentials, players and match history.</p><div class="two top"><label>Preset name<input id="presetName" placeholder="Main hall · Table 1" maxlength="80"></label><label>Saved presets<select id="presetList"></select></label></div><div class="row top"><button id="savePreset" class="primary">Save preset</button><button id="loadPreset">Load</button><button id="exportPreset">Export JSON</button><label class="fileButton">Import JSON<input type="file" id="importPreset" accept=".json,application/json"></label></div><p id="presetMessage" role="status"></p>')
 const graphics=make('graphics','<div class="fieldGrid" id="design"></div><div id="castPreview"></div>')
 const schemaField=k=>{
   const choice=schema.choices[k],spec=choice||schema.numbers[k]
   return '<label>'+esc(spec.at(-1))+(choice?'<select id="tune_'+k+'">'+choice[1].map(x=>opt(x,x==='dual'?'Dual · 960 + 1280':x)).join('')+'</select>':'<input type="number" id="tune_'+k+'" min="'+spec[1]+'" max="'+spec[2]+'" step="'+spec[3]+'">')+'</label>'
 }
 const design=['rotation','accent']
 $('content').append(tuning,graphics,card,settingsBox)
 $('tuneFields').innerHTML=fields.filter(k=>!design.includes(k)).map(schemaField).join('')
 $('design').innerHTML=design.map(schemaField).join('')
 const inputs=Object.fromEntries(fields.map(k=>[k,$('tune_'+k)]))
 const controls=Object.fromEntries(['venue','tableName','presetList','presetName','presetMessage','castPreview'].map(k=>[k,$(k)]))
 const values=()=>Object.fromEntries(fields.map(k=>[k,typeof schema.defaults[k]==='number'?Number(inputs[k].value):inputs[k].value]))
 function applyTuning(t){
   for(const key of fields){
     const value=t[key],c=schema.choices[key],n=schema.numbers[key]
     if(c?!c[1].includes(value):typeof value!=='number'||value<n[1]||value>n[2]||(n[3]===1&&!Number.isInteger(value)))throw Error('Invalid setting for '+key)
   }
   if(t.still_speed>=t.move_speed)throw Error('Rest speed must be below start speed')
   for(const k of fields)inputs[k].value=t[k]
 }
 function sourceId(){return JSON.stringify([$('mode').value,$('src')?.value,$('extra')?.value,stream,$('offset')?.value])}
 const getSources=()=>$('mode').selectedIndex===3?['vdo']:[$('src')?.value,$('extra')?.value].filter(Boolean)
 function snapshot(){
   return {version:1,venue:controls.venue.value,table:controls.tableName.value,settings:values(),mode:$('mode').value,format:$('format').value,opening:$('opening').value,arm:$('arm').checked,automatic:$('autoAssign').checked,
    src:$('src')?.value,extra:$('extra')?.value,offset:$('offset')?.value,calibration:calSource===sourceId()&&$('mode').selectedIndex!==3?points:null,
    labels:Object.fromEntries([...document.querySelectorAll('[data-switch]')].map(el=>[el.dataset.switch,el.checked]))}
 }
 function restore(data){
   if(data.version!==1||!data.settings)throw Error('Choose a Sharks preset version 1')
   if(![...$('mode').options].some(o=>o.value===data.mode)||![...$('format').options].some(o=>o.value===data.format)||![...$('opening').options].some(o=>o.value===data.opening))throw Error('Invalid source or format')
   if(data.calibration!=null&&(!Array.isArray(data.calibration)||data.calibration.length!==6||data.calibration.some(pair=>!Array.isArray(pair)||pair.length!==2||pair.some(v=>typeof v!=='number'||v<0||v>1))))throw Error('Invalid pocket map')
   applyTuning(data.settings);loading=true
   try{
    controls.venue.value=String(data.venue||'').slice(0,80);controls.tableName.value=String(data.table||'').slice(0,40)
    $('mode').value=data.mode;$('format').value=data.format;$('opening').value=data.opening
    $('arm').checked=data.arm===true;$('autoAssign').checked=data.automatic===true
    sourceUI();roster()
    for(const k of ['src','extra','offset'])if($(k)&&data[k]!=null)$(k).value=data[k]
    points=Array.isArray(data.calibration)&&data.calibration.length===6?data.calibration:null
    calSource=sourceId();locked=null;step=unlocked=0;checked='';lastCheck=null
   }finally{loading=false}
 }
 const presets=new Map(read('deskPresets',[]))
 const list=()=>controls.presetList.innerHTML=Array.from(presets.keys(),k=>opt(k,k)).join('')
 list();applyTuning(schema.defaults)
 const saved=read('deskPrevious',null)
 if(saved&&!deskState.running){try{restore(saved);if(!deskState.match&&saved.labels)syncLabels(await post('labels',saved.labels))}catch{error('Previous settings unavailable. Using defaults.')}}
 function remember(){if(!loading&&!deskState.running)write('deskPrevious',snapshot())}
 function message(text){controls.presetMessage.textContent=text}
 function loadPreset(data){
   if(deskState.running)throw Error('Stop the active feed before loading a preset')
   restore(data)
   if(data.labels){
    const safe=Object.fromEntries(Object.keys(labelNames).filter(k=>typeof data.labels[k]==='boolean').map(k=>[k,data.labels[k]]))
    if(Object.keys(safe).length)post('labels',safe).then(syncLabels).catch(e=>error(e.message))
   }
   write('deskPrevious',snapshot());message('Preset loaded. Return to Match setup to check the source.')
 }
 $('savePreset').onclick=()=>{
   const name=controls.presetName.value.trim()||[controls.venue.value,controls.tableName.value].filter(Boolean).join(' · ')
   if(!name)return message('Enter a name or a venue and table.')
   presets.set(name,snapshot());write('deskPresets',[...presets]);list();controls.presetList.value=name;message('Saved '+name)
 }
 $('loadPreset').onclick=()=>{try{loadPreset(presets.get(controls.presetList.value)||{})}catch(e){message(e.message)}}
 $('exportPreset').onclick=()=>{const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([JSON.stringify(snapshot(),null,2)],{type:'application/json'}));a.download='sharks-settings.json';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000)}
 $('importPreset').onchange=async e=>{try{const f=e.target.files[0];if(!f||f.size>65536)throw Error('Select a JSON preset under 64 KB');loadPreset(JSON.parse(await f.text()))}catch(err){message(err.message)}finally{e.target.value=''}}
 $('defaults').onclick=()=>{applyTuning(schema.defaults);remember()}
 const diagnostics=make('diagnostics','<div class="row top"><button class="primary" id="probe">Test connection and angles</button><button id="endProbe">Stop test</button></div><p id="checkStatus" role="status"></p><img id="sampleFrame" alt="Diagnostic frame" hidden><div id="checkCounts" class="readout"></div>')
 const calibration=make('calibration','<div id="diagram"></div><div class="row top"><button id="usePockets">Use six detected pockets</button><button id="dynamicPockets">Use automatic calibration</button></div><p id="calMessage"></p>')
 const confirmation=make('verification','<div id="reviewList"></div><label class="tick top"><input id="confirmed" type="checkbox">I confirm the player identities, jerseys and sides.</label>')
 const final=make('readiness'),arm=make('armSummary'),historyPage=make('reports'),directory=make('directoryEditor','<div class="row spread"><h2>Registered players</h2><button id="createProfile">Create or edit profiles</button></div><p>Choose a profile to see career statistics. Create and save new profiles in the match roster.</p>')
 const standby=make('blankStep','<div class="readout">Manual scoring selected. No camera checks are needed. Continue to the next step.</div>')
 const note=make('activeNote','<p>Capture is active. Stop the feed on Live match before starting a different match.</p><button id="toLive">Go to live match</button>')
 const visual=panel('labels').lastElementChild, library=panel('directory').lastElementChild, training=panel('training').lastElementChild
 const homes=new Map([visual,library,training].map(el=>[el,el.parentNode]))
 const keep=[card,detect,rosterBlock,rules,tuning,graphics,settingsBox,diagnostics,calibration,confirmation,final,arm,historyPage,directory,standby,note]
 bank.append(...keep)
 const playerRows=()=>[...$('roster').querySelectorAll('.person')].map(playerData)
 function playerSummary(players){
   return players.map((p,i)=>'<div class="lineup">'+(p.photo?'<img class="portrait" src="/desk/photo/'+encodeURIComponent(p.photo)+'" alt="">':'<b>'+['A1','B1','A2','B2'][i]+'</b>')+'<div><strong>'+esc(p.name||'Name required')+'</strong><p>'+esc(['Team '+'AB'[i%2],p.id||'New profile',p.kit,p.identifier,p.team,p.nationality].filter(Boolean).join(' · '))+'</p></div></div>').join('')
 }
 function checkRoster(){
  const rows=playerRows(),ids=rows.map(p=>p.id).filter(Boolean)
  if(rows.some(p=>!p.name.trim()))throw Error('Choose or name every player.')
  if(ids.length!==new Set(ids).size)throw Error('Each slot needs a different profile.')
  if(document.querySelector('#roster input[type=file]:disabled'))throw Error('Wait for portrait uploads.')
  return rows
 }
 function checkSource(){
   let src=getSources()
   if(manual())return
   if(!src.length||src.length!==new Set(src).size)throw Error('Choose a source and a distinct optional second angle.')
   if($('mode').selectedIndex===3&&!stream)throw Error('Paste your viewer link and select Connect.')
   if($('mode').selectedIndex===1&&src.some(v=>!/^\d+$/.test(v)||Number(v)>32))throw Error('Use camera indexes 0 to 32.')
   if($('offset')&&!(Number($('offset').value)>=0&&Number($('offset').value)<86400))throw Error('Check the recording start time.')
 }
 function checkStep(){
   if(deskState.running)throw Error('Wait for the check to finish or stop capture.')
   if(step===0)checkSource()
   if(step===3)applyTuning(values())
   if(step===4&&$('autoAssign').checked&&!manual()&&scanKey!==scanSource(getSources()))throw Error('Detect players first, or turn off automatic assignment for manual selection.')
   if(step===5)checkRoster()
   if(step===6){
     if(!$('confirmed').checked)throw Error('Confirm the lineup before continuing.')
     locked=JSON.stringify(checkRoster())
   }
   if(step>=9){
     checkSource();applyTuning(values())
     if(locked!==JSON.stringify(checkRoster()))throw Error('Player information changed. Return to Confirm identities.')
   }
 }
 function coach(){
   const [title,intro]=steps[step]
   $('guideTitle').textContent=title;$('intro').textContent=intro
   $('kicker').textContent='Match preparation  /  '+String(step+1).padStart(2,'0')+' of 12'
   $('progress').innerHTML=steps.map(([name],i)=>'<button data-step="'+i+'" '+(i===step?'aria-current="step"':'')+(i>unlocked?' disabled':'')+'><span>'+(i<step?'✓':String(i+1).padStart(2,'0'))+'</span>'+name+'</button>').join('')
   $('previous').disabled=step===0
   $('forward').textContent=step===10?(isArmed()?'Arm match':'Start scoring'):step===6?'Lock identities →':'Continue →'
   const target=$('content')
   $('progress').querySelector('[aria-current]')?.scrollIntoView({block:'nearest',inline:'nearest'})
   if([1,2,3,4].includes(step)&&manual()){target.append(standby);return}
   switch(step){
    case 0:target.append(card);break
    case 1:target.append(diagnostics);break
    case 2:target.append(calibration,diagnostics);break
    case 3:target.append(tuning);break
    case 4:target.append(detect);break
    case 5:target.append(rosterBlock);break
    case 6:
      $('reviewList').innerHTML=playerSummary(playerRows());$('confirmed').checked=locked===JSON.stringify(playerRows());target.append(confirmation);break
    case 7:if(!$('lowestFirst'))rules.insertAdjacentHTML("beforeend",'<label class="tick top"><input id="lowestFirst" type="checkbox">Use local lowest-ball-first and continue-on-pot procedure for automatic verified pots</label><p>Leave unchecked for referee review of contact. Unclear impacts, fouls and no-pot outcomes always require review.</p>');target.append(rules);openingUI();break
    case 8:visual.open=true;target.append(graphics,visual);designPreview();break
    case 9:
      final.innerHTML='<div class="readout"><b>'+esc($('mode').value)+' · '+esc($('format').value)+'</b><p>'+esc([controls.venue.value,controls.tableName.value].filter(Boolean).join(' · '))+'</p><p>'+ (manual()?'Operator scoring':esc(values().model)+' · '+values().fps+' FPS target · '+esc(values().device))+'</p><p>'+(manual()?'No camera required':checked===sourceId()?'Angle check completed':'Angle check skipped or source changed')+' · '+(points&&calSource===sourceId()?'Six pockets calibrated':'Automatic pocket calibration')+'</p><p>'+esc($('opening').value)+' · '+(isArmed()?'Triangle start':'Immediate start')+'</p></div>'+playerSummary(playerRows())
      target.append(final);break
    case 10:arm.innerHTML='<div class="readout"><b>'+esc(playerRows().map(p=>p.name).join('  /  '))+'</b><p>'+(isArmed()?'Show the entire triangle and hold the overhead view until it is removed.':'Scoring starts immediately.')+'</p><p>Singles · SBA 1.2 · Review uncertain calls in shot order. Existing history stays available.</p></div>';target.append(arm);break
   }
 }
 function changeStep(i){
   if(i<6&&locked){locked=null;unlocked=Math.min(6,unlocked)}
   step=i;show('setup')
 }
 function show(name){
   page=name
   $('warning').textContent=''
   root.querySelectorAll('[data-page]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.page===name)))
   const live=name==='live',wizard=name==='setup'
   $('guided').hidden=live;$('workspace').hidden=toolbar.hidden=$('monitor').hidden=$('audit').hidden=!live
   $('remaining').hidden=!live||!deskState.match
   $('progress').hidden=!wizard;$('focus').hidden=!wizard;$('tool').hidden=wizard
   $('guided').classList.toggle('standalone',!wizard)
   for(const el of keep)if(el.parentNode!==bank)bank.append(el)
   for(const [el,home] of homes)if(el.parentNode!==home){home.append(el);el.open=false}
   $('tool').replaceChildren()
   if(!live&&!wizard)$('tool').innerHTML='<small class="on">Sharks Arena</small><h1>'+pages[name]+'</h1>'
   if(wizard){
     if(deskState.running&&!scanning&&!diagSource&&deskState.status!=='Testing angles'){
       $('focus').hidden=true;$('progress').hidden=true;$('tool').hidden=false;$('tool').append(note)
     }else coach()
   }
   if(name==='players'){library.open=true;$('tool').append(directory,library)}
   if(name==='models'){
   training.open=true
   $('tool').insertAdjacentHTML('beforeend','<div class="readout"><b>SBA v1.1 · Singles replay</b><p>Review ball detection and event proposals before dataset export. The stance trainer below uses its separate legacy split.</p><a class="panelLink" href="/sba/" target="_blank" rel="noopener">Open SBA review</a></div>')
   $('tool').append(training,tuning)
 }
   if(name==='camera')$('tool').append(diagnostics,calibration)
   if(name==='cast'){visual.open=true;$('tool').append(graphics,visual);designPreview()}
   if(name==='history'){$('tool').append(historyPage);reports(deskState)}
   if(name==='settings')$('tool').append(settingsBox,tuning,graphics)
   update(deskState);window.scrollTo(0,0)
 }
 function reports(state){
   historyPage.innerHTML=state.history.map(h=>'<div class="report"><strong>'+esc(h.label)+'</strong><div class="row"><button data-report="'+esc(h.key)+'">View report</button><a href="/desk/excel/'+esc(h.key)+'">Excel</a></div></div>').join('')||'<p>No matches yet.</p>'
 }
 historyPage.onclick=e=>{if(e.target.dataset.report){$('history').value=e.target.dataset.report;$('history').onchange();show('live')}}
 function newSetup(){
   if(!deskState.running){unlocked=step=0;locked=null;scanKey='';$('history').value='';refresh()}
   show('setup')
 }
 $('history').addEventListener('change',()=>show('live'))
 $('sections').onclick=e=>{if(e.target.dataset.page)show(e.target.dataset.page)}
 $('progress').onclick=e=>{let b=e.target.closest('button');if(b&&!b.disabled)changeStep(+b.dataset.step)}
 $('newMatch').onclick=$('prepare').onclick=newSetup
 $('toLive').onclick=()=>show('live')
 $('createProfile').onclick=()=>{directory.append(rosterBlock);rosterBlock.scrollIntoView()}
 $('previous').onclick=()=>changeStep(Math.max(0,step-1))
 $('forward').onclick=()=>{
   try{
     checkStep();remember()
     if(step===10){launch('start');return}
     unlocked=Math.max(unlocked,step+1);changeStep(step+1)
   }catch(e){$('warning').textContent=e.message}
 }
 async function beginMatch(data){
   if(page!=='setup'||step!==10||locked!==JSON.stringify(data.players))return error('Complete setup and confirm the roster first.')
   $('forward').disabled=true
   try{
    if(await act('start',{...data,confirmed:true,profile:"SBA-1.2",lowest_first:!!$("lowestFirst")?.checked})){
      step=unlocked=0;locked=null;scanKey='';show('live')
    }
   }finally{$('forward').disabled=false}
 }
 function payload(){return {settings:values(),venue:controls.venue.value,table:controls.tableName.value,calibration:calSource===sourceId()?points:null}}
 $('probe').onclick=()=>{
   try{checkSource();if(manual())throw Error('Choose a camera or recording in Match setup.')
     diagSource=sourceId();checked='';lastCheck=null;launch('diagnostic')
   }catch(e){error(e.message)}
 }
 $('endProbe').onclick=()=>act('stop')
 $('usePockets').onclick=()=>{if(lastCheck?.calibration&&checked===sourceId()){points=lastCheck.calibration;calSource=checked;remember();update(deskState)}}
 $('dynamicPockets').onclick=()=>{points=null;calSource='';remember();update(deskState)}
 function designPreview(){
  controls.castPreview.style.borderColor=({teal:'#56e2c2',blue:'#70c3ff',gold:'#ffd168'})[inputs.accent.value]
  controls.castPreview.textContent=(controls.venue.value||'SHARKS ARENA')+'   /   '+(controls.tableName.value||'9-ball')+'   /   Rotate every '+inputs.rotation.value+' s'
 }
 root.addEventListener('change',e=>{
  if(['mode','src','extra','offset','format'].includes(e.target.id)){scanKey='';lastCheck=null;checked='';calSource='';points=null;locked=null;unlocked=0}
  if(e.target.closest('#roster')){locked=null;unlocked=Math.min(unlocked,6)}
  if(e.target.closest('#graphics'))designPreview()
  if(!e.target.closest('#presetBox'))remember()
 })
 const media=make('reviewMedia','<dialog id="replayDialog"><div class="row spread"><h2 id="clipTitle">Shot replay</h2><button id="closeClip">Close</button></div><img id="clipFrame" alt="Shot frame"><input id="seek" type="range" min="0" value="0" aria-label="Shot frame"><div class="row"><button id="playClip">Play</button><span id="clipTime"></span></div><svg id="paths" viewBox="0 0 768 432" aria-label="Ball trajectories"></svg></dialog>')
 document.body.append(media)
 let playing,frames,currentClip
 const clipURL=(m,r,i)=>'/desk/media/'+m.key+'/'+r.clip+'/'+i
 function pause(){clearTimeout(playing);playing=null;$('playClip').textContent='Play'}
 function seek(n){
   $('seek').value=n
   $('clipFrame').src=currentClip+n
   $('clipTime').textContent=(frames[n]-frames[0]).toFixed(2)+' s / '+(frames.at(-1)-frames[0]).toFixed(2)+' s'
 }
 function play(){
   let n=Number($('seek').value)
   if(n>=frames.length-1)return pause()
   $('playClip').textContent='Pause'
   playing=setTimeout(()=>{seek(n+1);play()},Math.max(40,1000*(frames[n+1]-frames[n])))
 }
 $('closeClip').onclick=()=>$('replayDialog').close()
 $('replayDialog').onclose=pause
 $('seek').oninput=e=>{pause();seek(+e.target.value)}
 $('playClip').onclick=()=>{if(playing)return pause();if(+$('seek').value===frames.length-1)seek(0);play()}
 function shotTools(r,archive){
  let ui=r.photo?'<img class="portrait" src="/desk/photo/'+encodeURIComponent(r.photo)+'" alt="Player">':''
  if(r.clip&&r.clip_times?.length)ui+='<button data-replay="'+r.number+'">Shot replay</button><a target="_blank" rel="noopener" href="'+clipURL(match,r,0)+'">Screenshot</a>'
  if(!archive&&r.actionable){
     ui+='<button class="primary" data-call="'+r.event_index+'">Review shot</button>'
   }else if(!archive&&match.profile!=='SBA-1.2'&&!r.reviewed&&!r.capture_id&&r.event_index!=null){
   if(r.review)ui+='<button data-review="'+r.event_index+'">Accept call</button>'
   if(r.result==='Miss'&&r.shot!=='Break')ui+='<button data-safety="'+r.event_index+'">Mark safety</button>'
  }
  return '<div class="row gap">'+ui+'</div>'
 }
 $('log').addEventListener('click',e=>{
   const d=e.target.dataset
   if(d.call!=null){
     const r=match.shots.find(x=>x.event_index===Number(d.call))
     if(!r?.actionable)return
     const box=document.createElement('dialog')
     document.body.append(box)
     box.innerHTML='<form method="dialog"><h2>Referee decision · #'+r.number+'</h2><p>'+esc(r.review)+'</p><p>'+esc(r.pocket_details||'No direct pocket entry recorded')+'</p><label>Verified shooter<select name="player" required><option value="">Select shooter</option>'+match.players.map((p,i)=>'<option value="'+i+'">'+esc(p.name)+'</option>').join('')+'</select></label><p>Confirm object balls pocketed on this shot</p><div class="row">'+match.remaining.map(n=>'<label class="tick"><input type="checkbox" name="pot" value="'+n+'" '+(r.proposed.includes(n)?'checked':'')+'>'+n+'</label>').join('')+'</div><label>Outcome<select name="decision" required><option value="">Select decision</option>'+['Legal','Miss','No attempt',...(r.shot==='Break'?[]:['Safety']),'Scratch','Other foul','Scratch and respot 9','Foul and respot 9'].map(k=>'<option>'+k+'</option>').join('')+'</select></label><p>Legal confirms a clean pot and no scratch. Choose a respot only on referee instructions. Cancel to leave unresolved.</p><div class="row"><button value="cancel" formnovalidate>Cancel</button><button value="save" class="primary">Save ruling</button></div></form>'
     box.onclose=()=>{
       const f=new FormData(box.querySelector('form'))
       if(box.returnValue==='save')act('review',{index:r.event_index,capture_id:r.review_id,decision:f.get('decision'),player:Number(f.get('player')),pots:f.getAll('pot').map(Number)})
       box.remove()
     }
     box.showModal()
     return
   }
   if(d.replay){
    const r=match.shots[Number(d.replay)-1]
    frames=r.clip_times;currentClip=clipURL(match,r,'')
    $('seek').max=frames.length-1;$('clipTitle').textContent='Shot '+r.number+' · '+r.player
    $('paths').innerHTML=Object.entries(r.paths||{}).map(([ball,path])=>{
      const line=path.map(([,x,y])=>[x*768,y*432].join(',')).join(' ')
      return '<polyline fill="none" stroke="'+(ball==='cue_ball'?'white':'#56e2c2')+'" stroke-width="3" points="'+esc(line)+'"><title>'+esc(ball)+'</title></polyline>'
    }).join('')
    $('paths').hidden=!$('paths').children.length
    $('replayDialog').showModal();seek(0);play()
   }
   if(d.review!=null||d.safety!=null)act('review',{index:Number(d.review??d.safety),decision:d.safety!=null?'Safety':'Accept'})
 })
 function render(m,archive){
   const flags=m.shots.filter(r=>r.review)
   remaining.hidden=page!=='live'
   remaining.innerHTML='<div class="row spread"><div class="row"><small>On table</small><div class="balls">'+m.remaining.map(n=>'<span style="--ball:'+colors[n]+'">'+n+'</span>').join('')+'</div></div><button id="pendingCalls" '+(flags.length?'':'disabled')+'>'+flags.length+' awaiting review</button></div>'
   $('pendingCalls').onclick=()=>{
    const r=flags.find(x=>x.actionable)||flags[0],el=$('log').querySelector('[data-shot="'+r.number+'"]')
    if(el){el.open=true;el.scrollIntoView({block:'center'})}
   }
   $('corrections').innerHTML=m.edits.length?table(m.edits.map(a=>{let old={};try{old=JSON.parse(a.event)}catch{}return {...a,original:old.kind||'Turn',balls:old.pots?.join(', ')}}),Object.entries({at:'Time',number:'Shot',action:'Action',original:'Previous decision',balls:'Pots'})):'<p>No corrections yet.</p>'
 }
 function update(s){
   if(!page)return
   const v=s.metrics
   if(diagSource&&!s.running&&s.status==='Angle check complete'&&v){
    checked=diagSource;lastCheck=v;diagSource=''
   }
   if(!s.running&&s.status?.startsWith('Capture error'))diagSource=''
   const check=s.running&&diagSource?v:lastCheck
   $('checkStatus').textContent=s.status+' · '+(check?.view||'Waiting for the angle check')
   $('checkCounts').textContent=check?[check.frames+' frames',check.top+' overhead',check.side+' side',check.unknown+' unclear',check.six_pockets+' with six pockets',check.cue+' with cue ball',(check.balls||0)+' numbered balls in latest analysis'].join('  /  '):'Test the selected source to measure coverage. The test does not score shots.'
   $('probe').disabled=s.running||manual()
   $('endProbe').hidden=!s.running||!diagSource
   $('sampleFrame').hidden=!check
   if(check&&s.running&&diagSource&&$('sampleFrame').dataset.frame!==String(s.seconds)){
     $('sampleFrame').dataset.frame=s.seconds;$('sampleFrame').src='/desk/image/frame?t='+Date.now()
   }
   const candidate=checked===sourceId()?lastCheck?.calibration:null
   $('usePockets').disabled=!candidate
   $('calMessage').textContent=points&&calSource===sourceId()?'Using saved pocket locations.':candidate?'Six stable pockets detected.':'Automatic calibration. For a fixed map, run the check on a clear overhead view.'
   $('diagram').innerHTML='<svg viewBox="0 0 400 225"><rect x="8" y="8" width="384" height="209" rx="12" fill="#11473f" stroke="#537574" stroke-width="6"/>'+(candidate||points||[]).map(([x,y])=>'<circle cx="'+(x*400)+'" cy="'+(y*400)+'" r="8" fill="#061619" stroke="#63ffdb" stroke-width="2"/>').join('')+'</svg>'
   $('monitor').textContent=[s.status,v?.device||'Local inference',v?[v.model,'Source '+v.capture_fps,'Inference '+v.inference_fps,'Tracking '+v.tracking_fps,'Target '+v.target+' FPS',v.fallback?'Side feed unavailable':v.skew_ms!=null?'Skew '+v.skew_ms+' ms':''].filter(Boolean).join(' · '):'FPS pending',v?.view||'',s.running?(v?.ready?'Ball tracking enabled':'Ball tracking paused'):'Feed inactive',v?'Pockets '+(v.pockets||0)+'/6':'',v?'Numbered balls '+(v.balls||0):''].filter(Boolean).join('    /    ')
   if(page==='history'&&lastHistory!==JSON.stringify(s.history)){lastHistory=JSON.stringify(s.history);reports(s)}
   if(page==='setup'&&$('tool').contains(note)&&!s.running){show('setup');return}
   if(page==='setup'){
     $('forward').disabled=s.running||starting
     $('previous').disabled=s.running||step===0
     $('progress').querySelectorAll('button').forEach((b,i)=>b.disabled=s.running||i>unlocked)
   }
   if(page==='setup'&&step===4)$('scan').disabled=s.running
   if(page==='setup'&&step===0&&$('checkView'))$('checkView').hidden=true
   if(page==='setup'&&step===4&&s.running)$('warning').textContent='Scanning jerseys…'
   else if($('warning').textContent==='Scanning jerseys…')$('warning').textContent=''
 }
 deskGuide={payload,start:beginMatch,shotTools,render,update}
 prev=''
 if(deskState.match){match=deskState.match;render(match,!!$('history').value)}
 show(deskState.match||deskState.running?'live':'setup')
}
openGuide().catch(e=>error(e.message))
