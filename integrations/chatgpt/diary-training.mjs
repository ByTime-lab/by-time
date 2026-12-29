// Transport-free host adapter. Only the connected diary owns plans and actuals.
// Keep previews and one-use receipts in this signed-in session, never serialize them.
import {diarySession, hasPendingMeal, hasPendingTraining, issueCode, result, sameReminderClock,
  validDate, writing} from './diary-client.mjs';
import {strengthChecks} from './diary-strength.mjs';
import exercises from '../../data/exercises.json' with {type:'json'};
import {foodName, recognized, values as mealValues} from './diary-food.mjs';

const names = new Set(exercises.map(r=>r[1]));
const aliases = new Map(Object.entries({深蹲:'杠铃深蹲',卧推:'平板卧推',杠铃卧推:'平板卧推',
  硬拉:'传统硬拉',引体:'引体向上',前蹲:'杠铃前蹲',坐姿绳索划船:'坐姿划船',窄握卧推:'窄距卧推'}));
const slots = ['早餐','午餐','晚餐','加餐','其他'];
const phases = ['正式','热身','活动度'];
// Older log tools have no expected-version field. Serialize writes sharing
// the same grant through the final read-back, even across adapter instances.
const movement = ['name','sets','reps','kg','seconds','distanceM','perSide','side','phase','restSeconds','rpe','rpeMax','rir'];
const record = [...movement,'failed','failedReps','completedSets','pain'];
const remaining = ['name','kg','reps','seconds','distanceM','perSide','restSeconds'];
const wholeFields=[['reps',1,500],['restSeconds',0,3600],['rir',0,10]];
const decimalFields=[['kg',0,1200],['seconds',.01,86400],['distanceM',.01,200000],['rpe',1,10],['rpeMax',1,10]];
const version = n=>Number.isSafeInteger(n)&&n>=0;
const id = v=>typeof v==='string'&&/^[a-zA-Z0-9_-]{1,64}$/.test(v)&&
  !/^(?:sk[-_]|gh[pousr]_|github_pat_|bearer[-_]|api[-_]?key[-_]|password[-_]|token[-_])/i.test(v)&&
  !/^(?:86[-_]?)?1[3-9]\d[-_]?\d{4}[-_]?\d{4}$/.test(v);
const clock = t=>typeof t==='string'&&/^(?:[01]\d|2[0-3]):[0-5]\d$/.test(t);
const dateOK = d=>validDate(d)&&d>='1900-01-01';
const shift = (d,n)=>new Date(Date.parse(d)+n*86400000).toISOString().slice(0,10);
const within = (v,min,max)=>Number.isFinite(v)&&v>=min&&v<=max;
const integer = (v,min,max)=>Number.isInteger(v)&&within(v,min,max);
const rounded = n=>Math.round(n*100)/100;
const close = (a,b)=>Number.isFinite(a)&&Math.abs(a-b)<.001;
const object = v=>v!==null&&typeof v==='object'&&!Array.isArray(v)&&Object.getPrototypeOf(v)===Object.prototype;
const dataField = (obj,k)=>{
  const d=Object.getOwnPropertyDescriptor(obj,k);
  return d?.enumerable&&Object.hasOwn(d,'value')&&d.value!==undefined;
};
const exact = (v,keys)=>object(v)&&Reflect.ownKeys(v).every(k=>keys.includes(k)&&dataField(v,k));
const pick = (obj,keys)=>Object.fromEntries(keys.filter(k=>Object.hasOwn(obj,k)).map(k=>[k,obj[k]]));
const equal = (a,b)=>a===b || Array.isArray(a)&&Array.isArray(b)&&a.length===b.length&&a.every((x,i)=>equal(x,b[i]))
  || object(a)&&object(b)&&Object.keys(a).length===Object.keys(b).length&&Object.keys(a).every(k=>Object.hasOwn(b,k)&&equal(a[k],b[k]));
const issues=new WeakMap();
export const trainingIssue=err=>issues.get(err);
const problem=err=>trainingIssue(err)??issueCode(err);
const safe = async fn=>{try{return await fn()}catch(e){return result(problem(e))}};
function require(ok,code='clarify') {
  if(!ok){
    const error=new Error();
    issues.set(error,code);
    throw error;
  }
}
const strength=strengthChecks({require,id,dateOK,integer,within,rounded,object,equal,exact,canonical:name=>canonicalName(name),
  exerciseIds:new Map(exercises.map(([key,name])=>[name,key]))});
// A model can supply data, not getters, hidden fields, sparse arrays, or
// array properties which structuredClone would copy outside the visible list.
function input(value,plans,depth=0,budget={left:4096}){
  require(--budget.left>=0&&depth<8);
  if(typeof value==='boolean'||Number.isFinite(value))return value;
  if(typeof value==='string'){require(value.length<=160);return value}
  const list=Array.isArray(value);
  require(list?Object.getPrototypeOf(value)===Array.prototype:object(value));
  const copy=list?[]:{},keys=Reflect.ownKeys(value);
  require(keys.length<=100);
  for(const k of keys){
    const d=Object.getOwnPropertyDescriptor(value,k);
    if(list&&k==='length'){require(d.value===keys.length-1);continue}
    require(typeof k==='string'&&k!=='__proto__'&&d?.enumerable&&Object.hasOwn(d,'value')&&
      (!list||k===String(copy.length)));
    if(!depth&&k==='plan'&&plans){
      // An externally copied plan is not the preview the user saw.
      require(plans.has(d.value));
      copy[k]=d.value;
    }else copy[k]=input(d.value,null,depth+1,budget);
  }
  return copy;
}

export {input as structuredInput};
function freeze(obj){
  if (obj&&typeof obj==='object') {for(const value of Object.values(obj)) freeze(value);Object.freeze(obj)}
  return obj;
}
const canonicalName=name=>aliases.get(name)??name;
const samePhase=(a,b)=>(a.phase??'正式')===(b.phase??'正式');
const sameExercise=(a,b)=>canonicalName(a.name)===canonicalName(b.name)&&samePhase(a,b);
// A missing side is ambiguous. Only two explicit, different sides prove
// that the second report cannot describe the first attempt.
const mayOverlap=(a,b)=>sameExercise(a,b)&&(!a.side||!b.side||a.side===b.side);
const normalizedRecord=w=>({...pick(w,record),name:canonicalName(w.name)});
const ownerKey=k=>/^(.*)-[1-9]\d?-[1-9]\d{0,2}$/.exec(k)?.[1];
function exercise(name){
  const canonical = canonicalName(name);
  require(names.has(canonical));
  return canonical;
}
function validFields(row){
  return object(row)&&integer(row.sets,1,100)&&(!('phase' in row)||phases.includes(row.phase))&&
    wholeFields.every(([k,lo,hi])=>!(k in row)||integer(row[k],lo,hi))&&
    decimalFields.every(([k,lo,hi])=>!(k in row)||within(row[k],lo,hi)&&rounded(row[k])===row[k])&&
    ['failed','perSide','pain'].every(k=>!(k in row)||typeof row[k]==='boolean')&&
    (!('side' in row)||['left','right'].includes(row.side)&&!row.perSide&&!!row.reps)&&
    (!('failedReps' in row)||integer(row.failedReps,1,500)&&row.sets===1&&!!row.reps)&&
    (!row.rpeMax||row.rpeMax>=row.rpe)&&(!row.perSide||!!row.reps);
}
function verifyAttemptFields(s,op){
  // Check the submitted fields again after reconnect and on retry. Have the
  // same safeguards for replacements that explicitly clear a failed count.
  const rows=op.args.actual?[op.args.actual]:op.args.workouts??(op.args.workout?[op.args.workout,op.old]:
    op.args.task?.movements??op.args.tasks?.flatMap(t=>t.movements??[])??[]);
  if(op.args.retryOf||op.old?.retryOf||op.stopAction)
    require(s.hasFailedSetAction(op.tool),'unsupported');
  if(op.args.workout&&op.old.details)require(s.hasAttemptDetails('correct','failedReps',1),'unsupported');
  for(const row of rows)for(const field of ['side','failedReps']){
    if(row&&Object.hasOwn(row,field))require(s.hasAttemptDetails(op.tool,field,row[field],!!op.args.task),'unsupported');
  }
}
export function checkMove(raw,plan=false){
  require(exact(raw,plan?movement:record)&&validFields(raw));
  const row={...pick(raw,plan?movement:record),name:exercise(raw.name)};
  if(row.name==='踝关节靠墙活动'&&!row.phase)row.phase='热身';
  require(row.failed||row.reps||row.seconds||row.distanceM||row.phase==='活动度');
  if(!plan){
    if(!('completedSets' in row)) row.completedSets=row.failed?0:row.sets;
    require(row.failed?row.sets===1&&row.completedSets===0:integer(row.completedSets,1,row.sets));
  }
  return row;
}

// Deliberately narrow grammar. A description or a skipped set is never a write.
export function parseTraining(text){
  if(typeof text!=='string'||text.length>2000)return result('clarify');
  const input=text.normalize('NFKC').trim().replace(/[。!]$/,'');
  const missed=input.match(/^(?:我)?(?:今天)?([\p{Script=Han}]{0,20}?)\s*最后一组\s*(?:没做|没有做|没练|跳过了)$/u);
  if(missed){
    try{
      return freeze(result('handoff',{input:{action:'missed',...(missed[1]?{name:exercise(missed[1])}:{})}}));
    }catch{return result('clarify')}
  }
  if(!input||/别记|不要|没做(?!成)|没练|明天|计划|原本|如果|假设|例如|准备|本来|打算|举例|想练|怎样|[?@{}\\]/.test(input))
    return result('handoff');
  const source=input.replace(/^(?:请)?(?:帮我)?(?:记录|记下|记一下|记)?(?:今天)?(?:实际)?[: ]*/,'');
  const count=v=>Number(v)||'一二三四五六七八九十'.indexOf(v)+1;
  const step=source.match(/^([\p{Script=Han}]{0,20}?)第([一二三四五六七八九十]|\d{1,3})组\s*(.*?)$/u);
  try{
    if(step){
      const setNumber=count(step[2]);
      require(integer(setNumber,1,100));
      const side=step[1].match(/(左侧|右侧)$/u)?.[1],name=side?step[1].slice(0,-2):step[1];
      const actual={sets:1,...(name?{name:exercise(name)}:{}),...(side?{side:side==='左侧'?'left':'right'}:{})};
      const time=step[3].match(/,\s*剩(?:下|余)(?:最多|只有)?\s*(\d{1,3})\s*分钟$/u);
      if(time)require(integer(+time[1],1,180));
      let body=(time?step[3].slice(0,time.index):step[3]).trim();
      const effort=body.match(/\s*(?:RPE|强度)\s*(\d{1,2}(?:\.\d)?)$/iu);
      if(effort){
        require(within(+effort[1],1,10));
        actual.rpe=+effort[1];body=body.slice(0,effort.index);
      }
      const completed=body.match(/^(?:做了?|完成了?)\s*([一二三四五六七八九十]|\d{1,3})\s*(?:次|个)(?:,?\s*(?:失败|未完成)\s*([一二三四五六七八九十]|\d{1,3})\s*次)?$/u);
      const last=body.match(/^最后一(?:次|下)(?:没起来|没推起|没完成|失败了?),?\s*前\s*([一二三四五六七八九十]|\d{1,3})\s*次(?:完成了?|成功)$/u);
      const fail=body.match(/^(?:失败了?|没做成)(?:,\s*(?:之前|前)([一二三四五六七八九十]|\d{1,3})组不变)?$/u);
      if(completed||last){
        actual.reps=count((completed??last)[1]);
        require(integer(actual.reps,1,500));
        if(last||completed[2]){
          actual.failedReps=last?1:count(completed[2]);
          require(integer(actual.failedReps,1,500));
        }
      }else{
        require(fail&&(!fail[1]||count(fail[1])===setNumber-1)&&!side);
        Object.assign(actual,{failed:true,completedSets:0});
      }
      return freeze(result('preview',{input:{action:'step',setNumber,actual},...(time?{remainingMinutes:+time[1]}:{})}));
    }
    const chunks=source.split(/\r?\n|;/);
    require(chunks.length<=40);
    const workouts=chunks.map(line=>{
      const m=line.trim().match(/^(热身|正式|活动度)?\s*([\p{Script=Han}]{2,22})\s*(?:(\d{1,4}(?:\.\d{1,2})?)\s*(?:kg|公斤|千克)\s*)?(?:(\d{1,3})\s*(?:[x×*]|组)\s*)?(\d{1,6})(次|个|秒|米|分钟)?\s*(\/侧|每侧)?(?:\s*(?:RPE|强度)\s*(\d{1,2}(?:\.\d)?)(?:[-–至](\d{1,2}(?:\.\d)?))?)?(?:\s*休息(\d{1,4})秒)?$/iu);
      require(m&&(m[4]||m[6]));
      const [,phase,name,weight,sets,value,unit,side,effort,upper,rest]=m;
      const field=unit==='米'?'distanceM':unit==='秒'||unit==='分钟'?'seconds':'reps';
      return checkMove({name,sets:+(sets??1),[field]:+value*(unit==='分钟'?60:1),
        ...(phase?{phase}:{}),...(weight?{kg:+weight}:{}),...(side?{perSide:true}:{}),
        ...(effort?{rpe:+effort}:{}),...(upper?{rpeMax:+upper}:{}),...(rest?{restSeconds:+rest}:{})});
    });
    return freeze(result('preview',{input:{action:'log',workouts}}));
  }catch{return result('clarify')}
}

