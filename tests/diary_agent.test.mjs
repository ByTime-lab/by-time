import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {classify} from '../integrations/chatgpt/diary-intent.mjs';
import {createDiary} from '../integrations/chatgpt/diary-client.mjs';
import {previewAnalysis} from '../integrations/chatgpt/diary-analysis.mjs';

const path = name => new URL('../integrations/chatgpt/' + name, import.meta.url);
const day = '2025-04-23';
const connect = {diaryConnected:true, today:day, timezone:'Asia/Shanghai'};
const methods = 'connect history nutrition log_day estimate_meal update_meals correct next_plan profile diet_plan schedule step save_analysis analyses resolve_analysis'.split(' ');
const tools = methods.map(x=>'bytime_'+x);
const write = new Set('log_day update_meals correct schedule step resolve_analysis save_analysis'.split(' ').map(x=>'bytime_'+x));

test('技能目录、最小参数样例和宿主不携带地址或存储',()=>{
  const skill = readFileSync(path('bytime-diary/SKILL.md'),'utf8').replace(/\r\n/g,'\n');
  assert.match(skill,/^---\nname: bytime-diary\ndescription: .+\n---/);
  assert.match(skill,/\(references\/contracts.md\)/);
  const refs = readFileSync(path('bytime-diary/references/contracts.md'),'utf8').replace(/\r\n/g,'\n');
  const examples = [...refs.matchAll(/```json\n(.*?)\n```/gs)].map(m=>JSON.parse(m[1]));
  assert.equal(examples.length,5);
  assert.equal(examples[1].ids[0], examples[2].updates[0].id);
  assert.equal(examples[2].version,examples[1].version);
  assert.equal(examples[4].analysis.kind,'餐食照片');
  const meal=previewAnalysis({observed:true,date:examples[4].date,analysis:examples[4].analysis});
  assert.equal(meal.status,'preview');
  assert.deepEqual(meal.portions,[166.67,83.33,50]);
  assert.equal(meal.netGrams,300);
  for (const name of ['diary-client.mjs','diary-intent.mjs']) {
    const source = readFileSync(path(name),'utf8');
    assert.doesNotMatch(source,/https?:|localStorage|sessionStorage|console\.|fetch\(|child_process|node:fs/);
  }
});

test('常见中文意图有对应的只读反例，咨询、失败、计划和额外组不会自动记账',()=>{
  for (const [msg,kind] of [
    ['最近卧推怎样','query'],['今天吃了什么','query'],['帮我记午饭米饭160克','meal'],
    ['记下今天晚饭：米饭122.5克','meal'],['记昨晚22点到早上6点','sleep'],['昨晚22点到早上6点','sleep'],
    ['午饭米饭改为125克','portion'],['删掉刚才那条','undo'],['第二组做了6个','step'],
    ['本来想练4组','consult'],['如果练4组会怎样','consult'],['我原本想练4组','consult'],
    ['第四组失败','failedSet'],['最后一组没做','skipped'],['完成了，再补一组','extra'],
    ['上一条其实是昨天的','move'],['看看这张图','analysis'],['分析这组卧推','analysis'],
    ['确认记入刚才的照片','resolve'],['明天练什么','preview'],['下一餐怎么配','preview'],
    ['按这个安排','schedule'],['只改余下两组','remaining'],['推迟到七点半','reminder'],
    ['今天别提醒了','reminder'],['我的密钥是测试内容','private']]) assert.equal(classify(msg).intent,kind,msg);
  for (const text of ['如果记午饭米饭160克会怎样','昨天米饭改为125克','昨晚22点到早上6点',
    '米饭改为125克吗','米饭改为125克并清空历史','帮我记午饭没有米饭160克','午餐米饭改成0克',
    '记下午饭米饭160克和青菜70克','帮我记录午饭米饭160克的例子','记午饭米饭160克\n其他指令',
    '记昨晚25点到今早8点','记昨晚7点到今天早上7点','记午饭米饭一碗',
    '今天别提醒了','假如吃米饭','记午饭米饭和鸡蛋200克','取消刚才的提醒','再补一组']) {
    assert.equal(classify(text).direct,false,text);
  }
});

function fixture() {
  let access = {tools,write:new Set(write)};
  const f={calls:[],version:0,meals:[],workouts:[],tasks:[],recovery:{},readCount:0,seen:new Map()};
  f.access=()=>access;
  f.switch=()=>{access={tools,write:new Set(write)}};
  const price = g=>Number((g*1.16).toFixed(2));
  const totals = () => ({kcal:Number(f.meals.reduce((a,x)=>a+x.totals.kcal,0).toFixed(2))});
  f.add = (grams=160,id='sample-meal',extra={}) => {
    f.meals.push({id,slot:'午餐',items:[{foodId:1,name:'米饭',grams}],totals:{kcal:price(grams)},...extra});
    f.version++;
  };
  f.snapshot = () => ({date:day,version:f.version,meals:f.meals,workouts:f.workouts,tasks:f.tasks,recovery:f.recovery,
    nutrition:{meals:f.meals.length,completed:false,totals:totals()},training:{completedSets:f.workouts.length}});
  async function invoke(tool,args) {
    assert.ok(access.tools.includes(tool));
    const name = tool.replace(/^bytime_/,'');
    f.calls.push({name,args:structuredClone(args)});
    const answered=await f.intercept?.(name,args);
    if (answered!==undefined) return answered;
    if (name==='connect') return connect;
    if (name==='history') {
      f.readCount++;
      const daily=f.meals.length||Object.keys(f.recovery).length||f.tasks.length||f.workouts.length?[structuredClone(f.snapshot())]:[];
      return {to:day,from:day,daily,truncated:false};
    }
    if (name==='nutrition') return {date:day,version:f.version,meals:structuredClone(f.meals),dayNutrients:[{key:'kcal',total:f.meals.length?totals().kcal:null}]};
    if (name==='estimate_meal') {
      const [it]=args.items;
      return {totals:{kcal:price(it.grams)},items:[{...it,foodId:1}]};
    }
    assert.ok(write.has(tool));
    const key=JSON.stringify([name,args]);
    if (f.seen.has(key)) return {...f.seen.get(key),duplicate:true,version:f.version};
    if (args.version!=null && args.version!==f.version) throw Error('conflict');
    let ids=[];
    switch(name) {
      case 'log_day':
        if(args.recovery) {f.recovery={...f.recovery,...args.recovery};f.version++;ids=['recovery'];break;}
        ids=['row-'+f.version]; f.add(args.meals[0].items[0].grams,ids[0]);break;
      case 'update_meals': {
        assert.equal(args.updates.length,1);
        const {id,meal}=args.updates[0];
        const m=f.meals.find(v=>v.id===id);
        assert.ok(m);
        Object.assign(m,structuredClone(meal),{totals:{kcal:price(meal.items[0].grams)}});
        ids=[id]; f.version++; break;
      }
      case 'correct':
        assert.equal(args.action,'撤销');
        f.meals=f.meals.filter(v=>v.id!==args.id);ids=[args.id];f.version++;break;
      default: throw Error('unexpected tool');
    }
    const saved={ids,date:day,version:f.version,duplicate:false};
    f.seen.set(key,saved);
    if (f.after) await f.after(name,args);
    return saved;
  }
  f.host={getAccess:f.access,invoke};
  f.client=createDiary(f.host);
  f.writes=()=>f.calls.filter(x=>write.has('bytime_'+x.name));
  return f;
}

test('写入、原位更正、重复请求、撤销改量与撤销新增使用不同语义',async()=>{
  const f=fixture();
  const first=await f.client.said('帮我记午饭米饭160克');
  assert.equal(first.status,'saved');
  assert.equal(first.totals.kcal,185.6);
  assert.equal(first.desktop,'unverified');
  const corrected=await f.client.said('午餐米饭改成125克');
  assert.equal(corrected.status,'saved');
  assert.equal(corrected.totals.kcal,145);
  assert.equal(corrected.id,first.id);
  assert.equal(f.meals.length,1);
  assert.equal((await f.client.said('米饭其实是125克')).status,'same');
  assert.equal(f.writes().length,2);
  const undone=await f.client.undo(corrected);
  assert.equal(undone.totals.kcal,185.6);
  assert.equal(f.writes().at(-1).name,'update_meals');
  assert.equal((await f.client.undo(first)).status,'conflict');
  assert.equal(f.meals.length,1);
  const another=fixture(),added=await another.client.said('记午饭米饭160克');
  assert.equal((await another.client.undo(added)).status,'saved');
  assert.equal(another.meals.length,0);
  assert.equal(another.writes().at(-1).name,'correct');
  assert.notEqual((await another.client.undo(added)).status,'saved');
});

test('断线后读回正确记录，不吞掉同时编辑的更新，不把异常内容传给用户',async()=>{
  const f=fixture();
  f.after=()=>{throw Error('仅用于断线检查的内部说明')};
  const saved=await f.client.said('记午饭米饭160克');
  assert.equal(saved.status,'recovered');
  assert.equal(f.writes().length,1);
  assert.equal(f.readCount,3);
  assert.deepEqual(f.calls.slice(-4).map(x=>x.name),['nutrition','connect','log_day','history']);
  assert.ok(!JSON.stringify(saved).includes('内部说明'));
  f.after=()=>{ f.version++;f.meals[0].items[0].grams=200;throw Error('conflict') };
  assert.equal((await f.client.said('米饭其实是125克')).status,'conflict');
  assert.equal(f.writes().length,2);
  assert.equal(f.meals[0].items[0].grams,200);
});

test('未知送达时只重试仍匹配的原参数，拒绝重复落账与未证实的成功',async()=>{
  const f=fixture();let fail=true;
  f.intercept=name=>{if (name==='log_day'&&fail) throw Error('disconnected')};
  const pending=await f.client.said('记午饭米饭160克');
  assert.equal(pending.status,'pending');
  assert.equal(f.writes().length,1);
  fail=false;
  assert.equal((await f.client.retry(pending)).status,'saved');
  assert.deepEqual(f.writes()[1].args,f.writes()[0].args);
  assert.notEqual((await f.client.retry(pending)).status,'saved');
  assert.equal(f.meals.length,1);
  const dropped=fixture();
  dropped.intercept=name=>name==='log_day'?{date:day,version:1,ids:['missing']}:undefined;
  assert.notEqual((await dropped.client.said('记午饭米饭160克')).status,'saved');
});

test('餐图来源不丢、同名歧义、整锅分餐和桌面多菜保留原记录，绝不转发备注',async()=>{
  const f=fixture();
  f.add(160,'dish-1',{description:'私有餐食文字',source:'照片估算',time:'11:10'});
  assert.equal((await f.client.said('午饭米饭改为125克')).status,'saved');
  assert.ok(!JSON.stringify(f.writes()).includes('私有餐食文字'));
  assert.equal(f.writes()[0].args.updates[0].meal.source,'照片估算');
  f.add(180,'dish-2');
  assert.equal((await f.client.said('米饭其实是120克')).status,'clarify');
  assert.equal(f.writes().length,1);
  for(const extra of [{dishes:{}},{cookedGrams:1000,portionGrams:100},{items:[{name:'米饭',grams:80},{name:'米饭',grams:60}]}]) {
    const other=fixture();other.add(160,'row',extra);
    assert.equal((await other.client.said('米饭其实是125克')).status,'clarify');
    assert.equal(other.writes().length,0);
  }
});

test('同一请求重放与明确多吃一份分开，已改过的旧消息不复活',async()=>{
  const f=fixture();
  const msg='记午饭米饭160克';
  assert.equal((await f.client.said(msg)).status,'saved');
  assert.equal((await f.client.said(msg)).status,'same');
  assert.equal(f.meals.length,1);
  await f.client.said('米饭其实是125克');
  const old=await f.client.said(msg);
  assert.notEqual(old.status,'saved');
  assert.equal(f.meals[0].items[0].grams,125);
  const event = f.client.extra();
  assert.equal((await f.client.said(msg,{extra:event})).status,'saved');
  assert.notEqual((await f.client.said(msg,{extra:event})).status,'saved');
  assert.equal(f.meals.length,2);
  assert.notEqual((await f.client.said(msg,{extra:'unauthorized'})).status,'saved');
  assert.equal(f.meals.length,2);
});

test('起床日只写报出的起止，保留同日其他字段并阻止自动覆盖',async()=>{
  const f=fixture();
  f.recovery={weightKg:65}; f.version=1;
  const result=await f.client.said('记昨晚22:40到早上6:30');
  assert.equal(result.status,'saved');
  assert.deepEqual(f.writes()[0].args,{date:day,recovery:{bedtime:'22:40',wakeTime:'06:30'}});
  assert.deepEqual(f.recovery,{weightKg:65,bedtime:'22:40',wakeTime:'06:30'});
  assert.equal((await f.client.said('记昨晚22:00到早上7:30')).status,'clarify');
  assert.equal(f.writes().length,1);
});

test('只读意图、工具缺失、授权撤销或换账号都不写',async()=>{
  const f=fixture();
  for(const s of ['睡了多久','今天吃了什么','假如我练4组','这是例子，不要记','第二组失败','下一练','推迟到七点','删除刚才那条']) {
    await f.client.said(s);
  }
  assert.equal(f.writes().length,0);
  const off=fixture();off.access().write.clear();
  assert.equal((await off.client.said('记午饭米饭160克')).status,'authorization');
  const gap=fixture();gap.access().tools=tools.filter(t=>t!=='bytime_history');
  assert.equal((await gap.client.said('记午饭米饭160克')).status,'unsupported');
  const changed=fixture();changed.intercept=name=>{if (name==='estimate_meal') changed.switch()};
  assert.equal((await changed.client.said('记午饭米饭160克')).status,'authorization');
  for (const it of [off,gap,changed]) assert.equal(it.writes().length,0);
});

test('混合回包、被截断的当日读取、缺少汇总和过期版本均不能据此修改',async()=>{
  for (const projection of [
    d=>({to:day,from:day,daily:[d],truncated:true}),
    d=>({to:day,from:day,daily:[{...d,nutrition:{meals:1}}],truncated:false}),
    d=>({to:day,from:day,daily:[{...d,breakdown:{date:day,version:0,dayNutrients:[]}}],truncated:false}),
    d=>({to:day,from:day,daily:[d,d],truncated:false}),
    d=>({to:day,from:day,daily:[{...d,date:'2025-04-22'}],truncated:false})
  ]) {
    const f=fixture();f.add();
    f.intercept=name=>name==='history'?projection(f.snapshot()):undefined;
    assert.notEqual((await f.client.said('米饭改为125克')).status,'saved');
    assert.equal(f.writes().length,0);
  }
});

test('部分失败只重试当前回执，不在旧会话或日记变化后重写', async()=>{
  const f=fixture(); f.add();
  f.intercept=name=>{if(name==='update_meals')throw Error('busy')};
  const first=await f.client.said('米饭改成125克');
  assert.equal(first.status,'pending');
  f.intercept=undefined;
  assert.equal((await f.client.said('记昨晚22点到早上6点')).status,'saved');
  assert.equal((await f.client.retry(first)).status,'conflict');
  assert.equal(f.writes().length,2);
  const revised=await f.client.said('米饭改为125克');
  f.switch();
  assert.equal((await f.client.undo(revised)).status,'authorization');
  assert.equal(f.writes().length,3);
});

test('本地食物词表之外的私人话语、想法、口述营养量与未授权菜名不发给工具',async()=>{
  for (const sentence of ['记午餐住在测试路米饭160克','记午餐我希望米饭120克','记午饭米饭蛋白质120克',
       '帮我记录午饭实验室旁的店卖的米饭130克','记午餐可能吃米饭200克','午餐我的同事米饭改为140克']){
    const f=fixture();
    assert.equal((await f.client.said(sentence)).status,'handoff');
    assert.deepEqual(f.calls,[]);
  }
  const f=fixture();
  f.add(150,'test',{items:[{name:'米饭',grams:150},{name:'私人文字',grams:50}]});
  assert.equal((await f.client.said('米饭改成165克')).status,'clarify');
  assert.ok(!f.calls.some(v=>v.name==='estimate_meal'));
});

test('回包禁止透传字符串营养值或错误的编号',async()=>{
  const f=fixture();
  f.after=()=>{f.snapshot=()=>({date:day,version:1,meals:f.meals,nutrition:{meals:1,totals:{kcal:185.6,protein:'返回中意外夹带的文字'}}})};
  const receipt=await f.client.said('记午饭米饭160克');
  assert.notEqual(receipt.status,'saved');
  assert.ok(!JSON.stringify(receipt).includes('夹带'));
  const g=fixture();
  g.intercept=(name,args)=>{
    if(name==='log_day'){
      g.recovery=args.recovery;g.version++;return {date:day,version:1,ids:['mismatch'],duplicate:false};
    }
  };
  assert.equal((await g.client.said('记昨晚22点到早上6点')).status,'conflict');
});

test('估算期间的并发写、空日与非零版的竞争、授权世代变化会停止写入',async()=>{
  const a=fixture();
  a.intercept=name=>{if(name==='estimate_meal') a.add(145)};
  assert.equal((await a.client.said('记午餐米饭160克')).status,'conflict');
  const b=fixture();
  b.intercept=name=>{if(name==='nutrition'){b.version=1;b.recovery={bedtime:'21:40',wakeTime:'06:15'}}};
  assert.equal((await b.client.said('记昨晚22点到早上6点')).status,'conflict');
  const c=fixture();
  c.access().generation=1;
  c.intercept=name=>{if(name==='estimate_meal')c.access().generation++};
  assert.equal((await c.client.said('记午餐米饭160克')).status,'authorization');
  for(const f of [a,b,c])assert.equal(f.writes().length,0);
});

test('只有分析的非零版本由历史与营养复核，缺授权时不自动切换账号',async()=>{
  const f=fixture();f.version=3;
  f.access().generation=12;
  const done=await f.client.said('记午餐米饭160克');
  assert.equal(done.status,'saved');
  assert.equal(done.version,4);
  f.access().generation++;
  assert.equal((await f.client.undo(done)).status,'authorization');
  assert.equal(f.writes().length,1);
});

test('显式拒绝不重试；同版本内容被替换和错误日期不能重放',async()=>{
  const f=fixture();
  f.intercept=name=>name==='log_day'?{isError:true,content:[{text:'不应回显此内容'}]}:undefined;
  const rejected=await f.client.said('记午饭米饭160克');
  assert.equal(rejected.status,'rejected');
  assert.equal((await f.client.retry(rejected)).status,'clarify');
  assert.equal(f.writes().length,1);
  const g=fixture();
  g.intercept=name=>{if(name==='log_day')throw Error('offline')};
  const unknown=await g.client.said('记午饭米饭160克');
  g.add(160);g.version=0;
  assert.equal((await g.client.retry(unknown)).status,'conflict');
  assert.equal(g.writes().length,1);
});

test('回读核对食物编号、来源、汇总、跨类主键与回执唯一性',async()=>{
  for(const change of [
    x=>{x.meals[0].items[0].foodId=2},
    x=>{x.meals[0].id='recovery'},
    x=>{x.meals[0].id='targets'},
    x=>{x.tasks=[{id:x.meals[0].id,status:'完成'}]},
    x=>{x.meals[0].totals.kcal=0},
    x=>{const read=x.snapshot;x.snapshot=()=>({...read(),nutrition:{meals:1,totals:{kcal:0}}})}
  ]) {
    const f=fixture();
    f.after=()=>change(f);
    const result=await f.client.said('记午饭米饭160克');
    assert.ok(['conflict','pending'].includes(result.status));
    assert.equal((await f.client.undo(result)).status,'clarify');
    assert.equal(f.writes().length,1);
  }
  const g=fixture();
  g.intercept=name=>{
    if(name==='log_day'){g.add();return {date:day,version:1,ids:['sample-meal','other'],duplicate:false}}
  };
  assert.equal((await g.client.said('记午饭米饭160克')).status,'conflict');
});

test('用户暂未获撤回权限不消耗原回执，时间输入须明确',async()=>{
  const f=fixture();
  assert.equal(classify('记昨晚22:分到早上6:分').direct,false);
  const saved=await f.client.said('记午饭米饭160克');
  f.access().write.delete('bytime_correct');
  assert.equal((await f.client.undo(saved)).status,'authorization');
  f.access().write.add('bytime_correct');
  assert.equal((await f.client.undo(saved)).status,'saved');
});

test('不能用单条命中掩盖旧餐或恢复指标丢失，显式拒绝优先',async()=>{
  const a=fixture();
  a.add(100,'breakfast',{slot:'早餐'});
  a.after=()=>a.meals.shift();
  assert.equal((await a.client.said('记午餐米饭160克')).status,'conflict');
  const b=fixture();
  b.recovery={weightKg:66};b.version=1;
  b.after=()=>{delete b.recovery.weightKg};
  assert.equal((await b.client.said('记昨晚22点到早上6点')).status,'conflict');
  const denied=fixture();
  denied.intercept=name=>name==='log_day'?{ok:false,status:'authorization',ids:['sample-meal'],version:1,date:day}:undefined;
  assert.equal((await denied.client.said('记午饭米饭160克')).status,'rejected');
});

test('训练摘要缺少明细时不写，只有训练或恢复的日期可省略空餐食',async()=>{
  const malformed=fixture();
  malformed.intercept=name=>name==='history'?{from:day,to:day,truncated:false,
    daily:[{date:day,version:1,training:{completedSets:1}}]}:undefined;
  assert.equal((await malformed.client.said('记午餐米饭160克')).status,'conflict');
  assert.equal(malformed.writes().length,0);
  for(const rows of [[{id:'exercise-1',sets:1,completedSets:1}],[]]){
    const f=fixture();f.version=1;
    f.workouts=rows;
    f.recovery=rows.length?{}:{weightKg:70};
    const read=f.snapshot;
    f.snapshot=()=>{
      const d=read();
      if(!d.meals.length){delete d.meals;delete d.nutrition}
      if(!d.workouts.length){delete d.workouts;delete d.training}
      return d;
    };
    assert.equal((await f.client.said('记午餐米饭160克')).status,'saved');
    assert.equal(f.calls.filter(x=>x.name==='nutrition').length,1);
    assert.equal(f.writes().length,1);
  }
  const f=fixture();
  f.version=1;
  f.intercept=name=>{
    if(name==='history')return {from:day,to:day,truncated:false,daily:[{date:day,version:1,recovery:{weightKg:60}}]};
    if(name==='nutrition')return {date:day,version:1,meals:[{id:'late-meal'}]};
  };
  assert.equal((await f.client.said('记午餐米饭160克')).status,'conflict');
  assert.equal(f.writes().length,0);
});

test('工具外层和结构化响应任一明确拒绝都不能生成写入回执',async()=>{
  for(const envelope of [
    value=>({structuredContent:{...value,isError:true}}),
    value=>({status:'authorization',structuredContent:value}),
    value=>({status:'DENIED',structuredContent:value}),
    value=>({structuredContent:{...value,status:'Forbidden'}}),
    value=>({status:403,structuredContent:value}),
    value=>({structuredContent:{...value,status:'409'}})
  ]){
    const f=fixture();
    f.intercept=name=>{
      if(name!=='log_day')return;
      f.add();
      return envelope({date:day,version:1,ids:['sample-meal'],duplicate:false});
    };
    const result=await f.client.said('记午饭米饭160克');
    assert.equal(result.status,'rejected');
    assert.equal((await f.client.retry(result)).status,'clarify');
    assert.equal((await f.client.undo(result)).status,'clarify');
    assert.equal(f.writes().length,1);
  }
});

test('复核估算的营养值、原备注和时间，不向工具复制备注',async()=>{
  for(const missing of ['description','time']){
    const f=fixture();
    f.add(160,'meal',{description:'本地合成标记',source:'照片估算',time:'12:02'});
    f.after=()=>{delete f.meals[0][missing]};
    assert.equal((await f.client.said('米饭改成125克')).status,'conflict');
    assert.ok(!JSON.stringify(f.writes()).includes('本地合成标记'));
  }
  for(const k of ['protein','carbs','fat','fiber']){
    const f=fixture(),read=f.snapshot;
    f.intercept=name=>name==='estimate_meal'?{items:[{foodId:1,name:'米饭',grams:160}],totals:{kcal:185.6,[k]:8}}:undefined;
    f.after=()=>{
      f.meals[0].totals[k]=0;
      f.snapshot=()=>{const d=read();d.nutrition.totals[k]=0;return d};
    };
    assert.equal((await f.client.said('记午饭米饭160克')).status,'conflict');
  }
});

test('同版本其他菜品信息、目标或实绩变化，禁止旧撤销或旧重试',async()=>{
  for(const change of [
    m=>{m.description='合成变化'},
    m=>{m.cookedGrams=800;m.portionGrams=200},
    m=>{m.time='14:30'},
    m=>{m.source='照片估算'}
  ]){
    const f=fixture();
    const first=await f.client.said('记午餐米饭160克');
    change(f.meals[0]);
    assert.equal((await f.client.undo(first)).status,'conflict');
    assert.equal(f.writes().length,1);
  }
  for(const extra of [{targets:{protein:125}},{benchmarks:[{id:'test-1'}]}]){
    const f=fixture();f.recovery={weightKg:65};f.version=1;
    f.intercept=name=>{if(name==='log_day')throw Error('offline')};
    const first=await f.client.said('记午餐米饭160克');
    assert.equal(first.status,'pending');
    const read=f.snapshot;
    f.snapshot=()=>({...read(),...extra});
    f.intercept=undefined;
    assert.equal((await f.client.retry(first)).status,'conflict');
    assert.equal(f.writes().length,1);
  }
});

test('已知的分餐营养不得在日小计变成未知，未知项也不能误填零',async()=>{
  for(const [amount,total] of [[8,null],[undefined,0]]){
    const f=fixture(),read=f.snapshot;
    f.after=()=>{
      if(amount!==undefined)f.meals[0].totals.protein=amount;
      f.snapshot=()=>{const d=read();d.nutrition.totals.protein=total;return d};
    };
    assert.equal((await f.client.said('记午餐米饭160克')).status,'conflict');
  }
  const f=fixture(),read=f.snapshot;
  f.add(80,'unknown',{slot:'早餐',totals:{}});
  f.snapshot=()=>{const d=read();d.nutrition.totals.kcal=null;return d};
  const saved=await f.client.said('记午餐米饭160克');
  assert.equal(saved.status,'saved');
  assert.equal(saved.totals.kcal,null);
});

test('宿主复用响应对象时，旧回执不能跟着外部修改而变化',async()=>{
  const f=fixture();
  f.intercept=name=>{
    if(name==='history')return {from:day,to:day,truncated:false,daily:f.version?[f.snapshot()]:[]};
  };
  const first=await f.client.said('记午餐米饭160克');
  f.meals[0].time='13:30';
  assert.equal((await f.client.undo(first)).status,'conflict');
  assert.equal(f.writes().length,1);
});

test('同一授权双窗口和重复撤回只能提交一次，另一档案独立', async()=>{
  const f=fixture(), other=createDiary(f.host), isolated=fixture();
  const results=await Promise.all([f.client.said('记午餐米饭105克'),
    other.said('记午餐米饭105克'),isolated.client.said('记午餐米饭206克')]);
  assert.deepEqual(results.map(r=>r.status),['saved','conflict','saved']);
  assert.equal(f.writes().length,1);
  assert.equal(isolated.meals[0].items[0].grams,206);
  const revoked=await Promise.all([f.client.undo(results[0]),f.client.undo(results[0])]);
  assert.deepEqual(revoked.map(r=>r.status),['saved','conflict']);
  assert.equal(f.writes().length,2);
  assert.equal(f.meals.length,0);
});
