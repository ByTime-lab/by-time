// A disconnected in-memory host. No live user, transport, files or API.
import assert from 'node:assert/strict';
import test from 'node:test';
import {createTraining} from '../integrations/chatgpt/diary-training.mjs';
import {createDiary} from '../integrations/chatgpt/diary-client.mjs';

const date='2023-04-05', marker='不应跨工具的合成文字';
const yes={confirm:true}, movement={name:'平板卧推',sets:1,reps:5,kg:30};
const log={action:'log',workouts:[movement]};
function fixture(){
  const writers=['log_day','schedule','correct','update_meals'];
  const tools=['connect','history','profile','next_plan','diet_plan','estimate_meal',...writers].map(n=>'bytime_'+n);
  const access={tools,account:'sample-a',generation:3,write:new Set(writers.map(n=>'bytime_'+n))};
  const calls=[];
  const f={access,calls,version:1,writes:()=>calls.filter(c=>writers.includes(c.name))};
  const profile=()=>({date,asOf:date,version:f.version,goals:{goal:'提升力量'},
    measurements:{weightKg:{date,value:72}},nutrition:{missing:['年龄',marker]}});
  const host={getAccess:()=>access,invoke(tool,args){
    const name=tool.slice('bytime_'.length);
    calls.push({name,args});
    const custom=f.before?.(name,args);
    if(custom!==undefined)return custom;
    const d={date,version:f.version,recovery:{sleepHours:7},workouts:[],tasks:[],meals:[]};
    const item={foodId:1,name:'米饭',grams:100};
    const nutrients={kcal:116,protein:2.6,carbs:25.9,fat:.3};
    let value;
    switch(name){
      case 'connect':return {today:date,timezone:'Asia/Shanghai',diaryConnected:true};
      case 'history':value={from:date,to:date,daily:[d],daysWithRecords:1,truncated:false};break;
      case 'profile':value=profile();break;
      case 'next_plan':value={date,asOf:date,kind:'只读草案',profile:profile(),
        readiness:{pain:false,sleepDates:[date],meanSleepHours:7,fatigue:4,reasons:[marker]},
        training:{date,method:'基础安排',referenceDays:[date],message:marker,methodReason:marker,
          available:{windows:['14:00–15:00',marker]},movements:[{...movement,reason:['参考已记组数',marker]}]}};break;
      case 'diet_plan':value={date,version:f.version,status:'ready',message:marker,targetSource:marker,
        plans:[{slot:'午餐',nutrients,items:[{...item,nutrients,possibleAllergens:[]}],
          task:{title:'午餐 · 米饭',type:'用餐',meal:{slot:'午餐',items:[item]}}}]};break;
      default:return {error:true};
    }
    f.after?.(name,value);
    return value;
  }};
  f.training=createTraining(host);
  f.diary=createDiary(host);
  return f;
}

test('工具抛出不稳定的错误码或代理异常时，不执行读取器也不暴露异常内容',async()=>{
  let reads=0;
  const trap=()=>{reads++;throw Error(marker)};
  for(const failure of [{get code(){return reads++?marker:'authorization'}},{get code(){return trap()}},
    new Proxy({},{getPrototypeOf:trap,getOwnPropertyDescriptor:trap,get:trap}),{code:'authorization'}]){
    const f=fixture();
    f.before=()=>{throw failure};
    for(const op of [()=>f.training.profile(),()=>f.diary.said('记午餐米饭100克')]){
      const outcome=await op();
      assert.equal(outcome.status,'failed');
      assert.ok(!JSON.stringify(outcome).includes(marker));
    }
  }
  assert.equal(reads,0);
});

test('明细里的档案不符、权限撤销与过期证据不能出现在训练摘要或成为计划依据',async()=>{
  for(const flag of [{account:'sample-b'},{revoked:true},{allowed:false},{stale:true}]){
    for(const entry of ['profile','nextPlan','dietPlan','prepare']){
      const f=fixture();
      f.after=(tool,reply)=>{
        if(tool==='profile')Object.assign(reply.measurements.weightKg,flag);
        if(tool==='next_plan')Object.assign(reply.profile.nutrition,flag);
        if(tool==='diet_plan')Object.assign(reply.plans[0].items[0].nutrients,flag);
        if(tool==='history')reply.daily[0].recovery.source={...flag};
      };
      const result=entry==='prepare'?await f.training.prepare(log):await f.training[entry]();
      assert.ok(['authorization','conflict'].includes(result.status));
      assert.equal(result.measurements,undefined);
      assert.equal(result.plans,undefined);
      assert.equal(f.writes().length,0);
    }
  }
});