// The old numeric volumeKg is a subtotal, never proof of a zero load.
// A summary-only older diary cannot establish whether any load was omitted.
function volumeFields(summary,unknown){
  const knownVolumeKg=summary?.volumeKg??0;
  if(summary&&['unknownLoadSets','knownVolumeKg','totalVolumeKg'].some(k=>k in summary)){
    require(integer(summary.unknownLoadSets,0,summary.workSets??summary.sets)&&
      close(summary.knownVolumeKg,knownVolumeKg)&&
      (summary.unknownLoadSets?summary.totalVolumeKg===null:close(summary.totalVolumeKg,knownVolumeKg))&&
      (unknown==null||summary.unknownLoadSets===unknown),'conflict');
    unknown=summary.unknownLoadSets;
  }
  return {knownVolumeKg,unknownLoadSets:unknown??null,totalVolumeKg:unknown===0?knownVolumeKg:null};
}
function publicPosition(w){
  const key=w.stepKey??w.priorStepKey;
  if(key===undefined)return {};
  const m=/^([a-zA-Z0-9_-]{1,64})-([1-9]\d?)-([1-9]\d{0,2})$/.exec(key);
  require(m&&id(m[1])&&integer(+m[2],1,40)&&integer(+m[3],1,100),'conflict');
  return {taskId:m[1],movementNumber:+m[2],setNumber:+m[3],
    ...(w.priorStepKey?{priorAttempt:true}:{}),...(w.retryOf?{retryOf:w.retryOf}:{})};
}
// An adjusted slot and an individual set's frozen prescription are two
// distinct facts. Keep both out of previews, copied objects and write inputs.
const revisedSlots=new WeakSet(),prescribedAttempts=new WeakSet();
const sameIdentity=(a,b)=>sameExercise(a,b)&&a.side===b.side&&!!a.perSide===!!b.perSide;
function historyWorkout(w,existing){
  const projected={...pick(w,['id',...record,'volumeKg','planRestSeconds']),...publicPosition(w),
    ...(['top','backoff'].includes(w.details?.setRole)?{setRole:w.details.setRole}:{}),
    name:names.has(canonicalName(w.name))?canonicalName(w.name):'自定义动作'};
  if(existing){
    // Compare the complete stored set including owner, position, side and
    // any imported details. Only the scoped projection has plan evidence.
    const {planMovement,planRestSeconds,...saved}=w;
    require(equal(saved,existing),'conflict');
  }
  if('planMovement' in w){
    const m=w.planMovement;
    require((w.stepKey||w.priorStepKey)&&exact(m,['name','phase','perSide','side'])&&
      typeof m.name==='string'&&m.name===canonicalName(w.name)&&(!('phase' in m)||phases.includes(m.phase))&&
      (!('perSide' in m)||typeof m.perSide==='boolean')&&sameIdentity(w,m),'conflict');
    if(names.has(m.name)){
      prescribedAttempts.add(projected);
      if(existing)prescribedAttempts.add(existing);
    }
  }
  return projected;
}
function validSlot(row,m){
  if(sameExercise(row,m))return (!m.side||m.side===row.side)&&!(m.perSide&&row.side);
  // Do not reinterpret a failed set, change of phase, or unilateral work
  // as a completion of the new prescription.
  return revisedSlots.has(m)&&prescribedAttempts.has(row)&&row.completedSets===1&&!row.failed&&
    samePhase(row,m)&&row.side===m.side&&!!row.perSide===!!m.perSide;
}
// The service's completed count is for the slot. In a mixed slot, show
// separately what was actually done for each exercise at its own load.
function exerciseBreakdown(m,rows){
  if(!rows.some(w=>!sameExercise(w,m)))return {};
  const completedByExercise=[];
  let currentCompleted=0;
  for(const row of rows){
    if(!row.completedSets)continue;
    const name=canonicalName(row.name);
    require(names.has(name),'conflict');
    let group=completedByExercise.find(v=>sameIdentity(v,row));
    if(!group){
      group={name,phase:row.phase??'正式',...pick(row,['side','perSide']),positions:[],knownVolumeKg:0,unknownLoadSets:0};
      completedByExercise.push(group);
    }
    group.positions.push(row.setNumber??publicPosition(row).setNumber);
    group.knownVolumeKg=rounded(group.knownVolumeKg+row.volumeKg);
    if(group.phase==='正式'&&row.reps&&row.kg===undefined)group.unknownLoadSets++;
    if(sameIdentity(m,row))currentCompleted++;
  }
  for(const group of completedByExercise){
    group.positions.sort((a,b)=>a-b);
    group.totalVolumeKg=group.unknownLoadSets?null:group.knownVolumeKg;
  }
  completedByExercise.sort((a,b)=>a.positions[0]-b.positions[0]);
  return {currentCompleted,completedByExercise};
}
export function verifyTotals(d){
  const rows=d.workouts??[];
  require(Array.isArray(rows),'conflict');
  if(!rows.length&&!d.training)return volumeFields(null,0);
  const sum={completedSets:0,workSets:0,volumeKg:0,durationMinutes:0,distanceM:0};
  let rated=0,low=0,high=0,unknown=0;
  const steps=new Set(),ids=new Set(),archived=new Map();
  for(const w of rows){
    require(validFields(w)&&typeof w.name==='string'&&id(w.id)&&!ids.has(w.id)&&
      integer(w.completedSets,0,w.sets)&&(w.failed?w.completedSets===0:w.completedSets>0),'conflict');
    ids.add(w.id);
    if('planRestSeconds' in w)require(integer(w.planRestSeconds,0,3600)&&(w.stepKey||w.priorStepKey),'conflict');
    if(w.stepKey!==undefined||w.priorStepKey!==undefined||w.retryOf!==undefined){
      const active=w.stepKey!==undefined;
      const key=active?w.stepKey:w.priorStepKey;
      require(typeof key==='string'&&w.sets===1&&!steps.has(key)&&
        (active?w.priorStepKey===undefined:w.failed),'conflict');
      publicPosition(w);
      const prior=archived.get(key);
      if(prior||w.retryOf!==undefined){
        require(prior&&prior.id===w.retryOf&&sameExercise(prior,w)&&prior.side===w.side&&
          !!prior.perSide===!!w.perSide&&prior.details?.setRole===w.details?.setRole,'conflict');
        archived.delete(key);
      }
      if(active)steps.add(key);
      else archived.set(key,w);
    }
    const n=w.completedSets;
    const work=!w.phase||w.phase==='正式';
    if(work&&w.reps&&w.kg===undefined)unknown+=n;
    const value=work?rounded(n*(w.kg??0)*(w.reps??0)*(w.perSide?2:1)):0;
    require(close(w.volumeKg,value),'conflict');
    sum.completedSets+=n;sum.workSets+=work?n:0;sum.volumeKg+=value;
    sum.durationMinutes+=n*(w.seconds??0)/60;sum.distanceM+=n*(w.distanceM??0);
    if(work&&w.rpe){rated+=n;low+=n*w.rpe;high+=n*(w.rpeMax??w.rpe)}
  }
  require(!archived.size,'conflict');
  for(const [k,v] of Object.entries(sum))require(close(d.training?.[k],rounded(v)),'conflict');
  if('ratedSets' in d.training||'meanRpe' in d.training||'meanRpeUpper' in d.training){
    require(d.training.ratedSets===rated&&d.training.meanRpe===(rated?rounded(low/rated):null)&&
      d.training.meanRpeUpper===(rated?rounded(high/rated):null),'conflict');
  }
  return volumeFields(d.training,unknown);
}
function taskProgress(task,rows){
  const sets=new Set();
  const progress=task.movements.map(m=>({name:m.name,sets:m.sets,completed:0}));
  for(const row of rows){
    if(!row.stepKey||ownerKey(row.stepKey)!==task.id)continue;
    const parts=row.stepKey.slice(task.id.length+1).match(/^([1-9]\d?)-([1-9]\d{0,2})$/);
    require(parts&&integer(+parts[1],1,progress.length)&&integer(+parts[2],1,progress[+parts[1]-1].sets)
      &&validSlot(row,task.movements[+parts[1]-1])&&!sets.has(row.stepKey),'conflict');
    sets.add(row.stepKey);progress[+parts[1]-1].completed+=row.completedSets;
  }
  return progress;
}
const finished = progress=>progress.every(m=>m.completed===m.sets);
function validateTask(t){
  require(id(t?.id)&&['待办','完成','跳过'].includes(t.status)&&
    (t.start===undefined||clock(t.start))&&(t.end===undefined||clock(t.end)&&t.start<t.end),'conflict');
  if(t.movements!==undefined)require(t.type==='训练'&&Array.isArray(t.movements)&&integer(t.movements.length,1,40)&&
    t.movements.every(m=>validFields(m)&&typeof m.name==='string'&&!('completedSets' in m)&&!m.failed&&!m.failedReps),'conflict');
  if(t.movements&&Array.isArray(t.originalMoves)&&t.originalMoves.length===t.movements.length){
    t.movements.forEach((m,i)=>{
      const old=t.originalMoves[i];
      if(validFields(old)&&names.has(canonicalName(old.name))&&names.has(canonicalName(m.name))&&
        samePhase(old,m)&&old.side===m.side&&!!old.perSide===!!m.perSide)revisedSlots.add(m);
    });
  }
}
async function readDay(s,date){
  const d=structuredClone(await s.day(date));
  require(Array.isArray(d.tasks)&&Array.isArray(d.workouts)&&Array.isArray(d.meals),'conflict');
  verifyTotals(d);
  for(const t of d.tasks)validateTask(t);
  const planned=new Map(d.tasks.filter(t=>t.movements).map(t=>[t.id,t]));
  let needProof=false;
  for(const w of d.workouts){
    if(!w.stepKey)continue;
    const {taskId,movementNumber}=publicPosition(w);
    const m=planned.get(taskId)?.movements[movementNumber-1];
    require(m,'conflict');
    if(!sameExercise(w,m)){
      require(revisedSlots.has(m),'conflict');
      needProof=true;
    }
  }
  if(needProof)await trainingHistory(s,{end:date,days:1,details:true},date,d);
  for(const t of planned.values())taskProgress(t,d.workouts);
  return d;
}

