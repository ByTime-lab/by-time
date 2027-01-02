// Synthetic adapter only. The compiled-service contract separately tests SQLite.
import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {scenario,part,today,yesterday} from './agent_scenario.mjs';
import {createAgent} from '../integrations/chatgpt/diary-agent.mjs';
import {values} from '../integrations/chatgpt/diary-food.mjs';

const tools=JSON.parse(readFileSync(new URL('../integrations/chatgpt/tools.json',import.meta.url))).tools;
const schema=tools.find(t=>t.name==='bytime_update_meals').inputSchema;
const yes={confirm:true},move={intent:'retarget',mode:'preview',date:yesterday};
const change={intent:'portion',mode:'apply',slot:'午餐',foodId:1,grams:150};
const fixture=async(legacyDay)=>{
  const f=scenario(),{invoke}=f.host;
  f.schema=structuredClone(schema);
  f.access().inputSchemas.bytime_update_meals=f.schema;
  f.support=true;
  const saved=new Map();
  f.log([part(1,200.23),part(3,50)],'午餐',today,{source:'照片估算',description:'私有原文甲',time:'12:20'});
  f.log([part(1,200),part(2,120)],'午餐',yesterday,{description:'私有原文乙',time:'12:15'});
  f.plan([part(15,120)],'晚餐');
  f.requests=[];
  f.host.invoke=async (name,q,owner)=>{
    if(name!=='bytime_update_meals'||!q.retarget){
      const r=await invoke(name,q,owner);
      if(name==='bytime_connect'&&f.support)r.desktopSync={mealRetarget:'atomic/1'};
      return r;
    }
    assert.equal(owner,f.access());
    f.requests.push(structuredClone(q));
    const p=q.retarget,key=JSON.stringify(q);
    if(saved.has(key))return {...saved.get(key),duplicate:true};
    if(f.preempt)throw new Error('未到达');
    const undo=p.action==='undo';
    const days=[{date:q.date,id:p.id,version:q.version+1},{date:p.date,id:p.targetId,version:p.version+1}];
    const ack={days,action:p.action,requestId:p.requestId,duplicate:false};
    for(const [index,d] of days.entries()){
      const row=f.day(d.date).meals.find(m=>m.id===d.id);
      row.items[0].grams=index?(undo?p.priorGrams:p.grams):(undo?p.grams:p.restoreGrams);
      row.totals=values(row.items);
      f.day(d.date).version++;
    }
    saved.set(key,structuredClone(ack));
    f.sent?.(ack);
    return ack;
  };
  const a=createAgent(f.host);
  const recent=await a.execute(change,yes);
  assert.equal(recent.status,'saved');
  if(legacyDay)f.log([part(1,300)],'其他',legacyDay,{description:'桌面版当天合计（2 餐）'});
  return {f,a,recent,preview:()=>a.execute(move,yes,recent)};
};

test('混有旧版全天合计时先核对，不显示可能重复相加的两日差额',async()=>{
  const {a,f,preview}=await fixture(yesterday);
  const before=[today,yesterday].map(d=>structuredClone(f.day(d)));
  const result=await preview();
  assert.equal(result.status,'clarify');
  assert.match(result.question,/当天合计/);
  assert.ok(result.question.includes(yesterday));
  assert.equal(result.days,undefined);
  assert.notEqual((await a.confirm(result,yes)).status,'saved');
  assert.equal(f.requests.length,0);
  assert.deepEqual([today,yesterday].map(d=>f.day(d)),before);
});

test('今日旧合计和明细并存时不报价、不追加、也不直接改份量',async()=>{
  const {a,f}=await fixture(today);
  const before=structuredClone(f.day());
  for(const q of [{intent:'balance',mode:'read'},change,{intent:'meal',mode:'apply',slot:'早餐',items:[{foodId:1,grams:125}]}]){
    const r=await a.execute(q,yes);
    assert.equal(r.status,'clarify');
    assert.match(r.question,/当天合计/);
    assert.equal(r.chart,undefined);
  }
  assert.deepEqual(f.day(),before);
});

