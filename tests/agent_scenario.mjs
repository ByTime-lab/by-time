// Synthetic tool boundary, also used by the utterance study. No network or model.
import assert from 'node:assert/strict';
import {foodName,values} from '../integrations/chatgpt/diary-food.mjs';

export const today='2026-06-21',yesterday='2026-06-20';
export const part=(foodId,grams)=>({foodId,grams,name:foodName(foodId)});
const slots=['早餐','午餐','晚餐','加餐','其他'],codes=['breakfast','lunch','dinner','snack','other'];
const tools='connect history nutrition log_day estimate_meal update_meals correct'.split(' ');
const writes=new Set(['bytime_log_day','bytime_update_meals','bytime_correct']);
const cap=()=>({generation:1,tools:tools.map(k=>'bytime_'+k),write:new Set(writes),
  inputSchemas:{bytime_log_day:{properties:{version:{type:'integer',minimum:0},taskId:{type:'string'},occurrence:{type:'string'}}}}});
export const targets={kcal:2200,protein:150,carbs:260,fat:80};
const all=fn=>Object.fromEntries(Object.keys(targets).map(k=>[k,fn(k)]));
const compute=(rows,net=false)=>all(k=>rows.reduce((sum,r)=>sum+Math.round(r.totals[k]*100)*(net?-1:1),net?targets[k]*100:0)/100);
function project(d){
  const {date,version,meals,tasks}=d;
  const plans=tasks.filter(t=>t.status==='待办'&&t.meal).map(t=>({
    name:t.meal.slot,key:codes[slots.indexOf(t.meal.slot)],start:t.start??null,end:t.end??null,totals:values(t.meal.items)}));
  const empty=!meals.length,none=all(()=>null),actual=empty?none:compute(meals);
  const remaining=empty?none:compute(meals,true),available=compute([...meals,...plans],true);
  const budget={date,targetMode:'固定',targets,actual,remaining,available,knownRemaining:remaining,
    knownAvailable:empty?none:available,completeByNutrient:all(()=>!empty),completed:false,estimated:false,
    status:empty?'empty':'complete',mealCount:meals.length,plans,reserved:compute(plans),released:null};
  return {date,version,meals,tasks,nutrition:{meals:meals.length,totals:actual,remaining,completed:false,budget}};
}
export function scenario(){
  let access=cap(),counter=0;
  const store=new Map(),replays=new Map(),calls=[];
  function day(date=today){
    if(!store.has(date))store.set(date,{date,version:0,meals:[],tasks:[],links:new Map()});
    return store.get(date);
  }
  const log=(items=[part(1,200)],slot='午餐',date=today,extra={})=>{
    const d=day(date),id='meal-'+(++counter);
    d.meals.push({id,items:structuredClone(items),slot,totals:values(items),...extra});
    d.version++;
    return id;
  };
  const plan=(items=[part(15,560)],slot='晚餐',date=today)=>{
    const d=day(date),id='task-'+(++counter);
    d.tasks.push({type:'用餐',title:'合成待办',id,status:'待办',meal:{slot,items}});
    d.version++;
    return id;
  };
  const f={day,log,plan,calls,today,access:()=>access,switch:()=>{access=cap()},
    writes:()=>calls.filter(c=>writes.has('bytime_'+c.name))};
  function snapshot(name,q){
    const date=q.date??q.end,d=day(date);
    if(name==='connect')return {diaryConnected:true,today:f.today,timezone:'Asia/Shanghai'};
    if(name==='history')return {from:date,to:date,daily:d.meals.length||d.tasks.length?[project(d)]:[],truncated:false};
    if(name==='nutrition')return {date,version:d.version,meals:d.meals};
    if(name==='estimate_meal'){
      const items=q.items.map(i=>i.foodId?i:part([1,2,3,4,15].find(id=>foodName(id)===i.name),i.grams));
      return {items,totals:values(items)};
    }
    const key=JSON.stringify([name,q]);
    if(replays.has(key))return {...replays.get(key),duplicate:true};
    if(q.version!=null)assert.equal(q.version,d.version);
    const ids=[];
    if(name==='log_day'){
      assert.equal(q.meals.length,1);
      const id=log(q.meals[0].items,q.meals[0].slot,date,q.meals[0]);ids.push(id);
      if(q.taskId){
        const t=d.tasks.find(t=>t.id===q.taskId&&t.status==='待办'&&t.meal.slot===q.meals[0].slot);
        assert.ok(t);
        t.status='完成';ids.push(t.id);d.links.set(id,t.id);
      }
    }else if(name==='update_meals'){
      assert.equal(q.updates.length,1);
      const [{id,meal}]=q.updates;
      const row=d.meals.find(m=>m.id===id);
      Object.assign(row,meal,{totals:values(meal.items)});delete row.reviewSync;
      d.version++;ids.push(id);
    }else if(name==='correct'){
      assert.equal(q.action,'撤销');assert.ok(d.meals.some(m=>m.id===q.id));
      d.meals=d.meals.filter(m=>m.id!==q.id);
      if(d.links.has(q.id)){d.tasks.find(t=>t.id===d.links.get(q.id)).status='待办';d.links.delete(q.id)}
      d.version++;ids.push(q.id);
    }else assert.fail('Unexpected method');
    const ack={date,version:d.version,ids,duplicate:false};replays.set(key,ack);return ack;
  }
  f.host={getAccess:f.access,async invoke(method,args,owner){
    const q=structuredClone(args),name=method.slice(7);
    assert.equal(owner,access);calls.push({name,args:q});
    await f.before?.(name,q);
    const response=structuredClone(snapshot(name,q));
    await f.after?.(name,response);
    return response;
  }};
  return f;
}
