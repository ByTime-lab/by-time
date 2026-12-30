// Host adapter for *structured* observations. Pass only facts the user
// allowed in this private diary. No file, prompt, caption or arbitrary notes.
import {createDiary, diarySession, issueCode, result, validDate, writing, hasPendingMeal, hasPendingTraining,
  hasDailyMealTotal, dailyTotalNotice} from './diary-client.mjs';
import {checkMove, trainingIssue, foodName, verifyTotals} from './diary-training.mjs';
import foods from '../../data/foods.json' with {type:'json'};
import {reference} from './diary-food.mjs';
import exercises from '../../data/exercises.json' with {type:'json'};

const VIDEO='动作视频', PHOTO='餐食照片', TEXT='训练内容';
const RECORD='确认记入', KEEP='仅留分析', REMOVE='删除分析';
const SAVE='save_analysis', RESOLVE='resolve_analysis';
const kinds=[VIDEO,PHOTO,TEXT];
const slots=['早餐','午餐','晚餐','加餐','其他'];
const catalogue=new Map(foods.map(([id,name])=>[name,id]));
const movements=new Map(exercises.map(row=>[row[1],row]));
const max={kcal:30000,protein:2000,carbs:5000,fat:2000,fiber:1000};
const macros=Object.keys(max);
const phaseLabels=['准备','下放','最低点','停顿','推起','起身','结束','遮挡'];
const facts=['准备就绪','开始下放','到达最低点','可见停顿','开始推起','开始起身','结束动作','画面遮挡',
  '轨迹向前偏移','轨迹向后偏移','左右高度不同','拍摄不完整','起点不清','结束点不清','用户手动标记'];
const cues=['核对下放节奏','核对下次停顿','核对推起轨迹','核对左右高度','核对起身节奏','调整拍摄角度','保留完整动作'];
const bases=['称重','用户称重','实际称重','用户提供','营养标签','包装标签','用户确认估值','价格换算',
  '食堂价格换算','熟重','生重','按出锅重分餐','目测','照片估算','按份估算','配方参考','用油未知','未称重','份量待核对',
  '食物库换算','用户确认无额外用油','按盛出量折算','已是实吃量','成品分量'];
const portionLabels={weighed:'实称',user:'用户估计',image:'图像估算'};
const rounded=n=>Math.round(n*100)/100;
const number=(n,lo,hi)=>Number.isFinite(n)&&n>=lo&&n<=hi&&rounded(n)===n;
const integer=(n,lo,hi)=>Number.isSafeInteger(n)&&n>=lo&&n<=hi;
const dateOK=d=>validDate(d)&&d>='1900-01-01';
const shift=(d,n)=>new Date(Date.parse(d)+n*86400000).toISOString().slice(0,10);
// Accept only the opaque review IDs actually minted by this host. Schema
// validators alone would also accept a pasted credential as a page cursor.
const id=v=>typeof v==='string'&&/^[a-f0-9]{16}$/.test(v);
// A delayed page from another window must not bring an old confirmation
// back to life. Remember only the highest observed day version per grant.
const versionsSeen=new WeakMap();
function current(s,date,version){
  let scope=versionsSeen.get(s.access);
  if(!scope||scope.generation!==s.generation){
    scope={generation:s.generation,days:new Map()};
    versionsSeen.set(s.access,scope);
  }
  verify((scope.days.get(date)??0)<=version);
  scope.days.set(date,version);
}
const object=v=>v!==null&&typeof v==='object'&&Object.getPrototypeOf(v)===Object.prototype;
const fields=(v,keys)=>object(v)&&Object.keys(v).every(k=>keys.includes(k)&&v[k]!==undefined);
const array=(v,lo,hi)=>Array.isArray(v)&&integer(v.length,lo,hi)&&
  Reflect.ownKeys(v).length===v.length+1&&Array.from(v.keys()).every(i=>Object.getOwnPropertyDescriptor(v,i)?.value!==undefined);
const pick=(v,keys)=>Object.fromEntries(keys.filter(k=>Object.hasOwn(v,k)).map(k=>[k,v[k]]));
const equal=(a,b)=>a===b||Array.isArray(a)&&Array.isArray(b)&&a.length===b.length&&a.every((v,i)=>equal(v,b[i]))||
  object(a)&&object(b)&&Object.keys(a).length===Object.keys(b).length&&Object.keys(a).every(k=>Object.hasOwn(b,k)&&equal(a[k],b[k]));
const issues=new WeakMap();
const problem=error=>issues.get(error)??trainingIssue(error)??issueCode(error);
function check(value,code='clarify'){
  if(value)return;
  const error=new Error();
  issues.set(error,code);
  throw error;
}
function verify(value){check(value,'conflict')}
function freeze(v){
  if(v&&typeof v==='object'){for(const item of Object.values(v))freeze(item);Object.freeze(v)}
  return v;
}
const safe=async fn=>{try{return await fn()}catch(e){return result(problem(e))}};

// Materialise data properties once, without invoking getters or toJSON.
// The model may supply JSON-like data, never executable objects or blobs.
function data(input,depth=0,budget={fields:4096}){
  check(--budget.fields>=0&&(typeof input!=='string'||input.length<=120));
  if(['string','boolean','number'].includes(typeof input))return input;
  const list=Array.isArray(input);
  check(depth<7&&(list?Object.getPrototypeOf(input)===Array.prototype:object(input)));
  const entries=Reflect.ownKeys(input),out=list?[]:{};
  check(entries.length<=64);
  for(const k of entries){
    const d=Object.getOwnPropertyDescriptor(input,k);
    if(list&&k==='length'){check(d.value===entries.length-1);continue}
    check(typeof k==='string'&&d.enumerable&&Object.hasOwn(d,'value')&&k!=='__proto__'&&
      (!list||k===String(out.length)));
    out[k]=data(d.value,depth+1,budget);
  }
  return out;
}

// All strings that leave this process come from the public catalogues,
// closed vocabularies or these formatters, never the caller's narrative.
function reported(v){
  check(fields(v,['kg','sets','reps','rpe','pauseGoalSeconds','pausePlanned','pauseResult','nextCue'])&&
    Object.keys(v).length);
  const parts=[];
  for(const [key,unit,ok] of [['kg','公斤',number(v.kg,0,1200)],['sets','组',integer(v.sets,1,100)],
      ['reps','次每组',integer(v.reps,1,500)],['rpe','级主观强度',number(v.rpe,1,10)]]){
    if(key in v){check(ok);parts.push(v[key]+unit)}
  }
  if('pauseGoalSeconds' in v){
    check(number(v.pauseGoalSeconds,.1,30)&&!('pausePlanned' in v));
    parts.push('计划停顿'+v.pauseGoalSeconds+'秒');
  }else if('pausePlanned' in v){
    check(v.pausePlanned===true);
    parts.push('计划停顿');
  }
  if('pauseResult' in v){
    check((v.pauseGoalSeconds||v.pausePlanned)&&['做到了','没做到','没拍清'].includes(v.pauseResult));
    parts.push('实际'+v.pauseResult);
  }
  if('nextCue' in v)check(v.nextCue===true&&v.pauseGoalSeconds);
  return '用户自述，'+parts.join('，');
}
const pauseCue=seconds=>'下次平板卧推前提醒我，最低点停顿'+seconds+'秒。';
function parseReported(text){
  if(typeof text!=='string'||text.length>80)return;
  const data={};
  for(const part of text.split('，').slice(1)){
    if(part==='计划停顿'){data.pausePlanned=true;continue}
    const goal=part.match(/^计划停顿(\d{1,2}(?:\.\d{1,2})?)秒$/);
    if(goal){data.pauseGoalSeconds=Number(goal[1]);continue}
    if(/^实际(做到了|没做到|没拍清)$/.test(part)){data.pauseResult=part.slice(2);continue}
    const hit=part.match(/^(\d{1,4}(?:\.\d{1,2})?)(公斤|组|次每组|级主观强度)$/);
    if(!hit)return;
    const key={公斤:'kg',组:'sets',次每组:'reps',级主观强度:'rpe'}[hit[2]];
    data[key]=Number(hit[1]);
  }
  if(Object.keys(data).length&&reported(data)===text)return data;
}
const timings=reps=>reps.map((r,i)=>({rep:i+1,...pick(r,['start','bottom','rise','end']),
  down:rounded(r.bottom-r.start),bottomToEnd:rounded(r.end-r.bottom),
  hold:r.rise===undefined?null:rounded(r.rise-r.bottom),up:r.rise===undefined?null:rounded(r.end-r.rise)}));
