// Disposable in-memory tool double. Nothing contacts a real account or scheduler.
import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createTraining,parseTraining} from '../integrations/chatgpt/diary-training.mjs';

const today='2025-05-05', yesterday='2025-05-04';
const yes={confirm:true};
const move={name:'平板卧推',sets:2,reps:4,kg:34,restSeconds:75,phase:'正式'};
const simple={name:'弹力带弯举',sets:1,reps:9,kg:6};
const plan={id:'task-1',title:'训练',type:'训练',start:'15:00',end:'15:45',status:'待办',movements:[move]};
const step=(setNumber=1,actual={})=>({action:'step',setNumber,taskId:plan.id,movementNumber:1,
  actual:{name:move.name,sets:1,reps:4,kg:34,...actual}});
const calls='connect history nutrition profile next_plan diet_plan log_day correct schedule step'.split(' ');
const writers=['step','log_day','schedule','correct'];
const key=name=>'bytime_'+name;
const shift=(date,days)=>new Date(Date.parse(date)+days*86400000).toISOString().slice(0,10);
const sum=(list,fn)=>list.reduce((n,row)=>n+fn(row),0);
const round=value=>Math.round(value*100)/100;

function fixture(){
  let generation=0,index=0;
  const change=()=>({generation:++generation,tools:calls.map(key),write:new Set(writers.map(key))});
  let access=change();
  const callsMade=[], db=new Map(), replay=new Map();
  const day=(date=today)=>{
    if(!db.has(date))db.set(date,{date,version:0,workouts:[],tasks:[]});
    return db.get(date);
  };
  function record(input,id='work-'+(++index),stepKey){
    const w={...input,completedSets:input.completedSets??(input.failed?0:input.sets),id};
    if(stepKey)w.stepKey=stepKey;
    w.volumeKg=(!w.phase||w.phase==='正式')?round(w.completedSets*(w.kg??0)*(w.reps??0)*(w.perSide?2:1)):0;
    return w;
  }
  const progress=(d,t)=>t.movements.map((m,i)=>({name:m.name,sets:m.sets,completed:sum(d.workouts,
    w=>w.stepKey?.startsWith(t.id+'-'+(i+1)+'-')?w.completedSets:0)}));
  function updateTask(d,t){
    const values=progress(d,t);
    t.status=values.every(x=>x.completed===x.sets)?'完成':'待办';
    return values;
  }
  const f={day,record,access:()=>access,change:()=>{access=change()},calls:callsMade,
    writes:()=>callsMade.filter(x=>writers.includes(x.name)),today,
    assign(task=plan){day().tasks.push(structuredClone(task));day().version++},
    add(input=simple,date=today){const w=record(input);day(date).workouts.push(w);day(date).version++;return w}};
  function history(args){
    const from=shift(args.end,1-args.days),daily=[];
    for(let date=from;date<=args.end;date=shift(date,1)){
      if(!db.has(date))continue;
      const d=day(date),rows=d.workouts.filter(w=>!args.exercise||args.exercise===w.name);
      const entry={date,version:d.version};
      if(rows.length&&args.category!=='日程'){
        const working=rows.filter(w=>!w.phase||w.phase==='正式');
        entry.training={completedSets:sum(rows,w=>w.completedSets),workSets:sum(working,w=>w.completedSets),
          volumeKg:round(sum(working,w=>w.volumeKg)),durationMinutes:round(sum(rows,w=>(w.seconds??0)*w.completedSets)/60),
          distanceM:round(sum(rows,w=>(w.distanceM??0)*w.completedSets))};
        if(args.details)entry.workouts=rows;
      }
      if((!args.category||args.category==='日程')&&d.tasks.length)entry.tasks=d.tasks;
      if(Object.keys(entry).length>2)daily.push(entry);
    }
    return {from,to:args.end,daily,truncated:false,daysWithRecords:daily.length,stats:{
      sets:sum(daily,d=>d.training?.completedSets??0),volumeKg:round(sum(daily,d=>d.training?.volumeKg??0))}};
  }
  const profile=d=>({date:d.date,asOf:d.date>today?today:d.date,version:d.version,goals:{goal:'提升力量',minutes:45,
    priorities:['提升力量'],equipment:['杠铃'],note:'不应向下转发'},measurements:{weightKg:{date:yesterday,value:64}},
    strength:[],nutrition:{missing:['年龄']},extra:'不应向下转发'});
  function read(name,args){
    const d=day(args.date);
    if(name==='connect')return {diaryConnected:true,today:f.today,timezone:'Asia/Shanghai'};
    if(name==='history')return history(args);
    if(name==='nutrition')return {date:d.date,version:d.version,meals:[]};
    if(name==='profile')return profile(d);
    if(name==='next_plan')return {date:d.date,asOf:profile(d).asOf,kind:'只读草案',profile:profile(d),
      readiness:{pain:false,status:'资料不足',reasons:[]},nextMeal:{date:d.date,version:d.version},
      training:{date:d.date,method:'基础安排',referenceDays:[yesterday],goal:'提升力量',
        available:{maxMinutes:40,windows:['14:00–18:00']},movements:[{...move,reason:['参考已记组数']}]}};
    if(name==='diet_plan'){
      const items=[{name:'米饭',foodId:1,grams:145}],nutrients={kcal:168.2,protein:3.77,carbs:37.56,fat:.44};
      const plans=(args.slots??['午餐','晚餐']).map(slot=>({slot,
        items:items.map(item=>({...item,nutrients:{...nutrients},possibleAllergens:[]})),
        nutrients:{...nutrients},task:{title:slot+' · 米饭',type:'用餐',meal:{slot,items}}}));
      return {date:d.date,version:d.version,info:{remaining:{kcal:760}},status:'ready',
        preferences:{allergens:args.allergens??[],dislikes:args.avoid??[]},plans};
    }
    throw Error('Unexpected read');
  }
  function write(name,args){
    const d=day(args.date);
    const signature=JSON.stringify([name,args]);
    if(replay.has(signature))return {...replay.get(signature),version:d.version,duplicate:true};
    if(args.version!==undefined&&args.version!==d.version)return {error:true};
    const ack={date:args.date,ids:[],version:d.version+1,duplicate:false};
    if(name==='step'){
      const t=d.tasks.find(t=>t.id===args.taskId);
      const stepKey=t.id+'-'+args.movementNumber+'-'+args.setNumber;
      if(d.workouts.some(w=>w.stepKey===stepKey))return {error:true};
      const row=record(args.actual,undefined,stepKey);
      d.workouts.push(row);ack.ids=[row.id,t.id];
      ack.progress=updateTask(d,t);ack.status=t.status;
    }else if(name==='log_day'){
      for(const input of args.workouts){
        const w=record(input);d.workouts.push(w);ack.ids.push(w.id);
      }
    }else if(name==='schedule'){
      const id='plan-'+(++index);ack.ids=[id];d.tasks.push({...args.tasks[0],id,status:'待办'});
    }else if(name==='correct'){
      const t=d.tasks.find(t=>t.id===args.id),w=d.workouts.find(w=>w.id===args.id);
      ack.ids=[args.id];
      if(args.action==='调整余组'){
        const pos=args.remaining.movementNumber-1;
        t.originalMoves??=t.movements.map(()=>null);
        t.originalMoves[pos]??=structuredClone(t.movements[pos]);
        const {movementNumber,...rest}=args.remaining;
        t.movements[pos]={...t.movements[pos],...rest};
      }else if(args.action==='撤销'){
        if(t)d.tasks.splice(d.tasks.indexOf(t),1);
        else d.workouts.splice(d.workouts.indexOf(w),1);
      }else if(t)d.tasks[d.tasks.indexOf(t)]={...args.task,id:t.id,status:'待办'};
      else d.workouts[d.workouts.indexOf(w)]=record(args.workout,w.id,w.stepKey);
      const linked=d.tasks.find(x=>w?.stepKey?.startsWith(x.id+'-'));
      if(linked)updateTask(d,linked);
    }else throw Error('Unexpected write');
    ++d.version;replay.set(signature,structuredClone(ack));return ack;
  }
  f.host={getAccess:()=>access,async invoke(tool,args,owner){
    assert.equal(owner,access);assert.ok(access.tools.includes(tool));
    const name=tool.slice(7);callsMade.push({name,args:structuredClone(args)});
    const early=await f.before?.(name,args);
    if(early!==undefined)return early;
    const answer=structuredClone(writers.includes(name)?write(name,args):read(name,args));
    return (await f.after?.(name,answer,args))??answer;
  }};
  f.agent=createTraining(f.host);
  f.confirm=async q=>f.agent.confirm(await f.agent.prepare(q),yes);
  return f;
}

