// Independent, synthetic host. No account, storage, clock changes outside a
// test, or real reminders. The host records attempted writes even on refusal.
import test from 'node:test';
import assert from 'node:assert/strict';
import {createAgent} from '../integrations/chatgpt/diary-agent.mjs';

const date='2025-05-10',tomorrow='2025-05-11',marker='合成私密备注';
const q={intent:'adjust',mode:'preview',clock:'19:30',minutes:35,sleep:5.5};
const confirm={confirm:true,choice:'focus'},yes={confirm:true};
const choice=action=>({properties:{action:{const:action},confirm:{const:true}},
  required:['action','confirm','requestId','token',...(action==='apply'?['choice','constraints']:[])]});
function setup(t,{dinner=false,other}={}){
  let now=Date.parse(date+'T09:30:00+08:00');
  t.mock.method(Date,'now',()=>now);
  const grant={account:'synthetic-1',generation:1,tools:['connect','history','next_plan','schedule'].map(n=>'bytime_'+n),
    write:new Set(['bytime_schedule']),inputSchemas:{
      bytime_schedule:{properties:{version:{type:'integer'},adjustDay:{anyOf:[choice('apply'),choice('undo')]}}},
      bytime_next_plan:{properties:{adjustDay:{type:'object'}}}
    }};
  const exercise={name:'平板卧推',sets:2,kg:60,reps:5,restSeconds:90};
  const task={id:'lift',title:marker,type:'训练',status:'待办',start:'17:00',end:'18:00',movements:[exercise]};
  const meal={id:'dinner',slotKey:'dinner',type:'用餐',title:'晚餐',status:'待办',start:'19:45',end:'20:15'};
  const tasks=[task,...dinner?[meal]:[],...other?[other]:[]];
  const d={date,version:1,tasks,recovery:{}};
  const base=structuredClone(d),calls=[],writes=[],responses=new Map();
  const f={d,grant,calls,writes,undoSeconds:900,step:n=>{now+=n*1000},today:date};
  function draft(c){
    const header={date,kind:'当日调整',version:d.version,readAt:'09:30',constraints:c,validSeconds:900,
      token:Math.floor(now/1000)+'_'+'b'.repeat(64),context:{
        timezone:'Asia/Shanghai',taskId:task.id,main:exercise.name,...dinner?{dinnerId:meal.id}:{},
        tasks:d.tasks.map(({id,type,start,end,status})=>({id,type,status,start,end,started:false})),
        completedSets:0,sleep:[],prior:[]}};
    if(c.lockDinner&&dinner)return {...header,options:[],reason:'固定晚餐和已知安排冲突，请调整开练时间或解除晚餐锁定。'};
    const p={choice:'focus',before:{clock:'17:00',minutes:60,end:'18:00',dinner:dinner?'19:45':null},
      after:{clock:'19:30',minutes:35,end:'20:05',dinner:dinner?'20:10':null},counts:[2],keptSets:2,removedSets:0,
      kept:[{...exercise,number:1,originalSets:2,phase:'正式'}],removed:[],seconds:510,requiredSeconds:390,
      required:7+(c.commute??0),departure:c.commute?'19:15':'19:30',changed:['lift',...dinner?['dinner']:[]],
      unchanged:other?[other.id]:[],reminders:[{taskId:'lift',from:'17:00',to:'19:30'},
        ...dinner?[{taskId:'dinner',from:'19:45',to:'20:10'}]:[]]};
    const view={...header,options:[p]};
    f.edit?.(view,p);
    return view;
  }
  function save(arg){
    const a=arg.adjustDay,undo=a.action==='undo';
    writes.push(structuredClone(arg));
    if(responses.has(a.requestId))return {...responses.get(a.requestId),duplicate:true};
    if(arg.version!==d.version)return {isError:true};
    const ids=[];
    if(undo){
      if(d.tasks[0].start!==base.tasks[0].start)ids.push('lift',...dinner?['dinner']:[]);
      if(d.recovery.sleepHours!==undefined)ids.push('recovery');
      d.tasks=structuredClone(base.tasks);d.recovery={};
    }else{
      if(a.recordSleep){ids.push('recovery');d.recovery.sleepHours=a.constraints.sleep}
      if(!(a.lockDinner&&dinner)){
        ids.push('lift');
        Object.assign(task,{start:'19:30',end:'20:05',syncIds:['lift_1']});
        if(dinner){ids.push('dinner');Object.assign(meal,{start:'20:10',end:'20:40'})}
      }
    }
    const ack={date,version:++d.version,current:true,ids,duplicate:false,undoSeconds:undo?0:f.undoSeconds};
    responses.set(a.requestId,ack);
    return ack;
  }
  f.a=createAgent({getAccess:()=>f.grant,async invoke(key,arg){
    const tool=key.slice(7);
    calls.push(tool);f.before?.(tool,arg);
    const value=tool==='connect'?{diaryConnected:true,today:f.today,timezone:'Asia/Shanghai',desktopSync:{dayAdjustment:'explicit/1'}}:
      tool==='history'?{from:date,to:date,daily:[structuredClone(d)],daysWithRecords:1,truncated:false}:
      tool==='next_plan'?draft(arg.adjustDay):save(arg);
    f.after?.(tool,value);
    return value;
  }});
  return f;
}
const busy=(start,end)=>({id:'meeting',type:'忙碌',status:'待办',start,end});