function video(a,manual){
  check(fields(a,['kind','name','duration','sampleSeconds','view','reps','marks','context'])&&
    movements.has(a.name)&&['侧面','斜侧面','正面','背面','斜前方','斜后方','侧后方','不确定'].includes(a.view)&&
    number(a.duration,.01,7200)&&Number.isFinite(a.sampleSeconds)&&a.sampleSeconds>0&&
    a.sampleSeconds<=Math.min(a.duration,10)&&array(a.reps,0,40)&&array(a.marks,1,16));
  const within=t=>number(t,0,a.duration);
  let last=0;
  const reps=a.reps.map(r=>{
    check(fields(r,['start','bottom','end','rise'])&&Object.values(r).every(within));
    const rise=r.rise??r.bottom;
    check(last<=r.start&&r.start<r.bottom&&r.bottom<=rise&&rise<r.end);
    last=r.end;
    return pick(r,['start','bottom','rise','end']);
  });
  last=0;
  const marks=a.marks.map(m=>{
    check(fields(m,['at','label','observation','cue'])&&within(m.at)&&m.at>=last&&phaseLabels.includes(m.label));
    last=m.at;
    const observation=manual?'用户手动标记':m.observation;
    check(facts.includes(observation)&&(manual?m.observation===undefined||m.observation===observation:
      observation!=='用户手动标记'));
    check(!('cue' in m)||cues.includes(m.cue));
    return {at:m.at,label:m.label,observation,...pick(m,['cue'])};
  });
  const limits='推起起点不明时仅列最低点至结束，可能含停留。未据此判定重量、强度、接触或伤病。';
  const context='context' in a?{context:reported(a.context)}:{};
  if(a.context?.nextCue)check(a.name==='平板卧推');
  return {analysis:{kind:VIDEO,...pick(a,['name','duration','sampleSeconds','view']),reps,marks,
      ...context},
    ...(a.context?.nextCue?{tip:pauseCue(a.context.pauseGoalSeconds)}:{}),
    summary:(manual?'手动标记':'画面可见')+a.name+'，'+(reps.length?'完整动作 '+reps.length+' 次。':'没有可核对的完整动作。'),limits,
    details:{visibleReps:reps.length,timings:timings(reps),manual,...(a.context?{reported:{...a.context}}:{})},state:'仅分析'};
}
function identify(item){
  const key='foodId' in item?item.foodId:catalogue.get(item.name);
  check(integer(key,1,2147483647)&&typeof item.name==='string'&&foodName(key)===item.name);
  return {name:item.name,foodId:key};
}
function food(item){
  check(fields(item,['name','foodId','grams'])&&number(item.grams,.01,10000));
  return {...identify(item),grams:item.grams};
}
function values(v,full=true){
  check(fields(v,macros)&&'kcal' in v&&Object.keys(v).every(k=>number(v[k],0,max[k]))&&
    (!full||macros.slice(0,4).every(k=>k in v)));
  return pick(v,macros);
}
// Same constrained largest remainders as backend/meal_photo_estimate.py.
// Work in hundredths of a gram. Products are at most 10^12, exactly
// representable as integers. Only unweighed portions can absorb a difference.
const centigrams=grams=>Math.round(grams*100);
function distribute(items,netGrams,weighedItems){
  const fixed=new Set(weighedItems);
  check(items.every(item=>item.grams>=.1));
  const weights=items.map(item=>centigrams(item.grams));
  const amounts=[...weights];
  let free=[],left=centigrams(netGrams);
  for(const [i,weight] of weights.entries()){
    if(fixed.has(i+1))left-=weight;
    else free.push(i);
  }
  check(free.length?left>=10*free.length:left===0);
  while(free.length){
    const sum=free.reduce((n,i)=>n+weights[i],0);
    const small=free.filter(i=>weights[i]*left<10*sum);
    if(small.length){
      for(const i of small)amounts[i]=10;
      left-=10*small.length;
      free=free.filter(i=>!small.includes(i));
      continue;
    }
    const remainder=[];
    let extra=left;
    for(const i of free){
      const product=weights[i]*left;
      amounts[i]=Math.floor(product/sum);
      extra-=amounts[i];
      remainder.push({i,value:product%sum});
    }
    remainder.sort((a,b)=>b.value-a.value||a.i-b.i);
    for(const {i} of remainder.slice(0,extra))amounts[i]++;
    break;
  }
  return items.map((item,i)=>({...item,grams:amounts[i]/100}));
}
// The existing analysis protocol accepts basis labels but not arbitrary
// per-item metadata. Encode only a closed set of labels and item ordinals.
function portionOrigins(a){
  const labels=a.basis.filter(label=>!bases.includes(label));
  if(!labels.length)return;
  const items=a.dish?.items;
  check(array(items,1,35)&&labels.length<=3&&!a.dish.cookedGrams&&a.basis.includes('食物库换算'));
  const types=new Set(),origins=Array(items.length).fill(null);
  for(const label of labels){
    const match=typeof label==='string'&&label.match(/^第([1-9]\d?(?:、[1-9]\d?){0,34})项(实称|用户估计|图像估算)$/u);
    check(match&&!types.has(match[2]));
    types.add(match[2]);
    let last=0;
    for(const value of match[1].split('、')){
      const n=Number(value);
      check(n>last&&n<=items.length&&origins[n-1]===null);
      origins[n-1]=match[2];last=n;
    }
  }
  check(origins.every(Boolean)&&(!('netGrams' in a)||origins.every((v,i)=>
    (v==='实称')===Boolean(a.weighedItems?.includes(i+1)))));
  return origins;
}
function photo(a){
  const d=a.dish;
  check(fields(a,['kind','dish','basis','netGrams','weighedItems'])&&array(a.basis,1,12)&&
    new Set(a.basis).size===a.basis.length&&fields(d,['slot','time','description','items','cookedGrams','portionGrams','nutrients'])&&
    slots.includes(d.slot)&&(!('time' in d)||typeof d.time==='string'&&/^(?:[01]\d|2[0-3]):[0-5]\d$/.test(d.time))&&
    (!('description' in d)||catalogue.has(d.description))&&!('items' in d&&'nutrients' in d));
  const dish=pick(d,['slot','time','description']);
  const basis=[...a.basis];
  const origins=portionOrigins(a);
  const net='netGrams' in a,pot='cookedGrams' in d;
  if(net)check(number(a.netGrams,.1,10000)&&('items' in d||'nutrients' in d)&&
    (!basis.includes('生重')||pot));
  if('weighedItems' in a)check(net&&!pot&&array(d.items,1,35)&&array(a.weighedItems,1,d.items.length)&&
    a.weighedItems.every(i=>integer(i,1,d.items.length))&&new Set(a.weighedItems).size===a.weighedItems.length);
  check(!(basis.includes('生重')&&basis.includes('熟重'))&&
    !(basis.includes('未称重')&&basis.some(b=>['称重','用户称重','实际称重'].includes(b)))&&
    (!basis.includes('按出锅重分餐')||'portionGrams' in d||pot&&net));
  if('items' in d){
    check(array(d.items,1,35));
    dish.items=d.items.map(food);
    for(const [i,item] of dish.items.entries()){
      const ref=reference(item.foodId);
      if(net&&!pot||origins?.[i]==='图像估算')check(!['生重','干重'].includes(ref.weight));
      if(ref.oil)check(origins?.[i]!=='图像估算'&&!basis.some(label=>
        ['用油未知','用户确认无额外用油'].includes(label)));
    }
    if(pot||'portionGrams' in d){
      // Whole-pot weights are raw ingredients. estimate_meal applies this
      // factor once, so do not scale them to the plated weight as well.
      const portionGrams=net?a.netGrams:d.portionGrams;
      check(number(d.cookedGrams,.01,50000)&&number(portionGrams,.01,d.cookedGrams)&&
        (!('portionGrams' in d)||d.portionGrams===portionGrams));
      Object.assign(dish,{cookedGrams:d.cookedGrams,portionGrams});
    }else if(net)dish.items=distribute(dish.items,a.netGrams,a.weighedItems);
  }else{
    check(dish.description&&!('cookedGrams' in d)&&!('portionGrams' in d));
    if('nutrients' in d){
      check(basis.some(b=>['营养标签','包装标签','用户确认估值'].includes(b)));
      dish.nutrients=values(d.nutrients,false);
    }
  }
  const missing=dish.items?[]:dish.nutrients?macros.slice(0,4).filter(k=>!(k in dish.nutrients)):['grams'];
  if(basis.includes('份量待核对')&&!missing.includes('grams'))missing.push('grams');
  const unknownOil=basis.includes('用油未知');
  const details={missing,unknownOil};
  if(origins)Object.assign(details,{portionOrigins:origins,nutritionBasis:'食物库换算',
    portionDisplay:origins.map((label,i)=>label==='实称'?dish.items[i].grams+' 克':
      dish.items[i].grams<1?'不足 1 克':'约 '+Math.round(dish.items[i].grams)+' 克')});
  if(net){
    details.netGrams=a.netGrams;
    if(dish.items)details.portions=dish.items.map(item=>item.grams);
  }
  const note=!net?'':pot?'食材重量为整锅原料，营养只计实吃部分。':
    dish.nutrients?'营养值按实吃份量合计。':'';
  return {analysis:{kind:PHOTO,dish,basis,...pick(a,['netGrams','weighedItems'])},state:'待确认',details,
    summary:d.slot+'餐图，'+(net?'实吃 '+a.netGrams+' 克，':'')+(dish.items?dish.items.length+' 项食物。':dish.description+'。'),
    limits:note+(missing.length?'份量或营养值待补，暂不记入摄入。':unknownOil?
      '用油量未知，仅按已列食材估算。请核对实际用油。':'营养为估算，需核对份量、配料和用油。')};
}
const moveFields=['name','sets','completedSets','reps','kg','rpe','rpeMax','rir','restSeconds','phase',
  'seconds','distanceM','perSide','pain','failed'];
