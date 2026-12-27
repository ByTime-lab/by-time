// Transport-free adapter for an already signed-in host. Capabilities are
// objects scoped to one account. Drop the object on logout or account change.
import {classify,localFood} from './diary-intent.mjs';

const messages = {
  saved:'私有日记已写入并核对。', recovered:'回读已核对这条记录。', same:'已有相同记录，没有再记一笔。',
  clarify:'请先核对要处理的那条记录。', unsupported:'当前连接缺少所需工具。',
  authorization:'当前授权不足或已变化，请重新核对。', conflict:'记录已变化，请先核对最新内容。',
  rejected:'日记未接受请求，请核对原记录。', pending:'尚未核实写入结果，请先重查。', failed:'读取失败，请稍后重查。',
  preview:'只读草案。', read:'已读取私有日记。', handoff:'等待核对，不会自动写入。'
};
export const result = (status,info={}) => Object.freeze({...info,status,message:messages[status],desktop:'unverified'});
const validVersion = v => Number.isSafeInteger(v) && v>=0;
const validId = id => typeof id==='string' && /^[a-zA-Z0-9_-]{1,64}$/.test(id);
export const validDate = date => typeof date==='string' && /^\d{4}-\d\d-\d\d$/.test(date)
  && Number.isFinite(Date.parse(date)) && new Date(date).toISOString().startsWith(date);
const cleanName = s => typeof s==='string' && /^[\p{Script=Han}（）()·、 ，%0-9]{1,80}$/u.test(s)
  && !/(?:\d{6}|密码|密钥|账户|电话|地址|身份证|验证码|口令|手机号|账号)/.test(s.normalize('NFKC'));
const gram = g => Number.isFinite(g)&&g>=.01&&g<=10000&&Math.abs(Math.round(g*100)-g*100)<1e-6;
const item = ({name,grams,foodId}) => ({name,grams,...(foodId!==undefined?{foodId}:{})});
const isItem = v => localFood(v?.name) && cleanName(v.name) && gram(v.grams)
  && (v.foodId===undefined || Number.isSafeInteger(v.foodId)&&v.foodId>0);
const matches = (a,b) => a?.name===b.name && a.grams===b.grams && (b.foodId===undefined||a.foodId===b.foodId);
const sameItems = (a,b) => Array.isArray(a)&&a.length===b.length&&a.every((v,i)=>matches(v,b[i]));
const sameMeal = (a,b) => a?.slot===b.slot && sameItems(a.items,b.items) && a.source===b.source;
const slots = new Set(['早餐','午餐','晚餐','加餐','其他']);
const writable = new Set(['log_day','update_meals','correct','schedule','step','save_analysis','resolve_analysis']);
const readable = new Set(['connect','history','profile','nutrition','next_plan','diet_plan','estimate_meal','analyses']);
const macros = ['kcal','protein','carbs','fat'];
const nutrient = value => value===null || Number.isFinite(value)&&value>=0&&value<=10000000;
const summary = day => Object.fromEntries(macros.map(k=>{
  const value=day.nutrition?.totals?.[k];
  return [k,nutrient(value)?value:null];
}));
const maybe = err => err instanceof DiaryIssue ? err.code : 'failed';
class DiaryIssue extends Error { constructor(code) { super(messages[code]); this.code=code; } }
function requireValid(ok,code='failed') { if (!ok) throw new DiaryIssue(code); }

