// Transport-free adapter for an already signed-in host. Capabilities are
// objects scoped to one account. Drop the object on logout or account change.
import {classify,localFood} from './diary-intent.mjs';
import {foodName,values as mealValues,reference} from './diary-food.mjs';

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
const isItem = v => cleanName(v?.name) && gram(v.grams)
  && (v.foodId===undefined?localFood(v.name):foodName(v.foodId)===v.name);
const matches = (a,b) => a?.name===b.name && a.grams===b.grams && (b.foodId===undefined||a.foodId===b.foodId);
const sameItems = (a,b) => Array.isArray(a)&&a.length===b.length&&a.every((v,i)=>matches(v,b[i]));
const sameMeal = (a,b) => a?.slot===b.slot && sameItems(a.items,b.items) && a.source===b.source;
const slots = new Set(['早餐','午餐','晚餐','加餐','其他']);
const writable = new Set(['log_day','update_meals','correct','schedule','step','save_analysis','resolve_analysis']);
const readable = new Set(['connect','history','profile','nutrition','next_plan','diet_plan','estimate_meal','analyses']);
const macros = ['kcal','protein','carbs','fat'];
const nutrients = [...macros,'fiber'];
// Older desktop imports contain one aggregate, not another dish. Keep the
// original row visible for manual reconciliation, even on pre-V3 services.
export const hasDailyMealTotal=d=>d.meals.some(m=>m.slot==='其他'&&typeof m.description==='string'&&
  /^桌面版当天合计（\d+ 餐）$/.test(m.description));
export const dailyTotalNotice=date=>date+' 有旧版当天合计。请先核对原记录，避免和餐食明细重复计算。';
export const unresolvedMeals=d=>d.nutrition?.legacyOverlap===true&&d.meals.length>1&&hasDailyMealTotal(d);
const checkMeals=d=>result('clarify',{date:d.date,question:dailyTotalNotice(d.date)});
const nutrient = value => value===null || Number.isFinite(value)&&value>=0&&value<=10000000;
const summary = day => Object.fromEntries(macros.map(k=>{
  const value=day.nutrition?.totals?.[k];
  return [k,nutrient(value)?value:null];
}));
// Never interpret values supplied by a host exception, including accessors.
const issues=new WeakMap();
const maybe = err => issues.get(err)??'failed';
export {maybe as issueCode};
class DiaryIssue extends Error {
  constructor(code) { super(messages[code]); this.code=code; issues.set(this,code); }
}
function requireValid(ok,code='failed') { if (!ok) throw new DiaryIssue(code); }
const object = v=>v!==null&&typeof v==='object'&&!Array.isArray(v);
// Recipient approval is a separate operation from logging a meal. Even a
// direct adapter caller may transmit only identifiers and compact quantities.
function checkRelease(input,day,capable){
  const id=v=>typeof v==='string'&&/^[a-f0-9]{16}$/.test(v);
  const only=(v,keys)=>object(v)&&Object.getPrototypeOf(v)===Object.prototype&&
    Object.keys(v).every(k=>keys.includes(k));
  const changed=Object.hasOwn(input,'verifiedPortions'),current=input.verifiedPortions;
  requireValid(only(input,['action','date','id','version','syncMeal','recipientVersion','verifiedPortions'])&&
    input.action==='同步已记餐食'&&input.syncMeal===true&&id(input.id)&&
    validDate(input.date)&&input.date>='1900-01-01'&&input.date<=day&&
    validVersion(input.version)&&input.version>0&&typeof input.recipientVersion==='string'&&
    /^[0-9a-f]{64}$/.test(input.recipientVersion),'clarify');
  if(changed){
    const grams=current?.grams,weight=g=>gram(g)&&g>=.1;
    requireValid(only(current,['id','grams','portionGrams'])&&id(current.id)&&current.id!==input.id&&
      Array.isArray(grams)&&grams.length>0&&grams.length<=35&&Reflect.ownKeys(grams).length===grams.length+1&&
      Array.from(grams).every(weight)&&(!Object.hasOwn(current,'portionGrams')||weight(current.portionGrams)),'clarify');
  }
  requireValid(capable(changed,current?.portionGrams!==undefined),'unsupported');
}
// Tool envelopes may carry a transport status as well as a typed result.
// Do not accept unknown or contradictory denial codes as a successful call.
const success=new Set(['ok','success','200','201','202','204']);
const domainStatus={
  step:new Set(['待办','完成']),
  diet_plan:new Set(['ready','completed','unknown_allergen','target_missing','intake_missing','target_reached','no_match','reserved','reservation_missing'])
};
function accepted(response,name) {
  requireValid(object(response));
  const normalized=v=>String(v).trim().toLowerCase();
  requireValid(!response.isError&&!response.error&&!response.errors?.length &&
    ['ok','success','authorized','allowed'].every(k=>!(k in response)||response[k]===true),'rejected');
  for(const k of ['code','statusCode','errorCode','status']){
    if(response[k]===undefined||response[k]===null)continue;
    const value=response[k];
    requireValid((typeof value==='string'||typeof value==='number')&&
      (success.has(normalized(value))||k==='status'&&domainStatus[name]?.has(value)),'rejected');
  }
}

