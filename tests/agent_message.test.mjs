import test from 'node:test';
import assert from 'node:assert/strict';
import {scenario,part,today,yesterday} from './agent_scenario.mjs';
import {createAgent} from '../integrations/chatgpt/diary-agent.mjs';

const yes={confirm:true};
const change={intent:'portion',mode:'apply',foodId:1,slot:'午餐',grams:150};
const meal={intent:'meal',mode:'apply',slot:'午餐',items:[{foodId:1,grams:200,basis:'熟重'},{foodId:2,grams:120}]};
const again={intent:'repeat',mode:'apply'};

test('单次对话中的原餐只定位一次，确认仍复查原日记快照和餐食数值',async()=>{
  const f=scenario(),a=createAgent(f.host);
  f.log();
  const p=await a.prepare(change);
  assert.deepEqual(f.calls.map(c=>c.name),['connect','history','estimate_meal']);
  f.calls.length=0;
  const r=await a.confirm(p,yes);
  assert.equal(r.status,'saved');
  assert.deepEqual(f.calls.map(c=>c.name),['connect','estimate_meal','history','connect','update_meals','history']);
  f.calls.length=0;
  const withChanges=await a.prepare({...change,grams:120});
  f.day().meals[0].description='后改的一句内容';
  assert.equal((await a.confirm(withChanges,yes)).status,'conflict');
  assert.equal(f.writes().length,0);
});

test('每条消息的确认独立，读回时补给的确认不能倒灌，发送前取消立即生效',async()=>{
  for(const start of [false,true]){
    const f=scenario(),a=createAgent(f.host),approval={confirm:start};
    const p=a.execute(meal,approval);
    approval.confirm=!start;
    const r=await p;
    assert.ok(['authorization','preview'].includes(r.status));
    assert.equal(f.writes().length,0);
  }
  for(const request of [meal,change]){
    const f=scenario(),a=createAgent(f.host),approval={confirm:true};
    if(request===change)f.log();
    const p=await a.prepare(request);
    f.before=name=>{if(name==='estimate_meal')approval.confirm=false};
    const r=await a.confirm(p,approval);
    assert.equal(r.status,'authorization');assert.equal(f.writes().length,0);
  }
});

test('缺少再次实吃编号字段时不允许发出可能重记的请求',async()=>{
  const f=scenario(),a=createAgent(f.host),first=await a.execute(meal,yes);
  delete f.access().inputSchemas.bytime_log_day.properties.occurrence;
  assert.equal((await a.execute(again,yes,first)).status,'unsupported');
  assert.equal(f.writes().length,1);
});

test('确认、回执丢失和读图表分别核对，同一次回读一并返回图表，断线只恢复未完成步骤',async()=>{
  const f=scenario(),a=createAgent(f.host);
  let waiting=false,reads=0;
  f.before=(name)=>{
    if(name==='log_day')waiting=true;
    if(waiting&&name==='history'&&++reads===1)throw Error('合成断网');
  };
  const pending=await a.execute(meal,yes);
  assert.equal(pending.status,'pending');
  assert.equal(f.writes().length,1);assert.equal(f.day().meals.length,1);
  const recovery=await a.retry(pending,yes);
  assert.equal(recovery.status,'recovered');
  assert.equal(recovery.chart.actual.kcal,430);assert.equal(f.writes().length,1);
  assert.equal((await a.retry(pending,yes)).status,'clarify');

  reads=0;
  f.before=name=>{if(name==='update_meals')waiting=false;
    if(name==='history'&&!waiting&&++reads>1)throw Error('不允许再读一次已经核对过的日记')};
  const r=await a.execute(change,yes);
  assert.equal(r.status,'saved');assert.equal(r.chart.actual.kcal,372);
  assert.equal(reads,1);
});

test('明确重记的首次请求未送达，只重试原编号并以最终版本为准',async()=>{
  const f=scenario(),a=createAgent(f.host),r=await a.execute(meal,yes);
  f.before=(name)=>{if(name==='log_day')throw Error('合成中断')};
  const p=await a.execute(again,yes,r);
  assert.equal(p.status,'pending');assert.equal(f.day().meals.length,1);
  f.before=null;
  const done=await a.retry(p,yes);
  assert.equal(done.status,'saved');assert.deepEqual(f.writes()[1].args,f.writes()[2].args);
  assert.equal(done.chart.actual.kcal,860);assert.equal(done.chart.version,2);
});