test('确认两天各一次，餐次、任务和其余食材不变，不能重用预览或撤销两次',async()=>{
  const {f,a,preview}=await fixture();
  const p=await preview();
  assert.equal(p.writable,true);
  assert.deepEqual(p.days.map(d=>[d.date,d.before.totals.kcal,d.forecast.actual.kcal]),
    [[today,245.5,303.77],[yesterday,430,372]]);
  assert.equal(f.requests.length,0);
  assert.equal((await a.confirm({...p},yes)).status,'clarify');
  assert.equal((await a.confirm(p,{confirm:false})).status,'clarify');
  const r=await a.confirm(p,yes);
  assert.equal(r.status,'saved');assert.equal(r.undoable,true);
  assert.deepEqual(r.days.map(d=>[d.date,d.version,d.chart.actual.kcal,d.chart.remaining.kcal]),
    [[today,4,303.77,1896.23],[yesterday,2,372,1828]]);
  assert.equal(r.days[0].chart.reserved.kcal,p.days[0].forecast.reserved.kcal);
  assert.match(r.days[0].syncNotice,/重新核对/);
  assert.doesNotMatch(JSON.stringify([p,r,...f.requests]),/私有原文|12:20|12:15/);
  assert.equal(f.requests.length,1);assert.deepEqual(f.requests[0].updates,[]);
  assert.equal((await a.confirm(p,yes)).status,'clarify');
  const reverse=await a.undo(r,yes);
  assert.equal(reverse.status,'saved');
  assert.equal(reverse.undoable,false);
  assert.equal(f.requests[1].retarget.action,'undo');
  assert.equal(f.requests[0].retarget.requestId,f.requests[1].retarget.requestId);
  assert.deepEqual(reverse.days.map(d=>[d.version,d.chart.actual.kcal]),[[5,245.5],[3,430]]);
  assert.equal((await a.undo(r,yes)).status,'clarify');
});

test('旧服务、部分声明、普通更新不允许空数组、无写权限时都只读双日预览',async()=>{
  for(const change of [f=>f.support=false,f=>delete f.schema.properties.retarget,
    f=>f.schema.properties.updates.minItems=1,f=>f.schema.properties.retarget.properties.confirm.const=false,
    f=>f.schema.properties.retarget.properties.action.enum=['apply'],
    f=>f.access().write.delete('bytime_update_meals')]){
    const {f,a,preview}=await fixture();change(f);
    const p=await preview();
    assert.equal(p.status,'preview');assert.equal(p.writable,false);
    assert.notEqual((await a.confirm(p,yes)).status,'saved');assert.equal(f.requests.length,0);
  }
});
test('任一日期的新实绩、换账号、跨午夜或临写退回旧连接均阻止提交',async()=>{
  for(const change of [f=>f.log([part(3,40)],'加餐',yesterday),f=>f.log([part(3,50)],'加餐'),
    f=>f.switch(),f=>f.today='2026-06-22',f=>f.after=n=>{if(n==='history')f.support=false},
    f=>f.after=n=>{if(n==='history')f.access().write.clear()}]){
    const {f,a,preview}=await fixture(),p=await preview();change(f);
    const r=await a.confirm(p,yes);
    assert.ok(['conflict','authorization','unsupported'].includes(r.status),r.status);
    assert.equal(f.requests.length,0);
  }
});
test('请求未送出、回执丢失及撤销中断均沿用原编号，每天版本只加一次',async()=>{
  for(const interrupt of ['before','reply','read','undo']){
    const {f,a,preview}=await fixture(),p=await preview();
    if(interrupt==='before')f.preempt=true;
    if(interrupt==='reply')f.sent=()=>{throw Error('回执丢失')};
    if(interrupt==='read')f.sent=()=>{f.after=name=>{if(name==='history')throw Error('断线')}};
    let r=await a.confirm(p,yes);
    if(interrupt==='undo'){
      assert.equal(r.status,'saved');f.sent=()=>{throw Error('撤销回执丢失')};
      r=await a.undo(r,yes);
    }
    assert.equal(r.status,'pending',interrupt);
    f.preempt=false;f.after=f.sent=null;
    const out=await a.retry(r,yes);
    assert.equal(out.status,'recovered');assert.equal(out.undoable,interrupt!=='undo');
    if(interrupt!=='read')assert.deepEqual(f.requests.at(-2),f.requests.at(-1));
    else assert.equal(f.requests.length,1);
    assert.deepEqual(out.days.map(d=>d.version),interrupt==='undo'?[5,3]:[4,2]);
    assert.equal((await a.retry(r,yes)).status,'clarify');
  }
});
test('服务端错回另一餐、只更新一天或同时改了备注，一概不能报告成功',async()=>{
  for(const corrupt of [(f,r)=>r.requestId='other', (f,r)=>r.days[1].id='other',
    f=>f.day(yesterday).version--,f=>f.day(yesterday).meals[0].description='后来补的',
    f=>f.day().tasks[0].status='完成',f=>f.day(yesterday).meals[0].time='12:16']){
    const {f,a,preview}=await fixture(),p=await preview();
    f.sent=r=>corrupt(f,r);
    const r=await a.confirm(p,yes);
    assert.equal(r.status,'conflict');assert.equal(r.days,undefined);
    assert.equal((await a.undo(r,yes)).status,'clarify');
  }
});
test('后来更正过任一日，就不能撤销这次双日调整',async()=>{
  for(const date of [today,yesterday]){
    const {f,a,preview}=await fixture(),r=await a.confirm(await preview(),yes);
    f.log([part(3,44)],'加餐',date);
    assert.equal((await a.undo(r,yes)).status,'conflict');assert.equal(f.requests.length,1);
  }
});