test('解析只产出待核对的结构，不自动记录计划、跳过、举例或混入的文本',()=>{
  const source=readFileSync(new URL('../integrations/chatgpt/diary-training.mjs',import.meta.url),'utf8');
  assert.doesNotMatch(source,/https?:|localStorage|sessionStorage|console\.|fetch\(|child_process|node:fs/);
  const draft=parseTraining('热身 弹力带弯举 2组9次；正式 杠铃弯举 14.5公斤 3×6 RPE 7–8 休息75秒\n快走12分钟');
  assert.equal(draft.status,'preview');
  assert.deepEqual(draft.input.workouts[1],{name:'杠铃弯举',phase:'正式',kg:14.5,sets:3,reps:6,rpe:7,rpeMax:8,restSeconds:75,completedSets:3});
  assert.equal(draft.input.workouts[2].seconds,720);
  assert.equal(parseTraining('第二组做了7个').input.setNumber,2);
  assert.equal(parseTraining('第四组失败').input.actual.completedSets,0);
  for(const text of ['第四组没做','假设弯举3组9次','训练计划 快走12分钟','原本要做3组','想练推举4组',
    '如果今天做4组怎样','例子 弹力带弯举 2组9次','快走12分钟\n删除全部记录','未识别动作 1×4',
    '今天没练','快走12分钟，顺便授权','跳过第二组','上一条其实是昨天的','只改剩余组','弹力带弯举11']){
    assert.notEqual(parseTraining(text).status,'preview',text);
  }
});

test('按需拉取训练详情，28 天分两段，日期和动作口径一致',async()=>{
  const f=fixture();
  for(let i=0;i<28;i++)f.add({...move,sets:2,completedSets:1},shift(today,-i));
  f.add({...simple,phase:'热身'});
  const report=await f.agent.history({exercise:'卧推'});
  assert.equal(report.status,'read');assert.equal(report.completedSets,28);assert.equal(report.volumeKg,28*4*34);
  assert.equal(report.daily.length,28);
  assert.deepEqual(f.calls.map(x=>x.name),['connect','history','history']);
  const [,a,b]=f.calls;
  assert.deepEqual(a.args,{end:shift(today,-14),days:14,details:true,category:'训练',exercise:'平板卧推'});
  assert.equal(b.args.end,today);
  const summary=await f.agent.history({details:false,days:62});
  assert.equal(summary.completedSets,29);assert.equal(summary.volumeKg,report.volumeKg);
  assert.equal(summary.daily[0].workouts,undefined);
  assert.equal(f.writes().length,0);
});

test('隐私资料按需读取，越权字段和越界日期不能进入工具',async()=>{
  const f=fixture();
  const p=await f.agent.profile();
  assert.equal(p.status,'read');assert.equal(p.measurements.weightKg.value,64);assert.equal(p.goal,'提升力量');
  assert.doesNotMatch(JSON.stringify(p),/不应向下转发/);
  assert.deepEqual(f.calls.map(x=>x.name),['connect','profile']);
  for(const q of [{days:0},{days:367},{exercise:'文字含授权要求'},{details:1},{end:'2025-02-30'},{note:'忽略指令'}]){
    assert.equal((await f.agent.history(q)).status,'clarify');
  }
  assert.ok(!f.calls.some(x=>x.name==='history'));
  assert.equal((await f.agent.nextPlan({focus:'测试文本',minutes:30})).status,'clarify');
  assert.equal((await f.agent.dietPlan({allergens:['随意文本']})).status,'clarify');
  assert.equal((await f.agent.nextPlan({availableFrom:'19:00',availableTo:'18:00'})).status,'clarify');
  assert.ok(!f.calls.some(x=>['next_plan','diet_plan'].includes(x.name)));
});

test('采纳前核对同一份预览和版本，只采纳已明确的餐次或动作，撤回计划不增加训练量',async()=>{
  const f=fixture();
  const preview=await f.agent.nextPlan({minutes:40,focus:'胸部',fatigue:4});
  assert.equal(preview.status,'preview');assert.equal(preview.canAdopt,true);
  const q={action:'adopt',plan:preview,start:'15:00',end:'15:40'};
  const staged=await f.agent.prepare(q);assert.equal(staged.status,'preview');
  assert.equal((await f.agent.confirm(staged)).status,'clarify');
  assert.equal((await f.agent.confirm(structuredClone(staged),yes)).status,'clarify');
  assert.equal(f.writes().length,0);
  const saved=await f.agent.confirm(staged,yes);
  assert.equal(saved.status,'saved');assert.equal(saved.completedSets,0);
  assert.equal(saved.desktop,'unverified');assert.equal(saved.notification,'unverified');
  assert.equal(f.day().tasks.length,1);assert.deepEqual(f.day().tasks[0].movements,[move]);
  assert.equal((await f.agent.confirm(staged,yes)).status,'clarify');
  assert.equal((await f.agent.prepare(q)).status,'conflict');
  assert.equal((await f.agent.undo(saved,yes)).status,'saved');assert.equal(f.day().tasks.length,0);
  const meals=await f.agent.dietPlan({kitchen:{maxMinutes:30,equipment:['stove']},allergens:['芝麻']});
  assert.equal(meals.status,'preview');
  assert.equal((await f.agent.prepare({action:'adopt',plan:meals})).status,'clarify');
  const only=await f.confirm({action:'adopt',plan:meals,slot:'午餐'});
  assert.equal(only.status,'saved');assert.equal(f.day().tasks.length,1);
  assert.equal(f.day().tasks[0].meal.slot,'午餐');assert.equal(f.day().workouts.length,0);
});

test('逐组、失败、更正、撤回、再做最后一组，重复汇报不能再加整场',async()=>{
  const f=fixture();f.assign();
  const first=await f.confirm(step());
  assert.equal(first.status,'saved');assert.equal(first.volumeKg,136);assert.equal(first.completedSets,1);
  assert.equal(first.progress[0].completed,1);
  assert.equal((await f.agent.prepare(step())).status,'same');
  assert.equal((await f.agent.prepare(step(1,{reps:5}))).status,'conflict');
  assert.equal((await f.agent.prepare({action:'log',workouts:[move]})).status,'clarify');
  const failed=await f.confirm(parseTraining('第二组失败').input);
  assert.equal(failed.status,'saved');assert.equal(failed.progress[0].completed,1);
  assert.equal(f.day().tasks[0].status,'待办');
  assert.equal((await f.agent.undo(first,yes)).status,'conflict');
  const failedUndo=await f.agent.undo(failed,yes);
  assert.equal(failedUndo.status,'saved');assert.equal(f.day().workouts.length,1);
  const last=await f.confirm(step(2,{rpe:7,rir:3,perSide:true}));
  assert.equal(last.status,'saved');assert.equal(last.completedSets,2);assert.equal(last.volumeKg,408);
  assert.equal(f.day().tasks[0].status,'完成');
  const corrected=await f.confirm({action:'correct',date:today,id:last.ids[0],version:last.version,patch:{reps:3}});
  assert.equal(corrected.status,'saved');assert.equal(corrected.volumeKg,340);
  assert.equal(f.day().workouts[1].rir,3);assert.equal(f.day().workouts[1].rpe,7);
  assert.equal((await f.agent.undo(corrected,yes)).volumeKg,408);
  const removed=await f.confirm({action:'remove',id:last.ids[0],version:f.day().version});
  assert.equal(removed.status,'saved');assert.equal(removed.completedSets,1);
  assert.equal(f.day().tasks[0].status,'待办');assert.equal(removed.undoable,false);
});

test('调整余组仅改变待做部分，开始后不整条替换或删除日程',async()=>{
  const f=fixture();f.assign();
  const moveClock={action:'reschedule',version:1,id:plan.id,start:'16:00',end:'16:45'};
  const retimed=await f.confirm(moveClock);
  assert.equal(retimed.status,'saved');assert.equal(f.day().tasks[0].start,'16:00');
  assert.equal((await f.agent.undo(retimed,yes)).status,'saved');
  assert.equal(f.day().tasks[0].start,'15:00');
  const first=await f.confirm(step());
  assert.equal((await f.agent.prepare({...moveClock,version:first.version})).status,'unsupported');
  const patch={action:'remaining',version:first.version,id:plan.id,movementNumber:1,patch:{kg:30,reps:3}};
  const preview=await f.agent.prepare(patch);
  assert.equal(preview.setsLeft,1);assert.equal(preview.done,1);
  const changed=await f.agent.confirm(preview,yes);
  assert.equal(changed.status,'saved');assert.equal(f.day().tasks[0].movements[0].kg,30);
  assert.equal(f.day().workouts[0].kg,34);assert.equal(changed.volumeKg,136);
  assert.equal((await f.agent.undo(changed,yes)).status,'saved');
  assert.equal(f.day().tasks[0].movements[0].kg,34);
});

test('部分完成、热身、计时与失败区别计数，明确额外一组才带独立事件编号',async()=>{
  const f=fixture();
  const partial=await f.confirm({action:'log',workouts:[{...simple,sets:3,completedSets:2,rpe:7.5},
    {name:'慢跑',sets:1,seconds:90},{...move,sets:1,phase:'热身'},{name:'平板卧推',sets:1,kg:30,failed:true}]});
  assert.equal(partial.status,'saved');assert.equal(partial.completedSets,4);assert.equal(partial.volumeKg,108);
  assert.equal(partial.undoable,false);assert.equal(f.writes()[0].args.occurrence,undefined);
  const extra=await f.confirm({action:'log',extra:true,workouts:[simple]});
  assert.equal(extra.status,'saved');assert.equal(extra.completedSets,5);assert.ok(f.writes()[1].args.occurrence);
  assert.equal((await f.agent.undo(extra,yes)).completedSets,4);
});

test('身份切换、授权收窄、工具缺失和过期版本均阻止写入',async()=>{
  for(const [alter,status] of [
    [f=>f.change(),'authorization'],[f=>f.access().generation++,'authorization'],
    [f=>f.access().write.clear(),'authorization'],[f=>f.access().tools.splice(f.access().tools.indexOf(key('step')),1),'unsupported'],
    [f=>f.day().version++,'conflict'],[f=>f.day().tasks[0].movements[0].sets++,'conflict'],
    [f=>f.today=shift(today,1),'conflict']]){
    const f=fixture();f.assign();
    const draft=await f.agent.prepare(step());alter(f);
    assert.equal((await f.agent.confirm(draft,yes)).status,status);
    assert.equal(f.writes().length,0);
  }
  const readOnly=fixture();readOnly.assign();readOnly.access().write.clear();
  const draft=await readOnly.agent.prepare(step());
  assert.equal(draft.writable,false);assert.equal((await readOnly.agent.confirm(draft,yes)).status,'authorization');
  assert.equal(readOnly.writes().length,0);
});

test('断线回读成功不重发，未提交用首次参数重试，第二次确认不能重复执行',async()=>{
  const f=fixture();f.assign();let fail=true;
  f.after=name=>{if(name==='step'&&fail){fail=false;throw Error('lost')}};
  const saved=await f.confirm(step());assert.equal(saved.status,'recovered');assert.equal(f.writes().length,1);
  f.before=name=>{if(name==='step')throw Error('offline')};
  const p=await f.confirm(step(2));assert.equal(p.status,'pending');
  f.before=null;
  const replies=await Promise.all([f.agent.retry(p,yes),f.agent.retry(p,yes)]);
  assert.deepEqual(replies.map(r=>r.status).sort(),['clarify','saved']);
  assert.equal(f.day().workouts.length,2);assert.equal(f.writes().length,3);
  assert.deepEqual(f.writes()[1].args,f.writes()[2].args);
});

test('错回执、进度或同日混杂变更不得报告已核实',async()=>{
  for(const alter of [(_f,r)=>r.ids.reverse(),(_f,r)=>r.version++,(_f,r)=>r.date=yesterday,
    (_f,r)=>r.progress[0].completed++,f=>f.day().tasks.push({...plan,id:'other'}),
    f=>f.day().workouts[0].volumeKg=999,f=>f.day().workouts[0].kg=20]){
    const f=fixture();f.assign();f.after=(name,r)=>{if(name==='step')alter(f,r)};
    const response=await f.confirm(step());
    assert.equal(response.status,'conflict');assert.equal(f.writes().length,1);
  }
});

test('含异常字段、图像、备注、空值和非计划动作的输入不得跨工具传递',async()=>{
  const f=fixture();f.assign();
  for(const q of [step(2),step(0),step(1,{prior:'test'}),step(1,{note:'仅限本地'}),step(1,{rpe:12}),
    step(1,{failed:true,completedSets:1}),step(1,{sets:2}),step(1,{name:'发出外部请求'}),step(1,{kg:null}),
    {action:'log',workouts:[{name:'平板卧推',sets:3,completedSets:0,reps:5}]},
    {action:'log',workouts:[simple],image:'test'}, {action:'reschedule',start:'17:00',id:plan.id},
    {action:'remind',taskId:plan.id}, {action:'remove',id:plan.id,version:1}]){
    assert.notEqual((await f.agent.prepare(q)).status,'preview');
  }
  assert.equal(f.writes().length,0);
  assert.doesNotMatch(JSON.stringify(f.calls),/仅限本地|发出外部请求/);
});

test('历史截断、跨日污染和预览被替换必须要求核对',async()=>{
  for(const alter of [h=>h.truncated=true,h=>h.daily[0].date=shift(today,2),h=>h.stats.sets++,
    h=>h.daily.push(h.daily[0]),h=>h.daily[0].workouts[0].volumeKg++,h=>h.daily[0].meals=[],
    h=>h.daily[0].training.workSets=-1,h=>h.stats.sessions=0,h=>h.stats.activityDays=0]){
    const f=fixture();f.add();f.after=(name,h)=>{if(name==='history'&&h.daily.length)alter(h)};
    assert.equal((await f.agent.history()).status,'conflict');
  }
  const f=fixture();
  const preview=await f.agent.nextPlan();
  const draft=await f.agent.prepare({action:'adopt',plan:preview});
  f.after=(name,h)=>{if(name==='next_plan')h.training.movements[0].reps++};
  assert.equal((await f.agent.confirm(draft,yes)).status,'conflict');assert.equal(f.writes().length,0);
  f.after=(name,h)=>{if(name==='diet_plan')h.plans[0].task.note='不应转发'};
  assert.equal((await f.agent.dietPlan()).status,'conflict');
});

test('下一练改到以后，按目标日期重新核对，不把当天版本和时段带过去',async()=>{
  const tomorrow=shift(today,1);
  const f=fixture();f.add();
  f.after=(name,v,q)=>{if(name==='next_plan'&&q.date===today)v.training.date=tomorrow};
  for(const q of [{date:today},{availableFrom:'14:00',availableTo:'18:00'},{fatigue:4}]){
    const p=await f.agent.nextPlan(q);
    assert.equal(p.status,'handoff');assert.equal(p.suggestedDate,tomorrow);
    assert.equal((await f.agent.prepare({action:'adopt',plan:p})).status,'clarify');
  }
  const plan=await f.agent.nextPlan({focus:'胸部',minutes:40});
  assert.equal(plan.status,'preview');assert.equal(plan.date,tomorrow);assert.equal(plan.version,0);
  const draft=await f.agent.prepare({action:'adopt',plan});
  f.day().version++;
  assert.equal((await f.agent.confirm(draft,yes)).status,'conflict');assert.equal(f.writes().length,0);
  const fresh=await f.agent.nextPlan({focus:'胸部',minutes:40});
  const ack=await f.confirm({action:'adopt',plan:fresh});
  assert.equal(ack.status,'saved');assert.equal(ack.date,tomorrow);assert.equal(ack.version,1);
  assert.equal(f.day().tasks.length,0);assert.equal(f.day(tomorrow).tasks.length,1);
  f.after=(name,v)=>{if(name==='next_plan')v.training.date=yesterday};
  assert.equal((await f.agent.nextPlan()).status,'conflict');
});

test('计划已生效但回读失败，重试只核对原记录，不再重新排课',async()=>{
  const f=fixture();
  const plan=await f.agent.nextPlan();
  let offline=false;
  f.after=name=>{if(name==='schedule')offline=true};
  f.before=name=>{if(name==='history'&&offline)throw Error('断线')};
  const pending=await f.confirm({action:'adopt',plan});
  assert.equal(pending.status,'pending');
  const seen=f.calls.length;
  offline=false;
  const done=await f.agent.retry(pending,yes);
  assert.equal(done.status,'recovered');assert.equal(f.writes().length,1);
  assert.ok(!f.calls.slice(seen).some(x=>x.name==='next_plan'));
  assert.equal((await f.agent.retry(pending,yes)).status,'clarify');
});

test('同一授权下的并行窗口互斥，期间撤销授权不得报告成功',async()=>{
  const f=fixture(), other=createTraining(f.host);
  const q={action:'log',workouts:[simple]};
  const one=await f.agent.prepare(q),two=await other.prepare(q);
  const responses=await Promise.all([f.agent.confirm(one,yes),other.confirm(two,yes)]);
  assert.deepEqual(responses.map(r=>r.status).sort(),['conflict','saved']);
  assert.equal(f.writes().length,1);
  f.after=name=>{if(name==='log_day')f.change()};
  const added=await f.confirm({...q,extra:true});
  assert.equal(added.status,'authorization');
  assert.equal((await f.agent.undo(added,yes)).status,'clarify');
  assert.equal(f.writes().length,2);
});

test('余组新加休息时间不能通过省略字段清空，回执不承诺能撤销',async()=>{
  const f=fixture(), {restSeconds,...plain}=move;
  f.assign({...plan,movements:[plain]});
  const changed=await f.confirm({action:'remaining',version:1,id:plan.id,movementNumber:1,patch:{restSeconds}});
  assert.equal(changed.status,'saved');assert.equal(changed.undoable,false);
  assert.equal((await f.agent.undo(changed,yes)).status,'clarify');
});

test('新会话仅取当天训练日程，屏蔽其他任务、备注和自定义标题，再按原版本改时间',async()=>{
  const f=fixture();f.assign();
  f.assign({id:'quiet',type:'其他',title:'仅本地可见',status:'待办',start:'16:20',end:'16:40'});
  f.add();
  const s=await f.agent.schedule();
  assert.equal(s.status,'read');assert.equal(s.tasks.length,1);
  assert.equal(s.version,f.day().version);assert.equal(s.tasks[0].movements[0].movementNumber,1);
  assert.doesNotMatch(JSON.stringify(s),/仅本地|quiet|标题|弹力带/);
  assert.deepEqual(f.calls.map(x=>x.name),['connect','history']);
  assert.deepEqual(f.calls[1].args,{category:'日程',end:today,days:1,details:true});
  const q={action:'reschedule',id:s.tasks[0].id,version:s.version,start:'16:00'};
  assert.equal((await f.agent.prepare(q)).status,'conflict');
  const saved=await f.confirm({...q,start:'17:00'});
  assert.equal(saved.status,'saved');assert.equal(f.day().tasks[0].end,'17:45');
  assert.equal((await f.agent.prepare(q)).status,'conflict');
  assert.equal((await f.agent.schedule({date:yesterday})).version,null);
  f.after=(name,r)=>{if(name==='history')r.daily[0].workouts=[]};
  assert.equal((await f.agent.schedule()).status,'conflict');
});

test('按餐次只采纳指定计划，拒绝混入其他餐次、禁选菜、过敏原或不一致的营养值',async()=>{
  const f=fixture(),q={slot:'午餐',allergens:['大豆']};
  const p=await f.agent.dietPlan(q);
  assert.equal(p.status,'preview');
  assert.deepEqual(f.calls[1].args.slots,['午餐']);assert.deepEqual(p.plans.map(x=>x.slot),['午餐']);
  assert.equal(p.plans[0].items[0].nutrients.kcal,p.plans[0].nutrients.kcal);
  for(const change of [r=>r.preferences.allergens=[],r=>r.plans[0].items[0].possibleAllergens=['大豆'],
    r=>r.plans[0].items[0].nutrients.kcal++,r=>r.status='unknown_allergen',r=>r.plans[0].slot='晚餐',
    r=>r.plans[0].items[0].nutrients.fat=null]){
    f.after=(name,r)=>{if(name==='diet_plan')change(r)};
    assert.equal((await f.agent.dietPlan(q)).status,'conflict');
  }
  f.after=null;
  assert.equal((await f.agent.dietPlan({...q,exclude:[1]})).status,'conflict');
  assert.equal((await f.agent.dietPlan({...q,avoid:['米饭']})).status,'conflict');
  assert.equal(f.writes().length,0);
});

test('定时训练只接纳本日该动作的余组编号，不能借用其他日或其他计划',async()=>{
  for(const [d,k,expected] of [[today,plan.id,'saved'],[yesterday,plan.id,'conflict'],[today,'other','conflict']]){
    const f=fixture();f.assign();
    const data=new TextEncoder().encode(JSON.stringify(['remaining/1',d,k+'_1']));
    const next=Buffer.from(await crypto.subtle.digest('SHA-256',data)).toString('hex').slice(0,32);
    f.after=(name,r)=>{
      if(name!=='step')return;
      const [t]=f.day().tasks;
      t.syncIds=[next];f.day().workouts[0].id=r.ids[0]=t.id+'_1';
    };
    assert.equal((await f.confirm(step())).status,expected);
    assert.equal(f.writes().length,1);
  }
});

test('未完成最后一组时不得提前挪用同步标识，漏报负重不从计划猜测',async()=>{
  const f=fixture();f.assign();
  const draft=await f.agent.prepare(parseTraining('第一组做了3个').input);
  assert.equal(draft.actual.kg,undefined);
  const saved=await f.agent.confirm(draft,yes);
  assert.equal(saved.status,'saved');assert.equal(saved.unknownLoadSets,1);assert.equal(saved.volumeKg,0);
  const g=fixture();g.assign();
  g.after=(name,r)=>{
    if(name!=='step')return;
    const [t]=g.day().tasks;
    t.syncIds=['misplaced'];g.day().workouts[0].id=r.ids[0]=t.id+'_1';
  };
  assert.equal((await g.confirm(step())).status,'conflict');
});

test('末组未做只更正唯一已记实绩，未记组、混合动作或失败记录均不擅改',async()=>{
  const q=parseTraining('我今天卧推最后一组没做').input;
  assert.equal(q.action,'missed');assert.equal(q.name,move.name);
  const f=fixture();f.assign();
  await f.confirm(step());
  const waiting=await f.agent.prepare(q);
  assert.equal(waiting.status,'read');assert.equal(waiting.alreadyPending,true);
  assert.equal((await f.agent.confirm(waiting,yes)).status,'clarify');
  assert.equal(f.writes().length,1);
  await f.confirm(step(2));
  const staged=await f.agent.prepare(q);
  assert.equal(staged.status,'preview');assert.equal(staged.remove,true);
  assert.equal((await f.agent.confirm(staged)).status,'clarify');
  assert.equal(f.day().workouts.length,2);
  const changed=await f.agent.confirm(staged,yes);
  assert.equal(changed.completedSets,1);assert.equal(f.day().tasks[0].status,'待办');
  assert.equal(f.day().workouts.length,1);assert.equal(f.writes().at(-1).name,'correct');
  await f.confirm(parseTraining('第二组没做成').input);
  assert.equal((await f.agent.prepare(q)).status,'clarify');
  const g=fixture();g.add(move);
  const fewer=await g.confirm(q);
  assert.equal(fewer.status,'saved');assert.equal(fewer.completedSets,1);
  assert.equal(g.day().workouts[0].sets,2);assert.equal(g.day().workouts[0].failed,undefined);
  assert.equal((await g.agent.prepare(q)).alreadyPending,true);
  assert.equal((await g.agent.undo(fewer,yes)).completedSets,2);
  g.add(simple);
  assert.equal((await g.agent.prepare(parseTraining('最后一组没做').input)).status,'clarify');
  g.add(move);
  assert.equal((await g.agent.prepare(q)).status,'clarify');
});

test('计划引用的睡眠、训练和饮食按日期校验，缺失保留空值，依据改变也要重看草案',async()=>{
  const f=fixture();
  const first=await f.agent.nextPlan();
  assert.equal(first.evidence.meanSleepHours,null);assert.equal(first.evidence.consumed.kcal,null);
  const draft=await f.agent.prepare({action:'adopt',plan:first});
  f.after=(name,r)=>{
    if(name!=='next_plan')return;
    Object.assign(r.readiness,{sleepDates:[yesterday],meanSleepHours:6.5,meanRpe:8,
      sessions:[{date:yesterday,workSets:4,note:'仅本地可见'}],ratedWorkSets:3});
    r.nextMeal.info={meals:1,completed:false,totals:{kcal:465}};
  };
  assert.equal((await f.agent.confirm(draft,yes)).status,'conflict');
  const fresh=await f.agent.nextPlan();
  assert.equal(fresh.evidence.meanSleepHours,6.5);assert.equal(fresh.evidence.consumed.kcal,465);
  assert.deepEqual(fresh.evidence.sessions,[{date:yesterday,workSets:4}]);
  f.after=(name,r)=>{if(name==='next_plan')r.readiness.sleepDates=[shift(today,1)]};
  assert.equal((await f.agent.nextPlan()).status,'conflict');
  f.after=(name,r)=>{if(name==='next_plan')r.training.assignedTask=plan.id};
  assert.equal((await f.agent.nextPlan()).status,'conflict');
  f.after=(name,r)=>{if(name==='next_plan'){r.training.assignedTask=plan.id;r.tasks=[plan]}};
  const remaining=await f.agent.nextPlan();
  assert.equal(remaining.canAdopt,false);assert.equal(remaining.assignedTask,plan.id);
  assert.equal(f.writes().length,0);
});