test('旧服务只交付能核对的字段，授权、账户或跨日有变化则取消旧预览',async()=>{
  const legacy=scenario();delete legacy.access().inputSchemas;
  const r=await createAgent(legacy.host).execute(meal,yes);
  assert.equal(r.status,'saved');assert.equal(Object.hasOwn(legacy.writes()[0].args,'version'),false);
  for(const change of [f=>f.switch(),f=>f.today='2026-06-22',f=>f.access().write.clear(),
      f=>f.access().generation++,f=>f.day().version++,f=>f.day().tasks[0].meal.items[0].grams++]){
    const f=scenario(),a=createAgent(f.host);f.plan();
    const p=await a.prepare(meal);assert.equal(p.status,'preview');
    change(f);
    assert.ok(['conflict','authorization'].includes((await a.confirm(p,yes)).status));
    assert.equal(f.writes().length,0);
  }
});

test('预览只允许已确认的食物口径，不外送原备注、设备字段或额外参数',async()=>{
  const f=scenario(),a=createAgent(f.host);
  const raw={foodId:1171077,basis:'生重',grams:120};
  for(const item of [{...raw,basis:'熟重'},{...raw,grams:-2},{...raw,grams:1.234},
      {...raw,photo:'附件'},{...raw,name:'未知名称'},{...raw,foodId:999999}]){
    assert.equal((await a.execute({...meal,items:[item]},yes)).status,'clarify');
  }
  let reads=0;
  const q={...meal,get biography(){reads++;return '不应读取'}};
  assert.equal((await a.execute(q,yes)).status,'clarify');assert.equal(reads,0);
  assert.equal(f.writes().length,0);
  const r=await a.execute({...meal,items:[raw,{foodId:1,grams:200}]},yes);
  assert.equal(r.status,'saved');assert.equal(r.chart.actual.kcal,376);
  assert.match(f.day().meals[0].description,/生鸡胸肉（生重）/);
  assert.equal((await a.execute({...change,foodId:1171077,basis:'生重',grams:110},yes)).chart.actual.kcal,364);
});

test('同编号最新历史中食材分量、蛋白质或日期已变，不接受模糊成功',async()=>{
  for(const change of [row=>row.items[0].grams++,row=>row.items[0].date=yesterday,row=>row.totals.protein++]){
    const f=scenario(),a=createAgent(f.host);
    f.after=name=>{if(name==='log_day')change(f.day().meals[0])};
    assert.equal((await a.execute(meal,yes)).status,'conflict');
    assert.equal(f.writes().length,1);
  }
});

test('午餐米饭改成 150 克，今天还剩多少热量？只改原餐并按回读版本回答',async()=>{
  const f=scenario(),id=f.log([part(1,200),part(2,120)],'午餐',today,{description:'私密描述',source:'照片估算',reviewSync:true});
  f.plan();
  const a=createAgent(f.host),r=await a.execute(change,yes);
  assert.equal(r.status,'saved');
  assert.equal(r.id,id);assert.equal(r.version,3);
  assert.deepEqual(r.chart.actual,{kcal:372,protein:41.1,carbs:38.85,fat:4.77});
  assert.deepEqual(r.chart.remaining,{kcal:1828,protein:108.9,carbs:221.15,fat:75.23});
  assert.equal(r.chart.reserved.kcal,700);
  assert.equal(r.chart.available.kcal,1128);
  assert.equal(r.chart.version,r.version);assert.equal(r.chart.date,today);assert.deepEqual(r.chart.mealIds,[id]);
  assert.match(r.syncNotice,/重新核对/);
  assert.equal(f.day().meals.length,1);assert.equal(f.day().meals[0].reviewSync,undefined);
  assert.deepEqual(f.writes().map(w=>w.name),['update_meals']);
  assert.equal(f.writes()[0].args.updates[0].id,id);assert.equal(f.writes()[0].args.version,2);
  const calls=f.calls.map(c=>c.name),at=calls.indexOf('update_meals');
  assert.equal(calls[0],'connect');assert.ok(calls.slice(0,at).includes('estimate_meal'));
  assert.deepEqual(calls.slice(at-2,at+2),['history','connect','update_meals','history']);
  assert.doesNotMatch(JSON.stringify([r,f.calls]),/私密描述/);
  const back=await a.undo(r,yes);
  assert.equal(back.status,'saved');assert.equal(back.chart.actual.kcal,430);assert.equal(back.version,4);
  assert.equal(back.chart.available.kcal,1070);
});