// Keep tool output inside the authenticated session. Nothing below opens a
// service, stores a prompt, reconstructs credentials or trusts returned links.
export function diarySession({getAccess,invoke}) {
  const access=getAccess();
  requireValid(access&&Array.isArray(access.tools),'authorization');
  const generation=access.generation;
  function allow(name,write=false) {
    requireValid(getAccess()===access&&generation===access.generation,'authorization');
    const tool='bytime_'+name;
    requireValid((write?writable:readable).has(name)&&access.tools?.includes(tool),'unsupported');
    if(write) requireValid(access.write?.has(tool),'authorization');
    return tool;
  }
  async function call(name,args={},write=false) {
    const tool=allow(name,write);
    const raw=await invoke(tool,structuredClone(args),access);
    allow(name,write);
    requireValid(raw&&typeof raw==='object');
    requireValid(!raw.isError&&!raw.error&&raw.ok!==false&&raw.success!==false,'rejected');
    requireValid(!('content' in raw) || raw.structuredContent,'failed');
    const value=raw.structuredContent??raw;
    requireValid(value&&typeof value==='object');
    requireValid(!value.error&&value.ok!==false&&value.success!==false,'rejected');
    if(write&&value.status!==undefined)
      requireValid(!['authorization','failed','error','denied','stale','conflict','rejected'].includes(value.status),'rejected');
    return value;
  }
  async function connect() {
    const c=await call('connect');
    requireValid(c.diaryConnected===true,'authorization');
    requireValid(validDate(c.today)&&c.timezone==='Asia/Shanghai','unsupported');
    return c.today;
  }
  async function day(date) {
    requireValid(validDate(date),'clarify');
    const r=await call('history',{end:date,days:1,details:true});
    requireValid(r.from===date&&r.to===date&&r.truncated===false&&Array.isArray(r.daily)&&r.daily.length<=1);
    const d=r.daily[0];
    let v=d?.version;
    if(!d) {
      // A day with analyses or prior deletions may have a nonzero version.
      const n=await call('nutrition',{date,details:false});
      requireValid(n.date===date&&Array.isArray(n.meals)&&!n.meals.length,'conflict');
      v=n.version;
      if(v>0) {
        const check=await call('history',{end:date,days:1,details:true});
        requireValid(check.from===date&&check.to===date&&check.truncated===false&&
          Array.isArray(check.daily)&&!check.daily.length,'conflict');
      }
    }
    requireValid(validVersion(v)&&(!d||d.date===date));
    if(d)requireValid(v>0&&['meals','workouts','recovery','tasks','benchmarks','targets','training','reportedSessions']
      .some(k=>d[k]!=null),'conflict');
    const copy={date,version:v,meals:[],tasks:[],workouts:[],recovery:{},...d};
    const allIds=new Set(['recovery','targets','mealsComplete']);
    for(const k of ['meals','tasks','workouts','benchmarks']){
      const rows=copy[k]??[];
      requireValid(Array.isArray(rows));
      for(const row of rows){
        requireValid(validId(row?.id)&&!allIds.has(row.id),'conflict');
        allIds.add(row.id);
      }
    }
    requireValid((copy.nutrition?.meals??0)===copy.meals.length&&
      (!copy.meals.length||Number.isFinite(copy.nutrition?.totals?.kcal)||copy.nutrition?.totals?.kcal===null));
    if(copy.meals.length) {
      requireValid(macros.every(k=>!Object.hasOwn(copy.nutrition.totals,k)||nutrient(copy.nutrition.totals[k])));
      for(const k of macros){
        const amounts=copy.meals.map(x=>x.totals?.[k]);
        requireValid(amounts.every(n=>n==null||nutrient(n)),'conflict');
        if(amounts.every(Number.isFinite)&&copy.nutrition.totals[k]!=null)
          requireValid(Math.abs(amounts.reduce((a,b)=>a+b,0)-copy.nutrition.totals[k])<.011,'conflict');
      }
      const b=copy.breakdown;
      if(b) requireValid(b.date===date&&b.version===v&&b.dayNutrients?.every(n=>
        !macros.includes(n.key)||n.total===copy.nutrition.totals?.[n.key]),'conflict');
    }
    return copy;
  }
  return {allow,call,connect,day,access,generation};
}

function mealIntent(d,intent,extra) {
  const {slot,name,grams}=intent;
  if (!cleanName(name)||!gram(grams)) return result('clarify');
  if (intent.intent==='meal') {
    if (!slots.has(slot)) return result('clarify');
    const period=d.meals.filter(m=>m.slot===slot);
    if (!extra) {
      const exact=period.filter(m=>m.items?.length===1&&m.items[0].name===name&&m.items[0].grams===grams);
      if(period.length===1&&exact.length===1&&!exact[0].portionGrams&&!exact[0].cookedGrams&&!exact[0].dishes) return result('same',{id:exact[0].id,date:d.date,version:d.version,totals:summary(d)});
      if(period.length||d.tasks.some(t=>t.status==='待办'&&t.meal?.slot===slot)) return result('clarify');
    }
    return {op:'add',input:{slot,items:[{name,grams}]}};
  }
  const hits=[];
  for(const m of d.meals) if(!slot || m.slot===slot) {
    m.items?.forEach((it,index)=>{if(it.name===name)hits.push({m,index});});
  }
  if (hits.length!==1) return result('clarify',{count:hits.length});
  const {m,index}=hits[0];
  if (m.dishes||m.nutrients||m.portionGrams!==undefined||m.cookedGrams!==undefined||
      !slots.has(m.slot)||!m.items.every(isItem)||m.items.length>35||
      (m.source!==undefined&&!['实测','标签','估算','照片估算'].includes(m.source))) return result('clarify');
  if (m.items[index].grams===grams) return result('same',{date:d.date,version:d.version,id:m.id,totals:summary(d)});
  // The batch endpoint preserves description and time on the server.
  const original={slot:m.slot,items:m.items.map(item),...(m.source?{source:m.source}:{})};
  const input=structuredClone(original);
  input.items[index].grams=grams;
  return {op:'change',id:m.id,input,original};
}