function training(a){
  check(fields(a,['kind','moves','status'])&&['已训练','计划','待核实'].includes(a.status)&&array(a.moves,1,30));
  const actual=a.status==='已训练';
  const moves=a.moves.map(w=>{
    check(fields(w,moveFields));
    const m=checkMove(w,!actual);
    if(actual)m.phase??='正式';
    return pick(m,moveFields);
  });
  const missingLoad=moves.some(m=>{
    const info=movements.get(m.name);
    return m.kg===undefined&&m.reps&&info[2]==='力量'&&info[3]!=='徒手'&&!m.failed;
  });
  const volumeKg=actual?rounded(moves.reduce((total,m)=>total+(m.phase==='正式'?
    rounded(m.completedSets*(m.reps??0)*(m.kg??0)*(m.perSide?2:1)):0),0)):null;
  return {analysis:{kind:TEXT,status:a.status,moves},state:actual?'待确认':'仅分析',
    details:{missing:missingLoad?['kg']:[],volumeKg:missingLoad?null:volumeKg},
    summary:a.status+'，共 '+moves.length+' 项。',limits:actual?'按本人报告整理，确认后才计入训练量。':'尚未确认实绩，不计入训练量。'};
}
function shape(q){
  check(fields(q,['date','observed','manual','analysis'])&&(!('date' in q)||dateOK(q.date))&&object(q.analysis));
  const a=q.analysis;
  if(a.kind===TEXT){
    check(!('observed' in q)&&!('manual' in q));
    return training(a);
  }
  if(a.kind===VIDEO&&q.manual===true&&!('observed' in q))return video(a,true);
  check(q.observed===true&&!('manual' in q));
  if(a.kind===PHOTO)return photo(a);
  check(a.kind===VIDEO);
  return video(a,false);
}
function brief(p){
  return {analysis:p.analysis,summary:p.summary,limits:p.limits,...pick(p,['tip']),...p.details};
}
// Preserve tool precision for comparison and the ledger. The review itself
// labels oil and portion uncertainty and offers a less precise display.
function estimateDisplay(p,totals){
  if(!totals||p.analysis.kind!==PHOTO||!p.analysis.basis.some(b=>
    ['目测','照片估算','按份估算','未称重','用油未知','用户确认估值','份量待核对'].includes(b)||/项(?:图像估算|用户估计)$/.test(b)))return {};
  const units={kcal:'千卡',protein:'克',carbs:'克',fat:'克',fiber:'克'};
  const displayEstimate={};
  for(const [key,n] of Object.entries(totals)){
    const step=key==='kcal'?10:1;
    displayEstimate[key]=n>0&&n<step?'不足 '+step+' '+units[key]:'约 '+Math.round(n/step)*step+' '+units[key];
  }
  return {displayEstimate};
}
// Pure local projection: nothing here can write, read a diary, or see media.
export function previewAnalysis(input){
  try{const q=data(input);return freeze(result('preview',{...pick(q,['date']),...brief(shape(q))}))}
  catch(e){return result(problem(e))}
}

// Compare a proportional portion change across unweighed dishes. With a
// measured plate total, more of one food means less of the remaining foods.
// This is a deterministic question order, not an error/confidence estimate.
function portionQuestion(items,origins,hasTotal){
  const free=items.map((item,i)=>({...item,i})).filter(it=>origins[it.i]!=='实称');
  if(!free.length||hasTotal&&free.length===1)return;
  const score=(item,nutrient)=>{
    const own=reference(item.foodId).nutrition[nutrient];
    if(!hasTotal)return own*item.grams;
    const others=free.filter(m=>m.i!==item.i);
    const mean=others.reduce((n,m)=>n+m.grams*reference(m.foodId).nutrition[nutrient],0)/
      others.reduce((n,m)=>n+m.grams,0);
    return Math.abs(own-mean)*item.grams;
  };
  const best=free.map(it=>({...it,energy:score(it,'kcal'),protein:score(it,'protein')}))
    .sort((a,b)=>b.energy-a.energy||b.protein-a.protein||a.i-b.i)[0];
  if(!(best.energy||best.protein))return;
  return {itemNumber:best.i+1,name:best.name,question:'能核对一下'+best.name+'实际吃了多少克吗？'};
}

// Local-only preflight, separate from the wire protocol. A fraction is a
// transformation of a served amount, never of a measured consumption total.
export function preparePhotoPortions(input){
  const clarify=guidance=>result('clarify',{guidance});
  try{
    const q=data(input);
    check(fields(q,['date','observed','slot','time','netGrams','photoScope','items','oil'])&&q.observed===true&&
      slots.includes(q.slot)&&array(q.items,1,35)&&(!('netGrams' in q)||number(q.netGrams,.1,10000))&&
      (!('oil' in q)||['none','unknown'].includes(q.oil)));
    const scope=q.photoScope;
    if(!['served','eaten'].includes(scope))return clarify('照片里是刚盛出的分量，还是实际吃下的分量？');
    const groups={weighed:[],user:[],image:[]};
    const items=[];
    let hasOil=false;
    for(const [i,raw] of q.items.entries()){
      check(fields(raw,['name','foodId','grams','portionBasis','eatenPercent'])&&
        typeof raw.portionBasis==='string'&&Object.hasOwn(groups,raw.portionBasis));
      const food=identify(raw),basis=raw.portionBasis;
      const ref=reference(food.foodId);
      if(['生重','干重'].includes(ref.weight)&&('netGrams' in q||basis==='image'))
        return clarify('请核对生熟重量。原料生重或干重不能直接按成品分配。');
      hasOil||=ref.oil;
      if(ref.oil&&basis==='image')return clarify('照片看不出用油克数。请移除该项并标注用油未知，或填写自己核对的用量。');
      check(number(raw.grams,.1,10000));
      if(basis==='image'&&!Number.isInteger(raw.grams))return clarify('目测请填写大致克数。确实称过的分量可单独固定。');
      let amount=centigrams(raw.grams);
      if('eatenPercent' in raw){
        if(basis==='weighed')return clarify('单独实称的实吃克数已固定，请去掉这项的食用比例。');
        check(number(raw.eatenPercent,.01,100));
        if(scope==='served')amount=Math.floor((amount*centigrams(raw.eatenPercent)+5000)/10000);
        if(amount<10)return clarify('折算后不足 0.1 克，请核对比例或移除未吃的项目。');
      }
      items.push({...food,grams:amount/100});
      groups[basis].push(i+1);
    }
    if(hasOil&&q.oil)return clarify('用油已有克数，请核对用油标注。');
    const hasTotal='netGrams' in q,locked=groups.weighed;
    const fixed=locked.reduce((n,i)=>n+centigrams(items[i-1].grams),0),free=items.length-locked.length;
    if(hasTotal){
      const rest=centigrams(q.netGrams)-fixed;
      if(rest<free*10||!free&&rest!==0)
        return clarify('单独实称合计 '+fixed/100+' 克，整餐实吃 '+q.netGrams+' 克。请核对总重、固定项或漏记的菜品。');
    }else if(items.reduce((n,m)=>n+centigrams(m.grams),0)>1000000){
      return clarify('整餐超过 10000 克，请核对分量。');
    }
    const basis=['食物库换算','成品分量',scope==='served'?'按盛出量折算':'已是实吃量'];
    if(!hasOil)basis.push(q.oil==='none'?'用户确认无额外用油':'用油未知');
    for(const [key,positions] of Object.entries(groups))if(positions.length)
      basis.push('第'+positions.join('、')+'项'+portionLabels[key]);
    const staged={...pick(q,['observed','date']),analysis:{kind:PHOTO,basis,dish:{...pick(q,['slot','time']),items},
      ...pick(q,['netGrams']),...(hasTotal&&locked.length?{weighedItems:locked}:{})}};
    const p=shape(staged),final=p.analysis.dish.items;
    const focus=portionQuestion(final,p.details.portionOrigins,hasTotal);
    return freeze(result('preview',{input:{...staged,analysis:p.analysis},...p.details,
      totalGrams:final.reduce((n,m)=>n+centigrams(m.grams),0)/100,...(focus?{focus}:{}),
      guidance:'请核对是否漏菜。已称项目固定，其他分量为估算。'}));
  }catch{return clarify('请核对菜品、分量依据与实际食用比例。未匹配的食材请手动选择。')}
}

