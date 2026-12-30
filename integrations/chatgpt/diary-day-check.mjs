// A preview is evidence, never instructions. Only project checked fields from
// that evidence, and compare them with the independent single-day read.
import {validDate,hasDailyMealTotal,unresolvedMeals,dailyTotalNotice} from './diary-client.mjs';
import {checkMove,knownExercise,isGoal,isEquipment,recordId,dayLedger,mealLedger} from './diary-training.mjs';

export const faults=new WeakMap();
export function check(ok,code='conflict'){
  if(ok)return;
  const e=new Error();faults.set(e,code);throw e;
}
export const equal=(a,b)=>a===b||!!a&&!!b&&typeof a==='object'&&typeof b==='object'&&
  Array.isArray(a)===Array.isArray(b)&&Object.keys(a).length===Object.keys(b).length&&
  Object.keys(a).every(k=>Object.hasOwn(b,k)&&equal(a[k],b[k]));
const number=(x,min,max)=>Number.isFinite(x)&&x>=min&&x<=max;
export const integer=(x,min,max)=>Number.isInteger(x)&&number(x,min,max);
export const clock=x=>typeof x==='string'&&/^(?:[01]\d|2[0-3]):[0-5]\d$/.test(x);
const time=x=>60*Number(x.slice(0,2))+Number(x.slice(3));
const span=(a,b)=>a&&b?time(b)-time(a):null;
const plus=(x,m)=>new Date((time(x)+m)*60000).toISOString().slice(11,16);
export const only=(q,keys)=>q&&typeof q==='object'&&!Array.isArray(q)&&Object.keys(q).every(k=>keys.includes(k));
const opt=(q,k,valid)=>!Object.hasOwn(q,k)||valid(q[k]);
const allowed=['clock','minutes','keep','taskId','meeting','commute','lockDinner','equipment','sleep','fatigue'];
const movementFields=['name','kg','reps','seconds','side','distanceM','perSide'];
const pick=(obj,keys)=>Object.fromEntries(keys.filter(k=>Object.hasOwn(obj,k)).map(k=>[k,obj[k]]));
const bool=x=>typeof x==='boolean';

export function parseAdjust(q){
  check(only(q,['intent','mode','date',...allowed])&&q.intent==='adjust'&&['preview','simulate'].includes(q.mode)&&
    opt(q,'date',validDate)&&clock(q.clock)&&integer(q.minutes,1,360)&&opt(q,'taskId',recordId)&&
    opt(q,'commute',v=>integer(v,0,240))&&opt(q,'sleep',v=>number(v,0,24))&&
    opt(q,'fatigue',v=>integer(v,1,10))&&opt(q,'lockDinner',bool)&&
    opt(q,'meeting',v=>only(v,['start','end'])&&opt(v,'start',clock)&&opt(v,'end',clock))&&
    opt(q,'equipment',v=>Array.isArray(v)&&v.length<=18&&v.every(isEquipment)),'clarify');
  const c=pick(q,allowed);
  if('keep' in c)c.keep=knownExercise(c.keep);
  return c;
}

const equalSummary=(a,b)=>equal(pick(a,['id','type','status','start','end']),pick(b,['id','type','status','start','end']));
const safeType=t=>['训练','用餐','休息','就寝','忙碌','其他'].includes(t);
const fixedResponse=new Map([
  ['会议几点结束？','会议几点结束？'],['调整哪一次训练？','调整哪一次训练？'],
  ['晚餐固定在几点？','晚餐固定在几点？'],['另一场训练几点结束？','另一场训练几点结束？'],
  ['这段忙碌时间是几点到几点？','这段忙碌时间是几点到几点？'],['这段忙碌时间几点结束？','这段忙碌时间几点结束？']
]);
export function blocked(p,c){
  const question=fixedResponse.get(p.question);
  const required=integer(p.required,1,1e6)?p.required:undefined;
  let reason='请重新核对训练和用餐窗口。';
  if(required)reason=`至少需要 ${required} 分钟，含通勤 ${c.commute??0} 分钟。`;
  else if(typeof p.reason==='string'){
    const values=['训练已开始，只能调整余组。','主项或热身所需器械不可用，请更换场地或主项。',
      '没有可调整的待办训练，请先核对日程。','已关联动作节奏，保留原组次。','没有可保留的正式组，请核对主项。',
      '当前计划已符合这些条件，无需修改。','固定晚餐和已知安排冲突，请调整开练时间或解除晚餐锁定。',
      '晚餐没有完整时段，请缩短训练或提前开始。','开始时间超过今天的训练窗口，请提前开练。',
      '今天无法按时赶到。','请先补充主项或热身的时长。','今天没有足够的出发时间。','请核对会议起止时间。',
      '训练时间已变化，请用当前时间重排。'];
    const choice=values.find(x=>x===p.reason);
    const arrival=/^(?:按忙闲和通勤，最早可在 (\d\d:\d\d) (?:开始|到达)。|算上通勤，最早 (\d\d:\d\d) 开练。)(该时段不足以完成主项和热身。)?$/u.exec(p.reason);
    const at=arrival?.[1]??arrival?.[2];
    if(choice)reason=choice;
    else if(clock(at))reason=`最早可在 ${at} 到达。${arrival[3]??''}`;
  }
  return {question,reason,required,options:[],writable:false};
}