test('餐食的单项食材及估算明细须与当前档案一致，越权时禁止新增或改量',async()=>{
  for(const editing of [true,false]){
    for(const flag of [{account:'sample-b'},{authorized:false},{revoked:true}]){
      const f=fixture();
      const item={name:'米饭',foodId:1,grams:100};
      f.before=name=>{
        if(name==='history'){
          const meals=editing?[{id:'sample-m',slot:'午餐',items:[{...item,...flag}],totals:{kcal:116}}]:[];
          return {from:date,to:date,truncated:false,daily:[{date,version:1,recovery:{},tasks:[],workouts:[],meals,
            ...(editing?{nutrition:{meals:1,totals:{kcal:116}}}:{})}]};
        }
        if(name==='estimate_meal'){
          return {items:[{...item,grams:125,...(editing?{}:flag)}],totals:{kcal:145}};
        }
      };
      const result=await f.diary.said(editing?'午餐米饭改成125克':'记午餐米饭125克');
      assert.equal(f.writes().length,0);
      assert.equal(f.calls.some(c=>c.name==='estimate_meal'),!editing);
      assert.ok(['authorization','rejected','conflict'].includes(result.status));
    }
  }
});

test('调用方的隐藏内容、稀疏列表及多余数组属性不传到读取工具',async()=>{
  let reads=0;
  const hidden=Object.defineProperty(['米饭'],'meta',{value:marker});
  const accessor=Object.defineProperty(['米饭'],0,{get(){reads++;return '米饭'}});
  for(const pantry of [hidden,accessor,Object.assign(['米饭'],{auxiliary:marker}),
    Object.assign(['米饭'],{[Symbol('tag')]:marker}),Array(1)]){
    const f=fixture();
    const reply=await f.training.dietPlan({kitchen:{pantry}});
    assert.equal(reply.status,'clarify');
    assert.equal(f.calls.length,0);
  }
  assert.equal(reads,0);
  const f=fixture();
  const result=await f.training.dietPlan({kitchen:{pantry:['米饭']}});
  assert.equal(result.status,'preview');
  assert.deepEqual(f.calls.at(-1).args.kitchen.pantry,['米饭']);
});

test('宿主数组的附属属性不得出现在结果对象或被带入采纳请求',async()=>{
  for(const [method,select] of [['nextPlan',v=>v.readiness.sleepDates],
    ['nextPlan',v=>v.training.referenceDays],['dietPlan',v=>v.plans[0].task.meal.items]]){
    const f=fixture();
    f.after=(_,reply)=>{select(reply).metadata=marker};
    const reply=await f.training[method]();
    assert.equal(reply.status,'conflict');
    assert.equal(f.writes().length,0);
  }
});

test('已核对术语与数值可读，来源和说明中的任意原文不进入预览',async()=>{
  const f=fixture();
  const profile=await f.training.profile();
  const plan=await f.training.nextPlan();
  const diet=await f.training.dietPlan();
  assert.deepEqual(profile.nutrition.missing,['年龄']);
  assert.equal(plan.method,'基础安排');
  assert.deepEqual(plan.windows,['14:00–15:00']);
  assert.deepEqual(plan.movements[0].reason,['参考已记组数']);
  assert.ok(plan.reasons.some(x=>x.includes('7 小时')));
  assert.ok(!JSON.stringify([profile,plan,diet]).includes(marker));
  assert.equal(diet.plans[0].items[0].name,'米饭');
});

test('体重与身高越界应拒绝，允许本机定义的有效边界',async()=>{
  for(const [field,value,accepted] of [['weightKg',450,true],['weightKg',451,false],
    ['heightCm',70,true],['heightCm',500,false],['age',18.5,false],['waistCm',200,true]]){
    const f=fixture();
    f.after=(_,r)=>{r.measurements[field]={value,date}};
    assert.equal((await f.training.profile()).status,accepted?'read':'conflict');
  }
});