// Separate local step. Only pass the returned input to prepare(). The
// receipt amounts and an optional spoken protein estimate stay off the wire.
export async function weighPhotoMeal(input){
  const manual='请核对称重菜金额、计价单位和米饭是否另算，也可直接填写各食材克数。';
  try{
    const q=data(input);
    check(fields(q,['observed','date','slot','time','price','plate','riceMode','riceGrams','reportedProtein','basis'])&&
      q.observed===true&&(!('date' in q)||dateOK(q.date))&&slots.includes(q.slot));
    const {price,plate,riceMode,riceGrams,basis=[]}=q;
    if(riceMode==='不确定')return result('clarify',{guidance:'米饭是否另算尚未确定。请先确认称重菜的金额。'});
    check(['另算','含在称重菜中','无米饭'].includes(riceMode)&&fields(price,['yuanPerUnit','unitGrams','riceGramsPerBowl'])&&
      fields(plate,['dishes','riceBowls'])&&array(plate.dishes,1,12)&&array(basis,0,5)&&
      basis.every(b=>['熟重','生重','配方参考','用油未知','份量待核对'].includes(b))&&
      (!('reportedProtein' in q)||number(q.reportedProtein,0,2000)));
    const bowls='riceBowls' in plate,grams='riceGrams' in q;
    check((riceMode==='另算'?bowls!==grams:!bowls&&!grams)&&
      (!grams||number(riceGrams,.01,10000))&&
      (!('riceGramsPerBowl' in price)||number(price.riceGramsPerBowl,.01,2000)));
    let containsRice=false;
    const dishes=plate.dishes.map(d=>{
      check(fields(d,['yuan','parts']));
      if(!('parts' in d))return {yuan:d.yuan};
      check(array(d.parts,1,20));
      const parts=d.parts.map(p=>{
        check(fields(p,['name','foodId','percent']));
        const item=identify(p);
        if(item.foodId===1||/米饭|白饭|米飯|白飯/.test(item.name))containsRice=true;
        return {...item,...pick(p,['percent'])};
      });
      if(parts.length>1&&parts.some(p=>p.percent===undefined))return {yuan:d.yuan};
      return {yuan:d.yuan,parts};
    });
    if(containsRice)check(riceMode==='含在称重菜中');
    let weigh;
    try{if(typeof process==='object'&&process.versions?.node)weigh=(await import('./meals.ts')).weighCanteen}catch{}
    if(!weigh)return result('unsupported',{guidance:'当前环境无法自动换算。请称重后手动填写各食材克数。'});
    const meal=weigh(price,{dishes,...pick(plate,['riceBowls'])});
    const dishGrams=meal.dishes.map(d=>d.grams);
    if(!meal.items||riceMode==='含在称重菜中'&&!containsRice)return freeze(result('clarify',{
      dishGrams,guidance:'已算出各份重量。请补齐食材和所占比例，米饭已包含时也要列出。'}));
    const items=[...meal.items];
    if(grams)items.push({name:'米饭',foodId:1,grams:riceGrams});
    const staged={...pick(q,['date','observed']),analysis:{kind:PHOTO,basis:['食堂价格换算',...basis],
      dish:{...pick(q,['slot','time']),items}}};
    const p=shape(staged);
    return freeze(result('preview',{input:staged,dishGrams,riceGrams:riceMode==='含在称重菜中'?null:riceGrams??meal.riceGrams,
      totalGrams:rounded(meal.totalGrams+(riceGrams??0)),...pick(q,['reportedProtein']),missing:p.details.missing,
      guidance:'仅按称重菜换算，口述蛋白质只作对照。请核对后再保存分析。'}));
  }catch{return result('clarify',{guidance:manual})}
}

const allergenNames=['麸质谷物','甲壳类','鱼类','蛋类','花生','大豆','乳及乳制品','坚果','芝麻','软体动物'];
async function estimate(s,dish){
  if(!dish.items)return dish.nutrients?{totals:dish.nutrients}:{};
  const e=await s.call('estimate_meal',pick(dish,['items','portionGrams','cookedGrams']));
  check(e.totals&&!e.clarify?.length);
  const totals=values(e.totals);
  const share=dish.portionGrams?dish.portionGrams/dish.cookedGrams:1;
  verify(array(e.items,dish.items.length,dish.items.length));
  const parts=e.items.map((item,i)=>{
    s.assertScope(item);
    const food=dish.items[i];
    verify(item.foodId===food.foodId&&item.name===food.name&&Number.isFinite(item.grams)&&item.grams>0&&
      Math.abs(item.grams-food.grams*share)<.00001);
    const allergens=item.possibleAllergens;
    verify(allergens===undefined||array(allergens,0,allergenNames.length)&&allergens.every(a=>allergenNames.includes(a)));
    return {name:food.name,portionGrams:rounded(item.grams),nutrients:values(pick(item,macros)),
      possibleAllergens:allergens?[...allergens]:null};
  });
  for(const [k,v] of Object.entries(totals)){
    const sum=parts.reduce((total,x)=>total+x.nutrients[k],0);
    verify(Math.abs(sum-v)<=(parts.length+1)*.005+.00001);
  }
  s.assertScope();
  return {totals,parts};
}

