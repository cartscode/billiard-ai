// The Access page: operators, devices, display links and the record of decisions.
const DID={start:'Match started',reopen:'Went back to this match',restore:'Restored this match from its copy','camera lost':'Camera connection lost','camera back':'Camera connected again','player camera lost':'Player camera lost, table camera went on','player camera back':'Player camera connected again',placed:'Not counted: the cue ball was placed by hand',confirm:'Confirmed a camera call',reject:'Rejected a camera call',shot:'Entered a shot',edit:'Changed a shot',remove:'Removed a shot',undo:'Undid the last action',turn:'Changed the turn',pass:'Passed the shot',push:'Push-out',resume:'Source connected',stop:'Feed stopped',play:'Play started',review:'Reviewed a shot',auto_assign:'Changed player assignment',assign:'Changed a player',dismiss:'Dismissed a warning'}
let accessNote='',accessSeen=''
async function accessPost(path,body,done){
 try{const r=await post('access/'+path,body);accessNote=done||'';accessSeen='';await accessDraw();return r}catch(e){error(e.message)}
}
function accessPage(box){
 accessSeen='';accessNote=''
 if(!deskState.access.here){box.innerHTML='<p>Operators and devices are managed on the desk computer.</p>';return}
 box.innerHTML='<p id="accessNote" role="status"></p><h2>Devices</h2><div id="accessDevices"></div>'
 +'<h2 class="top">Operators</h2><div id="accessOperators"></div>'
 +'<form id="addOperator" class="readout"><b>Add an operator or set a new PIN</b><div class="fieldGrid"><label>Name<input name="who" maxlength="40" required autocomplete="off"></label><label>PIN, 6 to 12 digits<input name="pin" type="password" inputmode="numeric" maxlength="12" required autocomplete="new-password"></label><label>PIN again<input name="again" type="password" inputmode="numeric" maxlength="12" required autocomplete="new-password"></label></div><button class="primary">Save operator</button><p id="firstOperator">After you add the first operator, this computer asks for the PIN too.</p></form>'
 box.onclick=e=>{
  const b=e.target.closest('button');if(!b)return
  if(b.dataset.role)accessPost('device',{id:b.dataset.id,role:b.dataset.role})
  if(b.dataset.drop&&confirm('Remove this operator? Open sessions end now.'))accessPost('remove-operator',{id:b.dataset.drop})
  if(b.id==='makeLink')accessPost('link',{name:$('linkName').value}).then(r=>{if(r){$('newLink').hidden=false;$('newLink').querySelector('input').value=r.url}})
 }
 $('addOperator').onsubmit=e=>{
  e.preventDefault();const f=e.target.elements
  if(f.pin.value!==f.again.value)return error('The two PINs are different')
  const body={name:f.who.value,pin:f.pin.value};f.pin.value=f.again.value=''
  accessPost('operator',body,'Operator saved.').then(r=>{if(r)f.who.value=''})
 }
 accessDraw()
}
async function accessDraw(){
 if(!$('accessDevices'))return
 let d;try{d=await fetch('/desk/access/devices').then(readJSON)}catch{return}
 if(!$('accessDevices'))return
 $('accessNote').textContent=accessNote
 const now=JSON.stringify(d);if(now===accessSeen)return;accessSeen=now
 const button=(id,role,text,main)=>'<button data-id="'+esc(id)+'" data-role="'+role+'"'+(main?' class="primary"':'')+'>'+text+'</button>'
 $('firstOperator').hidden=!!d.operators.length
 $('accessOperators').innerHTML=d.operators.map(o=>'<div class="report"><strong>'+esc(o.name)+'</strong>'+(d.operators.length>1?'<button data-drop="'+esc(o.id)+'">Remove</button>':'')+'</div>').join('')||'<p>No operators yet. Anyone at this computer can score.</p>'
 $('accessDevices').innerHTML=(d.network?'<p>The venue network is open at <b>'+esc(d.network)+'</b></p>':'<p>The venue network is closed. Only this computer can use the desk. To open it, start the desk with <code>--network</code>.</p>')
 +d.asking.map(a=>'<div class="report asking"><div><strong>'+esc(a.name)+' · code '+esc(a.code)+'</strong><p>'+esc(a.address)+'. Let it in only if the device shows the same code.</p></div><div class="row">'+button(a.id,'operator','Operator',1)+button(a.id,'view','Score only')+button(a.id,'remove','Refuse')+'</div></div>').join('')
 +d.devices.map(x=>'<div class="report"><div><strong>'+esc(x.name)+'</strong><p>'+(x.role==='operator'?'Operator, needs a PIN':x.link?'Display link, score only':'Score only')+' · '+x.days+' days left</p></div><div class="row">'+(x.link?'':x.role==='operator'?button(x.id,'view','Make score only'):button(x.id,'operator','Make operator'))+button(x.id,'remove','Remove')+'</div></div>').join('')
 +(d.network?'<div class="readout"><b>Display link</b><p>For a screen or streaming computer. It shows only the score, and works for 30 days or until you remove it.</p><div class="row"><input id="linkName" class="grow" maxlength="40" placeholder="Streaming computer" aria-label="Name of the display"><button id="makeLink">Make link</button></div><label id="newLink" class="top" hidden>Copy it now. It is shown only once.<input readonly onfocus="this.select()"></label></div>':'')
}
async function decisionRecord(){
 const id=$('history').value;let d
 try{d=await fetch('/desk/record?id='+id).then(readJSON)}catch(e){return error(e.message)}
 $('decisions').innerHTML=d.rows.length?table(d.rows.slice().reverse().map(r=>({...r,at:r.at.replace('T',' '),did:DID[r.did]||r.did})),Object.entries({at:'Time',by:'By',did:'Decision',shot:'Shot',balls:'Balls',result:'Result',score:'Score after'})):'<p>No decisions recorded for this match.</p>'
}
// Header: who is signed in, waiting devices and record problems.
function accessBar(s){
 const a=s.access;if(!a)return
 const bar=$('accessBar')
 const now=JSON.stringify(a);if(bar.dataset.now===now)return;bar.dataset.now=now
 bar.innerHTML=(a.asking?'<button id="seeAsking" class="primary">'+a.asking+(a.asking===1?' device is':' devices are')+' waiting</button>':'')+(a.operator?'<span>'+esc(a.operator)+'</span><button id="signOut">Sign out</button>':'')
 if($('seeAsking'))$('seeAsking').onclick=()=>document.querySelector('[data-page=access]').click()
 if($('signOut'))$('signOut').onclick=async()=>{try{await post('access/sign-out',{})}catch{}location.replace('/sign-in')}
 $('recordProblem').hidden=!a.problem;$('recordProblem').textContent=a.problem
 document.querySelector('[data-page=models]')?.toggleAttribute('hidden',!a.here)
 accessDraw()
}