function command(d,edit,extra) {
  const {date,version}=d;
  const {id,input,op}=edit;
  if (op==='sleep') return ['log_day',{date,recovery:input}];
  if (op==='remove') return ['correct',{date,id,version,action:'撤销'}];
  if (op==='change') return ['update_meals',{date,version,updates:[{id,meal:input}]}];
  return ['log_day',{date,meals:[input],...(extra?{occurrence:extra}:{})}];
}

function unchangedOthers(before,after,edit,id) {
  const equal=(a,b)=>JSON.stringify(a)===JSON.stringify(b);
  const ignore=edit.op==='sleep'?undefined:id;
  const elsewhere=d=>d.meals.filter(m=>m.id!==ignore);
  if(!equal(elsewhere(before),elsewhere(after)))return false;
  if(!['tasks','workouts','benchmarks','targets'].every(k=>equal(before[k],after[k])))return false;
  const expected={...before.recovery,...(edit.op==='sleep'?edit.input:{})};
  return Object.keys(expected).length===Object.keys(after.recovery).length&&
    Object.entries(expected).every(([key,value])=>equal(value,after.recovery[key]));
}

function confirmed(d,after,edit,ack) {
  const {op,input}=edit;
  if (ack&&(!Array.isArray(ack.ids)||ack.ids.length!==1||!validId(ack.ids[0])||
      (op==='sleep'&&ack.ids[0]!=='recovery')||(op==='remove'&&ack.ids[0]!==edit.id))) return null;
  if (op==='sleep') {
    return Object.entries(input).every(([k,v])=>after.recovery[k]===v) ? 'recovery' : null;
  }
  if(op==='remove') return !after.meals.some(m=>m.id===edit.id) ? edit.id : null;
  const rows=after.meals.filter(m=>op==='change'?m.id===edit.id:!d.meals.some(old=>old.id===m.id));
  if(rows.length!==1||!sameMeal(rows[0],input)||rows[0].totals?.kcal!==edit.kcal)return null;
  if(ack&&(!Array.isArray(ack.ids)||!ack.ids.includes(rows[0].id)))return null;
  return rows[0].id;
}

const sameSnapshot = (left,right) => left.date===right.date&&left.version===right.version&&
  ['meals','recovery','tasks','workouts'].every(k=>JSON.stringify(left[k])===JSON.stringify(right[k]));