// Tool output is untrusted too. Review IDs and versions are transport
// metadata. Never pass server-provided notes, summaries or links onward.
function validateRow(row,query){
  const {end,days,kind}=query;
  verify(fields(row,['id','date','version','summary','limits','tip','analysis','state','recordIds','timings','netGrams','portions',
    'visibleReps','mealRecipients','released','collision','totals','volumeKg','account','accountId','subject',
    'userId','diaryAccount','authorized','allowed','partial','stale','truncated'])&&
    id(row.id)&&dateOK(row.date)&&row.date<=end&&row.date>=shift(end,1-days)&&
    integer(row.version,1,Number.MAX_SAFE_INTEGER)&&kinds.includes(row.analysis?.kind)&&
    (!kind||row.analysis.kind===kind)&&(!query.id||row.id===query.id)&&['仅分析','待确认','已记入'].includes(row.state));
  const a=row.analysis;
  if('netGrams' in a||'weighedItems' in a||'netGrams' in row||'portions' in row){
    // Saved rows already contain the final distribution. Never silently
    // rescale stale or inconsistent recorded weights during review.
    verify(a.kind===PHOTO&&number(a.netGrams,.1,10000)&&a.netGrams===row.netGrams&&object(a.dish));
    const dish=a.dish;
    if('items' in dish){
      const minimum='cookedGrams' in dish ? .01 : .1;
      verify(array(dish.items,1,35)&&array(row.portions,dish.items.length,dish.items.length)&&
        row.portions.every((grams,i)=>number(grams,minimum,10000)&&grams===dish.items[i]?.grams));
      if('cookedGrams' in dish)verify(dish.portionGrams===row.netGrams&&!('weighedItems' in a));
      else verify(row.portions.reduce((n,g)=>n+centigrams(g),0)===centigrams(row.netGrams));
    }else verify('nutrients' in dish&&!('portions' in row)&&!('weighedItems' in a));
  }
  const bookable=a.kind===PHOTO||a.kind===TEXT&&a.status==='已训练';
  verify((bookable||row.state==='仅分析')&&(typeof row.collision==='boolean'||!bookable&&!('collision' in row)));
  if(row.state==='已记入'){
    verify(array(row.recordIds,1,30)&&row.recordIds.every(id)&&new Set(row.recordIds).size===row.recordIds.length&&
      row.recordIds.length===(a.kind===PHOTO?1:a.moves?.length));
  }else verify(!('recordIds' in row));
  if(a.kind===VIDEO){
    verify(array(a.reps,0,40)&&row.visibleReps===a.reps.length&&array(row.timings,a.reps.length,a.reps.length)&&
      number(a.duration,.01,7200)&&Number.isFinite(a.sampleSeconds)&&a.sampleSeconds>0&&a.sampleSeconds<=10);
    let end=0;
    for(const [i,r] of a.reps.entries()){
      const t=row.timings[i],rise=r.rise??r.bottom;
      verify(r.rise!==null&&[r.start,r.bottom,rise,r.end].every(v=>number(v,0,a.duration))&&
        end<=r.start&&r.start<r.bottom&&r.bottom<=rise&&rise<r.end&&t.rep===i+1&&
        t.down===rounded(r.bottom-r.start)&&t.up===rounded(r.end-rise)&&
        t.hold===(r.rise===undefined?undefined:rounded(rise-r.bottom)));
      end=r.end;
    }
  }
  if('mealRecipients' in row||'released' in row){
    const recipients=row.mealRecipients;
    verify(a.kind===PHOTO&&(!('released' in row)||typeof row.released==='boolean')&&
      (!recipients||integer(recipients.eligible,0,100000)&&integer(recipients.approved,0,recipients.eligible)));
  }
}
async function reviews(s,q){
  const rows=[],seen=new Set(),versions=new Map();
  let before;
  do{
    const out=await s.call('analyses',{...q,...(before?{before}:{})});
    verify(out.first===shift(q.end,1-q.days)&&out.end===q.end&&array(out.items,0,12));
    for(const row of out.items){
      s.assertScope(row);
      s.assertScope(row.analysis);
      if(row.mealRecipients)s.assertScope(row.mealRecipients);
      validateRow(row,q);
      verify(!seen.has(row.id)&&(!versions.has(row.date)||versions.get(row.date)===row.version));
      versions.set(row.date,row.version);
      seen.add(row.id);rows.push(row);
    }
    before=out.nextBefore;
    verify(before===undefined||out.items.length>0&&before===out.items.at(-1).id);
    check(rows.length<=1000,'unsupported');
  }while(before);
  s.allow('analyses');
  for(const [date,version] of versions)current(s,date,version);
  return rows;
}
function returned(row){
  const a=row.analysis;
  try{
    if(a.kind===VIDEO){
      // A previously stored narrative is never input for a new prompt.
      const v=without(a,['context']);
      const context=parseReported(a.context);
      if(context){
        if(a.name==='平板卧推'&&context.pauseGoalSeconds&&row.tip===pauseCue(context.pauseGoalSeconds))
          context.nextCue=true;
        v.context=context;
      }
      return video(v,a.marks.every(x=>x.observation==='用户手动标记'));
    }
    if(a.kind===PHOTO)return photo(a);
    return training(a);
  }catch{
    // Older reviews may include unknown exercises, unrestricted comments
    // or unmeasured food. Keep free text out of the projected view.
    return null;
  }
}
function itemView(row){
  const p=returned(row);
  const base={...pick(row,['id','date','state','version','collision']),kind:row.analysis.kind};
  if(!p)return {...base,restricted:true,canRecord:false,...(base.kind===VIDEO?
    {visibleReps:row.visibleReps,timings:timings(row.analysis.reps)}:{})};
  let full=p.state==='待确认'&&!p.details.missing.length&&!row.released&&!row.mealRecipients?.approved;
  if(p.analysis.kind===PHOTO){
    const {dish}=p.analysis;
    const totals=row.totals?values(row.totals,false):null;
    if(dish.nutrients)verify(equal(totals,dish.nutrients));
    if(totals)p.details.totals=totals;
    full=full&&totals!==null&&macros.slice(0,4).every(k=>k in totals);
  }
  if(p.analysis.kind===TEXT&&p.state==='待确认'&&p.details.volumeKg!=null)
    verify(row.volumeKg===p.details.volumeKg);
  return {...base,analysis:p.analysis,...pick(p,['tip']),...p.details,...estimateDisplay(p,p.details.totals),
    canRecord:full&&row.state==='待确认'&&!row.collision};
}

async function snapshot(s,date,photoCheck){
  const rows=await reviews(s,{end:date,days:1});
  const day=await s.day(date,{confirmMealAbsence:photoCheck});
  s.allow('analyses');
  s.allow('history');
  verify(Array.isArray(day.meals)&&Array.isArray(day.workouts)&&Array.isArray(day.tasks)&&
    rows.every(r=>r.version===day.version));
  const ids=new Set([...day.meals,...day.workouts,...day.tasks,...(day.benchmarks??[])].map(r=>r.id));
  verify(!rows.some(r=>ids.has(r.id)));
  verifyTotals(day);
  current(s,date,day.version);
  return {rows,day};
}
function projected(w){
  try{return checkMove({name:w.name,sets:1,reps:1}).name}catch{return w.name}
}
function collision(day,analysis){
  if(analysis.kind===PHOTO)return day.meals.some(row=>row.slot===analysis.dish.slot);
  if(analysis.kind===TEXT&&analysis.status==='已训练'){
    const names=new Set(analysis.moves.map(w=>w.name));
    return day.workouts.some(w=>names.has(projected(w)));
  }
  return false;
}
// Never turn titles, notes or identifiers from history into a prompt. The host
// can display safe ordinals, times and quantities. The exact plan stays bound
// to this immutable view and is checked against the day again on submission.
const clock=value=>typeof value==='string'&&/^(?:[01]\d|2[0-3]):[0-5]\d$/.test(value)?{time:value}:{};
function mealPlans(day,slot){
  verify(day.meals.every(m=>slots.includes(m.slot)));
  return day.tasks.filter(t=>{
    if(t.meal!==undefined)verify(['待办','完成','跳过'].includes(t.status));
    return hasPendingMeal([t],slot);
  });
}
function mealBooking(s,row,view,day){
  const {slot}=view.analysis.dish;
  verify(day.date===row.date&&day.version===row.version);
  const matches=day.meals.filter(m=>m.slot===slot);
  verify(row.collision===(matches.length>0));
  const keepLabel='仅保存分析';
  if(hasDailyMealTotal(day))return {mode:'unavailable',slot,keepLabel,notice:dailyTotalNotice(day.date)};
  if(matches.length)return {mode:'existing',label:'更正这餐',keepLabel,slot,
    choices:matches.map((m,i)=>{
      const supported=!m.dishes&&!m.cookedGrams&&!m.portionGrams&&!m.nutrients&&array(m.items,1,35)&&
        m.items.every(it=>object(it)&&foodName(it.foodId)===it.name&&typeof it.name==='string'&&number(it.grams,.01,10000));
      return {number:i+1,...clock(m.time),...(number(m.totals?.kcal,0,max.kcal)?{kcal:m.totals.kcal}:{}),
        ...(supported?{items:m.items.map(x=>pick(x,['name','foodId','grams']))}:{notice:'请在原日记中编辑这餐。'})};
    })};
  const plans=mealPlans(day,slot);
  if(!plans.length)return {mode:'new',label:'确认记入'+slot,keepLabel,slot};
  const linked=s.hasMealTaskResolution();
  if(!linked&&!s.hasMealTaskLog())return {mode:'unavailable',slot,keepLabel,
    notice:'当前工具不能完成原用餐计划，请在原日记中核对。'};
  const choices=plans.map((t,i)=>{
    const items=t.meal.items;
    const grams=array(items,1,35)&&items.every(m=>number(m?.grams,.01,10000))?
      rounded(items.reduce((n,m)=>n+m.grams,0)):null;
    return {number:i+1,...clock(t.start),...(grams?{grams}:{})};
  });
  return {mode:choices.length===1?'plan':'choose',slot,choices,label:'按实吃完成'+slot,keepLabel,
    linksAnalysis:linked,...(!linked?{notice:'此连接能记实吃并完成计划。分析仍待确认，不会关联到日记。'}:{})};
}
function sameReview(a,b){
  if(a.kind!==b.kind)return false;
  if(a.kind===VIDEO)return a.name===b.name&&a.duration===b.duration&&equal(a.reps,b.reps);
  if(a.kind===PHOTO)return equal(a.dish,b.dish);
  return a.status===b.status&&equal(a.moves,b.moves);
}
function without(v,keys){
  const copy={...v};
  for(const key of keys)delete copy[key];
  return copy;
}
function comparableDay(d,kind){
  const ignored=['version'];
  if(kind===PHOTO)ignored.push('meals','nutrition','breakdown');
  if(kind===TEXT)ignored.push('workouts','training');
  const value=without(d,ignored);
  if(value.breakdown)value.breakdown=without(value.breakdown,['version']);
  return value;
}
function comparableReview(row){
  const unchanged=without(row,['version','collision']);
  if(unchanged.mealRecipients)unchanged.mealRecipients=without(unchanged.mealRecipients,['revision']);
  return unchanged;
}

