// Waiting camera calls. Nothing here is public until the operator confirms or corrects it.
let deskQueue=[],draft=null,calling=false,shownAt=0,padAt=0,padSeen='',form={mode:'add'}
// A second tap right after a decision was meant for what was on screen before.
const TOO_SOON=500
const FOUL_KINDS=['Wrong first ball','No contact','No rail','Illegal break','Other foul']
const SHORT=['Wrong ball','No contact','No rail','Bad break','Other']
const saveLabel=(kind,pots)=>isFoul(kind)?'Save foul: '+kind.toLowerCase()+(nineBack(kind,pots)?', 9 goes back':''):kind==='Auto'?'Save. The desk works out the foul':kind!=='Legal'?'Save '+kind.toLowerCase():pots.size?'Save pot '+[...pots].sort().join(', '):'Save as a miss'
// SBA 1.2 rules, a choice at setup for singles. Without a potted ball the operator has to say what the shot was.
const SBA='SBA-1.2',NO_POT=['Miss','Safety','No attempt']
const sbaRules=()=>match?.profile===SBA
const isFoul=kind=>kind==='Scratch'||FOUL_KINDS.includes(kind)
const nineBack=(kind,pots)=>sbaRules()&&isFoul(kind)&&pots.has(9)
function fits(kind,pots,breaking){
 if(!sbaRules()||!kind||isFoul(kind))return kind
 if(pots.size)return 'Legal'
 return NO_POT.includes(kind)&&!(breaking&&kind==='Safety')?kind:null
}
// The result of a shot. The kinds of foul open in a second row.
function kindButtons(kind,open,push,guess,pots,breaking){
 const button=(k,name,on)=>'<button data-kind="'+k+'" aria-pressed="'+!!on+'" class="'+(on?'chosen':'')+'">'+name+'</button>'
 return '<div class="choices">'+(sbaRules()?pots.size?button('Legal','No foul',kind==='Legal'&&!open):NO_POT.filter(k=>!(breaking&&k==='Safety')).map(k=>button(k,k,kind===k&&!open)).join(''):(guess?'':button('Legal','No foul',kind==='Legal'&&!open))+button('Safety','Safety',kind==='Safety'&&!open))+(push||kind==='Push-out'?button('Push-out','Push-out',kind==='Push-out'&&!open):'')+button('Scratch','Scratch',kind==='Scratch'&&!open)+button('Foul',guess?'Another foul…':'Foul…',open||FOUL_KINDS.includes(kind))+'</div>'
 +(open?'<div class="choices fouls top">'+FOUL_KINDS.map((k,i)=>button(k,SHORT[i],kind===k)).join('')+'</div>':'')
}
function pickKind(state,k){
 state.open=k==='Foul'||FOUL_KINDS.includes(k)
 if(k==='Foul'){if(!FOUL_KINDS.includes(state.kind))state.kind=null}else state.kind=k
}
const ballButtons=(chosen,list)=>list.map(n=>'<button data-ball="'+n+'" aria-label="Ball '+n+' potted" aria-pressed="'+chosen.has(n)+'" class="'+(chosen.has(n)?'chosen':'')+'" style="--ball:'+colors[n]+'">'+n+'</button>').join('')
const clockText=t=>t==null?'':Math.floor(t/60)+':'+String(Math.floor(t%60)).padStart(2,'0')
const rowKind=row=>row.foul||(['Safety','Push-out'].includes(row.result)?row.result:sbaRules()&&row.result==='Miss'?'Miss':sbaRules()&&row.result==='Legal no pocket'?'No attempt':'Legal')
const onBreak=q=>q.row?q.row.shot==='Break':match.breaking
const callPots=q=>q.row?String(q.row.balls||'').split(', ').filter(Boolean).map(Number):Object.keys(q.entries).filter(k=>k[0]>0).map(k=>Number(k[0]))
const callSig=q=>JSON.stringify([q.row,q.entries,q.asks])
// answers holds one entry per question: null until the operator answers it.
function newDraft(q){
 const player=q.row?match.players.findIndex(p=>p.id===q.row.id):-1,open=new Set(q.asks.flatMap(a=>a.balls))
 return {id:q.id,sig:callSig(q),pots:new Set(callPots(q).filter(n=>!open.has(n))),player:player<0?match.current:player,touched:false,picks:{},asked:q.asks.map(a=>a.text),answers:q.asks.map(()=>null),scratch:false,kind:null,open:false}
}
// The camera learned more about a call the operator had already touched. Show that too, and keep what the operator said.
function renewDraft(q){
 const old=draft
 draft=Object.assign(newDraft(q),{player:old.player,kind:old.kind,open:old.open,scratch:old.scratch,touched:true,picks:old.picks})
 q.asks.forEach((a,i)=>{
  const j=old.answers[old.asked.indexOf(a.text)]
  if(j==null)return
  draft.answers[i]=j;(a.options[j]?.pots||[]).forEach(n=>draft.pots.add(n))
 })
 const open=new Set(q.asks.flatMap((a,i)=>draft.answers[i]===null?a.balls:[]))
 Object.entries(old.picks).forEach(([n,on])=>{n=Number(n);if(!open.has(n)&&match.remaining.includes(n))on?draft.pots.add(n):draft.pots.delete(n)})
}
const unanswered=()=>draft.answers.includes(null)
const guessed=q=>draft.scratch||draft.kind||draft.open?'':q.foul_guess
const callKind=q=>draft.open&&!draft.kind?null:fits(draft.kind??(draft.scratch?'Scratch':q.foul_guess?null:q.row&&!q.needs_result?rowKind(q.row):'Legal'),draft.pots,onBreak(q))
function answer(i,j){
 const ask=deskQueue[0].asks[i],option=ask.options[j]
 ask.balls.forEach(n=>{draft.pots.delete(n);delete draft.picks[n]});option.pots.forEach(n=>draft.pots.add(n))
 if('scratch' in option)draft.scratch=option.scratch
 draft.answers[i]=j;draft.touched=true;renderCalls(deskState,false)
}
const LIGHT={dim:'The light is too dim',bright:'The light is too bright',colour:'The light has a different colour than the camera learned, so it is hard',unclear:'The stripe is not clear enough'}
function cameraNotices(s){
 const v=s.running&&s.metrics
 if(!v)return []
 if(v.lost==='lost')return ['<b>The camera is not connected.</b> The desk keeps trying to reach it. Check the cable, and score by hand until it is back.']
 if(v.fallback)return ['<b>The player camera is not connected.</b> The table camera still follows the balls. The desk keeps trying, and turn order names the shooter.',...cameraNotices({...s,metrics:{...v,fallback:false}})]
 if(v.lost)return ['<b>The camera is back.</b> The desk is checking that it shows the same table. Score by hand until this message is gone.']
 return [v.away?.[1]&&s.seconds-v.away[1]<120&&'<b>The camera was away from '+clockText(v.away[0])+' to '+clockText(v.away[1])+'.</b> Add any shot it missed.',
  v.slow&&'<b>Camera calls are paused.</b> This computer looks at the table fewer than 5 times a second, so it would miss shots. Score by hand. Closing other programs may help. Or press <b>Change source</b> to check a lighter setting.',
  !v.slow&&v.yellow_doubt&&'<b>'+LIGHT[v.yellow_doubt]+' to tell the 1 from the 9.</b> The camera will ask you when one of them is potted.'].filter(Boolean)
}
// The right side shows one thing: a camera call, or the pad for a shot by hand.
function renderSide(archive){
 const m=archive?null:match,over=m&&m.winner!=null,q=deskQueue[0]
 const pad=!!m&&!over&&(!q||form.mode!=='add'||padUsed())
 const show=(id,on)=>{
  const box=$(id);if(box.hidden!==on)return
  box.hidden=!on
  if(on){box.classList.add('fresh');setTimeout(()=>box.classList.remove('fresh'),TOO_SOON);if(id==='calls')shownAt=Date.now();else padAt=Date.now()}
 }
 show('calls',!!q&&!pad);show('entry',pad)
 const empty=archive||pad||q?'':over?'<h2>'+esc(sideName(m,m.winner))+' wins '+m.score.join(' – ')+'</h2><p>The match is saved. Undo still works if the last shot was wrong.</p><button data-go="details">See match details</button>':'<h2>No match yet</h2><p>Choose the camera, the players and the race first.</p><button class="primary" data-go="setup">Open match setup</button>'
 const box=$('emptySide');box.hidden=!empty;if(box.dataset.now!==empty){box.dataset.now=empty;box.innerHTML=empty}
 if(!match)$('board').hidden=$('controls').hidden=$('recentBox').hidden=true
 fitRecent()
 const nav=document.querySelector('[data-page=live]'),name='Live match'+(deskQueue.length&&deskGuide.page()!=='live'?' · '+deskQueue.length:'')
 if(nav&&nav.textContent!==name)nav.textContent=name
}
function renderCalls(s,archive){
 const box=$('calls');deskQueue=archive||!s.match?[]:s.queue||[]
 const q=deskQueue[0]
 if(!q)draft=null
 else if(draft?.id!==q.id){draft=newDraft(q);shownAt=Date.now();box.classList.add('fresh');setTimeout(()=>box.classList.remove('fresh'),TOO_SOON)}
 else if(draft.sig!==callSig(q))draft.touched?renewDraft(q):draft=newDraft(q)
 const alarms=archive||!s.match?[]:Object.entries(s.seen_again||{}),clashes=archive?[]:s.match?.conflicts||[],notices=archive||!s.match?[]:cameraNotices(s)
 renderSide(archive)
 const waits=q&&!$('entry').hidden&&!(form.mode==='correct'&&form.id===q.id)
 let ui=(waits?'<p class="warn callNote" role="status"><b>A camera call is waiting.</b> Finish this shot first, or <button data-drop>Show the call</button></p>':'')+notices.map(n=>'<p class="warn callNote" role="status">'+n+'</p>').join('')
 ui+=alarms.map(([n,t])=>{
  const r=s.match.shots.filter(r=>r.rack===s.match.rack&&String(r.balls||'').split(', ').includes(n)).at(-1)
  return '<p class="warn callNote" role="alert"><b>The '+n+'-ball was called potted, but the camera still sees it on the table</b> ('+clockText(t)+'). '+(r?'<button data-edit="'+r.event_index+'">Edit shot '+r.number+'</button> ':'It is in a waiting call. ')+'<button data-dismiss="'+n+'">It is down</button></p>'
 }).join('')
 ui+=clashes.map(n=>'<p class="warn callNote"><b>Shot '+n+' claims a ball that an earlier shot already took.</b> <button data-edit="'+s.match.shots[n-1].event_index+'">Edit shot '+n+'</button></p>').join('')
 if($('notices').dataset.now!==ui){$('notices').dataset.now=ui;$('notices').innerHTML=ui}
 const sig=JSON.stringify([deskQueue,draft&&[[...draft.pots],draft.player,draft.touched,draft.answers,draft.kind,draft.open],calling,s.match?.push])
 if(box.dataset.sig===sig)return
 box.dataset.sig=sig;ui=''
 if(q){
  const r=q.row,busy=calling?' disabled':'',open=q.pending,asking=q.asks.length>0,guess=guessed(q)
  ui+='<div class="row spread"><h2>Camera call'+(deskQueue.length>1?' · 1 of '+deskQueue.length:'')+'</h2><small>'+(open?(q.live?'Shot in progress':'Shot was interrupted'):'Not public yet')+' · '+clockText(q.time)+(q.origin?' · '+esc(q.origin):'')+'</small></div>'
  if(asking){
   ui+='<p class="callResult"><b>'+(unanswered()?'The camera needs your answer':'Check the balls and shooter, then save')+'</b></p>'
   ui+=q.asks.map((a,i)=>'<div class="ask"><p class="warn"><b>'+esc(a.text)+'</b></p><div class="row">'+a.options.map((o,j)=>'<button data-ask="'+i+'" data-option="'+j+'" aria-pressed="'+(draft.answers[i]===j)+'" class="grow'+(draft.answers[i]===j?' chosen':'')+'"'+busy+'>'+esc(o.label)+'</button>').join('')+'</div></div>').join('')
  }else ui+='<p class="callResult"><b>'+esc(q.needs_result?r.player+' · No ball went down':r?r.player+' · '+r.result+(r.balls?' · '+r.balls:''):Object.keys(q.entries).length?'Seen entering a pocket: '+Object.keys(q.entries).map(k=>k.replace('_ball','').replace('cue','cue ball')).join(', '):'No result yet')+'</b>'+(r?'<br>Score becomes '+esc(r.score_after)+' · Next '+esc(r.next_player):'')+'</p>'
  if(q.needs_result&&!draft.touched)ui+='<p class="warn">Choose what the shot was.</p>'
  if(q.fallback)ui+='<p class="warn">The player camera was away during this shot. Check the shooter.</p>'
  if(q.repeat)ui+='<p class="warn"><b>This moment of the recording was already decided as shot '+q.repeat+'.</b> Reject it unless that was a different shot.</p>'
  if(q.error)ui+='<p class="warn">'+esc(q.error)+'</p>'
  if(q.seen_again.length)ui+='<p class="warn">Still visible on the table: '+q.seen_again.join(', ')+'. Check before confirming.</p>'
  if(guess)ui+='<p class="warn">Possible foul: '+esc(guess)+'. The camera cannot be sure. You decide.</p>'
  if(q.shirt_of)ui+='<p class="warn"><b>The shirt looked like '+esc(q.shirt_of)+'’s.</b> Turn order says '+esc(r.player)+'. Check the shooter.</p>'
  const check=(r?.review||'').split(', ').filter(x=>x&&!(q.shirt_of&&x==='turn order')).join(', ')
  if(!guess&&check&&!asking)ui+='<p class="warn">Check: '+esc(check)+'</p>'
  ui+='<div class="row top"><span>Potted</span><div class="balls" id="callBalls">'+ballButtons(draft.pots,s.match.remaining)+'</div></div>'
  ui+='<div class="row top"><span>Shooter</span>'+s.match.players.map((p,i)=>'<button data-shooter="'+i+'" aria-pressed="'+(draft.player===i)+'" class="'+(draft.player===i?'chosen':'')+'">'+esc(p.name)+'</button>').join('')+'</div><div class="top">'+kindButtons(callKind(q),draft.open,s.match.push,guess,draft.pots,onBreak(q))+'</div><div class="row top" id="callActions">'
  if(unanswered())ui+='<button class="grow" disabled>Answer first</button>'
  else if(draft.open&&!draft.kind)ui+='<button class="grow" disabled>Choose the foul</button>'
  else if(!guess&&!callKind(q))ui+='<button class="grow" disabled>Choose the result</button>'
  else if((draft.touched||open)&&!guess)ui+='<button class="primary grow" data-call="save"'+busy+'>'+saveLabel(callKind(q),draft.pots)+(draft.touched?' <kbd>Enter</kbd>':'')+'</button>'
  else if(guess)ui+='<button class="primary grow" data-call="foul"'+busy+'>Foul: '+esc(guess.toLowerCase())+' <kbd>F</kbd></button><button class="primary grow" data-call="clean"'+busy+'>No foul <kbd>N</kbd></button>'
  else if(!q.error)ui+='<button class="primary grow" data-call="confirm"'+busy+'>Confirm'+(q.nine_back?', 9 goes back':'')+' <kbd>Enter</kbd></button>'
  ui+='<button data-call="correct"'+busy+'>Details <kbd>E</kbd></button><button data-call="reject"'+busy+'>Reject <kbd>X</kbd></button>'
  if(r?.clip&&r.clip_times?.length&&deskGuide)ui+='<button data-call="replay">Replay <kbd>R</kbd></button>'
  ui+='</div>'
  if(deskQueue.length>1)ui+='<p class="top"><small>Then: '+deskQueue.slice(1,5).map(x=>esc(x.asks.length?'Needs an answer':x.row?x.row.player+' '+x.row.result+(x.row.balls?' '+x.row.balls:''):'Unfinished shot')).join(' / ')+(deskQueue.length>5?' / …':'')+'</small></p>'
 }
 box.innerHTML=ui
}
async function decide(what){
 const q=deskQueue[0]
 if(!q||!draft||calling)return
 if(what==='replay')return deskGuide?.replay(q.row,'Camera call')
 if(what==='correct')return openForm({mode:'correct',id:q.id,title:'Correct the camera call',kind:callKind(q)||'Legal'},{...q.row,balls:[...draft.pots].join(', ')},draft.player)
 if(what!=='reject'&&(unanswered()||draft.open&&!draft.kind))return
 const guess=guessed(q)
 if(what!=='reject'&&!guess&&!callKind(q))return
 calling=true;renderCalls(deskState,false)
 try{
  if(what==='save'){
   await act('shot',{resolve:q.id,open:!!q.pending,kind:callKind(q)||'Legal',pots:[...draft.pots],player:draft.player,respot:nineBack(callKind(q),draft.pots)})
  }else if(what==='reject')await act('reject',{id:q.id})
  else if(what==='confirm'&&!q.foul_guess&&!q.pending&&!draft.touched)await act('confirm',{id:q.id,respot:!!q.nine_back})
  else if(guess&&draft.touched&&(what==='foul'||what==='clean'))await act('shot',{resolve:q.id,kind:what==='foul'?guess:'Legal',pots:[...draft.pots],player:draft.player})
  else if(guess&&(what==='foul'||what==='clean'))await act('confirm',{id:q.id,foul:what==='foul'})
 }finally{calling=false;if(deskState)renderCalls(deskState,!!$('history').value)}
}
function toggleCallBall(n){
 if(!draft||!match.remaining.includes(n))return
 draft.pots.has(n)?draft.pots.delete(n):draft.pots.add(n);draft.picks[n]=draft.pots.has(n)
 deskQueue[0].asks.forEach((a,i)=>{if(a.balls.includes(n)&&draft.answers[i]===null)draft.answers[i]=-1})
 draft.touched=true;renderCalls(deskState,false)
}
// The pad adds a shot by hand, corrects a waiting call, or edits any earlier shot.
const padUsed=()=>!!(selected.size||form.kind||form.open||$('first').value||$('rails').value!==''||$('shooter').value!=='')
const padBreak=()=>form.mode==='edit'?match.shots.find(r=>r.event_index===form.index)?.shot==='Break':form.mode==='correct'&&deskQueue[0]?.id===form.id?onBreak(deskQueue[0]):match.breaking
const padKind=()=>form.open&&!form.kind?null:sbaRules()?fits(form.kind||'Legal',selected,padBreak()):form.kind||(match.push_pending&&form.mode==='add'?'Push-out':form.mode==='add'&&($('first').value||$('rails').value!=='')?'Auto':'Legal')
function openForm(next,row,player){
 deskGuide?.show('live');form={open:false,...next};form.kind=next.kind||(row.result?rowKind(row):'Legal');form.open=FOUL_KINDS.includes(form.kind)
 selected.clear();String(row.balls||'').split(', ').filter(Boolean).forEach(n=>selected.add(Number(n)))
 padOptions();$('first').value=padBalls().includes(Number(row.first))?row.first:'';$('rails').value=typeof row.rails==='number'?row.rails:''
 $('shooter').value=player>=0?player:'';padUI();renderCalls(deskState,false)
 if(!matchMedia('(min-width:1000px) and (min-height:700px)').matches)$('entry').scrollIntoView({block:'center'})
}
function closeForm(){resetPad();renderCalls(deskState,false)}
function resetPad(){
 form={mode:'add',kind:null,open:false};selected.clear();$('rails').value='';$('first').value='';$('shooter').value='';$('more').open=false;padOptions();padUI()
}
const padBalls=()=>form.mode==='edit'?[1,2,3,4,5,6,7,8,9]:match.remaining
function padOptions(){
 $('first').innerHTML=opt('','Unknown')+padBalls().map(n=>opt(n,n)).join('')
 $('shooter').innerHTML=opt('','By turn or jersey')+match.players.map((p,i)=>opt(i,p.name)).join('')
}
// Called for every change of the match. Half-entered work stays unless the ledger itself changed.
function padFor(m){
 const now=JSON.stringify([m.key,m.current,m.remaining,m.push_pending,m.choice,m.shots.length,m.edits.length])
 if(now!==padSeen){padSeen=now;padAt=Date.now();match=m;resetPad()}
}
function padUI(){
 const add=form.mode==='add',row=form.mode==='edit'?match.shots.find(r=>r.event_index===form.index):null,kind=padKind(),by=$('shooter').value===''?match.current:Number($('shooter').value)
 $('entryTitle').textContent=add?'Record a shot by hand':form.title
 const note=add?(canPlay(match)&&match.phase!=='break'?'Scoring starts when the triangle lifts, or press Start now.':''):form.mode==='edit'?(row?.review?'Check: '+row.review+'. ':'')+'Later scores are worked out again after you save.':'Saving makes this result public.'
 $('entryNote').textContent=note;$('entryNote').hidden=!note
 $('pots').innerHTML=padBalls().map(n=>'<button data-pot="'+n+'" aria-label="Pocket '+n+'" aria-pressed="'+selected.has(n)+'" class="'+(selected.has(n)?'chosen':'')+'" style="--ball:'+colors[n]+'">'+n+'</button>').join('')
 $('padShooter').innerHTML=match.players.map((p,i)=>'<button data-by="'+i+'" aria-pressed="'+(i===by)+'" class="'+(i===by?'chosen':'')+'">'+esc(p.name)+'</button>').join('')
 $('padKinds').innerHTML=kindButtons(kind,form.open,match.push,'',selected,padBreak())
 $('addShot').disabled=!kind;$('addShot').textContent=kind?saveLabel(kind,selected):form.open?'Choose the foul':'Choose the result'
 $('cancelForm').hidden=add&&!padUsed();$('cancelForm').textContent=add?'Clear':'Cancel'
 $('removeShot').hidden=!row;$('acceptShot').hidden=!row?.review;$('replayShot').hidden=!row?.clip_times?.length
 $('padTools').hidden=!row
}
let saving=false
async function recordShot(){
 if(saving||Date.now()-padAt<TOO_SOON||!padKind())return
 const facts={respot:nineBack(padKind(),selected),kind:padKind(),pots:[...selected],first:Number($('first').value)||null,rails:$('rails').value===''?null:Number($('rails').value),player:$('shooter').value===''?null:Number($('shooter').value)}
 saving=true
 try{
  const ok=form.mode==='edit'?await act('edit',{...facts,index:form.index}):await act('shot',{...facts,resolve:form.mode==='correct'?form.id:null})
  if(ok){closeForm();refresh()}
 }finally{saving=false;padAt=Date.now()}
}
async function acceptShot(){if(await act('review',{index:form.index,decision:'Accept'})){closeForm();refresh()}}
function editShot(index){
 const r=match.shots.find(r=>r.event_index===index)
 if(r)openForm({mode:'edit',index,title:'Shot '+r.number+' · '+r.player+' · '+r.result},r,match.players.findIndex(p=>p.id===r.id))
}
// The last shots under the picture. As many as fit, newest first. One tap opens a shot to correct it.
function recentShots(m,archive){
 $('recentBox').hidden=archive||!m.shots.length
 $('recent').innerHTML=m.shots.slice(-14).reverse().map(r=>'<button'+(r.event_index==null||r.capture_id?' disabled':' data-edit="'+r.event_index+'"')+' class="'+(r.review?'warn':'')+'"><small>#'+r.number+' '+esc(r.player)+'</small>'+esc(r.result)+(r.balls?' · '+esc(r.balls):'')+'</button>').join('')
 const check=m.shots.filter(r=>r.review&&r.event_index!=null&&!r.capture_id)
 $('toCheck').hidden=!check.length;$('toCheck').textContent=check.length+' to check';$('toCheck').onclick=()=>editShot(check.at(-1).event_index)
}
function fitRecent(){
 const all=[...$('recent').children];for(const b of all)b.hidden=false
 const top=all[0]?.offsetTop;for(const b of all)b.hidden=b.offsetTop!==top
}
addEventListener('resize',fitRecent)
async function removeShot(b){
 if(!b.dataset.sure){b.dataset.sure=1;b.textContent='Press again to remove';setTimeout(()=>{delete b.dataset.sure;b.textContent='Remove this shot'},4000);return}
 if(form.mode==='edit'&&await act('remove',{index:form.index})){closeForm();refresh()}
}
// Say what an operator action did to the public match.
let changeTimer
function showChange(op,was,now){
 const verb={confirm:'Call confirmed',shot:'Shot saved',edit:'Shot edited',remove:'Shot removed',undo:'Last action undone',reject:'Call rejected',review:'Shot reviewed'}[op]
 if(!verb||!was||!now||was.key!==now.key)return
 const parts=[verb+'.'],a=was.score.join('–'),b=now.score.join('–')
 parts.push(a===b?'Score stays '+b+'.':'Score '+a+' → '+b+'.')
 if(was.current!==now.current)parts.push('Now shooting: '+now.players[now.current].name+'.')
 const back=now.remaining.filter(n=>!was.remaining.includes(n)),down=was.remaining.filter(n=>!now.remaining.includes(n))
 if(a===b&&down.length)parts.push('Off the table: '+down.join(', ')+'.')
 if(a===b&&back.length)parts.push('Back on the table: '+back.join(', ')+'.')
 $('changed').textContent=parts.join(' ');$('changed').hidden=false
 clearTimeout(changeTimer);changeTimer=setTimeout(()=>$('changed').hidden=true,6000)
}
$('calls').addEventListener('click',e=>{
 e.stopPropagation() // the pad listens on the whole live desk
 const b=e.target.closest('button');if(!b||Date.now()-shownAt<TOO_SOON)return
 const d=b.dataset
 if(d.call)decide(d.call)
 else if(d.ask)answer(Number(d.ask),Number(d.option))
 else if(d.ball)toggleCallBall(Number(d.ball))
 else if(d.shooter){draft.player=Number(d.shooter);draft.touched=true;renderCalls(deskState,false)}
 else if(d.kind){pickKind(draft,d.kind);draft.touched=true;renderCalls(deskState,false)}
})
$('liveDesk').addEventListener('click',e=>{
 const b=e.target.closest('button');if(!b||b.closest('#calls'))return
 const d=b.dataset
 if(d.dismiss)act('dismiss',{ball:Number(d.dismiss)})
 else if(d.edit)editShot(Number(d.edit))
 else if('drop' in d)closeForm()
 else if(d.go)d.go==='setup'?$('newMatch').click():deskGuide.show(d.go)
 else if(d.pot||d.by||d.kind){
  if(d.pot){const n=Number(d.pot);selected.has(n)?selected.delete(n):selected.add(n)}
  else if(d.by)$('shooter').value=d.by
  else pickKind(form,d.kind)
  padUI();renderCalls(deskState,false)
 }
})
$('more').addEventListener('input',()=>{padUI();renderCalls(deskState,false)})
document.addEventListener('keydown',e=>{
 if(e.ctrlKey||e.altKey||e.metaKey||e.repeat||$('calls').hidden||!deskQueue.length||document.querySelector('dialog[open]'))return
 if(e.target.closest('input,select,textarea,[contenteditable]')||e.key==='Enter'&&e.target.closest('button,a,summary'))return
 if(Date.now()-shownAt<TOO_SOON)return // the call on screen just changed, so this key was meant for the last one
 const q=deskQueue[0],k=e.key.toLowerCase()
 const what={enter:q.foul_guess&&!draft.scratch?'':draft.touched||q.pending?'save':'confirm',e:'correct',x:'reject',r:'replay',f:'foul',n:'clean'}[k]
 if(/^[1-9]$/.test(k)){e.preventDefault();toggleCallBall(Number(k))}
 else if(what&&(what!=='replay'||q.row?.clip)&&!(k==='enter'&&q.pending&&!draft.touched)){e.preventDefault();decide(what)}
})