function pendingTotals(f){
  f.d.meals=[{id:'legacy',slot:'其他',description:'桌面版当天合计（2 餐）',totals:{kcal:630}},
    {id:'rice',slot:'午餐',totals:{kcal:232}}];
  f.d.nutrition={meals:2,totals:{kcal:862},completed:false};
  f.edit=p=>{p.context.nutrition={actual:{kcal:862}}};
}
test('旧合计待核对时能单独调整和撤销训练，不返回混合预算',async t=>{
  const f=setup(t);
  pendingTotals(f);
  const meals=structuredClone(f.d.meals),p=await f.a.prepare(q);
  assert.equal(p.status,'preview');
  assert.equal(p.nutrition,null);
  assert.match(p.nutritionNotice,/当天合计/);
  assert.ok(!JSON.stringify(p).includes('862'));
  const r=await f.a.confirm(p,{...confirm,recordSleep:true});
  assert.equal(r.status,'saved');
  assert.equal(f.d.tasks[0].start,'19:30');
  assert.deepEqual(f.d.meals,meals);
  assert.equal((await f.a.undo(r,yes)).status,'saved');
  assert.equal(f.d.tasks[0].start,'17:00');
  assert.deepEqual(f.d.meals,meals);
});
test('有旧合计时拒绝旧服务联动挪动晚餐，餐食被其他终端改动也不能继续采纳',async t=>{
  for(const dinner of [true,false]){
    const f=setup(t,{dinner});
    pendingTotals(f);
    const p=await f.a.prepare(q);
    if(dinner)assert.ok(!p.writable);
    else{
      assert.equal(p.status,'preview');
      f.d.meals[1].totals.kcal=220;
      assert.equal((await f.a.confirm(p,confirm)).status,'conflict');
    }
    assert.equal(f.writes.length,0);
  }
});

test('确认前预览超时或核对中超时，不提交已失效的安排',async t=>{
  for(const step of ['before','history']){
    const f=setup(t),p=await f.a.prepare(q);
    assert.equal(p.status,'preview');
    if(step==='before')f.step(901);
    else f.before=key=>{if(key==='history')f.step(901)};
    assert.equal((await f.a.confirm(p,confirm)).status,'conflict');
    assert.equal(f.writes.length,0);
  }
});