// A successful save or removal modifies only the review list. A separate
// explicit confirmation may append the exact receipt rows to one ledger.
function verifyLedger(previous,day,state){
  const {action,p,estimate:expected}=state;
  const kind=action===RECORD?p.analysis.kind:null;
  const wanted=comparableDay(previous,kind);
  if(state.mealTaskId){
    verify(kind===PHOTO&&mealPlans(previous,p.analysis.dish.slot).some(t=>t.id===state.mealTaskId));
    wanted.tasks=wanted.tasks.map(t=>t.id===state.mealTaskId?{...t,status:'完成'}:t);
  }
  verify(equal(wanted,comparableDay(day,kind)));
  if(!kind)return [];
  if(kind===PHOTO){
    verify(day.meals.length===previous.meals.length+1&&equal(day.meals.slice(0,-1),previous.meals));
    const m=day.meals.at(-1);
    const normalized=Array.isArray(m.items)?{...m,items:m.items.map(food)}:m;
    verify(equal(normalized,{...p.analysis.dish,source:'照片估算',id:m.id,totals:expected.totals})&&
      day.nutrition?.completed===false&&macros.slice(0,4).every(k=>Object.hasOwn(day.nutrition.totals,k)));
    return [m.id];
  }
  verify(kind===TEXT&&equal(previous.workouts,day.workouts.slice(0,previous.workouts.length)));
  const added=day.workouts.slice(previous.workouts.length);
  verify(added.length===p.analysis.moves.length);
  for(const [i,w] of added.entries()){
    const m=p.analysis.moves[i];
    verify(fields(w,[...moveFields,'id','exerciseId','volumeKg'])&&
      (!('exerciseId' in w)||w.exerciseId===movements.get(m.name)[0])&&
      equal({phase:'正式',...pick(w,moveFields)},m));
  }
  return added.map(w=>w.id);
}
function verifyChange(state,after,ack){
  const {before,action,p,params}=state;
  const {day,rows}=after,date=before.day.date;
  verify(day.version===before.day.version+1&&day.date===date);
  const added=verifyLedger(before.day,day,state);
  let current,reviewId;
  if(!action){
    const fresh=rows.filter(r=>!before.rows.some(old=>old.id===r.id));
    verify(fresh.length===1);
    current=fresh[0];reviewId=current.id;
    verify(equal(pick(current,['date','summary','limits','analysis','tip']),params)&&current.state===p.state);
    if(p.analysis.kind===PHOTO)verify(equal(current.totals,state.estimate.totals));
  }else{
    reviewId=state.legacyLog?params.occurrence:params.id;
    current=rows.find(r=>r.id===reviewId);
    if(action===REMOVE)verify(!current);
    else{
      const prev=before.rows.find(r=>r.id===reviewId);
      const project=r=>without(r,['version','state','recordIds','collision','mealRecipients','released']);
      if(state.legacyLog){
        verify(current&&equal(comparableReview(current),comparableReview(prev))&&current.collision===true);
      }else{
        verify(current&&equal(project(current),project(prev))&&current.state===(action===KEEP?'仅分析':'已记入'));
        if(action===RECORD)verify(equal(current.recordIds,added));
      }
    }
  }
  if(current){
    verify(!current.released&&!current.mealRecipients?.approved);
    if('collision' in current)verify(collision(day,current.analysis)===current.collision);
  }
  const others=list=>list.filter(r=>r.id!==reviewId).map(comparableReview);
  verify(equal(others(before.rows),others(rows)));
  const ids=state.legacyLog?[...added,state.mealTaskId]:action===RECORD?added:[reviewId];
  if(ack)verify(equal(ack.ids,ids));
  return {current,recordIds:added};
}

function permissions(s,state){
  s.allow('connect');
  s.allow('analyses');
  s.allow('history');
  if(state.estimate?.parts)s.allow('estimate_meal');
  s.allow(state.action?RESOLVE:SAVE,true);
  // A grant to tidy up reviews alone must not become a grant to post food
  // or actual sets. This is an authorization check, not a second write.
  if(state.action===RECORD)s.allow('log_day',true);
}
function bookable(p,row,day,taskId){
  if(p?.analysis.kind===PHOTO)check(!hasDailyMealTotal(day));
  check(p&&p.state==='待确认'&&!p.details.missing.length&&
    row.state==='待确认'&&row.collision===false&&!row.released&&!row.mealRecipients?.approved);
  verify(!collision(day,p.analysis));
  // Existing scheduled items need the task-bound flow, otherwise the host
  // cannot atomically mark the adopted task and its reminder complete.
  const a=p.analysis;
  if(a.kind===PHOTO){
    const plans=mealPlans(day,a.dish.slot);
    verify(taskId?plans.some(t=>t.id===taskId):plans.length===0);
  }
  else verify(!hasPendingTraining(day.tasks,m=>a.moves.some(w=>w.name===projected(m))));
}