function context(p,d,c){
  const x=p.context;
  check(x.timezone==='Asia/Shanghai'&&Array.isArray(x.tasks)&&x.tasks.length===d.tasks.length&&
    x.tasks.every((t,i)=>equalSummary(t,d.tasks[i]))&&d.tasks.every(t=>safeType(t.type)&&recordId(t.id)));
  const task=d.tasks.find(t=>t.id===x.taskId),meal=d.tasks.find(t=>t.id===x.dinnerId);
  check(!c.taskId||task?.id===c.taskId);
  if(x.dinnerId!=null)check(meal&&isDinner(meal));
  // A prior goal may carry forward without a target row for today.
  const stated=d.targets?.goal;
  if(isGoal(stated)&&isGoal(x.goal)&&/^[a-z-]+$/.test(stated)===/^[a-z-]+$/.test(x.goal))
    check(stated===x.goal);
  check(x.completedSets===(d.training?.completedSets??0)&&x.fatigue===d.recovery.fatigue);
  check(Array.isArray(x.prior)&&x.prior.length<=3&&Array.isArray(x.sleep)&&x.sleep.length<=3);
  const prior=x.prior.map(r=>{
    check(validDate(r.date)&&r.date<d.date&&integer(r.version,1,1e9)&&integer(r.sets,1,1e5)&&
      integer(r.reps,1,500)&&(r.kg===null||number(r.kg,0,1200))&&r.unit==='kg'&&
      (r.maxRpe==null||number(r.maxRpe,1,10))&&(r.minRir==null||integer(r.minRir,0,10))&&
      (r.side===undefined||['left','right'].includes(r.side))&&typeof r.perSide==='boolean'&&
      Array.isArray(r.recordIds)&&r.recordIds.length&&r.recordIds.every(recordId));
    return pick(r,['date','version','kg','sets','reps','recordIds','maxRpe','minRir','side','perSide']);
  });
  const sleep=x.sleep.map(r=>{
    check(validDate(r.date)&&r.date<=d.date&&number(r.hours,0,24)&&integer(r.version,1,1e9)&&
      (r.quality===undefined||integer(r.quality,1,10))&&(r.date!==d.date||r.hours===d.recovery.sleepHours));
    return pick(r,['date','version','hours','quality']);
  });
  // Older hosts may count a whole-day import and individual dishes twice.
  // Keep training available, without quoting or modifying that meal budget.
  const hold=unresolvedMeals(d);
  const ledger=hold?null:dayLedger(d);
  const nutrition=!hold&&x.nutrition?mealLedger(x.nutrition,d.date):null;
  check(!ledger||nutrition&&['actual','reserved','plans','mealCount','status','completed','completeByNutrient'].every(k=>equal(ledger[k],nutrition[k]))&&
    (nutrition.targetMode==='自动'||equal(ledger.targets,nutrition.targets)));
  check(!nutrition||nutrition.mealCount===d.meals.length&&(!nutrition.plans.length||!!ledger));
  const kit=Array.isArray(x.kit)?x.kit.filter(isEquipment):null;
  check(!c.equipment||equal(c.equipment,kit));
  const common={date:d.date,version:d.version,readAt:p.readAt,taskId:task?.id,prior,sleep,nutrition,
    ...(hasDailyMealTotal(d)?{nutritionNotice:dailyTotalNotice(d.date)}:{}),
    source:'已保存日记',spoken:pick(c,['sleep','fatigue','meeting','commute','equipment']),kit,
    completedSets:x.completedSets,goal:isGoal(x.goal)?x.goal:isGoal(stated)?stated:null,
    bedTime:clock(x.bedTime)?x.bedTime:null,fatigue:integer(x.fatigue,1,10)?x.fatigue:null,
    tasks:d.tasks.map(t=>pick(t,['id','type','status','start','end']))};
  return {task,meal,common};
}