test('首次采纳的预览超时后重读并提供新差异，原选择不再生效',async t=>{
  const f=setup(t),p=await f.a.prepare({...q,commute:15,lockDinner:true});
  f.step(900);
  let fresh;
  f.edit=view=>{fresh=structuredClone(view.constraints)};
  const r=await f.a.confirm(p,{...confirm,recordSleep:true});
  assert.equal(r.status,'conflict');assert.match(r.notice,/过期/);
  assert.equal(r.replan?.status,'preview');assert.equal(r.replan.writable,true);
  assert.equal(r.replan.options[0].after.clock,'19:30');
  assert.deepEqual(fresh,{clock:'19:30',minutes:35,sleep:5.5,commute:15,lockDinner:true});
  assert.equal(f.calls.filter(k=>k==='next_plan').length,2);
  assert.equal((await f.a.confirm(p,confirm)).status,'clarify');
  assert.equal(f.writes.length,0);assert.deepEqual(f.d.recovery,{});
  const updated=await f.a.confirm(r.replan,confirm);
  assert.equal(updated.status,'saved');assert.equal(updated.sleepChanged,false);
  assert.equal(f.writes.length,1);
  assert.doesNotMatch(JSON.stringify([r,updated]),/合成私密备注|[0-9a-f]{64}/);
});

test('重新试排期间跨日、换档案或撤销日程权限不展示草案',async t=>{
  for(const change of [f=>{f.today=tomorrow},f=>{f.grant.account='synthetic-2'},f=>{f.grant.write.clear()}]){
    const f=setup(t),p=await f.a.prepare(q);
    f.step(901);
    f.after=key=>{if(key==='next_plan')change(f)};
    const r=await f.a.confirm(p,confirm);
    assert.ok(['conflict','authorization'].includes(r.status));
    assert.equal(f.calls.filter(k=>k==='next_plan').length,2);
    assert.ok(!r.replan);assert.equal(f.writes.length,0);
  }
});

test('撤销只用服务回执里的剩余秒数，不能再领完整的十五分钟',async t=>{
  const f=setup(t);
  f.undoSeconds=4;
  const r=await f.a.confirm(await f.a.prepare(q),confirm);
  assert.equal(r.status,'saved');assert.equal(r.undoable,true);
  f.step(5);
  assert.equal((await f.a.undo(r,yes)).status,'conflict');
  assert.equal(f.writes.length,1);
});

test('回执核对已耗尽撤销时间，不再显示可撤销',async t=>{
  const f=setup(t),p=await f.a.prepare(q);
  f.undoSeconds=2;
  f.before=key=>{if(key==='history'&&f.writes.length)f.step(3)};
  const r=await f.a.confirm(p,confirm);
  assert.equal(r.status,'saved');assert.equal(r.undoable,false);
  assert.equal(f.writes.length,1);
});

test('明确相交的忙碌时段和缺起止的忙碌不生成可采纳方案',async t=>{
  for(const other of [busy('19:15','19:45'),busy('20:00','20:10'),busy('19:55'),busy()]){
    const f=setup(t,{other}),p=await f.a.prepare(q);
    assert.ok(!p.writable);
    assert.equal(f.writes.length,0);
  }
});

test('改期同时核对通勤和延后的晚餐，可接受恰好相接的安排',async t=>{
  for(const [start,end,allowed] of [['19:00','19:15',true],['19:15','19:25',false],
    ['20:05','20:10',true],['20:15','20:25',false],['20:40','21:30',true]]){
    const f=setup(t,{dinner:true,other:busy(start,end)});
    const p=await f.a.prepare({...q,commute:15});
    assert.equal(!!p.writable,allowed,start);
    assert.equal(f.writes.length,0);
  }
});

test('有冲突的会议和已过的就寝时间不能被方案省略',async t=>{
  for(const mode of ['noEnd','meetingDinner','bed']){
    const f=setup(t,{dinner:true});
    if(mode==='bed')f.edit=p=>{p.context.bedTime='20:15'};
    const meeting=mode==='meetingDinner'?{start:'20:10',end:'20:30'}:mode==='noEnd'?{}:undefined;
    const p=await f.a.prepare({...q,...meeting?{meeting}:{}});
    assert.ok(!p.writable,mode);
  }
});