// Recover a training task ID and version in a fresh conversation. This read
// does not require meals, measurements, actuals or a write capability.
async function scheduleView(s,date){
  const r=await s.call('history',{category:'日程',end:date,days:1,details:true});
  require(r.from===date&&r.to===date&&r.truncated===false&&Array.isArray(r.daily)&&
    r.daily.length<=1&&r.daily.length===r.daysWithRecords,'conflict');
  if(!r.daily.length)return freeze(result('read',{date,version:null,tasks:[]}));
  const [d]=r.daily;
  require(exact(d,['date','version','tasks'])&&d.date===date&&version(d.version)&&d.version>0&&
    Array.isArray(d.tasks)&&d.tasks.length>0,'conflict');
  const ids=new Set(),tasks=[];
  for(const t of d.tasks){
    validateTask(t);
    require(!ids.has(t.id),'conflict');
    ids.add(t.id);
    if(t.type!=='训练')continue;
    tasks.push({...pick(t,['id','start','end','status']),movements:(t.movements??[]).map((m,i)=>{
      const slot={...pick(m,movement),movementNumber:i+1,name:names.has(canonicalName(m.name))?canonicalName(m.name):'自定义动作'};
      if(revisedSlots.has(m))revisedSlots.add(slot);
      return slot;
    })});
  }
  return freeze(result('read',{date,version:d.version,tasks}));
}

// A training timer can resume in a new conversation from two scoped reads.
// The task and its attempts must describe the same revision of the same day.
// There is no timestamp for an individual set, so remaining rest is unknown.
async function resumeTraining(s,q,today){
  require(exact(q,['date','taskId','movementNumber','name','includeUpcoming'])&&
    (!('includeUpcoming' in q)||typeof q.includeUpcoming==='boolean'));
  const date=q.date??today;
  require(dateOK(date)&&date<=today&&(!('taskId' in q)||id(q.taskId))&&
    (!('movementNumber' in q)||q.taskId&&integer(q.movementNumber,1,40)));
  const name=q.name===undefined?null:exercise(q.name);
  const day=await scheduleView(s,date);
  let tasks=day.tasks.filter(t=>t.movements.length&&t.status!=='跳过'&&(!q.taskId||q.taskId===t.id)&&
    (!name||t.movements.some(m=>m.name===name)));
  if(q.taskId||name)require(tasks.length);
  if(!tasks.length)return freeze(result('read',{date,version:day.version,taskId:null,nextSetNumber:null}));
  const h=await trainingHistory(s,{end:date,days:1,details:true},today);
  const actual=h.daily[0];
  if(actual)require(actual.version===day.version,'conflict');
  else require(equal(day,await scheduleView(s,date)),'conflict');
  const rows=actual?.workouts??[];
  const sessions=new Map(day.tasks.map(t=>[t.id,t.movements]));
  require(rows.every(w=>!w.taskId||w.setNumber<=sessions.get(w.taskId)?.[w.movementNumber-1]?.sets),'conflict');
  if(tasks.some(t=>t.status==='待办'))tasks=tasks.filter(t=>t.status==='待办');
  const options=[];
  for(const t of tasks){
    for(const m of t.movements){
      if(q.movementNumber&&q.movementNumber!==m.movementNumber||name&&name!==m.name)continue;
      options.push({taskId:t.id,movementNumber:m.movementNumber,name:m.name,phase:m.phase??'正式',
        ...(m.side?{side:m.side}:{}),...(t.start?{start:t.start}:{})});
    }
  }
  require(options.length);
  if(tasks.length>1||name&&options.length>1)
    return freeze(result('clarify',{date,version:day.version,choices:options}));
  const task=tasks[0],linked=rows.filter(w=>w.taskId===task.id&&!w.priorAttempt);
  require(linked.every(w=>w.movementNumber<=task.movements.length),'conflict');
  const progress=task.movements.map(m=>{
    const records=linked.filter(w=>w.movementNumber===m.movementNumber);
    const taken=new Set(records.map(w=>w.setNumber));
    require(taken.size===records.length&&records.every(w=>w.setNumber<=m.sets&&validSlot(w,m)),'conflict');
    let next=1;
    while(taken.has(next))next++;
    return {name:m.name,movementNumber:m.movementNumber,sets:m.sets,
      completed:records.reduce((n,w)=>n+w.completedSets,0),failed:records.filter(w=>w.failed).length,
      nextSetNumber:next<=m.sets?next:null,...exerciseBreakdown(m,records)};
  });
  const allDone=finished(progress);
  require(task.status!=='完成'||allDone,'conflict');
  const chosen=options.find(o=>progress[o.movementNumber-1].nextSetNumber!==null)??options.at(-1);
  const movement=task.movements[chosen.movementNumber-1],current=progress[chosen.movementNumber-1];
  const stray=rows.some(w=>!w.taskId&&mayOverlap(w,movement));
  if(stray||movement.name==='自定义动作')return freeze(result('clarify',{date,version:day.version,choices:options}));
  const last=linked.filter(w=>w.movementNumber===chosen.movementNumber).sort((a,b)=>b.setNumber-a.setNumber)[0]??null;
  let reviewRequired=progress.some(p=>p.failed>0||
    (p.nextSetNumber===null?p.completed!==p.sets:p.completed!==p.nextSetNumber-1));
  // The running clock must use this exact plan revision. Do not treat a
  // gap, a stray same-name attempt or a custom movement as a known dose.
  const upcoming=[];
  if(q.includeUpcoming){
    for(const [i,p] of progress.entries()){
      if(upcoming.length&&p.completed)reviewRequired=true;
      if(p.nextSetNumber===null)continue;
      const m=task.movements[i];
      if(m.name==='自定义动作'||rows.some(w=>!w.taskId&&mayOverlap(w,m)))
        reviewRequired=true;
      upcoming.push({...m,firstSetNumber:p.nextSetNumber,sets:m.sets-p.completed});
    }
  }
  const canAct=tool=>{
    try{return s.hasFailedSetAction(tool)&&Boolean(s.allow(tool,true))}
    catch{s.assertScope();return false}
  };
  const failedSets=linked.filter(w=>w.failed).map(w=>({...pick(w,['id','name','movementNumber','setNumber','side']),
    canRetry:canAct('step')}));
  const canStopAfter=linked.at(-1)?.failed&&canAct('correct')
    ?linked.at(-1).id:null;
  const canRest=last&&!last.failed&&current.nextSetNumber===last.setNumber+1;
  const fallback=canRest&&sameExercise(last,movement)?movement.restSeconds:null;
  const restSeconds=canRest?last.restSeconds??last.planRestSeconds??fallback??null:null;
  return freeze(result('read',{date,version:day.version,taskId:task.id,movementNumber:chosen.movementNumber,
    movement,nextSetNumber:current.nextSetNumber,progress,last,finished:allDone,reviewRequired,failedSets,canStopAfter,
    ...(q.includeUpcoming&&!reviewRequired?{upcoming}:{}),
    restSeconds,...(restSeconds!==null?{restBasis:last.restSeconds!==undefined?'已记录':
      last.planRestSeconds!==undefined?'上组计划':'当前计划'}:{}),
    remainingRestSeconds:null,knownVolumeKg:h.knownVolumeKg,totalVolumeKg:h.totalVolumeKg,unknownLoadSets:h.unknownLoadSets}));
}
// Raw titles, notes, links, account fields and uploaded content never become a new tool input.
const goalTerms=new Set([
  ...exercises.flatMap(e=>e[5]), ...'fat-loss 减脂 muscle-gain 增肌 maintenance 维持体重 recomposition 改善身体组成 max-strength 提升最大力量 relative-strength 提升相对力量 power 提升爆发力 strength-endurance 提升力量耐力 aerobic 提升有氧耐力 running 跑步耐力 speed 短跑加速与速度 agility 敏捷与变向 hybrid 混合体能赛 powerlifting 力量举三项 squat 深蹲专项 bench 卧推专项 deadlift 硬拉专项 pull-up 引体向上专项 overhead-press 推举专项 rowing 划船机专项 movement-specialty 指定动作专项 technique 改善运动技术 mobility 改善活动度 consistency 建立训练习惯'.split(' ')
]);
const equipmentTerms=new Set(['健身房','家用','徒手','弹力带',...exercises.map(e=>e[3])]);
// Checked projections shared by the day planner and execution cards.
// Only an ordered prefix of confirmed attempts allows removal of pending
// slots. Validate frozen per-set rests against the ordinary diary projection.
export async function remainingState(s,d,taskId){
  const t=d.tasks.find(t=>t.id===taskId&&t.type==='训练');
  if(!t?.movements||t.status!=='待办'||t.stoppedAfter||
     t.slotStatus&&!['active','planned'].includes(t.slotStatus)||t.syncDetails?.some(x=>x?.timing))return null;
  const plan=t.movements.map((m,i)=>({...pick(m,movement),name:canonicalName(m.name),movementNumber:i+1}));
  if(!d.workouts.length||plan.some(m=>!names.has(m.name)||!m.reps&&!m.seconds)||
      d.workouts.some(w=>!w.stepKey&&!w.priorStepKey&&plan.some(m=>m.name===canonicalName(w.name))))return null;
  const h=await trainingHistory(s,{end:d.date,days:1,details:true},d.date,d);
  const rows=h.daily[0].workouts.filter(w=>w.taskId===taskId&&!w.priorAttempt);
  if(!rows.length||rows.some(w=>w.failed||w.sets!==1||w.completedSets!==1||w.name==='自定义动作'))return null;
  const taken=new Map(rows.map(w=>[w.movementNumber+'-'+w.setNumber,w]));
  let last;
  const done=plan.map(()=>0),upcoming=[];
  for(const [i,m] of plan.entries()){
    for(let n=1;n<=m.sets;n++){
      const w=taken.get(m.movementNumber+'-'+n);
      if(!w)break;
      if(upcoming.length)return null;
      last=w;
      done[i]++;
    }
    if(done[i]<m.sets)upcoming.push({...m,sets:m.sets-done[i],firstSetNumber:done[i]+1});
  }
  if(!last||!upcoming.length||done.reduce((a,b)=>a+b,0)!==rows.length)return null;
  return {movement:plan[last.movementNumber-1],upcoming,last,done};
}
export {id as recordId,readDay as readTrainingDay,mealLedger,exercise as knownExercise};
export const isGoal=v=>goalTerms.has(v);
export const isEquipment=v=>equipmentTerms.has(v);
const terms=(values,dict)=>Array.isArray(values)?[...new Set(values.filter(x=>dict.has(x)))]:[];
// Only fixed labels and projections of checked numbers can enter the model
// context. Do not try to recognize all possible names, URLs or secrets.
const vocabulary={
  missing:new Set('年龄 性别 身高 体重 腰围 体脂率 训练目标 目标 活动水平 活动量 运动量 训练频率 训练天数 饮食目标 热量目标 能量目标 热量 能量 蛋白质 碳水 碳水化合物 脂肪 膳食纤维 饮食记录 用餐记录 餐食份量'.split(' ')),
  method:new Set('基础安排 全身 全身训练 上下肢 上下肢分化 推拉腿 推拉腿分化 二分化 三分化 四分化 五分化 六分化 自定义 自定义训练 线性周期 波动周期 力量训练 增肌训练 循环训练 耐力训练 专项训练 恢复训练 休息 多组力量 多组增肌 主观强度调节 循环抗阻 有氧间歇 区块周期'.split(' ')),
  readiness:new Set('资料不足 数据不足 待补充 恢复良好 恢复不足 注意恢复 适当减量 正常训练 正常 减量 休息 暂停训练 常规 先核对疼痛'.split(' ')),
  reason:new Set(['参考已记组数','参考近期训练','参考近期表现','沿用原计划','保持原计划',
    '睡眠不足','近期睡眠不足','主观疲劳较高','近期训练强度较高','疲劳较高','缺少训练记录','缺少睡眠记录','缺少训练感受']),
  target:new Set('手动 手动设置 固定 固定目标 自动 自动估算 个人档案 当日目标 个人目标 用户设置 当日生效目标 本次临时目标 个人信息估算 个人信息待补 无历史目标'.split(' ')),
};
const label=(value,domain)=>vocabulary[domain].has(value)?value:null;
const selected=(values,domain)=>terms(values,vocabulary[domain]);
function timeWindows(values){
  if(!Array.isArray(values))return [];
  return values.filter(x=>{
    if(typeof x!=='string')return false;
    const parts=x.split('–');
    return parts.length===2&&parts.every(clock)&&parts[0]<parts[1];
  });
}
const measurementBounds={weightKg:[20,450],heightCm:[70,260],waistCm:[30,300],bodyFatPct:[1,75],age:[18,110]};
const macros = values=>Object.fromEntries(['kcal','protein','carbs','fat'].map(k=>[k,
  Number.isFinite(values?.[k])?values[k]:null]));
