// Synthetic changes during the very last read. No diary or network is opened.
import test from 'node:test';
import assert from 'node:assert/strict';
import {scenario} from './agent_scenario.mjs';
import {fixture,step,yes,shift,attempts} from './agent_training_scenario.mjs';
import {createAgent} from '../integrations/chatgpt/diary-agent.mjs';
import {diarySession} from '../integrations/chatgpt/diary-client.mjs';

async function ready(mode){
  const f=mode==='step'?fixture():scenario(),a=mode==='step'?f.agent:createAgent(f.host);
  if(mode==='step')f.assign();
  if(mode==='portion')f.log();
  const p=await a.prepare(mode==='step'?step(1):mode==='meal'?
    {intent:'meal',mode:'preview',slot:'午餐',items:[{foodId:1,grams:50}]}:
    {intent:'portion',mode:'preview',slot:'午餐',foodId:1,grams:150});
  assert.equal(p.status,'preview');
  return {f,a,p};
}

test('餐食、新份量和训练组在最后一次核对期间跨日，原操作不写且不自动重试',async()=>{
  for(const mode of ['meal','portion','step']){
    const {f,a,p}=await ready(mode),prior=f.day().version;
    f.after=key=>{if(key==='history')f.today=shift(f.today,1)};
    const outcome=await a.confirm(p,yes);
    assert.equal(outcome.status,'conflict',mode);
    assert.equal(f.day().version,prior);
    assert.equal(f.writes().length,0);
    f.after=null;
    assert.notEqual((await a.confirm(p,yes)).status,'saved');
    assert.notEqual((await a.retry(outcome,yes)).status,'saved');
    assert.equal(f.writes().length,0);
  }
});

test('仅写操作在最终读后检查连接，不增加纯查询调用次数，已紧邻核对时不重复',async()=>{
  const f=fixture(),s=diarySession(f.host);
  f.assign();
  await s.connect();await s.day(f.today);
  assert.deepEqual(f.calls.map(c=>c.name),['connect','history']);
  await s.connect();
  const last=f.calls.length;
  f.before=name=>{if(name==='step')return {ok:true}};
  await s.call('step',{date:f.today},true);
  assert.deepEqual(f.calls.slice(last).map(c=>c.name),['step']);
  await s.day(f.today);
  await s.call('step',{date:f.today},true);
  assert.deepEqual(f.calls.slice(last).map(c=>c.name),['step','history','connect','step']);
});

test('提交边界换档、同档撤权、改变时区或连接失败，不调用任何写工具',async()=>{
  for(const fault of ['generation','write','account','timezone','failed']){
    const {f,a,p}=await ready('meal');
    let checks=0;
    f.after=(key,reply)=>{
      if(key!=='connect'||++checks!==2)return;
      if(fault==='generation')f.access().generation++;
      if(fault==='write')f.access().write.clear();
      if(fault==='account')f.access().account='synthetic-2';
      if(fault==='timezone')reply.timezone='UTC';
      if(fault==='failed')throw Error('合成错误，不应显示');
    };
    const result=await a.confirm(p,yes);
    assert.ok(['authorization','conflict','unsupported'].includes(result.status),fault);
    assert.ok(!JSON.stringify(result).includes('合成错误'));
    assert.equal(f.writes().length,0);
  }
});

test('撤销在回读后跨日，不再拿先前的确认更改昨天的日记',async()=>{
  for(const mode of ['meal','portion','step']){
    const {f,a,p}=await ready(mode);
    const saved=await a.confirm(p,yes);
    assert.equal(saved.status,'saved');
    const prior=f.day().version;
    f.after=key=>{if(key==='history')f.today=shift(f.today,1)};
    const r=await a.undo(saved,yes);
    assert.equal(r.status,'conflict',mode);
    assert.equal(f.writes().length,1);
    assert.equal(f.day().version,prior);
  }
});