test('只锁晚餐则重排不写入，另行同意记录睡眠只改睡眠，可撤销',async t=>{
  const f=setup(t,{dinner:true}),base=structuredClone(f.d.tasks);
  const choose={...confirm,lockDinner:true};
  const locked=await f.a.confirm(await f.a.prepare(q),choose);
  assert.equal(locked.writable,false);assert.equal(f.writes.length,0);
  const r=await f.a.confirm(await f.a.prepare(q),{...choose,recordSleep:true});
  assert.equal(r.status,'saved');assert.equal(r.sleepChanged,true);assert.equal(r.trainingChanged,false);
  assert.deepEqual(r.reminders,[]);assert.deepEqual(f.d.tasks,base);
  assert.equal(f.d.recovery.sleepHours,5.5);
  assert.equal((await f.a.undo(r,yes)).status,'saved');
  assert.deepEqual(f.d.tasks,base);assert.deepEqual(f.d.recovery,{});
  assert.ok(!JSON.stringify([locked,r,f.writes]).includes(marker));
  assert.ok(!JSON.stringify([locked,r]).includes(f.writes[0].adjustDay.token));
});

test('丢回执按原请求重试，保留单笔改期及撤销',async t=>{
  const f=setup(t,{dinner:true}),p=await f.a.prepare(q);
  f.after=key=>{if(key==='schedule')throw Error(marker)};
  const r=await f.a.confirm(p,{...confirm,recordSleep:true});
  assert.equal(r.status,'pending');assert.equal(f.d.version,2);
  f.after=null;
  const done=await f.a.retry(r,yes);
  assert.equal(done.status,'recovered');assert.equal(f.d.version,2);
  assert.deepEqual(f.writes[0],f.writes[1]);
  assert.equal((await f.a.undo(done,yes)).status,'saved');
  assert.equal(f.d.version,3);
  assert.ok(!JSON.stringify([r,done,f.writes]).includes(marker));
});

test('跨日、切换档案、撤权或接收范围变化后，撤销和重试均不写入',async t=>{
  for(const action of ['undo','retry'])for(const change of [
    f=>{f.today=tomorrow},f=>{f.grant.generation++},f=>{f.grant.account='synthetic-2'},
    f=>{delete f.grant.account},f=>{f.grant.revoked=true},f=>{f.grant.write.clear()}
  ]){
    const f=setup(t),p=await f.a.prepare(q);
    if(action==='retry')f.after=key=>{if(key==='schedule')throw Error(marker)};
    const r=await f.a.confirm(p,confirm);
    assert.equal(r.status,action==='retry'?'pending':'saved');
    f.after=null;change(f);
    const out=await f.a[action](r,yes);
    assert.ok(['conflict','authorization'].includes(out.status));assert.equal(f.writes.length,1);
    assert.ok(!JSON.stringify([r,out,p]).includes(marker));
  }
});

test('目标可从历史沿用，明示的今日目标冲突或锁定晚餐被改动时不提供可写预览',async t=>{
  const f=setup(t,{dinner:true});
  f.edit=p=>{p.context.goal='提升最大力量'};
  const p=await f.a.prepare(q);
  assert.equal(p.goal,'提升最大力量');assert.equal(p.writable,true);
  f.d.targets={goal:'增肌'};
  assert.equal((await f.a.prepare(q)).status,'conflict');
  f.d.targets.goal='提升最大力量';
  assert.equal((await f.a.prepare(q)).writable,true);
  const same=await f.a.prepare({...q,lockDinner:true});
  assert.equal(same.writable,false);assert.equal(f.writes.length,0);
});

test('已经受理后别的任务刚完成，提示按最新状态核对，不能重写或直接撤销',async t=>{
  const other={id:'another',type:'休息',status:'待办',start:'21:10',end:'21:25'};
  const f=setup(t,{other}),p=await f.a.prepare(q);
  f.after=key=>{if(key==='schedule'){f.d.version++;other.status='完成'}};
  const r=await f.a.confirm(p,confirm);
  assert.equal(r.status,'conflict');assert.equal(r.accepted,true);
  assert.equal(r.version,3);assert.ok(!r.undoable);assert.match(r.notice,/已受理/);
  assert.equal((await f.a.retry(r,yes)).status,'clarify');
  assert.equal((await f.a.undo(r,yes)).status,'clarify');
  assert.equal(f.writes.length,1);
});