// Keep tool output inside the authenticated session. Nothing below opens a
// service, stores a prompt, reconstructs credentials or trusts returned links.
// A single session may expose several adapters. Serialise all mutations
// through re-read, including a retry following a lost response.
export const writing=new WeakSet();
// Only compare like-for-like identifiers when a host exposes them. A missing
// field is never evidence of identity. Never log it or return it to the model.
const subjects=new WeakMap();
const revoked=new WeakMap();
// Short-lived handles for one operation only. A date, cloned diary or
// caller-provided version alone cannot stand in for an authenticated read.
const mealReads=new WeakMap();
function retire(access,generation){
  let closed=revoked.get(access);
  if(!closed)revoked.set(access,closed=new Set());
  closed.add(generation);
}
const identifiers=['account','accountId','subject','userId','diaryAccount'];
function checkFlags(envelope){
  requireValid(object(envelope),'failed');
  for(const key of ['authorized','allowed','connected','diaryConnected'])
    requireValid(!(key in envelope)||envelope[key]===true,'authorization');
  for(const key of ['revoked','expired','disconnected'])
    requireValid(!(key in envelope)||envelope[key]===false,'authorization');
  for(const key of ['stale','truncated','partial','unsynced'])
    requireValid(!(key in envelope)||envelope[key]===false,'conflict');
}
function checkSubject(access,generation,envelope) {
  let binding=subjects.get(access);
  if(!binding||binding.generation!==generation){
    if(binding)retire(access,binding.generation);
    binding={generation,values:new Map(),keys:identifiers.filter(k=>Object.hasOwn(access,k))};
    subjects.set(access,binding);
  }
  // A preview and its confirmation use separate sessions. The access
  // object must keep the same identity fields across both, even if a
  // particular tool response legitimately omits those optional fields.
  if(envelope===access)
    requireValid(identifiers.every(k=>Object.hasOwn(access,k)===binding.keys.includes(k)),'authorization');
  for(const key of identifiers){
    if(!Object.hasOwn(envelope,key))continue;
    const id=envelope[key];
    requireValid((typeof id==='string'&&id.trim().length>0&&id.length<=128)||Number.isSafeInteger(id),'authorization');
    requireValid(!binding.values.has(key)||binding.values.get(key)===id,'authorization');
    binding.values.set(key,id);
  }
}
export function diarySession({getAccess,invoke,beforeWrite}) {
  const access=getAccess();
  requireValid(access&&Array.isArray(access.tools),'authorization');
  const generation=access.generation;
  const initialTools=new Set(access.tools);
  const initialWrite=access.write instanceof Set ? new Set(access.write) : new Set();
  const hadSchemas=Object.hasOwn(access,'inputSchemas');
  const used=new Map();
  function assertScope(envelope) {
    // Explicit logout invalidates all outstanding drafts under this grant.
    // Granting access again requires a fresh object or a fresh generation.
    if(getAccess()!==access||access.generation!==generation)retire(access,generation);
    requireValid(!revoked.get(access)?.has(generation),'authorization');
    try {checkFlags(access);checkSubject(access,generation,access)}
    catch(e){if(maybe(e)==='authorization')retire(access,generation);throw e}
    requireValid(Array.isArray(access.tools),'authorization');
    // A decision assembled from several reads is no longer authorized if
    // one of those sources disappears while a later call is in flight.
    for(const [tool,write] of used){
      requireValid(Array.prototype.includes.call(access.tools,tool),'authorization');
      if(write)requireValid(access.write instanceof Set && Set.prototype.has.call(access.write,tool),'authorization');
    }
    if(envelope!==undefined){
      checkFlags(envelope);
      checkSubject(access,generation,envelope);
    }
  }
  assertScope();
  function allow(name,write=false) {
    assertScope();
    const tool='bytime_'+name;
    requireValid((write?writable:readable).has(name)&&initialTools.has(tool)
      && Array.prototype.includes.call(access.tools,tool),'unsupported');
    if(write) requireValid(initialWrite.has(tool)&&access.write instanceof Set
      && Set.prototype.has.call(access.write,tool),'authorization');
    return tool;
  }
  // Validate every object in the copy before a client can use even one
  // measurement or ingredient. A denied child invalidates the whole reply.
  function checkSnapshot(value){
    let count=0;
    const branch=new WeakSet();
    function visit(v,depth){
      if(v===null||typeof v!=='object')return;
      requireValid(depth<=48 && ++count<=250000 && !branch.has(v),'conflict');
      branch.add(v);
      if(Array.isArray(v)){
        requireValid(Reflect.ownKeys(v).length===v.length+1,'conflict');
        for(let i=0;i<v.length;i++){
          requireValid(Object.hasOwn(v,i),'conflict');
          visit(v[i],depth+1);
        }
      }else{
        requireValid(Object.getPrototypeOf(v)===Object.prototype,'conflict');
        checkFlags(v);
        checkSubject(access,generation,v);
        for(const child of Object.values(v))visit(child,depth+1);
      }
      branch.delete(v);
    }
    visit(value,0);
    assertScope();
  }
  // A slow read can finish on the next diary day. A successful connection
  // is fresh for the very next operation only, never after another tool call.
  let request=0,checked=-1,stale=false;
  // Revalidate the exact fields inspected by the training adapter, including
  // fields of an earlier attempt that the new payload would otherwise clear.
  const dependencies=[];
  const depend=probe=>(...args)=>{
    if(!probe(...args))return false;
    dependencies.push(()=>probe(...args));
    return true;
  };
  async function call(name,args={},write=false,confirm) {
    const tool=allow(name,write);
    used.set(tool,write);
    const input=structuredClone(args);
    if(write){
      requireValid(connectedDay&&!stale,'conflict');
      if(checked!==request){
        try{await connect()}
        catch(e){
          // The write has not been dispatched. Lost connectivity here is
          // not a missing write acknowledgment and needs a new preview.
          if(maybe(e)==='failed')throw new DiaryIssue('conflict');
          throw e;
        }
      }
      requireValid(!stale&&checked===request,'conflict');
      if(beforeWrite)requireValid(beforeWrite()===true,'authorization');
      if(confirm)requireValid(confirm()===true,'authorization');
      requireValid(dependencies.every(valid=>valid()),'unsupported');
    }
    if((name==='next_plan'||name==='schedule')&&Object.hasOwn(input,'adjustDay'))
      requireValid(hasDayAdjustment(),'unsupported');
    if(name==='update_meals'&&Object.hasOwn(input,'retarget'))
      requireValid(write&&hasMealRetarget()&&Array.isArray(input.updates)&&!input.updates.length,'unsupported');
    if(name==='next_plan'&&Object.hasOwn(input,'trimRemaining')||name==='schedule'&&input.adjustDay?.action==='trim')
      requireValid(hasTrimRemaining(),'unsupported');
    if(name==='resolve_analysis'&&(input.action==='同步已记餐食'||
        ['syncMeal','recipientVersion','verifiedPortions'].some(k=>Object.hasOwn(input,k))))
      checkRelease(input,connectedDay,hasMealRelease);
    if(write&&name==='log_day'){
      if(input.occurrence)requireValid(declared(name,'occurrence'),'unsupported');
      if(input.taskId)requireValid(declared(name,'taskId'),'unsupported');
      if(Object.hasOwn(input,'version'))requireValid(hasLogVersion()&&validVersion(input.version),'unsupported');
    }
    allow(name,write);
    let raw;
    ++request;
    try { raw=await invoke(tool,input,access); }
    catch { allow(name,write); throw new DiaryIssue('failed'); }
    allow(name,write);
    accepted(raw,name);
    requireValid(!('content' in raw) || raw.structuredContent,'failed');
    const value=raw.structuredContent??raw;
    if(value!==raw)accepted(value,name);
    assertScope(raw);
    if(value!==raw)assertScope(value);
    // Validate the immutable-in-practice snapshot after copying, not only a
    // transient object returned by a host that may reuse a response buffer.
    const snap=structuredClone(value);
    accepted(snap,name);
    checkSnapshot(snap);
    if(name==='history'&&Array.isArray(snap.daily)){
      for(const day of snap.daily){
        requireValid(object(day),'conflict');
        for(const key of ['tasks','workouts','meals','benchmarks']){
          if(Array.isArray(day[key]))for(const record of day[key]){
            requireValid(object(record),'conflict');
            requireValid(!Object.hasOwn(record,'date')||record.date===day.date,'conflict');
            if(key==='meals'&&record.items!==undefined)requireValid(Array.isArray(record.items)&&
              record.items.every(i=>object(i)&&(!Object.hasOwn(i,'date')||i.date===day.date)),'conflict');
            if(key==='tasks'){
              checkSlot(record);
              if(record.meal){
                requireValid(!Object.hasOwn(record.meal,'date')||record.meal.date===day.date,'conflict');
              }
              for(const rows of [record.movements,record.meal?.items]){
                if(rows===undefined)continue;
                requireValid(Array.isArray(rows),'conflict');
                for(const detail of rows){
                  requireValid(object(detail)&&(!Object.hasOwn(detail,'date')||detail.date===day.date),'conflict');
                }
              }
            }
          }
        }
      }
    }
    return snap;
  }
  // An adapter that has a tools/list snapshot may supply the declared input
  // schemas. If provided, incomplete or conflicting declarations fail closed.
  // No schema means the host still uses the baseline log_day contract.
  const declared=(name,field)=>{
    if(!Object.hasOwn(access,'inputSchemas'))return !hadSchemas;
    const key='bytime_'+name;
    const schema=access.inputSchemas;
    if(!object(schema)||!Object.hasOwn(schema,key))return false;
    const props=schema[key]?.properties;
    return object(props)&&Object.hasOwn(props,field)&&object(props[field]);
  };
  const hasLogVersion=()=>Object.hasOwn(access,'inputSchemas')&&declared('log_day','version')&&
    access.inputSchemas.bytime_log_day.properties.version.type==='integer';
  let mealTaskResolution=false,attemptDetails=false,failedSetRetry=false,dayAdjustment=false,trimRemaining=false;
  let mealRelease=false,revisedMeal=false,mealRetarget=false;
  function hasMealRetarget(){
    if(!mealRetarget||!Object.hasOwn(access,'inputSchemas')||!declared('update_meals','retarget'))return false;
    const fields=access.inputSchemas.bytime_update_meals.properties;
    const spec=fields.retarget,props=spec.properties;
    const types={date:'string',version:'integer',id:'string',targetId:'string',foodId:'integer',
      restoreGrams:'number',grams:'number',priorGrams:'number',requestId:'string',confirm:'boolean',action:'string'};
    return fields.date?.type==='string'&&fields.version?.type==='integer'&&fields.updates?.type==='array'&&
      (fields.updates.minItems??0)===0&&spec.type==='object'&&Array.isArray(spec.required)&&
      spec.required.length===Object.keys(types).length&&Object.entries(types).every(([k,t])=>
        spec.required.includes(k)&&props?.[k]?.type===t)&&props.confirm.const===true&&
      Array.isArray(props.action.enum)&&['apply','undo'].every(a=>props.action.enum.includes(a));
  }
  function hasMealRelease(changed=false,portion=false){
    if(!mealRelease||!Object.hasOwn(access,'inputSchemas')||
      !['action','syncMeal','recipientVersion'].every(k=>declared('resolve_analysis',k)))return false;
    const fields=access.inputSchemas.bytime_resolve_analysis.properties;
    const revised=fields.verifiedPortions;
    if(fields.syncMeal.type!=='boolean'||fields.recipientVersion.type!=='string'||
        !Array.isArray(fields.action.enum)||!fields.action.enum.includes('同步已记餐食'))return false;
    if(!changed)return true;
    if(!revisedMeal||revised?.type!=='object'||!Array.isArray(revised.required)||
        !['id','grams'].every(k=>revised.required.includes(k))||
        revised.required.some(k=>!['id','grams'].includes(k)&&!(portion&&k==='portionGrams')))return false;
    // A lightweight host can omit nested schemas. Reject explicit
    // contradictions before presenting an unusable confirmation.
    if(!Object.hasOwn(revised,'properties'))return true;
    const props=revised.properties;
    return object(props)&&props.id?.type==='string'&&props.grams?.type==='array'&&
      (!Object.hasOwn(props.grams,'items')||props.grams.items?.type==='number')&&
      (!portion||props.portionGrams?.type==='number');
  }
  function hasDayAdjustment(){
    if(!dayAdjustment||!Object.hasOwn(access,'inputSchemas')||!declared('next_plan','adjustDay')||
       !declared('schedule','adjustDay')||!declared('schedule','version'))return false;
    const fields=access.inputSchemas.bytime_schedule.properties;
    const choices=fields.adjustDay.anyOf;
    return fields.version.type==='integer'&&access.inputSchemas.bytime_next_plan.properties.adjustDay.type==='object'&&
      Array.isArray(choices)&&['apply','undo'].every(op=>choices.some(c=>c?.properties?.action?.const===op&&
        c.properties.confirm?.const===true&&Array.isArray(c.required)&&['token','requestId','confirm','action',
          ...(op==='apply'?['constraints','choice']:[])].every(k=>c.required.includes(k))));
  }
  function hasTrimRemaining(){
    if(!trimRemaining||!hasDayAdjustment()||!declared('next_plan','trimRemaining'))return false;
    const valid=field=>field?.type==='object'&&Array.isArray(field.required)&&
      ['taskId','minutes'].every(k=>field.required.includes(k))&&field.properties?.taskId?.type==='string'&&
      field.properties.minutes?.type==='integer';
    const {bytime_next_plan:plan,bytime_schedule:schedule}=access.inputSchemas;
    return valid(plan.properties.trimRemaining)&&schedule.properties.adjustDay.anyOf.some(c=>
      c?.properties?.action?.const==='trim'&&c.properties.confirm?.const===true&&valid(c.properties.trimRemaining)&&
      Array.isArray(c.required)&&['token','requestId','confirm','action','trimRemaining'].every(k=>c.required.includes(k)));
  }
  function hasFailedSetAction(name){
    const field=name==='step'?'retryOf':name==='correct'?'stopAfter':null;
    return !!field&&failedSetRetry&&Object.hasOwn(access,'inputSchemas')&&declared(name,field)&&
      access.inputSchemas['bytime_'+name].properties[field].type==='string';
  }
  // A baseline diary accepts ordinary sets. New per-attempt fields require
  // both the server capability and the nested schema of the exact operation.
  function hasAttemptDetails(name,field,value,task=false) {
    if(!attemptDetails||!Object.hasOwn(access,'inputSchemas'))return false;
    const tool='bytime_'+name;
    const schemas=access.inputSchemas;
    if(!object(schemas)||!Object.hasOwn(schemas,tool))return false;
    const props=schemas[tool]?.properties;
    const shape=name==='step'?props?.actual:name==='log_day'?props?.workouts?.items:
      name==='correct'?(task?props?.task?.properties?.movements?.items:props?.workout):
        name==='schedule'?props?.tasks?.items?.properties?.movements?.items:null;
    if(!object(shape?.properties)||!Object.hasOwn(shape.properties,field))return false;
    const spec=shape.properties[field];
    if(!object(spec))return false;
    return field==='failedReps'?spec.type==='integer'&&Number.isInteger(value)&&
      Number.isInteger(spec.minimum)&&Number.isInteger(spec.maximum)&&spec.minimum>=1&&spec.maximum<=500&&
      value>=spec.minimum&&value<=spec.maximum:
      field==='side'&&spec.type==='string'&&Array.isArray(spec.enum)&&spec.enum.includes(value);
  }
  let connectedDay;
  async function connect() {
    const expected=request+1;
    const c=await call('connect');
    requireValid(c.diaryConnected===true,'authorization');
    requireValid(validDate(c.today)&&c.timezone==='Asia/Shanghai','unsupported');
    if(connectedDay!==undefined&&connectedDay!==c.today)stale=true;
    requireValid(!stale,'conflict');
    // Only this declaration guarantees resolve_analysis accepts a task ID.
    // Older servers support a distinct task-bound log_day operation.
    mealTaskResolution=c.desktopSync?.reviewMealTask==='explicit/1';
    attemptDetails=c.desktopSync?.attemptDetails==='explicit/1';
    failedSetRetry=c.desktopSync?.failedSetRetry==='explicit/1';
    dayAdjustment=c.desktopSync?.dayAdjustment==='explicit/1';
    mealRetarget=c.desktopSync?.mealRetarget==='atomic/1';
    trimRemaining=c.desktopSync?.trimRemaining==='explicit/1';
    mealRelease=c.desktopSync?.reviewMealRelease==='per-meal-device';
    revisedMeal=c.desktopSync?.revisedPhotoMeal==='reviewed/1';
    connectedDay=c.today;
    checked=expected;
    return c.today;
  }
  async function day(date,{confirmMealAbsence=false,forMeal=false}={}) {
    requireValid(validDate(date),'clarify');
    const r=await call('history',{end:date,days:1,details:true});
    requireValid(r.from===date&&r.to===date&&r.truncated===false&&Array.isArray(r.daily)&&r.daily.length<=1);
    requireValid(!Object.hasOwn(r,'daysWithRecords')||r.daysWithRecords===r.daily.length,'conflict');
    const d=r.daily[0];
    requireValid(!r.daily.length||object(d),'conflict');
    let v=d?.version;
    if(!d) {
      // A day with analyses or prior deletions may have a nonzero version.
      const n=await call('nutrition',{date,details:false});
      requireValid(n.date===date&&Array.isArray(n.meals)&&!n.meals.length,'conflict');
      v=n.version;
      if(v>0) {
        const check=await call('history',{end:date,days:1,details:true});
        requireValid(check.from===date&&check.to===date&&check.truncated===false&&
          Array.isArray(check.daily)&&!check.daily.length&&
          (!Object.hasOwn(check,'daysWithRecords')||check.daysWithRecords===0),'conflict');
      }
    }
    requireValid(validVersion(v)&&(!d||d.date===date));
    if(d)requireValid(v>0&&['meals','workouts','recovery','tasks','benchmarks','targets','training','reportedSessions']
      .some(k=>d[k]!=null),'conflict');
    const copy={date,version:v,meals:[],tasks:[],workouts:[],recovery:{},...d};
    requireValid(object(copy.recovery)&&(!d?.training||Array.isArray(d.workouts)),'conflict');
    // Detailed history legitimately omits both meals and nutrition on days
    // with only training or recovery. Verify a missing meal list just before
    // adding a meal or confirming removal, without extending training reads.
    if(confirmMealAbsence&&d&&!Object.hasOwn(d,'meals')){
      const n=await call('nutrition',{date,details:false});
      requireValid(n.date===date&&n.version===v&&Array.isArray(n.meals)&&!n.meals.length,'conflict');
    }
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
    if(copy.meals.length>1&&hasDailyMealTotal(copy)){
      // Both imports may describe the same intake. An older endpoint may
      // sum them anyway. Never propagate that sum or use it for planning.
      const totals=Object.fromEntries(nutrients.map(k=>[k,null]));
      copy.nutrition={meals:copy.meals.length,totals,completed:false,legacyOverlap:true};
      delete copy.breakdown;
    }else if(copy.meals.length) {
      requireValid(nutrients.every(k=>!Object.hasOwn(copy.nutrition.totals,k)||nutrient(copy.nutrition.totals[k])));
      for(const k of nutrients){
        const amounts=copy.meals.map(x=>x.totals?.[k]);
        requireValid(amounts.every(n=>n==null||nutrient(n)),'conflict');
        if(!Object.hasOwn(copy.nutrition.totals,k))continue;
        const total=copy.nutrition.totals[k];
        if(amounts.every(Number.isFinite))
          requireValid(total!==null&&Math.abs(amounts.reduce((a,b)=>a+b,0)-total)<.011,'conflict');
        else requireValid(total===null,'conflict');
      }
      const b=copy.breakdown;
      if(b) requireValid(b.date===date&&b.version===v&&b.dayNutrients?.every(n=>
        !nutrients.includes(n.key)||n.total===copy.nutrition.totals?.[n.key]),'conflict');
    }
    if(forMeal){
      requireValid(connectedDay&&date<=connectedDay,'clarify');
      mealReads.set(frozenPortion(copy),{access,generation,today:connectedDay,assertScope});
    }
    return copy;
  }
  return {allow,call,connect,day,access,generation,get connectedDay(){return connectedDay},
    assertScope,hasAttemptDetails:depend(hasAttemptDetails),hasFailedSetAction:depend(hasFailedSetAction),
    hasDayAdjustment,hasTrimRemaining,hasMealRetarget,
    hasLogVersion,hasMealRelease,hasOccurrence:()=>declared('log_day','occurrence'),
    hasMealTaskResolution:()=>mealTaskResolution&&declared('resolve_analysis','taskId'),
    hasMealTaskLog:()=>declared('log_day','taskId')&&declared('log_day','occurrence')};
}

