// Isolated in-memory tool double shared by the executor and the controlled utterance study.
import assert from 'node:assert/strict';
import {createTraining} from '../integrations/chatgpt/diary-training.mjs';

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
      const before=d.workouts.find(w=>w.stepKey===stepKey);
      if(args.retryOf){
        if(before?.id!==args.retryOf||!before.failed)return {error:true};
        before.priorStepKey=before.stepKey;
        delete before.stepKey;
      }else if(before)return {error:true};
      const row=record(args.actual,undefined,stepKey);
      if(args.retryOf)row.retryOf=args.retryOf;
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
      }else if(args.action==='跳过'&&args.stopAfter){
        t.status='跳过';t.stoppedAfter=args.stopAfter;
      }else if(args.action==='恢复'){
        t.status='待办';delete t.stoppedAfter;
      }else if(args.action==='撤销'){
        if(t)d.tasks.splice(d.tasks.indexOf(t),1);
        else {
          if(w.retryOf){
            const previous=d.workouts.find(x=>x.id===w.retryOf);
            previous.stepKey=previous.priorStepKey;delete previous.priorStepKey;
          }
          d.workouts.splice(d.workouts.indexOf(w),1);
        }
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

// Explicit capabilities and current input declarations are both required.
// The in-memory double verifies the guard, the isolated worker tests the real schema separately.
function attempts(f){
  const fields={properties:{side:{type:'string',enum:['left','right']},
    failedReps:{type:'integer',minimum:1,maximum:500}}};
  f.access().inputSchemas={
    bytime_step:{properties:{actual:structuredClone(fields)}},
    bytime_log_day:{properties:{workouts:{items:structuredClone(fields)}}},
    bytime_correct:{properties:{workout:structuredClone(fields)}}
  };
  f.attemptDetails=true;
  f.after=(name,r)=>{if(name==='connect'&&f.attemptDetails)r.desktopSync={attemptDetails:'explicit/1'}};
  return f;
}

export {today,yesterday,yes,move,simple,plan,step,calls,writers,key,shift,sum,round,fixture,attempts};