export function createAnalysis(host){
  const drafts=new WeakMap(),items=new WeakMap(),pending=new WeakMap();
  const releases=new WeakMap(),unverified=new WeakMap();
  const corrections=new WeakMap();
  function bind(map,view,s,state){
    freeze(view);
    map.set(view,{access:s.access,generation:s.generation,...state});
    return view;
  }
  function session(state){
    check(state&&!state.busy);
    const s=diarySession(host);
    check(s.access===state.access&&s.generation===state.generation,'authorization');
    return s;
  }
  const canWrite=(s,key)=>{try{s.allow(key,true);return true}catch{return false}};
  const expose=(s,today,row,day)=>{
    const view=itemView(row),writable=canWrite(s,RESOLVE),log=writable&&canWrite(s,'log_day');
    s.assertScope();
    const book=view.analysis?.kind===PHOTO&&row.state==='待确认'?mealBooking(s,row,view,day):undefined;
    const ready=view.canRecord&&log&&book?.mode!=='unavailable';
    return bind(items,{...view,...(book?{booking:book}:{}),canRecord:ready&&book?.mode!=='choose'},
      s,{today,row,writable,log,ready,...(book?{day}:{})});
  };
  const list=(query={})=>safe(async()=>{
    query=data(query);
    check(fields(query,['end','days','kind','id']));
    const {end,days=1,kind,id:key}=query;
    check((end===undefined||dateOK(end))&&integer(days,1,31)&&(kind===undefined||kinds.includes(kind))&&
      (key===undefined||id(key)));
    const s=diarySession(host),today=await s.connect();
    const q={end:end??today,days,...(kind?{kind}:{}),...(key?{id:key}:{})};
    check(q.end<=today&&dateOK(shift(q.end,1-days)));
    const rows=await reviews(s,q);
    const dates=new Map();
    for(const row of rows){
      if(row.analysis.kind!==PHOTO||row.state!=='待确认'||dates.has(row.date))continue;
      const day=await s.day(row.date,{confirmMealAbsence:true});
      verify(day.version===row.version);
      verifyTotals(day);
      current(s,row.date,day.version);
      dates.set(row.date,day);
    }
    return freeze(result('read',{first:shift(q.end,1-days),end:q.end,
      items:rows.map(r=>expose(s,today,r,dates.get(r.date)))}));
  });
  const prepare=input=>safe(async()=>{
    input=data(input);
    const p=shape(input),requested=input.date;
    const s=diarySession(host),today=await s.connect(),date=requested??today;
    check(dateOK(date)&&date<=today);
    const before=await snapshot(s,date,p.analysis.kind===PHOTO);
    const matches=before.rows.filter(r=>sameReview(returned(r)?.analysis??r.analysis,p.analysis));
    if(matches.length===1&&equal(returned(matches[0])?.analysis,p.analysis)&&matches[0].tip===p.tip)
      return result('same',{date,item:expose(s,today,matches[0],before.day)});
    check(!matches.length,'conflict');
    const numeric=p.analysis.kind===PHOTO?await estimate(s,p.analysis.dish):{};
    const params={date,analysis:p.analysis,summary:p.summary,limits:p.limits,...pick(p,['tip'])};
    const writable=canWrite(s,SAVE);
    s.assertScope();
    const view=result('preview',{date,version:before.day.version,...brief(p),...numeric,...estimateDisplay(p,numeric.totals),
      collision:collision(before.day,p.analysis),writable});
    return bind(drafts,view,s,{today,p,before,params,estimate:numeric,writable});
  });

  async function readback(s,state,ack,recovered){
    const {before,action,today}=state,date=before.day.date;
    if(ack){
      const n=state.legacyLog?2:action===RECORD&&state.p.analysis.kind===TEXT?state.p.analysis.moves.length:1;
      verify(ack.date===date&&ack.version===before.day.version+1&&typeof ack.duplicate==='boolean'&&
        array(ack.ids,n,n)&&ack.ids.every((v,i)=>state.legacyLog&&i===1?v===state.mealTaskId:id(v))&&new Set(ack.ids).size===n&&
        (!action||action===RECORD||ack.ids[0]===state.params.id)&&
        (ack.currentVersion===undefined||ack.currentVersion===ack.version));
    }
    const wait=()=>bind(pending,result('pending',{date}),s,{...state,busy:false,ack});
    let after;
    try{after=await snapshot(s,date,state.p?.analysis.kind===PHOTO)}
    catch(e){
      if(problem(e)==='failed')return wait();
      throw e;
    }
    permissions(s,state);
    if(after.day.version===before.day.version){
      verify(equal(after,before)&&!ack?.duplicate);
      return wait();
    }
    const {current,recordIds}=verifyChange(state,after,ack);
    const info={date,version:after.day.version,recorded:action===RECORD,removed:action===REMOVE,
      recordIds,notification:'unverified'};
    if(current)info.item=expose(s,today,current,after.day);
    if(state.mealTaskId){
      info.taskCompleted=true;
      info.analysisLinked=!state.legacyLog;
      if(state.legacyLog)info.notice='实吃已记入，原计划已完成。分析仍待确认，无需再记一餐。';
    }
    if(action===RECORD){
      if(state.p.analysis.kind===PHOTO)info.knownTotals=pick(after.day.nutrition.totals,macros);
      else info.training=pick(after.day.training,['completedSets','workSets','volumeKg']);
    }
    return freeze(result(recovered||ack?.duplicate?'recovered':'saved',info));
  }
  async function write(s,state,confirmed){
    function allowed(){
      permissions(s,state);
      if(state.mealTaskId)verify(state.legacyLog===!s.hasMealTaskResolution()&&(!state.legacyLog||s.hasMealTaskLog()));
      current(s,state.before.day.date,state.before.day.version);
      return confirmed();
    }
    check(allowed(),'authorization');
    let ack;
    try{ack=await s.call(state.legacyLog?'log_day':state.action?RESOLVE:SAVE,state.params,true,allowed)}
    catch(e){
      if(problem(e)!=='failed')throw e;
      return readback(s,state,null,true);
    }
    return readback(s,state,ack,false);
  }
  async function transaction(map,view,fn){
    const state=map.get(view);
    let s;
    try{s=session(state)}catch(e){if(!state?.busy)map.delete(view);throw e}
    verify(!writing.has(s.access));
    state.busy=true;writing.add(s.access);
    try{
      check(state.writable!==false,'authorization');
      verify(await s.connect()===state.today);
      return await fn(s,state);
    }catch(e){
      if(['conflict','authorization','unsupported','rejected'].includes(problem(e)))map.delete(view);
      throw e;
    }finally{state.busy=false;writing.delete(s.access)}
  }
  async function recheck(s,state){
    const {before,p,action}=state;
    permissions(s,state);
    if(p?.analysis.kind===PHOTO&&!(action===REMOVE||action===KEEP))
      verify(equal(await estimate(s,p.analysis.dish),state.estimate));
    verify(equal(await snapshot(s,before.day.date,p?.analysis.kind===PHOTO),before));
  }
  const submit=(map,view,approval)=>safe(async()=>{
    const options=data(approval);
    check(fields(options,['confirm'])&&options.confirm===true);
    return transaction(map,view,async(s,state)=>{
      permissions(s,state);
      if(map===pending){
        const after=await snapshot(s,state.before.day.date,state.p?.analysis.kind===PHOTO);
        if(state.ack||after.day.version!==state.before.day.version){
          map.delete(view);
          return readback(s,state,state.ack,true);
        }
        verify(equal(after,state.before));
      }
      await recheck(s,state);
      map.delete(view);
      return write(s,state,()=>equal(data(approval),options));
    });
  });
  const resolve=(view,approval)=>safe(async()=>{
    const options=data(approval);
    check(fields(options,['action','confirm','planNumber'])&&options.confirm===true&&[KEEP,RECORD,REMOVE].includes(options.action));
    const action=options.action;
    return transaction(items,view,async(s,state)=>{
      const {row,today}=state;
      check(action===REMOVE||row.state==='待确认'&&(!view.restricted||action===KEEP));
      check(!row.released&&!row.mealRecipients?.approved,'unsupported');
      let params={action,date:row.date,id:row.id,version:row.version};
      permissions(s,{action});
      if(action===RECORD){check(state.log,'authorization');check(state.ready)}
      const booking=view.booking;
      const plan=action===RECORD&&['plan','choose'].includes(booking?.mode);
      check(plan||options.planNumber===undefined);
      let mealTaskId,legacyLog=false;
      if(plan){
        const number=options.planNumber??(booking.mode==='plan'?1:undefined);
        check(integer(number,1,booking.choices.length));
        verify(s.hasMealTaskResolution()===booking.linksAnalysis);
        mealTaskId=mealPlans(state.day,booking.slot)[number-1].id;
        legacyLog=!booking.linksAnalysis;
        check(!legacyLog||s.hasMealTaskLog(),'unsupported');
      }
      const p=returned(row);
      let numeric={};
      if(action===RECORD&&p?.analysis.kind===PHOTO){
        check(!p.details.missing.length);
        numeric=await estimate(s,p.analysis.dish);
        verify(equal(row.totals,numeric.totals));
      }
      const before=await snapshot(s,row.date,row.analysis.kind===PHOTO);
      verify(before.day.version===row.version&&equal(before.rows.find(r=>r.id===row.id),row));
      if(action===RECORD){
        if(state.day)verify(equal(before.day,state.day));
        bookable(p,row,before.day,mealTaskId);
        // Legacy servers accept taskId only in log_day. Do not try a second
        // mutation to link the analysis, even on a timeout or a retry.
        if(mealTaskId)params=legacyLog?
          {date:row.date,taskId:mealTaskId,occurrence:row.id,...(s.hasLogVersion()?{version:before.day.version}:{}),
            meals:[{...p.analysis.dish,source:'照片估算'}]}:
          {...params,taskId:mealTaskId};
      }
      items.delete(view);
      return write(s,{action,params,before,p,estimate:numeric,today,mealTaskId,legacyLog},()=>equal(data(approval),options));
    });
  });
  // Device consent is a separate, one-meal decision. Keep the recipient
  // revision in this grant's opaque state and never project it into chat.
  const prepareRelease=view=>safe(async()=>{
    const state=items.get(view),s=session(state),{row,today}=state;
    check(!state.busy&&state.writable&&view.kind===PHOTO&&row.state==='已记入'&&!view.restricted);
    verify(await s.connect()===today);
    s.allow(RESOLVE,true);
    check(s.hasMealRelease(),'unsupported');
    const before=await snapshot(s,row.date,true);
    verify(before.day.version===row.version&&equal(row,before.rows.find(r=>r.id===row.id)));
    const {eligible,approved,revision}=row.mealRecipients??{};
    check(integer(eligible,1,100000)&&integer(approved,0,eligible)&&
      typeof revision==='string'&&/^[a-f0-9]{64}$/.test(revision),'unsupported');
    const ref=returned(row)?.analysis?.dish;
    const m=before.day.meals.find(m=>m.id===row.recordIds[0]);
    verify(ref&&m&&m.slot===ref.slot&&m.source==='照片估算'&&!m.dishes&&m.nutrients==null&&
      m.cookedGrams===ref.cookedGrams&&m.description===ref.description&&
      before.day.meals.filter(t=>t.slot===m.slot).length===1&&
      before.rows.filter(t=>t.recordIds?.includes(m.id)).length===1);
    if(m.taskId!==undefined){
      const task=before.day.tasks.find(t=>t.id===m.taskId);
      verify(task?.type==='用餐'&&task.status==='完成'&&task.meal?.slot===m.slot&&
        before.day.meals.filter(t=>t.taskId===m.taskId).length===1);
    }
    const granted=approved===eligible&&row.released&&m.reviewSync===true;
    verify(granted||!approved&&!row.released);
    check(array(m.items,1,35)&&array(ref.items,m.items.length,m.items.length),'unsupported');
    const itemsNow=m.items.map(food);
    verify(itemsNow.every((v,i)=>v.foodId===ref.items[i].foodId&&v.name===ref.items[i].name&&v.grams>=.1));
    if(m.cookedGrams!=null)verify(number(m.cookedGrams,.1,10000)&&number(m.portionGrams,.1,m.cookedGrams));
    else verify(m.portionGrams==null);
    const portions=pick(m,['cookedGrams','portionGrams']);
    const revised=itemsNow.some((v,i)=>v.grams!==ref.items[i].grams)||ref.portionGrams!==m.portionGrams;
    if(revised)verify([m.items,row.analysis.dish.items].every(list=>list.every(v=>Object.hasOwn(v,'foodId'))));
    check(s.hasMealRelease(revised,m.portionGrams!==undefined),'unsupported');
    const entry={items:itemsNow,...portions};
    const totals=values(m.totals);
    verify(equal(totals,(await estimate(s,entry)).totals));
    if(granted)return freeze(result('same',{date:row.date,devices:eligible,authorizedForSync:true}));
    const params={action:'同步已记餐食',date:row.date,version:row.version,id:row.id,syncMeal:true,recipientVersion:revision};
    if(revised)params.verifiedPortions={id:m.id,grams:itemsNow.map(m=>m.grams),...pick(m,['portionGrams'])};
    const prompt=result('preview',{date:row.date,slot:m.slot,items:itemsNow,...portions,totals,revised,devices:eligible,
      notice:'仅将这一餐的食材、分量和营养值交给已授权接收餐食与分析的电脑。没有原图，后续更正需要另行核对。'});
    return bind(releases,prompt,s,{today,before,entry,row,params,totals,revised,devices:eligible,mealId:m.id,writable:true});
  });
  function verifiedRelease(state,after){
    const {before,devices,row,mealId}=state;
    const expected=structuredClone(before.day);
    expected.meals.find(m=>m.id===mealId).reviewSync=true;
    const current=after.rows.find(r=>r.id===row.id);
    verify(after.day.version===before.day.version+1&&equal(comparableDay(expected),comparableDay(after.day))&&
      current?.released===true&&current.mealRecipients?.eligible===devices&&current.mealRecipients.approved===devices&&
      current.mealRecipients.revision!==row.mealRecipients.revision&&
      typeof current.mealRecipients.revision==='string'&&/^[a-f0-9]{64}$/.test(current.mealRecipients.revision));
    const project=rows=>rows.map(r=>r.id===row.id?without(r,['version','released','mealRecipients']):comparableReview(r));
    verify(equal(project(after.rows),project(before.rows)));
  }
  const release=(view,options)=>safe(async()=>{
    const approval=data(options);
    check(fields(approval,['confirm','devices'])&&approval.confirm===true&&integer(approval.devices,1,100000));
    const map=unverified.has(view)?unverified:releases;
    return transaction(map,view,async(s,state)=>{
      const {before,params,devices,revised,mealId,entry,totals}=state;
      check(approval.devices===devices);
      const capable=()=>s.hasMealRelease(revised,entry.portionGrams!==undefined);
      check(capable(),'unsupported');
      s.allow(RESOLVE,true);
      const date=before.day.date;
      const current=await snapshot(s,date,true);
      const prior=current.day.version!==before.day.version;
      if(prior){
        verify(map===unverified);
        verifiedRelease(state,current);
      }else{
        verify(!state.ack&&equal(current,before));
        verify(equal(totals,(await estimate(s,entry)).totals));
      }
      map.delete(view);
      const wait=ack=>bind(unverified,result('pending',{date,devices}),s,{...state,ack,busy:false});
      let ack=state.ack,after=current;
      const issue=async duplicateOnly=>{
        check(equal(data(options),approval),'authorization');
        check(capable(),'unsupported');
        try{ack=await s.call(RESOLVE,params,true,()=>equal(data(options),approval))}
        catch(e){if(problem(e)!=='failed')throw e}
        if(ack)verify(ack.date===date&&ack.version===before.day.version+1&&typeof ack.duplicate==='boolean'&&
          (!duplicateOnly||ack.duplicate)&&equal(ack.ids,[mealId])&&
          (ack.currentVersion===undefined||ack.currentVersion===ack.version));
      };
      if(!ack)await issue(prior);
      try{after=await snapshot(s,date,true)}
      catch(e){if(problem(e)==='failed')return wait(ack);throw e}
      if(!ack&&after.day.version===before.day.version){verify(equal(after,before));return wait(null)}
      verifiedRelease(state,after);
      // Equal counts do not prove equal recipients. An ambiguous write must
      // have a duplicate receipt for this exact old version and recipient
      // revision. The service rechecks the recipient set before deduplication.
      if(!ack){
        if(prior)return wait(null);
        verify(await s.connect()===state.today);
        await issue(true);
        if(!ack)return wait(null);
        try{after=await snapshot(s,date,true)}
        catch(e){if(problem(e)==='failed')return wait(ack);throw e}
        verifiedRelease(state,after);
      }
      verify(await s.connect()===state.today);
      check(capable(),'unsupported');
      s.allow(RESOLVE,true);
      return freeze(result(!ack||ack.duplicate||map===unverified?'recovered':'saved',{
        date,version:after.day.version,revised,devices,authorizedForSync:true,
        notice:'仅核对了日记中的单餐授权，电脑是否收到仍待本机回读。'}));
    });
  });
  // Correct the selected existing entry only. Never request a second posting,
  // mark the draft as linked, or repeat an earlier approval to send to a PC.
  function retainCorrection(diary,view){
    if(['preview','saved','pending'].includes(view.status))corrections.set(view,diary);
    return view;
  }
  const correctPortion=(view,options)=>safe(async()=>{
    const q=data(options);
    const prior=corrections.get(view);
    if(prior){
      check(view.status==='preview'&&fields(q,['confirm'])&&q.confirm===true);
      corrections.delete(view);
      return retainCorrection(prior,await prior.correctPortion(view,options));
    }
    check(fields(q,['mealNumber','foodId','grams','confirm'])&&q.confirm===false);
    const state=items.get(view),s=session(state);
    check(view.booking?.mode==='existing'&&integer(q.mealNumber,1,view.booking.choices.length));
    const choice=view.booking.choices[q.mealNumber-1];
    check(choice.items?.some(it=>it.foodId===q.foodId));
    const {day,row}=state;
    s.allow('analyses');
    verify(await s.connect()===state.today);
    const before=await snapshot(s,row.date,true);
    verify(equal(day,before.day)&&equal(row,before.rows.find(r=>r.id===row.id)));
    const diary=createDiary(host);
    const preview=await diary.correctPortion({date:row.date,version:row.version,slot:view.booking.slot,...q});
    s.assertScope();
    if(preview.status==='preview')verify(equal(preview.before.meal.items,choice.items));
    return retainCorrection(diary,preview);
  });
  const follow=(receipt,options,action)=>safe(async()=>{
    const diary=corrections.get(receipt);
    if(!diary&&action==='retry')return submit(pending,receipt,options);
    const q=data(options);
    check(diary&&fields(q,['confirm'])&&q.confirm===true);
    corrections.delete(receipt);
    return retainCorrection(diary,await diary[action](receipt,options));
  });
  return Object.freeze({list,prepare,resolve,correctPortion,prepareRelease,release,confirm:(draft,options)=>submit(drafts,draft,options),
    retry:(receipt,options)=>follow(receipt,options,'retry'),undoCorrection:(receipt,options)=>follow(receipt,options,'undo')});
}