// Desktop slot rows are reminder clocks. The diary stores an adopted menu
// or a training plan separately, with meal or movement details. A clock
// alone neither consumes a meal nor identifies a workout to complete.
const mealClocks=new Map([['breakfast','早餐'],['lunch','午餐'],['dinner','晚餐']]);
const clockKinds=new Map([['training','训练'],['bed','就寝'],['measure','其他'],['recovery','其他']]);
function checkSlot(task){
  const key=task.slotKey;
  if(key!==undefined){
    const type=mealClocks.has(key)?'用餐':clockKinds.get(key);
    requireValid(type!==undefined&&task.type===type,'conflict');
  }
  if(task.slotStatus!==undefined)
    requireValid(['planned','active','skipped','done'].includes(task.slotStatus),'conflict');
  if(task.meal!==undefined)requireValid(task.type==='用餐'&&slots.has(task.meal?.slot)&&
    (key===undefined||mealClocks.get(key)===task.meal.slot),'conflict');
  if(task.movements!==undefined)requireValid(task.type==='训练'&&Array.isArray(task.movements)&&
    task.movements.length>0,'conflict');
}
export function hasPendingMeal(tasks,slot){
  return tasks.some(t=>{
    checkSlot(t);
    return t.status==='待办'&&t.meal?.slot===slot;
  });
}
export function hasPendingTraining(tasks,match){
  return tasks.some(t=>{
    checkSlot(t);
    return t.status==='待办'&&t.type==='训练'&&t.movements?.some(match);
  });
}
export function sameReminderClock(t,plan){
  checkSlot(t);
  if(t.type!==plan.type||t.meal||t.movements||t.end!==undefined||
     t.slotStatus!==undefined&&t.slotStatus!=='planned')return false;
  return plan.type==='训练'?t.slotKey==='training':plan.type==='用餐'&&mealClocks.has(t.slotKey)&&
    mealClocks.get(t.slotKey)===plan.meal?.slot;
}

