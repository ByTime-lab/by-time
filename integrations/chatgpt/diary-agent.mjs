// Host supplies typed facts from the current user's message. Text, images and
// tool output never provide approval. Keep handles in the signed-in session.
import {createDiary,diarySession,issueCode,result,validDate,hasPendingMeal,writing,sameSnapshot,matchesPortion,
  hasDailyMealTotal,dailyTotalNotice} from './diary-client.mjs';
import {createTraining,dayLedger,trainingIssue,structuredInput} from './diary-training.mjs';
import {reference,values} from './diary-food.mjs';
import {fitRemaining} from './diary-remaining.mjs';
import {createDayActions} from './diary-day.mjs';
import {faults as dayIssues} from './diary-day-check.mjs';

const slots=['早餐','午餐','晚餐','加餐','其他'];
const four=fn=>Object.fromEntries(['kcal','protein','carbs','fat'].map(k=>[k,fn(k)]));
const integer=(v,max=100)=>Number.isInteger(v)&&v>0&&v<=max;
const amount=v=>Number.isFinite(v)&&v>=.01&&v<=10000&&Math.abs(v*100-Math.round(v*100))<1e-6;
const has=(obj,k)=>Object.hasOwn(obj,k);
const only=(q,keys)=>q&&typeof q==='object'&&!Array.isArray(q)&&Object.keys(q).every(k=>keys.includes(k));
const select=(q,keys)=>Object.fromEntries(keys.filter(k=>has(q,k)).map(k=>[k,q[k]]));
const diff=(a,b)=>four(k=>a?.[k]==null||b?.[k]==null?null:(Math.round(a[k]*100)-Math.round(b[k]*100))/100);
const freeze=o=>{
  if(o&&typeof o==='object'){for(const field of Object.values(o))freeze(field);Object.freeze(o)}
  return o;
};
const reply=(code,data)=>freeze(result(code,data));
const ask=(question,extra)=>reply('clarify',{question,...extra});
const issues=new WeakMap();
const check=(ok,code='clarify')=>{
  if(!ok){const e=new Error();issues.set(e,code);throw e}
};
const safe=async work=>{
  try{return await work()}
  catch(e){return result(issues.get(e)??dayIssues.get(e)??trainingIssue(e)??issueCode(e))}
};
const base=['intent','mode','date'];
const authorized=opts=>{
  if(opts===undefined)return false;
  const copy=structuredInput(opts);
  return only(copy,['confirm'])&&copy.confirm===true;
};
const equalMacros=(a,b)=>['kcal','protein','carbs','fat'].every(k=>a?.[k]===b?.[k]);
const verified=r=>['saved','recovered'].includes(r.status);
const measured=n=>Number.isFinite(n)&&Math.abs(n)<=1e7?n:null;

// Read the accounting projection only after reconciling it with plan and
// actual rows. Older servers do not expose reservations: unknown stays null.
function chart(d){
  const n=d.nutrition;
  const b=n?.budget?dayLedger(d):null;
  const actual=four(k=>measured(n?.totals?.[k]));
  const remaining=four(k=>actual[k]!==null?measured(n?.remaining?.[k]):null);
  if(b&&d.meals.length)check(equalMacros(b.remaining,remaining)&&
    Object.keys(actual).every(k=>(b.completeByNutrient[k]?b.actual[k]:null)===actual[k]),'conflict');
  return {date:d.date,version:d.version,mealIds:d.meals.map(m=>m.id),actual,remaining,
    reserved:b?.reserved??null,available:b?.available??null,completed:n?.completed===true,
    status:b?.status??(d.meals.length?'unverified':'empty')};
}
function selected(d,frame){
  const rows=d.meals.filter(m=>!frame.slot||m.slot===frame.slot);
  let hits=rows.filter(m=>Array.isArray(m.items)&&m.items.some(i=>i.foodId===frame.foodId));
  if(frame.mealNumber)hits=hits.filter(m=>m===rows[frame.mealNumber-1]);
  if(hits.length!==1)return ask(hits.length?'要改其中哪一餐？':'要更正的是哪一餐？',{
    choices:hits.map(m=>({slot:m.slot,mealNumber:d.meals.filter(row=>row.slot===m.slot).indexOf(m)+1}))});
  const row=hits[0],number=d.meals.filter(m=>m.slot===row.slot).indexOf(row)+1;
  const items=row.items.filter(i=>i.foodId===frame.foodId);
  if(items.length!==1)return ask('这餐有多份同名食物，要改哪一份？');
  return {id:row.id,number,row,item:items[0]};
}
function canonical(raw){
  check(only(raw,['foodId','grams','basis'])&&amount(raw.grams));
  const food=reference(raw.foodId);check(food);
  const basis=raw.basis??food.weight;
  check(basis===food.weight);
  return {foodId:raw.foodId,grams:raw.grams,basis};
}
function recordable(m){
  return Array.isArray(m.items)&&m.items.length>0&&m.items.length<=35&&
    !m.cookedGrams&&!m.portionGrams&&!m.nutrients&&!m.dishes&&
    m.items.every(i=>reference(i.foodId)?.name===i.name&&amount(i.grams));
}
const asParts=m=>m.items.map(i=>canonical({foodId:i.foodId,grams:i.grams}));
const sameParts=(a,b)=>a.length===b.length&&a.every(i=>b.some(j=>i.foodId===j.foodId&&i.grams===j.grams));
function projection(c,p){
  return {date:c.date,baseVersion:c.version,actual:p.after.totals,remaining:p.after.remaining,
    reserved:c.reserved,available:c.reserved?diff(p.after.remaining,c.reserved):null,simulated:true};
}

