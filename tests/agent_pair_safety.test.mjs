// Two synthetic photo meals. This adapter has no network, account or media.
import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {scenario,part,today,yesterday} from './agent_scenario.mjs';
import {createAgent} from '../integrations/chatgpt/diary-agent.mjs';
import {values} from '../integrations/chatgpt/diary-food.mjs';

const yes={confirm:true};
const schema=JSON.parse(readFileSync(new URL('../integrations/chatgpt/tools.json',import.meta.url)))
  .tools.find(t=>t.name==='bytime_update_meals').inputSchema;

async function pair({lost=false,stale=false}={}){
  const f=scenario(),{invoke}=f.host,requests=[];
  f.access().inputSchemas.bytime_update_meals=structuredClone(schema);
  for(const [date,g] of [[today,180],[yesterday,210]]){
    f.log([part(1,g)],'午餐',date,{source:'照片估算',reviewSync:true,description:'合成餐图备注'});
  }
  f.host.invoke=async(name,q,owner)=>{
    if(!q.retarget){
      const out=await invoke(name,q,owner);
      if(name==='bytime_connect')out.desktopSync={mealRetarget:'atomic/1'};
      if(lost&&name==='bytime_update_meals')throw Error('首次回执未送达');
      if(stale&&name==='bytime_update_meals')out.current=false;
      return out;
    }
    requests.push(structuredClone(q));
    const p=q.retarget,days=[];
    for(const [date,g] of [[today,p.restoreGrams],[yesterday,p.grams]]){
      const d=f.day(date),m=d.meals[0];
      m.items=[part(1,g)];m.totals=values(m.items);delete m.reviewSync;
      days.push({date,id:m.id,version:++d.version});
    }
    const ack={requestId:p.requestId,action:p.action,days,duplicate:false};
    f.received?.(ack);
    return ack;
  };
  const a=createAgent(f.host);
  const first=await a.execute({intent:'portion',mode:'apply',slot:'午餐',foodId:1,grams:150},yes);
  if(!stale)assert.equal(first.status,lost?'recovered':'saved');
  const view=await a.prepare({intent:'retarget',mode:'preview',date:yesterday},first);
  if(!stale)assert.equal(view.status,'preview');
  return {a,f,first,view,requests};
}

test('原单日回执明确过时，回读数值碰巧相同也不提供双日更正或撤销权',async()=>{
  const {a,first,view,requests}=await pair({stale:true});
  assert.equal(first.status,'conflict');
  assert.notEqual(first.undoable,true);
  assert.notEqual(view.writable,true);
  assert.notEqual((await a.confirm(view,yes)).status,'saved');
  assert.equal(requests.length,0);
});

test('原更正只有相同结果，缺少原操作回执，双日试算可读但不可替人还原',async()=>{
  const {a,first,view,requests}=await pair({lost:true});
  assert.equal(first.undoable,false);
  assert.equal(view.days.length,2);
  assert.equal(view.writable,false);
  assert.notEqual((await a.confirm(view,yes)).status,'saved');
  assert.equal(requests.length,0);
});

test('最后一次连接时撤回本次确认，两天都不发送',async()=>{
  const {a,f,view,requests}=await pair(),approval={confirm:true};
  assert.equal(view.writable,true);
  let read=false;
  f.after=name=>{
    if(name==='history')read=true;
    if(name==='connect'&&read)approval.confirm=false;
  };
  assert.equal((await a.confirm(view,approval)).status,'authorization');
  assert.equal(requests.length,0);
});

test('双日回执中的过时标志、版本矛盾或单日拒绝优先于表面吻合的营养值',async t=>{
  for(const [title,deny] of [
    ['整体已过时',r=>r.current=false],
    ['单日已过时',r=>r.days[0].current=false],
    ['单日有更新版本',r=>r.days[1].currentVersion=r.days[1].version+1],
    ['单日未接受',r=>r.days[1].ok=false]
  ])await t.test(title,async()=>{
    const {a,f,view,requests}=await pair();
    f.received=deny;
    const r=await a.confirm(view,yes);
    assert.ok(['conflict','rejected'].includes(r.status),r.status);
    assert.equal(r.days,undefined);assert.notEqual(r.undoable,true);
    assert.equal(requests.length,1);
  });
});

test('双日更正不复用任何旧照片许可，也不假定异常标志表示已撤销',async t=>{
  for(const flag of [undefined,false,true,'true',1])await t.test(typeof flag+' '+String(flag),async()=>{
    const {a,f,view,requests}=await pair();
    f.received=()=>{if(flag!==undefined)f.day(yesterday).meals[0].reviewSync=flag};
    const r=await a.confirm(view,yes);
    assert.equal(requests.length,1);
    assert.doesNotMatch(JSON.stringify([view,r,requests]),/合成餐图备注|reviewSync|syncMeal|recipientVersion|verifiedPortions/);
    if(flag===undefined||flag===false){
      assert.equal(r.status,'saved');
      assert.ok(r.days.every(d=>d.syncNotice?.includes('重新核对')));
    }else{
      assert.equal(r.status,'conflict');assert.equal(r.days,undefined);
    }
  });
});

test('结果回读时切换授权代次，不能返回原日记双日详情或保留撤销权',async()=>{
  const {a,f,view,requests}=await pair();
  f.received=()=>{f.after=n=>{if(n==='history')f.access().generation++}};
  const r=await a.confirm(view,yes);
  assert.equal(r.status,'authorization');
  assert.equal(r.days,undefined);assert.notEqual(r.undoable,true);
  assert.equal(requests.length,1);
});