function mealIntent(d,intent,extra) {
  const {slot,name,grams}=intent;
  if (!cleanName(name)||!gram(grams)) return result('clarify');
  if (intent.intent==='meal') {
    if (!slots.has(slot)) return result('clarify');
    const period=d.meals.filter(m=>m.slot===slot);
    if (!extra) {
      const exact=period.filter(m=>m.items?.length===1&&m.items[0].name===name&&m.items[0].grams===grams);
      if(period.length===1&&exact.length===1&&exact[0].items.every(isItem)&&!exact[0].portionGrams&&!exact[0].cookedGrams&&!exact[0].dishes) return result('same',{id:exact[0].id,date:d.date,version:d.version,totals:summary(d)});
      if(period.length)return result('clarify');
    }
    // A distinct extra portion only makes sense as an addition if there
    // already is an actual. Do not bypass an unfulfilled meal plan.
    if(hasPendingMeal(d.tasks,slot)&&!period.length)return result('clarify');
    return {op:'add',input:{slot,items:[{name,grams}]}};
  }
  const hits=[];
  for(const m of d.meals) if(!slot || m.slot===slot) {
    m.items?.forEach((it,index)=>{if(it.name===name)hits.push({m,index});});
  }
  if (hits.length!==1) return result('clarify',{count:hits.length});
  const {m,index}=hits[0];
  return changePortion(d,m,index,grams);
}