test('改期回读丢失后，另一条任务变动不影响原回执已受理的事实',async t=>{
  const other={id:'another',type:'休息',status:'待办',start:'21:10',end:'21:25'};
  const f=setup(t,{other}),p=await f.a.prepare(q);
  f.after=key=>{if(key==='history'&&f.writes.length)throw Error(marker)};
  const pending=await f.a.confirm(p,confirm);
  assert.equal(pending.status,'pending');
  f.after=null;other.status='完成';f.d.version++;
  const r=await f.a.retry(pending,yes);
  assert.equal(r.status,'conflict');assert.equal(r.accepted,true);
  assert.equal(r.version,3);assert.match(r.notice,/已受理/);
  assert.equal(f.writes.length,1);
});

test('同内容但未取到该请求的重复回执，不能凭改期结果相同确认恢复',async t=>{
  const f=setup(t),p=await f.a.prepare(q);
  f.after=key=>{if(key==='schedule')throw Error(marker)};
  const r=await f.a.confirm(p,confirm);
  assert.equal(r.status,'pending');
  f.after=(key,res)=>{if(key==='schedule')res.duplicate=false};
  const outcome=await f.a.retry(r,yes);
  assert.equal(outcome.status,'conflict');assert.ok(!outcome.accepted);
  assert.equal(f.d.version,2);
});

test('服务端提示已受理但不再是当日最新版本，只读核对并保留现有日记',async t=>{
  const other={id:'another',type:'休息',status:'待办',start:'21:10',end:'21:25'};
  const f=setup(t,{other}),p=await f.a.prepare(q);
  f.after=key=>{if(key==='schedule')throw Error(marker)};
  const r=await f.a.confirm(p,confirm);
  f.after=(key,receipt)=>{
    if(key==='schedule'){
      f.d.version++;other.status='完成';
      receipt.current=false;receipt.undoSeconds=0;receipt.version=f.d.version;
    }
  };
  const refreshed=await f.a.retry(r,yes);
  assert.equal(refreshed.status,'conflict');assert.equal(refreshed.accepted,true);
  assert.equal(refreshed.version,3);assert.equal(f.writes.length,2);
  assert.equal(f.d.tasks[1].status,'完成');assert.ok(!refreshed.undoable);
});

test('已超出允许时间的重试先读日记，未落账也不再按原请求写入',async t=>{
  const f=setup(t),p=await f.a.prepare(q);
  f.before=key=>{if(key==='schedule')throw Error(marker)};
  const r=await f.a.confirm(p,confirm);
  assert.equal(r.status,'pending');
  f.before=null;f.step(910);
  const out=await f.a.retry(r,yes);
  assert.equal(out.status,'conflict');assert.equal(f.writes.length,0);
  assert.equal(f.d.version,1);
});

test('原更改无回执又有后续写入，重试核对日记但不替用户试排或宣布已受理',async t=>{
  for(const delay of [5,910]){
    const f=setup(t),p=await f.a.prepare(q);
    f.after=key=>{if(key==='schedule')throw Error(marker)};
    const pending=await f.a.confirm(p,confirm);
    f.after=null;f.d.version++;f.d.recovery.sleepHours=6;f.step(delay);
    const start=f.calls.length;
    const out=await f.a.retry(pending,yes);
    assert.equal(out.status,'conflict');assert.equal(out.version,3);
    assert.ok(!out.accepted&&!out.replan&&!out.undoable);
    assert.match(out.notice,/核对/);
    assert.ok(f.calls.slice(start).includes('history'));
    assert.ok(!f.calls.slice(start).includes('next_plan'));
    assert.equal(f.writes.length,1);
  }
});