test('如果把米饭改为 150 克，今天还剩多少？假设没有确认能力，未授权的动作只预览',async()=>{
  const f=scenario();f.log();f.plan();
  const a=createAgent(f.host),original=structuredClone(f.day());
  const p=await a.execute({...change,mode:'simulate'},yes);
  assert.equal(p.status,'preview');assert.equal(p.writable,false);
  assert.equal(p.chart.remaining.kcal,1968);assert.equal(p.forecast.remaining.kcal,2026);
  assert.equal(p.forecast.available.kcal,1326);
  for(const draft of [p,structuredClone(p)])assert.notEqual((await a.confirm(draft,yes)).status,'saved');
  assert.equal((await a.execute(change)).status,'preview');
  assert.deepEqual(f.day(),original);assert.equal(f.writes().length,0);
});

test('帮我记午餐米饭 200 克和鸡胸肉 120 克，一条含两项并完成唯一用餐任务',async()=>{
  const f=scenario(),id=f.plan([part(1,200)],'午餐');f.plan();
  const a=createAgent(f.host),r=await a.execute(meal,yes);
  assert.equal(r.status,'saved');assert.equal(f.writes().length,1);
  const [record]=f.day().meals;
  assert.equal(record.id,r.id);assert.equal(f.day().meals.length,1);
  assert.equal(f.day().tasks[0].status,'完成');assert.equal(r.taskId,id);
  assert.equal(f.writes()[0].args.version,2);assert.equal(f.writes()[0].args.taskId,id);
  assert.deepEqual(record.items,[part(1,200),part(2,120)]);assert.match(record.description,/米饭（熟重）/);
  assert.deepEqual(r.chart.actual,{kcal:430,protein:42.4,carbs:51.8,fat:4.92});
  assert.equal(r.chart.reserved.kcal,700);assert.equal(r.chart.available.kcal,1070);
  assert.equal((await a.execute(meal,yes)).status,'same');assert.equal(f.writes().length,1);
  const back=await a.undo(r,yes);
  assert.equal(back.status,'saved');
  assert.equal(back.chart.reserved.kcal,932);assert.equal(f.day().tasks[0].status,'待办');
  assert.equal(f.day().meals.length,0);
});

test('刚才改的是昨天午餐，今天那份别动。两天都预览，不做一半',async()=>{
  const f=scenario();const id=f.log(),other=f.log([part(1,100)],'午餐',yesterday);
  const a=createAgent(f.host),r=await a.execute(change,yes);
  const move={intent:'retarget',date:yesterday,mode:'preview'};
  const p=await a.execute(move,yes,r);
  assert.equal(p.status,'preview');assert.equal(p.writable,false);
  assert.deepEqual(p.days.map(d=>[d.date,d.version,d.id,d.before.meal.items[0].grams,d.after.meal.items[0].grams]),
    [[today,2,id,150,200],[yesterday,1,other,100,150]]);
  assert.notEqual((await a.confirm(p,yes)).status,'saved');
  assert.notEqual((await a.execute(move,yes,structuredClone(r))).status,'preview');
  assert.equal(f.writes().length,1);assert.equal(f.day(yesterday).version,1);
  f.log([part(3,50)],'晚餐');
  assert.equal((await a.execute(move,yes,r)).status,'conflict');
});

test('跟刚才一样再吃一份。显式再吃与消息重放、回执丢失分开',async()=>{
  const f=scenario(),a=createAgent(f.host),r=await a.execute(meal,yes);
  assert.equal((await a.execute(again,yes)).status,'clarify');
  let lose=true;f.after=name=>{if(lose&&name==='log_day'){lose=false;throw Error()}};
  const more=await a.execute(again,yes,r);
  assert.equal(more.status,'recovered');assert.equal(more.chart.actual.kcal,860);
  assert.equal(f.writes().length,2);assert.equal(f.day().meals.length,2);
  assert.ok(f.writes()[1].args.occurrence);assert.notEqual(f.writes()[0].args.occurrence,f.writes()[1].args.occurrence);
  assert.notEqual((await a.execute(again,yes,r)).status,'saved');
  assert.equal(f.writes().length,2);
  const third=await a.execute(again,yes,more);
  assert.equal(third.status,'saved');assert.equal(third.chart.actual.kcal,1290);
  assert.equal((await a.execute(change,yes)).status,'clarify');
  assert.equal((await a.execute({...change,mealNumber:2},yes)).id,more.id);
});