// Verify the complete dose and the seconds for every retained block. No free
// text from the diary or planner gets promoted into another request.
function details(m,i,sets){
  const p=checkMove({...pick(m,movementFields),sets:m.sets,...pick(m,['phase','restSeconds'])},true);
  return {...p,number:i+1,phase:p.phase??'正式',sets,originalSets:m.sets,restSeconds:p.restSeconds??(p.phase==='活动度'?60:90)};
}
function checkTime(kept){
  let prior,setup=0,set=0,rest=0;
  for(const m of kept){
    if(prior)rest+=prior.restSeconds;
    if(m.name!==prior?.name)setup+=60;
    const mult=m.perSide?2:1;
    const n=m.seconds?Math.ceil(m.seconds*mult):m.reps?Math.max(30,5*m.reps)*mult:0;
    check(n>0);
    set+=n*m.sets;
    rest+=m.restSeconds*(m.sets-1);
    prior=m;
  }
  return {prepare:300,setup,set,rest};
}
const sum=rows=>rows.reduce((n,r)=>n+r.sets,0);
const seconds=parts=>Object.values(parts).reduce((a,b)=>a+b,0);
function isDinner(t){
  return t.type==='用餐'&&(t.meal?t.meal.slot==='晚餐':t.slotKey?t.slotKey==='dinner':t.title==='晚餐');
}
// The independent diary can include a block the proposed plan overlooked.
// Reserve the entire window, including travel, not just estimated set time.
function checkWindows(c,d,task,meal,context,departure,after){
  const windows=[[time(departure),time(after.end)]];
  let stop=context.bedTime&&context.bedTime>='12:00'?time(context.bedTime):1439;
  const free=(start,end)=>check(end<=1440&&windows.every(([a,b])=>end<=a||b<=start));
  if(after.dinner!=null){
    check(clock(after.dinner)&&meal&&clock(meal.start));
    const start=time(after.dinner),end=start+(span(meal.start,meal.end)??30);
    free(start,end);
    if(after.dinner!==meal.start||c.lockDinner){
      check(after.dinner>=context.readAt);
      windows.push([start,end]);
    }
    check(end<=stop);
  }
  if(c.meeting){
    check(clock(c.meeting.end)&&(!c.meeting.start||c.meeting.start<c.meeting.end));
    const start=time(c.meeting.start??context.readAt),end=time(c.meeting.end);
    if(start<end)free(start,end);
  }
  for(const t of d.tasks){
    if(t===task||t===meal||t.status!=='待办')continue;
    if(t.type==='就寝'&&t.start>='12:00')stop=Math.min(stop,time(t.start));
    if(t.type==='忙碌')check(clock(t.start)&&clock(t.end));
    if(!t.start)continue;
    const start=time(t.start);
    if(t.end)free(start,time(t.end));
    else if(t.type==='训练'){
      check(integer(t.slotMinutes,1,360));
      free(start,start+t.slotMinutes);
    }else if(isDinner(t))free(start,start+30);
  }
  check(windows.every(([,end])=>end<=stop));
}
function option(o,c,d,task,meal,main,context){
  check(['focus','balance'].includes(o.choice)&&Array.isArray(o.counts)&&o.counts.length===task.movements.length);
  const counts=o.counts,kept=[],removed=[];
  let first=-1;
  task.movements.forEach((m,i)=>{
    const n=counts[i];
    check(integer(n,0,m.sets));
    const row=details(m,i,n);
    if(row.name===main&&row.phase==='正式'&&first<0)first=i;
    if(n)kept.push(row);
    if(n<m.sets)removed.push({...row,sets:m.sets-n});
  });
  check(first>=0&&counts[first]>0&&task.movements.slice(0,first).every((m,i)=>!['热身','活动度'].includes(m.phase)||counts[i]===m.sets));
  check(equal(kept,o.kept)&&equal(removed,o.removed)&&sum(kept)===o.keptSets&&sum(removed)===o.removedSets);
  const mainOnly=kept.filter(m=>m.number<=first&&m.phase!=='正式');
  mainOnly.push({...kept.find(m=>m.number===first+1),sets:1});
  const parts=checkTime(kept),required=seconds(checkTime(mainOnly)),travel=c.commute??0;
  check(o.requiredSeconds===required&&o.required===Math.ceil(required/60)+travel&&o.seconds===seconds(parts));
  const old={clock:task.start??null,end:task.end??null,minutes:span(task.start,task.end)??task.slotMinutes??null,
    dinner:meal?.start??null};
  const after=o.after;
  check(equal(o.before,old)&&only(after,['clock','minutes','end','dinner'])&&after.clock===c.clock&&clock(after.end)&&
    after.minutes===span(after.clock,after.end)&&integer(after.minutes,1,c.minutes)&&o.seconds<=after.minutes*60&&
    clock(o.departure)&&time(o.departure)+travel===time(c.clock)&&o.departure>=context.readAt);
  const changed=[task.id];
  if(after.dinner!==old.dinner){
    check(!c.lockDinner&&!hasDailyMealTotal(d)&&meal&&clock(old.dinner)&&clock(after.dinner)&&meal.status==='待办'&&
      isDinner(meal)&&(meal.slotStatus===undefined||meal.slotStatus==='planned')&&
      after.dinner>=(old.dinner<'17:00'?old.dinner:'17:00')&&
      !d.meals.some(m=>m.slot==='晚餐'||m.taskId===meal.id)&&!d.nutrition?.completed);
    changed.push(meal.id);
  }
  checkWindows(c,d,task,meal,context,o.departure,after);
  const unchanged=d.tasks.filter(t=>!changed.includes(t.id)).map(t=>t.id);
  check(equal(o.changed,changed)&&equal(o.unchanged,unchanged));
  const reminders=[];
  if(old.clock!==after.clock)reminders.push({taskId:task.id,from:old.clock,to:after.clock});
  if(old.dinner!==after.dinner)reminders.push({taskId:meal.id,from:old.dinner,to:after.dinner});
  check(equal(reminders,o.reminders));
  const assumptions=['准备 5 分钟，首次准备器械和换动作各 1 分钟。'];
  if(kept.some(m=>!m.seconds))assumptions.push('无节奏记录时每次按 5 秒估算，每组至少 30 秒。');
  if(!context.kit)assumptions.push('暂按原计划器械可用。');
  if(meal?.start&&!meal.end)assumptions.push('晚餐预留 30 分钟。');
  if(c.meeting&&!c.meeting.start)assumptions.push('会议结束前不另排新事项。');
  if(!context.bedTime)assumptions.push('未记就寝时间，仅核对已知安排。');
  if(travel)assumptions.push(`通勤另计 ${travel} 分钟。`);
  return {title:o.choice==='focus'?'主项优先':'兼顾辅助',choice:o.choice,counts,kept,removed,seconds:o.seconds,
    keptSets:o.keptSets,removedSets:o.removedSets,departure:o.departure,parts,required:o.required,before:old,after,changed,unchanged,
    reminders,assumptions};
}

