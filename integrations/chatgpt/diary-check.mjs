// Read-only contract. No scheduler, transport, notification or delivery receipt.
// getWatermark and getTaskEvidence are synchronous, offline-only test seams.
import {diarySession, issueCode, writing} from './diary-client.mjs';
import {checkMove, trainingIssue, verifyTotals} from './diary-training.mjs';

const messages = {
  disabled:'只读核对已关闭。', enabled:'已允许本次会话只读核对，未创建定时任务。',
  authorization:'请先核对只读授权。', unsupported:'当前连接缺少所需的只读工具。',
  invalid:'请明确核对时段和免打扰时段。', outside:'不在核对时段内。', muted:'当前免打扰。',
  desktop:'由桌面端负责提醒。', unknown:'无法确认跨端进度，可手动查看日记。',
  stale:'数据可能已过期，请重新核对。', conflict:'记录有变化，请重新核对。',
  settled:'当前没有需要核对的安排。', progress:'已有相关记录，暂不提示。',
  read:'已读取当日日程统计，跨端同步状态仍待确认。', candidate:'仅供核对，未发送通知。',
  available:'可使用日程只读工具，尚未读取。', checked:'当日日程与近期核对版本一致，未发送通知。',
  duplicate:'同一时段已核对。', busy:'正在核对或更新，请稍后重查。',
  timeout:'本次读取超时。', failed:'未能读到可靠的日记数据。'
};
const answer=(status,info={})=>Object.freeze({...info,status,message:messages[status],
  dot:'unverified',delivery:'unverified'});
