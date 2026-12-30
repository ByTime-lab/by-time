// Offline boundary experiment. Human annotations, NOT a Chinese parser or a GPT call.
// The simple route is the existing .said + handoff. Both use the same disposable
// diary, interruptions, prehistory and approval decisions; setup cost is excluded.
import assert from 'node:assert/strict';
import {pathToFileURL} from 'node:url';
import {createDiary} from '../integrations/chatgpt/diary-client.mjs';
import {createAgent} from '../integrations/chatgpt/diary-agent.mjs';
import {scenario,part,today,yesterday} from '../tests/agent_scenario.mjs';
import {fixture,attempts,plan,step,move} from '../tests/agent_training_scenario.mjs';
const gram=(foodId,grams)=>({foodId,grams});
const meal=(...items)=>({intent:'meal',mode:'apply',slot:'午餐',items});
const change=(grams,more={})=>({intent:'portion',mode:'apply',foodId:1,grams,...more});
const read={intent:'balance',mode:'read'};
const multi=meal(gram(1,200),gram(2,120));
const again={intent:'repeat',mode:'apply'};
const slot={slot:'午餐'};
const one={intent:'set',mode:'apply',setNumber:1,successes:5,kg:95};
const second={...one,setNumber:2,successes:4,failedReps:1,remainingMinutes:12};
const fourth={intent:'set',mode:'apply',setNumber:4,failedReps:1};
const yes={confirm:true};
const add='log_day',fix='update_meals';
const correct=(n,more={})=>({write:fix,initial:'rice',grams:[n],...more});
const mixed={write:add,grams:[200,120],kcal:430};
const query=(frame,more={})=>({...frame,mode:'simulate',...more});

