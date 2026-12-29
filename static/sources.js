// Choose a source by its picture, and show what the setup check found. guide.js puts these on the page.
const LEVEL={green:['OK','Ready'],amber:['Careful','Works, with a limit'],red:['Stop','Camera calls are not possible']}
function sourceNames(){try{return JSON.parse(localStorage.getItem('sharks.sourceNames'))||{}}catch{return {}}}
function nameSource(id,name){
 const all=sourceNames();name=name.trim()
 if(name)all[id]=name;else delete all[id]
 try{localStorage.setItem('sharks.sourceNames',JSON.stringify(all))}catch{error('Cannot save names in this browser')}
}
const camera=()=>$('mode').selectedIndex===1
let looked='',shownSources=''
async function findSources(){
 looked=$('mode').value;shownSources=''
 try{await post('action',{op:'look',live:camera()});await refresh()}catch(e){error(e.message)}
}
function choose(id,job){
 const src=$('src'),extra=$('extra')
 if(src.value===id&&job!=='balls')src.value=''
 if(extra.value===id&&job!=='players')extra.value=''
 if(job==='balls')src.value=id
 if(job==='players')extra.value=id
 src.dispatchEvent(new Event('change',{bubbles:true}));markSources()
}
function markSources(){
 for(const tile of document.querySelectorAll('#pictures [data-source]')){
  const id=tile.dataset.source,job=$('src')?.value===id?'balls':$('extra')?.value===id?'players':''
  tile.querySelector('select').value=job;tile.classList.toggle('used',!!job)
 }
}
function renderSources(s){
 const box=$('picker'),mode=$('mode').selectedIndex
 box.hidden=mode>1
 if(mode>1)return
 const found=s.found||{items:[]},mine=looked===$('mode').value&&found.live===camera()
 // Files can be listed right away. Cameras switch on, so that waits for the operator.
 if(!mine&&!camera()&&!s.running&&!found.busy&&videos.length)return void findSources()
 $('findSources').textContent=found.busy?'Looking…':camera()?'Find cameras':'Refresh pictures'
 $('findSources').disabled=found.busy||s.running
 const items=mine?found.items:[]
 $('pickNote').textContent=found.problem||(items.length?'Give each source a name and a job. Do not choose a picture that already shows the score graphics: that is the OBS output.':found.busy?'':camera()?(mine?'No camera answered. Check the cables, and close programs that use the camera.':'This switches each connected camera on for a moment and shows its picture.'):'No recordings in the videos folder.')
 const sig=JSON.stringify([mode,items])
 if(sig!==shownSources){
  shownSources=sig
  const names=sourceNames()
  $('pictures').innerHTML=items.map(i=>'<div class="tile" data-source="'+esc(i.id)+'">'+(i.width?'<img alt="Picture from '+esc(names[i.id]||i.id)+'" src="/desk/source?id='+encodeURIComponent(i.id)+'&t='+Date.now()+'">':'<p class="warn">'+esc(i.problem)+'</p>')+
   '<label>Name<input maxlength="40" value="'+esc(names[i.id]||'')+'" placeholder="'+esc(camera()?'Camera '+i.id:i.id)+'"></label><label>Job<select><option value="">Not used</option><option value="balls">Balls · seen from above</option>'+(s.simulation?'':'<option value="players">Players · seen from the end</option>')+'</select></label><small>'+(i.width?i.width+' × '+i.height:'')+'</small></div>').join('')
 }
 markSources()
}
// What the operator chose is worth nothing until this source passed with these settings.
function checkFor(s,sources,live,settings){
 const c=s.check
 return c&&c.live===live&&JSON.stringify(c.sources)===JSON.stringify(sources)&&Object.keys(c.settings).every(k=>c.settings[k]===settings[k])?c:null
}
function checkHTML(c){
 return '<div class="verdict '+c.level+'"><h2>'+LEVEL[c.level][1]+'</h2><ul>'+c.lines.map(l=>'<li class="'+l.level+'"><b>'+LEVEL[l.level][0]+'</b><div>'+esc(l.name)+': '+esc(l.text)+'.'+(l.fix?'<br><strong>'+esc(l.fix)+'</strong>':'')+'</div></li>').join('')+'</ul></div>'
}
