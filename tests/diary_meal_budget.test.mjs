// Synthetic host with no transport. Read, confirm, re-read and undo are separate operations.
import assert from 'node:assert/strict';
import test from 'node:test';
import {createTraining} from '../integrations/chatgpt/diary-training.mjs';

const date='2026-08-20',yes={confirm:true},swap={slot:'晚餐',replace:'晚餐'};
const targets={kcal:2200,protein:200,carbs:240,fat:80},actual={kcal:800,protein:50,carbs:105,fat:20};
const zero={kcal:0,protein:0,carbs:0,fat:0},none={kcal:null,protein:null,carbs:null,fat:null};
const calculate=(a,b,sign)=>Object.fromEntries(Object.keys(targets).map(k=>[k,Math.round((a[k]+sign*b[k])*100)/100]));
const rice={name:'米饭',foodId:1,grams:100},fish={name:'清蒸鱼',foodId:15,grams:560};
const nutrition={1:{kcal:116,protein:2.6,carbs:25.9,fat:.3},15:{kcal:700,protein:123.2,carbs:0,fat:22.4}};
const names={晚餐:'dinner',午餐:'lunch'};
const menu=(slot,item)=>({type:'用餐',title:slot+' · '+item.name,meal:{slot,items:[item]}});
const dinner={...menu('晚餐',fish),start:'18:15',end:'19:00',id:'task-d',status:'待办'};
const fixture=({empty=false,legacy=false}={})=>{
  const writes=[],reads=[],tasks=empty?[]:[structuredClone(dinner)];
  const access={generation:1,tools:['connect','history','nutrition','diet_plan','schedule','correct'].map(x=>'bytime_'+x),
    write:new Set(['bytime_schedule','bytime_correct'])};
  let version=5;
  const meals=empty?[]:[{id:'m-1',slot:'早餐',totals:actual}];
  function ledger(replace){
    const plans=tasks.map(t=>({key:names[t.meal.slot],name:t.meal.slot,start:t.start??null,end:t.end??null,
      totals:nutrition[t.meal.items[0].foodId]}));
    const held=plans.filter(p=>p.name!==replace);
    const reserved=held.reduce((n,p)=>calculate(n,p.totals,1),zero);
    const remaining=empty?none:calculate(targets,actual,-1);
    const available=calculate(empty?targets:remaining,reserved,-1);
    return {date,targets,targetMode:'固定',actual:empty?none:actual,remaining,reserved,available,
      knownRemaining:remaining,knownAvailable:empty?none:available,estimated:false,completed:false,
      status:empty?'empty':'complete',mealCount:meals.length,completeByNutrient:Object.fromEntries(Object.keys(targets).map(k=>[k,!empty])),
      plans:held,released:plans.find(p=>p.name===replace)??null};
  }
  const f={writes,reads,access,tasks};
  function read(name,args){
    if(name==='connect')return {diaryConnected:true,today:date,timezone:'Asia/Shanghai'};
    if(name==='nutrition')return {date,version,meals};
    if(name==='history'){
      const day={date,version,tasks,meals};
      if(!empty||tasks.length&&!legacy){
        day.nutrition={meals:meals.length,completed:false,totals:empty?none:actual};
        if(!legacy)day.nutrition.budget=ledger();
      }
      return {from:date,to:date,truncated:false,daily:tasks.length||!empty?[day]:[]};
    }
    assert.equal(name,'diet_plan');
    const budget=ledger(args.replace),slot=args.slot??'午餐';
    const nutrients=nutrition[1];
    return {date,version,status:'ready',info:{remaining:empty?targets:budget.remaining,meals:meals.length,totals:empty?none:actual},
      ...(!legacy?{budget,reserved:budget.reserved,available:budget.available,
        scheduled:tasks.map(t=>({...t.meal,id:t.id,title:t.title,totals:nutrition[t.meal.items[0].foodId],
          ...(t.start?{start:t.start,end:t.end}:{}),...(t.note?{note:t.note}:{})}))}:{}),
      plans:[{slot,nutrients,items:[{...rice,nutrients,possibleAllergens:[]}],task:menu(slot,rice)}]};
  }
  f.agent=createTraining({getAccess:()=>access,invoke:async(tool,args)=>{
    const name=tool.slice(7);
    if(!['correct','schedule'].includes(name)){
      reads.push({name,args});const r=structuredClone(read(name,args));f.edit?.(name,r);return r;
    }
    writes.push({name,args});
    assert.equal(args.version,version);
    const id=name==='schedule'?'task-l':args.id;
    const row={...structuredClone(name==='schedule'?args.tasks[0]:args.task),id,status:'待办'};
    if(name==='schedule')tasks.push(row);
    else tasks.splice(tasks.findIndex(t=>t.id===id),1,...(args.action==='撤销'?[]:[row]));
    return {date,version:++version,ids:[id],duplicate:false};
  }});
  return f;
};