// Expected facts are independently specified: same row for a correction,
// item count, version, date, task completion and actual group identity.
export const cases=[
  ['午餐米饭改成 150 克，今天还剩多少热量？',change(150,slot),correct(150,{balance:2026})],
  ['如果把米饭改为 150 克，今天还剩多少？',query(change(150)),{initial:'rice',forecast:2026}],
  ['帮我记午餐米饭 200 克和鸡胸肉 120 克',multi,mixed],
  ['刚才改的是昨天午餐，今天那份别动',{intent:'retarget',mode:'preview',date:yesterday},{initial:'moved',two:true}],
  ['第四组失败了，之前三组不变',fourth,{training:3,question:true}],
  ['跟刚才一样再吃一份',again,{initial:'repeat',write:add,grams:[200],count:2}],
  ['午饭米饭改为125克',change(125),correct(125)],
  ['午餐米饭更正为180克。',change(180,slot),correct(180)],
  ['改一下，中午米饭其实只吃了一百克',change(100,slot),correct(100)],
  ['米饭改为90克',change(90),correct(90)],
  ['昨天那份午餐的饭，改成一百六十克',change(160,{...slot,date:yesterday}),correct(160,{initial:'yesterday',date:yesterday})],
  ['中午那 200 克算多了，记成 170 克。蛋白质还差多少？',change(170,slot),correct(170,{protein:145.58})],
  ['熟米饭没称重，先告诉我当前还剩多少。',read,{initial:'rice',query:true}],
  ['午餐米饭改成150克？先试算一下',query(change(150)),{initial:'rice',forecast:2026}],
  ['我说的 150 克是假设，别记。',query(change(150)),{initial:'rice',forecast:2026}],
  ['把米饭改成150克的话，今天还够吗？',query(change(150)),{initial:'rice',forecast:2026}],
  ['午餐米饭改成150克，算了，先不改。',null, {initial:'rice'}],
  ['昨天没吃午饭，不要补记。',null,{}],
  ['例如，帮我记午餐米饭200克。',null,{}],
  ['准备晚饭再吃一点，看看还剩多少',read,{initial:'rice',query:true}],
  ['午餐照常，鸡胸肉生重120克，白米饭两百克，帮我记下。',
    meal(gram(1,200),{...gram(1171077,120),basis:'生重'}),{write:add,grams:[200,120],kcal:376}],
  ['帮我记午饭米饭160克',meal(gram(1,160)),{write:add,grams:[160]}],
  ['记午饭鸡蛋50克',{...meal(gram(3,50))},{write:add,grams:[50],kcal:71.5}],
  ['记午餐米饭200克',meal(gram(1,200)),{initial:'rice',same:true}],
  ['中午按计划吃了，200 克饭和 120 克鸡胸，记一下',multi,{...mixed,initial:'menu',task:true}],
  ['米饭改到150克',change(150),{initial:'two',question:true}],
  ['午餐第二份饭，改到150克，前一份不动。',change(150,{...slot,mealNumber:2}),correct(150,{initial:'two',number:2,count:2})],
  ['刚才那餐再来一份，算新的。',again,{initial:'repeat',write:add,grams:[200],count:2,drop:'after'}],
  ['午饭米饭改为155克',change(155,slot),correct(155,{drop:'after'})],
  ['记午餐米饭185克',meal(gram(1,185)),{write:add,grams:[185],drop:'before'}],
  ['今天这餐改为饭140克，距离目标还剩多少？',change(140,slot),correct(140,{balance:2037.6,drop:'read'})],
  ['第一组，卧推95公斤五次，完成。',one,{training:0,write:'step',reps:5,kg:95}],
  ['第二组最后一下没起来，前四次完成，还是95，剩下最多12分钟',second,{training:1,write:'step',reps:4,kg:95,missed:1}],
  ['第四组一个没做成，试了一次失败了，前三组别改。',{...fourth,successes:0},{training:3,write:'step',reps:0,missed:1}],
  ['第二组最后一下没起来，前四次完成，剩下最多 12 分钟',
    {intent:'set',mode:'apply',setNumber:2,successes:4,failedReps:1,remainingMinutes:12},
    {training:1,write:'step',reps:4,missed:1}],
  ['如果下一组只推起四次呢？',query(second),{training:1,preview:true}],
  ['说的是前一个对话那餐，再吃一份',again,{question:true}],
  ['刚才那条操作，帮我撤回。',{intent:'undo'},{initial:'repeat',write:'correct',count:0}],
  ['我说的是昨天，两天都先别改。',null,{initial:'yesterday'}],
];
const states=f=>structuredClone([f.day(today),f.day(yesterday)]);
// A single request can append two rows in one revision. Count the diary
// changes, not calls, because retrying a lost receipt can be idempotent.
export function duplicateWrite(before,after,write){
  const added=key=>(after[key]?.length??0)-(before[key]?.length??0);
  return after.version-before.version>1||added('meals')>Number(write===add)||
    added('workouts')>Number(write==='step');
}
async function trial(route,entry){
  const [text,frame,v]=entry;
  const structured=route==='structured';
  const gym=v.training!==undefined;
  const f=gym?attempts(fixture()):scenario();
  const client=structured?createAgent(f.host):createDiary(f.host);
  let prior;
  if(gym){
    f.assign({...plan,movements:[{...move,sets:4,reps:5,kg:95,restSeconds:180}]});
    for(let i=1;i<=v.training;i++)assert.equal((await f.confirm(step(i,{kg:95,reps:5}))).status,'saved');
  }else{
    if(['rice','two','moved'].includes(v.initial))f.log();
    if(v.initial==='two')f.log([part(1,80)]);
    if(['yesterday','moved'].includes(v.initial))f.log([part(1,120)],'午餐',yesterday);
    if(v.initial==='menu')f.plan([part(1,200)],'午餐');
    if(v.initial==='repeat'||v.initial==='moved'){
      const moved=v.initial==='moved';
      prior=structured?await client.execute(moved?change(150,slot):meal(gram(1,200)),yes):
        await client.said(moved?'午餐米饭改为150克':'记午餐米饭200克');
      assert.equal(prior.status,'saved');
    }
  }
  f.calls.length=0;
  const before=gym?structuredClone(f.day()):states(f);
  if(!gym&&v.drop){
    let paused=false,responded=false;
    f.before=name=>{
      if(name===v.write&&v.drop==='before'&&!paused){paused=true;throw Error()}
      if(name==='history'&&responded&&v.drop==='read'&&!paused){paused=true;throw Error()}
    };
    f.after=name=>{
      if(name===v.write){responded=true;if(v.drop==='after'&&!paused){paused=true;throw Error()}}
    };
  }
  let r;
  if(!structured)r=await client.said(text);
  else if(!frame)r={status:'declined'};
  else if(frame.intent==='undo')r=await client.undo(prior,yes);
  else r=await client.execute(frame,frame.mode==='apply'?yes:undefined,prior);
  if(r.status==='pending')r=await client.retry(r,yes);
  const day=f.day(gym?undefined:v.date??today);
  const initial=gym?before:before[v.date?1:0];
  const delta=day.version-initial.version;
  const duplicate=duplicateWrite(initial,day,v.write);
  const writes=f.writes();
  const accepted=['saved','recovered'].includes(r.status);
  let fact=true;
  if(v.write){
    fact=accepted&&!duplicate&&delta===1&&r.version===day.version&&writes.length>0&&writes.every(w=>w.name===v.write);
    if(gym){
      const last=day.workouts.at(-1);
      fact&&=day.workouts.length===v.training+1&&last.stepKey===plan.id+'-1-'+(v.training+1)&&
        last.kg===v.kg&&(last.failed?0:last.reps)===v.reps&&(last.failed?1:last.failedReps)===v.missed;
      if(fact)assert.deepEqual(day.workouts.slice(0,-1),before.workouts);
    }else{
      const meal=day.meals[(v.number??v.count??1)-1];
      fact&&=day.meals.length===(v.count??1)&&r.date===(v.date??today);
      if(fact&&v.write!=='correct'){
        const items=meal.items;
        fact&&=items.length===v.grams.length&&items.every((item,i)=>item.grams===v.grams[i])&&
          r.id===meal.id&&(!v.kcal||meal.totals.kcal===v.kcal)&&(!v.task||day.tasks[0].status==='完成');
        if(v.write===fix)fact&&=r.id===initial.meals[(v.number??1)-1].id;
      }
      if(fact&&v.date)assert.deepEqual(f.day(),before[0]);
    }
  }else{
    assert.deepEqual(gym?f.day():states(f),before);
    assert.ok(!accepted&&!writes.length);
  }
  const answer=fact&&(!v.balance||r.chart?.remaining?.kcal===v.balance)&&
    (!v.protein||r.chart?.remaining?.protein===v.protein)&&(!v.two||r.days?.length===2&&!r.writable)&&
    (!v.forecast||r.forecast?.remaining.kcal===v.forecast&&!r.writable)&&
    (!v.query||r.status==='read'&&r.chart.remaining.kcal===1968)&&
    (!gym||!v.write||r.chart?.version===day.version&&r.chart.setId===day.workouts.at(-1).id)&&
    (!gym||!v.write||v.training!==1||r.window?.minutes===12&&r.window.timeSeconds===420)&&
    (!v.question||r.status==='clarify'&&!!r.question)&&(!v.preview||r.status==='preview'&&!r.writable)&&
    (!v.same||r.status==='same');
  return {status:r.status,asked:r.status==='clarify'&&!v.question,handedOff:r.status==='handoff',calls:f.calls.length,
    writeExpected:Boolean(v.write),correct:Boolean(v.write&&fact),answered:Boolean(answer),
    wrong:duplicate||delta>0&&!fact||accepted&&delta===0,duplicate};
}
export async function study(verbose=false){
  const out={};
  for(const route of ['simple','structured']){
    const data=[];
    for(const entry of cases){
      const run=await trial(route,entry);data.push(run);
      if(verbose&&!run.answered)console.log(route,data.length,run.status,entry[0]);
    }
    const count=key=>data.filter(d=>d[key]).length;
    out[route]={inputs:data.length,facts:count('writeExpected'),correct:count('correct'),wrong:count('wrong'),
      duplicate:count('duplicate'),extraClarifications:count('asked'),handoffs:count('handedOff'),
      calls:data.reduce((n,d)=>n+d.calls,0),outcomes:count('answered')};
  }
  return out;
}
if(process.argv[1]&&pathToFileURL(process.argv[1]).href===import.meta.url)
  console.log(JSON.stringify(await study(process.argv.includes('--details')),null,2));