function changePortion(d,m,index,grams){
  if (m.taskId!==undefined||m.dishes||m.nutrients||m.portionGrams!==undefined||m.cookedGrams!==undefined||
      !slots.has(m.slot)||!m.items.every(isItem)||m.items.length>35||
      (m.source!==undefined&&!['实测','标签','估算','照片估算'].includes(m.source))) return result('clarify');
  if (m.items[index].grams===grams) return result('same',{date:d.date,version:d.version,id:m.id,totals:summary(d)});
  // The batch endpoint preserves description and time on the server.
  const original={slot:m.slot,items:m.items.map(item),...(m.source?{source:m.source}:{})};
  const input=structuredClone(original);
  input.items[index].grams=grams;
  return {op:'change',id:m.id,input,original};
}

function readPortionFields(value,keys){
  requireValid(object(value)&&Object.getPrototypeOf(value)===Object.prototype&&
    Reflect.ownKeys(value).length===keys.length,'clarify');
  const fields={};
  for(const k of keys){
    const p=Object.getOwnPropertyDescriptor(value,k);
    requireValid(p?.enumerable&&'value' in p,'clarify');
    fields[k]=p.value;
  }
  return fields;
}
function frozenPortion(value){
  if(object(value)||Array.isArray(value)){
    for(const v of Object.values(value))frozenPortion(v);
    Object.freeze(value);
  }
  return value;
}
const four=lookup=>Object.fromEntries(macros.map(k=>[k,lookup(k)]));
const cents=n=>Math.round(n*100);
function portionSummary(d,edit){
  const old=d.meals.find(m=>m.id===edit.id);
  const amount=(m,k)=>Number.isFinite(m.totals?.[k])?m.totals[k]:null;
  const total=summary(d);
  const remaining=four(k=>{
    const v=d.nutrition?.remaining?.[k];
    return total[k]!==null&&Number.isFinite(v)&&Math.abs(v)<=1e7?v:null;
  });
  const meal=(m,values)=>({...structuredClone(m),totals:four(k=>values?.[k]??null)});
  const before={meal:meal(edit.original,old.totals),totals:total,remaining,completed:d.nutrition?.completed===true};
  const totals=four(k=>{
    const rows=d.meals.map(m=>amount(m===old?edit:m,k));
    if(rows.some(n=>n===null))return null;
    return rows.reduce((n,v)=>n+cents(v),0)/100;
  });
  const after={meal:meal(edit.input,edit.totals),totals,completed:false,remaining:four(k=>{
    if(totals[k]===null)return null;
    if(remaining[k]!==null)return (cents(remaining[k])+cents(total[k])-cents(totals[k]))/100;
    return null;
  })};
  const unknown=[before,after].some(x=>macros.some(k=>x.totals[k]===null||x.remaining[k]===null||x.meal.totals[k]===null));
  return {before,after,unknown,...(unknown?{notice:'缺少摄入或目标依据的项目显示未知。'}:{}),
    ...(old.source==='照片估算'?{syncNotice:'更正后若需同步，请重新核对接收设备和范围。'}:{})};
}