test('区分剩余、预留与可安排，普通采纳和撤销只变动对应预留',async()=>{
  for(const empty of [false,true]){
    const f=fixture({empty}),a=f.agent;
    const p=await a.dietPlan({slot:'午餐'});
    assert.equal(p.status,'preview');
    assert.equal(p.remaining.kcal,empty?null:1400);
    assert.equal(p.reserved.kcal,empty?0:700);
    assert.equal(p.available.kcal,empty?2200:700);
    const staged=await a.prepare({action:'adopt',plan:p,slot:'午餐'});
    assert.equal(staged.status,'preview');
    assert.equal(f.writes.length,0);
    const done=await a.confirm(staged,yes);
    assert.equal(done.status,'saved');
    assert.equal(done.budget.available.kcal,empty?2084:584);
    assert.equal((await a.undo(done,yes)).status,'saved');
    assert.deepEqual(f.tasks,empty?[]:[dinner]);
  }
});

test('换餐须明确、同餐次、同版本、可更正，保留原时段且可以撤销',async()=>{
  const f=fixture(),a=f.agent;
  f.access.write.delete('bytime_schedule');
  assert.equal((await a.dietPlan({slot:'午餐',replace:'晚餐'})).status,'clarify');
  const p=await a.dietPlan(swap);
  assert.equal(p.status,'preview');
  assert.equal(p.canAdopt,true);
  assert.equal(p.budget.released.name,'晚餐');
  assert.equal(p.available.kcal,1400);
  assert.equal(p.reserved.kcal,0);
  const request={action:'adopt',plan:p,slot:'晚餐'};
  assert.notEqual((await a.prepare({...request,slot:'午餐'})).status,'preview');
  assert.notEqual((await a.prepare({...request,start:'19:30'})).status,'preview');
  const staged=await a.prepare(request);
  assert.equal(staged.status,'preview');
  assert.equal(staged.original.meal.items[0].grams,560);
  assert.equal(staged.task.start,'18:15');
  assert.notEqual((await a.confirm(staged,{confirm:false})).status,'saved');
  assert.equal(f.writes.length,0);
  const done=await a.confirm(staged,yes);
  assert.equal(done.status,'saved');
  assert.equal(done.budget.reserved.kcal,116);
  assert.equal(f.writes[0].name,'correct');
  assert.equal(f.tasks.length,1);
  assert.equal(f.tasks[0].id,dinner.id);
  assert.equal(f.tasks[0].end,dinner.end);
  assert.notEqual((await a.confirm(staged,yes)).status,'saved');
  assert.equal((await a.undo(done,yes)).status,'saved');
  assert.deepEqual(f.tasks,[dinner]);
});

test('拒绝过期或算错的预留，隐藏自定义备注和标题，不把它们当作写入参数',async()=>{
  for(const mutate of [r=>r.budget.date='2026-08-19',r=>r.budget.available.kcal++,
    r=>r.budget.knownRemaining.fat=0,r=>r.budget.released.name='午餐',
    r=>r.budget.released.totals.protein++,r=>r.scheduled[0].id='格式不合法']){
    const f=fixture();f.edit=(n,r)=>{if(n==='diet_plan')mutate(r)};
    assert.equal((await f.agent.dietPlan(swap)).status,'conflict');
    assert.equal(f.writes.length,0);
  }
  for(const field of ['note','title']){
    const f=fixture();f.tasks[0][field]='合成私人标记';
    const p=await f.agent.dietPlan(swap);
    assert.doesNotMatch(JSON.stringify(p),/合成私人标记/);
    assert.notEqual((await f.agent.prepare({action:'adopt',slot:'晚餐',plan:p})).status,'preview');
    assert.equal(f.writes.length,0);
  }
  const f=fixture(),p=await f.agent.dietPlan(swap);
  const staged=await f.agent.prepare({action:'adopt',slot:'晚餐',plan:p});
  f.edit=(n,r)=>{if(n==='diet_plan')r.scheduled[0].id='task-alt'};
  assert.equal((await f.agent.confirm(staged,yes)).status,'conflict');
  assert.equal(f.writes.length,0);
});

