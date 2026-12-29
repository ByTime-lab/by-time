// Handles live only for the life of the authorized host. A preview and a
// receipt are separate capabilities; neither is a user approval.
import {diarySession,result,issueCode,writing} from './diary-client.mjs';
import {readTrainingDay,dayLedger,structuredInput,trainingIssue} from './diary-training.mjs';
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
  async function prepare(q){
    const c=parseAdjust(q);
    const {s,date}=await session(q.date);
    const p=await s.call('next_plan',{date,adjustDay:c});
    const d=await readTrainingDay(s,date);
    scope();
    const data=verified(p,d,c);
    if(!data.options.length)return reply(data.question?'clarify':'preview',data);
    let writable=q.mode==='preview';
    try{s.allow('schedule',true)}catch{scope();writable=false}
    const view=reply('preview',{...data,writable,validSeconds:p.validSeconds});
    if(writable)drafts.set(view,{date,d,c,token:p.token});
    return view;
  }

  const pending=op=>{
    const r=reply('pending',{date:op.date,version:op.before.version,action:op.action});
    receipts.set(r,{op});
    return r;
  };
  function validAck(ack,op){
    check(ack?.current===true&&ack.date===op.date&&ack.version===op.before.version+1&&equal(ack.ids,op.ids)&&
      typeof ack.duplicate==='boolean'&&integer(ack.undoSeconds,0,900));
  }
  async function refresh(op){
    if(op.action!=='apply')return reply('conflict',{date:op.date});
    try{
      const replan=await prepare({intent:'adjust',mode:'preview',date:op.date,...op.args.adjustDay.constraints,
        ...(op.args.adjustDay.lockDinner?{lockDinner:true}:{})});
      return reply('conflict',{date:op.date,replan});
    }catch(e){
      if(code(e)==='authorization')throw e;
      return reply('conflict',{date:op.date});
    }
  }
  async function submit(op,retry){
    const {s,date}=await session(op.date);
    s.allow('schedule',true);
    const current=await readTrainingDay(s,date);
    const v=op.before.version;
    if(current.version===v){
      check(!op.ack);
      checkState(current,op.before,v);
    }else if(retry&&current.version===v+1){
      checkState(current,op.after,v+1);
    }else return refresh(op);
    if(!op.ack){
      check(op.approved(),'authorization');
      scope();
      try{
        const ack=await s.call('schedule',op.args,true);
        validAck(ack,op);
        op.ack=ack;
      }catch(e){
        if(code(e)==='rejected'||code(e)==='conflict')return refresh(op);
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
    checkState(after,op.after,v+1);
    const undo=op.action==='undo';
    const undoable=!undo&&op.ack.undoSeconds>0&&Date.now()<op.expires;
    const item=op.option;
    const before=undo?item.after:item.before;
    const updated=!op.locked;
    const view={
      date,version:after.version,action:op.action,undoable,ids:op.ids,taskId:item.changed[0],
      before:updated?before:item.before,after:updated?(undo?item.before:item.after):item.before,
      trainingChanged:updated,sleepChanged:op.ids.includes('recovery'),sleepHours:after.recovery.sleepHours??null,
      keptSets:updated&&!undo?item.keptSets:item.keptSets+item.removedSets,
      removedSets:updated&&!undo?item.removedSets:0,
      reminders:updated?item.reminders.map(t=>undo?{taskId:t.taskId,from:t.to,to:t.from}:t):[],
      notificationScope:'日记已核对，未核实设备通知。'
    };
    if(op.locked&&!undo){
      view.next='已记睡眠，训练未改。晚餐时间已固定，请核对新的方案。';
      try{view.replan=await prepare({intent:'adjust',mode:'preview',date,...op.args.adjustDay.constraints,lockDinner:true})}
      catch(e){if(code(e)==='authorization')throw e;view.needsPreview=true}
    }
    scope();
    const r=reply(retry||op.ack.duplicate?'recovered':'saved',view);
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
    const o=approved(opts,'apply');
    const option=p.options.find(r=>r.choice===o.choice);
    check(option,'clarify');
    const {date,d,c,token}=e;
    const {next,ids,locked:fixed}=planned(d,option,c,o.recordSleep,o.lockDinner);
    const checkOptions=()=>equal(o,approved(opts,'apply'));
    return locked(async()=>{
      check(drafts.get(p)===e,'clarify');
      drafts.delete(p);
      if(fixed&&!ids.length)return prepare({intent:'adjust',mode:'preview',date,...c,lockDinner:true});
      const adjustDay={action:'apply',constraints:c,token,requestId:crypto.randomUUID(),...o};
      return submit({action:'apply',args:{date,version:d.version,adjustDay},ids,date,before:d,after:next,approved:checkOptions,
        option,locked:fixed,expires:Date.now()+900000},false);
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
      check(Date.now()<op.expires);
      const date=op.date;
      const adjustDay={action:'undo',requestId:crypto.randomUUID(),token:op.args.adjustDay.token,confirm:true};
      const ids=[...op.ids.filter(id=>id!=='recovery'),...op.ids.filter(id=>id==='recovery')];
      return submit({action:'undo',args:{date,version:after.version,adjustDay},ids,date,before:after,after:op.before,
        option:op.option,locked:op.locked,approved:again},false);
    });
  }
  return {prepare,confirm,revisit,hasDraft:p=>drafts.has(p),hasReceipt:r=>receipts.has(r)};
}