function profileView(p,date){
  require(p?.date===date&&version(p.version)&&dateOK(p.asOf)&&p.asOf<=date,'conflict');
  const measurements={};
  for(const k of ['weightKg','heightCm','waistCm','bodyFatPct','age','sex']){
    const point=p.measurements?.[k];
    if(!point)continue;
    require(dateOK(point.date)&&point.date<=p.asOf&&
      (k==='sex'?['男','女'].includes(point.value):within(point.value,...measurementBounds[k])&&
        (k!=='age'||Number.isInteger(point.value))),'conflict');
    measurements[k]={date:point.date,value:point.value};
  }
  const strength=(p.strength??[]).filter(x=>names.has(x.name)).map(x=>{
    const lifts={};
    for(const k of ['best','single','latest','test']){
      const v=x[k];
      if(!v)continue;
      require(dateOK(v.date)&&v.date<=p.asOf,'conflict');
      lifts[k]={date:v.date,source:['单次','测试','估算'].includes(v.source)?v.source:null,
        ...Object.fromEntries(['kg','reps','maxKg','value'].filter(key=>Number.isFinite(v[key])).map(key=>[key,v[key]]))};
    }
    return {name:x.name,bodyWeightRatio:within(x.bodyWeightRatio,0,100)?x.bodyWeightRatio:null,...lifts};
  });
  const goals=p.goals??{};
  return {date,version:p.version,asOf:p.asOf,measurements,strength,priorities:terms(goals.priorities,goalTerms),
    equipment:terms(goals.equipment,equipmentTerms),goal:goalTerms.has(goals.goal)?goals.goal:null,minutes:integer(goals.minutes,5,180)?goals.minutes:null,
    nutrition:{targets:macros(p.nutrition?.effective),missing:selected(p.nutrition?.missing,'missing')}};
}

async function trainingHistory(s,q,today,existing){
  const {end=today,days=28,details=true}=q;
  require(exact(q,['end','days','exercise','details','match'])&&dateOK(end)&&end<=today&&integer(days,1,366)&&
    dateOK(shift(end,1-days))&&typeof details==='boolean');
  const name=q.exercise===undefined?null:exercise(q.exercise);
  const daily=[],matches=[];
  if('match' in q){
    require(name);
    strength.validateMatch(s,q.match);
  }
  // Detailed history returns only the last 14 active days. Bound each window
  // by calendar days so sparse histories and empty dates cannot create a gap.
  for(let left=days;left>0;){
    const count=Math.min(left,details?14:62);
    const from=shift(end,1-left),to=shift(from,count-1);
    const res=await s.call('history',{category:'训练',end:to,days:count,details,...(name?{exercise:name}:{}),
      ...(q.match?{match:q.match}:{})});
    require(res.from===from&&res.to===to&&res.truncated===false&&Array.isArray(res.daily)&&
      res.daily.length<=count&&res.daysWithRecords===res.daily.length,'conflict');
    if(existing)require(details&&!name&&res.daily.length===1&&res.daily[0].date===existing.date&&
      res.daily[0].version===existing.version&&res.daily[0].workouts?.length===existing.workouts.length&&
      equal(res.daily[0].training,existing.training),'conflict');
    let sets=0,volume=0,sessions=0,active=0,unknown=0;
    for(const d of res.daily){
      require(exact(d,['date','version','training',...(!name?['reportedSessions']:[]),...(details?['workouts']:[])])&&
        dateOK(d.date)&&d.date>=from&&d.date<=to&&(!daily.length||daily.at(-1).date<d.date)&&
        version(d.version)&&d.version>0&&version(d.training?.completedSets)&&within(d.training.volumeKg,0,1e12)&&
        integer(d.training.workSets,0,d.training.completedSets)&&(!('reportedSessions' in d)||integer(d.reportedSessions,0,100))&&
        (d.training.workSets>0||d.training.volumeKg===0),'conflict');
      let totals;
      if(details){
        require(Array.isArray(d.workouts)&&d.workouts.every(r=>(!name||r.name===name)&&
          (!q.match||(r.phase??'正式')==='正式'&&!!q.match.perSide===!!r.perSide&&q.match.side===r.side&&
            (!q.match.setRole||q.match.setRole===r.details?.setRole))),'conflict');
        totals=verifyTotals(d);
      }else totals=volumeFields(d.training,d.training.workSets===0?0:null);
      unknown=unknown===null||totals.unknownLoadSets===null?null:unknown+totals.unknownLoadSets;
      sets+=d.training.completedSets;volume+=d.training.volumeKg;
      if(d.training.completedSets)sessions++;
      if(d.training.workSets||d.reportedSessions)active++;
      daily.push({date:d.date,version:d.version,completedSets:d.training.completedSets,
        volumeKg:d.training.volumeKg,...totals,workSets:d.training.workSets,...pick(d,['reportedSessions']),
        ...(details?{workouts:d.workouts.map((w,i)=>historyWorkout(w,existing?.workouts[i]))}:{})});
    }
    require(res.stats?.sets===sets&&close(res.stats?.volumeKg,rounded(volume))&&
      (!('sessions' in res.stats)||res.stats.sessions===sessions)&&
      (!('activityDays' in res.stats)||res.stats.activityDays===active),'conflict');
    volumeFields(res.stats,unknown);
    if(q.match)matches.push(strength.matchPart(res.match,name,q.match,from,to,daily));
    left-=count;
  }
  const volumeKg=rounded(daily.reduce((n,d)=>n+d.volumeKg,0));
  const unknown=daily.some(d=>d.unknownLoadSets===null)?null:daily.reduce((n,d)=>n+d.unknownLoadSets,0);
  return freeze(result('read',{from:shift(end,1-days),to:end,days,daily,exercise:name,
    ...(q.match?{match:strength.combine(matches,name,q.match,shift(end,1-days),end)}:{}),
    completedSets:daily.reduce((n,d)=>n+d.completedSets,0),volumeKg,...volumeFields({volumeKg},unknown)}));
}

const focusAreas=new Set('全身 上肢 下肢 胸部 背部 肩部 腿部 臀腿 核心 手臂 大腿前侧 大腿后侧 臀部 小腿 肱二头肌 肱三头肌'.split(' '));
const allergyGroups=new Set('麸质谷物 甲壳类 鱼类 蛋类 花生 大豆 乳及乳制品 坚果 芝麻 软体动物'.split(' '));
export {foodName};
function timeFields(obj){
  if(obj.start!==undefined)require(clock(obj.start));
  if(obj.end!==undefined)require(clock(obj.start)&&clock(obj.end)&&obj.start<obj.end);
  return pick(obj,['start','end']);
}
function planQuery(kind,q,date){
  if(kind==='next_plan'){
    require(exact(q,['date','focus','minutes','fatigue','availableFrom','availableTo']));
    if(q.minutes!==undefined)require(integer(q.minutes,5,180));
    if(q.fatigue!==undefined)require(integer(q.fatigue,1,10));
    if(q.availableFrom!==undefined||q.availableTo!==undefined)
      require(clock(q.availableFrom)&&clock(q.availableTo)&&q.availableFrom<q.availableTo);
    const focus=q.focus&&!focusAreas.has(q.focus)?exercise(q.focus):q.focus;
    if(q.focus!==undefined)require(Boolean(focus));
    return {...pick(q,['minutes','fatigue','availableFrom','availableTo']),date,...(focus?{focus}:{})};
  }
  require(exact(q,['date','slot','slots','replace','diet','avoid','allergens','targets','kitchen','includeRice','exclude']));
  if('slot' in q)require(slots.includes(q.slot)&&!('slots' in q));
  if('replace' in q)require(slots.includes(q.replace)&&q.replace===q.slot);
  if('diet' in q)require(['均衡中式','地中海','得舒','植物性','不限'].includes(q.diet));
  if('includeRice' in q)require(typeof q.includeRice==='boolean');
  const list=(values,check,max=20)=>require(Array.isArray(values)&&integer(values.length,1,max)&&
    new Set(values).size===values.length&&values.every(check));
  if('slots' in q)list(q.slots,x=>slots.includes(x),5);
  if('avoid' in q)list(q.avoid,recognized);
  if('allergens' in q)list(q.allergens,x=>allergyGroups.has(x),allergyGroups.size);
  if('exclude' in q)list(q.exclude,x=>!!foodName(x));
  if('targets' in q){
    const t=q.targets;
    require(exact(t,['kcal','protein','carbs','fat'])&&within(t.kcal,1200,8000)&&within(t.protein,10,400)
      &&within(t.carbs,10,1000)&&within(t.fat,10,350));
  }
  if('kitchen' in q){
    const k=q.kitchen;
    require(exact(k,['budget','equipment','maxMinutes','pantry']));
    if('budget' in k)require(within(k.budget,0,10000));
    if('maxMinutes' in k)require(integer(k.maxMinutes,5,240));
    if('pantry' in k)list(k.pantry,recognized);
    if('equipment' in k)list(k.equipment,x=>['stove','steamer','rice-cooker'].includes(x),3);
  }
  // "slot" alone only changes alternative dishes on the host. Constrain
  // the generated menu as well, so a request for lunch cannot stage dinner.
  return {...pick(q,['slot','slots','replace','diet','avoid','allergens','targets','kitchen','includeRice','exclude']),
    ...(q.slot?{slots:[q.slot]}:{}),date,details:false};
}
function trainingDate(r,date){
  const t=r.training;
  require(r.date===date&&r.kind==='只读草案'&&dateOK(t?.date)&&Array.isArray(t.movements)&&
    r.profile?.date===date&&version(r.profile.version)&&r.asOf===r.profile.asOf&&
    dateOK(r.asOf)&&r.asOf<=date&&typeof r.readiness?.pain==='boolean','conflict');
  if(r.nextMeal)require(r.nextMeal.date===date&&r.nextMeal.version===r.profile.version,'conflict');
  if(r.readiness.pain)require(!t.movements.length,'conflict');
  return t.date;
}
function trainingEvidence(r){
  const {readiness:read,profile,training:t,asOf}=r;
  const sleepDates=read.sleepDates??[],sessions=read.sessions??[],references=t.referenceDays??[];
  for(const days of [sleepDates,references])require(Array.isArray(days)&&
    days.every(d=>dateOK(d)&&d<=asOf)&&new Set(days).size===days.length,'conflict');
  require(Array.isArray(sessions)&&sessions.every(v=>dateOK(v.date)&&v.date<=asOf&&version(v.workSets)),'conflict');
  const numeric=(v,min,max)=>{
    require(v==null||within(v,min,max),'conflict');
    return v??null;
  };
  const nutrition=r.nextMeal?.info;
  const constraints=profile.goals??{};
  return {sleepDates:[...sleepDates],sessions:sessions.map(v=>pick(v,['date','workSets'])),
    meanSleepHours:numeric(read.meanSleepHours,0,24),meanRpe:numeric(read.meanRpe,1,10),
    ratedWorkSets:numeric(read.ratedWorkSets,0,100000),fatigue:numeric(read.fatigue,1,10),
    pain:read.pain,priorities:terms(constraints.priorities,goalTerms),equipment:terms(constraints.equipment,equipmentTerms),
    methodReason:label(t.methodReason,'reason'),mealCount:numeric(nutrition?.meals,0,10000),
    confirmedMeals:nutrition?.completed===true,consumed:macros(nutrition?.totals)};
}
function trainingPlan(r,date){
  require(trainingDate(r,date)===date,'conflict');
  const t=r.training;
  if(t.assignedTask!==undefined)require(id(t.assignedTask)&&Array.isArray(r.tasks)&&
    r.tasks.filter(row=>row.id===t.assignedTask&&row.type==='训练'&&row.status==='待办').length===1,'conflict');
  const movements=t.movements.map(m=>{
    require(exact(m,[...movement,'reason']),'unsupported');
    return checkMove(pick(m,movement),true);
  });
  const canAdopt=integer(movements.length,1,40)&&!t.assignedTask&&!r.readiness.pain;
  const evidence=trainingEvidence(r);
  const reasons=selected(r.readiness.reasons,'reason');
  if(evidence.meanSleepHours!==null)reasons.push('近期平均睡眠 '+rounded(evidence.meanSleepHours)+' 小时');
  if(evidence.fatigue!==null)reasons.push('疲劳 '+evidence.fatigue+' 级');
  if(evidence.meanRpe!==null)reasons.push('近期平均主观强度 '+rounded(evidence.meanRpe)+' 级');
  const info={date,version:r.profile.version,asOf:r.asOf,goal:goalTerms.has(t.goal)?t.goal:null,
    execution:strength.execution(t.execution,movements),
    strengthEvidence:strength.evidence(t.strengthEvidence,movements,shift(r.asOf,-27),r.asOf),
    method:label(t.method,'method'),assignedTask:t.assignedTask??null,evidence,
    note:t.assignedTask?'已有训练安排。':evidence.pain?'已记录疼痛，暂停采纳。':
      !movements.length?'当前没有待采纳的动作。':null,
    readiness:label(r.readiness.status,'readiness'),reasons,
    missing:selected(r.profile.nutrition?.missing,'missing'),history:[...(t.referenceDays??[])],
    minutes:integer(t.available?.maxMinutes,0,180)?t.available.maxMinutes:null,windows:timeWindows(t.available?.windows),
    movements:movements.map((m,i)=>({...m,reason:selected(t.movements[i].reason,'reason')})),canAdopt};
  return {info,tasks:canAdopt?[{type:'训练',title:'训练',movements}]:[]};
}
const macroKeys=['kcal','protein','carbs','fat'];
const slotKeys=['breakfast','lunch','dinner','snack','other'];
const byNutrient=fn=>Object.fromEntries(macroKeys.map(k=>[k,fn(k)]));
const mapChecked=(row,signed=false)=>{
  require(object(row)&&macroKeys.every(k=>row[k]===null||
    within(row[k],signed?-10000000:0,10000000)&&rounded(row[k])===row[k]),'conflict');
  return macros(row);
};
const difference=(left,right)=>byNutrient(k=>left[k]==null||right[k]==null?null:rounded(left[k]-right[k]));
const aggregate=rows=>byNutrient(k=>rows.every(row=>row[k]!=null)?rounded(rows.reduce((n,row)=>n+row[k],0)):null);
const validPortions=items=>Array.isArray(items)&&integer(items.length,1,30)&&
  items.every(i=>exact(i,['foodId','name','grams'])&&typeof i.name==='string'&&foodName(i.foodId)===i.name&&
    within(i.grams,.01,10000)&&rounded(i.grams)===i.grams);