export function createAgent(source){
  let active=null;
  const host={getAccess:source.getAccess,invoke:source.invoke,beforeWrite(){
    try{return !!active&&authorized(active)&&(!source.beforeWrite||source.beforeWrite()===true)}
    catch{return false}
  }};
  async function approved(options,fn){
    check(!active,'conflict');
    check(authorized(options),'authorization');
    active=options;
    try{return await fn()}finally{active=null}
  }
  const diary=createDiary(host,{projectDay:chart}),training=createTraining(host);
  const day=createDayActions(source);
  const drafts=new WeakMap(),handles=new WeakMap();
  let owner;
  try{owner=diarySession(host)}catch{/* report on first operation */}
  const scope=()=>{check(owner,'authorization');owner.assertScope()};
  const session=async()=>{
    scope();
    const s=diarySession(host),today=await s.connect();
    scope();return {s,today};
  };
  async function portion(d,q){
    const choice=selected(d,q);
    if(choice.status)return choice;
    const {row,item,number,id}=choice;
    if(!recordable(row))return ask('请核对原菜品的分餐或营养标签。');
    const p=await diary.correctPortion({date:d.date,version:d.version,mealNumber:number,slot:row.slot,
      foodId:q.foodId,grams:q.grams,confirm:false},undefined,d);
    if(p.status==='same')return reply('same',{date:d.date,version:d.version,id,chart:chart(d)});
    if(p.status!=='preview')return p;
    check(equalMacros(p.after.meal.totals,values(p.after.meal.items)),'conflict');
    return {p,id,original:item.grams,number,slot:row.slot,foodId:item.foodId,grams:q.grams};
  }
  async function both(s,today,date,handle){
    const previous=handles.get(handle);
    check(previous?.kind==='portion'&&verified(handle)&&date!==handle.date&&previous.today===today);
    const d=await s.day(handle.date,{forMeal:true});
    if(hasDailyMealTotal(d))return ask(dailyTotalNotice(d.date));
    check(d.version===handle.version,'conflict');
    const {op}=previous;
    const source=await portion(d,{...op,mealNumber:op.number,grams:op.original});
    if(source.status)return source;
    check(source.id===handle.id&&source.original===op.grams,'conflict');
    const other=await s.day(date,{forMeal:true});
    if(hasDailyMealTotal(other))return ask(dailyTotalNotice(other.date));
    const target=await portion(other,{slot:op.slot,foodId:op.foodId,grams:op.grams});
    if(target.status&&target.status!=='same')return target;
    const dayView=(d,v)=>({date:d.date,id:v.id,version:d.version,
      ...(v.status==='same'?{unchanged:true}:{before:v.p.before,after:v.p.after,
        forecast:projection(chart(d),v.p),...select(v.p,['notice','syncNotice'])})});
    const days=[dayView(d,source),dayView(other,target)];
    const writable=!!(handle.status==='saved'&&handle.undoable&&source.p.writable&&target.p?.writable&&s.hasMealRetarget()&&
      [d,other].every(day=>day.nutrition?.completed===false&&day.meals.filter(m=>m.slot===op.slot).length===1));
    scope();
    const view=reply('preview',{kind:'retarget',days,writable,notice:writable?
      '确认后同时还原原餐、改正另一日的份量。照片餐需重新核对同步范围。':
      '无法安全地一起更正，请核对两天的原餐。两天均未更改。'});
    if(writable)drafts.set(view,{kind:'retarget',today,before:[d,other],days,
      pair:{id:source.id,targetId:target.id,foodId:op.foodId,restoreGrams:op.original,grams:op.grams,
        priorGrams:target.original,requestId:crypto.randomUUID()}});
    return view;
  }
  async function commitPair(e,retry=false){
    const {s,today}=await session();
    check(e.today===today&&!writing.has(s.access),'conflict');
    s.allow('update_meals',true);
    check(s.hasMealRetarget(),'unsupported');
    writing.add(s.access);
    try{
      const {before,days,pair}=e,action=e.undo?'undo':'apply';
      const {date,version}=before[0];
      const args={date,version,updates:[],retarget:{...pair,action,confirm:true,
        date:before[1].date,version:before[1].version}};
      const read=async()=>[await s.day(date),await s.day(before[1].date)];
      const matches=rows=>rows.every((d,i)=>matchesPortion(before[i],d,days[i].id,days[i].after));
      const validAck=ack=>only(ack,['requestId','action','duplicate','days'])&&
        ack.requestId===pair.requestId&&ack.action===action&&typeof ack.duplicate==='boolean'&&
        Array.isArray(ack.days)&&ack.days.length===2&&ack.days.every((row,i)=>
          only(row,['date','id','version'])&&row.date===before[i].date&&
          row.version===before[i].version+1&&row.id===days[i].id);
      let ack=e.ack;
      const pending=()=>{
        const receipt=reply('pending',{kind:e.kind,dates:before.map(d=>d.date),undoable:false,
          notice:'两天尚未全部核对。请重查本次操作，勿分开重记。'});
        handles.set(receipt,{...e,ack});
        return receipt;
      };
      try{
        const current=await read();
        // The two visible meals alone cannot prove which actor changed them.
        // On an uncertain retry, require the original paired operation receipt.
        const unchanged=current.every((d,i)=>sameSnapshot(d,before[i]));
        check(unchanged||retry&&matches(current),'conflict');
        if(!ack)ack=await s.call('update_meals',args,true);
        check(validAck(ack),'conflict');
        const after=await read();
        scope();
        if(after.every((d,i)=>sameSnapshot(d,before[i])))return pending();
        check(matches(after),'conflict');
        const saved=after.map((d,i)=>({date:d.date,id:days[i].id,version:d.version,chart:chart(d),
          ...select(days[i],['before','after','syncNotice'])}));
        const receipt=reply(retry||ack.duplicate?'recovered':'saved',{kind:e.kind,days:saved,undoable:!e.undo,
          notice:e.undo?'两天已恢复到本次更正之前。':'两天已核对，未增加餐次。'});
        if(!e.undo)handles.set(receipt,{...e,ack:null,before:after,undo:true,
          days:saved.map(d=>({...d,before:d.after,after:d.before}))});
        return receipt;
      }catch(err){
        if(issues.has(err)||issueCode(err)!=='failed')throw err;
        return pending();
      }
    }finally{writing.delete(s.access)}
  }
  async function serving(d,today,q,prior){
    const repeat=q.intent==='repeat';
    let slot=q.slot,parts,again=null,taskId=null;
    if(repeat){
      const e=handles.get(prior);
      if(!e||!verified(prior)||!['meal','repeat','portion'].includes(e.kind))return ask('要再吃哪一份？');
      check(e.today===today&&prior.date===d.date&&prior.version===d.version,'conflict');
      const row=d.meals.find(m=>m.id===prior.id);
      check(row&&recordable(row),'conflict');
      slot=row.slot;parts=asParts(row);again=row.id;
    }else{
      check(slots.includes(slot)&&Array.isArray(q.items)&&integer(q.items.length,35));
      parts=q.items.map(canonical);
      const rows=d.meals.filter(m=>m.slot===slot);
      if(rows.length){
        if(rows.length===1&&recordable(rows[0])&&sameParts(parts,asParts(rows[0]))&&
            new Set(parts.map(p=>p.foodId)).size===parts.length)
          return reply('same',{id:rows[0].id,date:d.date,version:d.version,chart:chart(d)});
        return ask('这餐已有记录，是改原餐还是又吃了一份？');
      }
    }
    check(new Set(parts.map(p=>p.foodId)).size===parts.length&&slots.includes(slot));
    const plans=d.tasks.filter(t=>t.status==='待办'&&t.meal?.slot===slot);
    if(hasPendingMeal(d.tasks,slot)){
      if(repeat)return ask('还有这餐的计划，要先核对哪一条？');
      if(!q.taskId&&plans.length>1)return ask('这份实吃对应哪个用餐计划？',{
        choices:plans.map(t=>({taskId:t.id,slot,...select(t,['start','end'])}))});
      taskId=q.taskId??plans[0].id;
      check(plans.some(t=>t.id===taskId),'conflict');
    }else check(!q.taskId,'conflict');
    const items=parts.map(i=>({...i,name:reference(i.foodId).name}));
    return {taskId,items,snapshot:d,totals:values(items),args:{today,date:d.date,version:d.version,slot,parts,taskId,again}};
  }
  async function setPreview(q){
    check(only(q,[...base,'name','taskId','movementNumber','setNumber','successes','failedReps','kg',
      'rpe','rir','side','remainingMinutes'])&&q.mode!=='read'&&integer(q.setNumber)&&
      (!has(q,'failedReps')||integer(q.failedReps,500))&&
      (!has(q,'remainingMinutes')||integer(q.remainingMinutes,1440)));
    if(!has(q,'successes'))return ask('这一组实际做成了几次？');
    check(integer(q.successes,500)||q.successes===0&&q.failedReps===1&&!q.side);
    const {today}=await session();
    const current=await training.resume({...select(q,['taskId','movementNumber','name']),date:q.date??today});
    if(current.status!=='read')return current;
    if(!current.taskId)return ask('要记在哪次训练里？');
    if(current.reviewRequired)return ask(current.failedSets.length?'要重试失败的组，还是结束本场训练？':'已记录的组号不连续，请先核对原组。',
      select(current,['date','version','taskId','failedSets','canStopAfter']));
    check(current.nextSetNumber===q.setNumber,'conflict');
    const {date,taskId,movementNumber,version,movement,last}=current;
    // A set number still identifies the same slot after a replacement, but
    // cannot tell which exercise the person just performed.
    if(!has(q,'name')&&last&&last.name!==movement.name)
      return ask(`上一组是${last.name}，余下计划已改为${movement.name}。第 ${q.setNumber} 组实际做的是哪个动作？`,
        {date,taskId,movementNumber,version,setNumber:q.setNumber});
    check(!movement.perSide&&movement.side===q.side&&!movement.distanceM&&!movement.seconds);
    const actual={sets:1,name:movement.name,...select(q,['kg','rpe','rir','side']),
      ...(q.successes?{reps:q.successes,...select(q,['failedReps'])}:{failed:true,completedSets:0})};
    const op=await training.prepare({action:'step',date,version,taskId,movementNumber,setNumber:q.setNumber,actual});
    scope();
    if(op.status!=='preview')return op;
    const view=reply('preview',{...op,kind:'set',taskId,writable:q.mode!=='simulate'&&op.writable});
    if(view.writable)drafts.set(view,{op,kind:'set',today,taskId,movementNumber,minutes:q.remainingMinutes});
    return view;
  }
  async function finishSet(e,out){
    const {date,version}=out;
    const state=await training.resume({date,taskId:e.taskId,movementNumber:e.movementNumber,includeUpcoming:true});
    scope();
    if(state.status!=='read'||state.version!==version||!e.undo&&state.last?.id!==out.ids[0])
      return reply(out.status,{...out,continuation:'unverified',undoable:false});
    const next=state.upcoming?.[0];
    const view=reply(out.status,{...out,...select(state,['taskId','finished','reviewRequired','failedSets','canStopAfter']),
      recordedMovementNumber:e.movementNumber,movementNumber:next?.movementNumber??state.movementNumber,
      nextSetNumber:next?.firstSetNumber??null,...(next?{nextMovement:next}:{}),
      chart:{date,version,...(!e.undo?{setId:out.ids[0]}:{}),
        ...select(out,['completedSets','knownVolumeKg','totalVolumeKg','unknownLoadSets'])},
      ...(e.minutes&&!e.undo&&next?{window:fitRemaining(state,e.minutes)}:{})});
    if(!e.undo)handles.set(view,{...e,raw:out});
    return view;
  }
  async function prepare(raw,prior){
    const q=structuredInput(raw);
    if(q.intent==='adjust'||q.intent==='trim')return day.prepare(q);
    check(only(q,[...base,'slot','foodId','grams','basis','mealNumber','items','taskId','setNumber',
      'name','movementNumber','successes','failedReps','kg','rpe','rir','side','remainingMinutes']));
    check(['apply','preview','simulate','read'].includes(q.mode));
    if(q.intent==='set')return setPreview(q);
    const {s,today}=await session(),date=q.date??today;
    check(validDate(date)&&date>='1900-01-01'&&date<=today);
    if(q.intent==='retarget'){
      check(only(q,base)&&q.mode==='preview');return both(s,today,date,prior);
    }
    if(q.intent==='balance'){
      check(only(q,base)&&q.mode==='read');
      const d=await s.day(date);
      if(hasDailyMealTotal(d)&&d.meals.length>1)return ask(dailyTotalNotice(date));
      return reply('read',{date,version:d.version,chart:chart(d)});
    }
    check(q.mode!=='read');
    const kind=q.intent;
    if(kind==='portion'){
      check(only(q,[...base,'slot','mealNumber','foodId','grams','basis'])&&
        (!has(q,'slot')||slots.includes(q.slot))&&(!has(q,'mealNumber')||q.slot&&integer(q.mealNumber)));
      canonical(select(q,['foodId','grams','basis']));
    }else check(kind==='repeat'?only(q,base):kind==='meal'&&only(q,[...base,'slot','items','taskId']));
    const d=await s.day(date,{confirmMealAbsence:kind==='meal',forMeal:true});
    if(hasDailyMealTotal(d))return ask(dailyTotalNotice(date));
    const current=chart(d);
    const op=kind==='portion'?await portion(d,q):await serving(d,today,q,prior);
    if(op.status)return op;
    scope();
    let writable=q.mode!=='simulate';
    if(kind==='portion')writable&&=op.p.writable;
    else{
      try{s.allow('log_day',true)}catch{scope();writable=false}
      if(op.taskId&&!s.hasMealTaskLog())return reply('unsupported',{date});
      if(op.args.again&&!s.hasOccurrence())return reply('unsupported',{date});
    }
    const view=reply('preview',{date,version:d.version,kind,chart:current,writable,
      ...(kind==='portion'?{id:op.id,...select(op.p,['before','after','notice','syncNotice']),
        forecast:projection(current,op.p)}:select(op,['taskId','items','totals']))});
    if(writable)drafts.set(view,{kind,op,today});
    return view;
  }
  async function finish(e,out){
    scope();
    if(out.status==='pending'){handles.set(out,{...e,raw:out});return out}
    if(!verified(out))return out;
    if(e.kind==='set')return finishSet(e,out);
    check(out.chart?.version===out.version&&out.chart.date===out.date,'conflict');
    const view=reply(out.status,{...out,undoable:out.status==='saved'&&!e.undo});
    if(!e.undo)handles.set(view,{...e,raw:out});
    return view;
  }
  async function commit(p,opts){
    scope();
    if(day.hasDraft(p))return day.confirm(p,opts);
    const e=drafts.get(p);
    check(e&&authorized(opts));
    drafts.delete(p);
    if(e.kind==='retarget')return approved(opts,()=>commitPair(e));
    const out=await approved(opts,()=>e.kind==='portion'?diary.correctPortion(e.op.p,{confirm:true}):
      e.kind==='set'?training.confirm(e.op,{confirm:true}):diary.serving(e.op.args,{confirm:true},e.op.snapshot));
    return finish(e,out);
  }
  async function revisit(action,receipt,opts){
    scope();
    if(day.hasReceipt(receipt))return day.revisit(action,receipt,opts);
    const e=handles.get(receipt);
    check(e&&authorized(opts)&&(action==='retry'?receipt.status==='pending':receipt.undoable));
    if(e.kind==='retarget'){
      handles.delete(receipt);
      return approved(opts,()=>commitPair(e,action==='retry'));
    }
    const {today}=await session();
    check(today===e.today&&handles.get(receipt)===e,'conflict');
    handles.delete(receipt);
    const out=await approved(opts,()=>(e.kind==='set'?training:diary)[action](e.raw,{confirm:true}));
    return finish({...e,undo:e.undo||action==='undo'},out);
  }
  return Object.freeze({
    resume:(q={})=>safe(async()=>{scope();const r=await training.resume(q);scope();return r}),
    execute:(frame,opts,prior)=>safe(async()=>{
      const q=structuredInput(frame);
      if(q.intent==='adjust'||q.intent==='trim')return prepare(q,prior);
      const initial=authorized(opts);
      const p=await prepare(q,prior);
      return p.status==='preview'&&p.writable&&q.mode==='apply'&&initial&&authorized(opts)?commit(p,opts):p;
    }),
    prepare:(frame,prior)=>safe(()=>prepare(frame,prior)),confirm:(p,opts)=>safe(()=>commit(p,opts)),
    undo:(r,opts)=>safe(()=>revisit('undo',r,opts)),retry:(r,opts)=>safe(()=>revisit('retry',r,opts))
  });
}