test('旧服务保留普通采纳，但不能把替换请求变成新增任务',async()=>{
  const f=fixture({legacy:true});
  const plan=await f.agent.dietPlan({slot:'午餐'});
  assert.equal(plan.status,'preview');
  assert.equal(plan.remaining.kcal,1400);
  assert.equal(plan.available.kcal,null);
  const draft=await f.agent.prepare({action:'adopt',plan,slot:'午餐'});
  assert.equal((await f.agent.confirm(draft,yes)).status,'saved');
  assert.equal((await f.agent.dietPlan(swap)).status,'unsupported');
  assert.equal(f.writes.length,1);
});

test('同版本下配餐与日记不符也拦截，确认前核对原始营养值、餐次和所有待办',async()=>{
  for(const change of [d=>delete d.nutrition.budget,d=>d.tasks[0].meal.items[0].grams=400,
    d=>d.tasks[0].start='17:00',d=>d.tasks.splice(0),d=>d.nutrition.completed=true,
    d=>{d.meals[0].totals.carbs=12;d.nutrition.totals.carbs=12;},
    d=>d.nutrition.budget.estimated=true]){
    const f=fixture(),plan=await f.agent.dietPlan({slot:'午餐'});
    f.edit=(n,r)=>{if(n==='history')change(r.daily[0])};
    const request=await f.agent.prepare({action:'adopt',plan,slot:'午餐'});
    assert.equal(request.status,'conflict');
    assert.equal(f.writes.length,0);
  }
});

test('授权撤回、预算超支和附带的其他日期不能触发确认替换',async()=>{
  for(const change of [r=>r.scheduled[0].date='2026-08-21',
    r=>r.budget.released.date='2026-08-21',r=>r.plans[0].items[0].date='2026-08-21',
    r=>r.info.completed=true,r=>r.budget.reserved.fat=-1,
    r=>{r.plans[0].items[0].grams=3000;r.plans[0].task.meal.items[0].grams=3000;}]){
    const f=fixture();
    f.edit=(n,r)=>{if(n==='diet_plan')change(r)};
    assert.equal((await f.agent.dietPlan(swap)).status,'conflict');
    assert.equal(f.writes.length,0);
  }
  const f=fixture(),plan=await f.agent.dietPlan(swap);
  const request=await f.agent.prepare({action:'adopt',plan,slot:'晚餐'});
  f.access.write.delete('bytime_correct');
  assert.equal((await f.agent.confirm(request,yes)).status,'authorization');
  assert.equal(f.writes.length,0);
});

test('日记回执缺少预留变动或改变实吃时，拒绝报告成功，不重复写入',async()=>{
  for(const change of [d=>d.nutrition.budget.plans.splice(0),d=>d.nutrition.budget.actual.protein++,
    d=>{d.meals[0].totals.protein++;d.nutrition.totals.protein++}]){
    const f=fixture(),plan=await f.agent.dietPlan(swap);
    const request=await f.agent.prepare({action:'adopt',plan,slot:'晚餐'});
    f.edit=(n,r)=>{if(n==='history'&&f.writes.length)change(r.daily[0])};
    assert.equal((await f.agent.confirm(request,yes)).status,'conflict');
    assert.notEqual((await f.agent.confirm(request,yes)).status,'saved');
    assert.equal(f.writes.length,1);
  }
});

test('完全预留或预留待核对是明确状态，不当作连接错误',async()=>{
  for(const status of ['reserved','reservation_missing']){
    const f=fixture();
    f.edit=(n,r)=>{if(n==='diet_plan'){r.status=status;r.plans=[]}};
    const plan=await f.agent.dietPlan();
    assert.equal(plan.status,'preview');
    assert.equal(plan.canAdopt,false);
    assert.ok(plan.note);
    assert.equal(f.writes.length,0);
  }
});
