// Handles live only for the life of the authorized host. A preview and a
// receipt are separate capabilities; neither is a user approval.
import {diarySession,result,issueCode,writing,unresolvedMeals} from './diary-client.mjs';
import {readTrainingDay,dayLedger,structuredInput,trainingIssue,remainingState} from './diary-training.mjs';
import {trimInput,checkedTrim} from './diary-remaining.mjs';
import {check,equal,faults,integer,only,parseAdjust,verified,planned} from './diary-day-check.mjs';

const code=e=>faults.get(e)??trainingIssue(e)??issueCode(e);
const freeze=o=>{
  if(o&&typeof o==='object'){for(const field of Object.values(o))freeze(field);Object.freeze(o)}
  return o;
};
const reply=(status,data)=>freeze(result(status,{kind:'adjust',...data}));
const approved=(opts,mode)=>{
  const o=structuredInput(opts);
  const fields=mode==='apply'?['confirm','choice','recordSleep','lockDinner']:['confirm'];
  check(only(o,fields)&&o.confirm===true,'authorization');
  if(mode==='apply')check(['focus','balance'].includes(o.choice)&&['recordSleep','lockDinner']
    .every(k=>!(k in o)||typeof o[k]==='boolean'),'clarify');
  return o;
};
const basis=d=>({date:d.date,tasks:d.tasks,workouts:d.workouts,meals:d.meals,recovery:d.recovery,targets:d.targets,
  benchmarks:d.benchmarks,reportedSessions:d.reportedSessions,complete:d.nutrition?.completed});
function checkState(actual,expected,version){
  check(actual.version===version&&equal(basis(actual),basis(expected)));
  if(unresolvedMeals(actual)||unresolvedMeals(expected)){
    check(unresolvedMeals(actual)&&unresolvedMeals(expected));
    return;
  }
  const ledger=dayLedger(actual),old=expected.nutrition?.budget;
  if(old)check(ledger&&['actual','remaining','reserved','available'].every(k=>equal(old[k],ledger[k])));
}

