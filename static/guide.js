// Match preparation is a draft until the last step. The active desk keeps polling throughout.
async function openGuide(){
 if(!deskState||!sourceReady)return setTimeout(()=>openGuide().catch(e=>error(e.message)),100)
 if(!deskState.guided)return
 const schema=await fetch('/desk/config').then(readJSON)
 const pages={setup:'Match setup',live:'Live match',details:'Match details',players:'Players',history:'Reports',models:'AI training',camera:'Cameras',cast:'Broadcast',settings:'Settings',access:'Access'}
 const steps=[
 ['Video source','Choose the table by its picture. Keep this page open if you use VDO.Ninja.'],
 ['Setup check','About 10 seconds. The desk checks the picture, the light and the speed of this computer.'],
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
 const fields=['model','fps','size','device','people','angles','confidence','jersey','stance','move_speed','still_speed','window_s','start_frames','settle_s','gone_frames','gone_s','pocket_radius','replay','rotation','accent']
 let page='',step=0,unlocked=0,locked=null,lastHistory='',checked='',points=null,calSource='',diagSource='',lastCheck=null,loading=false
 const read=(key,fallback)=>{try{return JSON.parse(localStorage.getItem('sharks.'+key))??fallback}catch{return fallback}}
 const write=(key,value)=>{try{localStorage.setItem('sharks.'+key,JSON.stringify(value))}catch{error('Cannot save settings in this browser')}}
 const root=document.createElement('div')
 root.id='guide'
 document.querySelector('main').insertBefore(root,toolbar)
 root.innerHTML='<nav id="sections">'+Object.entries(pages).map(([key,title])=>'<button data-page="'+key+'">'+title+'</button>').join('')+'</nav>'+
 '<div id="guided"><div id="context"></div><div class="guideGrid"><div id="progress"></div><div class="guideBody"><section id="focus"><small class="on" id="kicker"></small><h1 id="guideTitle"></h1><p id="intro"></p><div id="content"></div><p class="warn" role="alert" id="warning"></p><div id="guideFooter" class="row spread"><button id="previous">← Back</button><button id="forward" class="primary">Continue →</button></div></section><section id="tool"></section></div></div></div>'
 $('workspace').insertAdjacentHTML('afterend','<article id="monitor"></article><details id="audit"><summary>Operator correction history</summary><div id="corrections"></div><div class="row top"><button id="showRecord">Show who decided every shot</button></div><div id="decisions"></div></details>')

 $('workspace').insertAdjacentHTML('beforebegin','<article id="remaining" hidden></article>')
 const remaining=$('remaining')
 $('monitor').hidden=$('audit').hidden=true
 const make=(id,html='')=>{const node=document.createElement('div');node.id=id;node.innerHTML=html;return node}
 const card=make('draftSource','<div class="two"><label>Venue<input id="venue" maxlength="80" placeholder="Venue name"></label><label>Table<input id="tableName" maxlength="40" placeholder="Table number"></label></div>')
 const rosterBlock=make('identity'), detect=make('detect'),rules=make('rules')
 const form=Array.from(source.children),start=$('start'),bank=make('guideBank')
 bank.hidden=true;root.append(bank)
 bank.append(card,detect,rosterBlock,rules,start,$('resume'))
 // Keep the original source and profile inputs so tab changes do not clear operator work.
 card.append($('mode').closest('.two'),$('linkBox'),make('picker','<div class="row spread"><b>Which picture is the table?</b><button id="findSources">Find cameras</button></div><p id="pickNote" role="status"></p><div id="pictures"></div>'),$('feeds'))
 detect.append($('scan').parentElement,$('scantext'),$('autoAssign').parentElement,$('autoAssign').parentElement.nextElementSibling||make('scanNote'),$('samples'),$('detected'))
 rosterBlock.append($('roster'))
 rules.append($('armLabel'),$('armNote'),$('opening').parentElement,$('ruleset').parentElement,$('race').parentElement)
 rules.insertAdjacentHTML('beforeend','<div class="readout" id="ruleText"><b>Winner breaks</b><p>Lowest ball first. On a dry break, four object balls must reach a rail. After a legal break a push-out is available. Fouls give ball in hand. Three consecutive fouls lose the rack. Respot the 9 on a foul or push-out.</p><p>Camera calls wait until you confirm them. Safeties and misses are separate.</p></div>')
 const oldSetupNotice=make('setupShortcut','<button class="primary" id="prepare">Open match setup</button>')
 source.replaceChildren(form[0],$('feedBusy'),oldSetupNotice)
 source.open=false
 const tuning=make('tuning','<div class="row spread"><b>Inference and tracking</b><button id="defaults">Recommended defaults</button></div><div class="fieldGrid" id="tuneFields"></div><p>Dual runs 960 and 1280. Auto checks for camera cuts on recordings and VDO.Ninja. Use switched for edited recordings and fixed for a dedicated top camera. Local clips keep up to 180 samples per shot.</p>')
 const settingsBox=make('presetBox','<h2>Venue and table presets</h2><p>Settings save automatically in this browser. Exports exclude viewer links, credentials, players and match history.</p><div class="two top"><label>Preset name<input id="presetName" placeholder="Main hall · Table 1" maxlength="80"></label><label>Saved presets<select id="presetList"></select></label></div><div class="row top"><button id="savePreset" class="primary">Save preset</button><button id="loadPreset">Load</button><button id="exportPreset">Export JSON</button><label class="fileButton">Import JSON<input type="file" id="importPreset" accept=".json,application/json"></label></div><p id="presetMessage" role="status"></p>')
 const graphics=make('graphics','<div class="fieldGrid" id="design"></div><div id="castPreview"></div>')
 const schemaField=k=>{
   const choice=schema.choices[k],spec=choice||schema.numbers[k]
   return '<label>'+esc(spec.at(-1))+(choice?'<select id="tune_'+k+'">'+choice[1].map(x=>opt(x,x==='dual'?'Dual · 960 + 1280':x==='640'?'640 · not recommended':x)).join('')+'</select>':'<input type="number" id="tune_'+k+'" min="'+spec[1]+'" max="'+spec[2]+'" step="'+spec[3]+'">')+'</label>'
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
 const isLive=()=>[1,3].includes($('mode').selectedIndex)
 const report=()=>checkFor(deskState,getSources(),isLive(),values())
 function sourceId(){return JSON.stringify([$('mode').value,$('src')?.value,$('extra')?.value,stream,$('offset')?.value])}
 const getSources=()=>$('mode').selectedIndex===3?['vdo']:[$('src')?.value,$('extra')?.value].filter(Boolean)
 function snapshot(){
   return {version:1,venue:controls.venue.value,table:controls.tableName.value,settings:values(),mode:$('mode').value,format:$('format').value,opening:$('opening').value,race:$('race').value,arm:$('arm').checked,automatic:$('autoAssign').checked,
    src:$('src')?.value,extra:$('extra')?.value,offset:$('offset')?.value,calibration:calSource===sourceId()&&$('mode').selectedIndex!==3?points:null,names:sourceNames(),
    labels:Object.fromEntries([...document.querySelectorAll('[data-switch]')].map(el=>[el.dataset.switch,el.checked]))}
 }
 function restore(data){
   if(data.version!==1||!data.settings)throw Error('Choose a Sharks preset version 1')
   if(![...$('mode').options].some(o=>o.value===data.mode)||![...$('format').options].some(o=>o.value===data.format)||![...$('opening').options].some(o=>o.value===data.opening))throw Error('Invalid source or format')
   if(data.calibration!=null&&(!Array.isArray(data.calibration)||data.calibration.length!==6||data.calibration.some(pair=>!Array.isArray(pair)||pair.length!==2||pair.some(v=>typeof v!=='number'||v<0||v>1))))throw Error('Invalid pocket map')
   applyTuning({...schema.defaults,...data.settings});loading=true
   for(const [id,name] of Object.entries(data.names||{}))if(typeof name==='string')nameSource(id,name.slice(0,40))
   shownSources=''
   try{
    controls.venue.value=String(data.venue||'').slice(0,80);controls.tableName.value=String(data.table||'').slice(0,40)
    $('mode').value=data.mode;$('format').value=data.format;$('opening').value=data.opening;$('race').value=Number.isInteger(Number(data.race))&&data.race>=1&&data.race<=25?data.race:13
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
 const diagnostics=make('diagnostics','<div class="row top"><button class="primary" id="probe">Start setup check</button><button id="endProbe">Stop check</button></div><p id="checkStatus" role="status"></p><div id="checkResult"></div><div class="row top"><button id="lighter" hidden></button><button id="byHand" hidden>Score by hand</button></div><img id="sampleFrame" alt="Diagnostic frame" hidden><div id="checkCounts" class="readout"></div>')
 const calibration=make('calibration','<div id="diagram"></div><div class="row top"><button id="usePockets">Use six detected pockets</button><button id="dynamicPockets">Use automatic calibration</button></div><p id="calMessage"></p>')
 const speed=make('performance','<b>Performance</b><div class="row top">'+[...schema.presets,{name:'Manual',note:'No camera calls. You record every shot.'}].map(p=>'<button data-preset="'+p.name+'">'+p.name+'</button>').join('')+'</div><p id="presetNote"></p>')
 const attach=make('attachBox'),resume=$('resume');resume.textContent='Continue the match with this source';resume.className='primary top';attach.append(resume)
 const confirmation=make('verification','<div id="reviewList"></div><label class="tick top"><input id="confirmed" type="checkbox">I confirm the player identities, jerseys and sides.</label>')
 const final=make('readiness'),arm=make('armSummary'),historyPage=make('reports'),directory=make('directoryEditor','<div class="row spread"><h2>Registered players</h2><button id="createProfile">Create or edit profiles</button></div><p>Choose a profile to see career statistics. Create and save new profiles in the match roster.</p>')
 const standby=make('blankStep','<div class="readout">Manual scoring selected. No camera checks are needed. Continue to the next step.</div>')
 const note=make('activeNote','<p>Capture is active. Stop the feed on Live match before starting a different match.</p><button id="toLive">Go to live match</button>')
 const visual=panel('labels').lastElementChild, library=panel('directory').lastElementChild, training=panel('training').lastElementChild
 const homes=new Map([visual,library,training].map(el=>[el,el.parentNode]))
 const keep=[card,speed,attach,detect,rosterBlock,rules,tuning,graphics,settingsBox,diagnostics,calibration,confirmation,final,arm,historyPage,directory,standby,note]
 bank.append(...keep)
 const playerRows=()=>[...$('roster').querySelectorAll('.person')].map(playerData)
 function playerSummary(players){
   return players.map((p,i)=>'<div class="lineup">'+(p.photo?'<img class="portrait" src="/desk/photo/'+encodeURIComponent(p.photo)+'" alt="">':'<b>'+['A1','B1','A2','B2'][i]+'</b>')+'<div><strong>'+esc(p.name||'Name required')+'</strong><p>'+esc(['Team '+'AB'[i%2],p.id||'New profile',p.kit,p.seen?'camera sees '+p.seen:'',p.identifier,p.team,p.nationality].filter(Boolean).join(' · '))+'</p></div></div>').join('')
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
   if(!src.length||src.length!==new Set(src).size)throw Error('Choose the picture that shows the table from above.')
   if($('mode').selectedIndex===3&&!stream)throw Error('Paste your viewer link and select Connect.')
   if($('mode').selectedIndex===1&&src.some(v=>!/^\d+$/.test(v)||Number(v)>32))throw Error('Use camera indexes 0 to 32.')
   if($('offset')&&!(Number($('offset').value)>=0&&Number($('offset').value)<86400))throw Error('Check the recording start time.')
 }
 function checkPassed(){
   if(manual())return
   const r=report()
   if(isLive()&&!r)throw Error(step===1?'Start the setup check first. It takes about 10 seconds.':'The source or the speed settings changed. Go back to Setup check and run it again.')
   if(r?.level==='red')throw Error('This source did not pass. Fix it and check again, or press Score by hand in Setup check.')
 }
 function choosePreset(name){
   if(name==='Manual')return byHand()
   for(const [k,v] of Object.entries(schema.presets.find(p=>p.name===name).settings))inputs[k].value=v
   remember();update(deskState)
 }
 function byHand(){
   if(page==='camera'&&deskState.match)return show('live')
   $('mode').value='Manual scoring';sourceUI();$('mode').dispatchEvent(new Event('change',{bubbles:true}))
   if(page==='setup')changeStep(step)
 }
 speed.onclick=e=>{if(e.target.dataset.preset)choosePreset(e.target.dataset.preset)}
 $('findSources').onclick=findSources
 $('pictures').onchange=e=>{
   const id=e.target.closest('.tile').dataset.source
   if(e.target.matches('input'))nameSource(id,e.target.value);else choose(id,e.target.value)
 }
 $('byHand').onclick=byHand
 $('lighter').onclick=()=>{choosePreset($('lighter').dataset.offer);$('probe').click()}
 function checkStep(){
   if(deskState.running)throw Error('Wait for the check to finish or stop capture.')
   if(step===0)checkSource()
   if([1,3].includes(step)||step>=9)checkPassed()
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
    case 1:target.append(speed,diagnostics);break
    case 2:target.append(calibration,diagnostics);break
    case 3:target.append(speed,tuning);break
    case 4:target.append(detect);break
    case 5:target.append(rosterBlock);break
    case 6:
      $('reviewList').innerHTML=playerSummary(playerRows());$('confirmed').checked=locked===JSON.stringify(playerRows());target.append(confirmation);break
    case 7:target.append(rules);openingUI();break
    case 8:visual.open=true;target.append(graphics,visual);designPreview();break
    case 9:
      final.innerHTML='<div class="readout"><b>'+esc($('mode').value)+' · '+esc($('format').value)+'</b><p>'+esc([controls.venue.value,controls.tableName.value].filter(Boolean).join(' · '))+'</p><p>'+ (manual()?'Operator scoring':esc(values().model)+' · '+values().fps+' FPS target · '+esc(values().device))+'</p><p>'+(manual()?'No camera required':report()?'Setup check: '+LEVEL[report().level][1].toLowerCase():'Setup check skipped')+' · '+(points&&calSource===sourceId()?'Six pockets calibrated':'Automatic pocket calibration')+'</p><p>'+esc($('ruleset').selectedOptions[0].text)+' · Race to '+esc($('race').value)+' · '+esc($('opening').value)+' · '+(isArmed()?'Triangle start':'Immediate start')+'</p></div>'+playerSummary(playerRows())
      target.append(final);break
    case 10:arm.innerHTML='<div class="readout"><b>'+esc(playerRows().map(p=>p.name).join('  /  '))+'</b><p>'+(isArmed()?'Show the entire triangle and hold the overhead view until it is removed.':'Scoring starts immediately.')+'</p><p>Current match history will be preserved.</p></div>';target.append(arm);break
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
   const live=name==='live',details=name==='details',wizard=name==='setup'
   document.body.classList.toggle('oneScreen',live);$('liveDesk').hidden=!live
   $('guided').hidden=live||details;$('workspace').hidden=toolbar.hidden=$('monitor').hidden=$('audit').hidden=!details
   $('strip').hidden=!live&&!details;$('remaining').hidden=!details||!deskState.match
   if(live&&$('history').value){$('history').value='';prev='';refresh()} // a saved match is read on Match details
   $('progress').hidden=!wizard;$('focus').hidden=!wizard;$('tool').hidden=wizard
   $('guided').classList.toggle('standalone',!wizard)
   for(const el of keep)if(el.parentNode!==bank)bank.append(el)
   for(const [el,home] of homes)if(el.parentNode!==home){home.append(el);el.open=false}
   $('tool').replaceChildren()
   if(!live&&!details&&!wizard)$('tool').innerHTML='<small class="on">Sharks Arena</small><h1>'+pages[name]+'</h1>'
   if(wizard){
     if(deskState.running&&!scanning&&!diagSource&&deskState.status!=='Checking the source'){
       $('focus').hidden=true;$('progress').hidden=true;$('tool').hidden=false;$('tool').append(note)
     }else coach()
   }
   if(name==='players'){library.open=true;$('tool').append(directory,library)}
   if(name==='models'){training.open=true;$('tool').append(training,speed,tuning);$('tool').insertAdjacentHTML('beforeend','<div class="readout"><b>Label review for training</b><p>Check ball boxes and shot proposals from a recording before they are exported. This never touches a match.</p><a class="panelLink" href="/sba/" target="_blank" rel="noopener">Open label review</a></div>')}
   if(name==='camera')$('tool').append(card,speed,diagnostics,attach,calibration)
   if(name==='cast'){visual.open=true;$('tool').append(graphics,visual);designPreview()}
   if(name==='history'){$('tool').append(historyPage);reports(deskState)}
   if(name==='settings')$('tool').append(settingsBox,speed,tuning,graphics)
   if(name==='access'){const box=make('accessBox');$('tool').append(box);accessPage(box)}
   update(deskState);renderCalls(deskState,!!$('history').value);window.scrollTo(0,0)
 }
 function reports(state){
   historyPage.innerHTML=state.history.map(h=>'<div class="report"><strong>'+esc(h.label)+'</strong><div class="row"><button data-report="'+esc(h.key)+'">View report</button>'+(h.open&&!h.current?'<button data-reopen="'+esc(h.key)+'">Continue this match</button>':'')+'<a href="/desk/excel/'+esc(h.key)+'">Excel</a></div></div>').join('')||'<p>No matches yet.</p>'
   if(state.damaged?.length)historyPage.insertAdjacentHTML('beforeend','<p class="warn top"><b>'+(state.damaged.length===1?'One match file is':state.damaged.length+' match files are')+' damaged and cannot be opened.</b> Your other matches are fine.</p>'+state.damaged.map(f=>'<div class="report"><span>'+esc(f.key.slice(0,8))+' · '+(f.copy?'Copy from '+esc(f.copy):'No copy found')+'</span>'+(f.copy?'<button data-restore="'+esc(f.key)+'">Restore from the copy</button>':'')+'</div>').join(''))
 }
 historyPage.onclick=async e=>{
   if(e.target.dataset.restore)await act('restore',{id:e.target.dataset.restore})
   else if(e.target.dataset.reopen){if(await act('reopen',{id:e.target.dataset.reopen})){$('history').value='';await refresh();show('live')}}
   else if(e.target.dataset.report){$('history').value=e.target.dataset.report;$('history').onchange();show('details')}}
 function newSetup(){
   if(!deskState.running){unlocked=step=0;locked=null;scanKey='';$('history').value='';refresh()}
   show('setup')
 }
 $('history').addEventListener('change',()=>{$('decisions').replaceChildren();show('details')})
 $('showRecord').onclick=decisionRecord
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
    if(await act('start',{...data,confirmed:true})){
      step=unlocked=0;locked=null;scanKey='';show('live')
    }
   }finally{$('forward').disabled=false}
 }
 function payload(){return {names:sourceNames(),settings:values(),venue:controls.venue.value,table:controls.tableName.value,calibration:calSource===sourceId()?points:null}}
 $('probe').onclick=async()=>{
   try{checkSource();if(manual())throw Error('Choose a camera or recording in Match setup.')
     const id=sourceId();checked='';lastCheck=null;$('warning').textContent=''
     if(await launch('diagnostic'))diagSource=id
   }catch(e){error(e.message)}
 }
 $('resume').onclick=async()=>{if(await launch('resume'))show('live')}
 $('changeSource').onclick=async()=>{if(!deskState.running||await act('stop'))show('camera')}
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
  if(!archive&&!r.capture_id&&r.event_index!=null)ui+='<button data-edit="'+r.event_index+'">Edit</button>'
  if(!archive&&match.profile!=='SBA-1.2'&&!r.reviewed&&!r.capture_id&&r.event_index!=null){
   if(r.review)ui+='<button data-review="'+r.event_index+'">Accept call</button>'
   if(r.result==='Miss'&&r.shot!=='Break')ui+='<button data-safety="'+r.event_index+'">Mark safety</button>'
  }
  return '<div class="row gap">'+ui+'</div>'
 }
 $('log').addEventListener('click',e=>{
   const d=e.target.dataset
   if(d.replay)replay(match.shots[Number(d.replay)-1])
   if(d.edit!=null)editShot(Number(d.edit))
   if(d.review!=null||d.safety!=null)act('review',{index:Number(d.review??d.safety),decision:d.safety!=null?'Safety':'Accept'})
 })
 function replay(r,title){
    frames=r.clip_times;currentClip=clipURL(match,r,'')
    $('seek').max=frames.length-1;$('clipTitle').textContent=(title||'Shot '+r.number)+' · '+r.player
    $('paths').innerHTML=Object.entries(r.paths||{}).map(([ball,path])=>{
      const line=path.map(([,x,y])=>[x*768,y*432].join(',')).join(' ')
      return '<polyline fill="none" stroke="'+(ball==='cue_ball'?'white':'#56e2c2')+'" stroke-width="3" points="'+esc(line)+'"><title>'+esc(ball)+'</title></polyline>'
    }).join('')
    $('paths').hidden=!$('paths').children.length
    $('replayDialog').showModal();seek(0);play()
 }
 function render(m,archive){
   const flags=m.shots.filter(r=>r.review)
   remaining.hidden=page!=='details'
   remaining.innerHTML='<div class="row spread"><div class="row"><small>On table</small><div class="balls">'+m.remaining.map(n=>'<span style="--ball:'+colors[n]+'">'+n+'</span>').join('')+'</div></div><button id="pendingCalls" '+(flags.length?'':'disabled')+'>'+flags.length+' flagged shots</button></div>'
   $('pendingCalls').onclick=()=>{
    const r=flags.at(-1),el=$('log').querySelector('[data-shot="'+r.number+'"]')
    if(el){el.open=true;el.scrollIntoView({block:'center'})}
   }
   $('corrections').innerHTML=m.edits.length?table(m.edits.map(a=>{let old={};try{old=JSON.parse(a.event)}catch{}return {...a,original:old.kind||'Turn',balls:old.pots?.join(', ')}}),Object.entries({at:'Time',by:'By',number:'Shot',action:'Action',original:'Previous decision',balls:'Pots'})):'<p>No corrections yet.</p>'
 }
 function update(s){
   if(!page)return
   const v=s.metrics
   if(diagSource&&!s.running&&s.status==='Setup check complete'&&v){
    checked=diagSource;lastCheck=v;diagSource=''
   }
   if(!s.running&&/^(Capture error|Setup check stopped)/.test(s.status))diagSource=''
   const check=s.running&&diagSource?v:lastCheck
   const open=s.match&&s.match.winner==null&&!$('history').value,result=s.running?null:report()
   $('sourceKind').hidden=!s.running;$('sourceKind').textContent=s.source_kind||''
   $('changeSource').hidden=!open
   renderSources(s)
   const now=schema.presets.find(p=>Object.entries(p.settings).every(([k,v])=>inputs[k].value===v)),pick=manual()?'Manual':now?.name
   speed.querySelectorAll('button').forEach(b=>{b.classList.toggle('chosen',b.dataset.preset===pick);b.setAttribute('aria-pressed',b.dataset.preset===pick);b.disabled=s.running})
   $('presetNote').textContent=manual()?'No camera calls. You record every shot.':now?.note||'Your own settings. Only the named ones were tested.'
   const html=result?checkHTML(result):''
   if($('checkResult').dataset.html!==html){$('checkResult').dataset.html=html;$('checkResult').innerHTML=html}
   const offer=result?.offer&&result.offer!=='Manual'?result.offer:''
   $('lighter').hidden=!offer;$('lighter').dataset.offer=offer;$('lighter').textContent='Switch to '+offer+' and check again'
   $('byHand').hidden=!result||result.level==='green'
   attach.hidden=!open||manual();$('resume').disabled=!result||result.level==='red'
   $('checkStatus').textContent=s.running?s.status+(check?.view?' · '+check.view:''):result?'':'Not checked yet.'
   $('checkCounts').textContent=check?[check.frames+' frames',check.top+' overhead',check.side+' side',check.unknown+' unclear',check.six_pockets+' with six pockets',check.cue+' with cue ball',(check.balls||0)+' numbered balls in latest analysis',check.looks?check.looks+' looks a second'+(check.slow?'. Too slow for camera calls, which need 5':''):'',check.yellow_doubt?LIGHT[check.yellow_doubt]+' to tell the 1 from the 9':''].filter(Boolean).join('  /  '):'The check does not score shots.'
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
   $('monitor').textContent=[s.status,v?.device||'Local inference',v?v.fps+' / '+v.target+' FPS':'FPS pending',v?.inference_fps!=null?'Camera '+v.capture_fps+' / Detection '+v.inference_fps+' / Tracking '+v.tracking_fps:'',v?.fallback?'Player camera away':v?.skew_ms!=null?'Angles '+v.skew_ms+' ms apart':'',v?.view||'',s.running?(v?.lost?'Camera not ready':v?.slow?'Camera calls paused, too slow':v?.ready?'Ball tracking enabled':'Ball tracking paused'):'Feed inactive',v?'Pockets '+(v.pockets||0)+'/6':'',v?'Numbered balls '+(v.balls||0):''].filter(Boolean).join('    /    ')
   if(page==='history'&&lastHistory!==JSON.stringify([s.history,s.damaged])){lastHistory=JSON.stringify([s.history,s.damaged]);reports(s)}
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
 deskGuide={show,payload,start:beginMatch,shotTools,render,update,replay,page:()=>page}
 prev=''
 if(deskState.match){match=deskState.match;render(match,!!$('history').value)}
 show(deskState.match||deskState.running?'live':'setup')
}
openGuide().catch(e=>error(e.message))