const evidence=read=>Object.freeze({read,schedule:'unverified',send:'unverified',delivery:'unverified'});
const stopped=new WeakMap();
class Stop { constructor(status){stopped.set(this,status)} }
function require(value,status='conflict'){if(!value)throw new Stop(status)}
function failure(error){
  if(stopped.has(error))return answer(stopped.get(error));
  const code=trainingIssue(error)??issueCode(error);
  if(code==='authorization'||code==='unsupported'||code==='conflict')return answer(code);
  if(code==='rejected')return answer('authorization');
  return answer('failed');
}
const object=v=>v!==null&&typeof v==='object'&&!Array.isArray(v);
const consent=v=>object(v)&&Object.getOwnPropertyDescriptor(v,'confirm')?.value===true;
const clock=v=>typeof v==='string'&&/^(?:[01]\d|2[0-3]):[0-5]\d$/.test(v);
const version=v=>Number.isSafeInteger(v)&&v>=0;
const id=v=>typeof v==='string'&&/^[A-Za-z0-9_-]{1,64}$/.test(v);
const format=new Intl.DateTimeFormat('en-CA',{timeZone:'Asia/Shanghai',hourCycle:'h23',
  year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit'});
function shanghai(ms){
  require(Number.isSafeInteger(ms),'stale');
  const p=Object.fromEntries(format.formatToParts(ms).map(({type,value})=>[type,value]));
  return {ms,date:`${p.year}-${p.month}-${p.day}`,time:`${p.hour}:${p.minute}`};
}
function period(p){
  require(object(p)&&clock(p.start)&&clock(p.end)&&p.start!==p.end,'invalid');
  return {start:p.start,end:p.end};
}
const within=(time,{start,end})=>start<end?start<=time&&time<end:start<=time||time<end;
const actions=new Map([['训练','查看训练安排'],['用餐','核对本餐记录'],['就寝','查看就寝安排'],['恢复','查看恢复记录']]);
const inactive=new Set(['跳过','取消','已跳过','已取消','已删除','完成','已完成','进行中']);
const slots=new Set(['早餐','午餐','晚餐','加餐','其他']);
const sojourn=new Set(['忙碌','休息']);
const mealSlots=new Map([['breakfast','早餐'],['lunch','午餐'],['dinner','晚餐']]);
const mealSlot=t=>t.meal?.slot??mealSlots.get(t.slotKey);
const kind=t=>actions.has(t.type)||sojourn.has(t.type)?t.type:t.type==='其他'&&t.slotKey==='recovery'?'恢复':null;
function sameDay(value,date){
  require(object(value)&&(!Object.hasOwn(value,'date')||value.date===date));
}
function checkTask(session,t,date){
  sameDay(t,date);
  for(const key of ['taskRevision','revision'])if(t[key]!==undefined)
    require(id(t[key])||version(t[key])&&t[key]>0);
  if(t.taskRevision!==undefined&&t.revision!==undefined)require(t.revision===t.taskRevision);
  for(const k of ['deleted','cancelled','muted','skipped','snoozed','completed','inProgress'])
    require(!Object.hasOwn(t,k)||typeof t[k]==='boolean');
  require(typeof t.type==='string'&&(t.status==='待办'||inactive.has(t.status)));
  if(t.completed!==undefined)require(t.completed===(t.status==='完成'||t.status==='已完成'));
  require((t.start===undefined||clock(t.start))&&(t.end===undefined||clock(t.end)&&t.start<t.end));
  if(t.slotStatus!==undefined)require(['done','skipped','active','planned'].includes(t.slotStatus));
  if(t.meal!==undefined){
    require(t.type==='用餐'&&slots.has(t.meal?.slot));
    session.assertScope(t.meal);
    require(!mealSlots.has(t.slotKey)||mealSlots.get(t.slotKey)===t.meal.slot);
  }
  if(t.movements!==undefined){
    require(t.type==='训练'&&Array.isArray(t.movements)&&t.movements.length>=1&&t.movements.length<=40);
    for(const move of t.movements){
      session.assertScope(move);
      require(typeof move.name==='string'&&move.name.length>0&&version(move.sets)&&move.sets>=1&&move.sets<=100);
    }
  }
}

// Restrict the one-time probe to the schedule. A missing day has no version:
// never invent one by asking for unrelated nutrition or profile data.
async function history(session,date,probe){
  const r=await session.call('history',{end:date,days:1,details:true,...(probe?{category:'日程'}:{})});
  require(r.from===date&&r.to===date&&r.truncated===false&&Array.isArray(r.daily)&&
    r.daily.length<=1&&(!Object.hasOwn(r,'daysWithRecords')||r.daysWithRecords===r.daily.length));
  if(r.stats!==undefined)session.assertScope(r.stats);
  if(!r.daily.length)return {tasks:[],version:null};
  const day=r.daily[0];
  require(day?.date===date&&version(day.version)&&day.version>0);
  if(!Object.hasOwn(day,'tasks')){
    require(!probe&&['workouts','meals','training','nutrition','recovery','reportedSessions','benchmarks','targets']
      .some(k=>day[k]!=null));
    day.tasks=[];
  }
  require(Array.isArray(day.tasks));
  const ids=new Set();
  for(const t of day.tasks){
    require(id(t?.id)&&!ids.has(t.id));
    ids.add(t.id);
    checkTask(session,t,date);
  }
  day.tasks=day.tasks.filter(t=>t.status!=='已删除'&&t.deleted!==true);
  if(!probe)checkFacts(session,day,r.stats);
  return day;
}

function exercise(name){
  try{return checkMove({name,sets:1,reps:1}).name}catch{return name}
}
function checkFacts(session,day,stats={}){
  for(const k of ['workouts','meals'])require(!Object.hasOwn(day,k)||Array.isArray(day[k]));
  for(const k of ['training','nutrition','recovery','breakdown'])if(Object.hasOwn(day,k))sameDay(day[k],day.date);
  const {tasks,workouts=[],meals=[],recovery={},training,nutrition,breakdown}=day;
  const ids=new Set(tasks.map(t=>t.id));
  for(const row of [...workouts,...meals]){
    sameDay(row,day.date);
    require(id(row?.id)&&!ids.has(row.id));
    ids.add(row.id);
  }
  require(day.reportedSessions===undefined||version(day.reportedSessions)&&day.reportedSessions<=100);
  if(recovery.completedWorkouts!==undefined)require(version(recovery.completedWorkouts)&&
    (day.reportedSessions??0)===recovery.completedWorkouts);
  if(recovery.sleepHours!==undefined)require(Number.isFinite(recovery.sleepHours)&&recovery.sleepHours>=0&&
    recovery.sleepHours<=24);
  for(const k of ['bedtime','wakeTime'])if(k in recovery)require(clock(recovery[k]));
  for(const k of ['fatigue','motivation','soreness','sleepQuality'])
    if(k in recovery)require(version(recovery[k])&&recovery[k]>=1&&recovery[k]<=10);
  verifyTotals(day);
  const planned=new Map(tasks.filter(t=>t.type==='训练').map(t=>[t.id,t]));
  for(const w of workouts){
    if(w.stepKey===undefined)continue;
    const parts=w.stepKey.match(/^([A-Za-z0-9_-]+)-([1-9]\d?)-([1-9]\d{0,2})$/);
    const m=parts&&planned.get(parts[1])?.movements?.[Number(parts[2])-1];
    require(m&&Number(parts[3])<=m.sets&&exercise(m.name)===exercise(w.name)&&
      (w.phase??'正式')===(m.phase??'正式'));
  }
  if(nutrition||meals.length){
    require(nutrition?.meals===meals.length&&typeof nutrition.completed==='boolean'&&object(nutrition.totals));
    session.assertScope(nutrition.totals);
    for(const m of meals){
      require(slots.has(m.slot));
      if(m.totals!==undefined)session.assertScope(m.totals);
    }
    const nutrient=v=>Number.isFinite(v)&&v>=0;
    for(const key of ['kcal','protein','carbs','fat','fiber']){
      const values=meals.map(m=>m.totals?.[key]),total=nutrition.totals[key];
      require(values.every(x=>x==null||nutrient(x)));
      if(values.length&&values.every(nutrient))
        require(nutrient(total)&&Math.abs(total-values.reduce((sum,n)=>sum+n,0))<.011);
      else require(total==null||!values.length&&total===0);
    }
  }
  if(breakdown)require(nutrition&&breakdown.version===day.version&&breakdown.completed===nutrition.completed&&
    Array.isArray(breakdown.dayNutrients)&&breakdown.dayNutrients.every(n=>!Object.hasOwn(nutrition.totals,n.key)
      ||nutrition.totals[n.key]===n.total));
  const complete=nutrition?.completed&&nutrition.totals.kcal!=null&&meals.length;
  const totals={
    sets:training?.completedSets??0,volumeKg:training?.volumeKg??0,sessions:training?.completedSets?1:0,
    activityDays:training?.workSets||day.reportedSessions?1:0,completeMealDays:complete?1:0,
    meanKcal:complete?nutrition.totals.kcal:null,nights:recovery.sleepHours===undefined?0:1,
    meanSleepHours:recovery.sleepHours===undefined?null:Math.round(recovery.sleepHours*100)/100,weightChangeKg:null
  };
  for(const k of ['protein','carbs','fat','fiber'])
    totals['mean'+k[0].toUpperCase()+k.slice(1)+'G']=complete?nutrition.totals[k]??null:null;
  for(const [k,v] of Object.entries(totals))if(Object.hasOwn(stats,k))require(stats[k]===v);
}
function view(day){
  const {tasks,workouts=[],meals=[],recovery={}}=day;
  const hasSleep=['bedtime','sleepHours','wakeTime','sleepQuality'].some(k=>recovery[k]!=null);
  const hasRecovery=hasSleep||['fatigue','soreness','motivation','pulse','hrvMs','pain','respiratoryRate']
    .some(k=>recovery[k]!=null);
  const owner=w=>w.stepKey?.replace(/-[1-9]\d*-[1-9]\d*$/,'');
  function progress(t){
    if(t.muted||t.cancelled||t.skipped||t.snoozed||t.snoozedUntil||t.completed||t.inProgress)return true;
    if(['skipped','done','active'].includes(t.slotStatus))return true;
    if(t.progress!==undefined&&(!Array.isArray(t.progress)||t.progress.some(m=>m?.completed!==0)))return true;
    if(t.type==='训练'){
      // Untied sets, attempts and self-reported sessions cannot safely be
      // attributed to another session. Do not prompt for that training.
      return !!day.reportedSessions||workouts.some(w=>!w.stepKey||owner(w)===t.id);
    }
    if(t.type==='用餐')return !!day.nutrition?.completed||meals.some(m=>m.taskId===t.id||
      !slots.has(mealSlot(t))||m.slot===mealSlot(t));
    return t.type==='就寝'?hasSleep:hasRecovery;
  }
  // No raw title, movement, ingredient or note enters a decision or a result.
  return tasks.map(t=>({id:t.id,revision:t.taskRevision??t.revision,status:t.status,kind:kind(t),
    slot:mealSlot(t)??null,start:t.start,end:t.end,progress:progress(t),
    active:t.status==='进行中'||t.slotStatus==='active'||t.inProgress===true}));
}

// Shared only by instances using the same in-memory capability. Store at most
// one service day of coarse slot keys. This is NOT a cross-device claim lock.
const states=new WeakMap(), running=new WeakSet();
function dayState(s,date){
  let state=states.get(s.access);
  if(state&&state.generation===s.generation)require(date>=state.date,'stale');
  if(!state||state.generation!==s.generation||date!==state.date){
    state={date,generation:s.generation,checkedAt:0,version:0,seen:new Set()};
    states.set(s.access,state);
  }
  return state;
}
// Detect a rollback that reuses a version even when two consecutive service
// reads both reproduce it. The probe sees schedule fields only. Never retain
// task identifiers, notes or raw movements across reads.
function observe(state,day,detail){
  if(day.version===null){
    if(state.observed)state.observed.blocked=true;
    return;
  }
  require(day.version>=state.version,'stale');
  state.version=day.version;
  if(state.observed?.version!==day.version)state.observed={version:day.version};
  const old=state.observed;
  const summarize=(tasks,extra)=>JSON.stringify(tasks.map(t=>[
    t.status,t.start,t.end,...extra(t)
  ]).sort());
  const counts=summarize(day.tasks,t=>[kind(t)]);
  const progress=detail&&summarize(detail,t=>[t.kind,t.slot,t.progress,t.active]);
  if(old.counts!==undefined&&old.counts!==counts||progress&&old.progress!==undefined&&old.progress!==progress)
    old.blocked=true;
  require(!old.blocked);
  old.counts=counts;
  if(progress)old.progress=progress;
}
function mark(host,s,point,state){
  require(typeof host.getWatermark==='function','unknown');
  const m=structuredClone(host.getWatermark(s.access,point.date));
  require(object(m),'unknown');
  s.assertScope(m);
  require(m.date===point.date&&version(m.checkedAt),'unknown');
  require(m.checkedAt<=point.ms&&point.ms-m.checkedAt<=120000&&m.checkedAt>=state.checkedAt&&
    shanghai(m.checkedAt).date===point.date,'stale');
  // Channel changes can arrive before the accompanying diary replica catches
  // up. Preserve a trusted stop without ever lowering the diary version.
  const paused=m.primary!=='dot'||m.muted!==false||m.pending!==false||m.notified!==false;
  state.checkedAt=m.checkedAt;
  if(paused)state.suspendedAt=m.checkedAt;
  require(version(m.version),'unknown');
  require(m.version>=state.version,'stale');
  state.version=m.version;
  return m;
}
function channel(m,state){
  require(m.primary!=='desktop','desktop');
  require(m.muted!==true,'muted');
  require(m.notified!==true,'duplicate');
  require(m.primary==='dot'&&m.muted===false&&m.pending===false&&m.notified===false,'unknown');
  require(state.suspendedAt===undefined||m.checkedAt>state.suspendedAt,'stale');
}
function watermark(host,s,point,state,previous){
  const m=mark(host,s,point,state);
  channel(m,state);
  require(previous===undefined||previous===m.version);
  return m.version;
}
// Never infer a task-level grant from its title, start time or day version.
// Older test hosts without any task revisions can still run the original
// read-only candidate simulation. A revision requires an exact match.
function taskChannel(host,s,point,state,task,version){
  if(task.revision===undefined&&host.getTaskEvidence===undefined)return false;
  require(task.revision!==undefined&&typeof host.getTaskEvidence==='function','unknown');
  const key=Object.freeze({date:point.date,version,taskId:task.id,revision:task.revision});
  const m=structuredClone(host.getTaskEvidence(s.access,key));
  require(object(m),'unknown');
  s.assertScope(m);
  require(Object.keys(key).every(k=>m[k]===key[k]));
  require(Number.isSafeInteger(m.checkedAt)&&m.checkedAt===state.checkedAt,'stale');
  if(m.primary!=='dot'||m.muted!==false||m.pending!==false||m.notified!==false)
    state.suspendedAt=m.checkedAt;
  channel(m,state);
  return true;
}
function scheduleSnapshot(day){
  return JSON.stringify(day.tasks.map(t=>[
    t.id,t.taskRevision??t.revision,t.status,kind(t),t.start,t.end,t.slotStatus
  ]));
}
function counts(day,date,time){
  return {source:'步时私有日记',date,time,scheduled:day.tasks.length,
    completed:day.tasks.filter(t=>t.status==='完成'||t.status==='已完成').length};
}

export function createDiaryCheck(host,{now=Date.now,timeoutMs=5000}={}){
  let grant=null,active=null;
  function session(alive=()=>true){
    // Reject late returns before diarySession can accept any subject binding.
    const s=diarySession({getAccess:()=>{require(alive(),'disabled');return host.getAccess()},invoke:(...args)=>host.invoke(...args)});
    s.allow('connect');
    s.allow('history');
    return s;
  }
  function disable(){
    grant=null;
    active?.stop('disabled');
    return answer('disabled');
  }
  function capabilities(){
    try{
      session();
      require(typeof host.invoke==='function','unsupported');
      return answer('available',{evidence:evidence('available')});
    }catch(error){return failure(error)}
  }
  function enable(options){
    disable();
    try {
      require(consent(options),'authorization');
      const window=period(options.window),quiet=options.quiet===null?null:period(options.quiet);
      const {access,generation}=session();
      grant={binding:new WeakSet([access]),generation,window,quiet};
      return answer('enabled');
    }catch(error){return failure(error)}
  }

  async function run(probe,options){
    const policy=grant;
    let s,job,timer,permitted;
    try{
      permitted=probe?consent(options):policy;
      require(permitted,probe?'authorization':'disabled');
      require(Number.isSafeInteger(timeoutMs)&&timeoutMs>0&&timeoutMs<=60000,'invalid');
      s=session(()=>!job?.cancelled);
      require(probe||policy.binding.has(s.access)&&s.generation===policy.generation,'authorization');
      require(!active&&!running.has(s.access)&&!writing.has(s.access),'busy');
      const expiry=new Promise((_,reject)=>{
        job={stop:reason=>{job.cancelled=true;reject(new Stop(reason))}};
        timer=setTimeout(()=>job.stop('timeout'),timeoutMs);
      });
      active=job;
      running.add(s.access);
      const start=shanghai(now());
      const state=dayState(s,start.date);
      let latest=start.ms,expected;
      function authorized(){
        require(!job.cancelled&&active===job,'disabled');
        s.allow('connect');
        s.allow('history');
        // A one-off read is independent of the session-wide check grant.
        // Withdrawing just this prompt must also discard a late count.
        require(probe?consent(options):grant===policy,'disabled');
        require(!writing.has(s.access),'busy');
      }
      function guard(){
        authorized();
        const point=shanghai(now());
        require(point.date===start.date&&point.ms>=latest,'stale');
        require(point.ms-start.ms<timeoutMs,'timeout');
        latest=point.ms;
        if(!probe){
          require(within(point.time,policy.window),'outside');
          require(!policy.quiet||!within(point.time,policy.quiet),'muted');
          expected=watermark(host,s,point,state,expected);
          s.allow('connect');
          s.allow('history');
          require(!writing.has(s.access),'busy');
        }
        return point;
      }
      async function read(){
        guard();
        const date=await s.connect();
        guard();
        require(date===start.date,'stale');
        const before=await history(s,date,probe);
        const point=guard();
        const first=probe?null:view(before);
        observe(state,before,first);
        if(probe==='audit'){
          const snapshot=scheduleSnapshot(before);
          const after=await history(s,date,true);
          const checked=guard();
          observe(state,after,null);
          require(after.version===before.version&&scheduleSnapshot(after)===snapshot);
          const m=typeof host.getWatermark==='function'?mark(host,s,checked,state):null;
          const end=guard();
          // A new empty day has no version. A previously versioned day becoming
          // unversioned cannot prove that every task was intentionally removed.
          require(after.version!==null||state.version===0,'stale');
          const result={...counts(after,date,end.time),evidence:evidence('verified')};
          if(!m||after.version===null||m.pending!==false)return answer('read',{...result,freshness:'unknown'});
          require(m.version===after.version);
          const age=end.ms-m.checkedAt;
          require(age<=120000,'stale');
          return answer('checked',{...result,freshness:'checked',ageSeconds:Math.ceil(age/1000)});
        }
        if(probe)return answer('read',counts(before,date,point.time));
        require(before.version!==null,'unknown');
        require(before.version===expected);
        const after=await history(s,date,false);
        const final=guard();
        const last=view(after);
        observe(state,after,last);
        require(after.version===before.version);
        require(JSON.stringify(first)===JSON.stringify(last));
        const quiet=last.filter(t=>sojourn.has(t.kind)&&['待办','进行中'].includes(t.status));
        if(quiet.some(t=>!t.start||t.start<=final.time&&!t.end))return answer('unknown');
        if(quiet.some(t=>t.start<=final.time&&point.time<t.end))return answer('muted');
        const due=last.filter(t=>actions.has(t.kind)&&t.status==='待办'&&t.start&&t.end&&
          t.start<=point.time&&final.time<t.end).sort((a,b)=>a.end.localeCompare(b.end));
        const pending=due.filter(t=>!t.progress);
        if(!pending.length)return answer(due.length?'progress':'settled');
        // Do not interrupt a live training session to suggest another task.
        if(last.some(t=>t.kind==='训练'&&t.active&&(!t.start||t.start<=final.time)&&
          (!t.end||point.time<t.end)))return answer('muted');
        const next=pending.find(t=>!state.seen.has(t.kind+t.start));
        require(next,'duplicate');
        if(taskChannel(host,s,final,state,next,after.version)){
          const stamp=state.checkedAt;
          require(guard().time===final.time&&stamp===state.checkedAt,'stale');
        }
        state.seen.add(next.kind+next.start);
        return answer('candidate',{action:actions.get(next.kind)});
      }
      const result=await Promise.race([expiry,read()]);
      authorized();
      return result;
    }catch(error){
      const r=failure(error);
      if(probe&&policy&&grant===policy&&r.status==='disabled')
        return Object.freeze({...r,message:'本次读取已停止，会话核对设置未变。'});
      if(grant===policy&&permitted&&['authorization','unsupported'].includes(r.status))
        grant=null;
      return r;
    }
    finally{
      if(job){
        clearTimeout(timer);
        running.delete(s.access);
        if(active===job)active=null;
      }
    }
  }
  return Object.freeze({enable,disable,capabilities,probe:options=>run(true,options),
    audit:options=>run('audit',options),check:()=>run(false)});
}