test('首次回执缺项不能当作服务拒绝并提供新选择，重试须核对原请求',async t=>{
  for(const delay of [1,905]){
    const f=setup(t),p=await f.a.prepare(q);
    f.after=(key,result)=>{if(key==='schedule')result.ids=[]};
    const pending=await f.a.confirm(p,confirm);
    assert.equal(pending.status,'pending');assert.equal(f.d.version,2);
    f.after=null;f.step(delay);
    const r=await f.a.retry(pending,yes);
    assert.equal(r.status,'conflict');
    assert.ok(!r.replan&&!r.accepted&&!r.undoable);
    assert.match(r.notice,/核对/);
    assert.equal(f.calls.filter(k=>k==='next_plan').length,1);
    assert.equal(f.writes.length,delay>900?1:2);
    if(f.writes.length===2)assert.deepEqual(f.writes[0],f.writes[1]);
    assert.equal(f.d.version,2);
  }
});

test('训练、固定待办与就寝时间都参与碰撞核对，跳过的任务不占用时间',async t=>{
  for(const [other,allowed] of [
    [{id:'rest',type:'休息',status:'待办',start:'19:45',end:'20:30'},false],
    [{id:'bed',type:'就寝',status:'待办',start:'20:00'},false],
    [{id:'walk',type:'训练',status:'待办',start:'19:10',slotMinutes:45},false],
    [{id:'free',type:'忙碌',status:'跳过',start:'19:45',end:'20:30'},true],
    [{id:'walk',type:'训练',status:'待办',start:'19:00',end:'19:30'},true]
  ]){
    const f=setup(t,{other});
    assert.equal(!!(await f.a.prepare(q)).writable,allowed,other.type);
    assert.equal(f.writes.length,0);
  }
});

test('任务待办但时段另有完成、跳过或在练证据时不允许重排',async t=>{
  for(const slotStatus of ['planned','done','skipped','active']){
    const f=setup(t);
    f.d.tasks[0].slotStatus=slotStatus;
    const p=await f.a.prepare(q);
    assert.equal(!!p.writable,slotStatus==='planned',slotStatus);
    assert.equal(f.writes.length,0);
  }
});

test('已开始或封账的晚餐不移动，旧服务未标开始但没有其他实吃证据仍可改期',async t=>{
  for(const state of ['started','closed','slot','legacy','lunch','actual','linked']){
    const f=setup(t,{dinner:true});
    if(state==='slot')f.d.tasks[1].slotStatus='active';
    if(['lunch','actual','linked','closed'].includes(state)){
      const actual={kcal:700,protein:40,carbs:90,fat:20};
      const none={kcal:null,protein:null,carbs:null,fat:null},completed=state==='closed';
      const budget={date,mealCount:1,estimated:false,completed,targetMode:null,status:'complete',actual,
        completeByNutrient:{kcal:true,protein:true,carbs:true,fat:true},plans:[],released:null,
        targets:none,remaining:none,available:none,knownRemaining:none,knownAvailable:none,
        reserved:{kcal:0,protein:0,carbs:0,fat:0}};
      f.d.meals=[{id:'actual-meal',slot:state==='actual'?'晚餐':'午餐',
        ...(state==='linked'?{taskId:'dinner'}:{}),totals:actual}];
      f.d.nutrition={meals:1,totals:actual,completed,budget};
    }
    f.edit=p=>{
      if(f.d.nutrition)p.context.nutrition=structuredClone(f.d.nutrition.budget);
      if(state==='started')p.context.tasks[1].started=true;
      if(state==='legacy')delete p.context.tasks[1].started;
    };
    assert.equal(!!(await f.a.prepare(q)).writable,['legacy','lunch'].includes(state),state);
    assert.equal(f.writes.length,0);
  }
});