export function createDayActions(host){
  const drafts=new WeakMap(),receipts=new WeakMap();
  let initial;
  try{initial=diarySession(host)}catch{/* require a new context after sign-in */}
  const scope=()=>{check(initial,'authorization');initial.assertScope()};
  async function session(on){
    scope();
    const s=diarySession(host),date=await s.connect();
    check(on===undefined||on===date);
    check(s.hasDayAdjustment(),'unsupported');
    scope();
    return {date,s};
  }
  async function prepare(q,rechecking=false){
    if(q.intent==='trim'){
      const c=trimInput(q);
      const {s,date}=await session(q.date);
      check(s.hasTrimRemaining(),'unsupported');
      const start=Date.now();
      const p=await s.call('next_plan',{date,trimRemaining:c});
      const d=await readTrainingDay(s,date);
      const state=await remainingState(s,d,c.taskId);
      check(await s.connect()===date&&s.hasTrimRemaining());
      scope();
      const data=checkedTrim(p,d,c,state);
      if(!data.counts)return reply(data.question?'clarify':'preview',data);
      let writable=q.mode==='preview';
      try{s.allow('schedule',true)}catch{scope();writable=false}
      const until=start+p.validSeconds*1000,now=Date.now();
      check(start<=now&&now<until);
      const view=reply('preview',{...data,writable,validSeconds:Math.ceil((until-now)/1000)});
      if(writable)drafts.set(view,{date,d,c,token:p.token,start,until});
      return view;
    }
    const c=parseAdjust(q);
    const {s,date}=await session(q.date);
    if(rechecking)s.allow('schedule',true);
    const start=Date.now();
    const p=await s.call('next_plan',{date,adjustDay:c});
    const d=await readTrainingDay(s,date);
    if(rechecking){
      check(await s.connect()===date);
      check(s.hasDayAdjustment(),'unsupported');
      s.allow('schedule',true);
    }
    scope();
    const data=verified(p,d,c);
    if(!data.options.length)return reply(data.question?'clarify':'preview',data);
    let writable=q.mode==='preview';
    try{s.allow('schedule',true)}catch{scope();writable=false}
    const until=start+p.validSeconds*1000,now=Date.now();
    check(start<=now&&now<until);
    const view=reply('preview',{...data,writable,validSeconds:Math.ceil((until-now)/1000)});
    if(writable)drafts.set(view,{date,d,c,token:p.token,start,until});
    return view;
  }

  const pending=op=>{
    const r=reply('pending',{date:op.date,version:op.before.version,action:op.action,
      ...(op.option.kind==='trim'?{kind:'trim'}:{})});
    receipts.set(r,{op});
    return r;
  };
  function validAck(ack,op,duplicateOnly){
    const version=op.before.version+1;
    check(typeof ack?.current==='boolean'&&ack.date===op.date&&equal(ack.ids,op.ids)&&
      typeof ack.duplicate==='boolean'&&(!duplicateOnly||ack.duplicate)&&integer(ack.undoSeconds,0,900));
    // A repeated, superseded request can carry the *latest* version.
    if(ack.current)check(ack.version===version);
    else check(ack.undoSeconds===0&&(ack.duplicate?integer(ack.version,version+1,Number.MAX_SAFE_INTEGER):
      ack.version===version));
  }
  const valid=({start,until},now=Date.now())=>start<=now&&now<until;
  const expired=op=>reply('conflict',{date:op.date,undoable:false,
    notice:'本次操作已超时，请核对当日记录后重新选择。'});
  const superseded=(op,d)=>reply('conflict',{date:op.date,version:d.version,accepted:true,undoable:false,
    notice:'原请求已受理，随后日记有变动。请按最新记录核对，勿重复提交。'});
  const uncertain=(op,d)=>reply('conflict',{date:op.date,version:d.version,undoable:false,
    notice:'未核对到原请求回执。请先查看当日记录，勿重复提交。'});
  async function refresh(op,notice){
    const data={date:op.date,...(notice?{notice}:{})};
    if(op.action==='trim')return reply('conflict',{...data,kind:'trim',taskId:op.option.taskId,
      notice:'余组或剩余时间已变化，请重新核对最新一组与可用分钟。'});
    if(op.action!=='apply')return reply('conflict',data);
    try{
      const replan=await prepare({intent:'adjust',mode:'preview',date:op.date,...op.args.adjustDay.constraints,
        ...(op.args.adjustDay.lockDinner?{lockDinner:true}:{})},true);
      return reply('conflict',{...data,replan});
    }catch(e){
      if(code(e)==='authorization')throw e;
      return reply('conflict',data);
    }
  }
  async function submit(op,retry){
    const {s,date}=await session(op.date);
    if(op.option.kind==='trim')check(s.hasTrimRemaining(),'unsupported');
    s.allow('schedule',true);
    const current=await readTrainingDay(s,date);
    const v=op.before.version;
    if(current.version===v){
      check(!op.ack);
      checkState(current,op.before,v);
    }else if(retry&&current.version===v+1){
      checkState(current,op.after,v+1);
    }else if(retry&&op.ack&&current.version>v+1&&current.version>=op.ack.version){
      return superseded(op,current);
    }else if(retry){
      return uncertain(op,current);
    }else return refresh(op);
    if(!op.ack){
      // Revalidate the signed-in day after a slow history read. A rollover
      // here must not be discovered only after the schedule has changed.
      check(await s.connect()===date);
      check(s.hasDayAdjustment(),'unsupported');
      if(op.option.kind==='trim')check(s.hasTrimRemaining(),'unsupported');
      check(op.approved(),'authorization');
      scope();
      const sent=Date.now();
      if(!valid(op,sent)){
        // Only an unsent first choice can be replanned safely. A retry may
        // already have been accepted, even when no receipt came back.
        if(!retry&&op.action!=='undo'&&sent>=op.until)
          return refresh(op,'预览已过期，原选择未提交。请核对最新安排后重新选择。');
        return retry?uncertain(op,current):expired(op);
      }
      try{
        const ack=await s.call('schedule',op.args,true);
        validAck(ack,op,current.version===v+1);
        op.ack=ack;
        // Slow readback must consume rather than extend the undo window.
        op.undo={start:sent,until:sent+ack.undoSeconds*1000};
      }catch(e){
        if(code(e)==='rejected')return retry?uncertain(op,current):refresh(op);
        // A malformed acknowledgment does not mean the write failed. Keep
        // the original request available rather than offer a second one.
        if(code(e)==='conflict'&&retry)return uncertain(op,current);
        if(['authorization','unsupported'].includes(code(e)))throw e;
        return pending(op);
      }
    }
    let after;
    try{
      after=await readTrainingDay(s,date);
      check(await s.connect()===date&&s.hasDayAdjustment());
      scope();
    }catch(e){
      if(code(e)==='failed')return pending(op);
      throw e;
    }
    if(after.version>v+1&&after.version>=op.ack.version)return superseded(op,after);
    check(op.ack.current);
    checkState(after,op.after,v+1);
    const undo=op.action==='undo';
    const item=op.option;
    const before=undo?item.after:item.before;
    const updated=!op.locked;
    const view={
      ...(item.kind==='trim'?{kind:'trim',done:item.done,notice:'已完成组、开练时段与晚餐不变。'}:{}),
      date,version:after.version,action:op.action,ids:op.ids,taskId:item.changed[0],
      before:updated?before:item.before,after:updated?(undo?item.before:item.after):item.before,
      trainingChanged:updated,sleepChanged:op.ids.includes('recovery'),sleepHours:after.recovery.sleepHours??null,
      keptSets:updated&&!undo?item.keptSets:item.keptSets+item.removedSets,
      removedSets:updated&&!undo?item.removedSets:0,
      reminders:updated?item.reminders.map(t=>undo?{taskId:t.taskId,from:t.to,to:t.from}:t):[],
      notificationScope:'日记已核对，未核实设备通知。'
    };
    if(op.locked&&!undo){
      view.next='已记睡眠，训练未改。晚餐时间已固定，请核对新的方案。';
      try{view.replan=await prepare({intent:'adjust',mode:'preview',date,...op.args.adjustDay.constraints,lockDinner:true},true)}
      catch(e){if(code(e)==='authorization')throw e;view.needsPreview=true}
    }
    scope();
    const undoable=!undo&&valid(op.undo);
    const r=reply(retry||op.ack.duplicate?'recovered':'saved',{...view,undoable});
    if(undoable)receipts.set(r,{op,after});
    return r;
  }
  async function locked(work){
    scope();
    const key=initial.access;
    check(!writing.has(key));
    writing.add(key);
    try{return await work()}finally{writing.delete(key)}
  }
  async function confirm(p,opts){
    const e=drafts.get(p);
    check(e,'clarify');
    if(p.kind==='trim'){
      const o=approved(opts,'trim');
      const {date,d,c,token,start,until}=e;
      const {next,ids}=planned(d,p,c,false,false);
      return locked(async()=>{
        check(drafts.get(p)===e,'clarify');
        drafts.delete(p);
        const adjustDay={action:'trim',trimRemaining:c,token,requestId:crypto.randomUUID(),confirm:true};
        return submit({action:'trim',args:{date,version:d.version,adjustDay},ids,date,before:d,after:next,
          approved:()=>equal(o,approved(opts,'trim')),option:p,locked:false,start,until},false);
      });
    }
    const o=approved(opts,'apply');
    const option=p.options.find(r=>r.choice===o.choice);
    check(option,'clarify');
    const {date,d,c,token,start,until}=e;
    const {next,ids,locked:fixed}=planned(d,option,c,o.recordSleep,o.lockDinner);
    const checkOptions=()=>equal(o,approved(opts,'apply'));
    return locked(async()=>{
      check(drafts.get(p)===e,'clarify');
      drafts.delete(p);
      if(fixed&&!ids.length)return prepare({intent:'adjust',mode:'preview',date,...c,lockDinner:true},true);
      const adjustDay={action:'apply',constraints:c,token,requestId:crypto.randomUUID(),...o};
      return submit({action:'apply',args:{date,version:d.version,adjustDay},ids,date,before:d,after:next,approved:checkOptions,
        option,locked:fixed,start,until},false);
    });
  }
  async function revisit(action,r,opts){
    const state=receipts.get(r);
    check(state&&(action==='retry'?r.status==='pending':r.undoable),'clarify');
    const approval=approved(opts,action);
    const again=()=>equal(approval,approved(opts,action));
    return locked(async()=>{
      check(receipts.get(r)===state,'clarify');
      const {op,after}=state;
      receipts.delete(r);
      if(action==='retry')return submit({...op,approved:again},true);
      if(!valid(op.undo))return expired(op);
      const date=op.date;
      const adjustDay={action:'undo',requestId:crypto.randomUUID(),token:op.args.adjustDay.token,confirm:true};
      const ids=[...op.ids.filter(id=>id!=='recovery'),...op.ids.filter(id=>id==='recovery')];
      return submit({action:'undo',args:{date,version:after.version,adjustDay},ids,date,before:after,after:op.before,
        option:op.option,locked:op.locked,approved:again,...op.undo},false);
    });
  }
  return {prepare,confirm,revisit,hasDraft:p=>drafts.has(p),hasReceipt:r=>receipts.has(r)};
}