function command(d,edit,extra) {
  const {date,version}=d;
  const {id,input,op}=edit;
  if (op==='sleep') return ['log_day',{date,recovery:input}];
  if (op==='remove') return ['correct',{date,id,version,action:'撤销'}];
  if (op==='change') return ['update_meals',{date,version,updates:[{id,meal:input}]}];
  return ['log_day',{date,meals:[input],...(edit.taskId?{taskId:edit.taskId}:{}),...(extra?{occurrence:extra}:{})}];
}

// Tool responses may reorder object keys without changing any diary field.
function equal(a,b) {
  if(a===b)return true;
  if(!a||!b||typeof a!=='object'||typeof b!=='object'||Array.isArray(a)!==Array.isArray(b))return false;
  return Object.keys(a).length===Object.keys(b).length&&
    Object.keys(a).every(k=>Object.hasOwn(b,k)&&equal(a[k],b[k]));
}
const otherFields=['tasks','workouts','benchmarks','targets','reportedSessions'];
function unchangedOthers(before,after,edit,id) {
  const ignore=edit.op==='sleep'?undefined:id;
  const elsewhere=d=>d.meals.filter(m=>m.id!==ignore);
  if(!equal(elsewhere(before),elsewhere(after)))return false;
  const expectedValue=k=>{
    if(k!=='tasks'||!edit.taskId)return before[k];
    return before.tasks.map(t=>t.id===edit.taskId?{...t,status:edit.op==='remove'?'待办':'完成'}:t);
  };
  if(!otherFields.every(k=>equal(expectedValue(k),after[k])))return false;
  const expected={...before.recovery,...(edit.op==='sleep'?edit.input:{})};
  return Object.keys(expected).length===Object.keys(after.recovery).length&&
    Object.entries(expected).every(([key,value])=>equal(value,after.recovery[key]));
}

function confirmed(d,after,edit,ack) {
  const {op,input}=edit;
  const linked=op==='add'&&edit.taskId;
  if (ack&&(!Array.isArray(ack.ids)||ack.ids.length!==(linked?2:1)||!validId(ack.ids[0])||
      (linked&&ack.ids[1]!==linked)||
      (op==='sleep'&&ack.ids[0]!=='recovery')||(op==='remove'&&ack.ids[0]!==edit.id))) return null;
  if (op==='sleep') {
    return Object.entries(input).every(([k,v])=>after.recovery[k]===v) ? 'recovery' : null;
  }
  if(op==='remove') return !after.meals.some(m=>m.id===edit.id) ? edit.id : null;
  const rows=after.meals.filter(m=>op==='change'?m.id===edit.id:!d.meals.some(old=>old.id===m.id));
  if(rows.length!==1||!sameMeal(rows[0],input))return null;
  const row=rows[0];
  if(op==='add'&&edit.structured&&(!equal(row.description,input.description)||row.time!=null||
      row.dishes||row.nutrients||row.reviewSync||row.cookedGrams||row.portionGrams))return null;
  if(!Object.entries(edit.totals).every(([key,value])=>row.totals?.[key]===value))return null;
  if(op==='change'){
    const original=d.meals.find(m=>m.id===edit.id);
    if(!original||Object.hasOwn(row,'reviewSync')&&row.reviewSync!==false||
      !['description','time','taskId','dishes','nutrients','cookedGrams','portionGrams']
      .every(k=>equal(row[k],original[k])))return null;
  }
  if(ack&&(!Array.isArray(ack.ids)||!ack.ids.includes(rows[0].id)))return null;
  return rows[0].id;
}

export const sameSnapshot = (left,right) => left.date===right.date&&left.version===right.version&&
  ['meals','recovery','nutrition','training',...otherFields].every(k=>equal(left[k],right[k]));

// A two-day receipt is usable only if both complete views match. Verification
// includes unedited meals, tasks, training, source and all four balances.
export function matchesPortion(before,after,id,projection){
  const {totals,...input}=projection.meal;
  const edit={op:'change',id,input,totals};
  return before.date===after.date&&after.version===before.version+1&&
    confirmed(before,after,edit)===id&&unchangedOthers(before,after,edit,id)&&
    equal(before.training,after.training)&&after.nutrition?.completed===false&&
    equal(summary(after),projection.totals)&&macros.every(k=>
      (after.nutrition?.remaining?.[k]??null)===projection.remaining[k]);
}