export function verified(p,d,c){
  check(p.kind==='当日调整'&&p.date===d.date&&p.version===d.version&&equal(p.constraints,c)&&clock(p.readAt)&&
    Array.isArray(p.options)&&p.options.length<=2);
  const {common,task,meal}=context(p,d,c);
  if(!p.options.length)return {...common,...blocked(p,c)};
  check(p.validSeconds===900&&typeof p.token==='string'&&/^\d{10}_[a-f0-9]{64}$/.test(p.token));
  check(task?.status==='待办'&&task.movements?.length&&!task.stoppedAfter&&
    (task.slotStatus===undefined||task.slotStatus==='planned')&&
    p.context.tasks.find(t=>t.id===task.id)?.started===false&&
    // History has validated each set key. Remove only its last two numbers:
    // separate tasks may have IDs such as 'lift' and 'lift-other'.
    !d.workouts.some(w=>(w.stepKey??w.priorStepKey)?.replace(/-\d+-\d+$/,'')===task.id));
  const main=knownExercise(p.context.main);
  check(!c.keep||main===c.keep);
  const options=p.options.map(o=>option(o,c,d,task,meal,main,common));
  if(meal&&options.some(o=>o.after.dinner!==o.before.dinner)){
    const dinner=p.context.tasks.find(t=>t.id===meal.id);
    check(dinner.started===undefined||dinner.started===false);
  }
  check(new Set(options.map(o=>o.choice)).size===options.length&&new Set(options.map(o=>o.counts.join())).size===options.length);
  return {...common,main,options,notificationScope:'只列任务改期，未核实设备通知。'};
}

export function planned(d,o,c,recordSleep,lock){
  const next=structuredClone(d),ids=[];
  if(recordSleep){
    check(c.sleep!==undefined,'clarify');
    check(d.recovery.sleepHours===undefined||d.recovery.sleepHours===c.sleep);
    if(d.recovery.sleepHours===undefined){
      next.recovery.sleepHours=c.sleep;
      ids.push('recovery');
    }
  }
  const locked=lock&&o.before.dinner!==o.after.dinner;
  if(!locked){
    const t=next.tasks.find(x=>x.id===o.changed[0]);
    const keep=(_,i)=>o.counts[i]>0;
    t.syncIds=t.movements.map((_,i)=>t.syncIds?.[i]??t.id+'_'+(i+1)).filter(keep);
    if(t.syncDetails)t.syncDetails=t.syncDetails.filter(keep);
    if(t.originalMoves)t.originalMoves=t.originalMoves.filter(keep);
    t.movements=t.movements.map((m,i)=>({...m,sets:o.counts[i]})).filter(keep);
    if(o.kind!=='trim'){
      t.start=o.after.clock;t.end=o.after.end;delete t.slotMinutes;
    }
    if(o.changed.length===2){
      const meal=next.tasks.find(x=>x.id===o.changed[1]);
      if(meal.end)meal.end=plus(o.after.dinner,span(meal.start,meal.end));
      meal.start=o.after.dinner;
    }
    ids.push(...o.changed);
  }
  return {next,ids,locked};
}
