// Waiting camera calls. Nothing here is public until the operator confirms or corrects it.
let deskQueue=[],draft=null,calling=false,shownAt=0,form={mode:'add'}
const ballButtons=(chosen,list)=>list.map(n=>'<button data-ball="'+n+'" aria-label="Ball '+n+' potted" aria-pressed="'+chosen.has(n)+'" class="'+(chosen.has(n)?'chosen':'')+'" style="--ball:'+colors[n]+'">'+n+'</button>').join('')
const clockText=t=>t==null?'':Math.floor(t/60)+':'+String(Math.floor(t%60)).padStart(2,'0')
const rowKind=row=>row.foul||(['Safety','Push-out'].includes(row.result)?row.result:'Legal')
const callPots=q=>q.row?String(q.row.balls||'').split(', ').filter(Boolean).map(Number):Object.keys(q.entries).filter(k=>k[0]>0).map(k=>Number(k[0]))
const callSig=q=>JSON.stringify([q.row,q.entries,q.asks])
// answers holds one entry per question: null until the operator answers it.
function newDraft(q){
 const player=q.row?match.players.findIndex(p=>p.id===q.row.id):-1,open=new Set(q.asks.flatMap(a=>a.balls))
 return {id:q.id,sig:callSig(q),pots:new Set(callPots(q).filter(n=>!open.has(n))),player:player<0?match.current:player,touched:false,answers:q.asks.map(()=>null),scratch:false}
}
const unanswered=()=>draft.answers.includes(null)
function answer(i,j){
 const ask=deskQueue[0].asks[i],option=ask.options[j]
 ask.balls.forEach(n=>draft.pots.delete(n));option.pots.forEach(n=>draft.pots.add(n))
 if('scratch' in option)draft.scratch=option.scratch
 draft.answers[i]=j;draft.touched=true;renderCalls(deskState,false)
}
const LIGHT={dim:'The light is too dim',bright:'The light is too bright',colour:'The light has a different colour than the camera learned, so it is hard',unclear:'The stripe is not clear enough'}
function cameraNotices(s){
 const v=s.running&&s.metrics
 if(!v)return []
 if(v.lost==='lost')return ['<b>The camera is not connected.</b> The desk keeps trying to reach it. Check the cable, and score by hand until it is back.']
 if(v.lost)return ['<b>The camera is back.</b> The desk is checking that it shows the same table. Score by hand until this message is gone.']
 return [v.away?.[1]&&s.seconds-v.away[1]<120&&'<b>The camera was away from '+clockText(v.away[0])+' to '+clockText(v.away[1])+'.</b> Add any shot it missed.',
  v.slow&&'<b>Camera calls are paused.</b> This computer looks at the table fewer than 5 times a second, so it would miss shots. Score by hand. Closing other programs may help. Or press <b>Change source</b> to check a lighter setting.',
  !v.slow&&v.yellow_doubt&&'<b>'+LIGHT[v.yellow_doubt]+' to tell the 1 from the 9.</b> The camera will ask you when one of them is potted.'].filter(Boolean)
}
function renderCalls(s,archive){
 const box=$('calls');deskQueue=archive||!s.match?[]:s.queue||[]
 const q=deskQueue[0],live=!deskGuide||deskGuide.page()==='live'
 if(!q)draft=null
 else if(draft?.id!==q.id){draft=newDraft(q);shownAt=Date.now()}
 else if(!draft.touched&&draft.sig!==callSig(q))draft=newDraft(q)
 const alarms=archive||!s.match?[]:Object.entries(s.seen_again||{}),clashes=archive?[]:s.match?.conflicts||[],notices=archive||!s.match?[]:cameraNotices(s)
 box.hidden=!live||!(q||alarms.length||clashes.length||notices.length)
 const sig=JSON.stringify([deskQueue,alarms,clashes,notices,draft&&[[...draft.pots],draft.player,draft.touched,draft.answers],calling])
 if(box.dataset.sig===sig)return
 box.dataset.sig=sig
 let ui=notices.map(n=>'<p class="warn callNote" role="status">'+n+'</p>').join('')
 ui+=alarms.map(([n,t])=>{
  const r=s.match.shots.filter(r=>r.rack===s.match.rack&&String(r.balls||'').split(', ').includes(n)).at(-1)
  return '<p class="warn callNote" role="alert"><b>The '+n+'-ball was called potted, but the camera still sees it on the table</b> ('+clockText(t)+'). '+(r?'<button data-edit="'+r.event_index+'">Edit shot '+r.number+'</button> ':'It is in a waiting call. ')+'<button data-dismiss="'+n+'">It is down</button></p>'
 }).join('')
 ui+=clashes.map(n=>'<p class="warn callNote"><b>Shot '+n+' claims a ball that an earlier shot already took.</b> <button data-edit="'+s.match.shots[n-1].event_index+'">Edit shot '+n+'</button></p>').join('')
 if(q){
  const r=q.row,busy=calling?' disabled':'',open=q.pending,asking=q.asks.length>0,guess=draft.scratch?'':q.foul_guess
  ui+='<div class="row spread"><h2>Camera call'+(deskQueue.length>1?' · 1 of '+deskQueue.length:'')+'</h2><small>'+(open?(q.live?'Shot in progress':'Shot was interrupted'):'Not public yet')+' · '+clockText(q.time)+(q.origin?' · '+esc(q.origin):'')+'</small></div>'
  if(asking){
   ui+='<p class="callResult"><b>'+(unanswered()?'The camera needs your answer':'Check the balls and shooter, then save')+'</b></p>'
   ui+=q.asks.map((a,i)=>'<div class="ask"><p class="warn"><b>'+esc(a.text)+'</b></p><div class="row">'+a.options.map((o,j)=>'<button data-ask="'+i+'" data-option="'+j+'" aria-pressed="'+(draft.answers[i]===j)+'" class="grow'+(draft.answers[i]===j?' chosen':'')+'"'+busy+'>'+esc(o.label)+'</button>').join('')+'</div></div>').join('')
  }else ui+='<p class="callResult"><b>'+esc(r?r.player+' · '+r.result+(r.balls?' · '+r.balls:''):Object.keys(q.entries).length?'Seen entering a pocket: '+Object.keys(q.entries).map(k=>k.replace('_ball','').replace('cue','cue ball')).join(', '):'No result yet')+'</b>'+(r?'<br>Score becomes '+esc(r.score_after)+' · Next '+esc(r.next_player):'')+'</p>'
  if(q.repeat)ui+='<p class="warn"><b>This moment of the recording was already decided as shot '+q.repeat+'.</b> Reject it unless that was a different shot.</p>'
  if(q.error)ui+='<p class="warn">'+esc(q.error)+'</p>'
  if(q.seen_again.length)ui+='<p class="warn">Still visible on the table: '+q.seen_again.join(', ')+'. Check before confirming.</p>'
  if(guess)ui+='<p class="warn">Possible foul: '+esc(guess)+'. The camera cannot be sure. You decide.</p>'
  if(q.shirt_of)ui+='<p class="warn"><b>The shirt looked like '+esc(q.shirt_of)+'’s.</b> Turn order says '+esc(r.player)+'. Check the shooter.</p>'
  const check=(r?.review||'').split(', ').filter(x=>x&&!(q.shirt_of&&x==='turn order')).join(', ')
  if(!guess&&check&&!asking)ui+='<p class="warn">Check: '+esc(check)+'</p>'
  ui+='<div class="row top"><span>Potted</span><div class="balls" id="callBalls">'+ballButtons(draft.pots,s.match.remaining)+'</div></div>'
  ui+='<div class="row top"><span>Shooter</span>'+s.match.players.map((p,i)=>'<button data-shooter="'+i+'" aria-pressed="'+(draft.player===i)+'" class="'+(draft.player===i?'chosen':'')+'">'+esc(p.name)+'</button>').join('')+'</div><div class="row top" id="callActions">'
  if(unanswered())ui+='<button class="grow" disabled>Answer first</button>'
  else if((draft.touched||open)&&!guess)ui+='<button class="primary grow" data-call="save"'+busy+'>'+(asking?'Save <kbd>Enter</kbd>':draft.touched?'Save correction <kbd>Enter</kbd>':draft.pots.size?'Save this pot':'Save as a miss')+'</button>'
  else if(guess)ui+='<button class="primary grow" data-call="foul"'+busy+'>Foul <kbd>F</kbd></button><button class="primary grow" data-call="clean"'+busy+'>No foul <kbd>N</kbd></button>'
  else if(!q.error)ui+='<button class="primary grow" data-call="confirm"'+busy+'>Confirm <kbd>Enter</kbd></button>'
  ui+='<button data-call="correct"'+busy+'>Correct <kbd>E</kbd></button><button data-call="reject"'+busy+'>Reject <kbd>X</kbd></button>'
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
 if(what==='correct')return openForm({mode:'correct',id:q.id,title:'Correct the camera call'},{...q.row,balls:[...draft.pots].join(', '),...(draft.scratch?{foul:'Scratch'}:{})},draft.player)
 if(what!=='reject'&&unanswered())return
 const guess=draft.scratch?'':q.foul_guess
 calling=true;renderCalls(deskState,false)
 try{
  if(what==='save'){
   const r=q.row,wasFoul=draft.scratch?'Scratch':r&&!q.foul_guess?rowKind(r):'Legal'
   await act('shot',{resolve:q.id,kind:wasFoul,pots:[...draft.pots],player:draft.player})
  }else if(what==='reject')await act('reject',{id:q.id})
  else if(what==='confirm'&&!q.foul_guess&&!q.pending&&!draft.touched)await act('confirm',{id:q.id})
  else if(guess&&draft.touched&&(what==='foul'||what==='clean'))await act('shot',{resolve:q.id,kind:what==='foul'?guess:'Legal',pots:[...draft.pots],player:draft.player})
  else if(guess&&(what==='foul'||what==='clean'))await act('confirm',{id:q.id,foul:what==='foul'})
 }finally{calling=false;if(deskState)renderCalls(deskState,!!$('history').value)}
}
function toggleCallBall(n){
 if(!draft||!match.remaining.includes(n))return
 draft.pots.has(n)?draft.pots.delete(n):draft.pots.add(n)
 deskQueue[0].asks.forEach((a,i)=>{if(a.balls.includes(n)&&draft.answers[i]===null)draft.answers[i]=-1})
 draft.touched=true;renderCalls(deskState,false)
}
// One form adds a missed shot, corrects a waiting call, or edits any earlier shot.
function openForm(next,row,player){
 form=next;selected.clear()
 const balls=next.mode==='edit'?[1,2,3,4,5,6,7,8,9]:match.remaining
 String(row.balls||'').split(', ').filter(Boolean).forEach(n=>selected.add(Number(n)))
 $('pots').innerHTML=balls.map(n=>'<button aria-label="Pocket '+n+'" class="'+(selected.has(n)?'chosen':'')+'" style="--ball:'+colors[n]+'" onclick="toggle(this,'+n+')">'+n+'</button>').join('')
 $('first').innerHTML=opt('','Unknown')+balls.map(n=>opt(n,n)).join('')
 $('first').value=balls.includes(Number(row.first))?row.first:'';$('rails').value=typeof row.rails==='number'?row.rails:''
 $('kind').value=row.result?rowKind(row):'Legal';$('shooter').value=player>=0?player:''
 formUI();$('entry').hidden=false;$('entry').scrollIntoView({block:'center'});$('kind').focus()
}
function closeForm(){
 form={mode:'add'};selected.clear();$('kind').selectedIndex=0;$('rails').value='';$('shooter').value='';formUI();prev=''
}
function formUI(){
 const add=form.mode==='add'
 $('entryTitle').textContent=add?'Record a shot':form.title
 $('entryNote').textContent=add?'Use for missed events. To fix an earlier shot, open it in the shot log and choose Edit.':form.mode==='edit'?'Later scores are worked out again after you save.':'Saving makes this result public.'
 $('addShot').textContent=add?'Add shot':'Save correction';$('cancelForm').hidden=add;$('removeShot').hidden=form.mode!=='edit'
}
async function recordShot(){
 const facts={kind:match.push_pending&&form.mode==='add'?'Push-out':$('kind').value,pots:[...selected],first:Number($('first').value)||null,rails:$('rails').value===''?null:Number($('rails').value),player:$('shooter').value===''?null:Number($('shooter').value)}
 const ok=form.mode==='edit'?await act('edit',{...facts,index:form.index}):await act('shot',{...facts,resolve:form.mode==='correct'?form.id:null})
 if(ok){closeForm();refresh()}
}
function editShot(index){
 const r=match.shots.find(r=>r.event_index===index)
 if(r)openForm({mode:'edit',index,title:'Edit shot '+r.number},r,match.players.findIndex(p=>p.id===r.id))
}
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
 const b=e.target.closest('button');if(!b)return
 const d=b.dataset
 if(d.call)decide(d.call)
 else if(d.ask)answer(Number(d.ask),Number(d.option))
 else if(d.ball)toggleCallBall(Number(d.ball))
 else if(d.shooter){draft.player=Number(d.shooter);draft.touched=true;renderCalls(deskState,false)}
 else if(d.dismiss)act('dismiss',{ball:Number(d.dismiss)})
 else if(d.edit)editShot(Number(d.edit))
})
document.addEventListener('keydown',e=>{
 if(e.ctrlKey||e.altKey||e.metaKey||e.repeat||$('calls').hidden||!deskQueue.length||document.querySelector('dialog[open]'))return
 if(e.target.closest('input,select,textarea,[contenteditable]')||e.key==='Enter'&&e.target.closest('button,a,summary'))return
 if(Date.now()-shownAt<500)return // the call on screen just changed, so this key was meant for the last one
 const q=deskQueue[0],k=e.key.toLowerCase()
 const what={enter:q.foul_guess&&!draft.scratch?'':draft.touched||q.pending?'save':'confirm',e:'correct',x:'reject',r:'replay',f:'foul',n:'clean'}[k]
 if(/^[1-9]$/.test(k)){e.preventDefault();toggleCallBall(Number(k))}
 else if(what&&(what!=='replay'||q.row?.clip)&&!(k==='enter'&&q.pending&&!draft.touched)){e.preventDefault();decide(what)}
})