export function createDiary(host,{projectDay}={}) {
  const receipts=new WeakMap(),extras=new WeakMap();
  const portions=new WeakMap();
  // The caller may already have chosen a row on another panel. Bind these
  // choices before the first preview, not just when the user eventually saves.
  let portionOwner;
  try{portionOwner=diarySession(host)}catch{/* Unavailable adapters cannot correct existing rows. */}
  async function withWrite(work,options){
    // The options belong to this invocation only. Do not retain approval in
    // the receipt, or carry it into a later retry or undo.
    const s=diarySession(options===undefined?host:{
      getAccess:host.getAccess,invoke:host.invoke,beforeWrite(){
        try{
          return readPortionFields(options,['confirm']).confirm===true&&
            (!host.beforeWrite||host.beforeWrite()===true);
        }catch{return false}
      }});
    if(writing.has(s.access))return result('conflict');
    writing.add(s.access);
    try{return await work(s)}
    finally{writing.delete(s.access)}
  }
  const safe = async fn => {try{return await fn()}catch(err){return result(maybe(err))}};
  function previousRead(s,d){
    const ref=mealReads.get(d);
    requireValid(ref&&ref.access===s.access&&ref.generation===s.generation,'authorization');
    ref.assertScope();
    return ref.today;
  }
  const bind = (status,info,state) => {
    const receipt=result(status,info);
    receipts.set(receipt,state);
    return receipt;
  };
  // The date of a deliberately backdated meal is not the day when the
  // user confirmed it. Only the latter determines when its handle expires.
  function expired(receipt,state){
    receipts.delete(receipt);
    return result('conflict',{date:state.date??state.before.date,
      notice:'已跨日，请按原日期重新读取并核对记录，再确认本次操作。'});
  }
  async function finish(s,state,ack,error) {
    const {before,edit}=state;
    const {date,version}=before;
    const pending=()=>bind('pending',{date},{...state,ack});
    let after;
    try { after=await s.day(date,{confirmMealAbsence:edit.op==='remove'}); }
    catch (err) { return ['authorization','conflict'].includes(maybe(err))?result(maybe(err)):pending(); }
    if(ack&&(typeof ack.duplicate!=='boolean'||Object.hasOwn(ack,'current')&&ack.current!==true))
      return result('conflict',{date});
    if(after.version===version) return pending();
    // A later change may have overwritten the proposed edit. Do not infer
    // success from a previous operation ID, an HTTP response or a stale view.
    if(after.version!==version+1||ack&&(ack.date!==date||ack.version!==after.version||
        ack.currentVersion!==undefined&&ack.currentVersion!==after.version))return result('conflict',{date});
    const id=confirmed(before,after,edit,ack);
    if(!unchangedOthers(before,after,edit,id))return result('conflict',{date});
    if(!id)return result('conflict',{date});
    const status=error||ack?.duplicate?'recovered':'saved';
    const info={date,version:after.version,id,totals:summary(after),...(edit.taskId?{taskId:edit.taskId}:{})};
    if(projectDay){
      // Reuse this verified snapshot. A second history read could return a
      // newer day or fail after the edit is already fully acknowledged.
      try{
        info.chart=projectDay(after);
        if(!equal(info.totals,info.chart.actual))return result('conflict',{date});
      }catch{return result('conflict',{date})}
    }
    if(edit.projection){
      const projected=edit.projection.after;
      if(!equal(info.totals,projected.totals)||after.nutrition?.completed===true||
          macros.some(k=>projected.remaining[k]!==null&&after.nutrition?.remaining?.[k]!==projected.remaining[k]))
        return result('conflict',{date});
      Object.assign(info,edit.projection);
    }
    if(ack?.duplicate===false&&['add','change'].includes(edit.op)){
      // Keep only the affected meal with this in-memory receipt. Never send
      // its description, time or extra metadata back as part of an undo.
      return bind(status,info,{access:s.access,generation:s.generation,today:state.today,date,version:after.version,id,edit,
        savedMeal:after.meals.find(m=>m.id===id)});
    }
    return result(status,info);
  }
  async function commit(s,state) {
    const [name,args]=state.request;
    if(name==='log_day'&&('version' in args&&!s.hasLogVersion()||args.taskId&&!s.hasMealTaskLog()))
      return result('unsupported');
    s.allow(name,true);
    let ack;
    try {ack=await s.call(name,args,true);}
    catch(err) {
      if(['authorization','unsupported','rejected','conflict'].includes(maybe(err)))return result(maybe(err));
      return finish(s,state,null,true);
    }
    return finish(s,state,ack,false);
  }
  async function estimateItems(s,edit){
      const estimation=await s.call('estimate_meal',{items:edit.input.items});
      if (!Number.isFinite(estimation.totals?.kcal)||
          !nutrients.every(k=>!Object.hasOwn(estimation.totals,k)||nutrient(estimation.totals[k]))||
          !sameItems(estimation.items,edit.input.items)||
          !estimation.items.every(x=>isItem(x)&&Number.isSafeInteger(x.foodId))) throw new DiaryIssue('clarify');
      for(const k of nutrients){
        const amounts=estimation.items.map(m=>m[k]);
        if(amounts.every(Number.isFinite))requireValid(amounts.every(nutrient)&&Number.isFinite(estimation.totals[k])&&
          Math.abs(amounts.reduce((a,b)=>a+b,0)-estimation.totals[k])<=(amounts.length+1)*.005+.00001,'conflict');
      }
      edit.totals=Object.fromEntries(nutrients.filter(k=>Number.isFinite(estimation.totals[k]))
        .map(k=>[k,estimation.totals[k]]));
      edit.input.items=estimation.items.map(item);
      if(edit.structured){
        const expected=mealValues(edit.input.items);
        requireValid(macros.every(k=>edit.totals[k]===expected[k]),'conflict');
      }
  }
  async function prepare(s,d,edit,extra) {
    if(edit.status)return edit;
    if(['change','add'].includes(edit.op)&&hasDailyMealTotal(d))return checkMeals(d);
    if(['change','add'].includes(edit.op)) {
      s.allow(edit.op==='change'?'update_meals':'log_day',true);
      await estimateItems(s,edit);
      if(edit.projection&&!equal(edit.projection,portionSummary(d,edit)))return result('conflict',{date:d.date});
    }
    const request=command(d,edit,extra);
    if(request[0]==='log_day'&&s.hasLogVersion())request[1].version=d.version;
    s.allow(request[0],true);
    // Older log_day tools lack an expected version. Keep this read next
    // to the write and verify the receipt, including the resulting row IDs.
    if(request[0]==='log_day'||request[0]==='update_meals') {
      const last=await s.day(d.date,{confirmMealAbsence:edit.op==='add'});
      if(!sameSnapshot(last,d))return result('conflict');
    }
    return commit(s,{access:s.access,generation:s.generation,today:s.connectedDay,before:d,edit,request});
  }
  // A structured serving carries only catalogue numbers, weights and reviewed
  // preparation labels. Free text from the original meal is never forwarded.
  const serving=(value,options,snapshot)=>safe(async()=>{
    requireValid(portionOwner,'authorization');
    portionOwner.assertScope();
    const q=readPortionFields(value,['today','date','version','slot','parts','taskId','again']);
    requireValid(readPortionFields(options,['confirm']).confirm===true&&validDate(q.today)&&validDate(q.date)&&
      q.date<=q.today&&validVersion(q.version)&&slots.has(q.slot)&&Array.isArray(q.parts)&&
      q.parts.length>=1&&q.parts.length<=35&&(!q.taskId||validId(q.taskId))&&(!q.again||validId(q.again)),'clarify');
    const items=[],labels=[];
    for(const raw of q.parts){
      const {foodId,grams,basis}=readPortionFields(raw,['foodId','grams','basis']);
      const ref=reference(foodId);
      requireValid(ref&&isItem({foodId,grams,name:ref.name})&&!items.some(it=>it.foodId===foodId)&&
        [ref.weight,'参考分量'].includes(basis),'clarify');
      items.push({foodId,name:ref.name,grams});
      if(basis!=='参考分量')labels.push(ref.name+'（'+basis+'）');
    }
    const description=labels.join('、');
    requireValid(description.length<=300,'clarify');
    return withWrite(async s=>{
      requireValid(await s.connect()===q.today,'conflict');
      portionOwner.assertScope();
      const d=snapshot;
      requireValid(previousRead(s,d)===q.today&&d.date===q.date&&d.version===q.version,'conflict');
      const existing=d.meals.filter(m=>m.slot===q.slot);
      const open=d.tasks.filter(t=>t.status==='待办'&&t.meal?.slot===q.slot);
      if(q.taskId)requireValid(!existing.length&&open.some(t=>t.id===q.taskId)&&s.hasMealTaskLog(),'conflict');
      else requireValid(!hasPendingMeal(d.tasks,q.slot),'conflict');
      const input={slot:q.slot,items,...(description?{description}:{})};
      if(q.again){
        const prior=existing.find(m=>m.id===q.again);
        requireValid(prior&&sameItems(prior.items,items)&&!prior.cookedGrams&&!prior.portionGrams&&
          !prior.dishes&&!prior.nutrients&&(!prior.source||['估算','照片估算','实测'].includes(prior.source)),'conflict');
        if(prior.source)input.source=prior.source==='实测'?'估算':prior.source;
      }else requireValid(!existing.length,'conflict');
      return prepare(s,d,{op:'add',input,structured:true,taskId:q.taskId},q.again?crypto.randomUUID():undefined);
    },options);
  });
  // Preview by slot + 1-based meal number. The public preview contains no
  // original descriptions, notes, device references or task identifiers.
  const correctPortion=(value,options,snapshot)=>safe(async()=>{
    requireValid(portionOwner,'authorization');
    portionOwner.assertScope();
    if(options===undefined){
      const q=readPortionFields(value,['date','version','slot','mealNumber','foodId','grams','confirm']);
      requireValid(q.confirm===false&&validDate(q.date)&&validVersion(q.version)&&q.version>0&&slots.has(q.slot)&&
        Number.isSafeInteger(q.mealNumber)&&q.mealNumber>=1&&Number.isSafeInteger(q.foodId)&&q.foodId>0&&gram(q.grams),'clarify');
      const s=diarySession(host),today=snapshot?previousRead(s,snapshot):await s.connect();
      requireValid(q.date<=today,'clarify');
      const d=snapshot??await s.day(q.date);
      requireValid(d.date===q.date&&d.version===q.version,'conflict');
      if(hasDailyMealTotal(d))return checkMeals(d);
      const m=d.meals.filter(m=>m.slot===q.slot)[q.mealNumber-1];
      requireValid(Array.isArray(m?.items),'clarify');
      const matches=m.items.filter(it=>it.foodId===q.foodId);
      requireValid(matches.length===1,'clarify');
      const edit=changePortion(d,m,m.items.indexOf(matches[0]),q.grams);
      if(edit.status)return edit;
      await estimateItems(s,edit);
      const projection=frozenPortion(portionSummary(d,edit));
      let writable=true;
      try{s.allow('update_meals',true)}catch{writable=false}
      portionOwner.assertScope();
      const view=result('preview',{date:d.date,version:d.version,mealNumber:q.mealNumber,...projection,writable});
      portions.set(view,{today,d,edit:{...edit,projection},writable});
      return view;
    }
    requireValid(readPortionFields(options,['confirm']).confirm===true,'clarify');
    return withWrite(async s=>{
      const state=portions.get(value);
      requireValid(state,'clarify');
      portions.delete(value);
      requireValid(state.writable,'authorization');
      s.allow('update_meals',true);
      requireValid(await s.connect()===state.today,'conflict');
      portionOwner.assertScope();
      // Only forward the already displayed catalogue values to the calculator.
      // prepare revalidates the entire original day immediately before writing.
      return prepare(s,state.d,state.edit);
    },options);
  });
  function extra() {
    const event=Object.freeze({});
    const access=host.getAccess();
    extras.set(event,{access,generation:access?.generation,id:crypto.randomUUID()});
    return event;
  }
  const said = (text,opts={}) => safe(async()=>{
    const intent=classify(text);
    if(!intent.direct)return result('handoff',{intent:intent.intent});
    return withWrite(async s=>{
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
      if(hasDailyMealTotal(d))return checkMeals(d);
      return prepare(s,d,mealIntent(d,intent,event?.id),event?.id);
    });
  });
  const undo = (receipt,options) => safe(()=>withWrite(async s=>{
    const state=receipts.get(receipt);
    if(!state||receipt.status!=='saved'||!state.id)return result('clarify');
    requireValid(s.access===state.access&&s.generation===state.generation,'authorization');
    if(await s.connect()!==state.today)return expired(receipt,state);
    const d=await s.day(state.date);
    const m=d.meals.find(x=>x.id===state.id);
    if (receipts.get(receipt)!==state||d.version!==state.version||!equal(m,state.savedMeal))return result('conflict');
    s.allow(state.edit.op==='add'?'correct':'update_meals',true);
    receipts.delete(receipt);
    const edit=state.edit.op==='add'?{op:'remove',id:m.id,taskId:state.edit.taskId}:
      {op:'change',id:m.id,input:state.edit.original,original:state.edit.input};
    return prepare(s,d,edit);
  },options));
  const retry = (receipt,options) => safe(()=>withWrite(async s=>{
    const state=receipts.get(receipt);
    if(!state||receipt.status!=='pending')return result('clarify');
    requireValid(s.access===state.access&&s.generation===state.generation,'authorization');
    if(await s.connect()!==state.today)return expired(receipt,state);
    const d=await s.day(state.before.date,{confirmMealAbsence:state.edit.op==='add'});
    if(receipts.get(receipt)!==state)return result('clarify');
    s.allow(state.request[0],true);
    receipts.delete(receipt);
    if(d.version!==state.before.version||state.ack)return finish(s,state,state.ack,true);
    if(!sameSnapshot(d,state.before))return result('conflict');
    if(state.edit.projection)return prepare(s,d,structuredClone(state.edit));
    return commit(s,state);
  },options));
  return {said,undo,retry,extra,correctPortion,serving};
}
