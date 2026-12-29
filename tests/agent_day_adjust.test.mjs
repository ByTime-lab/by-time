import test from 'node:test';
import assert from 'node:assert/strict';
import {createAgent} from '../integrations/chatgpt/diary-agent.mjs';

const date='2026-09-13';
const yes={confirm:true,choice:'focus'};
const frame={intent:'adjust',mode:'preview',clock:'19:30',minutes:35,meeting:{end:'19:15'},keep:'卧推',sleep:5.5};
const exercise={name:'平板卧推',sets:4,reps:5,kg:95,restSeconds:180};
const choice=(action)=>({properties:{action:{const:action},confirm:{const:true}},
  required:['token','confirm','requestId','action',...(action==='apply'?['constraints','choice']:[])]});
function fixture(){
  const fields={bytime_schedule:{properties:{version:{type:'integer'},adjustDay:{anyOf:[choice('apply'),choice('undo')]}}},
    bytime_next_plan:{properties:{adjustDay:{type:'object'}}}};
  const grant={generation:1,inputSchemas:fields,tools:['connect','history','next_plan','schedule'].map(x=>'bytime_'+x),
    write:new Set(['bytime_schedule'])};
  const d={date,version:1,tasks:[{id:'task1',type:'训练',title:'不可返回的内容',status:'待办',start:'18:00',end:'19:30',movements:[exercise]}]};
  const calls=[];
  const issued=Math.trunc(Date.parse(date+'T09:10:00+08:00')/1000);
  const f={grant,fields,d,calls,flag:'explicit/1',date,edit:()=>{},token:issued+'_'+'a'.repeat(64)};
  const host={getAccess:()=>grant,async invoke(name,arg){
    const tool=name.slice(7);
    calls.push(tool);
    f.before?.(tool,arg);
    if(tool==='connect')return {today:f.date,diaryConnected:true,timezone:'Asia/Shanghai',desktopSync:{dayAdjustment:f.flag}};
    if(tool==='history')return {from:date,to:date,daysWithRecords:1,truncated:false,daily:[structuredClone(d)]};
    if(tool==='next_plan'){
      const option={before:{clock:'18:00',end:'19:30',minutes:90,dinner:null},after:{clock:'19:30',end:'20:05',minutes:35,dinner:null},
        choice:'focus',counts:[4],kept:[{...exercise,phase:'正式',number:1,originalSets:4}],removed:[],keptSets:4,removedSets:0,
        seconds:1020,required:7,requiredSeconds:390,departure:'19:30',changed:['task1'],unchanged:[],
        reminders:[{taskId:'task1',from:'18:00',to:'19:30'}],segments:[{kind:'prepare',seconds:300},
          {kind:'setup',number:1,seconds:60},{kind:'set',seconds:120,number:1},{kind:'rest',seconds:540,number:1}]};
      const p={date,kind:'当日调整',version:1,readAt:'09:10',context:{timezone:'Asia/Shanghai',taskId:'task1',main:'平板卧推',
        sleep:[],prior:[],tasks:[{id:'task1',type:'训练',status:'待办',start:'18:00',end:'19:30',sets:4,started:false}],completedSets:0},
        token:f.token,validSeconds:900,constraints:arg.adjustDay,options:[option],assumptions:[]};
      f.edit(p,option);
      return p;
    }
    if(tool==='schedule'){
      f.request=arg;
      if(f.schedule)return f.schedule(arg);
      const undo=arg.adjustDay.action==='undo';
      d.version++;
      Object.assign(d.tasks[0],undo?{start:'18:00',end:'19:30'}:{start:'19:30',end:'20:05',syncIds:['task1_1']});
      if(undo)delete d.tasks[0].syncIds;
      return {date,version:d.version,current:true,ids:['task1'],duplicate:false,undoSeconds:undo?0:900};
    }
    throw Error('不应出现此工具');
  }};
  return Object.assign(f,{a:createAgent(host),host});
}
test('临时改课必须先选再确认。方案与回执均不含原始日程、口令和自由输入',async()=>{
  const f=fixture(),a=f.a;
  const p=await a.execute(frame,yes);
  assert.equal(p.status,'preview');
  assert.deepEqual(f.calls,['connect','next_plan','history']);
  assert.equal(p.options[0].after.clock,'19:30');
  assert.equal((await a.confirm(p,{confirm:true})).status,'clarify');
  assert.equal((await a.confirm(structuredClone(p),yes)).status,'clarify');
  const receipt=await a.confirm(p,yes);
  assert.equal(receipt.status,'saved');
  assert.equal(receipt.undoable,true);
  assert.equal(f.request.adjustDay.token,f.token);
  assert.ok(!JSON.stringify([p,receipt]).includes(f.token));
  assert.ok(!JSON.stringify([p,receipt,f.request]).includes('不可返回'));
  assert.equal((await a.confirm(p,yes)).status,'clarify');
  const restored=await a.undo(receipt,{confirm:true});
  assert.equal(restored.status,'saved');
  assert.equal(f.d.tasks[0].start,'18:00');
  assert.equal(f.calls.filter(x=>x==='schedule').length,2);
})
test('仅声明工具名或冒充能力标记的旧连接不得写日程，纯试算不得升级成采纳',async()=>{
  for(const change of [f=>f.flag='true',f=>delete f.fields.bytime_schedule,
    f=>delete f.fields.bytime_next_plan.properties.adjustDay,f=>f.fields.bytime_schedule.properties.adjustDay.anyOf.pop()]){
    const f=fixture();change(f);
    assert.equal((await f.a.prepare(frame)).status,'unsupported');
    assert.deepEqual(f.calls,['connect']);
  }
  const f=fixture(),p=await f.a.execute({...frame,mode:'simulate'},yes);
  assert.equal(p.status,'preview');assert.equal(p.writable,false);
  assert.equal((await f.a.confirm(p,yes)).status,'clarify');
  assert.equal(f.calls.includes('schedule'),false);
})
test('额外字段、伪造动作或器械、非日期、隐式写入、不合法时间一律拦截',async()=>{
  for(const extra of [{note:'未授权文字'},{keep:'未知动作'},{sleep:-1},{equipment:['未知设备']},
    {meeting:{end:'28:00'}},{clock:'2:60'},{mode:'apply'},{taskId:'sk-not-a-task'},{date:'invalid'}]){
    const f=fixture();assert.equal((await f.a.execute({...frame,...extra},yes)).status,'clarify');
    assert.equal(f.calls.length,0);
  }
})
test('上下文损坏、时长或重量不一致不能变成用户可采纳的预览',async()=>{
  for(const change of [(p,o)=>o.counts=[5],(p,o)=>o.kept[0].kg=150,(p,o)=>o.seconds=700,
    (p,o)=>o.after.clock='20:00',(p,o)=>o.changed=['other'],p=>p.version=2,
    p=>p.context.tasks[0].started=true,p=>p.constraints.minutes=40,p=>p.options.push(p.options[0])]){
    const f=fixture();f.edit=change;
    assert.equal((await f.a.prepare(frame)).status,'conflict');
    assert.equal(f.calls.includes('schedule'),false);
  }
})
test('跨午夜、计划版本改变、换人和撤回确认都需重读，不使用之前的预览',async()=>{
  for(const [change,code] of [[f=>f.date='2026-09-14','conflict'],[f=>f.d.version++,'conflict'],
    [f=>f.grant.generation++,'authorization'],[(f,opts)=>f.before=n=>{if(n==='history')opts.confirm=false},'authorization']]){
    const f=fixture(),p=await f.a.prepare(frame),opts={...yes};
    change(f,opts);
    assert.equal((await f.a.confirm(p,opts)).status,code);
    assert.equal(f.calls.includes('schedule'),false);
  }
})
