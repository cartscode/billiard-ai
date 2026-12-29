// Drives the real calls.js with a stub page. Run by test_review_faults.py.
const fs=require('fs'),vm=require('vm')
const els={},el=id=>els[id]??={id,hidden:false,dataset:{},classList:{add(){},remove(){},toggle(){}},innerHTML:'',textContent:'',value:'',children:[],style:{},addEventListener(){},querySelector:()=>null,querySelectorAll:()=>[],closest:()=>null}
const sent=[]
const ctx={console,setTimeout:()=>0,clearTimeout(){},Date,JSON,Math,Set,Number,String,Object,Array,
 $:el,document:{addEventListener(){},querySelector:()=>null,querySelectorAll:()=>[]},addEventListener(){},matchMedia:()=>({matches:true}),
 esc:x=>String(x??''),opt:(a,b)=>'',colors:Array(10).fill(''),selected:new Set(),deskGuide:{page:()=>'live',show(){}},deskState:null,
 sideName:()=>'',canPlay:()=>false,refresh(){},act:async(op,d)=>{sent.push([op,d]);return true},
 match:{key:'k',players:[{id:'1',name:'Ann'},{id:'2',name:'Bea'}],current:0,remaining:[1,2,3,4,5,6,7,8,9],shots:[],edits:[],score:[0,0],push:false,push_pending:false}}
vm.createContext(ctx)
let src=fs.readFileSync(process.argv[2],'utf8')+'\n;globalThis.T={renderCalls,toggleCallBall,decide,answer,draft:()=>draft,un:()=>unanswered()}'
vm.runInContext(src,ctx)
const base={id:'a',time:5,origin:null,entries:{},row:null,foul_guess:'',asks:[],error:'',repeat:null,shirt_of:null,seen_again:[]}
const st=q=>{const s={match:ctx.match,queue:[q],seen_again:{},running:false};ctx.deskState=s;ctx.T.renderCalls(s,false)}
const row=(balls,result)=>({id:'1',player:'Ann',result,foul:'',balls,review:'',score_after:'0 - 0',next_player:'Ann'})
const ask={text:'The 9 stopped at the edge of a pocket. Is it down?',balls:[9],options:[{label:'9 is down',pots:[9]},{label:'9 is still on the table',pots:[]}]}
const running={pending:true,live:true},down=(...n)=>Object.fromEntries(n.map(k=>[k+'_ball',['top_left',5]]))
const pots=()=>[...ctx.T.draft().pots].sort(),out={}
;(async()=>{
 st({...base,...running,entries:down(3)});ctx.T.toggleCallBall(2);ctx.T.draft().player=1
 st({...base,entries:down(3,5),row:row('3, 5','Pot')});out.added=pots();out.shooter=ctx.T.draft().player
 st({...base,id:'b',...running,entries:down(3)});ctx.T.toggleCallBall(3)
 st({...base,id:'b',entries:down(3,5),row:row('3, 5','Pot')});out.taken_off=pots()
 st({...base,id:'c',...running});ctx.T.toggleCallBall(4);ctx.T.toggleCallBall(4)
 st({...base,id:'c',row:row('','Miss'),asks:[ask]});out.question_open=ctx.T.un()
 await ctx.T.decide('save');out.sent_without_answer=sent.length
 st({...base,id:'d',row:row('','Miss'),asks:[ask]});ctx.T.answer(0,0)
 st({...base,id:'d',row:row('3','Pot'),entries:down(3),asks:[ask]});out.answer_kept=ctx.T.draft().answers
 console.log(JSON.stringify(out))
})()