test('授权暂停、工具移除、过期与版本回退，旧确认不会在恢复后复活',async()=>{
  for(const [stop,resume] of [
    [f=>f.access.revoked=true,f=>f.access.revoked=false],
    [f=>f.access.write.clear(),f=>f.access.write.add('bytime_log_day')],
    [f=>f.access.tools.splice(f.access.tools.indexOf('bytime_log_day'),1),f=>f.access.tools.push('bytime_log_day')],
    [f=>f.version++,f=>f.version--],
  ]){
    const f=fixture();
    const preview=await f.training.prepare(log);
    assert.equal(preview.writable,true);
    stop(f);
    assert.ok(['authorization','unsupported','conflict'].includes((await f.training.confirm(preview,yes)).status));
    resume(f);
    await f.training.confirm(preview,yes);
    assert.equal(f.writes().length,0);
  }
});

test('确认字段必须是显式布尔属性，拒绝读取器、额外属性与继承值',async()=>{
  const f=fixture();
  const draft=await f.training.prepare(log);
  let reads=0;
  for(const approval of [{get confirm(){reads++;return true}},Object.create(yes),
    Object.defineProperty({confirm:true},'side',{value:marker}),{confirm:true,extra:true}]){
    assert.equal((await f.training.confirm(draft,approval)).status,'clarify');
  }
  assert.equal(reads,0);
  assert.equal(f.writes().length,0);
  await f.training.confirm(draft,yes);
  assert.equal(f.writes().length,1);
});

test('临时恢复排课权限不提升只读预览，也不能用失效草案重新排课',async()=>{
  for(const readOnly of [true,false]){
    const f=fixture();
    if(readOnly)f.access.write.delete('bytime_schedule');
    const plan=await f.training.nextPlan();
    assert.equal(plan.canAdopt,!readOnly);
    const adopt=()=>f.training.prepare({action:'adopt',plan});
    if(!readOnly){
      const draft=await adopt();
      f.access.write.delete('bytime_schedule');
      assert.equal((await f.training.confirm(draft,yes)).status,'authorization');
    }
    f.access.write.add('bytime_schedule');
    const stale=await adopt();
    assert.ok(['authorization','conflict','clarify'].includes(stale.status));
    await f.training.confirm(stale,yes);
    assert.equal(f.writes().length,0);
    const fresh=await f.training.nextPlan();
    await f.training.confirm(await f.training.prepare({action:'adopt',plan:fresh}),yes);
    assert.equal(f.writes().length,1);
  }
});

test('未核实写入的旧回执在撤权后不可恢复重试',async()=>{
  const f=fixture();
  f.before=name=>{if(name==='log_day')throw Error(marker)};
  const pending=await f.training.confirm(await f.training.prepare(log),yes);
  assert.equal(pending.status,'pending');
  assert.ok(!JSON.stringify(pending).includes(marker));
  f.access.write.clear();
  assert.equal((await f.training.retry(pending,yes)).status,'authorization');
  f.access.write.add('bytime_log_day');
  await f.training.retry(pending,yes);
  assert.equal(f.writes().length,1);
});

test('断线时第二个窗口不能重复采纳同一份计划，只能用绑定原请求的回执重试',async()=>{
  const f=fixture();
  f.before=name=>{if(name==='schedule')throw Error(marker)};
  const plan=await f.training.nextPlan();
  const adopt=()=>f.training.prepare({action:'adopt',plan});
  const first=await adopt(),second=await adopt();
  const receipt=await f.training.confirm(first,yes);
  assert.equal(receipt.status,'pending');
  assert.equal((await f.training.confirm(second,yes)).status,'conflict');
  assert.equal((await adopt()).status,'conflict');
  assert.equal(f.writes().length,1);
  await f.training.retry(receipt,yes);
  assert.equal(f.writes().length,2);
  assert.deepEqual(f.writes()[0],f.writes()[1]);
});

test('训练任务允许常用编号，拒绝把电话样式数字与身份文本当作任务编号',async()=>{
  for(const [id,accept] of [['task-1',true],['desk_'+date,true],['a'.repeat(32),true],
    ['00000000-0000-0000-0000-000000000000',true],['139'+'0000'+'0000',false],
    ['token'+'-fixture',false]]){
    const f=fixture();
    f.before=name=>name==='history'?{from:date,to:date,truncated:false,daysWithRecords:1,
      daily:[{date,version:1,tasks:[{id,type:'训练',status:'待办',movements:[movement]}]}]}:undefined;
    const result=await f.training.schedule();
    assert.equal(result.status,accept?'read':'conflict');
    if(accept)assert.equal(result.tasks[0].id,id);
  }
});