const menuTitle=(slot,items)=>slot+' · '+items.map(i=>i.name).join('、');
const sameDate=(row,date)=>object(row)&&(!Object.hasOwn(row,'date')||row.date===date);
function reservation(row,date){
  const index=slots.indexOf(row?.name);
  require(sameDate(row,date)&&index>=0&&slotKeys[index]===row.key&&(row.start===null||clock(row.start))&&
    (row.end===null||clock(row.start)&&clock(row.end)&&row.start<row.end),'conflict');
  return {name:row.name,key:row.key,start:row.start,end:row.end,totals:mapChecked(row.totals)};
}
// Only return checked numeric amounts and fixed labels, never the owner's plan titles, ids or notes.
function mealLedger(raw,date,replace){
  require(raw?.date===date&&integer(raw.mealCount,0,10000)&&typeof raw.estimated==='boolean'&&
    typeof raw.completed==='boolean'&&[null,'固定','自动'].includes(raw.targetMode)&&
    Array.isArray(raw.plans)&&raw.plans.length<=slots.length,'conflict');
  const {mealCount,estimated,completed,targetMode}=raw;
  const targets=mapChecked(raw.targets),actual=mapChecked(raw.actual);
  const completeByNutrient=byNutrient(k=>raw.completeByNutrient?.[k]);
  require(macroKeys.every(k=>typeof completeByNutrient[k]==='boolean'&&
    (!completeByNutrient[k]||actual[k]!=null)&&(mealCount>0||actual[k]===null)),'conflict');
  const status=!mealCount?'empty':macroKeys.every(k=>actual[k]===null)?'unknown':
    macroKeys.some(k=>!completeByNutrient[k])?'partial':estimated?'estimated':'complete';
  const plans=raw.plans.map(p=>reservation(p,date));
  const released=raw.released===null?null:reservation(raw.released,date);
  const all=released?[...plans,released]:plans;
  require(status===raw.status&&released?.name===replace&&
    new Set(all.map(p=>p.name)).size===all.length,'conflict');
  const reserved=aggregate(plans.map(p=>p.totals));
  const knownRemaining=difference(targets,actual),knownAvailable=difference(knownRemaining,reserved);
  const remaining=byNutrient(k=>completeByNutrient[k]?knownRemaining[k]:null);
  const available=difference(mealCount?remaining:targets,reserved);
  for(const [key,value] of Object.entries({reserved,knownRemaining,knownAvailable,remaining,available}))
    require(equal(mapChecked(raw[key],true),value),'conflict');
  return {date,targets,targetMode,actual,remaining,reserved,available,knownRemaining,knownAvailable,
    completeByNutrient,plans,released,mealCount,estimated,completed,status};
}
function verifyReservations(budget,rows){
  const all=budget.released?[...budget.plans,budget.released]:budget.plans;
  require(Array.isArray(rows)&&all.length===rows.length&&new Set(rows.map(r=>r?.id)).size===rows.length,'conflict');
  for(const plan of all){
    const row=rows.find(r=>r?.slot===plan.name);
    require(sameDate(row,budget.date)&&id(row.id)&&(row.start??null)===plan.start&&(row.end??null)===plan.end&&
      Array.isArray(row.items)&&row.items.every(i=>sameDate(i,budget.date))&&
      equal(plan.totals,macros(row.totals)),'conflict');
    if(validPortions(row.items))require(equal(plan.totals,mealValues(row.items)),'conflict');
  }
}
function mealPlan(r,date,q){
  require(r.date===date&&version(r.version)&&Array.isArray(r.plans)&&r.plans.length<=slots.length,'conflict');
  if(q.replace)require(r.budget!==undefined,'unsupported');
  const budget=r.budget===undefined?null:mealLedger(r.budget,date,q.replace);
  let replacement;
  if(budget){
    verifyReservations(budget,r.scheduled);
    require(equal(budget.reserved,mapChecked(r.reserved))&&equal(budget.available,mapChecked(r.available,true))&&
      budget.mealCount===r.info?.meals&&(r.info.completed===undefined||budget.completed===r.info.completed)&&
      equal(macros(r.info.remaining),budget.mealCount?budget.remaining:budget.targets)&&
      (!q.targets||equal(q.targets,budget.targets))&&macroKeys.every(k=>
        (r.info.totals?.[k]??null)===(budget.completeByNutrient[k]?budget.actual[k]:null)),'conflict');
    if(q.replace){
      const row=r.scheduled.find(s=>s.slot===q.replace);
      require(!budget.completed&&row&&validPortions(row.items),'conflict');
      // Never copy a free-form title or note back through an assistant-mediated replacement.
      require(row.note===undefined&&row.title===menuTitle(q.replace,row.items),'handoff');
      replacement={id:row.id,items:row.items};
    }
  }
  const blocked=r.preferences?.allergens??[],avoid=r.preferences?.dislikes??[];
  require(Array.isArray(blocked)&&Array.isArray(avoid)&&(!r.plans.length||r.status==='ready'&&
    blocked.every(x=>allergyGroups.has(x))&&(!q.allergens||q.allergens.every(x=>blocked.includes(x)))&&
    (!q.avoid||q.avoid.every(x=>avoid.includes(x)))),'conflict');
  const tasks=[],plans=[];
  for(const p of r.plans){
    require(sameDate(p,date),'conflict');
    if(!p.task)continue;
    const {meal}=p.task;
    require(slots.includes(p.slot)&&(!q.slots||q.slots.includes(p.slot))&&!plans.some(x=>x.slot===p.slot)&&p.task.type==='用餐'&&
      exact(p.task,['type','meal','title'])&&exact(meal,['slot','items'])&&meal.slot===p.slot&&
      Array.isArray(p.items)&&integer(p.items.length,1,30)&&Array.isArray(meal.items),'conflict');
    const items=p.items.map(item=>pick(item,['name','foodId','grams']));
    require(validPortions(items)&&items.every(i=>!q.exclude?.includes(i.foodId)&&!avoid.includes(i.name))
      &&equal(items,meal.items)&&p.task.title===menuTitle(p.slot,items),'conflict');
    require(p.items.every(i=>sameDate(i,date)&&Array.isArray(i.possibleAllergens)&&
      i.possibleAllergens.every(x=>allergyGroups.has(x)&&!blocked.includes(x))),'conflict');
    const nutrients=macros(p.nutrients);
    if(budget)require(equal(nutrients,mealValues(items))&&items.every((item,i)=>
      equal(macros(p.items[i].nutrients),mealValues([item]))),'conflict');
    for(const [key,total] of Object.entries(nutrients)){
      const amounts=p.items.map(item=>item.nutrients?.[key]);
      // Individual dishes and the aggregate are each rounded to two decimals.
      require(within(total,0,100000)&&amounts.every(n=>within(n,0,100000))&&
        Math.abs(total-amounts.reduce((a,b)=>a+b,0))<=(items.length+1)*.005+.00001,'conflict');
    }
    tasks.push({type:'用餐',title:menuTitle(p.slot,items),meal:{slot:p.slot,items}});
    plans.push({slot:p.slot,nutrients,items:items.map((item,i)=>({...item,nutrients:macros(p.items[i].nutrients),
      possibleAllergens:terms(p.items[i].possibleAllergens,allergyGroups)}))});
  }
  if(budget&&plans.length){
    const used=aggregate(plans.map(p=>p.nutrients));
    require(!budget.completed&&!plans.some(p=>budget.plans.some(s=>s.name===p.slot))&&
      macroKeys.every(k=>used[k]===0||used[k]<=(budget.available[k]??budget.knownAvailable[k]??-1)),'conflict');
  }
  const statusMessages=new Map([['unknown_allergen','过敏原信息不完整，暂停配餐。'],['target_missing','请先核对营养目标。'],
    ['completed','当天饮食已记完。'],['reserved','剩余额度已留给用餐计划。'],['reservation_missing','请先核对已安排餐食。'],
    ['intake_missing','当日摄入记录不完整。'],['target_reached','当日目标已达到。'],['no_match','暂未找到符合条件的餐食。']]);
  return {tasks,...(replacement?{replacement}:{}),info:{date,version:r.version,plans,budget,
    remaining:budget?.remaining??macros(r.info?.remaining),reserved:budget?.reserved??macros(),available:budget?.available??macros(),
    provisional:r.provisional===true,missing:selected(r.missing,'missing'),
    notice:'配方和份量为估算，请核对实际配料与交叉接触。计划不计入已吃。'+
      (replacement?'已释放原餐预留，确认后才替换。':budget?'负数表示超出。':'当前连接未提供可核对的用餐预留。'),
    note:statusMessages.get(r.status)??null,
    targetSource:label(r.targetSource,'target'),canAdopt:tasks.length>0}};
}