test('晚餐提前不早于当前时间与原定的较早晚餐界限，允许恰好在界限上开始',async t=>{
  for(const [original,readAt,proposed,allowed] of [
    ['19:45','09:30','16:59',false],['19:45','09:30','17:00',true],
    ['19:45','17:40','17:30',false],['19:45','17:40','17:40',true],
    ['16:00','09:30','15:59',false],['16:00','09:30','16:15',true]
  ]){
    const f=setup(t,{dinner:true});
    Object.assign(f.d.tasks[1],{start:original,end:original==='16:00'?'16:30':'20:15'});
    f.edit=(p,o)=>{
      p.readAt=readAt;
      o.before.dinner=o.reminders[1].from=original;
      o.after.dinner=o.reminders[1].to=proposed;
    };
    assert.equal(!!(await f.a.prepare(q)).writable,allowed,original+' → '+proposed);
    assert.equal(f.writes.length,0);
  }
});

test('同前缀训练任务只锁有实绩的那一场',async t=>{
  for(const owner of ['lift','lift-other']){
    const other={id:'lift-other',type:'训练',status:'待办',start:'09:00',end:'10:00',
      movements:[{name:'平板卧推',sets:2,reps:5,kg:60}]};
    const f=setup(t,{other});
    f.d.workouts=[{id:'set-row',stepKey:owner+'-1-1',name:'平板卧推',sets:1,reps:5,kg:60,
      completedSets:1,volumeKg:300}];
    f.d.training={completedSets:1,workSets:1,volumeKg:300,durationMinutes:0,distanceM:0};
    f.edit=p=>{p.context.completedSets=1;p.context.tasks[1].started=owner===other.id};
    const p=await f.a.prepare({...q,taskId:'lift'});
    assert.equal(!!p.writable,owner===other.id,owner);
    assert.equal(f.writes.length,0);
  }
});

test('已受理的首张回执恰逢后续更改，按原版本和最新版本一起核对',async t=>{
  const f=setup(t),p=await f.a.prepare(q);
  f.after=(key,receipt)=>{
    if(key==='schedule'){
      f.d.version++;f.d.recovery.sleepHours=6;
      receipt.current=false;receipt.undoSeconds=0;
    }
  };
  const result=await f.a.confirm(p,confirm);
  assert.equal(result.status,'conflict');assert.equal(result.accepted,true);
  assert.equal(result.version,3);
  assert.equal(f.writes.length,1);assert.equal(f.d.recovery.sleepHours,6);
});

test('已受理但回读延迟，原回执剩余时间到期后重试只读不再允许撤销',async t=>{
  const f=setup(t),p=await f.a.prepare(q);
  f.undoSeconds=5;
  f.after=key=>{if(key==='history'&&f.writes.length)throw Error(marker)};
  const pending=await f.a.confirm(p,confirm);
  assert.equal(pending.status,'pending');
  f.after=null;f.step(7);
  const r=await f.a.retry(pending,yes);
  assert.equal(r.status,'recovered');assert.equal(r.undoable,false);
  assert.equal(f.writes.length,1);
});

test('撤销等候日记核对时过期，不能继续发出变更',async t=>{
  const f=setup(t);
  f.undoSeconds=5;
  const saved=await f.a.confirm(await f.a.prepare(q),confirm);
  f.before=key=>{if(key==='history')f.step(6)};
  assert.equal((await f.a.undo(saved,yes)).status,'conflict');
  assert.equal(f.writes.length,1);
});

test('取完待办后恰好跨过午夜，不发过期变更',async t=>{
  const f=setup(t),p=await f.a.prepare(q);
  f.after=key=>{if(key==='history')f.today=tomorrow};
  assert.equal((await f.a.confirm(p,confirm)).status,'conflict');
  assert.equal(f.writes.length,0);
});

test('保留明示的训练目标，不泄露未知目标或复盘附文',async t=>{
  const f=setup(t);
  f.d.targets={goal:'增肌'};
  f.edit=p=>{p.context.goal=marker;p.context.kit=['健身房',marker]};
  const view=await f.a.prepare(q);
  assert.equal(view.goal,'增肌');
  assert.deepEqual(view.kit,['健身房']);
  assert.ok(!JSON.stringify(view).includes(marker));
});