export function createDiary(host) {
  const receipts=new WeakMap(),extras=new WeakMap();
  const session = () => diarySession(host);
  const safe = async fn => {try{return await fn()}catch(err){return result(maybe(err))}};
  const bind = (status,info,state) => {
    const receipt=result(status,info);
    receipts.set(receipt,state);
    return receipt;
  };
  async function finish(s,state,ack,error) {
    const {before,edit}=state;
    const {date,version}=before;
    const pending=()=>bind('pending',{date},{...state,ack});
    let after;
    try { after=await s.day(date); }
    catch (err) { return ['authorization','conflict'].includes(maybe(err))?result(maybe(err)):pending(); }
    if(after.version===version) return pending();
    // A later change may have overwritten the proposed edit. Do not infer
    // success from a previous operation ID, an HTTP response or a stale view.
    if(after.version!==version+1||ack&&(ack.date!==date||ack.version!==after.version||
        ack.currentVersion!==undefined&&ack.currentVersion!==after.version))return result('conflict',{date});
    const id=confirmed(before,after,edit,ack);
    if(!unchangedOthers(before,after,edit,id))return result('conflict',{date});
    if(!id)return result('conflict',{date});
    const status=error||ack?.duplicate?'recovered':'saved';
    const info={date,version:after.version,id,totals:summary(after)};
    if(ack&&!ack.duplicate&&['add','change'].includes(edit.op)){
      return bind(status,info,{access:s.access,generation:s.generation,date,version:after.version,id,edit});
    }
    return result(status,info);
  }
  async function commit(s,state) {
    const [name,args]=state.request;
    s.allow(name,true);
    let ack;
    try {ack=await s.call(name,args,true);}
    catch(err) {
      if(['authorization','unsupported','rejected'].includes(maybe(err)))return result(maybe(err));
      return finish(s,state,null,true);
    }
    return finish(s,state,ack,false);
  }
  async function prepare(s,d,edit,extra) {
    if(edit.status)return edit;
    const request=command(d,edit,extra);
    s.allow(request[0],true);
    if(['change','add'].includes(edit.op)) {
      const estimation=await s.call('estimate_meal',{items:edit.input.items});
      if (!Number.isFinite(estimation.totals?.kcal)||!sameItems(estimation.items,edit.input.items)||
          !estimation.items.every(x=>isItem(x)&&Number.isSafeInteger(x.foodId))) return result('clarify');
      edit.kcal=estimation.totals.kcal;
      edit.input.items=estimation.items.map(item);
    }
    // Older log_day tools lack an expected version. Keep this read next
    // to the write and verify the receipt, including the resulting row IDs.
    if(request[0]==='log_day') {
      const last=await s.day(d.date);
      if(!sameSnapshot(last,d))return result('conflict');
    }
    return commit(s,{access:s.access,generation:s.generation,before:d,edit,request});
  }
  function extra() {
    const event=Object.freeze({});
    const access=host.getAccess();
    extras.set(event,{access,generation:access?.generation,id:crypto.randomUUID()});
    return event;
  }
  const said = (text,opts={}) => safe(async()=>{
    const intent=classify(text);
    if(!intent.direct)return result('handoff',{intent:intent.intent});
    const s=session();
    let event;
    if(opts.extra!==undefined) {
      event=extras.get(opts.extra);
      if(!event||event.access!==s.access||event.generation!==s.generation||intent.intent!=='meal'||event.used)return result('clarify');
      event.used=true;
    }
    const date=await s.connect();
    const d=await s.day(date);
    if(intent.intent==='sleep') {
      const input={bedtime:intent.bedtime,wakeTime:intent.wakeTime};
      if (d.recovery.bedtime||d.recovery.wakeTime||d.recovery.sleepHours!=null)
        return result(Object.keys(input).every(k=>input[k]===d.recovery[k])?'same':'clarify');
      return prepare(s,d,{op:'sleep',input});
    }
    return prepare(s,d,mealIntent(d,intent,event?.id),event?.id);
  });
  const undo = receipt => safe(async()=>{
    const state=receipts.get(receipt);
    if(!state||receipt.status!=='saved'||!state.id)return result('clarify');
    const s=session();
    requireValid(s.access===state.access&&s.generation===state.generation,'authorization');
    await s.connect();
    const d=await s.day(state.date);
    const m=d.meals.find(x=>x.id===state.id);
    if (receipts.get(receipt)!==state||d.version!==state.version||!sameMeal(m,state.edit.input))return result('conflict');
    s.allow(state.edit.op==='add'?'correct':'update_meals',true);
    receipts.delete(receipt);
    const edit=state.edit.op==='add'?{op:'remove',id:m.id}:
      {op:'change',id:m.id,input:state.edit.original,original:state.edit.input};
    return prepare(s,d,edit);
  });
  const retry = receipt => safe(async()=>{
    const state=receipts.get(receipt);
    if(!state||receipt.status!=='pending')return result('clarify');
    const s=session();
    requireValid(s.access===state.access&&s.generation===state.generation,'authorization');
    await s.connect();
    const d=await s.day(state.before.date);
    if(receipts.get(receipt)!==state)return result('clarify');
    s.allow(state.request[0],true);
    receipts.delete(receipt);
    if(d.version!==state.before.version||state.ack)return finish(s,state,state.ack,true);
    if(!sameSnapshot(d,state.before))return result('conflict');
    return commit(s,state);
  });
  return {said,undo,retry,extra};
}