function prepareStep(d,q){
  require(exact(q,['action','date','version','taskId','movementNumber','setNumber','actual','retryOf'])&&
    integer(q.setNumber,1,100)&&object(q.actual)&&q.actual.sets===1);
  if('retryOf' in q)require(id(q.retryOf)&&id(q.taskId)&&q.movementNumber&&version(q.version));
  if(q.taskId!==undefined)require(id(q.taskId));
  if(q.movementNumber!==undefined)require(integer(q.movementNumber,1,40));
  const name=q.actual.name===undefined?null:exercise(q.actual.name);
  const matches=[];
  for(const task of d.tasks){
    if(task.type!=='训练'||!task.movements||task.status==='跳过'||(q.taskId&&q.taskId!==task.id))continue;
    task.movements.forEach((m,i)=>{
      if(q.movementNumber&&q.movementNumber!==i+1||m.sets<q.setNumber)return;
      if(name&&name!==canonicalName(m.name))return;
      if(q.actual.phase&&!samePhase(q.actual,m))return;
      if(m.side&&q.actual.side!==m.side||m.perSide&&q.actual.side)return;
      matches.push({task,m,number:i+1});
    });
  }
  require(matches.length===1);
  const [{task,m,number}]=matches;
  require(names.has(canonicalName(m.name)));
  const actual=checkMove({...q.actual,name:name??m.name,...(!q.actual.phase&&m.phase?{phase:m.phase}:{})});
  require(sameExercise(actual,m));
  const stepKey=task.id+'-'+number+'-'+q.setNumber;
  const prior=d.workouts.find(w=>w.stepKey===stepKey);
  if(prior&&(!q.retryOf||prior.retryOf===q.retryOf)){
    require(equal(normalizedRecord(prior),actual),'conflict');
    return {same:prior.id};
  }
  // A bare set number can continue the same exercise. After a replacement
  // or when filling a gap, do not infer a name across a change of exercise.
  if(!name&&!prior&&revisedSlots.has(m)){
    const prefix=task.id+'-'+number+'-';
    require(!d.workouts.some(w=>w.stepKey?.startsWith(prefix)&&
      publicPosition(w).setNumber>=q.setNumber-1&&!sameExercise(w,m)));
  }
  if(q.retryOf)require(prior?.id===q.retryOf&&prior.failed&&!prior.completedSets&&prior.side===actual.side&&
    !!prior.perSide===!!actual.perSide&&prior.details?.setRole===task.syncDetails?.[number-1]?.setRole,'conflict');
  require(task.status==='待办'&&!d.workouts.some(w=>!w.stepKey&&!w.priorStepKey&&mayOverlap(w,actual)));
  // Do not infer the intervening sets or count a previously failed set twice.
  for(let n=1;n<q.setNumber;n++)require(d.workouts.some(w=>w.stepKey===task.id+'-'+number+'-'+n));
  const args={date:d.date,version:d.version,taskId:task.id,movementNumber:number,setNumber:q.setNumber,actual};
  if(q.retryOf)args.retryOf=q.retryOf;
  return {tool:'step',args,stepKey,task,preview:{actual,movementNumber:number,setNumber:q.setNumber,
    ...(q.retryOf?{retryOf:q.retryOf,keepFailed:true}:{})}};
}
function prepareLog(d,q){
  require(exact(q,['action','date','version','workouts','extra'])&&Array.isArray(q.workouts)
    &&integer(q.workouts.length,1,80));
  const workouts=q.workouts.map(w=>checkMove(w));
  const overlaps=workouts.some(m=>d.workouts.some(w=>mayOverlap(w,m)));
  if(q.extra!==undefined)require(typeof q.extra==='boolean');
  if(q.extra){
    require(overlaps&&workouts.length===1&&workouts[0].sets===1);
  }else{
    if(overlaps&&workouts.length===1){
      const matches=d.workouts.filter(w=>!w.stepKey&&!w.priorStepKey&&equal(normalizedRecord(w),workouts[0]));
      if(matches.length===1)return {same:matches[0].id};
    }
    require(!overlaps);
  }
  require(!hasPendingTraining(d.tasks,m=>workouts.some(w=>mayOverlap(w,m))));
  const args={date:d.date,workouts,...(q.extra?{occurrence:crypto.randomUUID()}:{})};
  return {tool:'log_day',args,preview:{workouts,extra:Boolean(q.extra)}};
}

// Not attempting the last set is different from failing an attempt. A
// pending set needs no write. Only a uniquely identified actual can change.
function missedLastSet(d,q){
  require(exact(q,['action','date','version','name','taskId','movementNumber']));
  if(q.taskId!==undefined)require(id(q.taskId));
  if(q.movementNumber!==undefined)require(q.taskId&&integer(q.movementNumber,1,40));
  const name=q.name===undefined?null:exercise(q.name);
  const found=[];
  for(const t of d.tasks){
    if(t.status==='跳过'||t.type!=='训练'||q.taskId&&q.taskId!==t.id)continue;
    t.movements?.forEach((m,i)=>{
      if(name&&name!==canonicalName(m.name)||q.movementNumber&&q.movementNumber!==i+1)return;
      const key=t.id+'-'+(i+1)+'-'+m.sets;
      const row=d.workouts.find(w=>w.stepKey===key);
      found.push({m,row,task:t,number:i+1});
    });
  }
  if(!q.taskId)for(const w of d.workouts){
    if(!w.stepKey&&!w.priorStepKey&&(!name||canonicalName(w.name)===name))found.push({m:w,row:w});
  }
  require(found.length===1);
  const [{m,row,task,number}]=found;
  require(names.has(m.name)&&(!row||row.name===m.name&&!row.failed));
  const context={name:m.name,setNumber:m.sets,...(task?{taskId:task.id,movementNumber:number}:{})};
  if(!row||row.completedSets<row.sets){
    require(task?.status!=='完成');
    return {read:{...context,alreadyPending:true}};
  }
  require(exact(row,[...record,'exerciseId','stepKey','volumeKg','id']),'unsupported');
  const original={id:row.id,version:d.version};
  const op=prepareFix(d,row.sets===1?{...original,action:'remove'}:
    {...original,action:'correct',patch:{completedSets:row.completedSets-1}});
  op.preview={...op.preview,...context,remove:row.sets===1};
  return op;
}
function correctableDetails(w){
  const details=w.details;
  if(details===undefined)return true;
  if(!exact(details,['measure','targets','setRole','fatigue'])||details.measure!=='reps'||!w.reps||
    'setRole' in details&&!['top','backoff'].includes(details.setRole)||
    'fatigue' in details&&!integer(details.fatigue,1,10))return false;
  if(details.targets===undefined)return true;
  const ranges={weight:[0,1200],reps:[1,500],effort:[1,10],rest:[0,3600]};
  return exact(details.targets,Object.keys(ranges))&&Object.entries(details.targets).every(([k,v])=>
    Array.isArray(v)&&integer(v.length,k==='effort'?1:2,2)&&v.every(n=>within(n,...ranges[k])&&
      (!['reps','rest'].includes(k)||Number.isInteger(n)))&&v[0]<=v.at(-1));
}
function prepareFix(d,q){
  const {action,id:target}=q;
  require(id(target)&&integer(d.version,1,100000000)&&integer(q.version,1,100000000));
  const base={date:d.date,version:d.version,id:target};
  const fields=['action','date','version','id'];
  if(action==='correct'||action==='remove'){
    const old=d.workouts.find(w=>w.id===target);
    require(old&&exact(q,action==='remove'?fields:[...fields,'patch']));
    require(!old.priorStepKey,'unsupported');
    const task=old.stepKey?d.tasks.find(t=>t.movements&&ownerKey(old.stepKey)===t.id):null;
    if(old.stepKey)require(task&&task.status!=='跳过','unsupported');
    const original=pick(old,record);
    if(action==='remove')return {tool:'correct',args:{...base,action:'撤销'},task,old,
      preview:{original:{...original,name:names.has(old.name)?old.name:'自定义动作'}}};
    require(exact(q.patch,record)&&Object.keys(q.patch).length>0);
    // A full replacement must not lose private notes, video timing or imported ranges.
    require(names.has(old.name)&&exact(old,[...record,'exerciseId','stepKey','volumeKg','id','details','retryOf'])&&
      correctableDetails(old),'unsupported');
    const changed={...original,...q.patch};
    if(q.patch.failedReps===0&&original.failedReps)delete changed.failedReps;
    const workout=checkMove(changed);
    require(!old.stepKey||workout.sets===1&&sameExercise(old,workout));
    if(old.details)require(sameExercise(old,workout)&&samePhase(old,workout)&&
      ['side','perSide','sets','seconds','distanceM'].every(k=>old[k]===workout[k]),'unsupported');
    if(task&&workout.side!==old.side||old.retryOf&&!!workout.perSide!==!!old.perSide)require(false,'unsupported');
    if(task&&!sameExercise(old,task.movements[publicPosition(old).movementNumber-1]))
      require(workout.completedSets===1&&!workout.failed&&!!workout.perSide===!!old.perSide,'unsupported');
    if(equal(workout,original))return {same:target};
    return {tool:'correct',args:{...base,action:'替换',workout},task,old,preview:{original,workout}};
  }
  const task=d.tasks.find(t=>t.id===target);
  require(task?.status==='待办','conflict');
  if(action==='stop'){
    require(exact(q,[...fields,'stopAfter'])&&id(q.stopAfter)&&task.type==='训练'&&task.movements);
    const last=d.workouts.filter(w=>w.stepKey&&ownerKey(w.stepKey)===task.id).at(-1);
    require(last?.id===q.stopAfter&&last.failed,'conflict');
    const progress=taskProgress(task,d.workouts);
    return {tool:'correct',stopAction:'stop',task,args:{...base,action:'跳过',stopAfter:last.id},
      preview:{stopAfter:last.id,keepActuals:true,remaining:progress.reduce((count,p)=>count+p.sets-p.completed,0)}};
  }
  if(action==='reschedule'){
    require(exact(q,[...fields,'start','end'])&&clock(q.start));
    require(exact(task,['id','type','title','status','movements','start','end'])&&task.type==='训练'
      &&/^(?:训练|力量训练|全身训练|上肢训练|下肢训练|胸部训练|背部训练|腿部训练|肩部训练|核心训练)$/.test(task.title)
      &&!d.workouts.some(w=>ownerKey(w.stepKey)===task.id),'unsupported');
    const original=pick(task,['type','title','movements','start','end']);
    if(original.movements)original.movements=original.movements.map(m=>checkMove(m,true));
    const changed={...original,...timeFields(q)};
    if(original.end&&!q.end){
      const minutes=time=>Number(time.slice(0,2))*60+Number(time.slice(3));
      const end=minutes(q.start)+minutes(original.end)-minutes(original.start);
      require(end<1440);
      changed.end=[Math.floor(end/60),end%60].map(x=>String(x).padStart(2,'0')).join(':');
    }
    timeFields(changed);
    if(equal(changed,original))return {same:target};
    return {tool:'correct',task,args:{...base,action:'替换',task:changed},preview:{original,task:changed}};
  }
  require(action==='remaining'&&exact(q,[...fields,'movementNumber','patch'])&&task.type==='训练'
    &&integer(q.movementNumber,1,40)&&exact(q.patch,remaining)&&Object.keys(q.patch).length);
  const m=task.movements?.[q.movementNumber-1];
  require(m&&names.has(m.name)&&exact(m,[...remaining,'sets','phase'])&&!task.syncDetails,'unsupported');
  const done=taskProgress(task,d.workouts)[q.movementNumber-1].completed;
  const attempts=d.workouts.filter(w=>w.stepKey?.startsWith(task.id+'-'+q.movementNumber+'-')&&ownerKey(w.stepKey)===task.id);
  const failed=attempts.filter(w=>w.failed).length;
  require(m.sets>done+failed,'conflict');
  const change=checkMove({...m,...q.patch},true);
  require(change.name===m.name&&change.kg!==undefined,'unsupported');
  if(equal(change,m))return {same:target};
  const input={movementNumber:q.movementNumber,...pick(change,remaining)};
  return {tool:'correct',task,args:{...base,action:'调整余组',remaining:input},change,
    preview:{original:m,remaining:change,done,...exerciseBreakdown(m,attempts),
      ...(failed?{failed}:{}),setsLeft:m.sets-done-failed}};
}