test('核对有效后用户收回本次确认，不能继续提交',async()=>{
  const {f,a,p}=await ready('meal'),opts={confirm:true};
  let checks=0;
  f.after=k=>{if(k==='connect'&&++checks===2)opts.confirm=false};
  const outcome=await a.confirm(p,opts);
  assert.equal(outcome.status,'authorization');
  assert.equal(f.writes().length,0);
});

test('训练适配器直接调用时，最后核对期间撤回确认会阻止提交、重试和撤销',async()=>{
  for(const action of ['confirm','retry','undo']){
    const {f,a,p}=await ready('step');
    let handle=p;
    if(action==='retry'){
      f.before=tool=>{if(tool==='step')throw Error('合成断线')};
      handle=await a.confirm(p,yes);
      f.before=null;
      assert.equal(handle.status,'pending');
    }
    if(action==='undo'){
      handle=await a.confirm(p,yes);
      assert.equal(handle.undoable,true);
    }
    const opts={confirm:true},version=f.day().version,writes=f.writes().length;
    let checks=0;
    f.after=k=>{if(k==='connect'&&++checks===2)opts.confirm=false};
    const out=await a[action](handle,opts);
    assert.equal(checks,2,action);
    assert.equal(out.status,'authorization',action);
    assert.equal(f.writes().length,writes,action);
    assert.equal(f.day().version,version,action);
    f.after=null;
    assert.notEqual((await a[action](handle,yes)).status,'saved');
    assert.equal(f.writes().length,writes,action);
  }
});

test('训练确认在最后核对时变成访问器或增加字段，阻止写入且不执行其内容',async()=>{
  for(const change of ['accessor','extra']){
    const {f,a,p}=await ready('step'),opts={confirm:true};
    let checks=0,reads=0;
    f.after=k=>{
      if(k!=='connect'||++checks!==2)return;
      if(change==='extra')opts.other=true;
      else Object.defineProperty(opts,'confirm',{get(){reads++;return true}});
    };
    assert.equal((await a.confirm(p,opts)).status,'authorization');
    assert.equal(f.writes().length,0);
    assert.equal(reads,0);
  }
});

test('确认边界缺少失败组字段或服务声明，连一次旧格式写入都不发送',async()=>{
  for(const missing of ['schema','capability']){
    const f=attempts(fixture());
    f.assign();
    const p=await f.agent.prepare(step(1,{failedReps:1}));
    assert.equal(p.status,'preview');
    const advertise=f.after;
    let checks=0;
    f.after=(key,reply)=>{
      advertise(key,reply);
      if(key!=='connect'||++checks!==2)return;
      if(missing==='schema')delete f.access().inputSchemas.bytime_step.properties.actual.properties.failedReps;
      else delete reply.desktopSync.attemptDetails;
    };
    const outcome=await f.agent.confirm(p,yes);
    assert.equal(outcome.status,'unsupported',missing);
    assert.equal(f.writes().length,0);
  }
});

test('重试最后一步恰好跨日，早先未受理的原始请求保持未发送',async()=>{
  for(const mode of ['meal','portion','step']){
    const {f,a,p}=await ready(mode),before=f.day().version;
    f.before=tool=>{if(['step','log_day','update_meals'].includes(tool))throw Error('合成断线')};
    const pending=await a.confirm(p,yes);
    assert.equal(pending.status,'pending',mode);
    assert.equal(f.day().version,before);
    f.before=null;
    f.after=key=>{if(key==='history')f.today=shift(f.today,1)};
    const out=await a.retry(pending,yes);
    assert.equal(out.status,'conflict',mode);
    assert.equal(f.writes().length,1);
    assert.equal(f.day().version,before);
  }
});

test('核对跨日后旧连接不因日期被拨回而获得写权',async()=>{
  const f=fixture(),s=diarySession(f.host);
  f.assign();
  const date=await s.connect();
  await s.day(date);
  f.today=shift(date,1);
  await assert.rejects(s.call('step',{date},true),{code:'conflict'});
  f.today=date;
  await assert.rejects(s.call('step',{date},true),{code:'conflict'});
  assert.equal(f.writes().length,0);
});