function collision(d,task,skip){
  if(task.start===undefined)return false;
  return d.tasks.some(t=>t.id!==skip&&t.status==='待办'&&t.start&&
    !(t.start===task.start&&sameReminderClock(t,task))&&
    (t.start===task.start||(t.end??t.start)>task.start&&t.start<(task.end??task.start)));
}
function prepareAdoption(d,q,plan){
  require(exact(q,['action','plan','slot','start','end'])&&plan.tasks.length>0);
  const chosen=plan.tasks.filter(t=>t.type==='训练'?q.slot===undefined:t.meal.slot===q.slot);
  require(chosen.length===1);
  const task={...chosen[0],...timeFields(q)};
  if(task.type==='用餐'&&plan.info.budget){
    const snapshot=dayLedger(d),basis=plan.info.budget;
    const pending=basis.released?[...basis.plans,basis.released]:basis.plans;
    require(!d.nutrition?.completed&&d.meals.length===basis.mealCount&&
      (snapshot?.plans.length??0)===pending.length&&pending.every(p=>snapshot.plans.some(s=>equal(p,s))),'conflict');
    if(snapshot){
      const fields=['actual','completeByNutrient','estimated','status'];
      // Temporary targets and a profile estimate are not saved historical targets.
      if(!plan.args.targets&&basis.targetMode==='固定')fields.push('targets');
      require(equal(pick(snapshot,fields),pick(basis,fields)),'conflict');
    }
  }
  if(plan.replacement){
    require(!q.start&&!q.end&&task.type==='用餐'&&plan.info.budget.released.name===q.slot);
    const previous=d.tasks.find(t=>t.id===plan.replacement.id);
    const old=plan.replacement.items;
    const original={type:'用餐',title:menuTitle(q.slot,old),meal:{slot:q.slot,items:old},
      ...(previous?timeFields(previous):{})};
    const release=plan.info.budget.released;
    require(previous&&equal(previous,{...original,id:previous.id,status:'待办'})&&
      (previous.start??null)===release.start&&(previous.end??null)===release.end&&
      !hasPendingMeal(d.tasks.filter(t=>t!==previous),q.slot),'conflict');
    Object.assign(task,timeFields(previous));
    require(!equal(task,original),'clarify');
    return {tool:'correct',task:previous,args:{date:d.date,version:d.version,id:previous.id,action:'替换',task},
      preview:{original,task},plan};
  }
  require(!collision(d,task),'conflict');
  if(task.type==='训练'){
    require(!d.tasks.some(t=>t.status==='待办'&&['训练','休息'].includes(t.type)&&!sameReminderClock(t,task)),'conflict');
    if(task.start){
      require(plan.info.windows.some(window=>{
        const [a,b]=window.split('–');
        return clock(a)&&clock(b)&&task.start>=a&&task.start<b&&(!task.end||task.end<=b);
      }),'conflict');
    }
  }else{
    require(!hasPendingMeal(d.tasks,task.meal.slot),'conflict');
  }
  return {tool:'schedule',args:{date:d.date,version:d.version,tasks:[task]},preview:{task},plan};
}

// Reconcile the independent history projection with its meal rows before it can authorize a menu change.
export function dayLedger(d){
  const entries=d.tasks.filter(t=>t.status==='待办'&&t.meal);
  if(!d.nutrition){
    require(!entries.length&&!d.meals.length,'conflict');
    return null;
  }
  const b=mealLedger(d.nutrition.budget,d.date);
  require(b.mealCount===d.meals.length&&b.completed===d.nutrition.completed&&
    b.plans.length===entries.length&&b.plans.every(p=>{
      const t=entries.find(t=>t.meal.slot===p.name);
      return t&&(t.start??null)===p.start&&(t.end??null)===p.end&&
        (!validPortions(t.meal.items)||equal(p.totals,mealValues(t.meal.items)));
    }),'conflict');
  for(const key of macroKeys){
    const values=d.meals.map(m=>m.totals?.[key]??m.partialTotals?.[key]).filter(n=>n!=null);
    const known=values.length?rounded(values.reduce((n,v)=>n+v,0)):null;
    const full=d.meals.length>0&&d.meals.every(m=>m.totals?.[key]!=null);
    require(values.every(v=>within(v,0,10000000))&&known===b.actual[key]&&full===b.completeByNutrient[key],'conflict');
  }
  if(d.breakdown)require(equal(d.nutrition.budget,d.breakdown.budget),'conflict');
  return b;
}
// Updating a menu changes exactly one reservation, not the eaten meals or their nutritional totals.
// Old servers may omit budgets. A new server may omit nutrition on days with no meals or plans.
function verifyMealChange(before,after,op,slot){
  const previous=before.nutrition?.budget,next=after.nutrition?.budget;
  const usesBudget=previous||next||op.plan?.info.budget;
  if(!usesBudget){
    require(equal(before.nutrition,after.nutrition),'conflict');
    return null;
  }
  const was=dayLedger(before),now=dayLedger(after);
  if(was&&now){
    require(equal({...before.nutrition,budget:null},{...after.nutrition,budget:null})&&
      equal(pick(was,['targets','targetMode','actual','completeByNutrient','completed','estimated']),
      pick(now,['targets','targetMode','actual','completeByNutrient','completed','estimated'])),'conflict');
  }
  const other=b=>b?.plans.filter(p=>p.name!==slot)??[];
  require(equal(other(was),other(now)),'conflict');
  if(op.plan?.info.budget){
    const expected=op.plan.info.budget,newMeal=op.plan.info.plans.find(p=>p.slot===slot);
    const updated=now?.plans.find(p=>p.name===slot);
    require(updated&&newMeal&&equal(updated.totals,newMeal.nutrients)&&equal(other(was),expected.plans)&&
      equal(was?.plans.find(p=>p.name===slot)??null,expected.released),'conflict');
  }
  return now;
}
const unchanged=(before,after,exclude)=>equal(before.filter(x=>x.id!==exclude),after.filter(x=>x.id!==exclude));
async function checkSyncIds(op,nextTask,ids,progress,workouts){
  const {task,args}=op;
  const old=task.syncIds,updated=nextTask.syncIds;
  if(equal(old,updated))return;
  // A scheduled set may consume its plan ID early, but only with the
  // deterministic follow-up ID. This is an identity check, not authority.
  require(op.tool==='step'&&args.actual.completedSets===1&&Array.isArray(updated)&&
    updated.length===task.movements.length&&new Set(updated).size===updated.length&&updated.every(id),'conflict');
  const index=args.movementNumber-1;
  const baseline=old??task.movements.map((_,i)=>task.id+'_'+(i+1));
  require(ids[0]===baseline[index]&&updated.every((key,i)=>i===index?
    key!==baseline[i]:key===baseline[i]),'conflict');
  if(progress[index].completed!==progress[index].sets){
    const prefix=task.id+'-'+args.movementNumber+'-';
    const ordered=workouts.filter(w=>w.stepKey?.startsWith(prefix));
    // The consecutive identity belongs to this exact task and movement.
    // A wall-clock time alone proves neither set order nor completion.
    require(args.setNumber===progress[index].completed&&ordered.length===args.setNumber&&
      ordered.every((w,i)=>w.stepKey===prefix+(i+1)&&!w.failed&&w.sets===1&&w.completedSets===1),'conflict');
    const data=new TextEncoder().encode(JSON.stringify(['remaining/1',args.date,baseline[index]]));
    const hash=new Uint8Array(await crypto.subtle.digest('SHA-256',data));
    const next=Array.from(hash.slice(0,16),byte=>byte.toString(16).padStart(2,'0')).join('');
    require(updated[index]===next,'conflict');
  }
}
async function checkReceipt(before,after,op,ack){
  const {tool,args}=op;
  const {date,version}=after;
  require(date===before.date&&version===before.version+1,'conflict');
  if(ack)require(ack.date===date&&ack.version===version&&Array.isArray(ack.ids)&&ack.ids.every(id)&&
    typeof ack.duplicate==='boolean'&&(ack.currentVersion===undefined||ack.currentVersion===version),'conflict');
  for(const k of ['meals','benchmarks','recovery','targets','reportedSessions'])
    require(equal(before[k],after[k]),'conflict');
  const mealSlot=args.tasks?.[0]?.meal?.slot??op.task?.meal?.slot;
  if(!mealSlot)require(equal(before.nutrition,after.nutrition),'conflict');
  const budget=mealSlot?verifyMealChange(before,after,op,mealSlot):null;
  let ids,progress;
  const taskId=op.task?.id;
  if(tool==='schedule'){
    const delta=after.tasks.filter(t=>!before.tasks.some(x=>x.id===t.id));
    require(delta.length===1&&equal(delta[0],{...args.tasks[0],status:'待办',id:delta[0].id})
      &&unchanged(before.tasks,after.tasks,delta[0].id)&&equal(before.workouts,after.workouts),'conflict');
    ids=[delta[0].id];
  }else if(tool==='log_day'||tool==='step'){
    const fresh=after.workouts.filter(w=>!before.workouts.some(x=>x.id===w.id));
    const expected=tool==='step'?[args.actual]:args.workouts;
    const previous=before.workouts.map(w=>{
      if(w.id!==args.retryOf)return w;
      const {stepKey,...rest}=w;
      return {...rest,priorStepKey:stepKey};
    });
    require(equal(fresh.map(w=>pick(w,record)),expected)&&fresh.every(w=>w.stepKey===op.stepKey&&
        w.retryOf===args.retryOf&&exact(w,[...record,'id','volumeKg','exerciseId','stepKey','retryOf',
          ...(op.task?.syncDetails?['details']:[])]))
      &&equal(after.workouts.filter(w=>!fresh.includes(w)),previous),'conflict');
    ids=fresh.map(w=>w.id);
    if(tool==='step'){
      ids.push(taskId);
      // The worker carries imported training ranges internally. Never copy
      // them to a write request or treat a dropped role as a verified set.
      const meta=op.task.syncDetails?.[args.movementNumber-1];
      if(meta){
        const expected={...meta,measure:args.actual.reps?'reps':args.actual.seconds?'seconds':'activity'};
        delete expected.timing;
        if(args.actual.seconds!==op.task.movements[args.movementNumber-1].seconds)delete expected.minutes;
        require(equal(fresh[0].details,expected),'conflict');
      }else require(fresh[0].details===undefined,'conflict');
    }
  }else{
    ids=[args.id];
    if(op.old){
      const w=after.workouts.find(w=>w.id===args.id);
      const previous=before.workouts.map(v=>{
        if(args.action!=='撤销'||v.id!==op.old.retryOf)return v;
        const {priorStepKey,...rest}=v;
        return {...rest,stepKey:priorStepKey};
      });
      require(unchanged(previous,after.workouts,args.id)&&
        (args.action==='撤销'?!w:w&&equal(pick(w,record),args.workout)&&w.stepKey===op.old.stepKey&&
          w.retryOf===op.old.retryOf&&equal(w.details,op.old.details)&&
          exact(w,[...record,'id','volumeKg','exerciseId','stepKey','details','retryOf'])),'conflict');
    }else require(equal(before.workouts,after.workouts),'conflict');
  }
  if(tool!=='schedule')require(unchanged(before.tasks,after.tasks,taskId),'conflict');
  if(taskId){
    const t=after.tasks.find(x=>x.id===taskId);
    if(op.action==='cancelPlan')require(!t,'conflict');
    else if(op.stopAction){
      const expected={...op.task};
      if(op.stopAction==='stop')Object.assign(expected,{status:'跳过',stoppedAfter:args.stopAfter});
      else {expected.status='待办';delete expected.stoppedAfter}
      require(equal(t,expected),'conflict');
      progress=taskProgress(t,after.workouts);
    }
    else if(args.task)require(equal(t,{...args.task,id:taskId,status:'待办'}),'conflict');
    else if(args.remaining){
      const expected=structuredClone(op.task);
      expected.movements[args.remaining.movementNumber-1]=op.change;
      const beforeOriginal=expected.originalMoves;
      delete expected.originalMoves;
      require(exact(t,[...Object.keys(expected),'originalMoves'])&&equal(pick(t,Object.keys(expected)),expected)&&
        Array.isArray(t.originalMoves)&&t.originalMoves.length===expected.movements.length&&
        t.originalMoves.every((m,i)=>equal(m,beforeOriginal?.[i]??(i===args.remaining.movementNumber-1?op.task.movements[i]:null))),'conflict');
    }else{
      progress=taskProgress(op.task,after.workouts);
      const expected=finished(progress)?'完成':'待办';
      const {syncIds:oldIds,...oldTask}=op.task;
      const {syncIds:newIds,...nextTask}=t??{};
      require(equal({...oldTask,status:expected},nextTask),'conflict');
      await checkSyncIds(op,t,ids,progress,after.workouts);
      if(ack&&tool==='step')require(ack.status===expected&&equal(ack.progress,progress),'conflict');
    }
  }
  require(!ack||equal(ack.ids,ids),'conflict');
  const unknownLoadSets=after.workouts.reduce((total,w)=>total+((!w.phase||w.phase==='正式')&&w.reps&&
    w.kg===undefined?w.completedSets:0),0);
  return {date,version,ids,...(budget?{budget}:{}),progress:progress?.map((m,i)=>({...m,
      name:names.has(canonicalName(m.name))?canonicalName(m.name):'自定义动作',
      ...exerciseBreakdown(op.task.movements[i],after.workouts.filter(w=>w.stepKey&&
        ownerKey(w.stepKey)===taskId&&publicPosition(w).movementNumber===i+1))})),
    completedSets:after.training?.completedSets??0,volumeKg:after.training?.volumeKg??0,
    ...volumeFields(after.training,unknownLoadSets),notification:'unverified',
    ...(op.stopAction?{stopped:op.stopAction==='stop'}:{}),...(args.retryOf?{retryOf:args.retryOf}:{})};
}

function inverse(op,after,info){
  const base={date:after.date,version:after.version,id:info.ids[0]};
  const task=after.tasks.find(t=>t.id===base.id);
  if(op.tool==='schedule')return {tool:'correct',action:'cancelPlan',task,args:{...base,action:'撤销'}};
  if(op.stopAction==='stop')return {tool:'correct',stopAction:'restore',task,args:{...base,action:'恢复'}};
  if(op.tool==='step'||op.tool==='log_day'&&info.ids.length===1){
    const old=after.workouts.find(w=>w.id===base.id);
    return {tool:'correct',old,task:after.tasks.find(t=>t.id===op.task?.id),args:{...base,action:'撤销'}};
  }
  if(op.args.workout){
    const old=after.workouts.find(w=>w.id===base.id);
    return {tool:'correct',old,task:after.tasks.find(t=>t.id===op.task?.id),
      args:{...base,action:'替换',workout:pick(op.old,record)}};
  }
  if(op.args.task)return {tool:'correct',task,args:{...base,action:'替换',task:op.preview.original}};
  // An omitted rest duration means "keep current", so a newly introduced
  // duration cannot be cleared via the remaining-sets tool.
  if(op.args.remaining&&op.preview.original.kg!==undefined&&
    (op.args.remaining.restSeconds===undefined||op.preview.original.restSeconds!==undefined)){
    return {tool:'correct',task,change:op.preview.original,args:{...base,action:'调整余组',
      remaining:{movementNumber:op.args.remaining.movementNumber,...pick(op.preview.original,remaining)}}};
  }
}

export function createTraining(host){
  const plans=new WeakMap(),staged=new WeakMap(),receipts=new WeakMap();
  function remember(map,reply,s,data){
    freeze(reply);
    map.set(reply,{access:s.access,generation:s.generation,...data});
    return reply;
  }
  function verify(s,state){
    require(state&&s.access===state.access&&s.generation===state.generation,'authorization');
  }
  function canWrite(s,tool){
    try{s.allow(tool,true);return true}
    catch(error){s.assertScope();return false}
  }
  const profile=(q={})=>safe(async()=>{
    q=input(q);
    require(exact(q,['date'])&&(!('date' in q)||dateOK(q.date)));
    const s=diarySession(host),today=await s.connect(),date=q.date??today;
    require(dateOK(date)&&date<=today);
    return freeze(result('read',profileView(await s.call('profile',{date}),date)));
  });
  const history=(q={})=>safe(async()=>{
    q=input(q);
    require(object(q));
    const s=diarySession(host),today=await s.connect();
    return trainingHistory(s,q,today);
  });
  const schedule=(q={})=>safe(async()=>{
    q=input(q);
    require(exact(q,['date'])&&(!('date' in q)||dateOK(q.date)));
    const day=q.date,s=diarySession(host),today=await s.connect(),date=day??today;
    require(dateOK(date)&&date<=shift(today,28));
    return scheduleView(s,date);
  });
  const resume=(q={})=>safe(async()=>{
    q=input(q);
    const s=diarySession(host);
    return resumeTraining(s,q,await s.connect());
  });
  const preview=(kind,q)=>safe(async()=>{
    q=input(q);
    require(object(q)&&(!('date' in q)||dateOK(q.date)));
    const s=diarySession(host),today=await s.connect(),date=q.date??today;
    require(dateOK(date)&&date>=today&&date<=shift(today,28));
    let args=planQuery(kind,q,date),raw=await s.call(kind,args),original;
    const shape=kind==='next_plan'?trainingPlan:mealPlan;
    // The planner can assign a later day while returning today's version.
    // Never bind today's version or today's availability to another day.
    if(kind==='next_plan'&&trainingDate(raw,date)!==date){
      const suggestedDate=raw.training.date;
      require(suggestedDate>date&&suggestedDate<=shift(today,28),'conflict');
      if(q.date||q.availableFrom||q.fatigue||raw.readiness.pain)
        return result('handoff',{date,suggestedDate,canAdopt:false});
      original={args,version:raw.profile.version};
      args={...args,date:suggestedDate};
      raw=await s.call(kind,args);
    }
    const p=shape(raw,args.date,args);
    const writable=canWrite(s,p.replacement?'correct':'schedule');
    return remember(plans,result('preview',{...p.info,canAdopt:writable&&p.info.canAdopt}),s,
      {...p,kind,args,today,shape,original,writable});
  });
  const prepare=q=>safe(async()=>{
    q=input(q,plans);
    require(object(q)&&['step','log','missed','correct','remove','reschedule','remaining','adopt','stop'].includes(q.action));
    require(!('date' in q)||dateOK(q.date));
    const s=diarySession(host);
    const plan=q.action==='adopt'?plans.get(q.plan):undefined;
    if(q.action==='adopt'){
      require(plan);
      verify(s,plan);
      require(!plan.expired,'conflict');
      require(plan.writable,'authorization');
      if(!canWrite(s,plan.replacement?'correct':'schedule')){
        plan.expired=true;
        require(false,'authorization');
      }
    }
    const data=q,today=await s.connect();
    const date=plan?.info.date??data.date??today;
    require(dateOK(date)&&date<=shift(today,28));
    if(['log','step','missed','correct','remove','stop'].includes(data.action))require(date<=today);
    if(['reschedule','remaining'].includes(data.action))require(date>=today);
    if(plan)require(plan.today===today,'conflict');
    const d=await readDay(s,date);
    const v=plan?.info.version??data.version;
    if(v!==undefined)require(version(v)&&d.version===v,'conflict');
    const op=plan?prepareAdoption(d,data,plan):data.action==='step'?prepareStep(d,data):
      data.action==='log'?prepareLog(d,data):data.action==='missed'?missedLastSet(d,data):prepareFix(d,data);
    if(op.tool==='log_day'&&s.hasLogVersion())op.args.version=d.version;
    if(op.read)return result('read',{date,version:d.version,...op.read});
    if(op.same)return result('same',{date,version:d.version,id:op.same});
    verifyAttemptFields(s,op);
    if(op.args.task)require(!collision(d,op.args.task,op.task.id),'conflict');
    const writable=canWrite(s,op.tool);
    const reply=result('preview',{date,version:d.version,action:data.action,...op.preview,writable});
    return remember(staged,reply,s,{before:d,op,today});
  });
  async function finish(s,state,ack,uncertain){
    const {before,op}=state;
    const pending=()=>remember(receipts,result('pending',{date:before.date}),s,{...state,ack,busy:false});
    let after;
    try{after=await readDay(s,before.date)}
    catch(e){
      const status=problem(e);
      if(['conflict','authorization','unsupported','rejected'].includes(status))return result(status);
      return pending();
    }
    if(after.version===before.version){
      require(!ack?.duplicate&&equal(before,after),'conflict');
      return pending();
    }
    const info=await checkReceipt(before,after,op,ack);
    const status=uncertain||ack?.duplicate?'recovered':'saved';
    const reversal=ack&&!ack.duplicate&&!state.undo?inverse(op,after,info):null;
    const reply=result(status,{...info,undoable:Boolean(reversal)});
    if(!reversal)return freeze(reply);
    return remember(receipts,reply,s,{before:after,op:reversal,today:state.today,undo:true});
  }
  async function commit(s,state,confirmed){
    const {op}=state;
    verifyAttemptFields(s,op);
    s.allow(op.tool,true);
    let ack;
    try{ack=await s.call(op.tool,op.args,true,confirmed)}
    catch(error){
      const status=problem(error);
      if(['rejected','authorization','unsupported','conflict'].includes(status))return result(status);
      return finish(s,state,null,true);
    }
    return finish(s,state,ack,false);
  }
  async function run(map,reply,approval,retry=false){
    const options=input(approval);
    require(exact(options,['confirm'])&&options.confirm===true);
    // A direct caller can withdraw this approval while history or the final
    // connection check is in flight. Never retain it on a retry receipt.
    const confirmed=()=>{
      try{return equal(input(approval),options)}catch{return false}
    };
    const state=map.get(reply);
    require(state&&!state.busy&&(map===staged||(retry?reply.status==='pending':reply.status==='saved'&&state.undo)));
    const invalidate=()=>{
      map.delete(reply);
      if(state.op.plan)state.op.plan.expired=true;
    };
    let s;
    try{
      s=diarySession(host);
      verify(s,state);
      s.allow(state.op.tool,true);
      // Once submitted, only the bound receipt may recover this adoption.
      // A second preview of the same plan cannot create another schedule.
      if(state.op.plan&&!retry)require(!state.op.plan.expired,'conflict');
      if(map===staged)require(reply.writable,'authorization');
    }catch(e){invalidate();throw e}
    require(!writing.has(s.access),'conflict');
    state.busy=true;
    writing.add(s.access);
    try{
      require(await s.connect()===state.today,'conflict');
      const {before,op}=state;
      let current;
      if(retry){
        current=await readDay(s,before.date);
        if(current.version!==before.version||state.ack){
          map.delete(reply);
          return await finish(s,state,state.ack,true);
        }
      }
      if(op.plan){
        const {kind,shape,args,info,tasks,original,replacement}=op.plan;
        if(original){
          const basis=await s.call(kind,original.args);
          require(trainingDate(basis,original.args.date)===before.date&&!basis.readiness.pain&&
            basis.profile.version===original.version,'conflict');
        }
        const fresh=shape(await s.call(kind,args),before.date,args);
        require(equal(fresh,{info,tasks,...(replacement?{replacement}:{})}),'conflict');
        current=null;
      }
      current??=await readDay(s,before.date);
      require(equal(before,current),'conflict');
      invalidate();
      return await commit(s,state,confirmed);
    }catch(e){
      if(['conflict','authorization','unsupported','rejected'].includes(problem(e)))invalidate();
      throw e;
    }finally{
      state.busy=false;
      writing.delete(s.access);
    }
  }
  return Object.freeze({profile,history,schedule,resume,nextPlan:(q={})=>preview('next_plan',q),dietPlan:(q={})=>preview('diet_plan',q),
    prepare,confirm:(draft,options)=>safe(()=>run(staged,draft,options)),
    retry:(receipt,options)=>safe(()=>run(receipts,receipt,options,true)),
    undo:(receipt,options)=>safe(()=>run(receipts,receipt,options))});
}
